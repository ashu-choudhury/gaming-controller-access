"""Runtime controller-to-keyboard mapper with combo/chord support, hysteresis, and exclusive analog zones."""

from __future__ import annotations

import threading
import time
from collections import defaultdict
from typing import Callable, Protocol

from .backends.base import ControllerBackend, ControllerState
from .profiles import AppProfile, Binding, ControlSpec

_POLL_INTERVAL_S = 0.008  # ~125 Hz
_SETTLE_WINDOW_S = 0.04  # 40 ms settle window for multi-threshold axes


class KeyInjector(Protocol):
	"""Abstraction for pressing and releasing a key combination."""

	def press(self, keys: list[str]) -> None: ...

	def release(self, keys: list[str]) -> None: ...


class NVDAKeyInjector:
	"""Injects key down/up events through NVDA/Linda's winUser.keybd_event."""

	def _resolve(self, keys: list[str]) -> list[tuple[int, int, int]]:
		import keyboardHandler
		import winUser

		gesture = keyboardHandler.KeyboardInputGesture.fromName("+".join(keys))
		vk_win = getattr(keyboardHandler, "VK_WIN", 0x5B)
		vk_numlock = getattr(winUser, "VK_NUMLOCK", 0x90)
		seq: list[tuple[int, int, int]] = []
		for vk, ext in gesture.generalizedModifiers:
			if vk == vk_win:
				vk = winUser.VK_LWIN
			elif vk == vk_numlock:
				continue
			seq.append((vk, 0, ext))
		seq.append((gesture.vkCode, gesture.scanCode, gesture.isExtended))
		return seq

	def press(self, keys: list[str]) -> None:
		import keyboardHandler
		import winUser

		seq = self._resolve(keys)
		with keyboardHandler.ignoreInjection():
			for vk, scan, ext in seq:
				winUser.keybd_event(vk, scan, ext, 0)

	def release(self, keys: list[str]) -> None:
		import keyboardHandler
		import winUser

		seq = self._resolve(keys)
		with keyboardHandler.ignoreInjection():
			for vk, scan, ext in reversed(seq):
				winUser.keybd_event(vk, scan, ext + 2, 0)


def _release_threshold(threshold: int, is_axis: bool) -> int:
	if not is_axis:
		return 0
	return max(10, threshold - 15)


def _spec_pressed(state: ControllerState, spec: ControlSpec) -> bool:
	return state.deflection(spec.control) >= spec.threshold


def _spec_released(state: ControllerState, spec: ControlSpec) -> bool:
	is_axis = spec.control.startswith("axis:")
	return state.deflection(spec.control) <= _release_threshold(spec.threshold, is_axis)


