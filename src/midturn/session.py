"""The session model: what midturn knows about one conversation."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from midturn.text import one_line

LIVE_SECONDS = 120
LARGE_CONTEXT = 200_000
HEAVY_CONTEXT = 400_000
HEAVY_COMPACTIONS = 2


class Turn(str, Enum):
    """How the last turn in the file stands."""

    OPEN = "open"
    ENDED = "ended"
    INTERRUPTED = "interrupted"
    FAILED = "failed"
    """The agent gave up after an error, such as a lost connection."""
    ASKED = "asked"
    """The agent waits in a tool that asks the user a question."""


class Status(str, Enum):
    WORKING = "working"
    CUT_OFF = "cut off"
    STOPPED = "stopped"
    ASKS = "asks you"
    DONE = "done"

    @property
    def icon(self) -> str:
        return {"working": "●", "cut off": "◐", "stopped": "■", "asks you": "?", "done": "✓"}[self.value]

    @property
    def unfinished(self) -> bool:
        return self is not Status.DONE


class ContextLevel(Enum):
    NORMAL = 0
    LARGE = 1
    HEAVY = 2


@dataclass
class Session:
    agent: str
    id: str
    path: str
    cwd: str = ""
    branch: str = ""
    title: str = ""
    first_prompt: str = ""
    last_prompt: str = ""
    last_reply: str = ""
    last_tool: str = ""
    turn: Turn = Turn.OPEN
    automated: bool = False
    context_tokens: int = 0
    compactions: int = 0
    last_compaction: int = 0
    updated: float = 0
    modified: float = 0

    @property
    def label(self) -> str:
        return one_line(self.title or self.first_prompt or self.last_prompt or "(no prompt)")

    @property
    def context_level(self) -> ContextLevel:
        if self.context_tokens >= HEAVY_CONTEXT or self.compactions >= HEAVY_COMPACTIONS:
            return ContextLevel.HEAVY
        if self.context_tokens >= LARGE_CONTEXT:
            return ContextLevel.LARGE
        return ContextLevel.NORMAL

    def status(self, now: float) -> Status:
        if self.turn is Turn.ENDED:
            return Status.ASKS if ends_with_question(self.last_reply) else Status.DONE
        if self.turn is Turn.INTERRUPTED:
            return Status.STOPPED
        if self.turn is Turn.ASKED:
            return Status.ASKS
        if self.turn is Turn.FAILED:
            return Status.CUT_OFF
        return Status.WORKING if now - self.modified < LIVE_SECONDS else Status.CUT_OFF


def ends_with_question(reply: str) -> bool:
    """True when a reply ends with a question. A short line after the question is allowed."""
    lines = [line.strip() for line in reply.splitlines() if line.strip()]
    if not lines:
        return False
    if lines[-1].endswith(("?", "?**")):
        return True
    return len(lines) > 1 and lines[-2].endswith("?") and len(lines[-1]) < 80
