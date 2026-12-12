"""
Copyleft (C) 2026 Stefy Lanza <stefy@nexlab.net>

AISBF - AI Service Broker Framework || AI Should Be Free

Which provider configs are served over the CoderAI WSS broker.

``coderai`` is the original broker client.  A ``claude`` or ``codex``
provider in bridge mode (``claude_config.bridge_mode`` /
``codex_config.bridge_mode``) is served by the aisbf-bridge client running
that CLI on the user's own machine; it speaks the same broker protocol.  Broker plumbing (registration token, client id, session status)
lives in the provider's ``coderai_config`` for both.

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

def _field(cfg, key, default=None):
    if cfg is None:
        return default
    if isinstance(cfg, dict):
        return cfg.get(key, default)
    return getattr(cfg, key, default)


# Provider type -> its config section and the aisbf-bridge backend that serves it.
CLI_BRIDGE_TYPES = {
    'claude': ('claude_config', 'claude'),
    'codex': ('codex_config', 'codex'),
}


def bridge_backend(cfg):
    """The aisbf-bridge backend ('claude' / 'codex') when this provider runs its
    CLI on the user's machine (``<type>_config.bridge_mode``), else None."""
    entry = CLI_BRIDGE_TYPES.get(_field(cfg, 'type'))
    if not entry:
        return None
    section = _field(cfg, entry[0]) or {}
    if isinstance(section, dict) and section.get('bridge_mode'):
        return entry[1]
    return None


def is_cli_bridge(cfg) -> bool:
    return bridge_backend(cfg) is not None


def is_broker_provider(cfg) -> bool:
    """True when requests for this provider config go over the CoderAI WSS broker."""
    return _field(cfg, 'type') == 'coderai' or is_cli_bridge(cfg)
