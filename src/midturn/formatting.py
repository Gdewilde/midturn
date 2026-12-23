"""Turns session facts into the short texts that the list and the picker share."""

from __future__ import annotations

import time
from functools import lru_cache

from midturn.agents import AGENTS
from midturn.session import HEAVY_COMPACTIONS, ContextLevel, Session, Status, Turn
from midturn.text import one_line, plural

DAY = 86_400


def short_time(moment: float, now: float) -> str:
    then, today = time.localtime(moment), time.localtime(now)
    age = now - moment
    if age < 60:
        return "now"
    if age < 3600:
        return f"{int(age // 60)}m ago"
    if (then.tm_year, then.tm_yday) == (today.tm_year, today.tm_yday):
        return time.strftime("%H:%M", then)
    if age < 6 * DAY:
        return time.strftime("%a %H:%M", then)
    return time.strftime("%d %b" if then.tm_year == today.tm_year else "%Y-%m-%d", then)


def day_group(moment: float, now: float) -> str:
    then, today = time.localtime(moment), time.localtime(now)
    midnight = _midnight(today.tm_year, today.tm_mon, today.tm_mday)
    if moment >= midnight:
        return "Today"
    if moment >= midnight - DAY:
        return "Yesterday"
    if moment >= midnight - 6 * DAY:
        return "This week"
    if (then.tm_year, then.tm_mon) == (today.tm_year, today.tm_mon):
        return "This month"
    return time.strftime("%B %Y", then)


@lru_cache(maxsize=2)
def _midnight(year: int, month: int, day: int) -> float:
    return time.mktime((year, month, day, 0, 0, 0, 0, 0, -1))  # slow on macOS


def tokens(count: int) -> str:
    return f"{round(count / 1000)}k" if count >= 1000 else str(count)


def context_cell(session: Session) -> str:
    """For example "181k ⟳3": tokens in the context, and the number of compactions."""
    size = tokens(session.context_tokens) if session.context_tokens else ""
    return f"{size} ⟳{session.compactions}".strip() if session.compactions else size


def context_line(session: Session) -> str:
    if not session.context_tokens:
        return "context: unknown"
    line = f"context: {session.context_tokens:,} tokens at the last turn"
    if session.compactions:
        line += f" · compacted {plural(session.compactions, 'time')}"
    if session.last_compaction:
        line += time.strftime(", last %a %d %b %H:%M", time.localtime(session.last_compaction))
    return line


def context_advice(session: Session, fresh_start: str) -> str:
    """What to do about a big context. `fresh_start` is the key or the command for a fresh start."""
    if session.context_level is ContextLevel.HEAVY:
        many = session.compactions >= HEAVY_COMPACTIONS
        reason = f"compacted {session.compactions} times" if many else f"{tokens(session.context_tokens)} tokens"
        return f"Old work fills the context ({reason}). Fresh start with a handoff note: {fresh_start}"
    if session.context_level is ContextLevel.LARGE:
        new = AGENTS[session.agent].new_command
        return f"Big context. Run /compact before the next task, or {new} when the task is new."
    return ""


def progress_line(session: Session, status: Status) -> str:
    """One line about where the session stands."""
    if status in (Status.CUT_OFF, Status.WORKING) and session.turn is not Turn.FAILED:
        if session.last_tool:
            return f"{'was running' if status is Status.CUT_OFF else 'running'} {session.last_tool}"
    elif session.last_reply:
        return f"{AGENTS[session.agent].name}: {one_line(session.last_reply.splitlines()[-1])}"
    return f"you: {session.last_prompt}" if session.last_prompt else ""
