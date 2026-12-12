"""codex exec transport: JSONL parsing (bridge backend) and server-side CLI mode
with token sync-back, against a fake ``codex`` that replays the JSONL schema."""
import asyncio
import json
import os
import stat
import sys

import pytest

from aisbf_bridge import codex_runner
from aisbf_bridge.backends import CodexBackend
from aisbf_bridge.codex_runner import CodexCliError
from aisbf.providers.codex import CodexProviderHandler
import aisbf.providers.codex_cli as codex_cli_mod

FAKE = r'''#!PYTHON
import json, os, sys, time
argv = sys.argv[1:]
with open(os.environ["FAKE_CODEX_ARGV"], "w") as fh:
    json.dump({"argv": argv, "codex_home": os.environ.get("CODEX_HOME")}, fh)
if argv[:2] == ["debug", "models"]:
    print(json.dumps({"models": [
        {"slug": "gpt-b", "display_name": "B", "visibility": "list", "context_window": 500000, "priority": 2},
        {"slug": "hidden", "visibility": "hide", "priority": 0},
        {"slug": "gpt-a", "display_name": "A", "visibility": "list", "context_window": 272000, "priority": 1}]}))
    sys.exit(0)
prompt = sys.stdin.read()
home = os.environ.get("CODEX_HOME")
if home:  # simulate the CLI rotating the refresh token
    path = os.path.join(home, "auth.json")
    auth = json.load(open(path)); auth["tokens"]["refresh_token"] = "rotated"
    json.dump(auth, open(path, "w"))
emit = lambda o: (print(json.dumps(o)), sys.stdout.flush())
emit({"type": "thread.started", "thread_id": "t"}); emit({"type": "turn.started"})
if "FAIL" in prompt:
    emit({"type": "turn.failed", "error": {"message": "usage limit reached"}}); sys.exit(1)
if "TOOL" in prompt:
    emit({"type": "item.completed", "item": {"id": "c1", "type": "command_execution", "command": "ls"}})
    emit({"type": "item.started", "item": {"id": "m1", "type": "mcp_tool_call", "server": "aisbf",
          "tool": "get_weather", "arguments": {"city": "Rome"}, "status": "in_progress"}})
    time.sleep(30)  # the runner must stop us here
    sys.exit(0)
emit({"type": "item.updated", "item": {"id": "a1", "type": "agent_message", "text": "Hel"}})
emit({"type": "item.completed", "item": {"id": "a1", "type": "agent_message", "text": "Hello"}})
emit({"type": "turn.completed", "usage": {"input_tokens": 10, "cached_input_tokens": 4, "output_tokens": 3}})
'''


@pytest.fixture
def fake_codex(tmp_path, monkeypatch):
    path = tmp_path / "codex"
    path.write_text(FAKE.replace("PYTHON", sys.executable))
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    argv_file = tmp_path / "argv.json"
    monkeypatch.setenv("FAKE_CODEX_ARGV", str(argv_file))
    monkeypatch.setattr(codex_runner, "CODEX_BINARY", str(path))
    return lambda: json.loads(argv_file.read_text())


TOOLS = [{"type": "function", "function": {"name": "get_weather", "description": "d",
                                           "parameters": {"type": "object"}}}]


@pytest.mark.asyncio
async def test_bridge_backend_text_usage_and_flags(fake_codex):
    backend = CodexBackend("cx", codex_bin=codex_runner.CODEX_BINARY)
    r = await backend.chat({"model": "gpt-a", "messages": [
        {"role": "system", "content": "be brief"}, {"role": "user", "content": "hi"}]})
    msg = r["choices"][0]
    assert msg["message"]["content"] == "Hello" and msg["finish_reason"] == "stop"
    assert r["usage"] == {"prompt_tokens": 10, "completion_tokens": 3, "total_tokens": 13}
    seen = fake_codex()
    argv = seen["argv"]
    assert argv[:2] == ["exec", "--json"] and "--ignore-user-config" in argv
    assert argv[argv.index("--sandbox") + 1] == "read-only"
    assert 'developer_instructions="be brief"' in argv and argv[-1] == "-"
    assert seen["codex_home"] is None  # bridge uses the machine's own login


