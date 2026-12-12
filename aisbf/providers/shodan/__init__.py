"""
Copyright (C) 2026 Stefy Lanza <stefy@nexlab.net>

AISBF - AI Service Broker Framework || AI Should Be Free

"shodan" last-resort provider package.

The discovery/validation/failover engine in ``open_router_engine.py`` is
vendored from Pasquale Minervini's open-router project
(https://github.com/pminervini/open-router); full credit for that engine is his.
The AISBF-specific adapter (runtime.py, handler.py) wraps it as a provider.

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
from .handler import ShodanProviderHandler

__all__ = ["ShodanProviderHandler"]
