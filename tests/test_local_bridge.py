"""End-to-end tests for the claude_bridge provider and the aisbf-bridge client.

A real uvicorn server runs the CoderAI broker route; a real BridgeClient connects
to it with a fake backend (no claude CLI needed), and LocalBridgeProviderHandler
sends requests through the broker exactly as production does.
"""
import asyncio
import json
import socket
import time

import pytest
import pytest_asyncio
import uvicorn
from fastapi import FastAPI

from aisbf.config import ProviderConfig, config
from aisbf.coderai_broker import broker
from aisbf.providers import get_provider_handler, PROVIDER_HANDLERS, resolve_handler_class
from aisbf.providers.local_bridge import LocalBridgeProviderHandler
from aisbf.broker_types import is_broker_provider, is_cli_bridge
from aisbf.app.model_cache import _is_broker_only_coderai
import aisbf.routes.coderai_broker as broker_routes
from aisbf_bridge.backends import Backend, _openai_tools_to_anthropic
from aisbf_bridge.client import BridgeClient, build_ws_url

PROVIDER_ID = "claude_sub_test"
TOKEN = "bridge-test-token"
DELAY = 0.6
# A claude provider in bridge mode: the CLI runs on the user's machine via aisbf-bridge.
BRIDGE_CFG = {
    "id": PROVIDER_ID, "name": "Claude sub", "endpoint": "", "type": "claude",
    "api_key_required": False, "rate_limit": 0,
    "claude_config": {"bridge_mode": True},
    "coderai_config": {"registration_token": TOKEN},
}


class FakeBackend(Backend):
    name = "fake"

    def __init__(self):
        self.peak = 0
        self.active = 0

    async def list_models(self):
        return [{"id": "sonnet", "object": "model", "context_length": 200000}]

    async def chat(self, payload):
        self.active += 1
        self.peak = max(self.peak, self.active)
        try:
            await asyncio.sleep(DELAY)
        finally:
            self.active -= 1
        text = payload["messages"][-1]["content"]
        return {"id": "x", "object": "chat.completion", "model": payload["model"],
                "choices": [{"index": 0, "message": {"role": "assistant", "content": f"echo:{text}"},
                             "finish_reason": "stop"}]}

    async def chat_stream(self, payload):
        for word in ("a", "b", "c"):
            await asyncio.sleep(0.01)
            chunk = {"choices": [{"index": 0, "delta": {"content": word}}]}
            yield f"data: {json.dumps(chunk)}\n\n"
        yield "data: [DONE]\n\n"


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def patched(monkeypatch):
    def _validate(provider_id, presented_token, username=None):
        ok = provider_id == PROVIDER_ID and presented_token == TOKEN
        return ok, None, BRIDGE_CFG, None if ok else "Invalid registration token"

    async def _no_refresh(provider_id, user_id):
        return None

    monkeypatch.setattr(broker_routes, "validate_coderai_registration_token", _validate)
    monkeypatch.setattr(broker_routes, "_broker_refresh_models", _no_refresh)
    config.providers[PROVIDER_ID] = ProviderConfig(**BRIDGE_CFG)
    yield
    config.providers.pop(PROVIDER_ID, None)


@pytest_asyncio.fixture
async def server(patched):
    """uvicorn on the test's own event loop: the broker singleton is loop-bound."""
    app = FastAPI()
    app.include_router(broker_routes.router)
    port = _free_port()
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    task = asyncio.create_task(srv.serve())
    while not srv.started:
        await asyncio.sleep(0.02)
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        srv.should_exit = True
        await asyncio.wait_for(task, timeout=10)
        for session in await broker.list_sessions():
            await broker.unregister(session["session_id"])


async def _wait_connected(timeout=10):
    deadline = time.time() + timeout
    while time.time() < deadline:
        snap = await broker.get_session_snapshot(PROVIDER_ID, PROVIDER_ID)
        if snap and snap.get("connected"):
            return
        await asyncio.sleep(0.05)
    raise AssertionError("bridge never registered")


