#!/usr/bin/env python3
"""Unit tests for Anti-Slop Guardrails Antigravity hooks."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STOP_HOOK = ROOT / "hooks" / "stop_verify.py"
PRE_GATE_HOOK = ROOT / "hooks" / "pre_command_gate.py"


def run_hook(script: Path, payload: dict | str) -> dict:
    """Invoke a hook script with JSON on stdin and return its parsed JSON decision."""
    raw_in = payload if isinstance(payload, str) else json.dumps(payload)
    proc = subprocess.run(
        [sys.executable, str(script)],
        input=raw_in,
        capture_output=True,
        text=True,
        timeout=15,
        check=True,
    )
    return json.loads(proc.stdout.strip())


def init_git_repo(repo_dir: Path) -> None:
    """Initialize a clean git repo with an initial commit."""
    subprocess.run(["git", "init"], cwd=repo_dir, capture_output=True, check=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=repo_dir, capture_output=True, check=True)
    subprocess.run(["git", "config", "user.name", "Test User"], cwd=repo_dir, capture_output=True, check=True)
    (repo_dir / "README.md").write_text("# Demo\n", encoding="utf-8")
    subprocess.run(["git", "add", "README.md"], cwd=repo_dir, capture_output=True, check=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=repo_dir, capture_output=True, check=True)


class TestStopVerifyHook(unittest.TestCase):
    def test_invalid_json_allows(self) -> None:
        self.assertEqual(run_hook(STOP_HOOK, "{bad-json"), {"decision": "allow"})

    def test_non_no_tool_call_allows(self) -> None:
        res = run_hook(STOP_HOOK, {"terminationReason": "MAX_TURNS", "cwd": str(ROOT)})
        self.assertEqual(res, {"decision": "allow"})

    def test_max_continuations_allows(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            init_git_repo(repo)
            (repo / "scripts").mkdir()
            (repo / "scripts" / "verify_guardrails.py").write_text("import sys; sys.exit(1)\n", encoding="utf-8")
            res = run_hook(
                STOP_HOOK,
                {"terminationReason": "NO_TOOL_CALL", "executionNum": 2, "cwd": str(repo)},
            )
            self.assertEqual(res, {"decision": "allow"})

    def test_clean_git_repo_skips_guardrail(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            init_git_repo(repo)
            (repo / "scripts").mkdir()
            (repo / "scripts" / "verify_guardrails.py").write_text("import sys; sys.exit(1)\n", encoding="utf-8")
            subprocess.run(["git", "add", "."], cwd=repo, capture_output=True, check=True)
            subprocess.run(["git", "commit", "-m", "add guardrail"], cwd=repo, capture_output=True, check=True)

            res = run_hook(STOP_HOOK, {"terminationReason": "NO_TOOL_CALL", "executionNum": 0, "cwd": str(repo)})
            self.assertEqual(res, {"decision": "allow"})

    def test_dirty_repo_failing_guardrail_requests_continue(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            init_git_repo(repo)
            (repo / "scripts").mkdir()
            (repo / "scripts" / "verify_guardrails.py").write_text(
                "import sys\nprint('Layer violation in marts/model.sql')\nsys.exit(1)\n",
                encoding="utf-8",
            )
            res = run_hook(STOP_HOOK, {"terminationReason": "NO_TOOL_CALL", "executionNum": 0, "cwd": str(repo)})
            self.assertEqual(res["decision"], "continue")
            self.assertIn("Layer violation in marts/model.sql", res["reason"])

    def test_dirty_repo_passing_guardrail_allows(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            init_git_repo(repo)
            (repo / ".agents").mkdir()
            (repo / ".agents" / "verify_guardrails.py").write_text("print('ok')\n", encoding="utf-8")
            res = run_hook(
                STOP_HOOK,
                {"terminationReason": "NO_TOOL_CALL", "executionNum": 0, "workspacePaths": [str(repo)]},
            )
            self.assertEqual(res, {"decision": "allow"})


class TestPreCommandGateHook(unittest.TestCase):
    def test_non_dbt_command_allows(self) -> None:
        res = run_hook(
            PRE_GATE_HOOK,
            {"toolCall": {"name": "run_command", "args": {"CommandLine": "pytest tests/"}}, "cwd": str(ROOT)},
        )
        self.assertEqual(res, {"decision": "allow"})

    def test_unbounded_dbt_run_without_opt_in_allows(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            (repo / "dbt_project.yml").write_text("name: demo\n", encoding="utf-8")
            res = run_hook(
                PRE_GATE_HOOK,
                {"toolCall": {"name": "run_command", "args": {"CommandLine": "dbt run"}}, "cwd": str(repo)},
            )
            self.assertEqual(res, {"decision": "allow"})

    def test_unbounded_dbt_run_with_record_limit_asks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            (repo / "dbt_project.yml").write_text("name: demo\nvars:\n  use_record_limit: true\n", encoding="utf-8")
            res = run_hook(
                PRE_GATE_HOOK,
                {"toolCall": {"name": "run_command", "args": {"CommandLine": "dbt run --select my_model"}}, "cwd": str(repo)},
            )
            self.assertEqual(res["decision"], "ask")
            self.assertIn("use_record_limit", res["reason"])

    def test_bounded_dbt_run_allows(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            (repo / "dbt_project.yml").write_text("name: demo\nvars:\n  use_record_limit: true\n", encoding="utf-8")
            cmd = "dbt run --vars '{\"use_record_limit\": true, \"record_limit\": 100}'"
            res = run_hook(
                PRE_GATE_HOOK,
                {"toolCall": {"name": "run_command", "args": {"CommandLine": cmd}}, "cwd": str(repo)},
            )
            self.assertEqual(res, {"decision": "allow"})


if __name__ == "__main__":
    unittest.main()
