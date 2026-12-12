"""
Copyleft (C) 2026 Stefy Lanza <stefy@nexlab.net>

AISBF - AI Service Broker Framework || AI Should Be Free

aisbf-bridge command line.

    aisbf-bridge claude --server https://aisbf.example.com --provider-id my-claude [--username alice]
    aisbf-bridge codex  --server https://aisbf.example.com --provider-id my-codex  [--username alice]

The registration token comes from AISBF_BRIDGE_TOKEN (or --token).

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
import argparse
import asyncio
import logging
import os
import sys

from . import __version__
from .backends import BACKENDS
from .client import BridgeClient


def _env(name: str, default=None):
    return os.environ.get(f'AISBF_BRIDGE_{name}', default)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog='aisbf-bridge',
        description='Expose a local coding-agent CLI (claude on your Claude subscription, '
                    'or codex on your ChatGPT plan) to an AISBF server as a provider.')
    parser.add_argument('backend', choices=sorted(BACKENDS), help='local CLI to bridge')
    parser.add_argument('--server', default=_env('SERVER'), required=_env('SERVER') is None,
                        help='AISBF base URL, e.g. https://aisbf.example.com (env AISBF_BRIDGE_SERVER)')
    parser.add_argument('--provider-id', default=_env('PROVIDER_ID'), required=_env('PROVIDER_ID') is None,
                        help='provider ID configured in AISBF (env AISBF_BRIDGE_PROVIDER_ID)')
    parser.add_argument('--token', default=_env('TOKEN'),
                        help='provider registration token from the AISBF dashboard '
                             '(env AISBF_BRIDGE_TOKEN; prefer the env var, argv is visible to other users)')
    parser.add_argument('--username', default=_env('USERNAME'),
                        help='AISBF username owning the provider; omit for an admin/global provider')
    parser.add_argument('--client-id', default=_env('CLIENT_ID'),
                        help='client ID configured for the provider (default: provider ID)')
    parser.add_argument('--max-concurrency', type=int, default=int(_env('MAX_CONCURRENCY', '4')),
                        help='parallel requests to run locally; more wait in a local queue (default 4)')
    parser.add_argument('--models', default=_env('MODELS'),
                        help='comma-separated model IDs to advertise (default: claude: opus,sonnet,haiku; '
                             'codex: the CLI\'s model catalog)')
    parser.add_argument('--discover-models', action='store_true',
                        help='claude: ask the CLI which models it supports (costs one request, cached)')
    parser.add_argument('--claude-bin', default=_env('CLAUDE_BIN'), help='path to the claude executable')
    parser.add_argument('--codex-bin', default=_env('CODEX_BIN'), help='path to the codex executable')
    parser.add_argument('--insecure', action='store_true', help='skip TLS certificate verification')
    parser.add_argument('-v', '--verbose', action='store_true')
    parser.add_argument('--version', action='version', version=f'aisbf-bridge {__version__}')
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format='%(asctime)s %(levelname)s %(name)s: %(message)s')
    if not args.verbose:
        logging.getLogger('websockets').setLevel(logging.WARNING)

    if not args.token:
        parser.error('a registration token is required (--token or AISBF_BRIDGE_TOKEN)')

    models = [m.strip() for m in args.models.split(',') if m.strip()] if args.models else None
    if args.backend == 'claude':
        backend = BACKENDS['claude'](args.provider_id, claude_bin=args.claude_bin,
                                     models=models, discover_models=args.discover_models)
    else:
        backend = BACKENDS['codex'](args.provider_id, codex_bin=args.codex_bin, models=models)

    client = BridgeClient(backend, args.server, args.provider_id, args.token,
                          client_id=args.client_id, username=args.username,
                          max_concurrency=args.max_concurrency, insecure=args.insecure)
    try:
        asyncio.run(client.run_forever())
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == '__main__':
    sys.exit(main())
