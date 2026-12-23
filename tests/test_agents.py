from __future__ import annotations

import pytest
from conftest import TIME
from records import (
    aborted,
    claude_error,
    claude_prompt,
    claude_question,
    claude_reply,
    claude_tool,
    claude_tool_result,
    codex_command,
    codex_prompt,
    compacted,
    completed,
    event,
    started,
)

ID = "00000000-aaaa-7aaa-8aaa-aaaaaaaaaaaa"
PROMPT = claude_prompt("fix the login")
CODEX_FILLER = {"timestamp": TIME, "type": "response_item", "payload": {"text": "x" * 50_000}}
CLAUDE_FILLER = {"type": "progress", "text": "x" * 50_000}


@pytest.mark.parametrize(
    ("records", "status"),
    [
        ([PROMPT, claude_reply("All good.")], "done"),
        ([PROMPT, claude_reply("Do you want me to push?")], "asks you"),
        ([PROMPT, claude_reply("Which one?\n1 or 2")], "asks you"),
        ([PROMPT], "cut off"),
        ([PROMPT, claude_tool("Bash")], "cut off"),
        ([PROMPT, claude_tool("Bash"), claude_tool_result("ok")], "cut off"),
        ([PROMPT, claude_tool("Bash"), claude_tool_result("[Request interrupted by user for tool use]")], "stopped"),
        ([PROMPT, claude_prompt("[Request interrupted by user]")], "stopped"),
        ([PROMPT, claude_reply("All good."), {**claude_tool("Read"), "isSidechain": True}], "done"),
        ([PROMPT, claude_error()], "cut off"),
        ([PROMPT, claude_error(), claude_prompt("again"), claude_reply("All good.")], "done"),
        ([PROMPT, claude_question("Blue or red?")], "asks you"),
        ([PROMPT, claude_question("Blue or red?"), claude_tool_result("Blue")], "cut off"),
    ],
)
def test_claude_status(workspace, records, status):
    workspace.claude(ID, *records)
    assert workspace.rows()[ID]["status"] == status


@pytest.mark.parametrize(
    ("records", "status"),
    [
        ([started(), codex_prompt("a"), completed("Added.")], "done"),
        ([started(), codex_prompt("a"), completed("Do you want more?")], "asks you"),
        ([started(), codex_prompt("a"), aborted()], "stopped"),
        ([started(), codex_prompt("a"), codex_command()], "cut off"),
        ([started(), codex_prompt("a"), completed(), started(2), codex_prompt("b", 2)], "cut off"),
        # A background command of this turn, or of an earlier turn, ends after the last turn.
        ([started(), codex_prompt("a"), completed(), codex_command()], "done"),
        ([started(), codex_prompt("a"), completed(), started(2), completed(turn=2), codex_command(1)], "done"),
    ],
)
def test_codex_status(workspace, records, status):
    workspace.codex(ID, *records)
    assert workspace.rows()[ID]["status"] == status


def test_a_recent_open_turn_is_working(workspace):
    workspace.codex(ID, started(), codex_prompt("a"), codex_command(), age=0)
    row = workspace.rows()[ID]
    assert (row["status"], row["last_tool"]) == ("working", "a command")


def test_claude_details(workspace):
    title = {"type": "custom-title", "customTitle": "Login"}
    workspace.claude(ID, title, PROMPT, claude_tool("Bash", cached_tokens=250_000))
    row = workspace.rows("--big")[ID]
    assert (row["title"], row["first_prompt"], row["last_tool"]) == ("Login", "fix the login", "Bash")
    assert (row["context_tokens"], row["branch"], row["cwd"]) == (250_005, "main", str(workspace.project))


def test_codex_details_in_a_file_larger_than_the_ends_that_are_read(workspace):
    usage = {"last_token_usage": {"input_tokens": 300_000, "cached_input_tokens": 299_000}}
    workspace.codex(
        ID,
        started(),
        codex_prompt("first"),
        *[CODEX_FILLER] * 15,
        compacted("we chose sqlite", "2026-01-02T05:00:00.000Z"),
        *[CODEX_FILLER] * 25,
        event("token_count", info=usage),
        completed(),
    )
    names = [{"id": ID, "thread_name": "Old name"}, {"id": ID, "thread_name": "New name"}]
    workspace.write(workspace.root / "codex" / "session_index.jsonl", names)
    row = workspace.rows()[ID]
    assert (row["title"], row["first_prompt"], row["status"]) == ("New name", "first", "done")
    assert (row["context_tokens"], row["compactions"]) == (300_000, 1)
    assert row["last_compaction"] - row["updated"] == 6955


