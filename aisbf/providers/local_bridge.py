"""
Copyleft (C) 2026 Stefy Lanza <stefy@nexlab.net>

AISBF - AI Service Broker Framework || AI Should Be Free

Claude / Codex providers in bridge mode (``<type>_config.bridge_mode``).

The aisbf-bridge client runs on a user's own machine next to a logged-in agent
CLI (claude on a Claude Pro/Max subscription, codex on a ChatGPT plan) and connects outbound to
AISBF over the CoderAI WSS broker.  Server-side this is therefore a CoderAI
provider pinned to broker mode: no endpoint, no direct fallback, and requests
held briefly while the bridge reconnects.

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
from typing import Any, Dict

from .coderai import CoderAIProviderHandler

# A subscription CLI answers in seconds to minutes; an hour is a generous cap.
BRIDGE_DEFAULT_REQUEST_TIMEOUT = 3600.0
# Hold requests up to 30 s while the bridge reconnects (laptop sleep, network blip).
BRIDGE_DEFAULT_QUEUE_TIMEOUT = 30
BRIDGE_DEFAULT_WARMUP_WAIT = 5


class LocalBridgeProviderHandler(CoderAIProviderHandler):
    """CoderAI broker provider whose remote end is an aisbf-bridge client.

    get_provider_handler() picks this class for a ``claude`` or ``codex``
    provider with ``<type>_config.bridge_mode`` set.
    """

    # The rotation streaming path relays this handler's SSE bytes unchanged.
    is_broker_bridge = True

    def _resolve_coderai_config(self) -> Dict[str, Any]:
        cfg = dict(super()._resolve_coderai_config())
        cfg.setdefault('request_timeout', BRIDGE_DEFAULT_REQUEST_TIMEOUT)
        cfg.setdefault('broker_queue_timeout_seconds', BRIDGE_DEFAULT_QUEUE_TIMEOUT)
        cfg.setdefault('broker_warmup_wait_seconds', BRIDGE_DEFAULT_WARMUP_WAIT)
        # Always broker-only: there is no endpoint to fall back to.
        cfg.update(broker_enabled=True, broker_mode=True, broker_preferred=True,
                   transport='broker', discovery_enabled=True)
        return cfg

