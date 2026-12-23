"""Full-text search inside the conversations, with an SQLite FTS5 index that grows with the session files."""

from __future__ import annotations

import math
import os
import re
import sqlite3
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field
from typing import NamedTuple

from midturn.agents import AGENTS
from midturn.agents.base import SUMMARY, Message
from midturn.config import CACHE_DIR
from midturn.parallel import PARALLEL_BYTES, read_files
from midturn.session import Session
from midturn.text import one_line

INDEX_FILE = CACHE_DIR / "index.db"
INDEX_VERSION = 2

_SCHEMA = f"""
BEGIN IMMEDIATE;
DROP TABLE IF EXISTS fts;
DROP TABLE IF EXISTS messages;
DROP TABLE IF EXISTS files;
CREATE TABLE files (id INTEGER PRIMARY KEY, path TEXT UNIQUE, position INTEGER);
CREATE TABLE messages (id INTEGER PRIMARY KEY, file INTEGER, time INTEGER, role TEXT, length INTEGER, text TEXT);
CREATE INDEX messages_file ON messages (file);
CREATE VIRTUAL TABLE fts USING fts5 (
    text, content='messages', content_rowid='id', tokenize='porter unicode61 remove_diacritics 2'
);
PRAGMA user_version = {INDEX_VERSION};
COMMIT;
"""
_STOP_WORDS = frozenset(
    [
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "did",
        "do",
        "for",
        "from",
        "had",
        "have",
        "how",
        "i",
        "in",
        "into",
        "is",
        "it",
        "its",
        "me",
        "my",
        "of",
        "on",
        "or",
        "our",
        "that",
        "the",
        "their",
        "them",
        "then",
        "there",
        "this",
        "to",
        "was",
        "we",
        "were",
        "what",
        "when",
        "where",
        "which",
        "who",
        "with",
        "you",
        "your",
        "find",
        "back",
        "worked",
    ]
)
# Words that people swap when they remember a session.
_SYNONYMS = (
    ("bill", "invoice", "receipt"),
    ("person", "user", "colleague"),
    ("bug", "error", "issue"),
    ("mail", "email"),
    ("pr", "pull request"),
    ("db", "database"),
    ("repo", "repository"),
)

Progress = Callable[[int], None]


class Term(NamedTuple):
    text: str
    alternatives: list[str]


class Job(NamedTuple):
    agent: str
    path: str
    start: int
    size: int


class Batch(NamedTuple):
    job: Job
    end: int
    messages: list[Message]


@dataclass
class Hit:
    """Why a session matches: the terms, and the best messages."""

    score: float
    message_count: int
    message_ids: list[int]
    matched: list[str]
    missing: list[str]


@dataclass
class _Tally:
    terms: set[int] = field(default_factory=set)
    scores: list[tuple[float, int]] = field(default_factory=list)


def open_index(progress: Progress | None = None) -> Index:
    """The index with all new messages. A damaged index file is built again."""
    try:
        return _updated_index(progress)
    except sqlite3.OperationalError:
        raise  # for example a full disk or a locked file: the index itself is good
    except sqlite3.DatabaseError:
        for suffix in ("", "-journal", "-wal", "-shm"):
            with suppress(FileNotFoundError):
                os.remove(f"{INDEX_FILE}{suffix}")
        return _updated_index(progress)


def _updated_index(progress: Progress | None) -> Index:
    index = Index()
    index.update(progress)
    return index


