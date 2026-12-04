import asyncio
import json
import sqlite3
import time

import pytest
from starlette.testclient import TestClient

from academic_mcp.request_log import MAX_BYTES, capture, read_requests
from academic_mcp.server import create_server
from academic_mcp.telemetry import Telemetry
from test_service import service  # noqa: F401


def result(query='복학 신청은 어디서 해?'):
    return {'status':'evidence_available','query':query,'request_id':'request-id',
            'evidence':[{'text':'포털에서 신청합니다.','embedding':[1,2,3],'section':'신청방법','section_original':'신청방법'}],
            'metrics':{'embedding_calls':1,'rerank_calls':1,'model_calls':2,'model_calls_complete':True,
                       'http_bytes':{'request':200},'stage_elapsed_ms':{'embedding':100}}}


def test_capture_matches_wire_profile_and_keeps_model_counters_without_mutation():
    raw=result();before=json.dumps(raw,ensure_ascii=False)
    d=capture('search_academic_info',{'query':raw['query'],'history':[{'content':'DO NOT RETAIN'}]},raw,{'status':raw['status']})
    assert d['request']['history_messages']==1 and 'history' not in d['request']
    assert d['response']['metrics']['embedding_calls']==1
    assert d['response']['metrics']['response_detail']=='compact-v1'
    assert 'http_bytes' not in d['response']['metrics']
    assert 'embedding' not in d['response']['evidence'][0]
    assert 'section_original' not in d['response']['evidence'][0]
    assert json.dumps(raw,ensure_ascii=False)==before
    assert 'DO NOT RETAIN' not in json.dumps(d)


def test_private_query_omits_both_bodies_and_patterns_are_redacted():
    query='내 성적 확인해줘 학번 2026999999'
    d=capture('search_academic_info',{'query':query},result(query),{'status':'login_required'})
    text=json.dumps(d,ensure_ascii=False)
    assert '2026999999' not in text and '내 성적 확인해줘' not in text
    assert d['privacy']['private_body_omitted']
    query='복학 문의 hello@example.com 010-1234-5678 2026999999'
    d=capture('search_academic_info',{'query':query},result(query),{'status':'evidence_available'})
    text=json.dumps(d,ensure_ascii=False)
    for original in ['hello@example.com','010-1234-5678','2026999999']:
        assert original not in text
    assert '[EMAIL]' in text and '[PHONE]' in text


def test_payload_is_bounded_json_and_secret_keys_never_captured():
    raw=result();raw.update(authorization='DO NOT RETAIN',api_key='DO NOT RETAIN',answer='x'*300000)
    d=capture('answer_academic_question',{'query':'일반휴학 조건'},raw,{'status':'answered'})
    assert len(json.dumps(d,ensure_ascii=False).encode())<=MAX_BYTES
    assert d['privacy']['truncated']
    assert 'DO NOT RETAIN' not in json.dumps(d)


def test_pasted_team_credential_assignment_omits_both_payloads():
    query='MCP_TEAM_TOKEN=example-credential-do-not-retain 연결이 안 돼'
    d=capture('search_academic_info',{'query':query},result(query),{'status':'evidence_available'})
    assert d['privacy']['private_body_omitted']
    assert 'example-credential-do-not-retain' not in json.dumps(d)


def record(path):
    t=Telemetry(path,capture_payloads=True,payload_max_rows=3)
    async def run():
        for i in range(5):
            async def good():
                r=result('복학 '+str(i));r['metrics'].update(cache_hit=i%2==0,server_version='test-sha')
                return r
            await t.observe('search_academic_info',good,arguments={'query':'복학 '+str(i)},experiment=i%2==0)
    asyncio.run(run());t.close()
    return t


def test_storage_cursor_filters_retention_and_metrics_are_independent(tmp_path):
    path=tmp_path/'events.db';record(path)
    d=read_requests(path,limit=2)
    assert d['matched']==3 and len(d['items'])==2 and d['next_before_id']
    assert d['capture']['enabled'] and d['capture']['retention_hours']==24
    older=read_requests(path,before_id=d['next_before_id'],limit=2)
    assert len(older['items'])==1
    assert not set(r['id'] for r in d['items'])&set(r['id']for r in older['items'])
    assert read_requests(path,traffic='experiment')['matched']==2
    assert read_requests(path,cache='hit')['matched']==2
    assert read_requests(path,q='복학 4')['matched']==1
    assert read_requests(path,q="%' OR 1=1 --")['matched']==0
    ident=d['items'][0]['observation_id'];detail=read_requests(path,detail_id=ident)
    assert detail['response']['metrics']['observation_id']==ident
    with sqlite3.connect(path)as db:
        assert db.execute("select count(*) from telemetry_events where kind='request'").fetchone()[0]==5
        db.execute('update request_details set ts=?',(time.time()-25*3600,))
    assert read_requests(path,hours=24)['matched']==0
    assert read_requests(path,hours=24,detail_id=ident)is None


