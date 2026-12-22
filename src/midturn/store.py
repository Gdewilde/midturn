"""Loads the sessions of all agents, with a cache so that only changed files are read again."""

from __future__ import annotations

import json
import os
import time
from dataclasses import asdict
from typing import Any

from midturn.agents import AGENTS
from midturn.config import CACHE_DIR
from midturn.files import write_private
from midturn.session import ContextLevel, Session, Turn

CACHE_FILE = CACHE_DIR / "sessions.json"
CACHE_VERSION = 2


def load_sessions(refresh: bool = False) -> list[Session]:
    """All sessions, newest first."""
    old = {} if refresh else _read_cache()
    new: dict[str, Any] = {}
    sessions = []
    for agent in AGENTS.values():
        titles = agent.titles()
        for path in agent.files():
            try:
                stat = os.stat(path)
                stamp = [stat.st_size, stat.st_mtime_ns]
                entry = old.get(path)
                session = _restore(entry["session"]) if entry and entry["stamp"] == stamp else agent.scan(path)
            except OSError:
                continue  # the file is gone or cannot be read
            new[path] = {"stamp": stamp, "session": asdict(session) if session else None}
            if session:
                session.title = titles.get(session.id) or session.title
                session.modified = stat.st_mtime
                session.updated = session.updated or stat.st_mtime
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


def _read_cache() -> dict[str, dict[str, Any]]:
    try:
        cache = json.loads(CACHE_FILE.read_text(encoding="utf-8"))
        return cache["files"] if cache["version"] == CACHE_VERSION else {}
    except (OSError, ValueError, KeyError, TypeError):
        return {}


def _restore(fields: dict[str, Any] | None) -> Session | None:
    return Session(**{**fields, "turn": Turn(fields["turn"])}) if fields else None