class Index:
    def __init__(self) -> None:
        INDEX_FILE.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        # Create the file first: SQLite would make it readable for other users.
        os.close(os.open(INDEX_FILE, os.O_CREAT | os.O_RDWR, 0o600))
        self._db = sqlite3.connect(INDEX_FILE, timeout=60, isolation_level=None)
        if self._db.execute("PRAGMA user_version").fetchone()[0] != INDEX_VERSION:
            self._db.executescript(_SCHEMA)

    # ------------------------------------------------------------ update

    def update(self, progress: Progress | None = None) -> None:
        """Add the new messages. Session files only grow, so each read starts where the last one stopped."""
        known = dict(self._db.execute("SELECT path, position FROM files"))
        jobs, seen = [], set()
        for agent in AGENTS.values():
            for path in agent.files():
                try:
                    size = os.path.getsize(path)
                except OSError:
                    continue
                seen.add(path)
                position = known.get(path, 0)
                if size != position:
                    start = position if size > position else 0
                    jobs.append(Job(agent.key, path, start, size - start))
        for path in known.keys() - seen:
            with self._transaction():
                self._forget(path)
        jobs.sort(key=lambda job: job.size, reverse=True)
        self._run(jobs, progress)

    def _run(self, jobs: list[Job], progress: Progress | None) -> None:
        total, done = sum(job.size for job in jobs), 0
        for batch in read_files(read_batch, jobs, total):
            with self._transaction():
                self._store(batch)
            done += batch.job.size
            if progress and total > PARALLEL_BYTES:
                progress(100 * done // total)

    @contextmanager
    def _transaction(self) -> Iterator[None]:
        self._db.execute("BEGIN IMMEDIATE")
        try:
            yield
        except BaseException:
            self._db.execute("ROLLBACK")
            raise
        self._db.execute("COMMIT")

    def _store(self, batch: Batch) -> None:
        path, start = batch.job.path, batch.job.start
        row = self._db.execute("SELECT id, position FROM files WHERE path = ?", (path,)).fetchone()
        if row and start == 0 and row[1]:
            self._forget(path)  # a shorter file replaced the old one
            row = None
        # Another midturn can update the index at the same time. Add only what continues the stored position.
        if (row[1] if row else 0) != start or batch.end <= start:
            return
        if row:
            file_id = row[0]
            self._db.execute("UPDATE files SET position = ? WHERE id = ?", (batch.end, file_id))
        else:
            file_id = self._db.execute("INSERT INTO files (path, position) VALUES (?, ?)", (path, batch.end)).lastrowid
        for message in batch.messages:
            text = message.text.encode("utf-8", "replace").decode()  # SQLite refuses lone surrogates
            message_id = self._db.execute(
                "INSERT INTO messages (file, time, role, length, text) VALUES (?, ?, ?, ?, ?)",
                (file_id, message.time, message.role, len(text), text),
            ).lastrowid
            self._db.execute("INSERT INTO fts (rowid, text) VALUES (?, ?)", (message_id, text))

    def _forget(self, path: str) -> None:
        row = self._db.execute("SELECT id FROM files WHERE path = ?", (path,)).fetchone()
        if row:
            self._db.execute(
                "INSERT INTO fts (fts, rowid, text) SELECT 'delete', id, text FROM messages WHERE file = ?", row
            )
            self._db.execute("DELETE FROM messages WHERE file = ?", row)
            self._db.execute("DELETE FROM files WHERE id = ?", row)

    # ------------------------------------------------------------ search

    def search(self, query: str, sessions: list[Session]) -> list[tuple[Session, Hit]]:
        """The sessions that talk about the query, best match first.

        Not every word must match, because people remember a session in other words than it used. A rare word counts
        more than a common one. Words in one message count more than words spread over the session.
        """
        terms = parse_query(query)
        by_path = {session.path: session for session in sessions}
        files = {
            file_id: by_path[path]
            for file_id, path in self._db.execute("SELECT id, path FROM files")
            if path in by_path
        }
        messages: dict[int, tuple[int, str, int, set[int]]] = {}
        files_with: dict[int, set[int]] = {}
        for number, term in enumerate(terms):
            for message_id, file_id, role, length in self._db.execute(
                "SELECT m.id, m.file, m.role, m.length FROM fts JOIN messages m ON m.id = fts.rowid WHERE fts MATCH ?",
                (_match_expression(term, half_typed=number == len(terms) - 1 and not query.endswith((" ", '"'))),),
            ):
                if file_id in files:
                    messages.setdefault(message_id, (file_id, role, length, set()))[3].add(number)
                    files_with.setdefault(number, set()).add(file_id)
        rarity = {number: math.log(1 + len(files) / len(found)) for number, found in files_with.items()}

        tallies: dict[int, _Tally] = {}
        for message_id, (file_id, role, length, matched) in messages.items():
            score = sum(rarity[number] for number in matched) / (1 + 0.15 * math.log(1 + length / 500))
            if role == SUMMARY:
                score *= 0.8  # a summary touches every topic of its session
            tally = tallies.setdefault(file_id, _Tally())
            tally.terms |= matched
            tally.scores.append((score, message_id))

        results = []
        for file_id, tally in tallies.items():
            best = sorted(tally.scores, reverse=True)[:6]
            score = 0.5 * sum(rarity[n] for n in tally.terms) + 2 * best[0][0] + 0.2 * math.log(len(tally.scores))
            hit = Hit(
                score=round(score, 2),
                message_count=len(tally.scores),
                message_ids=[message_id for _, message_id in best],
                matched=[term.text for number, term in enumerate(terms) if number in tally.terms],
                missing=[term.text for number, term in enumerate(terms) if number not in tally.terms],
            )
            results.append((files[file_id], hit))
        results.sort(key=lambda result: result[1].score, reverse=True)
        return results

    def excerpts(self, query: str, hit: Hit, width: int = 160) -> list[Message]:
        """The best messages of a hit, each cut to the part with the most query words."""
        patterns = [_excerpt_pattern(term) for term in parse_query(query)]
        found: list[Message] = []
        for message_id in hit.message_ids:
            row = self._db.execute("SELECT time, role, text FROM messages WHERE id = ?", (message_id,)).fetchone()
            if not row:
                continue
            excerpt = _densest_part(one_line(row[2]), patterns, width)
            if excerpt not in [message.text for message in found]:  # a session can hold the same text twice
                found.append(Message(row[0], row[1], excerpt))
        return found[:3]


def read_batch(job: Job) -> Batch:
    """Read the new messages of one file. This runs in a worker process."""
    agent, end = AGENTS[job.agent], job.start
    messages: list[Message] = []
    try:
        with open(job.path, "rb") as file:
            file.seek(job.start)
            for line in file:
                if not line.endswith(b"\n"):
                    break  # the agent still writes this line
                end += len(line)
                messages += agent.messages(line)
    except OSError:
        return Batch(job, job.start, [])
    return Batch(job, end, messages)


def parse_query(query: str) -> list[Term]:
    """Split a query into terms. Quotes keep words together."""
    terms: list[Term] = []
    for phrase, word in re.findall(r'"([^"]+)"?|([^\s"]+)', query.lower()):
        words = re.findall(r"\w+", phrase or word)
        text = " ".join(words)
        if not words or (word and text in _STOP_WORDS) or any(text == term.text for term in terms):
            continue
        singular = text[:-1] if text.endswith("s") else text
        alternatives = [text]
        for group in _SYNONYMS if word else ():
            if text in group or singular in group:
                alternatives += [other for other in group if other not in (text, singular)]
        terms.append(Term(text, alternatives))
    return terms


def _match_expression(term: Term, half_typed: bool) -> str:
    options = [f'"{text}"' for text in term.alternatives]
    if half_typed and len(term.text) > 2:
        options.append(f'"{term.text}"*')
    return " OR ".join(options)


def _excerpt_pattern(term: Term) -> re.Pattern[str]:
    stems = [re.sub(r"(ing|ed|es|s)$", "", text) if len(text) > 4 else text for text in term.alternatives]
    return re.compile("|".join(r"\b" + r"\W+".join(map(re.escape, stem.split())) for stem in stems), re.IGNORECASE)


def _densest_part(text: str, patterns: list[re.Pattern[str]], width: int) -> str:
    spots = sorted((match.start(), number) for number, p in enumerate(patterns) for match in p.finditer(text))
    start, most = 0, 0
    for index, (position, _) in enumerate(spots):
        near = set()
        for other, number in spots[index:]:
            if other > position + width - 30:
                break
            near.add(number)
        if len(near) > most:
            start, most = max(0, position - 20), len(near)
    return ("…" if start else "") + text[start : start + width]
