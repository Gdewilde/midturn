"""The settings file and the folders that midturn writes to."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

HOME = str(Path.home())
CACHE_DIR = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "midturn"
CONFIG_FILE = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "midturn.json"


class SettingsError(Exception):
    """The settings file has an error. The message is for the user."""


@dataclass
class Settings:
    open_in_tab: bool = False
    paths: dict[str, str] = field(default_factory=dict)
    raw: dict[str, Any] = field(default_factory=dict)
    error: str = ""

    @classmethod
    def load(cls) -> Settings:
        try:
            raw = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        except FileNotFoundError:
            raw = {}
        except (OSError, ValueError) as error:
            return cls(error=f"{CONFIG_FILE} cannot be read: {error}")
        if not isinstance(raw, dict):
            return cls(error=f"{CONFIG_FILE} must hold a JSON object.")
        paths = raw.get("paths")
        if not isinstance(paths, dict):
            paths = {}
        return cls(
            open_in_tab=raw.get("open") == "tab",
            paths={os.path.expanduser(prefix): str(short) for prefix, short in paths.items() if prefix},
            raw=raw,
        )

    def save_open_in_tab(self, value: bool) -> None:
        if self.error:
            raise SettingsError(f"The setting is not saved. {self.error}")  # do not replace the user's file
        self.open_in_tab = value
        self.raw["open"] = "tab" if value else "here"
        CONFIG_FILE.parent.mkdir(parents=True, exist_ok=True)
        CONFIG_FILE.write_text(json.dumps(self.raw, indent=1) + "\n", encoding="utf-8")

    def short_path(self, path: str) -> str:
        for prefix, short in self.paths.items():
            if path.startswith(prefix) and path != prefix:
                return short + path[len(prefix) :]
        if path == HOME or path.startswith(HOME + os.sep):
            return "~" + path[len(HOME) :]
        return path
