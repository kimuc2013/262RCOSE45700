"""Owner-only, bounded latest-state SSE. Durable metrics remain the source of truth."""
import asyncio
from dataclasses import dataclass
import json
from pathlib import Path
import sqlite3
import threading
import time
import uuid
import weakref

_HUBS = weakref.WeakValueDictionary()
_REGISTRY_LOCK = threading.Lock()


@dataclass(eq=False)
class Subscription:
    loop: object
    event: asyncio.Event


class StreamHub:
    def __init__(self, path, *, max_clients=32, interval=1.0, heartbeat=15.0, lifetime=60.0):
        self.path = str(Path(path).resolve())
        self.max_clients, self.interval = max_clients, interval
        self.heartbeat, self.lifetime = heartbeat, lifetime
        self.epoch = uuid.uuid4().hex[:16]
        self.generation = 0
        self.clients = set()
        self.guard = threading.Lock()
        self.cache = {}
        self.reader_lock = asyncio.Lock()

    def subscribe(self):
        with self.guard:
            if len(self.clients) >= self.max_clients:
                return None
            sub = Subscription(asyncio.get_running_loop(), asyncio.Event())
            self.clients.add(sub)
            return sub

    def unsubscribe(self, sub):
        with self.guard:
            self.clients.discard(sub)

    def notify(self):
        # No per-event queue: slow viewers receive the latest durable snapshot.
        with self.guard:
            self.generation += 1
            clients = tuple(self.clients)
        for sub in clients:
            try:
                sub.loop.call_soon_threadsafe(sub.event.set)
            except RuntimeError:
                self.unsubscribe(sub)

    async def snapshot(self, hours, bucket, traffic):
        key = (hours, bucket, traffic)
        async with self.reader_lock:
            cached = self.cache.get(key)
            now = time.monotonic()
            if cached and (now-cached[0] < self.interval or
                           (cached[1] == self.generation and now-cached[0] < self.heartbeat)):
                return cached[2]
            generation = self.generation
            from .metrics import read_report
            from .request_log import read_requests
            report, requests = await asyncio.gather(
                asyncio.to_thread(read_report, self.path, hours, include_series=True,
                                  bucket_minutes=bucket, group=traffic),
                asyncio.to_thread(read_requests, self.path, hours=hours, traffic=traffic, limit=50))
            data = {'report': report, 'requests': requests,
                    'stream': {'cursor': f'{self.epoch}:{generation}', 'generation': generation,
                               'transport': 'sse', 'mode': 'latest_committed_snapshot',
                               'resync': True, 'max_requests': 50}}
            self.cache[key] = (time.monotonic(), generation, data)
            return data

    async def events(self, sub, hours, bucket, traffic, last_event_id=''):
        started = time.monotonic()
        last_generation = -1
        last_snapshot = started-self.heartbeat
        first = True
        try:
            yield b'retry: 1000\n\n'
            while time.monotonic()-started < self.lifetime:
                changed = self.generation != last_generation
                if first or changed or time.monotonic()-last_snapshot >= self.heartbeat:
                    await asyncio.sleep(max(0, self.interval-(time.monotonic()-last_snapshot)))
                    sub.event.clear()
                    try:
                        data = await self.snapshot(hours, bucket, traffic)
                        body = dict(data, stream={**data['stream'],
                            'recovered_from': last_event_id if first and last_event_id else None})
                        yield encode('snapshot' if first else 'update', body, data['stream']['cursor'])
                        last_generation = data['stream']['generation']
                        first = False
                    except ValueError:
                        yield encode('status', {'state': 'invalid_snapshot'})
                        return
                    except (sqlite3.Error, OSError):
                        yield encode('status', {'state': 'waiting_for_metrics'})
                        last_generation = self.generation
                    last_snapshot = time.monotonic()
                if self.generation != last_generation:
                    continue
                remaining = self.lifetime-(time.monotonic()-started)
                if remaining <= 0:
                    break
                try:
                    await asyncio.wait_for(sub.event.wait(), min(self.heartbeat, remaining))
                except asyncio.TimeoutError:
                    yield encode('heartbeat', {'at': time.time()})
            yield encode('reconnect', {'reason': 'renew_authorization'})
        finally:
            self.unsubscribe(sub)


def encode(event, data, ident=None):
    payload = json.dumps(data, ensure_ascii=False, separators=(',', ':'), allow_nan=False)
    if len(payload.encode()) > 2*1024*1024:
        raise ValueError('stream_snapshot_too_large')
    return ((f'id: {ident}\n' if ident else '') + f'event: {event}\ndata: {payload}\n\n').encode()


def get_hub(path):
    key = str(Path(path).resolve())
    with _REGISTRY_LOCK:
        hub = _HUBS.get(key)
        if hub is None:
            hub = StreamHub(key)
            _HUBS[key] = hub
        return hub


def notify_commit(path):
    with _REGISTRY_LOCK:
        hub = _HUBS.get(str(Path(path).resolve()))
    if hub is not None:
        hub.notify()


from starlette.responses import StreamingResponse
import anyio


class StreamResponse(StreamingResponse):
    """Bound socket backpressure and release leases even before the first chunk."""
    def __init__(self, *args, on_close=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.on_close = on_close

    async def __call__(self, scope, receive, send):
        import inspect
        async def bounded_send(message):
            await asyncio.wait_for(send(message), timeout=10)
        try:
            await super().__call__(scope, receive, bounded_send)
        finally:
            with anyio.CancelScope(shield=True):
                try:
                    close = getattr(self.body_iterator, 'aclose', None)
                    if close is not None:
                        await close()
                finally:
                    if self.on_close is not None:
                        result = self.on_close()
                        if inspect.isawaitable(result):
                            await result
