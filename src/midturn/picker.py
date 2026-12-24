"""The full-screen picker."""

from __future__ import annotations

import curses
import os
import sqlite3
import sys
import time
from collections.abc import Callable
from contextlib import suppress
from dataclasses import replace
from typing import Any, NamedTuple

from midturn import launch
from midturn.ask import AskError, ask
from midturn.config import Settings, SettingsError
from midturn.formatting import context_advice, context_cell, context_line, progress_line, short_time
from midturn.search import Index, open_index
from midturn.session import ContextLevel, Session, Status
from midturn.text import fit, plural
from midturn.view import View

PREVIEW_HEIGHT = 9
MAX_FOLDER = 22
HELP = "↑↓ move · Enter resume · ^F fresh start · ^G ask Claude · ^T new tab · ^Y copy command · Esc quit"

_COLORS = (curses.COLOR_GREEN, curses.COLOR_RED, curses.COLOR_MAGENTA, curses.COLOR_YELLOW, curses.COLOR_CYAN)
_GREEN, _RED, _MAGENTA, _YELLOW, _CYAN = range(1, 6)


class Choice(NamedTuple):
    """What to do in this tab after the picker closes."""

    session: Session
    fresh: bool


def pick(view: View, settings: Settings, in_tab: bool) -> Choice | None:
    os.environ.setdefault("ESCDELAY", "25")
    return curses.wrapper(lambda screen: Picker(screen, view, settings, in_tab).run())


def _control(letter: str) -> str:
    return chr(ord(letter) - ord("A") + 1)


