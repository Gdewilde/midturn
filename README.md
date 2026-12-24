# midturn

**Find the Claude Code and Codex sessions that stopped halfway, and resume them.**

[![CI](https://github.com/Gdewilde/midturn/actions/workflows/ci.yml/badge.svg)](https://github.com/Gdewilde/midturn/actions/workflows/ci.yml)
[![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-blue)](pyproject.toml)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)

![The midturn picker shows sessions of both agents with their status, then filters and searches them](docs/demo.gif)

You run coding agents in several repos. A terminal closes, a laptop restarts, or an agent asks a question in a tab you
forgot. `midturn` lists the sessions of every repo and shows which ones still need you. Press Enter to resume one in its
own folder.

## Install

```sh
uv tool install git+https://github.com/Gdewilde/midturn
```

`pipx install git+https://github.com/Gdewilde/midturn` also works. You need Python 3.9 or later on macOS or Linux. There
are no other dependencies.

Then run:

```sh
midturn
```

For a shorter command, add `alias mt=midturn` to your shell settings. On some Linux systems, `mt` is already the command
for tape drives.

## Compared with the built-in commands

`claude --resume` and `codex resume` are enough when you know which session you want. Both open in the current folder or
repo and can widen to all projects (Ctrl-A in Claude Code, `--all` in Codex).

`midturn` is for the moment when you do not know which session needs you:

- It shows how the last turn ended, so a session that was cut off looks different from one that is done.
- It puts Claude Code and Codex in one list.
- It shows the context size, and can start a new session with a handoff note in place of a full one.

`claude agents` also shows which sessions need input, but only for the background sessions of Claude Code. `midturn` reads
the saved files, so it also finds sessions from a terminal that closed last week.

When you press Enter, `midturn` runs the resume command of the agent itself.

## Status

| | Status | Meaning |
|---|---|---|
| ● | working | The turn is open and the file changed in the last 2 minutes |
| ◐ | cut off | The agent stopped in the middle of a turn: a crash, a closed window, a usage limit |
| ■ | stopped | You interrupted the agent and did not continue |
| ? | asks you | The agent ended its turn with a question, or waits in a question tool |
| ✓ | done | The agent ended its turn |

Press Tab in the picker, or run `midturn -u`, to hide the sessions that are done.

## Search inside conversations

You remember what you discussed, but not in which repo. Press Ctrl-S and type the words:

```sh
midturn -s rate limit api key
```

The best match is first, and not every word must match. The search covers your prompts, the replies and the compaction
summaries. The first search reads all your sessions, so it can take some minutes. Later searches read only new messages.

## Ask in your own words

You can also describe the session. Type a sentence and press Ctrl-G, or press Enter when the list is empty:

```sh
midturn --ask "the session where we analyzed all fintech meetings of this year"
```

`midturn` searches the conversations, then Claude Haiku selects the sessions that fit and says why. This takes some
seconds and needs the `claude` command. It uses your own Claude account and sends session text to it: see
[Privacy](#privacy).

## Fresh start

A long session fills its context with old work. The list shows the context size of each session: yellow from 200k tokens,
red from 400k tokens or after 2 compactions.

Press Ctrl-F to start a new session of the same agent in the same folder. It reads a handoff note with:

- the last compaction summary, if the agent stored it as text
- your last 8 requests and the last reply
- the path of the full transcript, to search for details

`midturn --stats` shows how often your sessions grew too large in the last 7 days.

## Keys

| Key | Action |
|---|---|
| Type | Filter by title, prompt, folder, branch, agent or status |
| Enter | Resume the session |
| Tab | Show only sessions that are not finished |
| Ctrl-S | Search inside the conversations |
| Ctrl-G | Ask Claude to find the session that you describe |
| Ctrl-F | Fresh start with a handoff note |
| Ctrl-X | Show only sessions with a big context |
| Ctrl-A | Show automated runs (`claude -p`, `codex exec`) |
| Ctrl-Y | Copy the resume command |
| Ctrl-T | Resume in a new tab (Ghostty on macOS) |
| Ctrl-O | Change where Enter resumes: this tab or a new tab |
| Esc | Quit |

## Scripts

```sh
midturn -l -u                 # print the unfinished sessions
midturn --agent codex -r 1    # resume the newest Codex session
midturn --command 3           # print the resume command of number 3
midturn -f 3f2a91bc           # fresh start of the session whose ID starts with this
midturn --json -u | jq -r '.[] | [.status, .cwd, .title] | @tsv'
```

`midturn --help` shows all options.

## Settings

`~/.config/midturn.json`:

```json
{
 "open": "here",
 "paths": {"~/code/": ""}
}
```

`open` is `here` or `tab`. `paths` shortens folders in the list: with this example, `~/code/api` shows as `api`.
`midturn` also reads `CLAUDE_CONFIG_DIR`, `CODEX_HOME`, `XDG_CACHE_HOME` and `XDG_CONFIG_HOME`.

## Privacy

`midturn` never writes to the session files, and it makes no network requests itself. Only when you ask (Ctrl-G, Enter on
an empty list, or `--ask`), it runs `claude -p`. That sends your request and the folders, titles, prompts and short
excerpts of up to 300 sessions to Claude, Codex sessions included. Claude gets no tools for this.

`midturn` keeps a cache, the search index and the
handoff notes in `~/.cache/midturn`. They contain text from your conversations, and only your user account can read them.
You can delete the folder at any time.

## Limits

- Both agents can change their session format in a new version. If a status looks wrong,
  [open an issue](https://github.com/Gdewilde/midturn/issues/new/choose).
- The status comes from the last events in the file. A command that runs for more than 2 minutes with no output shows as
  cut off.
- Some scheduled Codex runs show as normal sessions, because their files do not say that they are automated.

## Contributing

Support for another agent is one file with a small interface. [CONTRIBUTING.md](CONTRIBUTING.md) explains it.

## License

From the maker of [DevPulse](https://devpulse.sh), the Mac menu bar app for developers.

[MIT](LICENSE). `midturn` is an independent project. It is not affiliated with Anthropic or OpenAI.