def test_codex_old_format(workspace):
    workspace.codex(ID, started(), event("user_message", message="old format"), completed())
    assert workspace.rows()[ID]["first_prompt"] == "old format"


def test_automated_runs_are_hidden(workspace):
    other = ID.replace("0", "1")
    workspace.codex(ID, started(), codex_prompt("nightly"), completed(), source="exec")
    workspace.claude(other, PROMPT, claude_reply("Ok."), entrypoint="sdk-cli")
    assert workspace.rows() == {}
    assert set(workspace.rows("-a")) == {ID, other}


def test_codex_subagents_are_not_sessions(workspace):
    workspace.codex(ID, started(), codex_prompt("child"), completed(), source={"subagent": {}})
    assert "No sessions found" in workspace.run("-a", "-l", code=1)


def test_damaged_lines_are_ignored(workspace):
    path = workspace.codex(ID, started(), codex_prompt("a"), completed())
    with path.open("a") as file:
        file.write('{"type":"event_msg","payload":null}\n[]\n{"type":"event_msg","payl')
    assert workspace.rows()[ID]["status"] == "done"


@pytest.mark.parametrize("entrypoint", ["claude-vscode", "claude-desktop"])
def test_sessions_of_an_editor_are_not_automated(workspace, entrypoint):
    workspace.claude(ID, PROMPT, claude_reply("Ok."), entrypoint=entrypoint)
    assert ID in workspace.rows()


def test_a_long_codex_turn_is_open(workspace):
    done = [started(), codex_prompt("a"), completed()]
    workspace.codex(ID, *done, *[CODEX_FILLER] * 6, started(2), codex_prompt("b", 2), *[CODEX_FILLER] * 80)
    row = workspace.rows()[ID]
    assert (row["status"], row["first_prompt"], row["last_prompt"]) == ("cut off", "a", "b")


def test_a_very_long_turn_is_open_without_a_read_of_the_whole_file(workspace, monkeypatch):
    from midturn.agents import base
    from midturn.agents.codex import Codex

    monkeypatch.setattr(base, "MAX_TAIL_BYTES", base.TAIL_BYTES)
    path = workspace.codex(ID, started(), codex_prompt("a"), completed(), *[CODEX_FILLER] * 40)
    assert Codex().scan(str(path)).status(now=0) == "working"


def test_a_large_tool_result_at_the_end_does_not_hide_the_turn(workspace):
    done = [PROMPT, claude_reply("Done.")]
    workspace.claude(ID, *done, *[CLAUDE_FILLER] * 6, claude_prompt("next"), claude_tool_result("y" * 1_500_000))
    assert workspace.rows()[ID]["status"] == "cut off"


@pytest.mark.parametrize(
    "record",
    [
        {"type": "user", "message": "text"},
        {"type": "user", "message": {"content": [{"type": "text", "text": None}]}},
        {"type": "assistant", "message": {"content": [], "usage": [1]}},
    ],
)
def test_claude_records_of_an_unknown_shape_are_skipped(workspace, record):
    workspace.claude(ID, PROMPT, claude_reply("Done."), record)
    assert workspace.rows()[ID]["status"] == "done"
    assert ID in workspace.rows("-s", "login")


def test_codex_records_of_an_unknown_shape_are_skipped(workspace):
    workspace.codex(ID, started(), codex_prompt("a"), event("item_completed", item="text"), completed())
    assert workspace.rows()[ID]["status"] == "done"


def test_a_folder_that_cannot_be_read_is_skipped(workspace):
    workspace.claude(ID, PROMPT, claude_reply("Ok."))
    locked = workspace.root / "claude" / "projects" / "locked"
    locked.mkdir(mode=0)
    try:
        assert ID in workspace.rows()
    finally:
        locked.chmod(0o700)
