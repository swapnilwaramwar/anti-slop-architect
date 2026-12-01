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

_OTHER_DBT_SUBCMD = (
    r"(?:test|compile|parse|deps|seed|ls|list|show|debug|clean|docs|source|snapshot|run-operation)"
)

# `dbt run` / `dbt build` (including `dbt.exe` and wrapper scripts like `invoke_dbt_ssl.ps1`)
# materialize models and can scan full BigQuery partitions.
DBT_MATERIALIZE_RE = re.compile(
    r"(?:"
    rf"(?:^|[;&|(]\s*|\s)dbt(?:\.exe)?(?:\s+(?!{_OTHER_DBT_SUBCMD}\b)--?\S+(?:\s+(?!{_OTHER_DBT_SUBCMD}\b|(?:run|build)\b)[^-\s;&|)\"']\S*)?)*\s+(?:run|build)(?:\s|[;&|)\"']|$)"
    r"|"
    rf"invoke_dbt[\w.-]*\.(?:ps1|sh|cmd|bat)[\"']?(?:\s+(?!{_OTHER_DBT_SUBCMD}\b)[^\s;&|]+)*?\s+(?:run|build)(?:\s|[;&|)\"']|$)"
    r")",
    re.IGNORECASE,
)

# Bounded only when use_record_limit is explicitly set to true (JSON, escaped PowerShell JSON, YAML, or key=value).
RECORD_LIMIT_TRUE_RE = re.compile(
    r"""use_record_limit(?:\\?["'])?\s*[:=]\s*(?:\\?["'])?\$?true\b""",
    re.IGNORECASE,
)

SKIP_DIRS = {
    ".git",
    ".hg",
    ".svn",
    ".venv",
    "venv",
    "node_modules",
    "__pycache__",
    "target",
    "dbt_packages",
    "dist",
    "build",
    ".agents",
}
MAX_SUBDIR_DEPTH = 2

ASK_REASON = (
    "Full BigQuery dbt run/build detected without `use_record_limit: true`. "
    "Confirm before scanning full partitions."
)


def _iter_candidate_dirs(base: Path, depth: int = 0):
    """Yield `base` and non-hidden project subdirectories up to MAX_SUBDIR_DEPTH."""
    yield base
    if depth >= MAX_SUBDIR_DEPTH:
        return
    try:
        children = sorted(base.iterdir())
    except OSError:
        return
    for child in children:
        if child.name.startswith(".") or child.name in SKIP_DIRS:
            continue
        if child.is_dir():
            yield from _iter_candidate_dirs(child, depth + 1)


def workspace_uses_record_limit(roots: list[str]) -> bool:
    """Return True if any active root, parent git monorepo root, or subproject defines use_record_limit."""
    search_bases: list[Path] = []
    seen_bases: set[Path] = set()

    for raw in roots:
        try:
            root = Path(raw).expanduser().resolve()
        except OSError:
            continue
        if not root.is_dir():
            continue
        for candidate_base in (root, root.parent if (root.parent / ".git").exists() else None):
            if candidate_base is not None and candidate_base not in seen_bases:
                seen_bases.add(candidate_base)
                search_bases.append(candidate_base)

    checked_dirs: set[Path] = set()
    for base in search_bases:
        for directory in _iter_candidate_dirs(base):
            if directory in checked_dirs:
                continue
            checked_dirs.add(directory)
            dbt_yml = directory / "dbt_project.yml"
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
    if agent is None:
        print("unrecognised agent payload, pass --agent NAME", file=sys.stderr)
        emit("unknown", "pre_shell", Decision())
        return

    emit(agent, "pre_shell", evaluate(parse_event(agent, payload)))


if __name__ == "__main__":
    main()
