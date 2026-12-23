"""Builders for the records that the agents write."""

from __future__ import annotations

from conftest import TIME


def claude_prompt(text: str) -> dict:
    return {"type": "user", "message": {"content": text}}


def claude_reply(text: str) -> dict:
    return {"type": "assistant", "message": {"stop_reason": "end_turn", "content": [{"type": "text", "text": text}]}}


def claude_tool(name: str, cached_tokens: int = 0) -> dict:
    usage = {"input_tokens": 5, "cache_read_input_tokens": cached_tokens}
    call = {"type": "tool_use", "name": name}
    return {"type": "assistant", "message": {"stop_reason": "tool_use", "content": [call], "usage": usage}}


def claude_error() -> dict:
    record = claude_reply("API Error: Connection error.")
    record["message"]["stop_reason"] = "stop_sequence"
    return {**record, "isApiErrorMessage": True}


def claude_question(text: str) -> dict:
    call = {"type": "tool_use", "name": "AskUserQuestion", "input": {"questions": [{"question": text}]}}
    return {"type": "assistant", "message": {"stop_reason": "tool_use", "content": [call]}}


def claude_tool_result(text: str) -> dict:
    return {"type": "user", "message": {"content": [{"type": "tool_result", "content": text}]}}


def event(kind: str, turn: int = 1, **fields: object) -> dict:
    return {"timestamp": TIME, "type": "event_msg", "payload": {"type": kind, "turn_id": f"turn-{turn}", **fields}}


def started(turn: int = 1) -> dict:
    return event("task_started", turn)


def completed(reply: str = "Ready.", turn: int = 1) -> dict:
    return event("task_complete", turn, last_agent_message=reply)


def aborted() -> dict:
    return event("turn_aborted", reason="interrupted")


def item(kind: str, turn: int = 1, **fields: object) -> dict:
    return event("item_completed", turn, item={"type": kind, **fields})


def codex_prompt(text: str, turn: int = 1) -> dict:
    return item("UserMessage", turn, content=[{"type": "text", "text": text}])


def codex_reply(text: str) -> dict:
    return item("AgentMessage", content=[{"type": "Text", "text": text}])


def codex_command(turn: int = 1) -> dict:
    return item("CommandExecution", turn)


def compacted(summary: str, time: str = TIME) -> dict:
    return {"timestamp": time, "type": "compacted", "payload": {"message": summary}}
