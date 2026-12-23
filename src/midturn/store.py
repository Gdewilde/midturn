"""Loads the sessions of all agents, with a cache so that only changed files are read again."""

from __future__ import annotations

import json
import os
import time
from dataclasses import asdict
from typing import Any, NamedTuple

from midturn.agents import AGENTS
from midturn.config import CACHE_DIR
from midturn.files import write_private
from midturn.parallel import read_files
from midturn.session import ContextLevel, Session, Turn

CACHE_FILE = CACHE_DIR / "sessions.json"
CACHE_VERSION = 3


class _File(NamedTuple):
    agent: str
    path: str
    size: int
    modified_ns: int
    session: Session | None = None
    readable: bool = True

    @property
    def stamp(self) -> list[int]:
        return [self.size, self.modified_ns]


def load_sessions(refresh: bool = False) -> list[Session]:
    """All sessions, newest first."""
    old = {} if refresh else _read_cache()
    found: dict[str, _File] = {}
    changed = []
    for agent in AGENTS.values():
        for path in agent.files():
            try:
                stat = os.stat(path)
            except OSError:
                continue  # the file is gone
            file = _File(agent.key, path, stat.st_size, stat.st_mtime_ns)
            entry = old.get(path)
            if entry and entry["stamp"] == file.stamp:
                found[path] = file._replace(session=_restore(entry["session"]))
            else:
                changed.append(file)
    changed.sort(key=lambda file: file.size, reverse=True)
    for file in read_files(_scan, changed, sum(file.size for file in changed)):
        found[file.path] = file

    new = {
        file.path: {"stamp": file.stamp, "session": asdict(file.session) if file.session else None}
        for file in found.values()
        if file.readable
    }
    titles = {key: agent.titles() for key, agent in AGENTS.items()}
    sessions = []
    for file in found.values():
        if session := file.session:
            modified = file.modified_ns / 1e9
            session.title = titles[file.agent].get(session.id) or session.title
            session.modified = modified
            session.updated = session.updated or modified
            sessions.append(session)
    try:
        write_private(CACHE_FILE, json.dumps({"version": CACHE_VERSION, "files": new}))
    except OSError:
        pass  # the cache only saves time
    return sorted(sessions, key=lambda session: session.updated, reverse=True)


def filter_sessions(
    sessions: list[Session],
    words: list[str],
    *,
    unfinished: bool = False,
    automated: bool = False,
    big: bool = False,
) -> list[Session]:
    """The sessions that match every word and every filter. With `big`, the largest context is first."""
    now = time.time()
    rows = [
        session
        for session in sessions
        if (automated or not session.automated)
        and (not unfinished or session.status(now).unfinished)
        and (not big or session.context_level is not ContextLevel.NORMAL)
        and _matches(session, words, now)
    ]
    if big:
        rows.sort(key=lambda session: (session.context_tokens, session.compactions), reverse=True)
    return rows


def _matches(session: Session, words: list[str], now: float) -> bool:
    if not words:
        return True
    fields = (
        session.agent,
        session.id,
        session.cwd,
        session.branch,
        session.title,
        session.first_prompt,
        session.last_prompt,
        session.status(now).value,
    )
    haystack = " ".join(fields).lower()
    return all(word.lower() in haystack for word in words)


def _scan(file: _File) -> _File:
    """Read one session file. This can run in a worker process."""
    try:
        return file._replace(session=AGENTS[file.agent].scan(file.path))
    except Exception:  # one bad file must not hide the other sessions
        return file._replace(readable=False)  # try again next time


def _read_cache() -> dict[str, dict[str, Any]]:
    try:
        cache = json.loads(CACHE_FILE.read_text(encoding="utf-8"))
        return cache["files"] if cache["version"] == CACHE_VERSION else {}
    except (OSError, ValueError, KeyError, TypeError):
        return {}


def _restore(fields: dict[str, Any] | None) -> Session | None:
    return Session(**{**fields, "turn": Turn(fields["turn"])}) if fields else None
