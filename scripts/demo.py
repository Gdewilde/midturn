"""Records docs/demo.gif and docs/social-preview.png from the real picker, with invented sessions.

Needs tmux, rsvg-convert and ffmpeg. Run: uv run scripts/demo.py
"""

from __future__ import annotations

import html
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

DOCS = Path(__file__).resolve().parent.parent / "docs"
COLUMNS, ROWS = 132, 27
CELL_WIDTH, CELL_HEIGHT, FONT_SIZE = 8.43, 19, 14
PADDING, TITLE_BAR = 18, 34
BACKGROUND, FOREGROUND, FAINT = "#16181d", "#e4e6eb", "#7d8492"
COLORS = {31: "#ff6b6b", 32: "#5fd38d", 33: "#f2c14e", 34: "#6ea8fe", 35: "#c792ea", 36: "#62c6d9"}
TMUX = ["tmux", "-L", f"midturn-demo-{os.getpid()}", "-f", "/dev/null"]

MINUTE, HOUR, DAY = 60, 3600, 86_400
# agent, age, folder, branch, title, prompt, reply, end, tokens
SESSIONS = [
    ("claude", 20, "storefront", "checkout-v2", "Move the checkout to the new payment API",
     "run the integration tests again", "Running the integration tests.", "open", 142_000),
    ("codex", 11 * MINUTE, "api-gateway", "rate-limits", "Add rate limits per API key",
     "use a sliding window, not fixed buckets", "The limiter works. Should I return 429 or queue the request?",
     "end", 88_000),
    ("claude", 47 * MINUTE, "storefront", "main", "Find the slow query on the orders page",
     "add the index and measure again", "I add the index in a migration first.", "open", 231_000),
    ("codex", 2 * HOUR, "mobile-app", "dark-mode", "Dark mode for the settings screen",
     "stop, use the design tokens", "I change the colors in each component.", "aborted", 61_000),
    ("claude", 3 * HOUR, "docs-site", "main", "Rewrite the quickstart",
     "make it shorter", "The quickstart has 4 steps now.", "end", 39_000),
    ("codex", 26 * HOUR, "api-gateway", "main", "Upgrade to Postgres 18",
     "run the migration on the staging copy", "The migration passes on the staging copy.", "end", 174_000),
    ("claude", 28 * HOUR, "billing", "invoices", "Generate PDF invoices",
     "match the old layout", "Do you want the tax ID in the header or the footer?", "end", 412_000),
    ("claude", 31 * HOUR, "infra", "main", "Rotate the staging certificates",
     "check the expiry dates", "All certificates are valid until March.", "end", 24_000),
    ("codex", 3 * DAY, "mobile-app", "main", "Fix the crash on the login screen",
     "write a regression test", "The test fails without the fix and passes with it.", "end", 97_000),
    ("claude", 4 * DAY, "storefront", "search", "Typo tolerance in the product search",
     "benchmark both options", "Trigram search is fast enough at this rate limit of the replica.", "end", 156_000),
]  # fmt: skip


