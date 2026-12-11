"""Linux non-exclusive evdev controller backend (zero external dependencies)."""

from __future__ import annotations

import fcntl
import os
import struct
import time
from dataclasses import dataclass, field
from pathlib import Path

from .base import ControllerState

_EV_SYN = 0x00
_EV_KEY = 0x01
_EV_ABS = 0x03

_ABS_X = 0x00
_ABS_Y = 0x01
_ABS_Z = 0x02
_ABS_RX = 0x03
_ABS_RY = 0x04
_ABS_RZ = 0x05
_ABS_GAS = 0x09
_ABS_BRAKE = 0x0A
_ABS_HAT0X = 0x10
_ABS_HAT0Y = 0x11
_ABS_HAT3Y = 0x17

_INPUT_EVENT = struct.Struct("@llHHi")
_INPUT_ABSINFO = struct.Struct("6i")

_BTN_CODE_MAP: dict[int, str] = {
	0x130: "A",
	0x131: "B",
	0x132: "C",
	0x133: "X",
	0x134: "Y",
	0x135: "Z",
	0x136: "LB",
	0x137: "RB",
	0x13A: "BACK",
	0x13B: "START",
	0x13C: "GUIDE",
	0x13D: "L3",
	0x13E: "R3",
	0x220: "DPAD_UP",
	0x221: "DPAD_DOWN",
	0x222: "DPAD_LEFT",
	0x223: "DPAD_RIGHT",
}

_BTN_TL2 = 0x138
_BTN_TR2 = 0x139

_KEYBOARD_KEY_MASK = ((1 << 32) - 1) ^ 1
_CONTROLLER_DETECT_MASK = (((1 << 16) - 1) << 0x120) | (((1 << 15) - 1) << 0x130) | (((1 << 4) - 1) << 0x220)
_RESCAN_INTERVAL_S = 2.0


def _eviocgbit(ev: int, length: int) -> int:
	return (2 << 30) | (length << 16) | (ord("E") << 8) | (0x20 + ev)


def _eviocgabs(code: int) -> int:
	return (2 << 30) | (_INPUT_ABSINFO.size << 16) | (ord("E") << 8) | (0x40 + code)


def _is_controller_fd(fd: int) -> bool:
	try:
		ev_buf = bytearray(8)
		fcntl.ioctl(fd, _eviocgbit(0, len(ev_buf)), ev_buf)
		ev_mask = int.from_bytes(ev_buf, "little")
		if not (ev_mask & (1 << _EV_KEY)):
			return False
		key_buf = bytearray(96)
		fcntl.ioctl(fd, _eviocgbit(_EV_KEY, len(key_buf)), key_buf)
		key_mask = int.from_bytes(key_buf, "little")
		if (key_mask & _KEYBOARD_KEY_MASK) == _KEYBOARD_KEY_MASK:
			return False
		return bool(key_mask & _CONTROLLER_DETECT_MASK)
	except OSError:
		return False


@dataclass
class _PadDevice:
	path: str
	fd: int
	abs_bounds: dict[int, tuple[int, int]] = field(default_factory=dict)
	z_is_rx: bool = False
	rz_is_ry: bool = False
	has_analog_triggers: bool = False
	buttons: set[str] = field(default_factory=set)
	hat_x: int = 0
	hat_y: int = 0
	axes: dict[str, int] = field(
		default_factory=lambda: {
			"LX-": 0,
			"LX+": 0,
			"LY+": 0,
			"LY-": 0,
			"RX-": 0,
			"RX+": 0,
			"RY+": 0,
			"RY-": 0,
			"LT": 0,
			"RT": 0,
		}
	)


def _read_abs_mask(fd: int) -> int:
	buf = bytearray(8)
	try:
		fcntl.ioctl(fd, _eviocgbit(_EV_ABS, len(buf)), buf)
		return int.from_bytes(buf, "little")
	except OSError:
		return 0


def _read_abs_info(fd: int, code: int) -> tuple[int, int, int] | None:
	buf = bytearray(_INPUT_ABSINFO.size)
	try:
		fcntl.ioctl(fd, _eviocgabs(code), buf)
		val, minimum, maximum, _fuzz, _flat, _res = _INPUT_ABSINFO.unpack(buf)
		return val, minimum, maximum
	except OSError:
		return None


