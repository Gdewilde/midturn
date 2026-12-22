"""Reads many files with several processes when there is enough work for them."""

from __future__ import annotations

import multiprocessing
import os
from collections.abc import Callable, Iterator, Sequence
from typing import TypeVar

MAX_WORKERS = 8
PARALLEL_BYTES = 200_000_000  # below this, the start of the processes costs more than it saves

Job = TypeVar("Job")
Result = TypeVar("Result")


def read_files(read: Callable[[Job], Result], jobs: Sequence[Job], total_bytes: int) -> Iterator[Result]:
    """Yield read(job) for each job, in any order. Put the largest files first to keep all processes busy.

    `read` must be a function of a module, because it runs in other processes.
    """
    workers = min(MAX_WORKERS, (os.cpu_count() or 1) // 2, len(jobs))  # leave cores for the agents that run now
    if total_bytes <= PARALLEL_BYTES or workers < 2:
        yield from map(read, jobs)
        return
    with multiprocessing.get_context("spawn").Pool(workers) as pool:
        yield from pool.imap_unordered(read, jobs)
