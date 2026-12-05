import json
import time

import httpx
import pytest

from academic_mcp.ingest import ingest
from academic_mcp.retrieval import Retriever, document_text
from academic_mcp.runtime import Budget, DeadlineExceeded, current_budget
from academic_mcp.store import Store
from test_service import SAMPLES

EMBED_URL = 'http://embed.test/v1/embeddings'
RERANK_URL = 'http://rerank.test/v1/rerank'
WORDS = ['신청자격', '접수방법', '평가기준', '정의']


def vector(text):
    """Deterministic test vector: one axis per keyword, plus a constant axis."""
    return [1.0] + [3.0 if word in text else 0.0 for word in WORDS]


class FakeModels:
    def __init__(self):
        self.requests = []
        self.embedding_model = 'embed-v1'
        self.rerank_model = 'rerank-v1'
        self.rerank_scores = None
        self.status = 200
        self.pings = []
        self.ping_status = 200
        self.honor_top_n = True

    def __call__(self, request):
        body = json.loads(request.content) if request.content else None
        self.requests.append((str(request.url), body))
        if request.method == 'GET':  # connection warm-up: model list, no inference
            self.pings.append(str(request.url))
            return httpx.Response(self.ping_status, json={'data': []})
        if self.status != 200:
            return httpx.Response(self.status, json={'error': 'unavailable'})
        if str(request.url) == EMBED_URL:
            return httpx.Response(200, json={'model': self.embedding_model, 'data': [
                {'index': i, 'embedding': vector(text)} for i, text in enumerate(body['input'])]})
        scores = self.rerank_scores or [1.0 if '신청자격' in d else 0.1 for d in body['documents']]
        results = sorted(({'index': i, 'relevance_score': s, 'document': {'text': body['documents'][i]}}
                          for i, s in enumerate(scores)), key=lambda row: -row['relevance_score'])
        if self.honor_top_n and 'top_n' in body:
            results = results[:body['top_n']]
        return httpx.Response(200, json={'model': self.rerank_model, 'results': results})


@pytest.fixture
def setup(tmp_path):
    store = Store(str(tmp_path / 'db.sqlite3'))
    ingest(store.path, SAMPLES)
    fake = FakeModels()
    retriever = Retriever(store, embedding_url=EMBED_URL, rerank_url=RERANK_URL, embedding_model='embed-v1',
                          rerank_model='rerank-v1', transport=httpx.MockTransport(fake))
    yield store, fake, retriever
    retriever.close()


def test_index_then_search_returns_ranked_chunks_with_sources(setup):
    store, fake, retriever = setup
    report = retriever.build_index()
    revision, chunks = store.table_snapshot('chunks')
    assert report == {'revision': revision, 'chunks': len(chunks), 'dimension': 5, 'embedding_model': 'embed-v1'}
    # Documents are embedded with title and section, not body text alone.
    assert fake.requests[0][1]['input'][0] == document_text(chunks[0])

    result = retriever.search('이중전공 신청자격은?', top_k=3)
    assert result['status'] == 'evidence_available' and result['score_type'] == 'reranker'
    assert result['min_rerank_score'] is None  # nothing is judged without a calibrated threshold
    results = result['evidence']
    assert len(results) == 3
    assert results[0]['section'] == '신청자격' and results[0]['score_type'] == 'reranker'
    assert results[0]['url'].startswith('https://registrar.korea.ac.kr/') and results[0]['collected_at']
    assert [r['score'] for r in results] == sorted((r['score'] for r in results), reverse=True)
    url, body = fake.requests[-1]
    assert url == RERANK_URL and body['documents'][0].startswith(chunks[0]['doc_title'])


