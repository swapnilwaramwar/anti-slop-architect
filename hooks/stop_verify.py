#!/usr/bin/env python3
"""End-of-turn hook for any coding agent: runs repo-local verify_guardrails.py on dirty workspaces.

Usage: python3 hooks/stop_verify.py [--agent antigravity|claude|codex|gemini|cursor]
Without --agent the agent is detected from the payload shape.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from agent_io import Decision, HookEvent, agent_from_argv, detect_agent, emit, parse_event, read_payload

GUARDRAIL_CANDIDATES = (
    Path("scripts/verify_guardrails.py"),
    Path(".agents/verify_guardrails.py"),
)
MAX_CONTINUATIONS = 2
SUBPROCESS_TIMEOUT_SEC = 20


def retry_limit_reached(event: HookEvent) -> bool:
    """Return True when the agent has already been sent back enough times and must be let go."""
    # Agents that only send a yes/no loop flag (Claude Code, Codex, Gemini: event.already_continued)
    # get 1 retry. Antigravity and Cursor report a count and get MAX_CONTINUATIONS retries.
    if event.continuation_count is not None:
        return event.continuation_count >= MAX_CONTINUATIONS
    return event.already_continued


def find_guardrail_target(roots: list[str]) -> tuple[Path, Path] | None:
    """Locate the first workspace root containing a guardrail script."""
    seen: set[Path] = set()
    for raw in roots:
        root = Path(raw).expanduser().resolve()
        if root in seen or not root.is_dir():
            continue
        seen.add(root)
        for rel in GUARDRAIL_CANDIDATES:
            candidate = root / rel
            if candidate.is_file():
                return root, candidate
    return None


def is_git_dirty(repo_root: Path) -> bool:
    """Return True if there may be unverified changes.

    Clean git tree -> False (skip). Modified files, not a git repo, or git unavailable -> True,
    so a missing git binary never silently disables the guardrail.
    """
    try:
        res = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=repo_root,
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired):
        return True

    if res.returncode != 0:
        return True
    return bool(res.stdout.strip())


def evaluate(event: HookEvent) -> Decision:
    """Decide whether the agent may stop."""
    if event.kind != "stop" or not event.turn_finished_normally:
        return Decision()
    if retry_limit_reached(event):
        return Decision()

    target = find_guardrail_target(event.roots)
    if target is None:
        return Decision()

    repo_root, script_path = target
    if not is_git_dirty(repo_root):
        return Decision()

    rel_script = script_path.relative_to(repo_root)
    try:
        proc = subprocess.run(
            [sys.executable, str(script_path)],
            cwd=repo_root,
            capture_output=True,
            text=True,
            timeout=SUBPROCESS_TIMEOUT_SEC,
        )
    except subprocess.TimeoutExpired:
        return Decision(
            "block",
            f"Guardrail script `{rel_script}` timed out after {SUBPROCESS_TIMEOUT_SEC}s. Inspect and fix before finishing.",
        )
    except OSError as exc:
        return Decision("block", f"Failed to execute `{rel_script}`: {exc}")

    if proc.returncode != 0:
        combined = "\n".join(part for part in (proc.stdout, proc.stderr) if part).strip()
        tail = combined[-2000:] if combined else f"Exited with code {proc.returncode}."
        return Decision("block", "Deterministic guardrail check failed. Fix violations before finishing:\n" + tail)

    return Decision()


def main() -> None:
    forced_agent = agent_from_argv(sys.argv[1:])
    payload = read_payload()
    if payload is None:
        emit(forced_agent or "antigravity", "stop", Decision())
        return

    agent = forced_agent or detect_agent(payload)
    event = parse_event(agent, payload)
    emit(agent, "stop", evaluate(event))


if __name__ == "__main__":
    main()
