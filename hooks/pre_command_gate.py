#!/usr/bin/env python3
"""Before-shell-command hook for any coding agent: gates unbounded dbt runs in sampled dbt repos.

Usage: python3 hooks/pre_command_gate.py [--agent antigravity|claude|codex|gemini|cursor]
Without --agent the agent is detected from the payload shape.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

from agent_io import Decision, HookEvent, agent_from_argv, detect_agent, emit, parse_event, read_payload

# `dbt run` and `dbt build` both materialize models and can scan full partitions.
DBT_MATERIALIZE_RE = re.compile(r"(?:^|[;&|(]\s*|\s)dbt\s+(?:run|build)(?:\s|$)")
# Bounded only when use_record_limit is explicitly set to true (JSON, YAML or key=value style).
RECORD_LIMIT_TRUE_RE = re.compile(r"""use_record_limit["']?\s*[:=]\s*["']?true\b""", re.IGNORECASE)

ASK_REASON = (
    "Full BigQuery dbt run/build detected without `use_record_limit: true`. "
    "Confirm before scanning full partitions."
)


def workspace_uses_record_limit(roots: list[str]) -> bool:
    """Return True if any active root has a dbt_project.yml defining use_record_limit."""
    for raw in roots:
        dbt_yml = Path(raw).expanduser() / "dbt_project.yml"
        if dbt_yml.is_file():
            try:
                if "use_record_limit" in dbt_yml.read_text(encoding="utf-8"):
                    return True
            except OSError:
                continue
    return False


def evaluate(event: HookEvent) -> Decision:
    """Decide whether a shell command may run without asking."""
    if event.kind != "pre_shell" or not event.command:
        return Decision()
    if not DBT_MATERIALIZE_RE.search(event.command):
        return Decision()
    if not workspace_uses_record_limit(event.roots):
        return Decision()
    if RECORD_LIMIT_TRUE_RE.search(event.command):
        return Decision()
    return Decision("ask", ASK_REASON)


def main() -> None:
    forced_agent = agent_from_argv(sys.argv[1:])
    payload = read_payload()
    if payload is None:
        emit(forced_agent or "antigravity", "pre_shell", Decision())
        return

    agent = forced_agent or detect_agent(payload)
    emit(agent, "pre_shell", evaluate(parse_event(agent, payload)))


if __name__ == "__main__":
    main()
