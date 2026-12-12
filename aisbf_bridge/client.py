"""
Copyleft (C) 2026 Stefy Lanza <stefy@nexlab.net>

AISBF - AI Service Broker Framework || AI Should Be Free

aisbf-bridge WSS client.  Speaks the CoderAI broker protocol
(see aisbf/routes/coderai_broker.py):

  -> {"op": "register", "payload": {...}}          first frame, must be register
  <- {"event": "registered", "status": "ok", ...}
  <- {"op": "chat.completions" | "models.list" | "capabilities", "request_id", "payload"}
  -> {"request_id", "status": "ok", "payload": {...}}                 non-streaming reply
  -> {"request_id", "status": "ok", "event": "chunk", "payload": {"chunk": "data: ...\\n\\n"}}
  -> {"request_id", "status": "ok", "event": "done", "payload": {}}  end of stream
  -> {"request_id", "status": "error", "error": "..."}               failure
  -> {"op": "heartbeat"} every HEARTBEAT_SECONDS                      keeps the session alive

Concurrency: the receive loop never awaits request work.  Every request runs
in its own task, bounded by --max-concurrency (excess requests wait on a
semaphore, locally, without blocking the socket).  Outgoing frames go through
a single writer task fed by a queue, so a slow stream never delays heartbeats
or other requests' frames and frames from one stream stay in order.

This program is free software: you can redistribute it and/or modify
it under the terms of the GNU General Public License as published by
the Free Software Foundation, either version 3 of the License, or
(at your option) any later version.

This program is distributed in the hope that it will be useful,
but WITHOUT ANY WARRANTY; without even the implied warranty of
MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
GNU General Public License for more details.

You should have received a copy of the GNU General Public License
along with this program.  If not, see <https://www.gnu.org/licenses/>.
"""
import asyncio
import contextlib
import json
import logging
import platform
import random
import socket
import time
import uuid
from typing import Any, Dict, Optional, Set
from urllib.parse import urlencode, urlparse

from . import __version__
from .backends import Backend

logger = logging.getLogger('aisbf_bridge')

HEARTBEAT_SECONDS = 20          # server session TTL is 90 s, refreshed by heartbeats
RECONNECT_MIN_SECONDS = 1.0
RECONNECT_MAX_SECONDS = 60.0


def build_ws_url(server: str, provider_id: str, client_id: str,
                 username: Optional[str]) -> str:
    """
    Map the AISBF base URL to the broker endpoint.

    username=None connects to the global (admin-owned) provider endpoint;
    a username connects to that user's own provider.
    """
    parsed = urlparse(server.rstrip('/'))
    scheme = {'https': 'wss', 'http': 'ws'}.get(parsed.scheme, parsed.scheme or 'wss')
    base = parsed._replace(scheme=scheme).geturl().rstrip('/')
    path = f'/api/u/{username}/coderai/wss' if username else '/api/coderai/wss'
    query = {'provider_id': provider_id, 'client_id': client_id}
    if username:
        query['username'] = username
    return f'{base}{path}?{urlencode(query)}'


