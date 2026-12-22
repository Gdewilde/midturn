"""Synthetic sessions for the tests. Never add a real transcript to this repo."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

TIME = "2026-01-02T03:04:05.000Z"


def to_line(record: dict) -> str:
    return json.dumps(record, separators=(",", ":")) + "\n"


class Workspace:
    """A home folder with session files, and fake agents that print how they were started."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.project = root / "my project"
        self.project.mkdir()
        programs = root / "bin"
        programs.mkdir()
        for name in ("claude", "codex"):
            program = programs / name
            program.write_text(f'#!/bin/sh\necho "{name}|$PWD|$1|$2"\n')
            program.chmod(0o755)
        self.env = {
            **os.environ,
            "HOME": str(root),
            "CLAUDE_CONFIG_DIR": str(root / "claude"),
            "CODEX_HOME": str(root / "codex"),
            "XDG_CACHE_HOME": str(root / "cache"),
            "XDG_CONFIG_HOME": str(root / "config"),
            "PATH": f"{programs}{os.pathsep}{os.environ['PATH']}",
            "TERM": "xterm-256color",
        }

    def write(self, path: Path, records: list[dict], age: float = 9999) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(map(to_line, records)))
        moment = time.time() - age
        os.utime(path, (moment, moment))
        return path

    def claude(self, session_id: str, *records: dict, entrypoint: str = "cli", age: float = 9999) -> Path:
        common = {"cwd": str(self.project), "entrypoint": entrypoint, "gitBranch": "main", "timestamp": TIME}
        path = self.root / "claude" / "projects" / "folder" / f"{session_id}.jsonl"
        return self.write(path, [{**record, **common} for record in records], age)

    def codex(self, session_id: str, *records: dict, source: object = "cli", age: float = 9999) -> Path:
        meta = {"id": session_id, "cwd": str(self.project), "source": source, "git": {"branch": "dev"}}
        name = f"rollout-2026-01-02T03-04-05-{session_id}.jsonl"
        path = self.root / "codex" / "sessions" / "2026" / "01" / "02" / name
        return self.write(path, [{"timestamp": TIME, "type": "session_meta", "payload": meta}, *records], age)

    def run(self, *arguments: str, code: int = 0) -> str:
        """Run midturn. Return the output, or the error text when an error is expected."""
        result = subprocess.run(
            [sys.executable, "-m", "midturn", *arguments],
            env=self.env,
            cwd=self.root,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            check=False,
        )
        assert result.returncode == code, result.stderr
        return result.stderr if code else result.stdout

    def rows(self, *arguments: str) -> dict[str, dict]:
        return {row["id"]: row for row in json.loads(self.run("--json", *arguments))}


@pytest.fixture
def workspace(tmp_path: Path) -> Workspace:
    return Workspace(tmp_path.resolve())
