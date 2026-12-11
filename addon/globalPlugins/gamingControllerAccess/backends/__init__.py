"""Cross-platform game controller backend selection."""

from __future__ import annotations

import sys
from typing import TYPE_CHECKING

if TYPE_CHECKING:
	from .base import ControllerBackend


def create_backend() -> ControllerBackend:
	"""Return the appropriate controller backend for the current OS."""
	if sys.platform == "win32":
		from .windows_xinput import XInputBackend

		return XInputBackend()
	from .linux_evdev import EvdevBackend

	return EvdevBackend()
