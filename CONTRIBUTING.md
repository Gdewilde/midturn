# Contributing

## Set up

You need [uv](https://docs.astral.sh/uv/).

```sh
uv sync
uv run midturn
```

Run the checks before you open a pull request:

```sh
uv run ruff format
uv run ruff check
uv run mypy
uv run pytest
```

## Code structure

| Module | Task |
|---|---|
| `agents/` | One adapter per agent: finds the files, reads them, builds the commands |
| `session.py` | The session model and the status rules |
| `store.py` | Loads all sessions, with a cache |
| `search.py` | The full-text index and the ranking |
| `ask.py` | Lets Claude select the session that the user describes |
| `parallel.py` | Reads many files with several processes |
| `view.py` | Applies the filters and the search |
| `listing.py`, `picker.py` | The printed output and the full-screen picker |
| `launch.py` | Resume, fresh start and the handoff note |

`midturn` has no runtime dependencies. Please keep it that way.

## Add an agent

1. Write a subclass of `Agent` in `src/midturn/agents/`. `base.py` documents each method.
2. Add it to `AGENTS` in `src/midturn/agents/__init__.py`.
3. Add a status test for each way that a turn can end. `tests/test_agents.py` has examples.

## Test data

Never add a real transcript, not even a part of one. Transcripts can contain secrets and private code. Build the records
in `tests/records.py`.

## Demo

`uv run scripts/demo.py` records `docs/demo.gif` and `docs/social-preview.png` from the real picker with invented
sessions. It needs tmux, rsvg-convert and ffmpeg.

## Release

1. Change the version in `src/midturn/__init__.py` and add it to `CHANGELOG.md`.
2. Push a tag such as `v0.1.0`. The release workflow publishes the package to PyPI.
