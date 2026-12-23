"""Claude Code: ~/.claude/projects/<folder>/<session id>.jsonl

Each line is one record. There is no record for the end of a turn, so the status comes from the last message:
a reply with stop_reason "end_turn" ends the turn, a tool call or a tool result leaves it open.
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Iterator
from typing import Any

from midturn.agents.base import MAX_MESSAGE, MAX_REPLY, SUMMARY, TYPED, USER, Agent, Message, Reader, read_session
from midturn.files import count_marker
from midturn.session import Session, Turn
from midturn.text import clean_prompt, parse_time

_CWD = re.compile(r'"cwd":("(?:[^"\\]|\\.)*")')
_BRANCH = re.compile(r'"gitBranch":("(?:[^"\\]|\\.)*")')
_ENTRYPOINT = re.compile(r'"entrypoint":"([^"]*)"')
_COMPACTION = b'"subtype":"compact_boundary"'
_INTERRUPTED = "[Request interrupted by user"
_CONTINUED = "This session is being continued from a previous conversation"
_INTERACTIVE = ("", "cli", "claude-vscode", "claude-desktop", "claude-desktop-3p")  # the other entrypoints are scripts
_QUESTION_TOOLS = ("AskUserQuestion", "ExitPlanMode")
_CONTEXT_KEYS = ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")


class Claude(Agent):
    key = "claude"
    name = "Claude"
    new_command = "/clear"
    root = os.path.join(os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude"), "projects")

    def files(self) -> Iterator[str]:
        try:
            folders = [entry.path for entry in os.scandir(self.root) if entry.is_dir()]
        except OSError:
            return
        for folder in folders:
            try:
                names = os.listdir(folder)
            except OSError:
                continue
            for name in names:
                if name.endswith(".jsonl"):
                    yield os.path.join(folder, name)

    def session_id(self, path: str) -> str:
        return os.path.basename(path)[: -len(".jsonl")]

    def resume_command(self, session_id: str) -> list[str]:
        return ["claude", "--resume", session_id]

    def start_command(self, prompt: str) -> list[str]:
        return ["claude", prompt]

    def scan(self, path: str) -> Session | None:
        session = read_session(lambda: _Reader(Session(self.key, self.session_id(path), path)), path).finish()
        if session and not session.automated:
            session.compactions, stamp = count_marker(path, _COMPACTION, timestamp_first=False)
            session.last_compaction = parse_time(stamp)
        return session

    def read_messages(self, line: bytes) -> list[Message]:
        from_user = b'"type":"user"' in line
        if not from_user and b'"type":"assistant"' not in line:
            return []
        if from_user and b'"type":"tool_result"' in line:
            return []
        record = _conversation_record(line)
        if record is None:
            return []
        content = (record.get("message") or {}).get("content")
        text = "\n".join(_texts(content)).strip()
        time = parse_time(record.get("timestamp"))
        if record["type"] == "user":
            if record.get("isCompactSummary") or text.startswith(_CONTINUED):
                return [Message(time, SUMMARY, text[:MAX_MESSAGE])] if text else []
            if record.get("isMeta") or not clean_prompt(text) or text.startswith(_INTERRUPTED):
                return []
            return [Message(time, USER, text[:MAX_MESSAGE])]
        found = [Message(time, self.key, text[:MAX_MESSAGE])] if text else []
        typed = [
            value
            for call in _parts(content, "tool_use")
            if "chrome" in call.get("name", "").lower()
            for value in _typed_text(call.get("input"))
        ]
        if typed:
            found.append(Message(time, TYPED, "\n".join(typed)[:MAX_MESSAGE]))
        return found


class _Reader(Reader):
    def __init__(self, session: Session) -> None:
        super().__init__(session)
        self.entrypoint = ""
        self.custom_title = ""

    def finish(self) -> Session | None:
        session = self.session
        session.title = self.custom_title or session.title
        session.automated = self.entrypoint not in _INTERACTIVE
        return session if session.cwd and (self.prompts or session.title) else None

    def read(self, line: str, in_head: bool) -> None:
        session = self.session
        if not session.cwd and (match := _CWD.search(line)):
            session.cwd = json.loads(match.group(1))
        if not self.entrypoint and (match := _ENTRYPOINT.search(line)):
            self.entrypoint = match.group(1)
        if self._read_title(line):
            return
        if '"type":"user"' not in line and '"type":"assistant"' not in line:
            return
        record = _conversation_record(line)
        if record is None:
            return
        if match := _BRANCH.search(line):
            session.branch = json.loads(match.group(1)) or session.branch
        if record["type"] == "user":
            self._read_user(record, in_head)
        else:
            self._read_reply(record)

    def _read_title(self, line: str) -> bool:
        session = self.session
        if line.startswith('{"type":"ai-title"'):
            session.title = _field(line, "aiTitle") or session.title
        elif line.startswith('{"type":"custom-title"'):
            self.custom_title = _field(line, "customTitle") or self.custom_title
        elif line.startswith('{"type":"summary"'):
            session.title = session.title or _field(line, "summary")
        elif line.startswith('{"type":"last-prompt"'):
            session.last_prompt = clean_prompt(_field(line, "lastPrompt")) or session.last_prompt
        else:
            return False
        return True

    def _read_user(self, record: dict[str, Any], in_head: bool) -> None:
        if record.get("isMeta") or record.get("isCompactSummary"):
            return
        content = (record.get("message") or {}).get("content")
        text = " ".join(_texts(content)).strip()
        if text.startswith(_CONTINUED):
            return
        if results := _parts(content, "tool_result"):
            interrupted = _INTERRUPTED in json.dumps(results)[:4000] or text.startswith(_INTERRUPTED)
            self._set_turn(record, Turn.INTERRUPTED if interrupted else Turn.OPEN)
        elif text.startswith(_INTERRUPTED):
            self._set_turn(record, Turn.INTERRUPTED)
        elif prompt := clean_prompt(text):
            self.prompts += 1
            self._set_turn(record, Turn.OPEN)
            if in_head and not self.session.first_prompt:
                self.session.first_prompt = prompt[:300]

    def _read_reply(self, record: dict[str, Any]) -> None:
        session = self.session
        message = record.get("message") or {}
        content, stop_reason = message.get("content"), message.get("stop_reason")
        usage = message.get("usage") or {}
        session.context_tokens = sum(usage.get(key) or 0 for key in _CONTEXT_KEYS) or session.context_tokens
        text = "\n".join(_texts(content)).strip()
        if text:
            session.last_reply = text[-MAX_REPLY:]
        turn = session.turn
        if calls := _parts(content, "tool_use"):
            session.last_tool = str(calls[-1].get("name") or "")
            turn = Turn.OPEN
            if session.last_tool in _QUESTION_TOOLS:
                turn = Turn.ASKED
                session.last_reply = _question(calls[-1].get("input")) or session.last_reply
        elif record.get("isApiErrorMessage"):
            turn = Turn.FAILED
        elif text or stop_reason == "end_turn":
            turn = Turn.ENDED if stop_reason in ("end_turn", "stop_sequence", None) else Turn.OPEN
        self._set_turn(record, turn)

    def _set_turn(self, record: dict[str, Any], turn: Turn) -> None:
        self.set_turn(turn)
        self.session.updated = parse_time(record.get("timestamp")) or self.session.updated


def _conversation_record(line: str | bytes) -> dict[str, Any] | None:
    """The record when it is a message of the main conversation. Subagents write sidechain records."""
    try:
        record = json.loads(line)
    except ValueError:
        return None
    if not isinstance(record, dict) or record.get("type") not in ("user", "assistant") or record.get("isSidechain"):
        return None
    return record


def _field(line: str, key: str) -> str:
    try:
        return str(json.loads(line).get(key) or "")
    except ValueError:
        return ""


def _parts(content: object, kind: str) -> list[dict[str, Any]]:
    if not isinstance(content, list):
        return []
    return [part for part in content if isinstance(part, dict) and part.get("type") == kind]


def _texts(content: object) -> list[str]:
    if isinstance(content, str):
        return [content]
    return [part.get("text", "") for part in _parts(content, "text")]


def _question(tool_input: object) -> str:
    """The questions in the input of AskUserQuestion."""
    questions = tool_input.get("questions") if isinstance(tool_input, dict) else None
    if not isinstance(questions, list):
        return ""
    return "\n".join(str(part["question"]) for part in questions if isinstance(part, dict) and part.get("question"))


def _typed_text(node: object) -> list[str]:
    """Text that Claude typed into a web page, such as a chat message or a form field."""
    if isinstance(node, list):
        return [text for item in node for text in _typed_text(item)]
    if not isinstance(node, dict):
        return []
    found = []
    if node.get("action") == "type" and isinstance(node.get("text"), str):
        found.append(node["text"])
    if "ref" in node and isinstance(node.get("value"), str):
        found.append(node["value"])
    return found + [text for value in node.values() for text in _typed_text(value)]
