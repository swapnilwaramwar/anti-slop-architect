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
MAX_CONTINUATIONS = 2
SUBPROCESS_TIMEOUT_SEC = 20


def retry_limit_reached(event: HookEvent) -> bool:
    """Return True when the agent has already been sent back enough times and must be let go."""
    # Agents that only send a yes/no loop flag (Claude Code, Codex, Gemini: event.already_continued)
    # get 1 retry. Antigravity and Cursor report a count and get MAX_CONTINUATIONS retries.
    if event.continuation_count is not None:
        return event.continuation_count >= MAX_CONTINUATIONS
    return event.already_continued


def _direct_guardrail(directory: Path) -> Path | None:
    """Return the guardrail script directly inside `directory`, or None."""
    for rel in GUARDRAIL_CANDIDATES:
        candidate = directory / rel
        if candidate.is_file():
            return candidate
    return None


def _scan_subproject_targets(directory: Path, depth: int = 0) -> list[tuple[Path, Path]]:
    """Discover guardrail scripts in monorepo project subdirectories up to MAX_SUBDIR_DEPTH."""
    if depth >= MAX_SUBDIR_DEPTH:
        return []
    found: list[tuple[Path, Path]] = []
    try:
        children = sorted(directory.iterdir())
    except OSError:
        return []
    for child in children:
        if child.name.startswith(".") or child.name in SKIP_DIRS or not child.is_dir():
            continue
        direct = _direct_guardrail(child)
        if direct is not None:
            found.append((child, direct))
        else:
            found.extend(_scan_subproject_targets(child, depth + 1))
    return found


def _ancestor_guardrail_dirs(start: Path) -> list[Path]:
    """Return ancestors of `start`, up to and including its git root, that hold a guardrail script.

    The walk stops at the first directory containing `.git`, so a script outside the repository is
    never run. When no git root is found above `start`, nothing is returned.
    """
    if (start / ".git").exists():
        return []
    found: list[Path] = []
    for ancestor in start.parents:
        if _direct_guardrail(ancestor) is not None:
            found.append(ancestor)
        if (ancestor / ".git").exists():
            return found
    return []


def find_guardrail_targets(roots: list[str]) -> list[tuple[Path, Path]]:
    """Locate root-level or monorepo subproject guardrail scripts across active workspace roots.

    When an ancestor directory defines its own root `verify_guardrails.py` dispatcher, it takes
    precedence over child subproject scripts beneath it so checks do not execute twice.
    """
    resolved_roots: list[Path] = []
    seen_roots: set[Path] = set()
    for raw in roots:
        try:
            root = Path(raw).expanduser().resolve()
        except OSError:
            continue
        if root not in seen_roots and root.is_dir():
            seen_roots.add(root)
            resolved_roots.append(root)
        # If cwd is nested inside a git repo, include ancestors (up to the git root) that own a guardrail.
        for ancestor in _ancestor_guardrail_dirs(root):
            if ancestor not in seen_roots:
                seen_roots.add(ancestor)
                resolved_roots.append(ancestor)

    direct_roots: dict[Path, Path] = {}
    for root in resolved_roots:
        script = _direct_guardrail(root)
        if script is not None:
            direct_roots[root] = script

    # Drop any direct target whose strict ancestor also defines a root guardrail dispatcher.
    top_direct: dict[Path, Path] = {
        root: script
        for root, script in direct_roots.items()
        if not any(anc != root and root.is_relative_to(anc) for anc in direct_roots)
    }

    targets: list[tuple[Path, Path]] = []
    seen_scripts: set[Path] = set()

    for root in resolved_roots:
        if any(root == anc or root.is_relative_to(anc) for anc in top_direct):
            anc = next(anc for anc in top_direct if root == anc or root.is_relative_to(anc))
            script = top_direct[anc]
            if script not in seen_scripts:
                seen_scripts.add(script)
                targets.append((anc, script))
            continue

        for sub_dir, sub_script in _scan_subproject_targets(root):
            if sub_script not in seen_scripts:
                seen_scripts.add(sub_script)
                targets.append((sub_dir, sub_script))

    return targets


def is_git_dirty(repo_root: Path) -> bool:
    """Return True if there may be unverified changes under `repo_root`.

    Clean git subtree -> False (skip). Modified/untracked files in `repo_root`, not a git repo,
    or git unavailable -> True, so a missing git binary never silently disables the guardrail.
    """
    try:
        res = subprocess.run(
            ["git", "status", "--porcelain", "--", "."],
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

    targets = find_guardrail_targets(event.roots)
    if not targets:
        return Decision()

    multi = len(targets) > 1
    failures: list[str] = []

    for repo_root, script_path in targets:
        if not is_git_dirty(repo_root):
            continue

        rel_script = script_path.relative_to(repo_root)
        prefix = f"[{repo_root.name}] " if multi else ""
        try:
            proc = subprocess.run(
                [sys.executable, str(script_path)],
                cwd=repo_root,
                capture_output=True,
                text=True,
                timeout=SUBPROCESS_TIMEOUT_SEC,
            )
        except subprocess.TimeoutExpired:
            failures.append(
                f"{prefix}Guardrail script `{rel_script}` timed out after {SUBPROCESS_TIMEOUT_SEC}s. "
                "Inspect and fix before finishing."
            )
            continue
        except OSError as exc:
            failures.append(f"{prefix}Failed to execute `{rel_script}`: {exc}")
            continue

        if proc.returncode != 0:
            combined = "\n".join(part for part in (proc.stdout, proc.stderr) if part).strip()
            tail = combined[-2000:] if combined else f"Exited with code {proc.returncode}."
            failures.append(f"[{repo_root.name}]\n{tail}" if multi else tail)

    if failures:
        joined = "\n\n".join(failures)
        return Decision(
            "block",
            "Deterministic guardrail check failed. Fix violations before finishing:\n" + joined[-2000:],
        )

    return Decision()


def main() -> None:
    forced_agent = agent_from_argv(sys.argv[1:])
    payload = read_payload()
    if payload is None:
        emit(forced_agent or "antigravity", "stop", Decision())
        return

    agent = forced_agent or detect_agent(payload)
    if agent is None:
        print("unrecognised agent payload, pass --agent NAME", file=sys.stderr)
        emit("unknown", "stop", Decision())
        return

    event = parse_event(agent, payload)
    emit(agent, "stop", evaluate(event))


if __name__ == "__main__":
    main()
