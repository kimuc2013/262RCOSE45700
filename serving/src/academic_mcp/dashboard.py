"""Loopback-only live dashboard bridge. Owner credential never enters the browser."""
import argparse
import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit, parse_qs
import threading

import httpx
from .live_metrics import dashboard_html, HEADERS


def make_handler(client, upstream, token, port):
    slots = threading.BoundedSemaphore(2)
    hosts = {f'127.0.0.1:{port}', f'localhost:{port}'}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def reply(self, status, body, content_type='application/json'):
            self.send_response(status)
            for k, v in HEADERS.items():
                self.send_header(k, v)
            self.send_header('Content-Type', content_type)
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

        def do_GET(self):
            host = self.headers.get('Host')
            origin = self.headers.get('Origin')
            if host not in hosts or (origin and origin not in {'http://'+h for h in hosts}):
                return self.reply(403, b'{"error":"invalid_origin"}')
            url = urlsplit(self.path)
            if url.path in ('/', '/ops', '/ops/'):
                try:
                    page = dashboard_html(local=True).encode()
                except FileNotFoundError:
                    return self.reply(503, b'{"error":"dashboard_not_built"}')
                return self.reply(200, page, 'text/html; charset=utf-8')
            if url.path.startswith('/ops/_next/'):
                from .dashboard_static import read_static
                from urllib.parse import unquote
                file = read_static('_next/' + unquote(url.path.removeprefix('/ops/_next/')))
                if file is None:
                    return self.reply(404, b'{"error":"not_found"}')
                return self.reply(200, file[0], file[1])
            if url.path.startswith('/ops/api/'):
                url = url._replace(path=url.path.removeprefix('/ops'))
            if url.path not in ('/api/metrics', '/api/requests'):
                return self.reply(404, b'{"error":"not_found"}')
            query = parse_qs(url.query)
            hours = query.get('hours', ['1'])[0]
            bucket_minutes=query.get('bucket_minutes',['5'])[0]
            if hours not in ('.25', '0.25', '1', '24'):
                return self.reply(400, b'{"error":"invalid_window"}')
            if url.path == '/api/metrics' and bucket_minutes not in ('1','5','15'):
                return self.reply(400,b'{"error":"invalid_bucket"}')
            if url.path == '/api/requests':
                allowed = {'hours','traffic','tool','outcome','cache','q','before_id','limit','id'}
                if set(query) - allowed or len(url.query) > 3000:
                    return self.reply(400,b'{"error":"invalid_filter"}')
                params = {k: v[0] for k, v in query.items()}
                params.setdefault('hours', hours)
            else:
                params = {'hours': hours,'bucket_minutes':bucket_minutes}
            if not slots.acquire(blocking=False):
                return self.reply(429, b'{"error":"busy"}')
            try:
                response = client.get(upstream+'/ops'+url.path, params=params,
                    headers={'Authorization': 'Bearer '+token}, timeout=10, follow_redirects=False)
                if response.status_code != 200:
                    return self.reply(response.status_code if response.status_code in (400, 401, 404, 429, 503) else 502,
                                      b'{"error":"upstream_unavailable"}')
                data = response.json()
                return self.reply(200, json.dumps(data, ensure_ascii=False).encode())
            except (httpx.HTTPError, ValueError):
                return self.reply(502, b'{"error":"upstream_unavailable"}')
            finally:
                slots.release()
    return Handler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=18711)
    args = parser.parse_args()
    token = os.getenv('MCP_OWNER_TOKEN') or os.getenv('MCP_DEMO_TOKEN')
    url = os.getenv('MCP_URL', '')
    parsed = urlsplit(url)
    if not token or parsed.scheme != 'https' or not parsed.hostname or parsed.username or parsed.password:
        parser.error('Set HTTPS MCP_URL and private MCP_OWNER_TOKEN (or MCP_DEMO_TOKEN)')
    if not 1024 <= args.port <= 65535:
        parser.error('Invalid port')
    upstream = parsed.scheme+'://'+parsed.netloc
    async def serve():
        import asyncio
        import uvicorn
        from .dashboard_proxy import make_app
        async with httpx.AsyncClient() as client:
            app = make_app(client, upstream, token, args.port)
            print(f'Live dashboard: http://127.0.0.1:{args.port}/ops/', flush=True)
            await uvicorn.Server(uvicorn.Config(app, host='127.0.0.1', port=args.port,
                log_level='warning', access_log=False)).serve()
    import asyncio
    asyncio.run(serve())


if __name__ == '__main__':
    main()
