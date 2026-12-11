"""Unit tests for Gaming Controller Access profiles, analog learning, backends, and mapper."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ADDON_PKG_PARENT = Path(__file__).resolve().parent.parent / "addon" / "globalPlugins"
if str(ADDON_PKG_PARENT) not in sys.path:
	sys.path.insert(0, str(ADDON_PKG_PARENT))

from gamingControllerAccess.backends.base import ControllerState, format_control_label  # noqa: E402
from gamingControllerAccess.backends.linux_evdev import (  # noqa: E402
	_ABS_BRAKE,
	_ABS_GAS,
	_ABS_RZ,
	_ABS_Z,
	EvdevBackend,
	_normalize_bipolar,
	_normalize_unipolar,
	_PadDevice,
)
from gamingControllerAccess.backends.windows_xinput import _stick_pct, _winmm_axis_pct  # noqa: E402
from gamingControllerAccess.learn import AnalogLearnTracker  # noqa: E402
from gamingControllerAccess.mapper import MappingEngine  # noqa: E402
from gamingControllerAccess.profiles import AppProfile, Binding, ControlSpec, ProfileStore  # noqa: E402


class FakeInjector:
	def __init__(self) -> None:
		self.events: list[tuple[str, list[str]]] = []

	def press(self, keys: list[str]) -> None:
		self.events.append(("press", list(keys)))

	def release(self, keys: list[str]) -> None:
		self.events.append(("release", list(keys)))


class FakeClock:
	def __init__(self) -> None:
		self.now = 0.0

	def __call__(self) -> float:
		return self.now

	def advance(self, seconds: float) -> None:
		self.now += seconds


class GamingControllerAccessTests(unittest.TestCase):
	def test_profile_store_save_export_import(self) -> None:
		with tempfile.TemporaryDirectory() as tmp:
			tmp_path = Path(tmp)
			store = ProfileStore(tmp_path / "profiles")
			self.assertEqual(store.list_profiles(), [])

			profile = AppProfile(
				app_name="shadow_game",
				window_title="Shadow of the Crown",
				bindings=[
					Binding(control="axis:LY-", keys=["downArrow"], threshold=40),
					Binding(control="button:A", keys=["space"], threshold=100),
				],
			)
			store.save(profile)
			self.assertEqual(len(store.list_profiles()), 1)

			exported = tmp_path / "shared.json"
			store.export_profile("shadow_game", exported)
			self.assertTrue(store.delete("shadow_game"))
			self.assertEqual(store.list_profiles(), [])

			imported = store.import_profile(exported)
			self.assertEqual(imported.app_name, "shadow_game")
			self.assertEqual(len(imported.bindings), 2)
			self.assertEqual(imported.bindings[0].display_text(), "Left Stick Down (40%) -> downArrow")
			self.assertEqual(format_control_label("button:A"), "A Button")

	def test_analog_learn_tracker_40_and_100(self) -> None:
		tracker = AnalogLearnTracker()
		self.assertIsNone(tracker.feed(ControllerState(axes={"LY-": 22})))
		self.assertIsNone(tracker.feed(ControllerState(axes={"LY-": 41})))
		learned = tracker.feed(ControllerState(axes={"LY-": 5}))
		self.assertIsNotNone(learned)
		assert learned is not None
		self.assertEqual(learned.control, "axis:LY-")
		self.assertEqual(learned.threshold, 40)

		self.assertIsNone(tracker.feed(ControllerState(axes={"LY-": 55})))
		self.assertIsNone(tracker.feed(ControllerState(axes={"LY-": 100})))
		learned_full = tracker.feed(ControllerState(axes={"LY-": 0}))
		self.assertIsNotNone(learned_full)
		assert learned_full is not None
		self.assertEqual(learned_full.control, "axis:LY-")
		self.assertEqual(learned_full.threshold, 100)

		self.assertIsNone(tracker.feed(ControllerState(buttons=frozenset({"A"}))))
		learned_btn = tracker.feed(ControllerState(buttons=frozenset()))
		self.assertIsNotNone(learned_btn)
		assert learned_btn is not None
		self.assertEqual(learned_btn.control, "button:A")
		self.assertEqual(learned_btn.threshold, 100)

	def test_mapper_multi_threshold_settle_and_hysteresis(self) -> None:
		clock = FakeClock()
		inj = FakeInjector()
		engine = MappingEngine(inj, clock=clock, settle_window_s=0.04)
		engine.set_profile(
			AppProfile(
				app_name="game",
				bindings=[
					Binding(control="axis:LY-", keys=["shift", "space"], threshold=40),
					Binding(control="axis:LY-", keys=["control", "space"], threshold=100),
				],
			)
		)

		engine.step(ControllerState(axes={"LY-": 45}))
		self.assertEqual(inj.events, [])
		clock.advance(0.05)
		engine.step(ControllerState(axes={"LY-": 45}))
		self.assertEqual(inj.events, [("press", ["shift", "space"])])

		engine.step(ControllerState(axes={"LY-": 30}))
		self.assertEqual(len(inj.events), 1)
		engine.step(ControllerState(axes={"LY-": 25}))
		self.assertEqual(inj.events[-1], ("release", ["shift", "space"]))

		inj.events.clear()
		engine.step(ControllerState(axes={"LY-": 45}))
		clock.advance(0.01)
		engine.step(ControllerState(axes={"LY-": 100}))
		self.assertEqual(inj.events, [("press", ["control", "space"])])

		engine.release_all()
		self.assertEqual(inj.events[-1], ("release", ["control", "space"]))

	def test_backend_axis_normalization(self) -> None:
		ly_down, ly_up = _normalize_bipolar(-32768, -32768, 32767, invert=True)
		self.assertEqual((ly_up, ly_down), (100, 0))
		ly_down, ly_up = _normalize_bipolar(32767, -32768, 32767, invert=True)
		self.assertEqual((ly_up, ly_down), (0, 100))
		self.assertEqual(_normalize_unipolar(128, 0, 255), 50)

		neg, pos = _stick_pct(-32768)
		assert (neg, pos) == (100, 0)
		neg, pos = _stick_pct(32767)
		assert (neg, pos) == (0, 100)

	def test_hid_right_stick_abs_z_rz_and_gas_brake(self) -> None:
		backend = EvdevBackend()
		dev = _PadDevice(
			path="/dev/input/event17",
			fd=-1,
			abs_bounds={
				_ABS_Z: (0, 255),
				_ABS_RZ: (0, 255),
				_ABS_GAS: (0, 255),
				_ABS_BRAKE: (0, 255),
			},
			z_is_rx=True,
			rz_is_ry=True,
		)
		# Resting center (127) on Z/RZ should be ~0% on RX/RY and 0% on LT/RT.
		backend._handle_abs(dev, _ABS_Z, 127)
		backend._handle_abs(dev, _ABS_RZ, 127)
		backend._handle_abs(dev, _ABS_GAS, 0)
		backend._handle_abs(dev, _ABS_BRAKE, 0)
		self.assertEqual(dev.axes["RT"], 0)
		self.assertEqual(dev.axes["LT"], 0)
		self.assertEqual(dev.axes["RX-"], 0)
		self.assertEqual(dev.axes["RY+"], 0)

		# Push Right Stick Up (ABS_RZ -> 0) and Left (ABS_Z -> 0)
		backend._handle_abs(dev, _ABS_RZ, 0)
		backend._handle_abs(dev, _ABS_Z, 0)
		self.assertEqual(dev.axes["RY+"], 100)
		self.assertEqual(dev.axes["RX-"], 100)
		self.assertEqual(dev.axes["RT"], 0)

		# Pull Right Trigger (ABS_GAS -> 255)
		backend._handle_abs(dev, _ABS_GAS, 255)
		self.assertEqual(dev.axes["RT"], 100)

	def test_universal_button_mapping_and_winmm_axes(self) -> None:
		backend = EvdevBackend()
		dev_analog = _PadDevice(path="/dev/input/event17", fd=-1, has_analog_triggers=True)
		dev_digital = _PadDevice(path="/dev/input/event18", fd=-1, has_analog_triggers=False)
		self.assertEqual(backend._map_button_code(dev_analog, 0x132), "C")
		self.assertEqual(backend._map_button_code(dev_analog, 0x135), "Z")
		self.assertIsNone(backend._map_button_code(dev_analog, 0x138))
		self.assertEqual(backend._map_button_code(dev_digital, 0x138), "LT_BTN")
		self.assertEqual(backend._map_button_code(dev_analog, 0x2C0), "EXTRA_1")
		self.assertEqual(format_control_label("button:EXTRA_1"), "Extra Button 1")
		self.assertEqual(format_control_label("button:BUTTON_15"), "Button 15")

		self.assertEqual(_winmm_axis_pct(0, 0, 65535, invert=True), (0, 100))
		self.assertEqual(_winmm_axis_pct(65535, 0, 65535, invert=True), (100, 0))

	def test_controller_combo_learn_and_mapper(self) -> None:
		tracker = AnalogLearnTracker()
		# Hold LT (82%), then push Right Stick Up (91%), then release both.
		self.assertIsNone(tracker.feed(ControllerState(axes={"LT": 82})))
		self.assertIsNone(tracker.feed(ControllerState(axes={"LT": 82, "RY+": 91})))
		self.assertIsNone(tracker.feed(ControllerState(axes={"LT": 82, "RY+": 0})))
		learned = tracker.feed(ControllerState(axes={"LT": 0, "RY+": 0}))
		self.assertIsNotNone(learned)
		assert learned is not None
		self.assertEqual(
			learned.controls,
			[ControlSpec("axis:LT", 80), ControlSpec("axis:RY+", 90)],
		)

		clock = FakeClock()
		inj = FakeInjector()
		engine = MappingEngine(inj, clock=clock)
		combo = Binding(
			control="axis:LT",
			keys=["control", "alt", "h"],
			controls=[ControlSpec("axis:LT", 80), ControlSpec("axis:RY+", 90)],
		)
		single_up = Binding(control="axis:RY+", keys=["upArrow"], threshold=50)
		engine.set_profile(AppProfile(app_name="game", bindings=[single_up, combo]))

		# Holding LT + RY+ triggers combo and suppresses single_up
		engine.step(ControllerState(axes={"LT": 85, "RY+": 95}))
		self.assertEqual(inj.events, [("press", ["control", "alt", "h"])])

		# Releasing RY+ releases combo
		engine.step(ControllerState(axes={"LT": 85, "RY+": 0}))
		self.assertEqual(inj.events[-1], ("release", ["control", "alt", "h"]))

		# Staggered combo press (RY+ pressed 300 ms before LT) must NOT misfire single_up
		inj.events.clear()
		engine.step(ControllerState(axes={"LT": 0, "RY+": 95}))
		self.assertEqual(inj.events, [])
		clock.advance(0.300)
		engine.step(ControllerState(axes={"LT": 0, "RY+": 95}))
		self.assertEqual(inj.events, [])
		engine.step(ControllerState(axes={"LT": 85, "RY+": 95}))
		self.assertEqual(inj.events, [("press", ["control", "alt", "h"])])
		# Releasing RY+ then LT releases combo and does NOT fire single_up
		engine.step(ControllerState(axes={"LT": 85, "RY+": 0}))
		engine.step(ControllerState(axes={"LT": 0, "RY+": 0}))
		self.assertEqual(inj.events, [("press", ["control", "alt", "h"]), ("release", ["control", "alt", "h"])])

		# Pressing and releasing RY+ alone (without LT) fires single_up on release
		inj.events.clear()
		engine.step(ControllerState(axes={"LT": 0, "RY+": 95}))
		self.assertEqual(inj.events, [])
		engine.step(ControllerState(axes={"LT": 0, "RY+": 0}))
		self.assertEqual(inj.events, [("press", ["upArrow"]), ("release", ["upArrow"])])


if __name__ == "__main__":
	unittest.main()