def test_bridge_mode_selects_broker_handler():
    assert "claude_bridge" not in PROVIDER_HANDLERS
    assert is_cli_bridge(BRIDGE_CFG) and is_broker_provider(BRIDGE_CFG)
    plain = {**BRIDGE_CFG, "claude_config": {"use_cli_mode": True}}
    assert not is_cli_bridge(plain) and not is_broker_provider(plain)
    assert is_broker_provider({"type": "coderai"})
    assert resolve_handler_class("claude", BRIDGE_CFG) is LocalBridgeProviderHandler
    assert resolve_handler_class("claude", plain).__name__ == "ClaudeProviderHandler"
    codex_bridge = {"type": "codex", "codex_config": {"bridge_mode": True}}
    assert is_cli_bridge(codex_bridge)
    assert resolve_handler_class("codex", codex_bridge) is LocalBridgeProviderHandler
    assert resolve_handler_class("codex", {"type": "codex"}).__name__ == "CodexProviderHandler"
    assert _is_broker_only_coderai(ProviderConfig(**BRIDGE_CFG))
    assert not _is_broker_only_coderai(ProviderConfig(**plain))


def test_handler_is_pinned_to_broker_mode():
    handler = LocalBridgeProviderHandler(
        "pinned", provider_config={"id": "pinned", "type": "claude", "claude_config": {"bridge_mode": True},
                                   "coderai_config": {"broker_mode": False, "transport": "http"}})
    assert handler._broker_mode and handler._broker_preferred
    assert handler._transport == "broker"


def test_ws_url():
    assert build_ws_url("https://h.example/base/", "p", "c", None) == \
        "wss://h.example/base/api/coderai/wss?provider_id=p&client_id=c"
    assert build_ws_url("http://h:8080", "p", "c", "alice") == \
        "ws://h:8080/api/u/alice/coderai/wss?provider_id=p&client_id=c&username=alice"


def test_tool_conversion():
    tools = [{"type": "function", "function": {"name": "f", "description": "d",
                                               "parameters": {"type": "object"}}}]
    assert _openai_tools_to_anthropic(tools) == [
        {"name": "f", "description": "d", "input_schema": {"type": "object"}}]


@pytest.mark.asyncio
async def test_end_to_end_parallel_and_streaming(server):
    backend = FakeBackend()
    client = BridgeClient(backend, server, PROVIDER_ID, TOKEN, max_concurrency=8)
    task = asyncio.create_task(client.run_forever())
    try:
        await _wait_connected()
        handler = get_provider_handler(PROVIDER_ID)
        assert isinstance(handler, LocalBridgeProviderHandler)

        models = await handler.get_models()
        assert [m.id for m in models] == ["sonnet"]

        # Parallel non-streaming requests must overlap, not serialize.
        n = 6
        started = time.monotonic()
        results = await asyncio.gather(*[
            handler.handle_request("sonnet", [{"role": "user", "content": f"q{i}"}])
            for i in range(n)
        ])
        elapsed = time.monotonic() - started
        assert [r["choices"][0]["message"]["content"] for r in results] == [f"echo:q{i}" for i in range(n)]
        assert backend.peak == n
        assert elapsed < DELAY * 2, f"requests serialized: {elapsed:.2f}s"

        # Streaming, several at once.
        async def collect():
            stream = await handler.handle_request("sonnet", [{"role": "user", "content": "s"}], stream=True)
            return b"".join([chunk async for chunk in stream]).decode()

        bodies = await asyncio.gather(*[collect() for _ in range(3)])
        for body in bodies:
            assert body.count("data: ") == 4 and body.endswith("data: [DONE]\n\n")
    finally:
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task


@pytest.mark.asyncio
async def test_concurrency_cap_queues_locally(server):
    backend = FakeBackend()
    client = BridgeClient(backend, server, PROVIDER_ID, TOKEN, max_concurrency=2)
    task = asyncio.create_task(client.run_forever())
    try:
        await _wait_connected()
        handler = get_provider_handler(PROVIDER_ID)
        await asyncio.gather(*[
            handler.handle_request("sonnet", [{"role": "user", "content": "x"}]) for _ in range(5)
        ])
        assert backend.peak == 2
    finally:
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task


@pytest.mark.asyncio
async def test_bad_token_is_rejected(server):
    client = BridgeClient(FakeBackend(), server, PROVIDER_ID, "wrong")
    with pytest.raises(Exception):
        await asyncio.wait_for(client._session(), timeout=10)
