"""
Copyleft (C) 2026 Stefy Lanza <stefy@nexlab.net>

AISBF - AI Service Broker Framework || AI Should Be Free

Catalog of free LLM endpoints, offered as presets when creating a provider.

Built from public, machine-readable lists of free LLM APIs.  Each source has a
normalizer that maps its schema to one entry shape:

    {
      "id", "name", "source", "base_url", "suggested_type", "api_key_required",
      "signup", "free_tier", "category", "verified", "rate_limit", "daily_limit",
      "credits", "rpm", "key_help_url", "website", "needs", "models": [
        {"id", "name", "context_length", "vision"}
      ]
    }

Only OpenAI-compatible endpoints with at least one chat model are kept, since
that is what a generic AISBF provider can call.  The merged catalog is cached
in memory and on disk (~/.aisbf/free_catalog.json) for CATALOG_TTL_SECONDS;
on a fetch failure the last good copy is served, however old.

Sources are configurable with AISBF_FREE_CATALOG_SOURCES (comma-separated
"format=url" pairs).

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
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import httpx

logger = logging.getLogger(__name__)

CATALOG_TTL_SECONDS = 24 * 3600
FETCH_TIMEOUT_SECONDS = 20.0
CACHE_PATH = Path.home() / '.aisbf' / 'free_catalog.json'

# (format, url).  nejib1/Free-LLM (MIT) publishes a nightly JSON with base URLs,
# signup requirements, limits and models; the jsDelivr mirror is a fallback for
# the same data when raw.githubusercontent.com is unreachable.
DEFAULT_SOURCES: List[Tuple[str, str]] = [
    ('free-llm', 'https://raw.githubusercontent.com/nejib1/Free-LLM/main/data/providers.json'),
    ('free-llm', 'https://cdn.jsdelivr.net/gh/nejib1/Free-LLM@main/data/providers.json'),
]

_SOURCE_LABELS = {
    'free-llm': 'github.com/nejib1/Free-LLM',
}


def _configured_sources() -> List[Tuple[str, str]]:
    raw = os.environ.get('AISBF_FREE_CATALOG_SOURCES', '').strip()
    if not raw:
        return list(DEFAULT_SOURCES)
    sources = []
    for item in raw.split(','):
        fmt, sep, url = item.strip().partition('=')
        if sep and fmt in NORMALIZERS and url.strip():
            sources.append((fmt, url.strip()))
        else:
            logger.warning('Ignoring free catalog source %r (expected format=url, known formats: %s)',
                           item, ', '.join(NORMALIZERS))
    return sources or list(DEFAULT_SOURCES)


def _norm_url(url: str) -> str:
    return (url or '').strip().rstrip('/').lower()


def _preconfigured_type_map() -> Dict[str, str]:
    """endpoint URL -> pre-configured AISBF provider type with that default endpoint."""
    from aisbf.providers import PROVIDER_HANDLERS
    mapping: Dict[str, str] = {}
    for type_name, handler_cls in PROVIDER_HANDLERS.items():
        endpoint = getattr(handler_cls, 'DEFAULT_ENDPOINT', '')
        if endpoint:
            mapping.setdefault(_norm_url(endpoint), type_name)
    return mapping


def _parse_rpm(text: Optional[str]) -> Optional[int]:
    """First "<n> RPM" / "<n> req/min" figure in a free-text limit, if any."""
    if not text:
        return None
    match = re.search(r'(\d[\d,]*)\s*(?:RPM\b|req(?:uests)?\s*/\s*min|requests per minute|calls?/min)',
                      str(text), re.IGNORECASE)
    if not match:
        return None
    try:
        return int(match.group(1).replace(',', ''))
    except ValueError:
        return None


def _normalize_free_llm(data: Any) -> List[Dict[str, Any]]:
    providers = data.get('providers') if isinstance(data, dict) else None
    if not isinstance(providers, list):
        raise ValueError('free-llm: no providers list')
    entries = []
    for p in providers:
        if not isinstance(p, dict) or not p.get('openai_compatible'):
            continue
        base_url = (p.get('openai_base_url') or '').strip()
        if not base_url.startswith(('http://', 'https://')):
            continue
        if 'localhost' in base_url or '127.0.0.1' in base_url:
            continue  # local runtimes, not hosted free endpoints
        models = []
        for m in p.get('models') or []:
            if not isinstance(m, dict) or (m.get('kind') or 'chat') != 'chat':
                continue
            model_id = m.get('id') or m.get('key')  # id is the API model name; key is canonical
            if not model_id:
                continue
            models.append({
                'id': model_id,
                'name': m.get('name') or model_id,
                'context_length': m.get('context_tokens') if isinstance(m.get('context_tokens'), int) else None,
                'vision': bool(m.get('vision')),
            })
        if not models:
            continue
        signup = p.get('signup_requirement') or 'registration'
        entries.append({
            'id': f"free-llm:{p.get('slug') or p.get('name')}",
            'slug': p.get('slug') or '',
            'name': p.get('name') or p.get('slug') or base_url,
            'source': _SOURCE_LABELS['free-llm'],
            'base_url': base_url,
            # anonymous_key: the provider accepts a dummy key, so no signup is needed.
            'api_key_required': not bool(p.get('anonymous_key')),
            'anonymous_key': p.get('anonymous_key') if isinstance(p.get('anonymous_key'), str) else None,
            'signup': signup,
            'free_tier': p.get('free_tier'),
            'category': p.get('category'),
            'verified': bool(p.get('verified')),
            'rate_limit': p.get('rate_limit'),
            'daily_limit': p.get('daily_limit'),
            'credits': p.get('credits'),
            'credits_duration': p.get('credits_duration'),
            'rpm': _parse_rpm(p.get('rate_limit')),
            'key_help_url': p.get('key_help_url') or p.get('url') or p.get('website'),
            'website': p.get('website') or p.get('url'),
            'needs': [n for n in (p.get('needs') or []) if isinstance(n, str)],
            'models': models,
        })
    return entries


NORMALIZERS: Dict[str, Callable[[Any], List[Dict[str, Any]]]] = {
    'free-llm': _normalize_free_llm,
}


class FreeCatalog:
    def __init__(self):
        self._entries: Optional[List[Dict[str, Any]]] = None
        self._fetched_at: float = 0.0
        self._sources_used: List[str] = []
        self._errors: List[str] = []
        self._lock = asyncio.Lock()

    def _load_disk(self) -> None:
        try:
            payload = json.loads(CACHE_PATH.read_text())
            self._entries = payload['entries']
            self._fetched_at = float(payload.get('fetched_at') or 0)
            self._sources_used = payload.get('sources') or []
        except FileNotFoundError:
            pass
        except Exception as exc:
            logger.warning('Free catalog disk cache unreadable: %s', exc)

    def _save_disk(self) -> None:
        try:
            CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
            tmp = CACHE_PATH.with_suffix('.tmp')
            tmp.write_text(json.dumps({'fetched_at': self._fetched_at, 'sources': self._sources_used,
                                       'entries': self._entries}))
            tmp.replace(CACHE_PATH)
        except Exception as exc:
            logger.warning('Free catalog disk cache not written: %s', exc)

    async def _fetch(self) -> None:
        type_map = _preconfigured_type_map()
        merged: Dict[str, Dict[str, Any]] = {}
        used, errors, done_formats = [], [], set()
        async with httpx.AsyncClient(timeout=FETCH_TIMEOUT_SECONDS, follow_redirects=True) as client:
            for fmt, url in _configured_sources():
                if fmt in done_formats:
                    continue  # a mirror of a source that already succeeded
                try:
                    resp = await client.get(url, headers={'Accept': 'application/json'})
                    resp.raise_for_status()
                    entries = NORMALIZERS[fmt](resp.json())
                except Exception as exc:
                    errors.append(f'{url}: {exc}')
                    logger.warning('Free catalog source %s failed: %s', url, exc)
                    continue
                done_formats.add(fmt)
                used.append(url)
                for entry in entries:
                    key = _norm_url(entry['base_url'])
                    if key in merged:  # first source wins; keep any extra models
                        known = {m['id'] for m in merged[key]['models']}
                        merged[key]['models'] += [m for m in entry['models'] if m['id'] not in known]
                        continue
                    entry['suggested_type'] = type_map.get(key, 'openai')
                    merged[key] = entry
        self._errors = errors
        if not used:
            raise RuntimeError('; '.join(errors) or 'no catalog sources configured')
        self._entries = sorted(merged.values(), key=lambda e: e['name'].lower())
        self._fetched_at = time.time()
        self._sources_used = used
        self._save_disk()

    async def get(self, refresh: bool = False) -> Dict[str, Any]:
        async with self._lock:
            if self._entries is None:
                self._load_disk()
            stale = time.time() - self._fetched_at > CATALOG_TTL_SECONDS
            if refresh or self._entries is None or stale:
                try:
                    await self._fetch()
                except Exception as exc:
                    if self._entries is None:
                        raise
                    logger.warning('Free catalog refresh failed, serving cached copy: %s', exc)
            return {
                'entries': self._entries or [],
                'fetched_at': self._fetched_at,
                'sources': self._sources_used,
                'errors': self._errors,
                'stale': time.time() - self._fetched_at > CATALOG_TTL_SECONDS,
            }


free_catalog = FreeCatalog()
