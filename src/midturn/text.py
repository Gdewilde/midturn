"""Small text helpers without any knowledge of sessions."""

from __future__ import annotations

import calendar
import re
import time

_PREAMBLE = re.compile(r"^\[[^\]]{30,}\]\s*")
# Control characters could give commands to the terminal. Half emojis and NUL stop the output, and the
# direction marks can make a text look different from what it is.
_UNSAFE = re.compile("[\x00-\x08\x0e-\x1b\x7f-\x84\x86-\x9f\u202a-\u202e\u2066-\u2069\ud800-\udfff]")


def one_line(text: str) -> str:
    """Put text on one line, without the characters that are not safe to print."""
    return " ".join(_UNSAFE.sub("", text).split())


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
