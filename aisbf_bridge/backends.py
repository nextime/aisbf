"""
Copyleft (C) 2026 Stefy Lanza <stefy@nexlab.net>

AISBF - AI Service Broker Framework || AI Should Be Free

Backends for aisbf-bridge.  A backend turns an OpenAI chat-completions payload
into a call to a local CLI and returns an OpenAI-shaped result: a dict for
non-streaming requests, or an async iterator of SSE ``data: ...`` strings.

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
import logging
import shutil
import subprocess
from typing import Any, AsyncIterator, Dict, List, Optional

from . import claude_runner, codex_runner
from .claude_runner import ClaudeCliRunner
from .codex_runner import CodexCliRunner

logger = logging.getLogger(__name__)


class Backend:
    """Interface every bridge backend implements."""

    name = 'base'

    def capabilities(self) -> Dict[str, Any]:
        return {'chat': True, 'streaming': True, 'tools': False, 'backend': self.name}

    def describe(self) -> Dict[str, Any]:
        """Free-form info sent with op=register (shown in the dashboard)."""
        return {'backend': self.name}

    async def list_models(self) -> List[Dict[str, Any]]:
        raise NotImplementedError

    async def chat(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        raise NotImplementedError

    def chat_stream(self, payload: Dict[str, Any]) -> AsyncIterator[str]:
        raise NotImplementedError


def _openai_tools_to_anthropic(tools: Optional[List[Dict]]) -> Optional[List[Dict]]:
    """OpenAI function tools -> the {name, description, input_schema} shape the MCP shim reads."""
    if not tools:
        return None
    out = []
    for tool in tools:
        if not isinstance(tool, dict):
            continue
        fn = tool.get('function') if tool.get('type') == 'function' else None
        if fn:
            out.append({
                'name': fn.get('name', ''),
                'description': fn.get('description', ''),
                'input_schema': fn.get('parameters') or {'type': 'object', 'properties': {}},
            })
        elif tool.get('name'):
            # Already Anthropic-shaped.
            out.append(tool)
    return out or None


class ClaudeBackend(Backend, ClaudeCliRunner):
    """
    Drives the claude CLI that is logged in on this machine (Claude Pro/Max
    subscription).  Each request is its own short-lived subprocess, so
    concurrent requests run in parallel; the CLI's own login is used
    (config_dir=None), including the macOS keychain.
    """

    name = 'claude'
    # CLI model aliases always resolve to the current model of each family,
    # so they stay valid across Claude releases.
    DEFAULT_MODELS = ['opus', 'sonnet', 'haiku']

    def __init__(self, provider_id: str, claude_bin: Optional[str] = None,
                 models: Optional[List[str]] = None, discover_models: bool = False,
                 config_dir: Optional[str] = None):
        self.provider_id = provider_id
        binary = claude_bin or shutil.which('claude')
        if not binary:
            raise SystemExit("claude CLI not found on PATH; install it and run 'claude' once to log in, "
                             "or pass --claude-bin")
        claude_runner.CLAUDE_BINARY = binary
        self._config_dir = config_dir
        self._models = list(models) if models else None
        self._discover = discover_models
        self._models_cache: Optional[List[Dict[str, Any]]] = None
        self._models_lock = asyncio.Lock()

    def capabilities(self) -> Dict[str, Any]:
        return {'chat': True, 'streaming': True, 'tools': True, 'backend': self.name}

    def describe(self) -> Dict[str, Any]:
        info = {'backend': self.name, 'binary': claude_runner.CLAUDE_BINARY}
        try:
            out = subprocess.run([claude_runner.CLAUDE_BINARY, '--version'],
                                 capture_output=True, text=True, timeout=15)
            info['version'] = out.stdout.strip()
        except Exception:
            pass
        return info

    async def list_models(self) -> List[Dict[str, Any]]:
        async with self._models_lock:
            if self._models_cache is not None:
                return self._models_cache
            models: List[Dict[str, Any]] = []
            if self._models:
                models = [{'id': m, 'context_size': None} for m in self._models]
            elif self._discover:
                # Costs one subscription request, so it is opt-in and cached.
                try:
                    models = await self._cli_discover_model_dicts(self._config_dir)
                except Exception as exc:
                    logger.warning('claude model discovery failed: %s', exc)
            if not models:
                models = [{'id': m, 'context_size': None} for m in self.DEFAULT_MODELS]
            self._models_cache = [
                {
                    'id': m['id'],
                    'object': 'model',
                    'owned_by': 'anthropic',
                    'context_length': m.get('context_size') or 200000,
                    **({'max_output_tokens': m['max_output_tokens']} if m.get('max_output_tokens') else {}),
                }
                for m in models
            ]
            return self._models_cache

    def _prepare(self, payload: Dict[str, Any]):
        tools = _openai_tools_to_anthropic(payload.get('tools'))
        if payload.get('tool_choice') == 'none':
            tools = None
        system_prompt, prompt = self._messages_to_cli_prompt(payload.get('messages') or [], tools=tools)
        return payload.get('model') or 'sonnet', system_prompt, prompt, tools

    async def chat(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        model, system_prompt, prompt, tools = self._prepare(payload)
        return await self._handle_cli_request(prompt, model, self._config_dir,
                                              system_prompt=system_prompt, tools=tools)

    def chat_stream(self, payload: Dict[str, Any]) -> AsyncIterator[str]:
        model, system_prompt, prompt, tools = self._prepare(payload)
        return self._handle_cli_streaming_request(prompt, model, self._config_dir,
                                                  system_prompt=system_prompt, tools=tools)


class CodexBackend(Backend, CodexCliRunner):
    """
    Drives the codex CLI logged in on this machine (ChatGPT plan) via
    ``codex exec --json``; each request is its own subprocess.  Uses the CLI's
    own login (CODEX_HOME / ~/.codex), so tokens never leave this machine.
    """

    name = 'codex'

    def __init__(self, provider_id: str, codex_bin: Optional[str] = None,
                 models: Optional[List[str]] = None):
        self.provider_id = provider_id
        binary = codex_bin or shutil.which('codex')
        if not binary:
            raise SystemExit("codex CLI not found on PATH; install it and run 'codex login', "
                             "or pass --codex-bin")
        codex_runner.CODEX_BINARY = binary
        self._models = list(models) if models else None
        self._models_cache: Optional[List[Dict[str, Any]]] = None
        self._models_lock = asyncio.Lock()

    def capabilities(self) -> Dict[str, Any]:
        return {'chat': True, 'streaming': True, 'tools': True, 'backend': self.name}

    def describe(self) -> Dict[str, Any]:
        info = {'backend': self.name, 'binary': codex_runner.CODEX_BINARY}
        try:
            out = subprocess.run([codex_runner.CODEX_BINARY, '--version'],
                                 capture_output=True, text=True, timeout=15)
            info['version'] = out.stdout.strip()
        except Exception:
            pass
        return info

    async def list_models(self) -> List[Dict[str, Any]]:
        async with self._models_lock:
            if self._models_cache is None:
                if self._models:
                    models = [{'id': m, 'name': m, 'context_size': None} for m in self._models]
                else:
                    models = await self._codex_list_models(None)
                self._models_cache = [
                    {'id': m['id'], 'object': 'model', 'owned_by': 'openai', 'name': m.get('name') or m['id'],
                     'context_length': m.get('context_size') or 272000}
                    for m in models
                ]
            return self._models_cache

    def _tools(self, payload: Dict[str, Any]):
        if payload.get('tool_choice') == 'none':
            return None
        return _openai_tools_to_anthropic(payload.get('tools'))

    async def chat(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        return await self._handle_codex_cli_request(payload.get('messages') or [], payload.get('model') or '',
                                                    None, tools=self._tools(payload))

    def chat_stream(self, payload: Dict[str, Any]) -> AsyncIterator[str]:
        return self._handle_codex_cli_streaming_request(payload.get('messages') or [], payload.get('model') or '',
                                                        None, tools=self._tools(payload))


BACKENDS = {
    'claude': ClaudeBackend,
    'codex': CodexBackend,
}
