"""Package Gaming Controller Access into a distributable .nvda-addon archive."""

from __future__ import annotations

import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
MANIFEST = ROOT / "manifest.ini"
ADDON_DIR = ROOT / "addon"
OUTPUT = ROOT / "gamingControllerAccess-0.1.0.nvda-addon"


def build() -> Path:
	with zipfile.ZipFile(OUTPUT, "w", compression=zipfile.ZIP_DEFLATED) as zf:
		zf.write(MANIFEST, "manifest.ini")
		for path in sorted(ADDON_DIR.rglob("*")):
			if path.is_dir() or "__pycache__" in path.parts or path.suffix == ".pyc":
				continue
			rel = path.relative_to(ADDON_DIR)
			zf.write(path, str(rel))
	return OUTPUT


if __name__ == "__main__":
	out = build()
	print(f"Built {out}")
