"""
Copyleft (C) 2026 Stefy Lanza <stefy@nexlab.net>

AISBF - AI Service Broker Framework || AI Should Be Free

Codex CLI mode detection (server-side ``codex exec`` for Codex providers).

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
import shutil
from typing import Optional

CODEX_CLI_MODE: bool = False
CODEX_CLI_PATH: Optional[str] = None


def detect_codex_cli() -> bool:
    global CODEX_CLI_MODE, CODEX_CLI_PATH
    path = shutil.which('codex')
    if path:
        CODEX_CLI_MODE = True
        CODEX_CLI_PATH = path
        return True
    return False
