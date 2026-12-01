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

    def test_monorepo_dirty_subproject_runs_and_skips_clean_sibling(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            init_git_repo(repo)

            prod = repo / "PRODUCTION"
            (prod / "scripts").mkdir(parents=True)
            (prod / "scripts" / "verify_guardrails.py").write_text(
                "import sys\nprint('PROD SHOULD NOT RUN WHEN CLEAN')\nsys.exit(1)\n",
                encoding="utf-8",
            )
            subprocess.run(["git", "add", "."], cwd=repo, capture_output=True, check=True)
            subprocess.run(["git", "commit", "-m", "add clean prod"], cwd=repo, capture_output=True, check=True)

            sandbox = repo / "SANDBOX_RSA_ASSESSMENT"
            (sandbox / "scripts").mkdir(parents=True)
            (sandbox / "scripts" / "verify_guardrails.py").write_text(
                "import sys\nprint('Sandbox guardrail violation')\nsys.exit(1)\n",
                encoding="utf-8",
            )

            res = run_hook(STOP_HOOK, {"terminationReason": "NO_TOOL_CALL", "executionNum": 0, "cwd": str(repo)})
            self.assertEqual(res["decision"], "continue")
            self.assertIn("Sandbox guardrail violation", res["reason"])
            self.assertNotIn("PROD SHOULD NOT RUN WHEN CLEAN", res["reason"])

    def test_monorepo_multiple_dirty_subprojects_aggregates_failures(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            init_git_repo(repo)

            for name, msg in (("PRODUCTION", "Prod violation"), ("SANDBOX_RSA_ASSESSMENT", "Sandbox violation")):
                sub = repo / name
                (sub / "scripts").mkdir(parents=True)
                (sub / "scripts" / "verify_guardrails.py").write_text(
                    f"import sys\nprint('{msg}')\nsys.exit(1)\n",
                    encoding="utf-8",
                )

            res = run_hook(STOP_HOOK, {"terminationReason": "NO_TOOL_CALL", "executionNum": 0, "cwd": str(repo)})
            self.assertEqual(res["decision"], "continue")
            self.assertIn("Prod violation", res["reason"])
            self.assertIn("Sandbox violation", res["reason"])

    def test_root_dispatcher_takes_precedence_over_subprojects(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            init_git_repo(repo)
            (repo / "scripts").mkdir()
            (repo / "scripts" / "verify_guardrails.py").write_text("print('root ok')\n", encoding="utf-8")

            sub = repo / "SANDBOX_RSA_ASSESSMENT"
            (sub / "scripts").mkdir(parents=True)
            (sub / "scripts" / "verify_guardrails.py").write_text(
                "import sys\nprint('child should be delegated to root')\nsys.exit(1)\n",
                encoding="utf-8",
            )

            res = run_hook(
                STOP_HOOK,
                {
                    "terminationReason": "NO_TOOL_CALL",
                    "executionNum": 0,
                    "cwd": str(sub),
                    "workspacePaths": [str(repo)],
                },
            )
            self.assertEqual(res, {"decision": "allow"})

    def test_deeply_nested_cwd_finds_repo_root_guardrail(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            init_git_repo(repo)
            (repo / "scripts").mkdir()
            (repo / "scripts" / "verify_guardrails.py").write_text(
                "import sys\nprint('root guardrail failed')\nsys.exit(1)\n", encoding="utf-8"
            )
            nested = repo / "backend" / "app"
            nested.mkdir(parents=True)

            res = run_hook(STOP_HOOK, {"terminationReason": "NO_TOOL_CALL", "executionNum": 0, "cwd": str(nested)})
            self.assertEqual(res["decision"], "continue")
            self.assertIn("root guardrail failed", res["reason"])

    def test_walk_up_stops_at_git_root(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            outside = Path(tmp)
            (outside / "scripts").mkdir()
            (outside / "scripts" / "verify_guardrails.py").write_text(
                "import sys\nprint('outside script must not run')\nsys.exit(1)\n", encoding="utf-8"
            )
            repo = outside / "repo"
            nested = repo / "backend" / "app"
            nested.mkdir(parents=True)
            init_git_repo(repo)

            res = run_hook(STOP_HOOK, {"terminationReason": "NO_TOOL_CALL", "executionNum": 0, "cwd": str(nested)})
            self.assertEqual(res, {"decision": "allow"})


class TestPersonalPathCheck(unittest.TestCase):
    def test_detects_unix_and_windows_home_paths(self) -> None:
        sys.path.insert(0, str(ROOT / "scripts"))
        try:
            from verify_guardrails import PERSONAL_PATH_RE
        finally:
            sys.path.pop(0)
        backslash = "\\"
        # Built from parts so this test file does not trip the repository's own path check.
        windows_path = "C:" + backslash + "Users" + backslash + "bob" + backslash + "x.py"
        escaped_windows_path = windows_path.replace(backslash, backslash * 2)
        self.assertTrue(PERSONAL_PATH_RE.search(windows_path))
        self.assertTrue(PERSONAL_PATH_RE.search(escaped_windows_path))
        self.assertTrue(PERSONAL_PATH_RE.search("/" + "Users/bob/x.py"))
        self.assertFalse(PERSONAL_PATH_RE.search("C:" + backslash + "Program Files" + backslash + "x"))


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

    def test_invoke_dbt_ssl_wrapper_asks_when_unbounded(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            (repo / "dbt_project.yml").write_text("name: demo\nvars:\n  use_record_limit: true\n", encoding="utf-8")
            for cmd in (
                r".\invoke_dbt_ssl.ps1 build --select my_model",
                r"powershell -NoProfile -File scripts\invoke_dbt_ssl.ps1 run",
                "dbt.exe --no-use-colors build",
            ):
                with self.subTest(cmd=cmd):
                    res = run_hook(
                        PRE_GATE_HOOK,
                        {"toolCall": {"name": "run_command", "args": {"CommandLine": cmd}}, "cwd": str(repo)},
                    )
                    self.assertEqual(res["decision"], "ask")

    def test_invoke_dbt_ssl_wrapper_allows_when_bounded_or_non_materialize(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            (repo / "dbt_project.yml").write_text("name: demo\nvars:\n  use_record_limit: true\n", encoding="utf-8")
            for cmd in (
                r".\invoke_dbt_ssl.ps1 build --vars '{\"use_record_limit\": true}'",
                r".\invoke_dbt_ssl.ps1 test --select tag:build",
                "dbt test --select tag:run",
            ):
                with self.subTest(cmd=cmd):
                    res = run_hook(
                        PRE_GATE_HOOK,
                        {"toolCall": {"name": "run_command", "args": {"CommandLine": cmd}}, "cwd": str(repo)},
                    )
                    self.assertEqual(res, {"decision": "allow"})

    def test_monorepo_subproject_inherits_sibling_record_limit_opt_in(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            init_git_repo(repo)
            prod = repo / "PRODUCTION"
            prod.mkdir()
            (prod / "dbt_project.yml").write_text("name: prod\nvars:\n  use_record_limit: true\n", encoding="utf-8")

            sandbox = repo / "SANDBOX_RSA_ASSESSMENT"
            sandbox.mkdir()
            (sandbox / "dbt_project.yml").write_text("name: sandbox\n", encoding="utf-8")

            # Invoked from monorepo root
            res_root = run_hook(
                PRE_GATE_HOOK,
                {
                    "toolCall": {
                        "name": "run_command",
                        "args": {"CommandLine": r".\SANDBOX_RSA_ASSESSMENT\invoke_dbt_ssl.ps1 build"},
                    },
                    "cwd": str(repo),
                },
            )
            self.assertEqual(res_root["decision"], "ask")

            # Invoked with cwd inside SANDBOX_RSA_ASSESSMENT subproject
            res_sub = run_hook(
                PRE_GATE_HOOK,
                {
                    "toolCall": {
                        "name": "run_command",
                        "args": {"CommandLine": r".\invoke_dbt_ssl.ps1 build"},
                    },
                    "cwd": str(sandbox),
                },
            )
            self.assertEqual(res_sub["decision"], "ask")


if __name__ == "__main__":
    unittest.main()