class Picker:
    def __init__(self, screen: Any, view: View, settings: Settings, in_tab: bool) -> None:
        self.screen = screen
        self.view = view
        self.settings = settings
        self.in_tab = in_tab
        self.index: Index | None = view.index
        self.position = 0
        self.top = 0
        self.message = ""
        self.opened: set[str] = set()
        self.choice: Choice | None = None
        self.running = True
        self.keys = self._key_map()
        self._set_up_terminal()

    def run(self) -> Choice | None:
        while self.running:
            self._draw()
            try:
                key = self.screen.get_wch()
            except curses.error:
                continue
            self.message = ""
            if action := self.keys.get(key):
                action()
            elif isinstance(key, str) and key.isprintable():
                self._filter(query=self.view.filters.query + key)
        return self.choice

    @property
    def selected(self) -> Session | None:
        return self.view.rows[self.position] if self.view.rows else None

    # ------------------------------------------------------------ keys

    def _key_map(self) -> dict[object, Callable[[], None]]:
        bindings: list[tuple[tuple[object, ...], Callable[[], None]]] = [
            ((curses.KEY_UP, _control("P")), lambda: self._move(-1)),
            ((curses.KEY_DOWN, _control("N")), lambda: self._move(1)),
            ((curses.KEY_PPAGE,), lambda: self._move(-self._list_height())),
            ((curses.KEY_NPAGE,), lambda: self._move(self._list_height())),
            ((curses.KEY_HOME,), lambda: self._move(-len(self.view.rows))),
            ((curses.KEY_END,), lambda: self._move(len(self.view.rows))),
            (("\n", "\r", curses.KEY_ENTER), self._enter),
            ((_control("G"),), self._ask),
            ((_control("T"),), lambda: self._launch(True)),
            ((_control("F"),), lambda: self._launch(self.in_tab, fresh=True)),
            ((_control("Y"),), self._copy),
            ((_control("O"),), self._toggle_tab),
            ((_control("S"),), self._toggle_search),
            (("\t",), lambda: self._filter(unfinished=not self.view.filters.unfinished)),
            ((_control("A"),), lambda: self._filter(automated=not self.view.filters.automated)),
            ((_control("X"),), lambda: self._filter(big=not self.view.filters.big)),
            ((curses.KEY_BACKSPACE, "\x7f", "\b"), lambda: self._filter(query=self.view.filters.query[:-1])),
            ((_control("U"),), lambda: self._filter(query="")),
            ((_control("C"),), self._quit),
            (("\x1b",), self._escape),
        ]
        return {key: action for keys, action in bindings for key in keys}

    def _quit(self) -> None:
        self.running = False

    def _escape(self) -> None:
        """Quit on the Esc key. Skip a key sequence that the terminal database does not know."""
        self.screen.nodelay(True)
        try:
            key = self.screen.get_wch()
            while key in ("[", "O", ";") or (isinstance(key, str) and key.isdigit()):
                key = self.screen.get_wch()
        except curses.error:
            self._quit()
        finally:
            self.screen.nodelay(False)

    def _move(self, step: int) -> None:
        self.position = max(0, min(len(self.view.rows) - 1, self.position + step))

    def _filter(self, **filters: object) -> None:
        try:
            self.view = self.view.changed(**filters)
        except sqlite3.Error as error:
            self.message = f"The text search does not work: {error}"
            return
        self.position = self.top = 0

    def _enter(self) -> None:
        if self.selected is None and self.view.answers is None:
            self._ask()
        else:
            self._launch(self.in_tab)

    def _launch(self, in_tab: bool, fresh: bool = False) -> None:
        session = self.selected
        if not session:
            return
        if not in_tab:
            self.choice = Choice(session, fresh)
            self.running = False
            return
        try:
            (launch.start_fresh if fresh else launch.resume)(session, in_tab=True)
        except (launch.LaunchError, OSError) as error:
            self.message = str(error)
            return
        self.opened.add(session.path)
        self.message = f"{'Fresh start' if fresh else 'Opened'} in a new tab: {session.label}"

    def _copy(self) -> None:
        if session := self.selected:
            line = launch.resume_line(session)
            self.message = f"{'Copied' if launch.copy(line) else 'No clipboard tool found. The command'}: {line}"

    def _toggle_tab(self) -> None:
        try:
            self.settings.save_open_in_tab(not self.in_tab)
        except SettingsError as error:
            self.message = str(error)
            return
        except OSError as error:
            self.message = f"The setting is not saved: {error}"
            return
        self.in_tab = self.settings.open_in_tab
        self.message = f"Saved. Enter resumes in {'a new tab' if self.in_tab else 'this tab'}."

    def _open_index(self) -> Index | None:
        if self.index is None:
            try:
                self._show_progress(0)
                self.index = open_index(self._show_progress)
            except Exception as error:  # a broken index must not close the picker
                self.message = f"The text search does not work: {error}"
        return self.index

    def _ask(self) -> None:
        """Let Claude find the session that the query describes."""
        filters = self.view.filters
        if not filters.query.strip():
            self.message = "Describe the session in your own words, then press Ctrl-G."
            return
        index = self._open_index()
        if not index:
            return
        self._show_status("Asking Claude… Esc cancels.")
        self.screen.nodelay(True)
        try:
            candidates = View(self.view.sessions, replace(filters, query="")).rows
            answers = ask(filters.query, candidates, index, self._cancel_pressed)
        except (AskError, OSError, sqlite3.Error) as error:
            self.message = str(error)
            return
        finally:
            self.screen.nodelay(False)
        self.view = View(self.view.sessions, filters, answers=answers)
        self.position = self.top = 0

    def _cancel_pressed(self) -> bool:
        try:
            return self.screen.get_wch() in ("\x1b", _control("C"))
        except curses.error:
            return False

    def _toggle_search(self) -> None:
        if not self._open_index():
            return
        self.view = View(self.view.sessions, self.view.filters, None if self.view.index else self.index)
        self.position = self.top = 0

    def _show_progress(self, percent: int) -> None:
        self._show_status(f"Reading the conversations: {percent}%")

    def _show_status(self, text: str) -> None:
        height, width = self.screen.getmaxyx()
        self._put(height - 1, 1, text.ljust(width - 2), curses.A_BOLD)
        self.screen.refresh()

    # ------------------------------------------------------------ drawing

    def _set_up_terminal(self) -> None:
        with suppress(curses.error):  # some terminals cannot hide the cursor
            curses.curs_set(0)
        self.colors = curses.has_colors()
        if self.colors:
            background = -1
            try:
                curses.use_default_colors()
            except curses.error:
                background = curses.COLOR_BLACK
            for number, color in enumerate(_COLORS, 1):
                curses.init_pair(number, color, background)
        self.screen.keypad(True)
        curses.raw()
        try:  # macOS keeps Ctrl-O and Ctrl-Y for the terminal driver, also in raw mode
            import termios

            mode = termios.tcgetattr(sys.stdin.fileno())
            mode[3] &= ~termios.IEXTEN
            termios.tcsetattr(sys.stdin.fileno(), termios.TCSANOW, mode)
        except (OSError, termios.error):
            pass
        self.status_style = {
            Status.WORKING: self._color(_GREEN) | curses.A_BOLD,
            Status.CUT_OFF: self._color(_RED) | curses.A_BOLD,
            Status.STOPPED: self._color(_MAGENTA),
            Status.ASKS: self._color(_YELLOW) | curses.A_BOLD,
            Status.DONE: curses.A_DIM,
        }
        self.level_style = {
            ContextLevel.NORMAL: curses.A_DIM,
            ContextLevel.LARGE: self._color(_YELLOW),
            ContextLevel.HEAVY: self._color(_RED) | curses.A_BOLD,
        }

    def _color(self, number: int) -> int:
        return curses.color_pair(number) if self.colors else 0

    def _put(self, y: int, x: int, text: str, style: int = 0) -> None:
        height, width = self.screen.getmaxyx()
        if 0 <= y < height and x < width - 1:
            try:
                self.screen.addnstr(y, x, text, width - 1 - x, style)
            except curses.error:
                pass  # the window became smaller during the draw

    def _list_height(self) -> int:
        return max(3, self.screen.getmaxyx()[0] - 3 - PREVIEW_HEIGHT)

    def _draw(self) -> None:
        height, width = self.screen.getmaxyx()
        now = time.time()
        self.screen.erase()
        self._draw_header(width, now)
        self._draw_rows(width, now)
        self._draw_preview(height - PREVIEW_HEIGHT - 1, width, now)
        self._put(height - 1, 1, fit(self.message or HELP, width - 2), curses.A_DIM)
        self.screen.refresh()

    def _draw_header(self, width: int, now: float) -> None:
        filters, rows = self.view.filters, self.view.rows
        self._put(0, 1, "*" if self.view.answers is not None else "≈" if self.view.index else ">", curses.A_BOLD)
        self._put(0, 3, filters.query + "▏", curses.A_BOLD)
        unfinished = sum(session.status(now).unfinished for session in rows)
        flags = " · ".join(
            (
                f"{len(rows)} shown, {unfinished} not finished",
                f"Tab {'not finished' if filters.unfinished else 'all'}",
                f"^S {'in conversations' if self.view.index else 'in titles'}",
                f"^X {'big context' if filters.big else 'any context'}",
                f"^A automated {'on' if filters.automated else 'off'}",
                f"^O {'new tab' if self.in_tab else 'this tab'}",
            )
        )
        self._put(0, max(len(filters.query) + 6, width - len(flags) - 1), flags, curses.A_DIM)

    def _draw_rows(self, width: int, now: float) -> None:
        rows, end = self.view.rows, 1 + self._list_height()
        self.top = self._first_visible(now)
        visible = rows[self.top : self.top + end]
        folder_width = min(MAX_FOLDER, max([len(self.settings.short_path(s.cwd)) for s in visible] + [4]))
        y, group = 1, ""
        for number, session in enumerate(visible, self.top):
            heading = self.view.heading(session, now)
            if heading != group:
                group = heading
                self._put(y, 1, heading, curses.A_BOLD | curses.A_UNDERLINE)
                y += 1
            if y >= end:
                break
            self._draw_row(y, width, session, folder_width, number == self.position, now)
            y += 1

    def _first_visible(self, now: float) -> int:
        """The first row to show, so that the selected row and the headings above it fit in the list."""
        rows, first = self.view.rows, self.position
        if not rows:
            return 0
        group = self.view.heading(rows[first], now)
        lines = 2  # the row and its heading
        while first > self.top:
            heading = self.view.heading(rows[first - 1], now)
            lines += 1 + (heading != group)
            if lines > self._list_height():
                break
            first, group = first - 1, heading
        return first

    def _draw_row(self, y: int, width: int, session: Session, folder_width: int, selected: bool, now: float) -> None:
        highlight = curses.A_REVERSE if selected else 0
        if selected:
            self._put(y, 0, " " * (width - 1), highlight)
        status = session.status(now)
        opened = "↗ " if session.path in self.opened else ""
        x = 1
        for text, column, style in (
            (f"{status.icon} {status.value}", 12, self.status_style[status]),
            (session.agent, 8, curses.A_DIM),
            (short_time(session.updated, now), 11, curses.A_DIM),
            (context_cell(session), 10, self.level_style[session.context_level]),
            (fit(self.settings.short_path(session.cwd), folder_width), folder_width + 2, self._color(_CYAN)),
            (opened + session.label, width, 0 if status is Status.DONE else curses.A_BOLD),
        ):
            self._put(y, x, fit(text, min(column, width - x - 1)), style | highlight)
            x += column

    def _draw_preview(self, y: int, width: int, now: float) -> None:
        self._put(y, 0, "─" * (width - 1), curses.A_DIM)
        session = self.selected
        if not session:
            self._put(y + 1, 1, "No sessions match.", curses.A_DIM)
            if not self.view.index:
                self._put(y + 2, 1, "Ctrl-S searches inside the conversations.", curses.A_DIM)
            if self.view.answers is None and self.view.filters.query.strip():
                hint = "Enter asks Claude to find the session that you describe. It sends session text to Claude."
                self._put(y + 3, 1, hint, curses.A_BOLD)
            return
        status = session.status(now)
        gone = "" if os.path.isdir(session.cwd) else "   (folder gone, cannot resume)"
        moment = time.strftime("%a %d %b %H:%M", time.localtime(session.updated))
        folder = f"{self.settings.short_path(session.cwd)}   {session.branch or '-'}   {session.id}{gone}"
        lines = [
            (session.label, curses.A_BOLD),
            (folder, self._color(_CYAN)),
            (f"{status.icon} {status.value} · last message {moment}", self.status_style[status]),
            *self._preview_body(session, status, width),
        ]
        for number, (text, style) in enumerate(lines[:PREVIEW_HEIGHT], 1):
            self._put(y + number, 1, fit(text, width - 3), style)

    def _preview_body(self, session: Session, status: Status, width: int) -> list[tuple[str, int]]:
        level = self.level_style[session.context_level]
        context = (context_line(session), level)
        if (hit := self.view.hits.get(session.path)) and self.view.index:
            missing = f"   (not found: {', '.join(hit.missing)})" if hit.missing else ""
            count = plural(hit.message_count, "message")
            excerpts = self.view.index.excerpts(self.view.filters.query, hit, max(60, width - 20))
            return [
                (f"{count} with: {', '.join(hit.matched)}{missing}", self._color(_YELLOW)),
                *((f"{time.strftime('%d %b', time.localtime(m.time))} {m.role}: {m.text}", 0) for m in excerpts),
                context,
            ]
        progress = progress_line(session, status)
        why = self.view.why(session)
        return [
            *([(f"match: {why}", self._color(_YELLOW))] if why else []),
            (f"first: {session.first_prompt or '-'}", curses.A_DIM),
            (f"you:   {session.last_prompt or '-'}", 0),
            ("" if progress.startswith("you:") else progress, 0),
            context,
            (context_advice(session, "Ctrl-F"), level),
        ]