def test_search_without_reranker_uses_dense_order(setup):
    store, fake, retriever = setup
    retriever.build_index()
    dense = Retriever(store, embedding_url=EMBED_URL, embedding_model='embed-v1', use_reranker=False,
                      transport=httpx.MockTransport(fake))
    results = dense.search('평가기준이 뭐야', top_k=2)['evidence']
    assert results[0]['section'] == '평가기준' and results[0]['score_type'] == 'dense_cosine'
    assert all(url == EMBED_URL for url, _ in fake.requests)
    # An index built for another endpoint or model is not reused.
    other = Retriever(store, embedding_url=EMBED_URL, embedding_model='embed-v2', use_reranker=False,
                      transport=httpx.MockTransport(fake))
    with pytest.raises(RuntimeError):
        other.search('평가기준', top_k=1)


def test_vectors_are_decoded_once_and_follow_data_revision(setup, monkeypatch):
    store, fake, retriever = setup
    retriever.build_index()
    calls = []
    original = store.load_vectors
    monkeypatch.setattr(store, 'load_vectors', lambda *a: calls.append(a) or original(*a))
    retriever.search('정의', top_k=1)
    retriever.search('접수방법', top_k=1)
    assert len(calls) == 1
    revision, chunks = store.table_snapshot('chunks')
    store.replace(chunks[:-1], store.table_snapshot('events')[1])  # new revision drops vectors
    with pytest.raises(RuntimeError):
        retriever.search('정의', top_k=1)
    # A caller holding the old snapshot cannot get results for a mismatched index.
    with pytest.raises(RuntimeError):
        retriever.search('정의', top_k=1, chunks=chunks, revision='stale-revision')


def test_model_failures_raise_instead_of_returning_no_evidence(setup):
    store, fake, retriever = setup
    retriever.build_index()
    fake.embedding_model = 'another-model'  # endpoint ignores the requested name
    with pytest.raises(ValueError, match='unexpected model'):
        retriever.search('신청자격', top_k=1)
    fake.embedding_model = 'embed-v1'
    fake.rerank_scores = [0.5]  # one score where two were requested
    with pytest.raises(ValueError, match='reranking'):
        retriever.search('신청자격', top_k=2)
    fake.rerank_scores, fake.status = None, 503
    with pytest.raises(httpx.HTTPStatusError):
        retriever.search('신청자격', top_k=1)


def test_input_validation_empty_corpus_and_deadline(setup, tmp_path):
    store, fake, retriever = setup
    with pytest.raises(RuntimeError):  # no index yet
        retriever.search('신청자격')
    for query, top_k in (('  ', 5), ('질문', 0), ('질문', True)):
        with pytest.raises(ValueError):
            retriever.search(query, top_k)
    with pytest.raises(ValueError):
        retriever.search('질문', chunks=[])
    with pytest.raises(ValueError):
        Retriever(store, embedding_url=EMBED_URL)  # reranking enabled without a reranker URL

    empty = Retriever(Store(str(tmp_path / 'empty.sqlite3')), embedding_url=EMBED_URL, use_reranker=False,
                      transport=httpx.MockTransport(fake))
    before = len(fake.requests)
    result = empty.search('질문')
    assert result['status'] == 'insufficient_evidence' and result['evidence'] == []
    assert len(fake.requests) == before

    retriever.build_index()
    token = current_budget.set(Budget(time.monotonic() - 1))
    try:
        with pytest.raises(DeadlineExceeded):
            retriever.search('신청자격')
    finally:
        current_budget.reset(token)


def test_from_env_reads_separate_endpoints(monkeypatch, tmp_path):
    monkeypatch.setenv('RETRIEVAL_EMBEDDING_URL', EMBED_URL)
    monkeypatch.setenv('RETRIEVAL_RERANK_URL', RERANK_URL)
    monkeypatch.setenv('RETRIEVAL_CANDIDATES', '10')
    retriever = Retriever.from_env(Store(str(tmp_path / 'db.sqlite3')))
    profile = retriever.profile()
    assert profile['embedding_url'] == EMBED_URL and profile['rerank_url'] == RERANK_URL
    assert profile['embedding_model'] == 'furiosa-ai/bge-m3' and profile['candidates'] == 10
    assert profile['min_rerank_score'] is None
    assert profile['rerank_max_request_bytes'] == 12000 and retriever.keep_warm_seconds == 120
    monkeypatch.setenv('RETRIEVAL_RERANK_MAX_REQUEST_BYTES', '0')
    monkeypatch.setenv('RETRIEVAL_KEEP_WARM_SECONDS', '0')
    plain = Retriever.from_env(Store(str(tmp_path / 'db.sqlite3')))
    assert plain.rerank_max_request_bytes is None and plain._warmer is None
    plain.close()
    monkeypatch.setenv('RETRIEVAL_MIN_RERANK_SCORE', '0.2')
    judged = Retriever.from_env(Store(str(tmp_path / 'db.sqlite3')))
    assert judged.profile()['min_rerank_score'] == 0.2
    judged.close()
    retriever.close()