def test_off_by_default_and_failure_payload_no_exception_message(tmp_path):
    path=tmp_path/'off.db';t=Telemetry(path)
    async def good():return result()
    asyncio.run(t.observe('search_academic_info',good,arguments={'query':'DO NOT RETAIN'}));t.close()
    assert read_requests(path)['matched']==0
    path=tmp_path/'error.db';t=Telemetry(path,capture_payloads=True)
    async def bad():raise RuntimeError('private endpoint and token')
    with pytest.raises(RuntimeError):asyncio.run(t.observe('search_academic_info',bad,arguments={'query':'복학 질문'}))
    t.close();row=read_requests(path)['items'][0];d=read_requests(path,detail_id=row['observation_id'])
    assert row['status']=='error' and d['response']['error_type']=='RuntimeError'
    assert row['server_version'] in ('local','unversioned') or len(row['server_version']) == 12
    assert 'private endpoint and token' not in json.dumps(d)


def test_detail_links_only_its_physical_api_trace(tmp_path):
    path=tmp_path/'events.db';t=Telemetry(path,capture_payloads=True)
    async def call():
        t.emit('api',{'stage':'embedding','model':'bge','status_code':503,'elapsed_ms':600})
        return result()
    r=asyncio.run(t.observe('search_academic_info',call,arguments={'query':'복학'}))
    t.emit('api',{'stage':'generation','model':'other-trace','status_code':200})
    t.close();d=read_requests(path,detail_id=r['metrics']['observation_id'])
    assert len(d['api_attempts'])==1
    assert d['api_attempts'][0]['stage']=='embedding' and d['api_attempts'][0]['status_code']==503


def test_owner_only_api_rejects_bad_filters_and_hides_payload_from_list(service,tmp_path,monkeypatch):
    path=tmp_path/'events.db';service.telemetry=record(path)
    monkeypatch.setattr('academic_mcp.server.build_service',lambda:service)
    monkeypatch.delenv('ANSWER_MODEL',raising=False)
    try:
        with TestClient(create_server().streamable_http_app())as client:
            for headers in [{},{'Authorization':'Bearer team-key'}]:
                assert client.get('/ops/api/requests',headers=headers).status_code==401
            h={'X-KU-Metrics-Access':'owner'}
            r=client.get('/ops/api/requests?limit=1',headers=h)
            assert r.status_code==200 and 'no-store' in r.headers['cache-control']
            row=r.json()['items'][0];assert 'response' not in row and 'request' not in row
            detail=client.get('/ops/api/requests?id='+row['observation_id'],headers=h)
            assert detail.status_code==200 and detail.json()['request']['query']=='복학 4'
            for query in ['limit=999','hours=nan','traffic=evil','before_id=-1','outcome=no','id=../../secret','q='+'a'*201]:
                assert client.get('/ops/api/requests?'+query,headers=h).status_code==400
            assert client.get('/ops/api/requests?id='+'f'*32,headers=h).status_code==404
    finally:service.close()


def test_bridge_forwards_only_request_filters_and_keeps_owner_key_private():
    from http.server import ThreadingHTTPServer
    import threading
    import httpx
    from academic_mcp.dashboard import make_handler
    requests=[]
    def upstream(request):
        requests.append(request)
        assert request.url.path=='/ops/api/requests'
        assert request.headers['Authorization']=='Bearer owner-only'
        assert request.url.params['q']=='복학 신청'
        return httpx.Response(200,json={'items':[],'matched':0})
    with httpx.Client(transport=httpx.MockTransport(upstream))as remote:
        server=ThreadingHTTPServer(('127.0.0.1',0),lambda*a:None);port=server.server_port
        server.RequestHandlerClass=make_handler(remote,'https://metrics.test','owner-only',port)
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        try:
            with httpx.Client(base_url=f'http://127.0.0.1:{port}')as client:
                r=client.get('/api/requests',params={'hours':'1','q':'복학 신청','outcome':'failure'})
                assert r.status_code==200 and 'owner-only' not in r.text
                assert requests[0].url.params['outcome']=='failure'
                assert client.get('/api/requests?token=evil').status_code==400
                assert client.get('/api/requests',headers={'Origin':'https://evil.test'}).status_code==403
        finally:server.shutdown();server.server_close();thread.join()
