"""The printed output: the list, the JSON and the weekly numbers."""

from __future__ import annotations

import json
import os
import shutil
import sys
import time
from collections import Counter
from dataclasses import asdict

from midturn.config import Settings
from midturn.formatting import DAY, context_advice, context_cell, progress_line, short_time, tokens
from midturn.session import HEAVY_COMPACTIONS, HEAVY_CONTEXT, LARGE_CONTEXT, ContextLevel, Session, Status
from midturn.text import fit, plural
from midturn.view import View

INDENT = 41  # the width of the columns before the folder
MAX_FOLDER = 22
ID_LENGTH = 13  # Codex IDs start with the time, so 8 characters are not enough

_RESET, _BOLD, _DIM, _CYAN = "\033[0m", "\033[1m", "\033[2m", "\033[36m"
_STATUS_COLOR = {
    Status.WORKING: "\033[32m",
    Status.CUT_OFF: "\033[31m",
    Status.STOPPED: "\033[35m",
    Status.ASKS: "\033[33m",
    Status.DONE: _DIM,
}
_LEVEL_COLOR = {ContextLevel.NORMAL: _DIM, ContextLevel.LARGE: "\033[33m", ContextLevel.HEAVY: "\033[31m"}


def print_list(view: View, settings: Settings, limit: int, hidden: int) -> None:
    color = sys.stdout.isatty() and "NO_COLOR" not in os.environ

    def paint(text: str, code: str) -> str:
        return f"{code}{text}{_RESET}" if color and code else text

    columns = shutil.get_terminal_size((120, 24)).columns
    now = time.time()
    rows = view.rows[:limit] if limit else view.rows
    folder_width = min(MAX_FOLDER, max([len(settings.short_path(session.cwd)) for session in rows] + [4]))
    room = columns - INDENT
    group = ""
    for number, session in enumerate(rows, 1):
        heading = view.heading(session, now)
        if heading != group:
            group = heading
            print(f"\n{paint(group, _BOLD)}")
        status = session.status(now)
        gone = "" if os.path.isdir(session.cwd) else " (folder gone)"
        title = fit(session.label, max(20, room - folder_width - 2 - len(gone)))
        print(
            f"{number:3}",
            paint(f"{status.icon} {status.value:8}", _STATUS_COLOR[status]),
            paint(f"{session.agent:6}  {short_time(session.updated, now):9}", _DIM),
            paint(f"{context_cell(session):8}", _LEVEL_COLOR[session.context_level]),
            paint(fit(settings.short_path(session.cwd), folder_width).ljust(folder_width), _CYAN),
            paint(title, "" if status is Status.DONE else _BOLD) + gone,
            sep="  ",
        )
        for detail in _details(view, session, status, room):
            print(" " * INDENT + "  " + paint(fit(detail, room - 2), _DIM))
    if hidden:
        print("\n" + paint(plural(hidden, "automated run") + " hidden (-a shows them).", _DIM))


def _details(view: View, session: Session, status: Status, room: int) -> list[str]:
    hit = view.hits.get(session.path)
    if hit and view.index:
        excerpts = view.index.excerpts(view.filters.query, hit, max(60, room - 18))
        return [f"{time.strftime('%d %b', time.localtime(m.time))} {m.role}: {m.text}" for m in excerpts[:2]]
    lines = [view.why(session)]
    if status.unfinished:
        lines.append("  ·  ".join(part for part in (session.branch, progress_line(session, status)) if part))
    if session.context_level is ContextLevel.HEAVY:
        lines.append(context_advice(session, f"midturn -f {session.id[:ID_LENGTH]}"))
    return [line for line in lines if line]


def print_json(view: View, limit: int) -> None:
    now = time.time()
    rows = []
    for session in view.rows[:limit] if limit else view.rows:
        row = {**asdict(session), "status": session.status(now).value}
        if hit := view.hits.get(session.path):
            row["match"] = {"score": hit.score, "messages": hit.message_count, "words": hit.matched}
        if why := view.why(session):
            row["why"] = why
        rows.append(row)
    json.dump(rows, sys.stdout, indent=1)
    print()


def print_stats(sessions: list[Session], settings: Settings, days: int = 7) -> None:
    """How often the sessions of the user grew too large."""
    now = time.time()
    rows = [session for session in sessions if not session.automated and now - session.updated < days * DAY]
    if not rows:
        print(f"No sessions in the last {days} days.")
        return
    compacted = [session for session in rows if session.compactions]
    repeated = [session for session in rows if session.compactions >= HEAVY_COMPACTIONS]
    print(f"Last {days} days: {plural(len(rows), 'session')}")
    for count, text in (
        (sum(s.context_tokens >= LARGE_CONTEXT for s in rows), f"ended with {tokens(LARGE_CONTEXT)} tokens or more"),
        (sum(s.context_tokens >= HEAVY_CONTEXT for s in rows), f"ended with {tokens(HEAVY_CONTEXT)} tokens or more"),
        (len(compacted), f"compacted ({plural(sum(s.compactions for s in rows), 'compaction')} in total)"),
        (len(repeated), f"compacted {HEAVY_COMPACTIONS} times or more"),
    ):
        print(f"  {count:3} {text}")

    big = [session for session in rows if session.context_level is not ContextLevel.NORMAL]
    big.sort(key=lambda session: (session.compactions, session.context_tokens), reverse=True)
    if big:
        print("\nLargest:")
        for session in big[:8]:
            folder = fit(settings.short_path(session.cwd), MAX_FOLDER)
            print(f"  {context_cell(session):9} {session.agent:6} {folder:{MAX_FOLDER}} {fit(session.label, 60)}")
    folders = Counter(settings.short_path(session.cwd) for session in repeated).most_common(5)
    if folders:
        print("\nMost sessions with repeated compactions: " + ", ".join(f"{name} ({n})" for name, n in folders))
    print(
        "\nTips:\n"
        "  - Use one session for one task. Start a new one (/clear, /new) when the next task is unrelated.\n"
        "  - Run /compact yourself at a natural break in the work.\n"
        "  - Give a red session a fresh start: midturn --big, then Ctrl-F."
    )