def test_threshold_decides_found_or_insufficient(setup):
    store, fake, retriever = setup
    retriever.build_index()
    judged = Retriever(store, embedding_url=EMBED_URL, rerank_url=RERANK_URL, embedding_model='embed-v1',
                       rerank_model='rerank-v1', min_rerank_score=0.5, transport=httpx.MockTransport(fake))
    found = judged.search('이중전공 신청자격은?', top_k=2)
    assert found['status'] == 'found' and found['evidence'][0]['score'] == 1.0
    assert found['min_rerank_score'] == 0.5
    count = len(store.table_snapshot('chunks')[1])
    fake.rerank_scores = [0.49] * count  # every candidate just below the threshold
    low = judged.search('이중전공 합격 커트라인', top_k=2)
    # Candidates are still returned, but marked as not sufficient.
    assert low['status'] == 'insufficient_evidence' and len(low['evidence']) == 2
    fake.rerank_scores = [0.5] * count  # the threshold itself counts as found
    assert judged.search('경계값', top_k=1)['status'] == 'found'
    judged.close()
    for bad in (dict(min_rerank_score=0.5, use_reranker=False), dict(min_rerank_score=float('nan')),
                dict(min_rerank_score=True)):
        with pytest.raises(ValueError):
            Retriever(store, embedding_url=EMBED_URL, rerank_url=RERANK_URL, **bad)


def test_reranker_returns_only_top_n(setup):
    store, fake, retriever = setup
    retriever.build_index()
    count = len(store.table_snapshot('chunks')[1])
    result = retriever.search('이중전공 신청자격은?', top_k=2)
    url, body = fake.requests[-1]
    assert url == RERANK_URL and body['top_n'] == 2 and len(body['documents']) == count
    assert len(result['evidence']) == 2 and result['evidence'][0]['section'] == '신청자격'
    # A service that ignores top_n and returns everything gives the same answer.
    fake.honor_top_n = False
    assert retriever.search('이중전공 신청자격은?', top_k=2)['evidence'] == result['evidence']
    assert retriever.rerank('질문', ['신청자격 문서', '다른 문서'], top_n=5) == [(0, 1.0), (1, 0.1)]
    for bad in (0, True):
        with pytest.raises(ValueError):
            retriever.rerank('질문', ['문서'], top_n=bad)


def test_reranker_rejects_duplicate_or_out_of_range_indexes(setup):
    store, fake, retriever = setup
    for results in ([{'index': 0, 'relevance_score': 0.9}, {'index': 0, 'relevance_score': 0.8}],
                    [{'index': 0, 'relevance_score': 0.9}, {'index': 7, 'relevance_score': 0.8}]):
        client = httpx.Client(transport=httpx.MockTransport(
            lambda request, results=results: httpx.Response(200, json={'model': 'rerank-v1', 'results': results})))
        retriever._client = client
        with pytest.raises(ValueError, match='reranking'):
            retriever.rerank('질문', ['a', 'b', 'c'], top_n=2)
        client.close()


