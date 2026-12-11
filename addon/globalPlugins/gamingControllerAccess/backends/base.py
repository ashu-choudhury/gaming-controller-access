"""Normalized controller state, control identifiers, and backend interface."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol

BUTTON_LABELS: dict[str, str] = {
	"A": "A Button",
	"B": "B Button",
	"C": "C Button",
	"X": "X Button",
	"Y": "Y Button",
	"Z": "Z Button",
	"LB": "Left Bumper (LB)",
	"RB": "Right Bumper (RB)",
	"LT_BTN": "Left Trigger Button (L2)",
	"RT_BTN": "Right Trigger Button (R2)",
	"BACK": "Back / View Button",
	"START": "Start / Menu Button",
	"GUIDE": "Guide / Home Button",
	"L3": "Left Stick Click (L3)",
	"R3": "Right Stick Click (R3)",
	"DPAD_UP": "D-Pad Up",
	"DPAD_DOWN": "D-Pad Down",
	"DPAD_LEFT": "D-Pad Left",
	"DPAD_RIGHT": "D-Pad Right",
}

AXIS_LABELS: dict[str, str] = {
	"LX-": "Left Stick Left",
	"LX+": "Left Stick Right",
	"LY+": "Left Stick Up",
	"LY-": "Left Stick Down",
	"RX-": "Right Stick Left",
	"RX+": "Right Stick Right",
	"RY+": "Right Stick Up",
	"RY-": "Right Stick Down",
	"LT": "Left Trigger (LT)",
	"RT": "Right Trigger (RT)",
}


@dataclass(frozen=True)
class ControllerState:
	"""Normalized snapshot of a game controller."""

	buttons: frozenset[str] = frozenset()
	axes: dict[str, int] = field(default_factory=dict)

	def deflection(self, control_id: str) -> int:
		"""Return 0..100 deflection for an axis control, or 100/0 for a button."""
		if control_id.startswith("button:"):
			btn = control_id.split(":", 1)[1]
			return 100 if btn in self.buttons else 0
		if control_id.startswith("axis:"):
			axis = control_id.split(":", 1)[1]
			return self.axes.get(axis, 0)
		return 0


def format_control_label(control_id: str, threshold: int | None = None) -> str:
	"""Return a human-readable label for a controller control ID."""
	if control_id.startswith("button:"):
		btn = control_id.split(":", 1)[1]
		if btn in BUTTON_LABELS:
			return BUTTON_LABELS[btn]
		if btn.startswith("BUTTON_"):
			return f"Button {btn.split('_', 1)[1]}"
		if btn.startswith("EXTRA_"):
			return f"Extra Button {btn.split('_', 1)[1]}"
		return btn
	if control_id.startswith("axis:"):
		axis = control_id.split(":", 1)[1]
		name = AXIS_LABELS.get(axis, axis)
		if threshold is not None:
			return f"{name} ({threshold}%)"
		return name
	return control_id


class ControllerBackend(Protocol):
	"""Interface implemented by OS-specific controller readers."""

	def poll(self) -> ControllerState | None:
		"""Return the current combined controller state, or None if no controller is connected."""
		...

	def close(self) -> None:
		"""Release any OS handles held by the backend."""
		...
