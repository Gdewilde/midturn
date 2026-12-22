from __future__ import annotations

import pytest

from midturn.files import count_marker
from midturn.formatting import short_time, tokens
from midturn.search import parse_query
from midturn.session import ends_with_question
from midturn.text import clean_prompt, fit, parse_time


@pytest.mark.parametrize(
    ("reply", "expected"),
    [
        ("", False),
        ("Done.", False),
        ("Go?", True),
        ("**Go?**", True),
        ("Go?\nYes or no.", True),
        ("A?\n" + "b" * 90, False),
    ],
)
def test_ends_with_question(reply, expected):
    assert ends_with_question(reply) is expected


def test_text_helpers():
    assert fit("a  b\nc", 10) == "a b c"
    assert fit("abcdef", 4) == "abc…"
    assert clean_prompt("<command>x</command>") == ""
    assert clean_prompt("  fix\n it ") == "fix it"
    assert parse_time("1970-01-01T00:01:00.000Z") == 60
    assert parse_time(None) == parse_time("yesterday") == 0
    assert [tokens(count) for count in (999, 1000, 181_400)] == ["999", "1k", "181k"]
    assert [short_time(1_000_000 - age, 1_000_000) for age in (5, 120)] == ["now", "2m ago"]


def test_parse_query():
    terms = parse_query('the invoice "login page" bugs invoice')
    assert [term.text for term in terms] == ["invoice", "login page", "bugs"]
    assert terms[0].alternatives == ["invoice", "bill", "receipt"]
    assert terms[2].alternatives == ["bugs", "error", "issue"]


@pytest.mark.parametrize("block", [5, 7, 64, 4096])
def test_count_marker_across_blocks(tmp_path, monkeypatch, block):
    monkeypatch.setattr("midturn.files.BLOCK_BYTES", block)
    path = tmp_path / "file"
    path.write_bytes(b"..MARK..MARKMARK...MARK")
    assert count_marker(str(path), b"MARK", timestamp_first=True)[0] == 4
