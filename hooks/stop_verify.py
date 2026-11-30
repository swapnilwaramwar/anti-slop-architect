#!/usr/bin/env python3
"""Antigravity Stop hook: runs repo-local verify_guardrails.py on dirty workspaces."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

GUARDRAIL_CANDIDATES = (
    Path("scripts/verify_guardrails.py"),
    Path(".agents/verify_guardrails.py"),
)
MAX_CONTINUATIONS = 2
SUBPROCESS_TIMEOUT_SEC = 20


def allow() -> None:
    """Emit an allow response and exit cleanly."""
    print(json.dumps({"decision": "allow"}))
    sys.exit(0)


def find_guardrail_target(payload: dict) -> tuple[Path, Path] | None:
    """Locate the first workspace root containing a guardrail script."""
    raw_roots: list[str] = []
    if payload.get("cwd"):
        raw_roots.append(str(payload["cwd"]))
    for ws in payload.get("workspacePaths") or []:
        if ws:
            raw_roots.append(str(ws))

    seen: set[Path] = set()
    for raw in raw_roots:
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
    """Return True if git reports modified/untracked files or if repo is not git-managed."""
    try:
        res = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=repo_root,
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False

    if res.returncode != 0:
        return True
    return bool(res.stdout.strip())


def main() -> None:
    try:
        payload = json.load(sys.stdin)
    except json.JSONDecodeError:
        allow()

    if payload.get("terminationReason") != "NO_TOOL_CALL":
        allow()

    execution_num = int(payload.get("executionNum") or 0)
    if execution_num >= MAX_CONTINUATIONS:
        allow()

    target = find_guardrail_target(payload)
    if target is None:
        allow()

    repo_root, script_path = target
    if not is_git_dirty(repo_root):
        allow()

    try:
        proc = subprocess.run(
            [sys.executable, str(script_path)],
            cwd=repo_root,
            capture_output=True,
            text=True,
            timeout=SUBPROCESS_TIMEOUT_SEC,
        )
    except subprocess.TimeoutExpired:
        print(
            json.dumps(
                {
                    "decision": "continue",
                    "reason": (
                        f"Guardrail script `{script_path.relative_to(repo_root)}` "
                        f"timed out after {SUBPROCESS_TIMEOUT_SEC}s. Inspect and fix before finishing."
                    ),
                }
            )
        )
        return
    except OSError as exc:
        print(
            json.dumps(
                {
                    "decision": "continue",
                    "reason": f"Failed to execute `{script_path}`: {exc}",
                }
            )
        )
        return

    if proc.returncode != 0:
        combined = "\n".join(part for part in (proc.stdout, proc.stderr) if part).strip()
        tail = combined[-2000:] if combined else f"Exited with code {proc.returncode}."
        print(
            json.dumps(
                {
                    "decision": "continue",
                    "reason": (
                        "Deterministic guardrail check failed. Fix violations before finishing:\n"
                        + tail
                    ),
                }
            )
        )
        return

    allow()


if __name__ == "__main__":
    main()
