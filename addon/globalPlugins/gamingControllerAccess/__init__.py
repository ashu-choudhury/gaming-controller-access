"""Gaming Controller Access global plugin for NVDA and Linda."""

from __future__ import annotations

try:
	import api
	import globalPluginHandler
	from gui.settingsDialogs import NVDASettingsDialog

	from .backends import create_backend
	from .mapper import MapperRunner
	from .profiles import ProfileStore
	from .ui import GamingControllerAccessSettingsPanel
	from .windows import VisibleWindow
except ImportError:  # Allow importing submodules in standalone unit tests outside NVDA/Linda.
	globalPluginHandler = None  # type: ignore[assignment]


if globalPluginHandler is not None:

	class GlobalPlugin(globalPluginHandler.GlobalPlugin):
		"""Connects per-application game controller profiles to NVDA/Linda focus events."""

		def __init__(self) -> None:
			super().__init__()
			self._store = ProfileStore()
			self._backend = create_backend()
			self._runner = MapperRunner(self._backend)
			self._runner.start()
			self._recent_windows: list[VisibleWindow] = []

			GamingControllerAccessSettingsPanel.store = self._store
			GamingControllerAccessSettingsPanel.backend = self._backend
			GamingControllerAccessSettingsPanel.on_profiles_changed = self._sync_active_profile
			GamingControllerAccessSettingsPanel.pause_mapper = self._runner.set_paused
			GamingControllerAccessSettingsPanel.get_recent_windows = self._get_recent_windows
			if GamingControllerAccessSettingsPanel not in NVDASettingsDialog.categoryClasses:
				NVDASettingsDialog.categoryClasses.append(GamingControllerAccessSettingsPanel)

			self._sync_active_profile()

		def _get_recent_windows(self) -> list[VisibleWindow]:
			return list(self._recent_windows)

		def _sync_active_profile(self) -> None:
			try:
				focus = api.getFocusObject()
				app_mod = getattr(focus, "appModule", None)
				app_name = getattr(app_mod, "appName", "") or ""
			except Exception:  # noqa: BLE001
				app_name = ""
			if app_name and app_name.lower() not in ("nvda", "linda"):
				title = self._window_title_for(focus) or app_name
				self._record_recent_window(app_name, title)
			profile = self._store.get(app_name)
			self._runner.set_profile(profile)

		def _window_title_for(self, obj) -> str:
			try:
				fg = api.getForegroundObject()
				name = (getattr(fg, "name", "") or "").strip()
				if name:
					return name
			except Exception:  # noqa: BLE001
				pass
			return (getattr(obj, "name", "") or "").strip()

		def _record_recent_window(self, app_name: str, title: str) -> None:
			entry = VisibleWindow(app_name=app_name, title=title)
			self._recent_windows = [
				w for w in self._recent_windows if w.app_name.lower() != app_name.lower()
			]
			self._recent_windows.insert(0, entry)
			del self._recent_windows[30:]

		def event_foreground(self, obj, nextHandler) -> None:
			self._sync_active_profile()
			nextHandler()

		def event_gainFocus(self, obj, nextHandler) -> None:
			self._sync_active_profile()
			nextHandler()

		def terminate(self) -> None:
			if GamingControllerAccessSettingsPanel in NVDASettingsDialog.categoryClasses:
				NVDASettingsDialog.categoryClasses.remove(GamingControllerAccessSettingsPanel)
			self._runner.stop()
			super().terminate()
