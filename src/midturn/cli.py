"""The command line."""

from __future__ import annotations

import argparse
import os
import sqlite3
import sys
from dataclasses import replace

from midturn import __version__, launch
from midturn.agents import AGENTS
from midturn.ask import AskError, ask
from midturn.config import Settings, SettingsError
from midturn.listing import print_json, print_list, print_stats
from midturn.search import INDEX_FILE, open_index
from midturn.session import Session
from midturn.store import load_sessions
from midturn.view import Filters, View

ID_LENGTH = 8  # a shorter text is a number in the list

EPILOG = """\
status:
  ● working    the turn is open and the file changed in the last 2 minutes
  ◐ cut off    the agent stopped in the middle of a turn, or at an error or a usage limit
  ■ stopped    you interrupted the agent and did not continue
  ? asks you   the agent ended its turn with a question, or waits in a question tool
  ✓ done       the agent ended its turn
"""


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="midturn",
        description="Find the Claude Code and Codex sessions that stopped halfway, and resume them.",
        epilog=EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("words", nargs="*", help="filter: every word must be in the title, prompts, folder or status")
    parser.add_argument("--version", action="version", version=f"midturn {__version__}")

    which = parser.add_argument_group("which sessions")
    how = which.add_mutually_exclusive_group()
    how.add_argument("-s", "--search", action="store_true", help="search the words inside the conversations")
    how.add_argument(
        "--ask", action="store_true", help="describe the session in your own words (sends session text to Claude)"
    )
    which.add_argument("-u", "--unfinished", action="store_true", help="only sessions that are not finished")
    which.add_argument("--agent", choices=list(AGENTS), help="only sessions of this agent")
    which.add_argument("--big", action="store_true", help="only sessions with a big context, largest first")
    which.add_argument("-a", "--automated", action="store_true", help="also show runs of claude -p and codex exec")

    output = parser.add_argument_group("print, without the picker").add_mutually_exclusive_group()
    output.add_argument("-l", "--list", action="store_true", help="print a list")
    output.add_argument("--json", action="store_true", help="print JSON")
    output.add_argument(
        "--stats", action="store_true", help="show how often sessions grew too large in the last 7 days"
    )
    output.add_argument("--command", metavar="N", help="print the resume command of number N in the list")

    start = parser.add_argument_group("start, without the picker").add_mutually_exclusive_group()
    start.add_argument("-r", "--resume", metavar="N", help="resume number N of the list")
    start.add_argument(
        "-f",
        "--fresh",
        metavar="N",
        help="new session with a handoff note about number N, or about the session with this ID",
    )
    start.add_argument("--id", help="resume the session with this ID (the start of the ID is enough)")

    where = parser.add_argument_group("where to start").add_mutually_exclusive_group()
    where.add_argument("-t", "--tab", action="store_true", help="in a new Ghostty tab (macOS)")
    where.add_argument("--here", action="store_true", help="in this tab")
    where.add_argument("--set-open", choices=["here", "tab"], help="save the default")

    other = parser.add_argument_group("other")
    other.add_argument(
        "-n", "--limit", type=int, default=40, help="number of sessions to print, 0 for all (default 40)"
    )
    other.add_argument("--refresh", action="store_true", help="read every session file again")
    return parser


def main(arguments: list[str] | None = None) -> int:
    options = build_parser().parse_args(arguments)
    try:
        code = _run(options)
        sys.stdout.flush()
        return code
    except (launch.LaunchError, SettingsError, AskError) as error:
        return _fail(str(error))
    except sqlite3.Error as error:
        return _fail(f"The text search does not work: {error}. The index is {INDEX_FILE}.")
    except BrokenPipeError:  # for example: midturn --json | head
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return 0
    except KeyboardInterrupt:
        return 130


def _run(options: argparse.Namespace) -> int:
    settings = Settings.load()
    if settings.error and not options.set_open:
        print(f"midturn uses the default settings. {settings.error}", file=sys.stderr)
    if options.set_open:
        settings.save_open_in_tab(options.set_open == "tab")
        print(f"Saved. Sessions resume in {'a new tab' if settings.open_in_tab else 'this tab'}.")
        return 0
    in_tab = options.tab or (settings.open_in_tab and not options.here)

    sessions = load_sessions(options.refresh)
    if not sessions:
        return _fail("No sessions found in " + " or ".join(agent.root for agent in AGENTS.values()) + ".")
    if options.agent:
        sessions = [session for session in sessions if session.agent == options.agent]
    if options.stats:
        print_stats(sessions, settings)
        return 0
    if options.id is not None:
        launch.resume(_with_id(sessions, options.id), in_tab)
        return 0

    if options.ask and not options.words:
        return _fail('Describe the session, for example: midturn --ask "the session about invoices"')
    index = open_index(_print_progress) if options.search or options.ask else None
    filters = Filters(" ".join(options.words), options.unfinished, options.automated, options.big)
    if options.ask and index:
        candidates = View(sessions, replace(filters, query="")).rows
        if sys.stderr.isatty():
            print("Asking Claude…", file=sys.stderr)
        view = View(sessions, filters, answers=ask(filters.query, candidates, index))
    else:
        view = View(sessions, filters, index)

    numbers = (options.command, options.resume, options.fresh)
    prints = options.list or options.json or any(number is not None for number in numbers)
    if not prints and sys.stdin.isatty() and sys.stdout.isatty():
        return _pick(view, settings, in_tab)
    if options.json:
        print_json(view, options.limit)
        return 0
    if not view.rows and all(number is None or len(number) < ID_LENGTH for number in numbers):
        return _fail("No sessions match.")
    if options.command is not None:
        print(launch.resume_line(_chosen(view, options.command)))
    elif options.resume is not None:
        launch.resume(_chosen(view, options.resume), in_tab)
    elif options.fresh is not None:
        launch.start_fresh(_chosen(view, options.fresh), in_tab)
    else:
        hidden = 0 if options.automated else len(view.changed(automated=True).rows) - len(view.rows)
        print_list(view, settings, options.limit, hidden)
    return 0


def _pick(view: View, settings: Settings, in_tab: bool) -> int:
    import curses  # not needed for the printed output

    from midturn.picker import pick

    try:
        choice = pick(view, settings, in_tab)
    except curses.error as error:
        return _fail(f"The picker does not work in this terminal ({error}). Use midturn -l.")
    if choice:
        (launch.start_fresh if choice.fresh else launch.resume)(choice.session, in_tab=False)
    return 0


def _chosen(view: View, value: str) -> Session:
    """The session with this number in the list, or with this ID."""
    if len(value) >= ID_LENGTH:
        return _with_id(view.sessions, value)
    number = int(value) if value.isdecimal() else 0
    if not 1 <= number <= len(view.rows):
        raise launch.LaunchError(f"Use a number from 1 to {len(view.rows)}.")
    return view.rows[number - 1]


def _with_id(sessions: list[Session], start: str) -> Session:
    found = [session for session in sessions if session.id.startswith(start)]
    if len(found) != 1:
        raise launch.LaunchError(f"{len(found)} sessions match the ID {start}.")
    return found[0]


def _print_progress(percent: int) -> None:
    if sys.stderr.isatty():
        end = "\n" if percent >= 100 else ""
        print(f"\rReading the conversations: {percent}% ", end=end, file=sys.stderr, flush=True)


def _fail(message: str) -> int:
    print(message, file=sys.stderr)
    return 1
