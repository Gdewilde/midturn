"""Drives the real picker in a pseudo-terminal."""

from __future__ import annotations

import contextlib
import fcntl
import os
import pty
import select
import signal
import struct
import sys
import termios
import time

import pytest
from records import codex_command, codex_prompt, codex_reply, completed, started

IDS = [f"{number:08d}-aaaa-7aaa-8aaa-aaaaaaaaaaaa" for number in range(60)]


class Terminal:
    def __init__(self, workspace, *arguments: str, rows: int = 30, columns: int = 150) -> None:
        self.process, self.screen = pty.fork()
        if self.process == 0:
            os.chdir(workspace.root)
            os.execve(sys.executable, [sys.executable, "-m", "midturn", *arguments], workspace.env)
        fcntl.ioctl(self.screen, termios.TIOCSWINSZ, struct.pack("HHHH", rows, columns, 0, 0))
        self.output = ""

    def wait_for(self, text: str, seconds: float = 10) -> None:
        end = time.time() + seconds
        while text not in self.output:
            assert time.time() < end, f"{text!r} is not in {self.output!r}"
            if select.select([self.screen], [], [], 0.1)[0]:
                try:
                    self.output += os.read(self.screen, 65536).decode("utf-8", "replace")
                except OSError:  # Linux: the process closed the terminal
                    assert text in self.output, self.output
                    return

    def press(self, keys: str) -> None:
        self.output = ""
        os.write(self.screen, keys.encode())

    def exit_code(self) -> int:
        """Read the rest of the output, because a process cannot close a terminal with unread output."""
        end = time.time() + 10
        while time.time() < end:
            if select.select([self.screen], [], [], 0.05)[0]:
                with contextlib.suppress(OSError):
                    os.read(self.screen, 65536)
            process, status = os.waitpid(self.process, os.WNOHANG)
            if process:
                self.process = 0
                return os.waitstatus_to_exitcode(status)
        raise AssertionError("The picker did not close.")

    def close(self) -> None:
        if self.process:
            os.kill(self.process, signal.SIGKILL)
            os.waitpid(self.process, 0)
        os.close(self.screen)


@pytest.fixture
def open_picker(busy):
    terminals = []

    def start(*arguments: str, **size: int) -> Terminal:
        terminals.append(Terminal(busy, *arguments, **size))
        return terminals[-1]

    yield start
    for terminal in terminals:
        terminal.close()


@pytest.fixture
def busy(workspace):
    for number, session_id in enumerate(IDS):
        end = [codex_command()] if number == 7 else [codex_reply(f"Animal {number}"), completed()]
        workspace.codex(session_id, started(), codex_prompt(f"task number {number}."), *end)
    return workspace


def test_filter_and_resume(busy, open_picker):
    terminal = open_picker("--here")
    terminal.wait_for("60 shown, 1 not finished")
    terminal.press("\t")
    terminal.wait_for("task number 7.")
    terminal.press("\r")
    terminal.wait_for(f"codex|{busy.project}|resume|{IDS[7]}")
    assert terminal.exit_code() == 0


def test_scroll_to_the_end_shows_the_selected_row(open_picker):
    terminal = open_picker()
    terminal.wait_for("60 shown")
    terminal.press("\x1b[1;9F")  # a key sequence that no terminal database knows must not close the picker
    terminal.press("\x0e" * 70)
    terminal.wait_for("first: task number")
    terminal.press("zzz")
    terminal.wait_for("No sessions match")
    terminal.press("\x03")
    assert terminal.exit_code() == 0


def test_search_in_conversations(open_picker):
    terminal = open_picker("animal", "42")
    terminal.wait_for("No sessions match")
    terminal.press("\x13")
    terminal.wait_for("Animal 42")
    terminal.press("\x03")
    assert terminal.exit_code() == 0


def test_escape_closes(open_picker):
    terminal = open_picker()
    terminal.wait_for("60 shown")
    terminal.press("\x1b")
    assert terminal.exit_code() == 0


def test_a_small_window_does_not_break(open_picker):
    terminal = open_picker(rows=5, columns=30)
    terminal.wait_for("task")
    terminal.press("\x0e\x0e\x10\x03")
    assert terminal.exit_code() == 0
