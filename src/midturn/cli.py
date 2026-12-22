"""The command line."""

from __future__ import annotations

import argparse
import sys

from midturn import __version__, launch
from midturn.agents import AGENTS
from midturn.config import Settings
from midturn.listing import print_json, print_list, print_stats
from midturn.search import Index
from midturn.session import Session
from midturn.store import load_sessions
from midturn.view import Filters, View

EPILOG = """\
status:
  ● working    the turn is open and the file changed in the last 2 minutes
  ◐ cut off    the agent stopped in the middle of a turn
  ■ stopped    you interrupted the agent and did not continue
  ? asks you   the agent ended its turn with a question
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
    which.add_argument("-s", "--search", action="store_true", help="search the words inside the conversations")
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
    output.add_argument("--command", type=int, metavar="N", help="print the resume command of number N in the list")

    start = parser.add_argument_group("start, without the picker").add_mutually_exclusive_group()
    start.add_argument("-r", "--resume", type=int, metavar="N", help="resume number N of the list")
    start.add_argument("-f", "--fresh", type=int, metavar="N", help="new session with a handoff note about number N")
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
        return _run(options)
    except launch.LaunchError as error:
        return _fail(str(error))
    except KeyboardInterrupt:
        return 130


def _run(options: argparse.Namespace) -> int:
    settings = Settings.load()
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
    if options.id:
        found = [session for session in sessions if session.id.startswith(options.id)]
        if len(found) != 1:
            return _fail(f"{len(found)} sessions match the ID {options.id}.")
        launch.resume(found[0], in_tab)
        return 0

    index = None
    if options.search:
        index = Index()
        index.update(_print_progress)
    filters = Filters(" ".join(options.words), options.unfinished, options.automated, options.big)
    view = View(sessions, filters, index)

    numbers = (options.command, options.resume, options.fresh)
    prints = options.list or options.json or any(number is not None for number in numbers)
    if not prints and sys.stdin.isatty() and sys.stdout.isatty():
        return _pick(view, settings, in_tab)
    if options.json:
        print_json(view, options.limit)
        return 0
    if not view.rows:
        return _fail("No sessions match.")
    if options.command is not None:
        print(launch.resume_line(_numbered(view, options.command)))
    elif options.resume is not None:
        launch.resume(_numbered(view, options.resume), in_tab)
    elif options.fresh is not None:
        launch.start_fresh(_numbered(view, options.fresh), in_tab)
    else:
        hidden = 0 if options.automated else len(view.changed(automated=True).rows) - len(view.rows)
        print_list(view, settings, options.limit, hidden)
    return 0


def _pick(view: View, settings: Settings, in_tab: bool) -> int:
    from midturn.picker import pick  # curses is not needed for the printed output

    if choice := pick(view, settings, in_tab):
        (launch.start_fresh if choice.fresh else launch.resume)(choice.session, in_tab=False)
    return 0


def _numbered(view: View, number: int) -> Session:
    if not 1 <= number <= len(view.rows):
        raise launch.LaunchError(f"Use a number from 1 to {len(view.rows)}.")
    return view.rows[number - 1]


def _print_progress(percent: int) -> None:
    if sys.stderr.isatty():
        end = "\n" if percent >= 100 else ""
        print(f"\rReading the conversations: {percent}% ", end=end, file=sys.stderr, flush=True)


def _fail(message: str) -> int:
    print(message, file=sys.stderr)
    return 1
