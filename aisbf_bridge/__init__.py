"""
Copyleft (C) 2026 Stefy Lanza <stefy@nexlab.net>

AISBF - AI Service Broker Framework || AI Should Be Free

aisbf-bridge: run a local coding-agent CLI (e.g. the claude CLI logged in to a
Claude subscription) on your own machine and expose it to an AISBF server as a
normal provider, over the same outbound WSS broker used by CoderAI.

Stdlib-only apart from the ``websockets`` package, and deliberately independent
of the ``aisbf`` server package so it can be installed on a laptop.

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

__version__ = "0.1.0"