@pytest.mark.asyncio
async def test_bridge_backend_streaming_and_models(fake_codex):
    backend = CodexBackend("cx", codex_bin=codex_runner.CODEX_BINARY)
    chunks = [c async for c in backend.chat_stream({"model": "gpt-a", "messages": [{"role": "user", "content": "hi"}]})]
    texts = [json.loads(c[6:])["choices"][0]["delta"].get("content") for c in chunks[:-1]]
    assert texts[:2] == ["Hel", "lo"] and chunks[-1] == "data: [DONE]\n\n"
    assert [m["id"] for m in await backend.list_models()] == ["gpt-a", "gpt-b"]


@pytest.mark.asyncio
async def test_tool_call_ends_turn(fake_codex):
    backend = CodexBackend("cx", codex_bin=codex_runner.CODEX_BINARY)
    r = await asyncio.wait_for(backend.chat({"model": "gpt-a", "tools": TOOLS,
                                             "messages": [{"role": "user", "content": "TOOL please"}]}), 10)
    choice = r["choices"][0]
    assert choice["finish_reason"] == "tool_calls"
    call = choice["message"]["tool_calls"][0]["function"]
    assert call == {"name": "get_weather", "arguments": '{"city": "Rome"}'}
    assert any(a.startswith("mcp_servers.aisbf.command=") for a in fake_codex()["argv"])


@pytest.mark.asyncio
async def test_failure_is_raised(fake_codex):
    backend = CodexBackend("cx", codex_bin=codex_runner.CODEX_BINARY)
    with pytest.raises(CodexCliError, match="usage limit"):
        await backend.chat({"model": "gpt-a", "messages": [{"role": "user", "content": "FAIL"}]})


class StubOAuth:
    def __init__(self):
        self.credentials = {"tokens": {"id_token": "i", "access_token": "a", "refresh_token": "r",
                                       "account_id": "acct"}, "last_refresh": "2026-12-01T00:00:00Z"}
        self.saved = []

    async def get_valid_token_with_refresh(self):
        return "a"

    def _save_credentials(self, creds):
        self.saved.append(creds)
        self.credentials = creds


def _cli_handler(monkeypatch):
    monkeypatch.setattr(codex_cli_mod, "CODEX_CLI_MODE", True)
    h = CodexProviderHandler.__new__(CodexProviderHandler)
    h.provider_id = "cx"
    h.oauth2 = StubOAuth()
    h._codex_config = {"use_cli_mode": True}
    return h


@pytest.mark.asyncio
async def test_server_cli_mode_uses_private_home_and_saves_rotated_tokens(fake_codex, monkeypatch):
    h = _cli_handler(monkeypatch)
    assert h._use_codex_cli()
    r = await h._handle_request_cli_mode("gpt-a", [{"role": "user", "content": "hi"}], stream=False, tools=None)
    assert r["choices"][0]["message"]["content"] == "Hello"
    home = fake_codex()["codex_home"]
    assert home and not os.path.exists(home)  # removed after the run
    assert h.oauth2.saved and h.oauth2.credentials["tokens"]["refresh_token"] == "rotated"
    assert h.oauth2.credentials["tokens"]["account_id"] == "acct"


@pytest.mark.asyncio
async def test_server_cli_mode_streams_dicts_like_http_mode(fake_codex, monkeypatch):
    h = _cli_handler(monkeypatch)
    stream = await h._handle_request_cli_mode("gpt-a", [{"role": "user", "content": "hi"}], stream=True, tools=None)
    items = [c async for c in stream]
    assert isinstance(items[0], dict) and items[-1] == b"data: [DONE]\n\n"
    assert h.oauth2.credentials["tokens"]["refresh_token"] == "rotated"


def test_cli_mode_off_without_flag(monkeypatch):
    h = _cli_handler(monkeypatch)
    h._codex_config = {}
    assert not h._use_codex_cli()
    monkeypatch.setattr(codex_cli_mod, "CODEX_CLI_MODE", False)
    h._codex_config = {"use_cli_mode": True}
    assert not h._use_codex_cli()
