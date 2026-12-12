"""Dashboard: free endpoint catalog presets and the Claude provider bridge mode."""
import sys
from pathlib import Path

from fastapi.testclient import TestClient

from aisbf import free_catalog as free_catalog_mod
from aisbf.free_catalog import _normalize_free_llm, _parse_rpm, _preconfigured_type_map, _norm_url
from aisbf.routes.dashboard import providers as dashboard_providers

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_dashboard_coderai import TemplateCapture, _login_as_admin, _login_as_user, app

SAMPLE = {
    "providers": [
        {"slug": "groq", "name": "Groq", "openai_compatible": True,
         "openai_base_url": "https://api.groq.com/openai/v1/", "signup_requirement": "no",
         "rate_limit": "30 RPM; 8K TPM", "verified": True, "needs": [],
         "models": [
             {"id": "openai/gpt-oss-120b", "key": "gpt-oss-120b", "name": "GPT-OSS 120B",
              "kind": "chat", "context_tokens": 131072},
             {"id": "whisper-large-v3", "key": "whisper", "name": "Whisper", "kind": "transcription"},
         ]},
        {"slug": "embed-only", "name": "Embeddings", "openai_compatible": True,
         "openai_base_url": "https://e.example/v1", "models": [{"id": "e", "kind": "embedding"}]},
        {"slug": "not-compat", "name": "Nope", "openai_compatible": False,
         "openai_base_url": None, "models": [{"id": "x", "kind": "chat"}]},
        {"slug": "local", "name": "Local", "openai_compatible": True,
         "openai_base_url": "http://localhost:11434/v1", "models": [{"id": "x", "kind": "chat"}]},
        {"slug": "anon", "name": "Anon", "openai_compatible": True, "anonymous_key": "free",
         "openai_base_url": "https://anon.example/v1", "rate_limit": "20 requests/minute",
         "models": [{"id": "m", "kind": "chat"}]},
    ]
}


def test_normalizer_keeps_hosted_openai_chat_endpoints():
    entries = _normalize_free_llm(SAMPLE)
    assert [e["name"] for e in entries] == ["Groq", "Anon"]
    groq = entries[0]
    # The API model name is `id`; `key` is only a canonical slug.
    assert groq["models"] == [{"id": "openai/gpt-oss-120b", "name": "GPT-OSS 120B",
                               "context_length": 131072, "vision": False}]
    assert groq["rpm"] == 30 and groq["api_key_required"] is True
    anon = entries[1]
    assert anon["api_key_required"] is False and anon["anonymous_key"] == "free" and anon["rpm"] == 20


def test_rpm_parser_and_type_map():
    assert _parse_rpm("About 30 RPM per account") == 30
    assert _parse_rpm("1,000 req/min") == 1000
    assert _parse_rpm("100 req/day") is None
    assert _preconfigured_type_map()[_norm_url("https://api.groq.com/openai/v1")] == "groq"


def test_free_catalog_api_and_admin_only_refresh(monkeypatch):
    calls = []

    async def fake_get(refresh=False):
        calls.append(refresh)
        return {"entries": [{"id": "free-llm:groq", "name": "Groq"}], "fetched_at": 1.0,
                "sources": ["x"], "errors": [], "stale": False}

    monkeypatch.setattr(free_catalog_mod.free_catalog, "get", fake_get)
    client = TestClient(app)
    assert client.get("/dashboard/api/free-catalog").status_code in (401, 303)

    _login_as_user(client)
    body = client.get("/dashboard/api/free-catalog?refresh=true").json()
    assert body["success"] and body["entries"][0]["name"] == "Groq"
    admin = TestClient(app)  # fresh jar: the server re-issues the session cookie
    _login_as_admin(admin)
    admin.get("/dashboard/api/free-catalog?refresh=true")
    assert calls == [False, True]


def test_providers_page_offers_catalog_and_claude_bridge_mode(monkeypatch):
    client = TestClient(app)
    _login_as_admin(client)
    monkeypatch.setattr(dashboard_providers, "_templates", TemplateCapture())
    html = client.get("/dashboard/providers").text
    assert 'id="free-catalog-panel"' in html
    assert "function renderCliConnectionMode" in html
    assert 'value="claude_bridge"' not in html  # bridge is a Claude mode, not a type
    assert "const BRIDGE_USERNAME = '';" in html


def test_claude_bridge_mode_gets_a_registration_token():
    stamped = dashboard_providers._ensure_coderai_token({"type": "claude", "claude_config": {"bridge_mode": True}})
    assert len(stamped["coderai_config"]["registration_token"]) > 20
    # Claude on the server (OAuth2 / server CLI) needs no broker token.
    assert "coderai_config" not in dashboard_providers._ensure_coderai_token({"type": "claude"})
    assert "coderai_config" not in dashboard_providers._ensure_coderai_token({"type": "openai"})
