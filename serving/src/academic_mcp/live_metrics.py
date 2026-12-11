"""Owner-gated metrics routes. Public edge authenticates, private backend verifies its marker."""
import asyncio
import sqlite3
import re
import time

from starlette.responses import HTMLResponse, JSONResponse, Response
from .metrics import read_report

HEADERS = {'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff',
    'Referrer-Policy': 'no-referrer', 'X-Frame-Options': 'DENY',
    'Content-Security-Policy': "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; connect-src 'self'; img-src 'self' data:; frame-ancestors 'none'; form-action 'none'"}


def dashboard_html(local=False):
    from .dashboard_static import read_static
    exported = read_static('index.html')
    if exported is None:
        raise FileNotFoundError('Build serving/dashboard-next before running the dashboard')
    return exported[0].decode('utf-8')


class MetricsReader:
    def __init__(self, path, *, ttl=5):
        self.path, self.ttl = path, ttl
        self.cache = {}
        self.lock = asyncio.Lock()

    async def get(self, hours, bucket_minutes=5):
        async with self.lock:
            key=(hours,bucket_minutes)
            cached = self.cache.get(key)
            if cached and time.monotonic()-cached[0] < self.ttl:
                return cached[1]
            # Analytics does not occupy MCP request slots or block its event loop.
            report = await asyncio.to_thread(read_report, self.path, hours, include_series=True, bucket_minutes=bucket_minutes)
            self.cache[key] = (time.monotonic(), report)
            return report


def register_routes(mcp, path):
    reader = MetricsReader(path)
    from .live_stream import get_hub, StreamResponse
    hub = get_hub(path)

    @mcp.custom_route('/ops', methods=['GET'])
    @mcp.custom_route('/ops/', methods=['GET'])
    async def page(request):
        # This shell contains no metrics or credentials. API requires owner auth.
        try:
            return HTMLResponse(dashboard_html(), headers=HEADERS)
        except FileNotFoundError:
            return JSONResponse({'error': 'dashboard_not_built'}, status_code=503, headers=HEADERS)

    @mcp.custom_route('/ops/_next/{asset:path}', methods=['GET'])
    async def assets(request):
        from .dashboard_static import read_static
        file = read_static('_next/' + request.path_params['asset'])
        if file is None:
            return JSONResponse({'error': 'not_found'}, status_code=404, headers=HEADERS)
        return Response(file[0], media_type=file[1], headers=HEADERS)

    @mcp.custom_route('/ops/api/metrics', methods=['GET'])
    async def metrics(request):
        # The backend is loopback/private Docker network only. Caddy strips this
        # header on other routes and sets it only AFTER matching the owner key.
        if request.headers.get('x-ku-metrics-access') != 'owner':
            return JSONResponse({'error': 'unauthorized'}, status_code=401, headers=HEADERS)
        try:
            hours = float(request.query_params.get('hours', '1'))
        except ValueError:
            hours = 0
        try:
            bucket_minutes=int(request.query_params.get('bucket_minutes','5'))
        except ValueError:
            bucket_minutes=0
        if hours not in (.25, 1, 24):
            return JSONResponse({'error': 'invalid_window'}, status_code=400, headers=HEADERS)
        try:
            if bucket_minutes not in (1,5,15):
                return JSONResponse({'error':'invalid_bucket'},status_code=400,headers=HEADERS)
            report = await reader.get(hours,bucket_minutes)
        except (sqlite3.Error, OSError):
            return JSONResponse({'error': 'metrics_not_ready'}, status_code=503, headers=HEADERS)
        return JSONResponse(report, headers=HEADERS)

    @mcp.custom_route('/ops/api/requests', methods=['GET'])
    async def requests(request):
        if request.headers.get('x-ku-metrics-access') != 'owner':
            return JSONResponse({'error': 'unauthorized'}, status_code=401, headers=HEADERS)
        from .request_log import read_requests
        p = request.query_params
        try:
            detail_id = p.get('id')
            result = await asyncio.wait_for(asyncio.to_thread(read_requests, path,
                hours=float(p.get('hours', '1')), traffic=p.get('traffic', 'all'),
                tool=p.get('tool', 'all'), outcome=p.get('outcome', 'all'),
                cache=p.get('cache', 'all'), q=p.get('q', ''),
                before_id=int(p['before_id']) if 'before_id' in p else None,
                limit=int(p.get('limit', '50')), detail_id=detail_id), timeout=3)
        except (ValueError, OverflowError):
            return JSONResponse({'error': 'invalid_filter'}, status_code=400, headers=HEADERS)
        except (sqlite3.Error, OSError, asyncio.TimeoutError):
            return JSONResponse({'error': 'request_log_not_ready'}, status_code=503, headers=HEADERS)
        if result is None:
            return JSONResponse({'error': 'not_found_or_expired'}, status_code=404, headers=HEADERS)
        return JSONResponse(result, headers=HEADERS)

    @mcp.custom_route('/ops/api/stream', methods=['GET'])
    async def stream(request):
        if request.headers.get('x-ku-metrics-access') != 'owner':
            return JSONResponse({'error': 'unauthorized'}, status_code=401, headers=HEADERS)
        p = request.query_params
        try:
            if set(p) - {'hours', 'bucket_minutes', 'traffic'}:
                raise ValueError()
            hours, bucket = float(p.get('hours', '1')), int(p.get('bucket_minutes', '5'))
            traffic = p.get('traffic', 'all')
            if hours not in (.25, 1, 24) or bucket not in (1, 5, 15) or traffic not in ('all', 'live', 'experiment'):
                raise ValueError()
            last_id = request.headers.get('last-event-id', '')
            if last_id and not re.fullmatch(r'[0-9a-f]{16}:\d{1,20}', last_id):
                raise ValueError()
        except (ValueError, OverflowError):
            return JSONResponse({'error': 'invalid_stream_filter'}, status_code=400, headers=HEADERS)
        sub = hub.subscribe()
        if sub is None:
            return JSONResponse({'error': 'stream_limit'}, status_code=429, headers=HEADERS)
        return StreamResponse(hub.events(sub, hours, bucket, traffic, last_id),
            media_type='text/event-stream', headers={**HEADERS, 'X-Accel-Buffering': 'no'},
            on_close=lambda: hub.unsubscribe(sub))
