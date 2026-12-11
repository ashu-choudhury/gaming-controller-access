"""Universal Windows controller backend: XInput (with Guide button) + WinMM (DirectInput/HID)."""

from __future__ import annotations

import ctypes
from ctypes import wintypes

from .base import ControllerState

_XINPUT_DLLS = ("XInput1_4.dll", "XInput9_1_0.dll", "XInput1_3.dll")

_BUTTON_MAP: tuple[tuple[int, str], ...] = (
	(0x0001, "DPAD_UP"),
	(0x0002, "DPAD_DOWN"),
	(0x0004, "DPAD_LEFT"),
	(0x0008, "DPAD_RIGHT"),
	(0x0010, "START"),
	(0x0020, "BACK"),
	(0x0040, "L3"),
	(0x0080, "R3"),
	(0x0100, "LB"),
	(0x0200, "RB"),
	(0x0400, "GUIDE"),  # Available via XInputGetStateEx (ordinal 100)
	(0x1000, "A"),
	(0x2000, "B"),
	(0x4000, "X"),
	(0x8000, "Y"),
)

_WINMM_BUTTON_NAMES: tuple[str, ...] = (
	"A",
	"B",
	"X",
	"Y",
	"LB",
	"RB",
	"BACK",
	"START",
	"L3",
	"R3",
	"GUIDE",
)

_JOY_RETURNALL = 0x000000FF
_JOY_POVCENTERED = 0xFFFF


class _XINPUT_GAMEPAD(ctypes.Structure):
	_fields_ = [
		("wButtons", wintypes.WORD),
		("bLeftTrigger", wintypes.BYTE),
		("bRightTrigger", wintypes.BYTE),
		("sThumbLX", ctypes.c_short),
		("sThumbLY", ctypes.c_short),
		("sThumbRX", ctypes.c_short),
		("sThumbRY", ctypes.c_short),
	]


class _XINPUT_STATE(ctypes.Structure):
	_fields_ = [
		("dwPacketNumber", wintypes.DWORD),
		("Gamepad", _XINPUT_GAMEPAD),
	]


class _JOYINFOEX(ctypes.Structure):
	_fields_ = [
		("dwSize", wintypes.DWORD),
		("dwFlags", wintypes.DWORD),
		("dwXpos", wintypes.DWORD),
		("dwYpos", wintypes.DWORD),
		("dwZpos", wintypes.DWORD),
		("dwRpos", wintypes.DWORD),
		("dwUpos", wintypes.DWORD),
		("dwVpos", wintypes.DWORD),
		("dwButtons", wintypes.DWORD),
		("dwButtonNumber", wintypes.DWORD),
		("dwPOV", wintypes.DWORD),
		("dwReserved1", wintypes.DWORD),
		("dwReserved2", wintypes.DWORD),
	]


class _JOYCAPSW(ctypes.Structure):
	_fields_ = [
		("wMid", wintypes.WORD),
		("wPid", wintypes.WORD),
		("szPname", wintypes.WCHAR * 32),
		("wXmin", wintypes.UINT),
		("wXmax", wintypes.UINT),
		("wYmin", wintypes.UINT),
		("wYmax", wintypes.UINT),
		("wZmin", wintypes.UINT),
		("wZmax", wintypes.UINT),
		("wNumButtons", wintypes.UINT),
		("wPeriodMin", wintypes.UINT),
		("wPeriodMax", wintypes.UINT),
		("wRmin", wintypes.UINT),
		("wRmax", wintypes.UINT),
		("wUmin", wintypes.UINT),
		("wUmax", wintypes.UINT),
		("wVmin", wintypes.UINT),
		("wVmax", wintypes.UINT),
		("wCaps", wintypes.UINT),
		("wMaxAxes", wintypes.UINT),
		("wNumAxes", wintypes.UINT),
		("wMaxButtons", wintypes.UINT),
		("szRegKey", wintypes.WCHAR * 32),
		("szOEMVxD", wintypes.WCHAR * 260),
	]