def test_rerank_request_size_budget_drops_weakest_candidates_first(setup):
    store, fake, retriever = setup
    retriever.build_index()
    count = len(store.table_snapshot('chunks')[1])
    full = retriever.search('이중전공 신청자격은?', top_k=2)
    sent = fake.requests[-1][1]['documents']
    assert len(sent) == count
    # A budget that fits about half the documents keeps the best dense candidates in order.
    budget = len(json.dumps({'model': 'rerank-v1', 'query': '이중전공 신청자격은?', 'documents': sent[:count // 2],
                             'top_n': 2}, ensure_ascii=False, separators=(',', ':')).encode())
    small = Retriever(store, embedding_url=EMBED_URL, rerank_url=RERANK_URL, embedding_model='embed-v1',
                      rerank_model='rerank-v1', rerank_max_request_bytes=budget, transport=httpx.MockTransport(fake))
    result = small.search('이중전공 신청자격은?', top_k=2)
    body = fake.requests[-1][1]
    assert body['documents'] == sent[:count // 2]
    assert len(fake.requests[-1][1]['documents']) < count and result['evidence'][0]['id'] == full['evidence'][0]['id']
    assert small.profile()['rerank_max_request_bytes'] == budget
    # The budget never cuts below top_k, even when one document already exceeds it.
    tiny = Retriever(store, embedding_url=EMBED_URL, rerank_url=RERANK_URL, embedding_model='embed-v1',
                     rerank_model='rerank-v1', rerank_max_request_bytes=1, transport=httpx.MockTransport(fake))
    assert len(tiny.search('이중전공 신청자격은?', top_k=3)['evidence']) == 3
    assert len(fake.requests[-1][1]['documents']) == 3
    unlimited = Retriever(store, embedding_url=EMBED_URL, rerank_url=RERANK_URL, embedding_model='embed-v1',
                          rerank_model='rerank-v1', rerank_max_request_bytes=None, transport=httpx.MockTransport(fake))
    unlimited.search('이중전공 신청자격은?', top_k=2)
    assert len(fake.requests[-1][1]['documents']) == count
    for item in (small, tiny, unlimited):
        item.close()
    for bad in (0, -1, True, 1.5):
        with pytest.raises(ValueError):
            Retriever(store, embedding_url=EMBED_URL, rerank_url=RERANK_URL, rerank_max_request_bytes=bad)


def wait_for(condition, seconds=2.0):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(0.01)
    return False


def test_connections_are_opened_ahead_and_kept_only_while_active(setup, monkeypatch):
    from academic_mcp import retrieval
    store, fake, retriever = setup
    retriever.build_index()
    assert fake.pings == []  # off unless asked for, and indexing never warms
    monkeypatch.setattr(retrieval._ConnectionWarmer, 'INTERVAL', 0.05)
    warm = Retriever(store, embedding_url=EMBED_URL, rerank_url=RERANK_URL, embedding_model='embed-v1',
                     rerank_model='rerank-v1', keep_warm_seconds=0.3, transport=httpx.MockTransport(fake))
    warm.build_index()
    assert fake.pings == []
    result = warm.search('이중전공 신청자격은?', top_k=1)
    assert result['evidence'][0]['section'] == '신청자격'
    # The reranker connection is opened while the query embedding is in flight.
    assert wait_for(lambda: 'http://rerank.test/v1/models' in fake.pings)
    # While recently used, both services are pinged; pings are not model calls.
    assert wait_for(lambda: 'http://embed.test/v1/models' in fake.pings)
    assert all(body is None for url, body in fake.requests if url.endswith('/v1/models'))
    # After the window passes with no search, nothing more is sent.
    assert wait_for(lambda: warm._warmer._thread is None)
    quiet = len(fake.pings)
    time.sleep(0.2)
    assert len(fake.pings) == quiet
    # A failing ping never breaks a search, and a new search starts the pings again.
    fake.ping_status = 503
    assert warm.search('이중전공 신청자격은?', top_k=1)['evidence'][0]['section'] == '신청자격'
    assert wait_for(lambda: len(fake.pings) > quiet)
    warm.close()
    closed = len(fake.pings)
    time.sleep(0.2)
    assert len(fake.pings) == closed
    for bad in (-1, float('nan'), True):
        with pytest.raises(ValueError):
            Retriever(store, embedding_url=EMBED_URL, rerank_url=RERANK_URL, keep_warm_seconds=bad)
