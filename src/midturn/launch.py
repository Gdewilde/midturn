"""Starts the agents: resume a session, or start fresh with a handoff note."""

from __future__ import annotations

import os
import shlex
import subprocess
import sys
from pathlib import Path
from typing import NoReturn

from midturn.agents import AGENTS
from midturn.agents.base import SUMMARY, USER
from midturn.config import CACHE_DIR
from midturn.files import write_private
from midturn.formatting import context_line
from midturn.session import Session
from midturn.text import clean_prompt, one_line

HANDOFF_DIR = CACHE_DIR / "handoff"
_GHOSTTY = "/Applications/Ghostty.app"
_GHOSTTY_TAB = """on run argv
  tell application "Ghostty"
    set cfg to new surface configuration
    set initial working directory of cfg to item 1 of argv
    set initial input of cfg to (item 2 of argv) & linefeed
    if (count of windows) is 0 then
      new window with configuration cfg
    else
      new tab in front window with configuration cfg
    end if
  end tell
end run"""
_CLIPBOARDS = (["pbcopy"], ["wl-copy"], ["xclip", "-selection", "clipboard"])


class LaunchError(Exception):
    """The agent cannot start. The message is for the user."""


def resume(session: Session, in_tab: bool) -> None:
    """Resume a session. In this tab, the agent replaces midturn and the function does not return."""
    _launch(session, _resume_command(session), in_tab)


def start_fresh(session: Session, in_tab: bool) -> None:
    """Start a new session in the same folder that reads a handoff note about this one."""
    _check_folder(session)
    try:
        note = write_handoff(session)
    except OSError as error:
        raise LaunchError(f"The handoff note cannot be written: {error}") from None
    prompt = (
        f"This continues an earlier session ({session.label[:80]}). Read the handoff note {note} first. "
        "Then tell me in 5 lines or fewer where the work stands, and ask what to do next. "
        "Do not start work before I answer."
    )
    _launch(session, AGENTS[session.agent].start_command(prompt), in_tab)


def resume_line(session: Session) -> str:
    """The resume command as one shell line."""
    return f"cd {shlex.quote(session.cwd)} && {shlex.join(_resume_command(session))}"


def copy(text: str) -> bool:
    """Copy text to the clipboard. Return False when there is no clipboard tool that works."""
    for command in _CLIPBOARDS:
        try:
            if (
                subprocess.run(
                    command, input=text.encode("utf-8", "replace"), stderr=subprocess.DEVNULL, check=False
                ).returncode
                == 0
            ):
                return True
        except OSError:
            continue
    return False


def write_handoff(session: Session) -> Path:
    """Write a short note that lets a new session continue the work of this one."""
    agent = AGENTS[session.agent]
    summary, prompts = "", []
    with open(session.path, "rb") as file:
        for line in file:
            for message in agent.messages(line):
                if message.role == SUMMARY:
                    summary = message.text
                elif message.role == USER:
                    prompts.append(clean_prompt(message.text))
    sections = [
        f"# Handoff: {session.label}",
        f"This note continues an earlier {agent.name} session. It replaces the long history of that session.",
        f"- Folder: {session.cwd}\n"
        f"- Branch: {session.branch or '-'}\n"
        f"- Earlier session: {session.id} (`{shlex.join(_resume_command(session))}` opens it again)\n"
        f"- Full transcript: {session.path}\n"
        "  It is large. Do not read it whole. Search it with grep when you need one detail.\n"
        f"- {context_line(session)}",
    ]
    if summary:
        sections += ["## Summary of the earlier work (written at the last compaction)", summary[:40_000]]
    if prompts:
        numbered = (f"{number}. {prompt[:1500]}" for number, prompt in enumerate(prompts[-8:], 1))
        sections += ["## The last requests of the user, oldest first", "\n".join(numbered)]
    if session.last_reply:
        sections += [f"## The last reply of {agent.name}", session.last_reply]
    note = HANDOFF_DIR / f"{session.id}.md"
    write_private(note, "\n\n".join(sections) + "\n")
    return note


def _resume_command(session: Session) -> list[str]:
    return AGENTS[session.agent].resume_command(session.id)


def _check_folder(session: Session) -> None:
    if not os.path.isdir(session.cwd):
        raise LaunchError(f"The folder {session.cwd} does not exist any more. The session cannot start there.")


def _launch(session: Session, command: list[str], in_tab: bool) -> None:
    _check_folder(session)
    if in_tab:
        _open_tab(session.cwd, shlex.join(command))
    else:
        _replace_process(session.cwd, command)


def _replace_process(folder: str, command: list[str]) -> NoReturn:
    print(f"{command[0]} in {folder}", file=sys.stderr, flush=True)
    try:
        os.chdir(folder)
        os.execvp(command[0], command)
    except FileNotFoundError:
        raise LaunchError(f"The command {command[0]} is not on the PATH.") from None
    except OSError as error:
        raise LaunchError(f"{command[0]} cannot start: {error}") from None


def _open_tab(folder: str, line: str) -> None:
    if not os.path.isdir(_GHOSTTY):
        raise LaunchError("New tabs need Ghostty on macOS. Use --here, or Ctrl-Y to copy the command.")
    result = subprocess.run(
        ["osascript", "-e", _GHOSTTY_TAB, folder, line], capture_output=True, text=True, check=False
    )
    if result.returncode != 0:
        raise LaunchError(f"Ghostty did not open a tab: {one_line(result.stderr)[:200]}")
