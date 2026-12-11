"""Accessible NVDA/Linda Settings panel and profile editor dialogs."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import gui
import ui as nvda_ui
import wx
from gui import guiHelper
from gui.settingsDialogs import SettingsPanel

from .backends.base import ControllerBackend, format_control_label
from .learn import AnalogLearnTracker
from .profiles import AppProfile, Binding, ProfileStore
from .windows import VisibleWindow, list_alt_tab_windows

_MODIFIER_KEYCODES: dict[int, str] = {
	wx.WXK_SHIFT: "shift",
	wx.WXK_CONTROL: "control",
	wx.WXK_ALT: "alt",
	wx.WXK_WINDOWS_LEFT: "windows",
	wx.WXK_WINDOWS_RIGHT: "windows",
}

_SPECIAL_KEYNAMES: dict[int, str] = {
	wx.WXK_ESCAPE: "escape",
	wx.WXK_UP: "upArrow",
	wx.WXK_DOWN: "downArrow",
	wx.WXK_LEFT: "leftArrow",
	wx.WXK_RIGHT: "rightArrow",
	wx.WXK_SPACE: "space",
	wx.WXK_RETURN: "enter",
	wx.WXK_NUMPAD_ENTER: "numpadEnter",
	wx.WXK_TAB: "tab",
	wx.WXK_BACK: "backspace",
	wx.WXK_DELETE: "delete",
	wx.WXK_HOME: "home",
	wx.WXK_END: "end",
	wx.WXK_PAGEUP: "pageUp",
	wx.WXK_PAGEDOWN: "pageDown",
	wx.WXK_INSERT: "insert",
	wx.WXK_F1: "f1",
	wx.WXK_F2: "f2",
	wx.WXK_F3: "f3",
	wx.WXK_F4: "f4",
	wx.WXK_F5: "f5",
	wx.WXK_F6: "f6",
	wx.WXK_F7: "f7",
	wx.WXK_F8: "f8",
	wx.WXK_F9: "f9",
	wx.WXK_F10: "f10",
	wx.WXK_F11: "f11",
	wx.WXK_F12: "f12",
}


def wx_key_to_nvda_name(keycode: int) -> str | None:
	"""Convert a wx keycode into an NVDA key name."""
	if keycode in _SPECIAL_KEYNAMES:
		return _SPECIAL_KEYNAMES[keycode]
	if 33 <= keycode <= 126:
		return chr(keycode).lower()
	return None


class WindowPickerDialog(wx.Dialog):
	"""Dialog to select a currently visible application window."""

	def __init__(self, parent: wx.Window, windows: list[VisibleWindow]) -> None:
		super().__init__(parent, title=_("Select Application Window"))
		self._windows = windows
		self.selected_window: VisibleWindow | None = None

		main_sizer = wx.BoxSizer(wx.VERTICAL)
		s_helper = guiHelper.BoxSizerHelper(self, orientation=wx.VERTICAL)

		choices = [w.label() for w in windows] if windows else [_("No visible application windows found")]
		self._list = s_helper.addLabeledControl(
			_("&Currently visible windows:"),
			wx.ListBox,
			choices=choices,
		)
		if windows:
			self._list.SetSelection(0)

		btn_sizer = wx.BoxSizer(wx.HORIZONTAL)
		self._continue_btn = wx.Button(self, wx.ID_OK, label=_("&Continue"))
		self._continue_btn.Enable(bool(windows))
		cancel_btn = wx.Button(self, wx.ID_CANCEL, label=_("Cancel"))
		btn_sizer.Add(self._continue_btn, flag=wx.RIGHT, border=8)
		btn_sizer.Add(cancel_btn)
		s_helper.addItem(btn_sizer)

		main_sizer.Add(s_helper.sizer, border=12, flag=wx.ALL | wx.EXPAND)
		self.SetSizerAndFit(main_sizer)
		self.CentreOnParent()
		self._continue_btn.Bind(wx.EVT_BUTTON, self._on_continue)
		self._list.SetFocus()

	def _on_continue(self, evt: wx.CommandEvent) -> None:
		idx = self._list.GetSelection()
		if 0 <= idx < len(self._windows):
			self.selected_window = self._windows[idx]
		self.EndModal(wx.ID_OK)


class LearnBindingDialog(wx.Dialog):
	"""Two-step interactive dialog: 1) capture keyboard key, 2) capture controller action & %."""

	def __init__(self, parent: wx.Window, backend: ControllerBackend) -> None:
		super().__init__(parent, title=_("Add Controller Binding"), style=wx.DEFAULT_DIALOG_STYLE)
		self._backend = backend
		self._tracker = AnalogLearnTracker()
		self._step = 1
		self._pending_keys: list[str] | None = None
		self._held_modifiers: set[str] = set()
		self._captured_main_key: str | None = None
		self._modifier_only_candidate: str | None = None
		self.result_binding: Binding | None = None

		self.SetEscapeId(wx.ID_NONE)

		main_sizer = wx.BoxSizer(wx.VERTICAL)
		self._prompt = wx.StaticText(
			self,
			label=_(
				"Step 1: Press any keyboard key or combination (including Escape, Tab, or Enter), then release. Use the Cancel button to abort."
			),
		)
		self._capture_box = wx.TextCtrl(
			self,
			value=_("Waiting for keyboard key..."),
			style=wx.TE_READONLY | wx.WANTS_CHARS | wx.TE_PROCESS_TAB | wx.TE_PROCESS_ENTER,
			size=(440, -1),
		)
		cancel_btn = wx.Button(self, wx.ID_CANCEL, label=_("Cancel"))

		main_sizer.Add(self._prompt, border=12, flag=wx.ALL | wx.EXPAND)
		main_sizer.Add(self._capture_box, border=12, flag=wx.LEFT | wx.RIGHT | wx.BOTTOM | wx.EXPAND)
		main_sizer.Add(cancel_btn, border=12, flag=wx.LEFT | wx.RIGHT | wx.BOTTOM | wx.ALIGN_RIGHT)
		self.SetSizerAndFit(main_sizer)
		self.CentreOnParent()

		self.Bind(wx.EVT_CHAR_HOOK, self._on_char_hook)
		self._capture_box.Bind(wx.EVT_KEY_DOWN, self._on_key_down)
		self._capture_box.Bind(wx.EVT_KEY_UP, self._on_key_up)
		self._timer = wx.Timer(self)
		self.Bind(wx.EVT_TIMER, self._on_poll_controller, self._timer)
		self.Bind(wx.EVT_CLOSE, self._on_close)

		self._capture_box.SetFocus()
		nvda_ui.message(_("Press the keyboard key or combination, then release."))

	def _on_char_hook(self, evt: wx.KeyEvent) -> None:
		if self._step == 1 and self._capture_box.HasFocus():
			self._on_key_down(evt)
			return
		evt.Skip()

	def _on_key_down(self, evt: wx.KeyEvent) -> None:
		if self._step != 1:
			evt.Skip()
			return
		code = evt.GetKeyCode()
		if code in _MODIFIER_KEYCODES:
			mod = _MODIFIER_KEYCODES[code]
			if not self._held_modifiers and self._captured_main_key is None:
				self._modifier_only_candidate = mod
			else:
				self._modifier_only_candidate = None
			self._held_modifiers.add(mod)
			return
		self._modifier_only_candidate = None
		name = wx_key_to_nvda_name(code)
		if name:
			self._captured_main_key = name

	def _on_key_up(self, evt: wx.KeyEvent) -> None:
		if self._step != 1:
			evt.Skip()
			return
		code = evt.GetKeyCode()
		if code in _MODIFIER_KEYCODES:
			mod = _MODIFIER_KEYCODES[code]
			self._held_modifiers.discard(mod)
			if self._modifier_only_candidate == mod and self._captured_main_key is None:
				self._modifier_only_candidate = None
				self._pending_keys = [mod]
				self._enter_step_2()
			return
		if self._captured_main_key is None:
			return
		mods: list[str] = []
		for mod in ("control", "alt", "shift", "windows"):
			if mod in self._held_modifiers or (
				(mod == "control" and evt.ControlDown())
				or (mod == "alt" and evt.AltDown())
				or (mod == "shift" and evt.ShiftDown())
			):
				mods.append(mod)
		self._pending_keys = mods + [self._captured_main_key]
		self._enter_step_2()

	def _enter_step_2(self) -> None:
		self._step = 2
		key_text = " + ".join(self._pending_keys or [])
		msg = _(
			"Now perform that action on your controller to bind {keys} (push a stick or trigger to the desired percentage, then release)."
		).format(keys=key_text)
		self._prompt.SetLabel(msg)
		self._capture_box.SetValue(_("Waiting for controller input for {keys}...").format(keys=key_text))
		self.Layout()
		nvda_ui.message(msg)
		self._tracker.reset()
		self._tracker.set_baseline(self._backend.poll())
		self._timer.Start(15)

	def _on_poll_controller(self, evt: wx.TimerEvent) -> None:
		if self._step != 2:
			return
		state = self._backend.poll()
		if state is None:
			return
		learned = self._tracker.feed(state)
		if learned is None or self._pending_keys is None:
			return
		self._timer.Stop()
		self._step = 3
		self.result_binding = Binding(
			control=learned.control,
			keys=self._pending_keys,
			threshold=learned.threshold,
			mode="hold",
			controls=learned.controls,
		)
		ctrl_label = " + ".join(c.display_text() for c in self.result_binding.controls)
		key_text = " + ".join(self._pending_keys)
		nvda_ui.message(
			_("Confirmed: {control} bound to {keys}.").format(control=ctrl_label, keys=key_text)
		)
		wx.CallAfter(self._finish_modal)

	def _finish_modal(self) -> None:
		if self.IsModal():
			self.EndModal(wx.ID_OK)

	def _on_close(self, evt: wx.CloseEvent) -> None:
		self._timer.Stop()
		evt.Skip()


class ProfileEditorDialog(wx.Dialog):
	"""Dialog for adding, removing, and saving bindings in an AppProfile."""

	def __init__(
		self,
		parent: wx.Window,
		profile: AppProfile,
		backend: ControllerBackend,
		pause_mapper: Callable[[bool], None],
	) -> None:
		super().__init__(parent, title=_("Controller Profile: {name}").format(name=profile.display_name()))
		self._profile = AppProfile(
			app_name=profile.app_name,
			window_title=profile.window_title,
			bindings=list(profile.bindings),
		)
		self._backend = backend
		self._pause_mapper = pause_mapper

		main_sizer = wx.BoxSizer(wx.VERTICAL)
		s_helper = guiHelper.BoxSizerHelper(self, orientation=wx.VERTICAL)

		self._bindings_list = s_helper.addLabeledControl(
			_("&Controller bindings:"),
			wx.ListBox,
			choices=self._binding_labels(),
			size=(460, 220),
		)

		action_row = wx.BoxSizer(wx.HORIZONTAL)
		self._add_btn = wx.Button(self, label=_("&Add"))
		self._remove_btn = wx.Button(self, label=_("&Remove"))
		action_row.Add(self._add_btn, flag=wx.RIGHT, border=8)
		action_row.Add(self._remove_btn)
		s_helper.addItem(action_row)

		save_row = wx.BoxSizer(wx.HORIZONTAL)
		self._save_btn = wx.Button(self, wx.ID_OK, label=_("&Save"))
		cancel_btn = wx.Button(self, wx.ID_CANCEL, label=_("Cancel"))
		save_row.Add(self._save_btn, flag=wx.RIGHT, border=8)
		save_row.Add(cancel_btn)
		s_helper.addItem(save_row)

		main_sizer.Add(s_helper.sizer, border=12, flag=wx.ALL | wx.EXPAND)
		self.SetSizerAndFit(main_sizer)
		self.CentreOnParent()

		self._add_btn.Bind(wx.EVT_BUTTON, self._on_add)
		self._remove_btn.Bind(wx.EVT_BUTTON, self._on_remove)
		self._update_buttons()
		self._bindings_list.SetFocus()

	def _binding_labels(self) -> list[str]:
		if not self._profile.bindings:
			return [_("No bindings added yet")]
		return [b.display_text() for b in self._profile.bindings]

	def _refresh_list(self) -> None:
		self._bindings_list.Set(self._binding_labels())
		if self._profile.bindings:
			self._bindings_list.SetSelection(len(self._profile.bindings) - 1)
		self._update_buttons()

	def _update_buttons(self) -> None:
		self._remove_btn.Enable(bool(self._profile.bindings))

	def _on_add(self, evt: wx.CommandEvent) -> None:
		self._pause_mapper(True)
		try:
			with LearnBindingDialog(self, self._backend) as dlg:
				if dlg.ShowModal() == wx.ID_OK and dlg.result_binding is not None:
					self._profile.bindings.append(dlg.result_binding)
					self._refresh_list()
		finally:
			self._pause_mapper(False)

	def _on_remove(self, evt: wx.CommandEvent) -> None:
		if not self._profile.bindings:
			return
		idx = self._bindings_list.GetSelection()
		if 0 <= idx < len(self._profile.bindings):
			del self._profile.bindings[idx]
			self._refresh_list()

	def get_profile(self) -> AppProfile:
		return self._profile


class GamingControllerAccessSettingsPanel(SettingsPanel):
	"""NVDA/Linda Settings panel for managing per-application controller profiles."""

	title = _("Gaming Controller Access")
	store: ProfileStore | None = None
	backend: ControllerBackend | None = None
	on_profiles_changed: Callable[[], None] | None = None
	pause_mapper: Callable[[bool], None] | None = None
	get_recent_windows: Callable[[], list[VisibleWindow]] | None = None

	def makeSettings(self, settingsSizer: wx.BoxSizer) -> None:
		s_helper = guiHelper.BoxSizerHelper(self, sizer=settingsSizer)
		self._profiles: list[AppProfile] = []

		self._profile_list = s_helper.addLabeledControl(
			_("&Application profiles:"),
			wx.ListBox,
			choices=[_("No profile created")],
		)

		btn_row = wx.BoxSizer(wx.HORIZONTAL)
		self._create_btn = wx.Button(self, label=_("&Create"))
		self._edit_btn = wx.Button(self, label=_("&Edit"))
		self._export_btn = wx.Button(self, label=_("E&xport"))
		self._import_btn = wx.Button(self, label=_("&Import"))
		self._delete_btn = wx.Button(self, label=_("&Delete"))

		for btn in (self._create_btn, self._edit_btn, self._export_btn, self._import_btn, self._delete_btn):
			btn_row.Add(btn, flag=wx.RIGHT, border=6)
		s_helper.addItem(btn_row)

		self._create_btn.Bind(wx.EVT_BUTTON, self._on_create)
		self._edit_btn.Bind(wx.EVT_BUTTON, self._on_edit)
		self._export_btn.Bind(wx.EVT_BUTTON, self._on_export)
		self._import_btn.Bind(wx.EVT_BUTTON, self._on_import)
		self._delete_btn.Bind(wx.EVT_BUTTON, self._on_delete)

		self._refresh_profiles()

	def _refresh_profiles(self, select_app: str | None = None) -> None:
		if self.store is None:
			return
		self._profiles = self.store.list_profiles()
		if not self._profiles:
			self._profile_list.Set([_("No profile created")])
			self._profile_list.SetSelection(0)
			for btn in (self._edit_btn, self._export_btn, self._delete_btn):
				btn.Enable(False)
			return
		self._profile_list.Set([p.display_name() for p in self._profiles])
		idx = 0
		if select_app:
			for i, p in enumerate(self._profiles):
				if p.app_name.lower() == select_app.lower():
					idx = i
					break
		self._profile_list.SetSelection(idx)
		for btn in (self._edit_btn, self._export_btn, self._delete_btn):
			btn.Enable(True)

	def _selected_profile(self) -> AppProfile | None:
		if not self._profiles:
			return None
		idx = self._profile_list.GetSelection()
		if 0 <= idx < len(self._profiles):
			return self._profiles[idx]
		return None

	def _open_editor(self, profile: AppProfile) -> None:
		if self.store is None or self.backend is None:
			return
		pause_fn = self.pause_mapper or (lambda _p: None)
		parent = wx.GetTopLevelParent(self) or self
		with ProfileEditorDialog(parent, profile, self.backend, pause_fn) as dlg:
			if dlg.ShowModal() == wx.ID_OK:
				saved = dlg.get_profile()
				self.store.save(saved)
				self._refresh_profiles(select_app=saved.app_name)
				if self.on_profiles_changed:
					self.on_profiles_changed()

	def _on_create(self, evt: wx.CommandEvent) -> None:
		recent = self.get_recent_windows() if self.get_recent_windows else []
		windows = list_alt_tab_windows(recent)
		parent = wx.GetTopLevelParent(self) or self
		selected_win = None
		with WindowPickerDialog(parent, windows) as picker:
			if picker.ShowModal() == wx.ID_OK:
				selected_win = picker.selected_window
		if selected_win is not None:
			existing = self.store.get(selected_win.app_name) if self.store else None
			profile = existing or AppProfile(app_name=selected_win.app_name, window_title=selected_win.title)
			self._open_editor(profile)

	def _on_edit(self, evt: wx.CommandEvent) -> None:
		profile = self._selected_profile()
		if profile is not None:
			self._open_editor(profile)

	def _on_export(self, evt: wx.CommandEvent) -> None:
		profile = self._selected_profile()
		if profile is None or self.store is None:
			return
		with wx.FileDialog(
			self,
			message=_("Export Controller Profile"),
			defaultFile=f"{profile.app_name}.json",
			wildcard="JSON files (*.json)|*.json",
			style=wx.FD_SAVE | wx.FD_OVERWRITE_PROMPT,
		) as dlg:
			if dlg.ShowModal() == wx.ID_OK:
				self.store.export_profile(profile.app_name, Path(dlg.GetPath()))
				nvda_ui.message(_("Profile exported."))

	def _on_import(self, evt: wx.CommandEvent) -> None:
		if self.store is None:
			return
		with wx.FileDialog(
			self,
			message=_("Import Controller Profile"),
			wildcard="JSON files (*.json)|*.json",
			style=wx.FD_OPEN | wx.FD_FILE_MUST_EXIST,
		) as dlg:
			if dlg.ShowModal() == wx.ID_OK:
				try:
					imported = self.store.import_profile(Path(dlg.GetPath()))
					self._refresh_profiles(select_app=imported.app_name)
					if self.on_profiles_changed:
						self.on_profiles_changed()
					nvda_ui.message(_("Imported profile for {app}.").format(app=imported.display_name()))
				except Exception as err:  # noqa: BLE001
					gui.messageBox(
						_("Could not import profile: {err}").format(err=err),
						_("Import Error"),
						wx.OK | wx.ICON_ERROR,
					)

	def _on_delete(self, evt: wx.CommandEvent) -> None:
		profile = self._selected_profile()
		if profile is None or self.store is None:
			return
		if (
			gui.messageBox(
				_("Delete controller profile for {app}?").format(app=profile.display_name()),
				_("Confirm Delete"),
				wx.YES_NO | wx.NO_DEFAULT | wx.ICON_QUESTION,
			)
			== wx.YES
		):
			self.store.delete(profile.app_name)
			self._refresh_profiles()
			if self.on_profiles_changed:
				self.on_profiles_changed()

	def onSave(self) -> None:
		pass
