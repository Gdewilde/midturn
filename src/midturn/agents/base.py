"""The interface between midturn and one coding agent."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterator
from typing import NamedTuple

from midturn.session import Session

MAX_MESSAGE = 60_000
MAX_REPLY = 1_500
USER = "you"
SUMMARY = "summary"
TYPED = "typed"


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
    def messages(self, line: bytes) -> list[Message]:
        """The conversation text in one line of a session file, for the search and the handoff note."""

    @abstractmethod
    def resume_command(self, session_id: str) -> list[str]: ...

    @abstractmethod
    def start_command(self, prompt: str) -> list[str]: ...

    def titles(self) -> dict[str, str]:
        """Titles that the agent keeps outside its session files, by session ID."""
        return {}
