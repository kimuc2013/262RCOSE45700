import asyncio
import json
import pytest
import httpx
from academic_mcp.live_stream import get_hub, StreamHub, encode, StreamResponse
from test_service import service  # noqa: F401
from academic_mcp.telemetry import Telemetry
from academic_mcp.dashboard_proxy import make_app


def test_commit_push_resync_and_bounded_clients(tmp_path):
    path=tmp_path/'events.db';t=Telemetry(path,capture_payloads=True)
    t.emit('request',{'tool':'search_academic_info','status':'found','cache_hit':True})
    t._queue.join()
    async def run():
        hub=get_hub(path);hub.interval=.01;hub.heartbeat=.05;hub.lifetime=.2;hub.max_clients=1
        sub=hub.subscribe();assert hub.subscribe() is None
        stream=hub.events(sub,1,5,'all','0123456789abcdef:4')
        assert await anext(stream)==b'retry: 1000\n\n'
        initial=await anext(stream);body=json.loads(initial.decode().split('data: ')[1])
        assert body['report']['groups']['all']['requests']==1
        assert body['stream']['recovered_from']=='0123456789abcdef:4'
        old=hub.generation
        t.emit('request',{'tool':'get_academic_calendar','status':'found'})
        await asyncio.to_thread(t._queue.join)
        assert hub.generation>old
        frame=await asyncio.wait_for(anext(stream),1)
        assert b'event: update' in frame
        assert json.loads(frame.decode().split('data: ')[1])['report']['groups']['all']['requests']==2
        await stream.aclose();assert not hub.clients
        sub=hub.subscribe();stream=hub.events(sub,1,5,'live')
        await anext(stream);frame=await anext(stream)
        assert list(json.loads(frame.decode().split('data: ')[1])['report']['groups'])==['live']
        await stream.aclose();assert not hub.clients
    try:asyncio.run(run())
    finally:t.close()


def test_frame_size_and_nan_bounds():
    with pytest.raises(ValueError):encode('update',{'large':'x'*(2*1024*1024)})
    with pytest.raises(ValueError):encode('update',{'bad':float('nan')})


def test_stream_close_before_first_body_releases_lease():
    async def run():
        hub=StreamHub('/unused');sub=hub.subscribe()
        async def body():
            yield b'never'
        response=StreamResponse(body(),on_close=lambda:hub.unsubscribe(sub))
        async def receive():return {'type':'http.disconnect'}
        async def send(message):raise RuntimeError('broken socket')
        with pytest.raises(Exception):
            await response({'type':'http','asgi':{'spec_version':'2.4'}},receive,send)
        assert not hub.clients
    asyncio.run(run())


def test_async_proxy_auth_filters_and_stream_forwarding():
    async def run():
        calls=[]
        async def upstream(request):
            calls.append(request)
            assert request.headers['authorization']=='Bearer private-key'
            return httpx.Response(200,content=b'event: snapshot\ndata: {"ok":true}\n\n',headers={'content-type':'text/event-stream'})
        async with httpx.AsyncClient(transport=httpx.MockTransport(upstream)) as remote:
            app=make_app(remote,'https://upstream.test','private-key',18815)
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://127.0.0.1:18815') as c:
                assert (await c.get('/ops/api/stream',headers={'Origin':'https://evil.test'})).status_code==403
                assert (await c.get('/ops/api/stream?token=secret')).status_code==400
                for _ in range(6):
                    r=await c.get('/ops/api/stream',headers={'Last-Event-ID':'0123456789abcdef:1'})
                    assert r.status_code==200 and 'snapshot' in r.text and 'private-key' not in r.text
                    assert r.headers['x-accel-buffering']=='no'
                assert len(calls)==6 and calls[-1].headers['last-event-id']=='0123456789abcdef:1'
    asyncio.run(run())


def test_real_http_sse_auth_commit_disconnect_and_reconnect(service,tmp_path,monkeypatch):
    import socket
    import uvicorn
    from academic_mcp.server import create_server
    path=tmp_path/'http-events.db';t=Telemetry(path,capture_payloads=True);service.telemetry=t
    t.emit('request',{'tool':'search_academic_info','status':'found'});t._queue.join()
    monkeypatch.setattr('academic_mcp.server.build_service',lambda:service)
    monkeypatch.delenv('ANSWER_MODEL',raising=False)
    async def run():
        sock=socket.socket();sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
        app=create_server(port=port).streamable_http_app();hub=get_hub(path);hub.interval=.02
        server=uvicorn.Server(uvicorn.Config(app,log_level='error'));task=asyncio.create_task(server.serve(sockets=[sock]))
        try:
            for _ in range(200):
                if server.started:break
                await asyncio.sleep(.01)
            async with httpx.AsyncClient(base_url=f'http://127.0.0.1:{port}',timeout=3) as c:
                for headers in ({},{'Authorization':'Bearer team-key'}):
                    assert (await c.get('/ops/api/stream',headers=headers)).status_code==401
                owner={'X-KU-Metrics-Access':'owner'}
                assert (await c.get('/ops/api/stream?traffic=invalid',headers=owner)).status_code==400
                assert (await c.get('/ops/api/stream',headers={**owner,'Last-Event-ID':'bad'})).status_code==400
                async with c.stream('GET','/ops/api/stream',headers=owner) as response:
                    assert response.status_code==200 and 'text/event-stream' in response.headers['content-type']
                    assert 'content-length' not in response.headers
                    lines=response.aiter_lines()
                    async def event():
                        while True:
                            line=await anext(lines)
                            if line.startswith('data: '):return json.loads(line[6:])
                    first=await event();assert first['report']['groups']['all']['requests']==1
                    cursor=first['stream']['cursor']
                    t.emit('request',{'tool':'get_academic_calendar','status':'found'})
                    update=await event();assert update['report']['groups']['all']['requests']==2
                for _ in range(100):
                    if not hub.clients:break
                    await asyncio.sleep(.01)
                assert not hub.clients
                async with c.stream('GET','/ops/api/stream',headers={**owner,'Last-Event-ID':cursor}) as response:
                    async for line in response.aiter_lines():
                        if line.startswith('data: '):
                            data=json.loads(line[6:]);assert data['stream']['recovered_from']==cursor
                            assert data['report']['groups']['all']['requests']==2;break
        finally:
            server.should_exit=True;await task;sock.close()
    try:asyncio.run(run())
    finally:service.close()
