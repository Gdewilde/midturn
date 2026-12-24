from __future__ import annotations

import json
import subprocess
import sys

import pytest
from conftest import to_line
from records import (
    claude_prompt,
    claude_reply,
    claude_tool,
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


def test_the_fresh_start_advice_names_the_right_session(both):
    heavy = "33333333-3333-4333-8333-333333333333"
    both.claude(heavy, claude_prompt("large"), claude_tool("Bash", cached_tokens=500_000))
    both.env["COLUMNS"] = "250"
    value = both.run("-l", "--big").split("midturn -f ")[1].split()[0]
    assert both.run("--command", value).endswith(f"claude --resume {heavy}\n")
    assert "0 sessions match" in both.run("-r", "99999999", code=1)
    assert "from 1 to 3" in both.run("-r", "abc", code=1)


def test_a_damaged_index_is_built_again(both):
    assert set(both.rows("-s", "zebra")) == {CLAUDE, CODEX}
    (both.root / "cache" / "midturn" / "index.db").write_text("damaged" * 1000)
    assert set(both.rows("-s", "zebra")) == {CLAUDE, CODEX}


def test_a_settings_file_with_an_error_is_not_replaced(both):
    path = both.root / "config" / "midturn.json"
    path.parent.mkdir()
    path.write_text('{"paths": {"~/code/": ""},}')
    assert "is not saved" in both.run("--set-open", "tab", code=1)
    assert path.read_text() == '{"paths": {"~/code/": ""},}'
    assert "write the parser" in both.run("-l")


def test_text_from_a_session_cannot_control_the_terminal(workspace):
    workspace.claude(CLAUDE, claude_prompt("half \ud83d nul \x00 title \x1b]0;x\x07 end"), claude_reply("ok"))
    assert "half nul title ]0;x end" in workspace.run("-l")


def test_a_closed_pipe_is_not_an_error(both):
    for number in range(300):
        both.claude(f"{number:08d}-1111-4111-8111-111111111111", claude_prompt("p" * 300), claude_reply("r" * 900))
    command = f"'{sys.executable}' -m midturn --json -n 0 | head -1"
    result = subprocess.run(command, shell=True, env=both.env, capture_output=True, text=True, check=False)
    assert (result.stdout, result.stderr) == ("[\n", "")


def test_an_agent_that_cannot_start(both):
    (both.root / "bin" / "claude").chmod(0o644)
    both.env["PATH"] = str(both.root / "bin")
    error = both.run("--here", "--id", CLAUDE, code=1)
    assert "claude cannot start" in error
    assert "Traceback" not in error


def fake_claude(both, reply: str) -> None:
    """A claude command that stores its input and gives this reply."""
    program = both.root / "bin" / "claude"
    program.write_text(f"#!/bin/sh\ncat > '{both.root}/asked'\ncat <<'END'\n{reply}\nEND\n")


def test_ask(both):
    fake_claude(both, '```json\n[{"n": 2, "why": "about it"}, {"n": 99}, {"n": 2}, 5]\n```')
    rows = both.rows("--ask", "the zebra one")
    asked = json.loads((both.root / "asked").read_text())
    assert asked["request"] == "the zebra one"
    assert len(asked["sessions"]) == 2
    assert [row["why"] for row in rows.values()] == ["about it"]
    assert next(iter(rows.values()))["first_prompt"] == asked["sessions"][1]["first"]
    assert "about it" in both.run("-l", "--ask", "the zebra one")


def test_ask_sends_a_large_input(both):
    fake_claude(both, "[]")
    for number in range(300):
        both.claude(f"{number:08d}-1111-4111-8111-111111111111", claude_prompt("p" * 300), claude_reply("r"))
    assert both.rows("--ask", "zebra") == {}
    assert (both.root / "asked").stat().st_size > 65536
    json.loads((both.root / "asked").read_text())


def test_ask_errors(both):
    assert "Describe the session" in both.run("--ask", code=1)
    fake_claude(both, "Sorry.")
    assert "cannot read" in both.run("--json", "--ask", "zebra", code=1)
    (both.root / "bin" / "claude").write_text("#!/bin/sh\necho 'Please log in' >&2\nexit 1\n")
    assert "Please log in" in both.run("--json", "--ask", "zebra", code=1)
