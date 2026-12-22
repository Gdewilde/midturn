"""Selects the rows that the list and the picker show."""

from __future__ import annotations

from dataclasses import dataclass, field, replace

from midturn.formatting import day_group
from midturn.search import Hit, Index, parse_query
from midturn.session import Session
from midturn.store import filter_sessions

MAX_HITS = 200


@dataclass(frozen=True)
class Filters:
    query: str = ""
    unfinished: bool = False
    automated: bool = False
    big: bool = False


@dataclass
class View:
    """The sessions that match the filters. With an index, the query searches inside the conversations."""

    sessions: list[Session]
    filters: Filters
    index: Index | None = None
    rows: list[Session] = field(init=False)
    hits: dict[str, Hit] = field(init=False, default_factory=dict)

    def __post_init__(self) -> None:
        filters = self.filters
        search = self.index if self.index and parse_query(filters.query) else None
        self.rows = filter_sessions(
            self.sessions,
            [] if self.index else filters.query.split(),
            unfinished=filters.unfinished,
            automated=filters.automated,
            big=filters.big,
        )
        if search:
            found = search.search(filters.query, self.rows)[:MAX_HITS]
            self.rows = [session for session, _ in found]
            self.hits = {session.path: hit for session, hit in found}

    def changed(self, **filters: object) -> View:
        return View(self.sessions, replace(self.filters, **filters), self.index)  # type: ignore[arg-type]

    def heading(self, session: Session, now: float) -> str:
        """The group that a row belongs to."""
        if self.hits:
            return "Best match first"
        return "Largest context first" if self.filters.big else day_group(session.updated, now)