def write_sessions(home: Path) -> None:
    now = time.time()
    titles = []
    for number, (agent, age, folder, branch, title, prompt, reply, end, tokens) in enumerate(SESSIONS):
        session_id = f"{number + 1:08x}-5e55-4000-8000-{'c0de' * 3}"
        project = home / "code" / folder
        project.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(now - age))
        if agent == "claude":
            path = home / ".claude" / "projects" / folder / f"{session_id}.jsonl"
            common = {"cwd": str(project), "gitBranch": branch, "entrypoint": "cli", "timestamp": stamp}
            content: list[dict[str, str]] = [{"type": "text", "text": reply}]
            if end == "open":
                content.append({"type": "tool_use", "name": "Bash"})
            message = {
                "content": content,
                "stop_reason": "tool_use" if end == "open" else "end_turn",
                "usage": {"input_tokens": tokens},
            }
            records: list[dict[str, object]] = [
                {"type": "custom-title", "customTitle": title},
                {"type": "user", "message": {"content": title}, **common},
                {"type": "user", "message": {"content": prompt}, **common},
                {"type": "assistant", "message": message, **common},
                {"type": "last-prompt", "lastPrompt": prompt},
            ]
        else:
            path = home / ".codex" / "sessions" / f"rollout-demo-{session_id}.jsonl"
            meta = {"cwd": str(project), "source": "cli", "git": {"branch": branch}}
            events: list[dict[str, object]] = [
                {"type": "task_started"},
                {"type": "user_message", "message": title},
                {"type": "user_message", "message": prompt},
                {"type": "agent_message", "message": reply},
                {"type": "token_count", "info": {"last_token_usage": {"input_tokens": tokens}}},
                {"type": "task_complete" if end == "end" else "turn_aborted"},
            ]
            records = [{"timestamp": stamp, "type": "session_meta", "payload": meta}]
            records += [{"timestamp": stamp, "type": "event_msg", "payload": event} for event in events]
            titles.append(json.dumps({"id": session_id, "thread_name": title}))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(json.dumps(r, separators=(",", ":")) + "\n" for r in records))
        os.utime(path, (now - age, now - age))
    (home / ".codex" / "session_index.jsonl").write_text("\n".join(titles) + "\n")


def tmux(*arguments: str) -> str:
    return subprocess.run([*TMUX, *arguments], check=True, capture_output=True, text=True).stdout


def record(home: Path) -> list[tuple[str, float]]:
    """Drive the picker. Return the frames: the screen with its colors, and the seconds to show it."""
    environment = {
        "HOME": str(home),
        "LANG": "en_US.UTF-8",
        "PATH": os.environ["PATH"],
        "PYTHONPATH": str(DOCS.parent / "src"),
        "CLAUDE_CONFIG_DIR": str(home / ".claude"),
        "CODEX_HOME": str(home / ".codex"),
        "XDG_CACHE_HOME": str(home / ".cache"),
        "XDG_CONFIG_HOME": str(home / ".config"),
    }
    command = ["env", "-i", *(f"{key}={value}" for key, value in environment.items()), "TERM=screen-256color"]
    command += [sys.executable, "-m", "midturn"]
    tmux("-u", "new-session", "-d", "-x", str(COLUMNS), "-y", str(ROWS), "-s", "demo", *command)
    frames = []

    def show(seconds: float, *keys: str) -> None:
        if keys:
            tmux("send-keys", "-t", "demo", *keys)
        time.sleep(0.4)
        frames.append((tmux("capture-pane", "-t", "demo", "-e", "-p"), seconds))

    try:
        time.sleep(1.5)
        show(2.5)
        show(0.7, "Down")
        show(1.8, "Down")
        show(2.5, "Tab")
        show(0.8, "Tab")
        show(0.8, "C-s")
        for letter in "rate limi":
            show(0.1, "Space" if letter == " " else letter)
        show(3.5, "t")
    finally:
        tmux("kill-server")
    return frames


def draw_screen(screen: str) -> str:
    """The text of a screen as SVG elements. Each run of one style is one element on the character grid."""
    elements = []
    for row, line in enumerate(screen.rstrip("\n").split("\n")):
        column, style = 0, {"color": FOREGROUND, "bold": False, "dim": False, "line": False, "reverse": False}
        for part in re.split(r"(\x1b\[[\d;]*m|\x0e|\x0f)", line):
            if part.startswith("\x1b["):
                for code in map(int, (part[2:-1] or "0").split(";")):
                    if code == 0:
                        style = {"color": FOREGROUND, "bold": False, "dim": False, "line": False, "reverse": False}
                    elif code in COLORS:
                        style["color"] = COLORS[code]
                    elif code == 39:
                        style["color"] = FOREGROUND
                    elif code in (1, 2, 4, 7):
                        style[{1: "bold", 2: "dim", 4: "line", 7: "reverse"}[code]] = True
            elif part and part not in "\x0e\x0f":
                elements.append(_draw_run(part, row, column, style))
                column += len(part)
    return "\n".join(elements)