def _load_xinput():
	for name in _XINPUT_DLLS:
		try:
			dll = ctypes.WinDLL(name)
			# Try ordinal 100 (XInputGetStateEx) first for Guide button support.
			try:
				fn_ex = ctypes.WINFUNCTYPE(wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(_XINPUT_STATE))(
					(100, dll)
				)
				return dll, fn_ex
			except Exception:  # noqa: BLE001
				dll.XInputGetState.argtypes = [wintypes.DWORD, ctypes.POINTER(_XINPUT_STATE)]
				dll.XInputGetState.restype = wintypes.DWORD
				return dll, dll.XInputGetState
		except OSError:
			continue
	return None, None


def _load_winmm():
	try:
		winmm = ctypes.WinDLL("winmm.dll")
		winmm.joyGetPosEx.argtypes = [wintypes.UINT, ctypes.POINTER(_JOYINFOEX)]
		winmm.joyGetPosEx.restype = wintypes.UINT
		winmm.joyGetDevCapsW.argtypes = [wintypes.UINT, ctypes.POINTER(_JOYCAPSW), wintypes.UINT]
		winmm.joyGetDevCapsW.restype = wintypes.UINT
		return winmm
	except OSError:
		return None


def _stick_pct(value: int) -> tuple[int, int]:
	"""Return (negative_pct, positive_pct) in 0..100 for a signed 16-bit stick axis."""
	if value < 0:
		return min(100, (abs(value) * 100) // 32768), 0
	if value > 0:
		return 0, min(100, (value * 100) // 32767)
	return 0, 0


def _winmm_axis_pct(value: int, minimum: int, maximum: int, invert: bool = False) -> tuple[int, int]:
	"""Normalize an unsigned WinMM axis (typically 0..65535) into (neg_pct, pos_pct)."""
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


def _empty_axes() -> dict[str, int]:
	return {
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


class WindowsUniversalBackend:
	"""Polls XInput (Xbox/XInput) and WinMM (DirectInput/HID/generic) controllers on Windows."""

	def __init__(self) -> None:
		self._xinput_dll, self._xinput_get_state = _load_xinput()
		self._winmm = _load_winmm()
		self._caps_cache: dict[int, _JOYCAPSW] = {}

	def _poll_xinput(self, buttons: set[str], axes: dict[str, int]) -> bool:
		if self._xinput_get_state is None:
			return False
		state = _XINPUT_STATE()
		connected = False
		for idx in range(4):
			if self._xinput_get_state(idx, ctypes.byref(state)) != 0:
				continue
			connected = True
			gp = state.Gamepad
			for mask, name in _BUTTON_MAP:
				if gp.wButtons & mask:
					buttons.add(name)
			lx_n, lx_p = _stick_pct(gp.sThumbLX)
			ly_n, ly_p = _stick_pct(gp.sThumbLY)
			rx_n, rx_p = _stick_pct(gp.sThumbRX)
			ry_n, ry_p = _stick_pct(gp.sThumbRY)
			lt = min(100, (gp.bLeftTrigger * 100) // 255)
			rt = min(100, (gp.bRightTrigger * 100) // 255)
			axes["LX-"] = max(axes["LX-"], lx_n)
			axes["LX+"] = max(axes["LX+"], lx_p)
			axes["LY+"] = max(axes["LY+"], ly_p)
			axes["LY-"] = max(axes["LY-"], ly_n)
			axes["RX-"] = max(axes["RX-"], rx_n)
			axes["RX+"] = max(axes["RX+"], rx_p)
			axes["RY+"] = max(axes["RY+"], ry_p)
			axes["RY-"] = max(axes["RY-"], ry_n)
			axes["LT"] = max(axes["LT"], lt)
			axes["RT"] = max(axes["RT"], rt)
		return connected

	def _poll_winmm(self, buttons: set[str], axes: dict[str, int], xinput_active: bool) -> bool:
		if self._winmm is None:
			return False
		info = _JOYINFOEX()
		info.dwSize = ctypes.sizeof(_JOYINFOEX)
		info.dwFlags = _JOY_RETURNALL
		connected = False
		for joy_id in range(16):
			if self._winmm.joyGetPosEx(joy_id, ctypes.byref(info)) != 0:
				self._caps_cache.pop(joy_id, None)
				continue
			caps = self._caps_cache.get(joy_id)
			if caps is None:
				caps = _JOYCAPSW()
				if self._winmm.joyGetDevCapsW(joy_id, ctypes.byref(caps), ctypes.sizeof(_JOYCAPSW)) != 0:
					continue
				self._caps_cache[joy_id] = caps
			# Avoid double-reading XInput controllers through WinMM when XInput is already active.
			if xinput_active and "xbox" in caps.szPname.lower():
				continue
			connected = True

			# Up to 32 digital buttons
			num_btns = min(32, max(12, caps.wNumButtons))
			for bit in range(num_btns):
				if info.dwButtons & (1 << bit):
					name = _WINMM_BUTTON_NAMES[bit] if bit < len(_WINMM_BUTTON_NAMES) else f"BUTTON_{bit + 1}"
					buttons.add(name)

			# POV hat (hundredths of a degree: 0=Up, 9000=Right, 18000=Down, 27000=Left)
			pov = info.dwPOV
			if pov != _JOY_POVCENTERED and pov <= 36000:
				if pov >= 31500 or pov <= 4500:
					buttons.add("DPAD_UP")
				if 4500 <= pov <= 13500:
					buttons.add("DPAD_RIGHT")
				if 13500 <= pov <= 22500:
					buttons.add("DPAD_DOWN")
				if 22500 <= pov <= 31500:
					buttons.add("DPAD_LEFT")

			# Left Stick (X/Y)
			lx_n, lx_p = _winmm_axis_pct(info.dwXpos, caps.wXmin, caps.wXmax)
			ly_n, ly_p = _winmm_axis_pct(info.dwYpos, caps.wYmin, caps.wYmax, invert=True)
			axes["LX-"] = max(axes["LX-"], lx_n)
			axes["LX+"] = max(axes["LX+"], lx_p)
			axes["LY+"] = max(axes["LY+"], ly_p)
			axes["LY-"] = max(axes["LY-"], ly_n)

			# Right Stick (Z/R on standard HID/DirectInput, or U/V if present)
			if caps.wNumAxes >= 4:
				rx_n, rx_p = _winmm_axis_pct(info.dwZpos, caps.wZmin, caps.wZmax)
				ry_n, ry_p = _winmm_axis_pct(info.dwRpos, caps.wRmin, caps.wRmax, invert=True)
				axes["RX-"] = max(axes["RX-"], rx_n)
				axes["RX+"] = max(axes["RX+"], rx_p)
				axes["RY+"] = max(axes["RY+"], ry_p)
				axes["RY-"] = max(axes["RY-"], ry_n)
			if caps.wNumAxes >= 5 and caps.wUmax > caps.wUmin:
				axes["LT"] = max(axes["LT"], min(100, ((info.dwUpos - caps.wUmin) * 100) // (caps.wUmax - caps.wUmin)))
			if caps.wNumAxes >= 6 and caps.wVmax > caps.wVmin:
				axes["RT"] = max(axes["RT"], min(100, ((info.dwVpos - caps.wVmin) * 100) // (caps.wVmax - caps.wVmin)))
		return connected

	def poll(self) -> ControllerState | None:
		buttons: set[str] = set()
		axes = _empty_axes()
		x_ok = self._poll_xinput(buttons, axes)
		w_ok = self._poll_winmm(buttons, axes, xinput_active=x_ok)
		if not x_ok and not w_ok:
			return None
		return ControllerState(buttons=frozenset(buttons), axes=axes)

	def close(self) -> None:
		self._xinput_dll = None
		self._xinput_get_state = None
		self._winmm = None
		self._caps_cache.clear()


# Backwards-compatible alias
XInputBackend = WindowsUniversalBackend