class BridgeClient:
    def __init__(self, backend: Backend, server: str, provider_id: str, token: str,
                 client_id: Optional[str] = None, username: Optional[str] = None,
                 max_concurrency: int = 4, insecure: bool = False):
        self.backend = backend
        self.server = server
        self.provider_id = provider_id
        self.token = token
        self.client_id = client_id or provider_id
        self.username = username
        self.max_concurrency = max(1, int(max_concurrency))
        self.insecure = insecure
        self._sem = asyncio.Semaphore(self.max_concurrency)
        self._tasks: Set[asyncio.Task] = set()
        self._out: Optional[asyncio.Queue] = None
        self._active = 0

    # ── framing ────────────────────────────────────────────────────────────
    def _send(self, frame: Dict[str, Any]) -> None:
        """Queue a frame for the writer task (never blocks the caller)."""
        if self._out is not None:
            frame.setdefault('v', 1)
            self._out.put_nowait(json.dumps(frame, separators=(',', ':')))

    async def _writer(self, ws) -> None:
        while True:
            data = await self._out.get()
            await ws.send(data)

    async def _heartbeat(self) -> None:
        while True:
            await asyncio.sleep(HEARTBEAT_SECONDS)
            self._send({'op': 'heartbeat', 'request_id': f'hb_{uuid.uuid4().hex[:12]}',
                        'payload': {'active_requests': self._active,
                                    'max_concurrency': self.max_concurrency}})

    def _register_frame(self) -> Dict[str, Any]:
        return {
            'op': 'register',
            'request_id': f'reg_{uuid.uuid4().hex[:12]}',
            'payload': {
                'registration_token': self.token,
                'transport': 'bridge',
                'endpoint': f'aisbf-bridge/{self.backend.name}@{socket.gethostname()}',
                'capabilities': {**self.backend.capabilities(),
                                 'max_concurrency': self.max_concurrency},
                'hardware': {},
                'bridge': {
                    **self.backend.describe(),
                    'bridge_version': __version__,
                    'platform': platform.platform(),
                    'host': socket.gethostname(),
                },
            },
        }

    # ── request handling ───────────────────────────────────────────────────
    def _dispatch(self, message: Dict[str, Any]) -> None:
        op = message.get('op')
        request_id = message.get('request_id')
        if not op or not request_id:
            return  # heartbeat acks, registered events, etc.
        task = asyncio.create_task(self._handle(op, request_id, message.get('payload') or {}))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _handle(self, op: str, request_id: str, payload: Dict[str, Any]) -> None:
        started = time.monotonic()
        try:
            if op == 'models.list':
                self._send({'request_id': request_id, 'status': 'ok',
                            'payload': {'object': 'list', 'data': await self.backend.list_models()}})
            elif op == 'capabilities':
                self._send({'request_id': request_id, 'status': 'ok',
                            'payload': self.backend.capabilities()})
            elif op == 'register':
                self._send({'request_id': request_id, 'status': 'ok',
                            'payload': {'client_id': self.client_id}})
            elif op == 'chat.completions':
                async with self._sem:
                    self._active += 1
                    try:
                        if payload.get('stream'):
                            async for sse in self.backend.chat_stream(payload):
                                self._send({'request_id': request_id, 'status': 'ok',
                                            'event': 'chunk', 'payload': {'chunk': sse}})
                            self._send({'request_id': request_id, 'status': 'ok',
                                        'event': 'done', 'payload': {}})
                        else:
                            result = await self.backend.chat(payload)
                            self._send({'request_id': request_id, 'status': 'ok', 'payload': result})
                    finally:
                        self._active -= 1
                logger.info('%s %s model=%s stream=%s done in %.1fs', op, request_id,
                            payload.get('model'), bool(payload.get('stream')),
                            time.monotonic() - started)
            else:
                self._send({'request_id': request_id, 'status': 'error',
                            'error': f'aisbf-bridge: unsupported op {op!r}'})
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.exception('%s %s failed', op, request_id)
            frame = {'request_id': request_id, 'status': 'error', 'error': f'aisbf-bridge: {exc}'}
            if op == 'chat.completions' and payload.get('stream'):
                # Terminates the server-side stream consumer, which raises the error.
                frame['event'] = 'done'
            self._send(frame)

    # ── connection lifecycle ───────────────────────────────────────────────
    async def _session(self) -> None:
        import websockets

        url = build_ws_url(self.server, self.provider_id, self.client_id, self.username)
        headers = {
            'x-coderai-provider-id': self.provider_id,
            'x-coderai-client-id': self.client_id,
            'x-coderai-registration-token': self.token,
        }
        if self.username:
            headers['x-coderai-username'] = self.username
        kwargs: Dict[str, Any] = {'max_size': None, 'ping_interval': 20, 'ping_timeout': 60,
                                  'open_timeout': 30}
        if self.insecure and url.startswith('wss://'):
            import ssl
            ctx = ssl.create_default_context()
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE
            kwargs['ssl'] = ctx
        try:
            connect = websockets.connect(url, additional_headers=headers, **kwargs)
        except TypeError:  # websockets < 14
            connect = websockets.connect(url, extra_headers=headers, **kwargs)

        logger.info('connecting to %s', url.split('?')[0])
        async with connect as ws:
            await ws.send(json.dumps(self._register_frame()))
            reply = json.loads(await asyncio.wait_for(ws.recv(), timeout=30))
            if reply.get('status') == 'error' or not reply.get('accepted', reply.get('event') == 'registered'):
                raise RuntimeError(f"registration rejected: {reply.get('error') or reply}")
            logger.info('registered provider=%s client=%s session=%s (max %d parallel requests)',
                        self.provider_id, self.client_id, reply.get('session_id'),
                        self.max_concurrency)
            self._out = asyncio.Queue()
            writer = asyncio.create_task(self._writer(ws))
            heartbeat = asyncio.create_task(self._heartbeat())
            try:
                async for raw in ws:
                    if isinstance(raw, bytes):
                        raw = raw.decode('utf-8')
                    try:
                        message = json.loads(raw)
                    except json.JSONDecodeError:
                        continue
                    self._dispatch(message)
                    if writer.done():
                        writer.result()  # surface send errors
            finally:
                for task in (writer, heartbeat, *self._tasks):
                    task.cancel()
                for task in (writer, heartbeat, *list(self._tasks)):
                    with contextlib.suppress(BaseException):
                        await task
                self._tasks.clear()
                self._out = None

    async def run_forever(self) -> None:
        delay = RECONNECT_MIN_SECONDS
        while True:
            started = time.monotonic()
            try:
                await self._session()
                logger.warning('connection closed by server')
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning('connection failed: %s', exc)
                status = getattr(getattr(exc, 'response', None), 'status_code', None) \
                    or getattr(exc, 'status_code', None)
                if status in (401, 403):
                    logger.error('server refused the registration token; check --provider-id, '
                                 '--token and --username')
            # Reset backoff after a session that stayed up for a while.
            if time.monotonic() - started > 60:
                delay = RECONNECT_MIN_SECONDS
            sleep_for = delay * (0.5 + random.random())
            logger.info('reconnecting in %.1fs', sleep_for)
            await asyncio.sleep(sleep_for)
            delay = min(delay * 2, RECONNECT_MAX_SECONDS)
