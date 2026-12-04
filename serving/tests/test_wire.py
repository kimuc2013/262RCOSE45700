import copy
import json
import pytest
from academic_mcp.wire import present, tool_result


def sample():
    return {'status': 'evidence_available', 'query': '복학 신청은?', 'revision': 'snapshot',
            'freshness_warning': True, 'answer_instructions': '원문과 출처만 사용하세요.',
            'evidence': [{'id': 'return#신청방법', 'chunk_id': 'return#신청방법',
                          'section': '신청방법', 'section_original': '신청방법',
                          'doc_title': '복학', 'scope': '공통', 'collected_at': '2026-10-29',
                          'url': 'https://school.test/return', 'attachment_url': None,
                          'text': '포털에서 신청. 단, 신입생 첫 학기는 예외.', 'score': .9,
                          'embedding': [0.1] * 1024}],
            'metrics': {'model_calls': 2, 'shared_model_calls': 2, 'embedding_calls': 1,
                        'rerank_calls': 1, 'model_calls_complete': True, 'server_version': 'release',
                        'server_elapsed_ms': 1500, 'observation_id': 'obs', 'model_free_response': False,
                        'stage_elapsed_ms': {'embedding': 500, 'rerank': 900},
                        'http_elapsed_ms': {'embedding': {'connect_tcp': 200}},
                        'http_bytes': {'embedding': {'response': 20000}},
                        'http_connections': {'embedding': 1}, 'http_timing_scope': 'httpcore'}}


def test_compact_preserves_facts_conditions_scores_and_core_metrics_without_mutating_source():
    source=sample();before=copy.deepcopy(source);compact=present(source)
    assert source == before
    assert {k:v for k,v in compact.items() if k not in ('evidence','metrics')} == {k:v for k,v in source.items() if k not in ('evidence','metrics')}
    assert compact['evidence'][0] == {k:v for k,v in source['evidence'][0].items() if k not in ('embedding','section_original')}
    assert all(compact['metrics'][k] == v for k,v in source['metrics'].items() if not k.startswith('http_'))
    assert compact['metrics']['response_detail']=='compact-v1'
    assert present(source,'full')['evidence']==source['evidence']
    assert present(source,'full')['metrics']['http_elapsed_ms']==source['metrics']['http_elapsed_ms']


def test_different_original_section_and_unknown_safety_fields_are_preserved():
    source=sample();source['evidence'][0]['section_original']='원문 제목'
    source['additional_safety_policy']='학교, 학기, 부정 조건을 보존'
    assert present(source)['evidence'][0]['section_original']=='원문 제목'
    assert present(source)['additional_safety_policy']==source['additional_safety_policy']


@pytest.mark.parametrize('status', ['answered','answer_timeout','needs_clarification','insufficient_evidence','login_required'])
def test_text_only_and_structured_clients_receive_identical_semantics(status):
    source=sample();source.update(status=status,answer='확인된 부분만 답변',can_answer=False,
                                 display_verbatim=False,citations=[{'url':'https://school.test/return'}])
    source['metrics']['model_calls_complete']=False
    for detail in ['compact','full']:
        result=tool_result(source,detail)
        assert json.loads(result.content[0].text)==result.structuredContent
        assert result.structuredContent['status']==status
        assert result.structuredContent['metrics']['model_calls_complete'] is False
        assert result.structuredContent['citations']==source['citations']
    assert len(tool_result(source).model_dump_json().encode()) < len(tool_result(source,'full').model_dump_json().encode())


def test_calendar_and_empty_metrics_do_not_invent_measurements():
    source={'status':'found','events':[{'start':'2026-11-11','end':'2026-11-13','target_semester':'2026-2'}]}
    assert present(source)==source
    assert tool_result(source).structuredContent['events']==source['events']
    with pytest.raises(ValueError):present(source,'unknown')


def test_http_compression_negotiation_preserves_json_and_does_not_buffer_sse(tmp_path,monkeypatch):
    from starlette.testclient import TestClient
    from starlette.responses import JSONResponse,StreamingResponse
    from academic_mcp.server import create_server
    monkeypatch.setenv('ACADEMIC_DB',str(tmp_path/'wire.sqlite3'))
    monkeypatch.setenv('MODEL_MODE','local')
    monkeypatch.delenv('SERVING_HTTP_GZIP',raising=False)
    app=create_server().streamable_http_app()
    body={'text':'학교 포털에서 신청하며 예외 조건과 출처를 확인하세요. '*100}
    async def json_route(request):return JSONResponse(body)
    async def sse_route(request):return StreamingResponse(iter(['data: ready\n\n']),media_type='text/event-stream')
    app.add_route('/json-test',json_route)
    app.add_route('/sse-test',sse_route)
    with TestClient(app,base_url='http://127.0.0.1') as c:
        identity=c.get('/json-test',headers={'Accept-Encoding':'identity'})
        compressed=c.get('/json-test',headers={'Accept-Encoding':'gzip'})
        assert identity.json()==compressed.json()==body
        assert 'content-encoding' not in identity.headers
        assert compressed.headers['content-encoding']=='gzip'
        assert int(compressed.headers['content-length'])<len(identity.content)/2
        assert 'accept-encoding' in compressed.headers['vary'].lower()
        stream=c.get('/sse-test',headers={'Accept-Encoding':'gzip'})
        assert stream.text=='data: ready\n\n'
        assert 'content-encoding' not in stream.headers