def _normalize_bipolar(value: int, minimum: int, maximum: int, invert: bool = False) -> tuple[int, int]:
	"""Return (negative_pct, positive_pct) in 0..100."""
	if maximum <= minimum:
		return 0, 0
	center = (minimum + maximum) // 2
	half = max(1, (maximum - minimum) // 2)
	delta = value - center
	if invert:
		delta = -delta
	if delta < 0:
		return min(100, (abs(delta) * 100) // half), 0
	if delta > 0:
		return 0, min(100, (delta * 100) // half)
	return 0, 0


def _normalize_unipolar(value: int, minimum: int, maximum: int) -> int:
	if maximum <= minimum:
		return 0
	clamped = min(max(value, minimum), maximum)
	return min(100, ((clamped - minimum) * 100) // (maximum - minimum))


class EvdevBackend:
	"""Non-exclusive /dev/input/event* reader for Linux game controllers."""

	def __init__(self, dev_input: str = "/dev/input") -> None:
		self._dev_input = dev_input
		self._devices: dict[str, _PadDevice] = {}
		self._last_scan = 0.0

	def _scan(self) -> None:
		now = time.monotonic()
		if now - self._last_scan < _RESCAN_INTERVAL_S and self._devices:
			return
		self._last_scan = now
		try:
			entries = sorted(Path(self._dev_input).glob("event*"))
		except OSError:
			return
		for entry in entries:
			p = str(entry)
			if p in self._devices:
				continue
			try:
				fd = os.open(p, os.O_RDONLY | os.O_NONBLOCK)
			except OSError:
				continue
			if not _is_controller_fd(fd):
				os.close(fd)
				continue
			abs_mask = _read_abs_mask(fd)
			abs_info = {
				code: info
				for code in (_ABS_X, _ABS_Y, _ABS_Z, _ABS_RX, _ABS_RY, _ABS_RZ, _ABS_GAS, _ABS_BRAKE)
				if (abs_mask & (1 << code)) and (info := _read_abs_info(fd, code)) is not None
			}
			bounds = {code: (mn, mx) for code, (_val, mn, mx) in abs_info.items()}

			# Universal SDL2 / Unity Linux gamepad convention:
			# If ABS_RX/ABS_RY exist, ABS_Z/ABS_RZ are LT/RT (e.g. Xbox xpad).
			# If ABS_RX/ABS_RY do NOT exist, ABS_Z/ABS_RZ are Right Stick X/Y,
			# and ABS_BRAKE/ABS_GAS are LT/RT (e.g. HID / SHANWAN / Android pads).
			has_rx_ry = (_ABS_RX in abs_info) or (_ABS_RY in abs_info)
			z_is_rx = (not has_rx_ry) and (_ABS_Z in abs_info)
			rz_is_ry = (not has_rx_ry) and (_ABS_RZ in abs_info)
			has_analog_triggers = (
				(_ABS_GAS in abs_info)
				or (_ABS_BRAKE in abs_info)
				or (has_rx_ry and ((_ABS_Z in abs_info) or (_ABS_RZ in abs_info)))
			)
			dev = _PadDevice(
				path=p,
				fd=fd,
				abs_bounds=bounds,
				z_is_rx=z_is_rx,
				rz_is_ry=rz_is_ry,
				has_analog_triggers=has_analog_triggers,
			)
			for code, (val, _mn, _mx) in abs_info.items():
				self._handle_abs(dev, code, val)
			self._devices[p] = dev

	def _drain_device(self, dev: _PadDevice) -> bool:
		while True:
			try:
				chunk = os.read(dev.fd, _INPUT_EVENT.size * 32)
			except BlockingIOError:
				return True
			except OSError:
				return False
			if not chunk:
				return False
			for off in range(0, len(chunk) - (len(chunk) % _INPUT_EVENT.size), _INPUT_EVENT.size):
				_sec, _usec, ev_type, code, value = _INPUT_EVENT.unpack_from(chunk, off)
				if ev_type == _EV_SYN:
					continue
				if ev_type == _EV_KEY:
					btn = self._map_button_code(dev, code)
					if btn:
						if value:
							dev.buttons.add(btn)
						else:
							dev.buttons.discard(btn)
				elif ev_type == _EV_ABS:
					self._handle_abs(dev, code, value)

	def _map_button_code(self, dev: _PadDevice, code: int) -> str | None:
		if code in _BTN_CODE_MAP:
			return _BTN_CODE_MAP[code]
		if code == _BTN_TL2:
			return None if dev.has_analog_triggers else "LT_BTN"
		if code == _BTN_TR2:
			return None if dev.has_analog_triggers else "RT_BTN"
		if 0x120 <= code <= 0x12F:
			return f"BUTTON_{code - 0x120 + 1}"
		if 0x2C0 <= code <= 0x2E7:
			return f"EXTRA_{code - 0x2C0 + 1}"
		if code >= 0x100:
			return f"EXTRA_{code:X}"
		return None

	def _handle_abs(self, dev: _PadDevice, code: int, value: int) -> None:
		if _ABS_HAT0X <= code <= _ABS_HAT3Y:
			if (code - _ABS_HAT0X) % 2 == 0:
				dev.hat_x = value
				dev.buttons.discard("DPAD_LEFT")
				dev.buttons.discard("DPAD_RIGHT")
				if value < 0:
					dev.buttons.add("DPAD_LEFT")
				elif value > 0:
					dev.buttons.add("DPAD_RIGHT")
			else:
				dev.hat_y = value
				dev.buttons.discard("DPAD_UP")
				dev.buttons.discard("DPAD_DOWN")
				if value < 0:
					dev.buttons.add("DPAD_UP")
				elif value > 0:
					dev.buttons.add("DPAD_DOWN")
		elif code == _ABS_X:
			mn, mx = dev.abs_bounds.get(_ABS_X, (-32768, 32767))
			dev.axes["LX-"], dev.axes["LX+"] = _normalize_bipolar(value, mn, mx)
		elif code == _ABS_Y:
			mn, mx = dev.abs_bounds.get(_ABS_Y, (-32768, 32767))
			# Linux evdev Y is negative=up, positive=down; invert to match XInput LY+=up.
			dev.axes["LY-"], dev.axes["LY+"] = _normalize_bipolar(value, mn, mx, invert=True)
		elif code == _ABS_RX:
			mn, mx = dev.abs_bounds.get(_ABS_RX, (-32768, 32767))
			dev.axes["RX-"], dev.axes["RX+"] = _normalize_bipolar(value, mn, mx)
		elif code == _ABS_RY:
			mn, mx = dev.abs_bounds.get(_ABS_RY, (-32768, 32767))
			dev.axes["RY-"], dev.axes["RY+"] = _normalize_bipolar(value, mn, mx, invert=True)
		elif code == _ABS_Z:
			mn, mx = dev.abs_bounds.get(_ABS_Z, (0, 255))
			if dev.z_is_rx:
				dev.axes["RX-"], dev.axes["RX+"] = _normalize_bipolar(value, mn, mx)
			else:
				dev.axes["LT"] = _normalize_unipolar(value, mn, mx)
		elif code == _ABS_RZ:
			mn, mx = dev.abs_bounds.get(_ABS_RZ, (0, 255))
			if dev.rz_is_ry:
				dev.axes["RY-"], dev.axes["RY+"] = _normalize_bipolar(value, mn, mx, invert=True)
			else:
				dev.axes["RT"] = _normalize_unipolar(value, mn, mx)
		elif code == _ABS_BRAKE:
			mn, mx = dev.abs_bounds.get(_ABS_BRAKE, (0, 255))
			dev.axes["LT"] = _normalize_unipolar(value, mn, mx)
		elif code == _ABS_GAS:
			mn, mx = dev.abs_bounds.get(_ABS_GAS, (0, 255))
			dev.axes["RT"] = _normalize_unipolar(value, mn, mx)

	def poll(self) -> ControllerState | None:
		self._scan()
		if not self._devices:
			return None
		dead: list[str] = []
		buttons: set[str] = set()
		axes: dict[str, int] = {
			"LX-": 0,
			"LX+": 0,
			"LY+": 0,
			"LY-": 0,
			"RX-": 0,
			"RX+": 0,
			"RY+": 0,
			"RY-": 0,
			"LT": 0,
			"RT": 0,
		}
		for path, dev in self._devices.items():
			if not self._drain_device(dev):
				dead.append(path)
				continue
			buttons.update(dev.buttons)
			for k, v in dev.axes.items():
				if v > axes[k]:
					axes[k] = v
		for path in dead:
			dev = self._devices.pop(path, None)
			if dev is not None:
				try:
					os.close(dev.fd)
				except OSError:
					pass
		if not self._devices:
			return None
		return ControllerState(buttons=frozenset(buttons), axes=axes)

	def close(self) -> None:
		for dev in self._devices.values():
			try:
				os.close(dev.fd)
			except OSError:
				pass
		self._devices.clear()
