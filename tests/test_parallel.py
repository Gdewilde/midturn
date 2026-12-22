from __future__ import annotations

import os

import pytest

from midturn import parallel


def process_of(number: int) -> tuple[int, int]:
    return number, os.getpid()


@pytest.mark.parametrize(("total_bytes", "in_workers"), [(0, False), (parallel.PARALLEL_BYTES + 1, True)])
def test_every_job_runs_once(monkeypatch, total_bytes, in_workers):
    monkeypatch.setattr(os, "cpu_count", lambda: 4)
    results = list(parallel.read_files(process_of, range(20), total_bytes))
    assert sorted(number for number, _ in results) == list(range(20))
    assert (os.getpid() not in {process for _, process in results}) is in_workers


def test_no_jobs():
    assert list(parallel.read_files(process_of, [], parallel.PARALLEL_BYTES + 1)) == []
