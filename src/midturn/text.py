"""Small text helpers without any knowledge of sessions."""

from __future__ import annotations

import calendar
import re
import time

_PREAMBLE = re.compile(r"^\[[^\]]{30,}\]\s*")


def one_line(text: str) -> str:
    return " ".join(text.split())


def fit(text: str, width: int) -> str:
    """Put text on one line and cut it to the width."""
    text = one_line(text)
    if width <= 1:
        return ""
    return text if len(text) <= width else text[: width - 1] + "…"


def clean_prompt(text: str) -> str:
    """The prompt as the user wrote it, or "" for text that the agent's own tooling added."""
    text = text.strip()
    if not text or text.startswith(("<", "Caveat:")):
        return ""
    return one_line(_PREAMBLE.sub("", text))


def parse_time(value: object) -> int:
    """Unix time of an ISO 8601 UTC timestamp, or 0 when it cannot be read."""
    if not isinstance(value, str):
        return 0
    try:
        return calendar.timegm(time.strptime(value[:19], "%Y-%m-%dT%H:%M:%S"))
    except ValueError:
        return 0


def plural(count: int, noun: str) -> str:
    return f"{count} {noun}" if count == 1 else f"{count} {noun}s"
