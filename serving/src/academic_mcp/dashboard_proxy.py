"""Async loopback proxy: stream disconnects close upstream without leaking owner keys."""
import asyncio
from urllib.parse import unquote
import anyio
import httpx
from starlette.applications import Starlette
from starlette.responses import Response, JSONResponse
from starlette.routing import Route
from .live_metrics import HEADERS, dashboard_html
from .live_stream import StreamResponse


def make_app(client, upstream, token, port):
    hosts = {f'127.0.0.1:{port}', f'localhost:{port}'}
    queries, streams = asyncio.Semaphore(2), asyncio.Semaphore(4)

    def error(code, reason):
        return JSONResponse({'error': reason}, status_code=code, headers=HEADERS)

    async def handle(request):
        host, origin = request.headers.get('host'), request.headers.get('origin')
        if host not in hosts or (origin and origin not in {'http://'+h for h in hosts}):
            return error(403, 'invalid_origin')
        path, p = request.url.path, request.query_params
        if path in ('/', '/ops', '/ops/'):
            try:
                return Response(dashboard_html(), media_type='text/html', headers=HEADERS)
            except FileNotFoundError:
                return error(503, 'dashboard_not_built')
        if path.startswith('/ops/_next/'):
            from .dashboard_static import read_static
            file = read_static('_next/' + unquote(path.removeprefix('/ops/_next/')))
            return Response(file[0], media_type=file[1], headers=HEADERS) if file else error(404, 'not_found')
        path = path.removeprefix('/ops')
        if path not in ('/api/metrics', '/api/requests', '/api/stream'):
            return error(404, 'not_found')
        if p.get('hours', '1') not in ('.25', '0.25', '1', '24'):
            return error(400, 'invalid_window')
        if path != '/api/requests' and p.get('bucket_minutes', '5') not in ('1', '5', '15'):
            return error(400, 'invalid_bucket')
        allowed = ({'hours', 'traffic', 'tool', 'outcome', 'cache', 'q', 'before_id', 'limit', 'id'}
                   if path == '/api/requests' else {'hours', 'bucket_minutes', 'traffic'} if path == '/api/stream'
                   else {'hours', 'bucket_minutes'})
        if set(p)-allowed or len(str(p)) > 3000:
            return error(400, 'invalid_filter')
        headers = {'Authorization': 'Bearer '+token}
        if path == '/api/stream':
            if streams.locked():
                return error(429, 'stream_limit')
            await streams.acquire()
            headers['Accept-Encoding'] = 'identity'
            last_id = request.headers.get('last-event-id')
            if last_id:
                if len(last_id) > 128:
                    streams.release()
                    return error(400, 'invalid_cursor')
                headers['Last-Event-ID'] = last_id
            remote = None
            try:
                req = client.build_request('GET', upstream+'/ops'+path, params=dict(p), headers=headers,
                    timeout=httpx.Timeout(connect=10, read=25, write=10, pool=5))
                remote = await client.send(req, stream=True, follow_redirects=False)
                if remote.status_code != 200 or not remote.headers.get('content-type','').startswith('text/event-stream'):
                    status = remote.status_code if remote.status_code in (400,401,404,429,503) else 502
                    await remote.aclose(); streams.release()
                    return error(status, 'upstream_stream_unavailable')
            except BaseException as exc:
                if remote is not None:
                    with anyio.CancelScope(shield=True):
                        await remote.aclose()
                streams.release()
                if not isinstance(exc, httpx.HTTPError):
                    raise
                return error(502, 'upstream_unavailable')

            released = False
            async def cleanup():
                nonlocal released
                if released:
                    return
                released = True
                try:
                    with anyio.CancelScope(shield=True):
                        await remote.aclose()
                finally:
                    streams.release()
            async def body():
                try:
                    async for chunk in remote.aiter_bytes():
                        yield chunk
                except httpx.HTTPError:
                    return
                finally:
                    await cleanup()
            return StreamResponse(body(), media_type='text/event-stream',
                headers={**HEADERS, 'X-Accel-Buffering': 'no'}, on_close=cleanup)
        if queries.locked():
            return error(429, 'busy')
        await queries.acquire()
        try:
            params = dict(p)
            params.setdefault('hours', '1')
            if path == '/api/metrics':
                params.setdefault('bucket_minutes', '5')
            r = await client.get(upstream+'/ops'+path, params=params, headers=headers, timeout=10,
                                 follow_redirects=False)
            if r.status_code != 200:
                return error(r.status_code if r.status_code in (400,401,404,429,503) else 502, 'upstream_unavailable')
            return JSONResponse(r.json(), headers=HEADERS)
        except (httpx.HTTPError, ValueError):
            return error(502, 'upstream_unavailable')
        finally:
            queries.release()

    return Starlette(routes=[Route('/{path:path}', handle, methods=['GET'])])
