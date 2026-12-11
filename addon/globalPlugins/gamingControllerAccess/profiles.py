"""Per-application controller profile storage, export, and import."""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .backends.base import format_control_label

_SAFE_NAME_RE = re.compile(r"[^A-Za-z0-9_.-]+")


def sanitize_app_name(app_name: str) -> str:
	"""Return a filesystem-safe stem for an application name."""
	cleaned = _SAFE_NAME_RE.sub("_", app_name.strip()).strip("._")
	return cleaned or "unknown_app"


@dataclass(frozen=True)
class ControlSpec:
	"""One controller button or analog axis+threshold inside a binding."""

	control: str
	threshold: int = 100

	def display_text(self) -> str:
		is_axis = self.control.startswith("axis:")
		return format_control_label(self.control, self.threshold if is_axis else None)

	@classmethod
	def from_dict(cls, data: dict) -> ControlSpec:
		return cls(
			control=str(data["control"]),
			threshold=max(10, min(100, int(data.get("threshold", 100)))),
		)


@dataclass
class Binding:
	"""Maps one or more controller controls (combo/chord) to keyboard keys."""

	control: str
	keys: list[str]
	threshold: int = 100
	mode: str = "hold"
	controls: list[ControlSpec] = field(default_factory=list)

	def __post_init__(self) -> None:
		if not self.controls:
			self.controls = [ControlSpec(control=self.control, threshold=self.threshold)]
		else:
			self.control = self.controls[0].control
			self.threshold = self.controls[0].threshold

	def display_text(self) -> str:
		ctrl_label = " + ".join(c.display_text() for c in self.controls)
		key_label = " + ".join(self.keys)
		return f"{ctrl_label} -> {key_label}"

	def to_dict(self) -> dict:
		data = {
			"control": self.control,
			"threshold": self.threshold,
			"keys": list(self.keys),
			"mode": self.mode,
		}
		if len(self.controls) > 1:
			data["controls"] = [asdict(c) for c in self.controls]
		return data

	@classmethod
	def from_dict(cls, data: dict) -> Binding:
		raw_controls = data.get("controls")
		if raw_controls:
			specs = [ControlSpec.from_dict(item) for item in raw_controls]
		else:
			specs = [
				ControlSpec(
					control=str(data["control"]),
					threshold=max(10, min(100, int(data.get("threshold", 100)))),
				)
			]
		return cls(
			control=specs[0].control,
			keys=[str(k) for k in data["keys"]],
			threshold=specs[0].threshold,
			mode=str(data.get("mode", "hold")),
			controls=specs,
		)


@dataclass
class AppProfile:
	"""Controller-to-keyboard bindings for a single application."""

	app_name: str
	window_title: str = ""
	bindings: list[Binding] = field(default_factory=list)
	schema_version: int = 1

	def display_name(self) -> str:
		if self.window_title and self.window_title.lower() != self.app_name.lower():
			return f"{self.window_title} ({self.app_name})"
		return self.app_name

	def to_dict(self) -> dict:
		return {
			"schema_version": self.schema_version,
			"app_name": self.app_name,
			"window_title": self.window_title,
			"bindings": [b.to_dict() for b in self.bindings],
		}

	@classmethod
	def from_dict(cls, data: dict) -> AppProfile:
		app_name = str(data.get("app_name", "")).strip()
		if not app_name:
			raise ValueError("Profile is missing app_name")
		bindings = [Binding.from_dict(item) for item in data.get("bindings", [])]
		return cls(
			app_name=app_name,
			window_title=str(data.get("window_title", "")),
			bindings=bindings,
			schema_version=int(data.get("schema_version", 1)),
		)


def default_profiles_dir() -> Path:
	"""Return the persistent directory for Gaming Controller Access profiles."""
	try:
		import globalVars

		config_dir = Path(globalVars.appArgs.configPath)
	except Exception:  # noqa: BLE001
		config_dir = Path.home() / ".config" / "gaming-controller-access"
	return config_dir / "gamingControllerAccessProfiles"


class ProfileStore:
	"""Manages per-application JSON profiles on disk."""

	def __init__(self, directory: Path | None = None) -> None:
		self.directory = directory or default_profiles_dir()
		self.directory.mkdir(parents=True, exist_ok=True)
		self._profiles: dict[str, AppProfile] = {}
		self.reload()

	def reload(self) -> None:
		self._profiles.clear()
		if not self.directory.exists():
			return
		for path in sorted(self.directory.glob("*.json")):
			try:
				data = json.loads(path.read_text(encoding="utf-8"))
				profile = AppProfile.from_dict(data)
				self._profiles[profile.app_name.lower()] = profile
			except Exception:  # noqa: BLE001
				continue

	def list_profiles(self) -> list[AppProfile]:
		return sorted(self._profiles.values(), key=lambda p: p.app_name.lower())

	def get(self, app_name: str) -> AppProfile | None:
		if not app_name:
			return None
		return self._profiles.get(app_name.lower())

	def save(self, profile: AppProfile) -> Path:
		stem = sanitize_app_name(profile.app_name)
		path = self.directory / f"{stem}.json"
		path.write_text(json.dumps(profile.to_dict(), indent=2), encoding="utf-8")
		self._profiles[profile.app_name.lower()] = profile
		return path

	def delete(self, app_name: str) -> bool:
		key = app_name.lower()
		profile = self._profiles.pop(key, None)
		if profile is None:
			return False
		stem = sanitize_app_name(profile.app_name)
		path = self.directory / f"{stem}.json"
		if path.exists():
			path.unlink()
		return True

	def export_profile(self, app_name: str, destination: Path) -> None:
		profile = self.get(app_name)
		if profile is None:
			raise KeyError(f"Profile not found: {app_name}")
		destination.write_text(json.dumps(profile.to_dict(), indent=2), encoding="utf-8")

	def import_profile(self, source: Path) -> AppProfile:
		data = json.loads(source.read_text(encoding="utf-8"))
		profile = AppProfile.from_dict(data)
		self.save(profile)
		return profile
