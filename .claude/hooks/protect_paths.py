#!/usr/bin/env python3
"""PreToolUse hook: block Claude's file tools from writing protected paths.

- .env: keys live there and are never read or written by Claude.
- .git/: git's own files.
- data/raw/: append-only; only the fetch scripts write it (append_rows in common.py).

Exit code 2 blocks the tool call and sends the message on stderr back to Claude.
Fetch scripts run through Bash are not affected.
"""

import json
import os
import sys
from pathlib import Path

PROTECTED = [
    (".env", "keys live in .env; Claude never reads or writes it"),
    (".git/", "git's own files"),
    ("data/raw/", "raw data is append-only; only the fetch scripts write it"),
]


def main():
    try:
        data = json.load(sys.stdin)
    except json.JSONDecodeError:
        return 0
    tool_input = data.get("tool_input") or {}
    path = tool_input.get("file_path") or tool_input.get("notebook_path") or ""
    if not path:
        return 0
    root = Path(os.environ.get("CLAUDE_PROJECT_DIR") or data.get("cwd") or ".").resolve()
    p = Path(path)
    p = (p if p.is_absolute() else root / p).resolve()
    try:
        rel = p.relative_to(root).as_posix()
    except ValueError:
        return 0
    for pattern, reason in PROTECTED:
        if pattern.endswith("/"):
            hit = rel == pattern.rstrip("/") or rel.startswith(pattern)
        else:
            hit = rel == pattern
        if hit:
            print(f"Blocked: {rel} is protected ({reason}).", file=sys.stderr)
            return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