class MappingEngine:
	"""Evaluates controller state against an AppProfile and injects key events."""

	def __init__(
		self,
		injector: KeyInjector,
		clock: Callable[[], float] = time.monotonic,
		settle_window_s: float = _SETTLE_WINDOW_S,
	) -> None:
		self._injector = injector
		self._clock = clock
		self._settle_window_s = settle_window_s
		self._profile: AppProfile | None = None
		self._combos: list[Binding] = []
		self._combo_members: set[str] = set()
		self._active_combos: dict[int, Binding] = {}
		self._grouped: dict[str, list[Binding]] = {}
		self._active: dict[str, Binding] = {}
		self._pending_since: dict[str, tuple[Binding, float]] = {}
		self._deferred_single: dict[str, Binding] = {}
		self._combo_consumed_until_release: set[str] = set()

	def set_profile(self, profile: AppProfile | None) -> None:
		self.release_all()
		self._profile = profile
		self._combos.clear()
		self._combo_members.clear()
		self._grouped.clear()
		if profile is None:
			return
		groups: dict[str, list[Binding]] = defaultdict(list)
		for b in profile.bindings:
			if len(b.controls) > 1:
				self._combos.append(b)
				for spec in b.controls:
					self._combo_members.add(spec.control)
			else:
				groups[b.control].append(b)
		self._combos.sort(key=lambda b: (len(b.controls), max(c.threshold for c in b.controls)), reverse=True)
		for ctrl, items in groups.items():
			items.sort(key=lambda item: item.threshold, reverse=True)
			self._grouped[ctrl] = items

	def release_all(self) -> None:
		for binding in list(self._active_combos.values()):
			try:
				self._injector.release(binding.keys)
			except Exception:  # noqa: BLE001
				pass
		self._active_combos.clear()
		for binding in list(self._active.values()):
			try:
				self._injector.release(binding.keys)
			except Exception:  # noqa: BLE001
				pass
		self._active.clear()
		self._pending_since.clear()
		self._deferred_single.clear()
		self._combo_consumed_until_release.clear()

	def step(self, state: ControllerState) -> None:
		"""Evaluate one controller snapshot and emit any key presses/releases."""
		now = self._clock()
		consumed_controls: set[str] = set()

		# Clear combo-consumed latch once a control returns to rest.
		for cid in list(self._combo_consumed_until_release):
			is_axis = cid.startswith("axis:")
			if state.deflection(cid) <= (10 if is_axis else 0):
				self._combo_consumed_until_release.discard(cid)

		# 1. Evaluate multi-control combos (longest first)
		for idx, combo in enumerate(self._combos):
			if idx in self._active_combos:
				if any(_spec_released(state, spec) for spec in combo.controls):
					self._injector.release(combo.keys)
					del self._active_combos[idx]
				else:
					consumed_controls.update(spec.control for spec in combo.controls)
				continue

			if any(spec.control in consumed_controls for spec in combo.controls):
				continue

			if all(_spec_pressed(state, spec) for spec in combo.controls):
				for spec in combo.controls:
					consumed_controls.add(spec.control)
					self._combo_consumed_until_release.add(spec.control)
					self._deferred_single.pop(spec.control, None)
					held_single = self._active.pop(spec.control, None)
					if held_single is not None:
						self._injector.release(held_single.keys)
					self._pending_since.pop(spec.control, None)
				self._injector.press(combo.keys)
				if combo.mode == "tap":
					self._injector.release(combo.keys)
				else:
					self._active_combos[idx] = combo

		# 2. Evaluate single-control bindings
		for control_id, bindings in self._grouped.items():
			if control_id in consumed_controls or control_id in self._combo_consumed_until_release:
				self._deferred_single.pop(control_id, None)
				continue
			is_axis = control_id.startswith("axis:")
			val = state.deflection(control_id)
			active = self._active.get(control_id)

			if active is not None:
				rel = _release_threshold(active.threshold, is_axis)
				if val <= rel:
					self._injector.release(active.keys)
					del self._active[control_id]
					self._pending_since.pop(control_id, None)
				continue

			# Industry-standard chorded single-key handling (QMK / reWASD Fire-on-Release):
			# If this control is also part of a combo, defer firing its single binding until
			# the user releases it without completing a combo.
			if control_id in self._combo_members:
				deferred = self._deferred_single.get(control_id)
				if deferred is not None:
					if val <= _release_threshold(deferred.threshold, is_axis):
						del self._deferred_single[control_id]
						self._injector.press(deferred.keys)
						self._injector.release(deferred.keys)
					continue
				for b in bindings:
					if val >= b.threshold:
						self._deferred_single[control_id] = b
						break
				continue

			matched: Binding | None = None
			for b in bindings:
				if val >= b.threshold:
					matched = b
					break

			if matched is None:
				self._pending_since.pop(control_id, None)
				continue

			highest_threshold = bindings[0].threshold
			if is_axis and matched.threshold < highest_threshold:
				pending = self._pending_since.get(control_id)
				if pending is None or pending[0] is not matched:
					self._pending_since[control_id] = (matched, now)
					continue
				if now - pending[1] < self._settle_window_s:
					continue

			self._pending_since.pop(control_id, None)
			self._injector.press(matched.keys)
			if matched.mode == "tap":
				self._injector.release(matched.keys)
			else:
				self._active[control_id] = matched


class MapperRunner:
	"""Background polling loop that runs MappingEngine when an app profile is active."""

	def __init__(self, backend: ControllerBackend, injector: KeyInjector | None = None) -> None:
		self._backend = backend
		self._engine = MappingEngine(injector or NVDAKeyInjector())
		self._lock = threading.Lock()
		self._paused = False
		self._stop_event = threading.Event()
		self._thread = threading.Thread(target=self._run, name="GamingControllerAccessMapper", daemon=True)

	def start(self) -> None:
		if not self._thread.is_alive():
			self._thread.start()

	def stop(self) -> None:
		self._stop_event.set()
		if self._thread.is_alive():
			self._thread.join(timeout=1.0)
		with self._lock:
			self._engine.release_all()
		self._backend.close()

	def set_profile(self, profile: AppProfile | None) -> None:
		with self._lock:
			self._engine.set_profile(profile)

	def set_paused(self, paused: bool) -> None:
		with self._lock:
			self._paused = paused
			if paused:
				self._engine.release_all()

	def _run(self) -> None:
		while not self._stop_event.is_set():
			with self._lock:
				active = (not self._paused) and (self._engine._profile is not None)
			if active:
				state = self._backend.poll()
				if state is not None:
					with self._lock:
						if not self._paused:
							self._engine.step(state)
				self._stop_event.wait(_POLL_INTERVAL_S)
			else:
				self._stop_event.wait(0.05)
