#!/usr/bin/env python3
"""Antigravity PreToolUse hook: gates unbounded dbt run commands in sampled dbt repos."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

DBT_RUN_RE = re.compile(r"(?:^|[;&|]\s*|\s)dbt\s+run(?:\s|$)")


def allow() -> None:
    """Emit an allow decision and exit cleanly."""
    print(json.dumps({"decision": "allow"}))
    sys.exit(0)


def workspace_uses_record_limit(payload: dict) -> bool:
    """Return True if any active root has a dbt_project.yml defining use_record_limit."""
    roots: list[str] = []
    if payload.get("cwd"):
        roots.append(str(payload["cwd"]))
    roots.extend(str(p) for p in (payload.get("workspacePaths") or []) if p)

    for raw in roots:
        dbt_yml = Path(raw).expanduser() / "dbt_project.yml"
        if dbt_yml.is_file():
            try:
                if "use_record_limit" in dbt_yml.read_text(encoding="utf-8"):
                    return True
            except OSError:
                continue
    return False


def main() -> None:
    try:
        payload = json.load(sys.stdin)
    except json.JSONDecodeError:
        allow()

    tool_call = payload.get("toolCall") or {}
    if tool_call.get("name") != "run_command":
        allow()

    cmd = str((tool_call.get("args") or {}).get("CommandLine") or "")
    if not cmd or not DBT_RUN_RE.search(cmd):
        allow()

    if not workspace_uses_record_limit(payload):
        allow()

    if "use_record_limit" in cmd:
        allow()

    print(
        json.dumps(
            {
                "decision": "ask",
                "reason": (
                    "Full BigQuery dbt run detected without `use_record_limit: true`. "
                    "Confirm before scanning full partitions."
                ),
            }
        )
    )


if __name__ == "__main__":
    main()
