"""Controller input learning helper with combo/chord and analog peak-percentage tracking."""

from __future__ import annotations

from dataclasses import dataclass, field

from .backends.base import ControllerState
from .profiles import ControlSpec

_ENGAGE_PCT = 20
_RELEASE_PCT = 12


def snap_percentage(pct: int) -> int:
	"""Snap a measured analog peak (20..100) to the nearest 5%."""
	clamped = max(20, min(100, pct))
	return min(100, max(20, round(clamped / 5) * 5))


@dataclass(frozen=True)
class LearnedControl:
	control: str
	threshold: int
	controls: list[ControlSpec] = field(default_factory=list)

	def __post_init__(self) -> None:
		if not self.controls:
			object.__setattr__(self, "controls", [ControlSpec(control=self.control, threshold=self.threshold)])


class AnalogLearnTracker:
	"""Tracks a single control or multi-control combo gesture until all controls are released."""

	def __init__(self) -> None:
		self._peaks: dict[str, int] = {}
		self._order: list[str] = []
		self._baseline_axes: dict[str, int] = {}
		self._baseline_buttons: frozenset[str] = frozenset()

	def set_baseline(self, state: ControllerState | None) -> None:
		"""Record resting controller state so noisy/centered axes do not false-trigger."""
		if state is None:
			self._baseline_axes = {}
			self._baseline_buttons = frozenset()
		else:
			self._baseline_axes = dict(state.axes)
			self._baseline_buttons = state.buttons

	def feed(self, state: ControllerState) -> LearnedControl | None:
		"""Feed a controller snapshot; returns LearnedControl once all engaged controls release."""
		currently_held = False

		# 1. Track any newly or currently pressed buttons
		for btn in sorted(state.buttons - self._baseline_buttons):
			cid = f"button:{btn}"
			if cid not in self._peaks:
				self._peaks[cid] = 100
				self._order.append(cid)
			currently_held = True

		# 2. Track any axes pushed >= _ENGAGE_PCT above baseline
		for axis, val in state.axes.items():
			base = self._baseline_axes.get(axis, 0)
			delta = val - base
			cid = f"axis:{axis}"
			if delta >= _ENGAGE_PCT:
				if cid not in self._peaks:
					self._peaks[cid] = val
					self._order.append(cid)
				elif val > self._peaks[cid]:
					self._peaks[cid] = val
				currently_held = True
			elif cid in self._peaks and delta > _RELEASE_PCT:
				if val > self._peaks[cid]:
					self._peaks[cid] = val
				currently_held = True

		if not self._peaks:
			return None
		if currently_held:
			return None

		# Everything engaged has returned to rest -> finalize gesture
		specs = [
			ControlSpec(
				control=cid,
				threshold=100 if cid.startswith("button:") else snap_percentage(self._peaks[cid]),
			)
			for cid in self._order
		]
		result = LearnedControl(
			control=specs[0].control,
			threshold=specs[0].threshold,
			controls=specs,
		)
		self.reset()
		return result

	def reset(self) -> None:
		self._peaks.clear()
		self._order.clear()
