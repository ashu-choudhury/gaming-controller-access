"""Cross-platform Alt+Tab window enumeration (including Wine/Bottles and background windows)."""

from __future__ import annotations

import ctypes
import sys
from dataclasses import dataclass


@dataclass(frozen=True)
class VisibleWindow:
	app_name: str
	title: str

	def label(self) -> str:
		if self.title and self.title.lower() != self.app_name.lower():
			return f"{self.title} ({self.app_name})"
		return self.app_name


def _app_name_for_pid(pid: int) -> str:
	if pid <= 0:
		return ""
	try:
		import appModuleHandler

		return appModuleHandler.getAppNameFromProcessID(pid) or ""
	except Exception:  # noqa: BLE001
		return ""


def _enum_win32_windows() -> list[VisibleWindow]:
	results: list[VisibleWindow] = []
	user32 = ctypes.windll.user32
	enum_proc_t = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
	gwl_exstyle = -20
	ws_ex_toolwindow = 0x00000080

	def _callback(hwnd, _lparam) -> bool:
		if not user32.IsWindowVisible(hwnd):
			return True
		if user32.GetWindowLongW(hwnd, gwl_exstyle) & ws_ex_toolwindow:
			return True
		length = user32.GetWindowTextLengthW(hwnd)
		if length <= 0:
			return True
		buf = ctypes.create_unicode_buffer(length + 1)
		user32.GetWindowTextW(hwnd, buf, length + 1)
		title = buf.value.strip()
		if not title:
			return True
		pid = ctypes.c_ulong(0)
		user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
		app_name = _app_name_for_pid(pid.value)
		if app_name and app_name.lower() not in ("nvda", "linda"):
			results.append(VisibleWindow(app_name=app_name, title=title))
		return True

	user32.EnumWindows(enum_proc_t(_callback), 0)
	return results


def _enum_x11_windows() -> list[VisibleWindow]:
	"""Enumerate all Alt+Tab EWMH windows on X11/XWayland (including Wine/Bottles)."""
	results: list[VisibleWindow] = []
	try:
		from Xlib import X, display
	except Exception:  # noqa: BLE001
		return results

	conn = None
	try:
		conn = display.Display()
		root = conn.screen().root
		atom_client_list = conn.intern_atom("_NET_CLIENT_LIST")
		atom_net_wm_name = conn.intern_atom("_NET_WM_NAME")
		atom_utf8 = conn.intern_atom("UTF8_STRING")
		atom_wm_name = conn.intern_atom("WM_NAME")
		atom_pid = conn.intern_atom("_NET_WM_PID")
		atom_win_type = conn.intern_atom("_NET_WM_WINDOW_TYPE")
		skip_types = {
			conn.intern_atom("_NET_WM_WINDOW_TYPE_DOCK"),
			conn.intern_atom("_NET_WM_WINDOW_TYPE_DESKTOP"),
			conn.intern_atom("_NET_WM_WINDOW_TYPE_NOTIFICATION"),
			conn.intern_atom("_NET_WM_WINDOW_TYPE_SPLASH"),
		}

		prop = root.get_full_property(atom_client_list, X.AnyPropertyType)
		if not prop or not prop.value:
			return results

		for win_id in prop.value:
			try:
				win = conn.create_resource_object("window", int(win_id))
				wtype = win.get_full_property(atom_win_type, X.AnyPropertyType)
				if wtype and any(int(t) in skip_types for t in wtype.value):
					continue

				title = ""
				name_prop = win.get_full_property(atom_net_wm_name, atom_utf8)
				if name_prop and name_prop.value:
					raw = name_prop.value
					title = raw.decode("utf-8", errors="replace") if isinstance(raw, bytes) else str(raw)
				if not title:
					wm_prop = win.get_full_property(atom_wm_name, X.AnyPropertyType)
					if wm_prop and wm_prop.value:
						raw = wm_prop.value
						title = raw.decode("utf-8", errors="replace") if isinstance(raw, bytes) else str(raw)
				title = title.strip()
				if not title:
					continue

				app_name = ""
				pid_prop = win.get_full_property(atom_pid, X.AnyPropertyType)
				if pid_prop and pid_prop.value:
					app_name = _app_name_for_pid(int(pid_prop.value[0]))
				if not app_name:
					wm_class = win.get_wm_class()
					if wm_class and wm_class[0]:
						app_name = wm_class[0]
				if not app_name or app_name.lower() in ("nvda", "linda"):
					continue
				results.append(VisibleWindow(app_name=app_name, title=title))
			except Exception:  # noqa: BLE001
				continue
	except Exception:  # noqa: BLE001
		return results
	finally:
		if conn is not None:
			try:
				conn.close()
			except Exception:  # noqa: BLE001
				pass
	return results


def _enum_desktop_children() -> list[VisibleWindow]:
	"""Fallback enumeration via NVDA/Linda desktop children (includes minimized/hidden AT-SPI apps)."""
	results: list[VisibleWindow] = []
	try:
		import api

		desktop = api.getDesktopObject()
		children = desktop.children or []
	except Exception:  # noqa: BLE001
		return results
	for child in children:
		try:
			app_mod = getattr(child, "appModule", None)
			app_name = getattr(app_mod, "appName", "") or ""
			if not app_name or app_name.lower() in ("nvda", "linda"):
				continue
			title = (child.name or "").strip()
			if not title:
				continue
			results.append(VisibleWindow(app_name=app_name, title=title))
		except Exception:  # noqa: BLE001
			continue
	return results


def list_alt_tab_windows(recent_windows: list[VisibleWindow] | None = None) -> list[VisibleWindow]:
	"""Return all Alt+Tab / desktop application windows without duplicates."""
	merged: list[VisibleWindow] = []
	seen: set[str] = set()

	def _add_all(items: list[VisibleWindow]) -> None:
		for win in items:
			key = f"{win.app_name.lower()}|{win.title.lower()}"
			if key in seen:
				continue
			seen.add(key)
			merged.append(win)

	if sys.platform == "win32":
		_add_all(_enum_win32_windows())
	else:
		_add_all(_enum_x11_windows())
	_add_all(_enum_desktop_children())
	if recent_windows:
		_add_all(recent_windows)
	return merged
