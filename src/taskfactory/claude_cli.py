"""Shared, isolated invocation of the local `claude` CLI.

Isolation: no user/project/local setting sources (so no personal CLAUDE.md, memory, hooks,
plugins or MCP servers reach the model). Only the auth/routing keys (`apiKeyHelper`, `env`)
are passed, built in memory at call time from the user's settings; nothing is written to disk.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

USER_SETTINGS = Path.home() / ".claude" / "settings.json"


@lru_cache(maxsize=1)
def _auth_settings() -> str:
    try:
        d = json.loads(USER_SETTINGS.read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return "{}"  # fall back to whatever auth the CLI finds on its own
    return json.dumps({k: d[k] for k in ("apiKeyHelper", "env") if k in d})


def base_cmd(model: str) -> list[str]:
    return [
        "claude", "-p", "--output-format", "json", "--no-session-persistence",
        "--strict-mcp-config", "--disable-slash-commands",
        "--setting-sources", "", "--settings", _auth_settings(),
        "--model", model,
    ]
