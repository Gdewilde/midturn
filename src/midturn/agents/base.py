"""The interface between midturn and one coding agent."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable, Iterator
from typing import NamedTuple

from midturn.files import TAIL_BYTES, read_ends
from midturn.session import Session, Turn

MAX_MESSAGE = 60_000
MAX_REPLY = 1_500
USER = "you"
SUMMARY = "summary"
TYPED = "typed"
MAX_TAIL_BYTES = 64 * TAIL_BYTES
MALFORMED = (AttributeError, KeyError, TypeError, ValueError)
"""What a record with an unknown shape can raise. Such a record is skipped."""


class Message(NamedTuple):
    time: int
    role: str
    text: str


class Agent(ABC):
    """Reads the session files of one agent and builds its commands.

    An adapter only reads. It never changes the files of the agent.
    """

    key: str
    """Short name for the list, the --agent option and the message roles."""
    name: str
    new_command: str
    """The command that starts a new conversation inside the agent."""
    root: str
    """The folder with the session files."""

    @abstractmethod
    def files(self) -> Iterator[str]:
        """The path of each session file."""

    @abstractmethod
    def session_id(self, path: str) -> str:
        """The ID that the resume command of the agent accepts."""

    @abstractmethod
    def scan(self, path: str) -> Session | None:
        """Read one session, or return None when the file holds no conversation with the user."""

    @abstractmethod
    def read_messages(self, line: bytes) -> list[Message]:
        """The conversation text in one line of a session file. Call `messages` instead: it skips bad records."""

    def messages(self, line: bytes) -> list[Message]:
        """The conversation text in one line of a session file, for the search and the handoff note."""
        try:
            return self.read_messages(line)
        except MALFORMED:
            return []

    @abstractmethod
    def resume_command(self, session_id: str) -> list[str]: ...

    @abstractmethod
    def start_command(self, prompt: str) -> list[str]: ...

    def titles(self) -> dict[str, str]:
        """Titles that the agent keeps outside its session files, by session ID."""
        return {}


class Reader(ABC):
    """Collects the metadata of one session, line by line."""

    def __init__(self, session: Session) -> None:
        self.session = session
        self.prompts = 0
        self.turn_known = False

    @abstractmethod
    def read(self, line: str, in_head: bool) -> None: ...

    @abstractmethod
    def finish(self) -> Session | None:
        """The session, or None when the file holds no conversation with the user."""

    def set_turn(self, turn: Turn) -> None:
        self.session.turn = turn
        self.turn_known = True


def read_session(new_reader: Callable[[], Reader], path: str) -> Reader:
    """Read the head and the tail of a session file.

    The tail grows until it shows how the last turn stands. One long turn, or one large tool result, can fill it.
    """
    tail_bytes = TAIL_BYTES
    while True:
        reader, parts = new_reader(), read_ends(path, tail_bytes)
        for number, lines in enumerate(parts):
            reader.turn_known = False
            for line in lines:
                try:
                    reader.read(line, in_head=number == 0)
                except MALFORMED:
                    continue
        if reader.turn_known or len(parts) == 1:
            return reader
        if tail_bytes >= MAX_TAIL_BYTES:
            reader.set_turn(Turn.OPEN)  # nothing ended the turn for a very long time
            return reader
        tail_bytes *= 4
