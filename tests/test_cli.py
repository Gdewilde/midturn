from __future__ import annotations

import json

import pytest
from conftest import to_line
from records import (
    claude_prompt,
    claude_reply,
    codex_command,
    codex_prompt,
    codex_reply,
    compacted,
    completed,
    started,
)

CLAUDE = "11111111-1111-4111-8111-111111111111"
CODEX = "22222222-2222-7222-8222-222222222222"


@pytest.fixture
def both(workspace):
    workspace.claude(CLAUDE, claude_prompt("write the parser"), claude_reply("The zebra parser works."))
    workspace.codex(
        CODEX, started(), codex_prompt("write the cache"), codex_reply("The zebra cache works."), completed()
    )
    return workspace


def test_resume_starts_the_right_agent_in_the_folder(both):
    assert both.run("--here", "--id", CLAUDE[:8]) == f"claude|{both.project}|--resume|{CLAUDE}\n"
    assert both.run("--here", "--agent", "codex", "-r", "1") == f"codex|{both.project}|resume|{CODEX}\n"


def test_command_is_quoted(both):
    assert both.run("--agent", "codex", "--command", "1") == f"cd '{both.project}' && codex resume {CODEX}\n"


def test_filters(both):
    assert set(both.rows("parser")) == {CLAUDE}
    assert set(both.rows("--agent", "codex")) == {CODEX}
    assert both.rows("-u") == {}


def test_list(both):
    text = both.run("-l")
    assert "✓ done" in text
    assert "write the parser" in text


def test_errors(both):
    assert "from 1 to 2" in both.run("-r", "3", code=1)
    assert "from 1 to 2" in both.run("-f", "0", code=1)
    assert "0 sessions match" in both.run("--id", "nope", code=1)
    both.project.rename(both.root / "moved")
    assert "does not exist" in both.run("--here", "-r", "1", code=1)
    assert "does not exist" in both.run("--here", "-f", "1", code=1)


def test_fresh_start_writes_a_private_handoff_note(workspace):
    records = [started(), codex_prompt("use postgres"), compacted("the plan"), completed("Migrated.")]
    workspace.codex(CODEX, *records)
    assert workspace.run("--here", "-f", "1").startswith(f"codex|{workspace.project}|This continues an earlier session")
    note = workspace.root / "cache" / "midturn" / "handoff" / f"{CODEX}.md"
    text = note.read_text()
    for part in ("earlier Codex session", f"codex resume {CODEX}", "the plan", "1. use postgres", "Migrated."):
        assert part in text
    assert note.stat().st_mode & 0o777 == 0o600


def test_search_reads_both_agents_and_new_lines(both):
    assert set(both.rows("-s", "zebra")) == {CLAUDE, CODEX}
    path = next((both.root / "codex").rglob("rollout-*.jsonl"))
    with path.open("a") as file:
        file.write(to_line(codex_reply("Now a walrus.")))
    assert both.rows("-s", "walrus", "elephant")[CODEX]["match"]["words"] == ["walrus"]
    path.unlink()
    assert set(both.rows("-s", "zebra")) == {CLAUDE}


def test_cache_follows_the_files_and_is_private(workspace):
    records = [started(), codex_prompt("a"), codex_command()]
    workspace.codex(CODEX, *records)
    assert workspace.rows()[CODEX]["status"] == "cut off"
    workspace.codex(CODEX, *records, completed())
    assert workspace.rows()[CODEX]["status"] == "done"
    cache = workspace.root / "cache" / "midturn" / "sessions.json"
    assert cache.stat().st_mode & 0o777 == 0o600
    cache.write_text("damaged")
    assert workspace.rows()[CODEX]["status"] == "done"


def test_settings(both):
    path = both.root / "config" / "midturn.json"
    path.parent.mkdir()
    path.write_text(json.dumps({"paths": {"~/my ": "short/"}, "future": 1}))
    assert "short/project" in both.run("-l")
    both.run("--set-open", "tab")
    assert json.loads(path.read_text()) == {"paths": {"~/my ": "short/"}, "future": 1, "open": "tab"}


def test_session_files_do_not_change(both):
    files = [path for name in ("claude", "codex") for path in (both.root / name).rglob("*.jsonl")]
    before = [(path.read_bytes(), path.stat().st_mtime_ns) for path in files]
    both.run("-l")
    both.run("-l", "-s", "zebra")
    both.run("--here", "-f", "1")
    assert [(path.read_bytes(), path.stat().st_mtime_ns) for path in files] == before