def _draw_run(text: str, row: int, column: int, style: dict[str, object]) -> str:
    x, y = column * CELL_WIDTH, row * CELL_HEIGHT
    color = FAINT if style["dim"] and style["color"] == FOREGROUND else str(style["color"])
    background = ""
    if style["reverse"]:
        width = len(text) * CELL_WIDTH + 0.5
        background = f'<rect x="{x:.2f}" y="{y}" width="{width:.2f}" height="{CELL_HEIGHT}" fill="#2c3240"/>'
    if not text.strip():
        return background
    lead = len(text) - len(text.lstrip())
    text = text.strip()
    look = ' font-weight="bold"' if style["bold"] else ""
    look += ' text-decoration="underline"' if style["line"] else ""
    return (
        f'{background}<text x="{x + lead * CELL_WIDTH:.2f}" y="{y + 14}" fill="{color}"{look} '
        f'xml:space="preserve">{html.escape(text)}</text>'
    )


def draw_window(screen: str) -> tuple[str, float, float]:
    width = COLUMNS * CELL_WIDTH + 2 * PADDING
    height = ROWS * CELL_HEIGHT + TITLE_BAR + PADDING
    dots = "".join(
        f'<circle cx="{20 + 18 * number}" cy="18" r="5.5" fill="{color}"/>'
        for number, color in enumerate(("#ff5f57", "#febc2e", "#28c840"))
    )
    return (
        f'<rect width="{width:.0f}" height="{height}" rx="10" fill="{BACKGROUND}"/>{dots}'
        f'<g transform="translate({PADDING} {TITLE_BAR})" font-family="Menlo, monospace" font-size="{FONT_SIZE}">'
        f"{draw_screen(screen)}</g>",
        width,
        height,
    )


def to_png(svg: str, path: Path, width: int) -> None:
    subprocess.run(["rsvg-convert", "-w", str(width), "-o", str(path)], input=svg.encode(), check=True)


def write_gif(frames: list[tuple[str, float]], folder: Path) -> None:
    playlist = []
    for number, (screen, seconds) in enumerate(frames):
        window, width, height = draw_window(screen)
        svg = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width:.0f} {height}">{window}</svg>'
        to_png(svg, folder / f"{number:03}.png", 1600)
        playlist.append(f"file '{number:03}.png'\nduration {seconds}")
    playlist.append(f"file '{len(frames) - 1:03}.png'")  # ffmpeg ignores the duration of the last entry
    (folder / "frames.txt").write_text("\n".join(playlist))
    palette = "split[a][b];[a]palettegen=max_colors=160:reserve_transparent=1[p];[b][p]paletteuse=dither=none"
    command = ["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-i", "frames.txt", "-vf", palette]
    subprocess.run([*command, "-fps_mode", "vfr", str(DOCS / "demo.gif")], cwd=folder, check=True)


def write_social_preview(screen: str) -> None:
    window, _, _ = draw_window(screen)
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 640">'
        '<rect width="1280" height="640" fill="#0d0e11"/>'
        f'<g font-family="Menlo, monospace"><text x="70" y="118" font-size="64" font-weight="bold" fill="{FOREGROUND}">'
        f'<tspan fill="{COLORS[31]}">◐</tspan> midturn</text>'
        f'<text x="72" y="172" font-size="24" fill="{FOREGROUND}">Find the Claude Code and Codex sessions that stopped '
        f'halfway.</text></g><g transform="translate(70 220)">{window}</g></svg>'
    )
    to_png(svg, DOCS / "social-preview.png", 1280)


def main() -> None:
    DOCS.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory() as folder:
        home = Path(folder).resolve() / "home"
        write_sessions(home)
        frames = record(home)
        write_gif(frames, Path(folder))
        write_social_preview(frames[0][0])


if __name__ == "__main__":
    main()
