"""Minimal `.env` loader (no extra dependency).

Reads KEY=VALUE lines from <project root>/.env into the process environment at startup:
- blank lines and lines starting with '#' are ignored; an optional leading `export ` is allowed
- surrounding single or double quotes around the value are removed
- variables already set in the shell win over the file (so you can override per command)
"""

from __future__ import annotations

import os
import re
from pathlib import Path

_LINE = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*?)\s*$")


def parse(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for raw in text.splitlines():
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        m = _LINE.match(raw)
        if not m:
            continue
        key, val = m.group(1), m.group(2)
        if len(val) >= 2 and val[0] == val[-1] and val[0] in "\"'":
            val = val[1:-1]
        elif " #" in val:  # inline comment after an unquoted value
            val = val.split(" #", 1)[0].rstrip()
        out[key] = val
    return out


def load_dotenv(path: Path) -> list[str]:
    """Load `path` if it exists; return the names that were set (never their values)."""
    if not path.exists():
        return []
    loaded = []
    for key, val in parse(path.read_text()).items():
        if key not in os.environ and val != "":
            os.environ[key] = val
            loaded.append(key)
    return loaded
