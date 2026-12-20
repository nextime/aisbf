"""
Copyright (C) 2026 Stefy Lanza <stefy@nexlab.net>

AISBF - AI Service Broker Framework || AI Should Be Free

An upstream that rejects aisbf's stored credentials (HTTP 401/403) must not
produce a 500/503 loop. It puts the provider in ``needs_reauth``: the client
gets 424 provider_credentials_invalid, the three-strike cooldown is not
involved, upstream is not called again until the credentials change, /health
shows it, and rotations skip the provider. Other upstream errors map to
502/504/pass-through instead of a blanket 500.
"""

import time
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

import aisbf.handlers as handlers_mod
import aisbf.providers.base as base_mod
from aisbf.config import config, ProviderConfig, RotationConfig
from aisbf.handlers import RequestHandler, RotationHandler
from aisbf.providers.base import BaseProviderHandler


class UpstreamError(Exception):
    """Shape of an openai/httpx status error: carries status_code."""

    def __init__(self, status_code, message="upstream error"):
        super().__init__(f"Error code: {status_code} - {message}")
        self.status_code = status_code


class FakeProvider(BaseProviderHandler):
    """Behaves like kilo: on an upstream error it calls record_failure() inside
    its own except block, then re-raises."""

    calls = {}
    behaviour = {}

    def __init__(self, provider_id, api_key=None, user_id=None):
        super().__init__(provider_id, api_key, user_id=user_id)

    async def handle_request(self, model, messages, **kwargs):
        FakeProvider.calls[self.provider_id] = FakeProvider.calls.get(self.provider_id, 0) + 1
        outcome = FakeProvider.behaviour.get(self.provider_id)
        try:
            if isinstance(outcome, BaseException):
                raise outcome
            self.record_success()
            return {
                "id": "x", "object": "chat.completion", "created": 0, "model": model,
                "choices": [{"index": 0, "message": {"role": "assistant", "content": "ok"}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
            }
        except Exception:
            self.record_failure()
            raise


def _reset():
    reset = getattr(base_mod, "reset_needs_reauth_state", None)
    if reset:
        reset()


@pytest.fixture
def env(monkeypatch, tmp_path):
    monkeypatch.setattr(base_mod, "NEEDS_REAUTH_STATE_FILE", str(tmp_path / "needs_reauth.json"), raising=False)
    _reset()
    FakeProvider.calls = {}
    FakeProvider.behaviour = {}

    def add_provider(pid, api_key="stored-key"):
        monkeypatch.setitem(config.providers, pid, ProviderConfig(
            id=pid, name=pid, type="openai", endpoint="http://upstream.invalid/v1",
            api_key_required=False, api_key=api_key,
        ))
        monkeypatch.setitem(config.error_tracking, pid, {"failures": 0, "last_failure": None, "disabled_until": None})

    def fake_get_provider_handler(provider_id, api_key=None, user_id=None):
        return FakeProvider(provider_id, api_key=config.providers[provider_id].api_key, user_id=user_id)

    monkeypatch.setattr(handlers_mod, "get_provider_handler", fake_get_provider_handler)
    yield SimpleNamespace(add_provider=add_provider)
    _reset()


def _request():
    return SimpleNamespace(headers={}, state=SimpleNamespace(), client=SimpleNamespace(host="127.0.0.1"),
                           url=SimpleNamespace(path="/api/v1/chat/completions"))


async def _chat(pid):
    rh = RequestHandler()
    return await rh.handle_chat_completion(_request(), pid, {
        "model": f"{pid}/m1", "messages": [{"role": "user", "content": "hi"}], "stream": False,
    })


@pytest.mark.asyncio
async def test_upstream_401_answers_424_provider_credentials_invalid(env):
    env.add_provider("dead-a")
    FakeProvider.behaviour["dead-a"] = UpstreamError(401, "INVALID_TOKEN")
    with pytest.raises(HTTPException) as ei:
        await _chat("dead-a")
    assert ei.value.status_code == 424
    assert ei.value.detail == {
        "error": {
            "type": "provider_auth_error",
            "code": "provider_credentials_invalid",
            "provider": "dead-a",
            "message": "The upstream provider rejected aisbf's stored credentials. An aisbf administrator "
                       "must re-authenticate this provider. Retrying will not help.",
        }
    }


@pytest.mark.asyncio
async def test_upstream_403_also_means_needs_reauth(env):
    env.add_provider("dead-403")
    FakeProvider.behaviour["dead-403"] = UpstreamError(403, "forbidden")
    with pytest.raises(HTTPException) as ei:
        await _chat("dead-403")
    assert ei.value.status_code == 424


@pytest.mark.asyncio
async def test_repeated_401_never_cooldown_and_upstream_not_called_again(env):
    env.add_provider("dead-b")
    FakeProvider.behaviour["dead-b"] = UpstreamError(401, "INVALID_TOKEN")
    statuses = []
    for _ in range(6):
        with pytest.raises(HTTPException) as ei:
            await _chat("dead-b")
        statuses.append(ei.value.status_code)
    assert statuses == [424] * 6
    # Only the first request reached upstream; the other five were answered locally.
    assert FakeProvider.calls.get("dead-b") == 1
    # Never entered the three-strike cooldown.
    assert config.error_tracking["dead-b"]["failures"] == 0
    assert not config.error_tracking["dead-b"]["disabled_until"]


@pytest.mark.asyncio
async def test_needs_reauth_ends_when_credentials_change(env):
    env.add_provider("dead-c", api_key="old-key")
    FakeProvider.behaviour["dead-c"] = UpstreamError(401)
    with pytest.raises(HTTPException):
        await _chat("dead-c")
    # Administrator re-authenticates: new stored key, upstream now accepts it.
    config.providers["dead-c"].api_key = "new-key"
    FakeProvider.behaviour["dead-c"] = None
    result = await _chat("dead-c")
    assert result["choices"][0]["message"]["content"] == "ok"
    assert FakeProvider.calls["dead-c"] == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("upstream_status,expected", [(502, 502), (500, 502), (503, 502), (404, 404), (400, 400), (402, 402)])
async def test_upstream_status_mapping(env, upstream_status, expected):
    pid = f"st-{upstream_status}"
    env.add_provider(pid)
    FakeProvider.behaviour[pid] = UpstreamError(upstream_status)
    with pytest.raises(HTTPException) as ei:
        await _chat(pid)
    assert ei.value.status_code == expected


@pytest.mark.asyncio
async def test_upstream_timeout_answers_504(env):
    env.add_provider("slow")
    FakeProvider.behaviour["slow"] = TimeoutError("read timed out")
    with pytest.raises(HTTPException) as ei:
        await _chat("slow")
    assert ei.value.status_code == 504


@pytest.mark.asyncio
async def test_aisbf_own_bug_still_500(env):
    env.add_provider("buggy")
    FakeProvider.behaviour["buggy"] = KeyError("oops")
    with pytest.raises(HTTPException) as ei:
        await _chat("buggy")
    assert ei.value.status_code == 500


@pytest.mark.asyncio
async def test_transient_cooldown_is_503_with_retry_after(env):
    env.add_provider("flaky")
    config.error_tracking["flaky"]["disabled_until"] = time.time() + 120
    with pytest.raises(HTTPException) as ei:
        await _chat("flaky")
    assert ei.value.status_code == 503
    retry_after = int((ei.value.headers or {}).get("Retry-After", "0"))
    assert 100 <= retry_after <= 125
    assert FakeProvider.calls.get("flaky") is None


@pytest.mark.asyncio
async def test_health_shows_needs_reauth(env):
    from aisbf.routes.api import health
    assert await health() == {"status": "ok"}
    env.add_provider("dead-h")
    FakeProvider.behaviour["dead-h"] = UpstreamError(401)
    with pytest.raises(HTTPException):
        await _chat("dead-h")
    body = await health()
    assert body["status"] == "degraded"
    assert body["providers"]["dead-h"]["status"] == "needs_reauth"


@pytest.mark.asyncio
async def test_one_alert_per_provider_not_per_request(env, caplog):
    env.add_provider("dead-alert")
    FakeProvider.behaviour["dead-alert"] = UpstreamError(401)
    for _ in range(4):
        with pytest.raises(HTTPException):
            await _chat("dead-alert")
    alerts = [r for r in caplog.records if "ALERT provider_needs_reauth" in r.getMessage()
              and "dead-alert" in r.getMessage()]
    assert len(alerts) == 1


def test_needs_reauth_survives_restart(env, tmp_path):
    env.add_provider("dead-p")
    h = FakeProvider("dead-p", api_key="stored-key")
    assert h.mark_needs_reauth(UpstreamError(401)) is True
    base_mod._needs_reauth_state.clear()  # simulate a fresh process
    base_mod._load_needs_reauth_state()
    assert FakeProvider("dead-p", api_key="stored-key").needs_reauth() is True


def test_424_rendered_with_openai_style_body():
    from fastapi.testclient import TestClient
    from main import app
    from aisbf.providers.base import ProviderCredentialsInvalid

    route_path = "/__test_raise_424"
    if not any(getattr(r, "path", None) == route_path for r in app.router.routes):
        @app.get(route_path)
        async def _raise_424():
            raise ProviderCredentialsInvalid("kilo-x")

    resp = TestClient(app).get(route_path)
    assert resp.status_code == 424
    assert resp.json()["error"]["code"] == "provider_credentials_invalid"
    assert resp.json()["error"]["provider"] == "kilo-x"
    assert "detail" not in resp.json()


@pytest.mark.asyncio
async def test_rotation_skips_member_in_needs_reauth(env, monkeypatch):
    env.add_provider("rot-dead")
    env.add_provider("rot-good")
    FakeProvider.behaviour["rot-dead"] = UpstreamError(401)
    # Put rot-dead in needs_reauth (as a direct 401 would).
    FakeProvider("rot-dead", api_key="stored-key").mark_needs_reauth(UpstreamError(401))

    monkeypatch.setitem(config.rotations, "rot-test", RotationConfig(
        model_name="rot-test",
        providers=[
            {"provider_id": "rot-dead", "models": [{"name": "m1", "weight": 100}]},
            {"provider_id": "rot-good", "models": [{"name": "m1", "weight": 1}]},
        ],
    ))
    rh = RotationHandler()
    result = await rh.handle_rotation_request("rot-test", {
        "model": "rotation/rot-test", "messages": [{"role": "user", "content": "hi"}], "stream": False,
    })
    if hasattr(result, "body"):
        import json
        result = json.loads(result.body)
    assert result["choices"][0]["message"]["content"] == "ok"
    assert FakeProvider.calls.get("rot-dead") is None
    assert FakeProvider.calls.get("rot-good") == 1


@pytest.mark.asyncio
async def test_rotation_401_marks_needs_reauth_and_fails_over(env, monkeypatch):
    env.add_provider("rot2-dead")
    env.add_provider("rot2-good")
    FakeProvider.behaviour["rot2-dead"] = UpstreamError(401)
    monkeypatch.setitem(config.rotations, "rot2", RotationConfig(
        model_name="rot2",
        providers=[
            {"provider_id": "rot2-dead", "models": [{"name": "m1", "weight": 1000}]},
            {"provider_id": "rot2-good", "models": [{"name": "m1", "weight": 1}]},
        ],
    ))
    rh = RotationHandler()
    for _ in range(3):
        result = await rh.handle_rotation_request("rot2", {
            "model": "rotation/rot2", "messages": [{"role": "user", "content": "hi"}], "stream": False,
        })
    # The dead member was tried at most once, then skipped as needs_reauth.
    assert FakeProvider.calls.get("rot2-dead", 0) <= 1
    assert FakeProvider("rot2-dead", api_key="stored-key").needs_reauth()
