"""
Copyleft (C) 2026 Stefy Lanza <stefy@nexlab.net>

AISBF - AI Service Broker Framework || AI Should Be Free

Codex CLI runner: drives ``codex exec --json`` and translates its JSONL event
stream into OpenAI chat-completion responses.

Shared, like claude_runner, by the server-side Codex provider (CLI mode) and
the aisbf-bridge client, so it must stay stdlib-only.

Codex is an agent with its own tools (shell, patching, web search).  To use it
as a plain model it runs with ``--ignore-user-config`` (none of the host's
MCP servers or settings), a read-only sandbox, ``approval_policy=never`` and an
empty temporary working directory.  The caller's tools are exposed through the
same MCP shim the claude runner uses; when Codex starts an ``mcp_tool_call`` on
the shim the turn ends and the call is returned to the client as OpenAI
``tool_calls``.  Codex's own command/file/search items are not surfaced.

``codex exec --json`` reports an agent message when it is complete, not token
by token, so streaming delivers text one message at a time.

``codex_home`` selects a CODEX_HOME holding auth.json; pass None to use the
CLI's own login on this machine (the bridge case).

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
import json
import logging
import os
import shutil
import sys
import tempfile
import time
from typing import Any, AsyncIterator, Dict, List, Optional, Tuple

from .claude_runner import ClaudeCliRunner, MCP_SHIM_SERVER

logger = logging.getLogger(__name__)

CODEX_BINARY = 'codex'
# Max seconds without any output line before the run is abandoned.
CODEX_IDLE_TIMEOUT = 300.0


class CodexCliError(RuntimeError):
    """The CLI reported a failure (auth, quota, model, ...)."""


def _toml(value: Any) -> str:
    """JSON strings and arrays are valid TOML values; -c parses its value as TOML."""
    return json.dumps(value)


class CodexCliRunner:
    """Mixin providing the codex CLI subprocess transport.  Needs self.provider_id."""

    provider_id: str = 'codex'

    @staticmethod
    def _codex_env(codex_home: Optional[str]) -> Dict[str, str]:
        env = os.environ.copy()
        if codex_home:
            env['CODEX_HOME'] = codex_home
        return env

    @staticmethod
    def _codex_cmd(model: str, workdir: str, instructions: str = '',
                   tools_file: str = '') -> List[str]:
        cmd = [
            CODEX_BINARY, 'exec', '--json',
            '--skip-git-repo-check', '--ephemeral', '--ignore-user-config',
            '--sandbox', 'read-only', '--color', 'never',
            '-C', workdir,
            '-c', 'approval_policy="never"',
        ]
        if model:
            cmd += ['--model', model]
        if instructions:
            cmd += ['-c', f'developer_instructions={_toml(instructions)}']
        if tools_file:
            shim = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'claude_mcp_shim.py')
            prefix = f'mcp_servers.{MCP_SHIM_SERVER}'
            cmd += [
                '-c', f'{prefix}.command={_toml(sys.executable)}',
                '-c', f'{prefix}.args={_toml([shim])}',
                '-c', f'{prefix}.env={{AISBF_MCP_TOOLS_FILE = {_toml(tools_file)}}}',
            ]
        cmd.append('-')  # prompt on stdin: no argv length limit, not visible in ps
        return cmd

    def _codex_prompt(self, messages: List[Dict]) -> Tuple[str, str]:
        # Same transcript format as the claude runner (system prompt separate,
        # earlier tool calls and results replayed as text).
        return ClaudeCliRunner._messages_to_cli_prompt(self, messages)

    async def _codex_events(self, prompt: str, model: str, codex_home: Optional[str],
                            instructions: str = '',
                            tools: Optional[List[Dict]] = None) -> AsyncIterator[Dict[str, Any]]:
        """
        Run one codex exec and yield simplified events:
          {'type': 'text', 'text': ...}
          {'type': 'tool_call', 'id', 'name', 'arguments'}    (ends the run)
          {'type': 'usage', 'usage': {...}}
        Raises CodexCliError when the CLI reports a failure.
        """
        workdir = tempfile.mkdtemp(prefix='aisbf_codex_')
        tools_file = ''
        if tools:
            tools_file = os.path.join(workdir, '..', os.path.basename(workdir) + '_tools.json')
            tools_file = os.path.abspath(tools_file)
            with open(tools_file, 'w') as fh:
                json.dump(tools, fh)
        clean_model = model.split('/')[-1] if '/' in model else model
        cmd = self._codex_cmd(clean_model, workdir, instructions, tools_file)
        logger.info('CodexCli: launching model=%s home=%s tools=%d', clean_model,
                    codex_home or '(default)', len(tools or []))
        process = await asyncio.create_subprocess_exec(
            *cmd, env=self._codex_env(codex_home), cwd=workdir,
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE, limit=16 * 1024 * 1024,
        )
        process.stdin.write(prompt.encode())
        await process.stdin.drain()
        process.stdin.close()

        sent_text: Dict[str, int] = {}
        error: Optional[str] = None
        try:
            while True:
                try:
                    raw = await asyncio.wait_for(process.stdout.readline(), timeout=CODEX_IDLE_TIMEOUT)
                except asyncio.TimeoutError:
                    error = f'codex produced no output for {CODEX_IDLE_TIMEOUT:.0f}s'
                    break
                if not raw:
                    break
                try:
                    event = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                etype = event.get('type')
                item = event.get('item') or {}
                itype = item.get('type')
                if itype == 'agent_message' and etype in ('item.updated', 'item.completed'):
                    # Emit only text not yet sent for this item (updates are cumulative).
                    text = item.get('text') or ''
                    done = sent_text.get(item.get('id', ''), 0)
                    if len(text) > done:
                        sent_text[item.get('id', '')] = len(text)
                        yield {'type': 'text', 'text': text[done:]}
                elif itype == 'mcp_tool_call' and etype == 'item.started' \
                        and item.get('server') == MCP_SHIM_SERVER:
                    args = item.get('arguments')
                    yield {
                        'type': 'tool_call',
                        'id': f"call_{item.get('id') or int(time.time() * 1000)}",
                        'name': item.get('tool') or '',
                        'arguments': args if isinstance(args, str) else json.dumps(args or {}, ensure_ascii=False),
                    }
                    return  # the client runs the tool; stop before the shim answers
                elif etype == 'turn.completed':
                    yield {'type': 'usage', 'usage': event.get('usage') or {}}
                    break
                elif etype in ('turn.failed', 'error'):
                    err = event.get('error') if isinstance(event.get('error'), dict) else {}
                    error = err.get('message') or event.get('message') or 'codex turn failed'
                    if etype == 'turn.failed':
                        break
        finally:
            if process.returncode is None:
                try:
                    process.terminate()
                    await asyncio.wait_for(process.wait(), timeout=5.0)
                except Exception:
                    try:
                        process.kill()
                    except Exception:
                        pass
            if error is None and process.returncode not in (0, None, -15):
                try:
                    stderr = (await asyncio.wait_for(process.stderr.read(), timeout=2.0)).decode('utf-8', 'replace')
                except Exception:
                    stderr = ''
                logger.debug('CodexCli stderr: %s', stderr[-2000:])
            shutil.rmtree(workdir, ignore_errors=True)
            if tools_file:
                try:
                    os.unlink(tools_file)
                except OSError:
                    pass
        if error:
            raise CodexCliError(error)

    @staticmethod
    def _codex_usage(raw: Dict[str, Any]) -> Dict[str, int]:
        prompt_tokens = int(raw.get('input_tokens') or 0)
        completion_tokens = int(raw.get('output_tokens') or 0)
        return {'prompt_tokens': prompt_tokens, 'completion_tokens': completion_tokens,
                'total_tokens': prompt_tokens + completion_tokens}

    async def _handle_codex_cli_request(self, messages: List[Dict], model: str,
                                        codex_home: Optional[str],
                                        tools: Optional[List[Dict]] = None) -> Dict[str, Any]:
        instructions, prompt = self._codex_prompt(messages)
        text, tool_calls, usage = '', [], {}
        async for ev in self._codex_events(prompt, model, codex_home, instructions, tools):
            if ev['type'] == 'text':
                text += ev['text']
            elif ev['type'] == 'tool_call':
                tool_calls.append({'id': ev['id'], 'type': 'function',
                                   'function': {'name': ev['name'], 'arguments': ev['arguments']}})
            elif ev['type'] == 'usage':
                usage = self._codex_usage(ev['usage'])
        message: Dict[str, Any] = {'role': 'assistant', 'content': text or None}
        if tool_calls:
            message['tool_calls'] = tool_calls
        clean_model = model.split('/')[-1] if '/' in model else model
        return {
            'id': f'chatcmpl-codex-{int(time.time() * 1000)}',
            'object': 'chat.completion',
            'created': int(time.time()),
            'model': f'{self.provider_id}/{clean_model}',
            'choices': [{'index': 0, 'message': message,
                         'finish_reason': 'tool_calls' if tool_calls else 'stop'}],
            'usage': usage or {'prompt_tokens': 0, 'completion_tokens': 0, 'total_tokens': 0},
        }

    async def _handle_codex_cli_streaming_request(self, messages: List[Dict], model: str,
                                                  codex_home: Optional[str],
                                                  tools: Optional[List[Dict]] = None) -> AsyncIterator[str]:
        instructions, prompt = self._codex_prompt(messages)
        clean_model = model.split('/')[-1] if '/' in model else model
        cid, created = f'chatcmpl-codex-{int(time.time() * 1000)}', int(time.time())
        label = f'{self.provider_id}/{clean_model}'

        def chunk(delta: Dict[str, Any], finish: Optional[str] = None, usage=None) -> str:
            body = {'id': cid, 'object': 'chat.completion.chunk', 'created': created, 'model': label,
                    'choices': [{'index': 0, 'delta': delta, 'finish_reason': finish}]}
            if usage:
                body['usage'] = usage
            return f'data: {json.dumps(body)}\n\n'

        first, n_tools, usage = True, 0, None
        async for ev in self._codex_events(prompt, model, codex_home, instructions, tools):
            if ev['type'] == 'text':
                delta = {'content': ev['text']}
                if first:
                    delta['role'] = 'assistant'
                    first = False
                yield chunk(delta)
            elif ev['type'] == 'tool_call':
                delta = {'tool_calls': [{'index': n_tools, 'id': ev['id'], 'type': 'function',
                                         'function': {'name': ev['name'], 'arguments': ev['arguments']}}]}
                if first:
                    delta['role'] = 'assistant'
                    first = False
                n_tools += 1
                yield chunk(delta)
            elif ev['type'] == 'usage':
                usage = self._codex_usage(ev['usage'])
        yield chunk({}, 'tool_calls' if n_tools else 'stop', usage)
        yield 'data: [DONE]\n\n'

    async def _codex_list_models(self, codex_home: Optional[str]) -> List[Dict[str, Any]]:
        """The CLI's model catalog (``codex debug models``); no model request is made."""
        process = await asyncio.create_subprocess_exec(
            CODEX_BINARY, 'debug', 'models', env=self._codex_env(codex_home),
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        try:
            out, _ = await asyncio.wait_for(process.communicate(), timeout=60)
        except asyncio.TimeoutError:
            process.kill()
            return []
        try:
            data = json.loads(out or b'{}')
        except json.JSONDecodeError:
            return []
        models = data.get('models') if isinstance(data, dict) else data
        result = []
        for m in models or []:
            if not isinstance(m, dict) or not m.get('slug') or m.get('visibility') == 'hide':
                continue
            result.append({'id': m['slug'], 'name': m.get('display_name') or m['slug'],
                           'context_size': m.get('context_window'), 'priority': m.get('priority', 999)})
        result.sort(key=lambda m: m['priority'])
        return result
