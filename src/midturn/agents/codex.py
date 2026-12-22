"""Codex: ~/.codex/sessions/YYYY/MM/DD/rollout-<time>-<session id>.jsonl

Each turn has explicit events: task_started, then task_complete or turn_aborted. New versions of Codex write messages
and tool runs as item_completed events. Old versions write user_message and agent_message events.
"""

from __future__ import annotations

import json
import os
from collections.abc import Iterator
from typing import Any

from midturn.agents.base import MAX_MESSAGE, MAX_REPLY, SUMMARY, USER, Agent, Message
from midturn.files import count_marker, read_ends
from midturn.session import Session, Turn
from midturn.text import clean_prompt, parse_time

_COMPACTION = b'"type":"compacted","payload"'
_UUID_LENGTH = 36
_TYPE_WINDOW = 200  # the type of a record is always near the start of its line
_TOOLS = {
    "CommandExecution": "a command",
    "FileChange": "a file change",
    "McpToolCall": "an MCP tool",
    "WebSearch": "a web search",
}


class Codex(Agent):
    key = "codex"
    name = "Codex"
    new_command = "/new"
    home = os.environ.get("CODEX_HOME") or os.path.expanduser("~/.codex")
    root = os.path.join(home, "sessions")

    def files(self) -> Iterator[str]:
        for folder, _, names in os.walk(self.root):
            for name in names:
                if name.startswith("rollout-") and name.endswith(".jsonl"):
                    yield os.path.join(folder, name)

    def session_id(self, path: str) -> str:
        return os.path.basename(path)[: -len(".jsonl")][-_UUID_LENGTH:]

    def resume_command(self, session_id: str) -> list[str]:
        return ["codex", "resume", session_id]

    def start_command(self, prompt: str) -> list[str]:
        return ["codex", prompt]

    def titles(self) -> dict[str, str]:
        found = {}
        try:
            with open(os.path.join(self.home, "session_index.jsonl"), encoding="utf-8", errors="replace") as file:
                for line in file:
                    try:
                        record = json.loads(line)
                        found[record["id"]] = record.get("thread_name") or ""  # the last line for an ID wins
                    except (ValueError, KeyError, TypeError):
                        continue
        except OSError:
            pass
        return found

    def scan(self, path: str) -> Session | None:
        reader = _Reader(Session(agent=self.key, id=self.session_id(path), path=path))
        for part, lines in enumerate(read_ends(path)):
            for line in lines:
                reader.read(line, in_head=part == 0)
        session = reader.finish()
        if session:
            session.compactions, stamp = count_marker(path, _COMPACTION, timestamp_first=True)
            session.last_compaction = parse_time(stamp)
        return session

    def messages(self, line: bytes) -> list[Message]:
        start = line[:_TYPE_WINDOW]
        if b'"type":"compacted"' not in start and b'_message"' not in start and b'"item_completed"' not in start:
            return []
        kind, payload, time = _parse(line)
        if kind == "compacted":
            text = payload.get("message")
            role = SUMMARY
        elif kind == "event_msg":
            role, text = _message(payload)
        else:
            return []
        if not isinstance(text, str) or not text or (role == USER and not clean_prompt(text)):
            return []
        return [Message(time, role, text[:MAX_MESSAGE])]


class _Reader:
    """Collects the metadata of one session, line by line."""

    def __init__(self, session: Session) -> None:
        self.session = session
        self.prompts = 0
        self.has_meta = False
        self.is_subagent = False

    def finish(self) -> Session | None:
        return self.session if self.session.cwd and self.prompts and not self.is_subagent else None

    def read(self, line: str, in_head: bool) -> None:
        start = line[:_TYPE_WINDOW]
        if '"type":"event_msg"' not in start and '"type":"session_meta"' not in start:
            return
        kind, payload, time = _parse(line)
        if kind == "session_meta":
            self._read_meta(payload)
        elif kind == "event_msg":
            self._read_event(payload, time, in_head)

    def _read_meta(self, payload: dict[str, Any]) -> None:
        if self.has_meta:
            return  # the file of a fork or a subagent repeats the record of its parent
        self.has_meta = True
        source = payload.get("source")
        self.is_subagent = isinstance(source, dict) or payload.get("thread_source") == "subagent"
        self.session.automated = source == "exec"
        self.session.cwd = payload.get("cwd") or ""
        self.session.branch = (payload.get("git") or {}).get("branch") or ""

    def _read_event(self, payload: dict[str, Any], time: int, in_head: bool) -> None:
        session, kind = self.session, payload.get("type")
        if kind == "token_count":
            usage = (payload.get("info") or {}).get("last_token_usage") or {}
            session.context_tokens = usage.get("input_tokens") or session.context_tokens  # includes cached tokens
            return
        if kind == "task_started":
            session.turn, session.last_tool = Turn.OPEN, ""
        elif kind == "task_complete":
            session.turn = Turn.ENDED
            session.last_reply = (payload.get("last_agent_message") or session.last_reply).strip()[-MAX_REPLY:]
        elif kind == "turn_aborted":
            session.turn = Turn.INTERRUPTED
        elif kind in ("item_completed", "user_message", "agent_message"):
            # This never opens the turn again: a background command can end long after its turn.
            self._read_item(payload, in_head)
        else:
            return
        session.updated = time or session.updated

    def _read_item(self, payload: dict[str, Any], in_head: bool) -> None:
        session = self.session
        role, text = _message(payload)
        if role == USER:
            if prompt := clean_prompt(text):
                self.prompts += 1
                session.last_prompt = prompt[:2000]
                if in_head and not session.first_prompt:
                    session.first_prompt = prompt[:300]
        elif text:
            session.last_reply = text[-MAX_REPLY:]
        else:
            item = (payload.get("item") or {}).get("type") or ""
            session.last_tool = _TOOLS.get(item, session.last_tool)


def _parse(line: str | bytes) -> tuple[str, dict[str, Any], int]:
    """The type, the payload and the time of a record. The type is "" when the line cannot be read."""
    try:
        record = json.loads(line)
    except ValueError:
        return "", {}, 0
    if not isinstance(record, dict) or not isinstance(record.get("payload"), dict):
        return "", {}, 0
    return record.get("type") or "", record["payload"], parse_time(record.get("timestamp"))


def _message(payload: dict[str, Any]) -> tuple[str, str]:
    """The role and the text when an event holds a message, else ("", "")."""
    kind = payload.get("type")
    if kind in ("user_message", "agent_message"):
        text = payload.get("message")
        return (USER if kind == "user_message" else Codex.key), text.strip() if isinstance(text, str) else ""
    item = payload.get("item") or {}
    if kind != "item_completed" or item.get("type") not in ("UserMessage", "AgentMessage"):
        return "", ""
    text = "\n".join(part.get("text") or "" for part in item.get("content") or [] if isinstance(part, dict))
    return (USER if item["type"] == "UserMessage" else Codex.key), text.strip()
