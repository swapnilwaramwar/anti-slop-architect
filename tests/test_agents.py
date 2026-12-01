#!/usr/bin/env python3
"""Cross-agent contract tests: same guardrail logic, each agent's own input and output format."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STOP_HOOK = ROOT / "hooks" / "stop_verify.py"
PRE_GATE_HOOK = ROOT / "hooks" / "pre_command_gate.py"
FAILING_GUARDRAIL = "import sys\nprint('Layer violation in marts/model.sql')\nsys.exit(1)\n"
CLEAN_ENV = {k: v for k, v in os.environ.items() if not k.endswith("_PROJECT_DIR")}


def run_raw(script: Path, payload: dict, agent: str | None = None, env: dict | None = None) -> str:
    """Run a hook and return its raw stdout (may be empty)."""
    args = [sys.executable, str(script)] + (["--agent", agent] if agent else [])
    proc = subprocess.run(
        args,
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        timeout=15,
        check=True,
        env=env or CLEAN_ENV,
    )
    return proc.stdout.strip()


def run_json(script: Path, payload: dict, agent: str | None = None, env: dict | None = None) -> dict:
    out = run_raw(script, payload, agent, env)
    return json.loads(out) if out else {}


def make_dirty_repo(tmp: str, guardrail_source: str = FAILING_GUARDRAIL) -> Path:
    """Create a git repo whose uncommitted guardrail script fails."""
    repo = Path(tmp)
    subprocess.run(["git", "init"], cwd=repo, capture_output=True, check=True)
    (repo / "scripts").mkdir()
    (repo / "scripts" / "verify_guardrails.py").write_text(guardrail_source, encoding="utf-8")
    return repo


def make_dbt_repo(tmp: str) -> Path:
    repo = Path(tmp)
    (repo / "dbt_project.yml").write_text("name: demo\nvars:\n  use_record_limit: true\n", encoding="utf-8")
    return repo


def stop_payload(agent: str, repo: Path, continued: bool = False) -> dict:
    """Build an end-of-turn payload in each agent's own shape."""
    if agent == "claude":
        return {"hook_event_name": "Stop", "session_id": "s", "cwd": str(repo), "stop_hook_active": continued}
    if agent == "codex":
        return {"hook_event_name": "Stop", "turn_id": "t", "cwd": str(repo), "stop_hook_active": continued}
    if agent == "gemini":
        return {"hook_event_name": "AfterAgent", "cwd": str(repo), "stop_hook_active": continued, "prompt_response": "done"}
    if agent == "cursor":
        return {
            "hook_event_name": "stop",
            "conversation_id": "c",
            "cursor_version": "2.0",
            "workspace_roots": [str(repo)],
            "status": "completed",
            "loop_count": 2 if continued else 0,
        }
    raise ValueError(agent)


def shell_payload(agent: str, repo: Path, command: str) -> dict:
    """Build a before-shell-command payload in each agent's own shape."""
    if agent == "claude":
        return {"hook_event_name": "PreToolUse", "cwd": str(repo), "tool_name": "Bash", "tool_input": {"command": command}}
    if agent == "codex":
        return {"hook_event_name": "PreToolUse", "turn_id": "t", "cwd": str(repo), "tool_name": "Bash", "tool_input": {"command": command}}
    if agent == "gemini":
        return {"hook_event_name": "BeforeTool", "cwd": str(repo), "tool_name": "run_shell_command", "tool_input": {"command": command}}
    if agent == "cursor":
        return {
            "hook_event_name": "beforeShellExecution",
            "cursor_version": "2.0",
            "workspace_roots": [str(repo)],
            "command": command,
            "cwd": str(repo),
        }
    raise ValueError(agent)


class TestStopGateAcrossAgents(unittest.TestCase):
    def test_failing_guardrail_blocks_in_each_agent_format(self) -> None:
        expected_key = {"claude": "reason", "codex": "reason", "gemini": "reason", "cursor": "followup_message"}
        expected_decision = {"claude": "block", "codex": "block", "gemini": "deny", "cursor": None}
        for agent in ("claude", "codex", "gemini", "cursor"):
            for forced in (agent, None):  # explicit --agent and auto-detect must agree
                with self.subTest(agent=agent, forced=forced), tempfile.TemporaryDirectory() as tmp:
                    repo = make_dirty_repo(tmp)
                    res = run_json(STOP_HOOK, stop_payload(agent, repo), forced)
                    self.assertIn("Layer violation in marts/model.sql", res[expected_key[agent]])
                    if expected_decision[agent]:
                        self.assertEqual(res["decision"], expected_decision[agent])

    def test_loop_guard_lets_agent_stop(self) -> None:
        for agent in ("claude", "codex", "gemini", "cursor"):
            with self.subTest(agent=agent), tempfile.TemporaryDirectory() as tmp:
                repo = make_dirty_repo(tmp)
                self.assertEqual(run_json(STOP_HOOK, stop_payload(agent, repo, continued=True), agent), {})

    def test_cursor_aborted_turn_is_not_blocked(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            payload = stop_payload("cursor", make_dirty_repo(tmp)) | {"status": "aborted"}
            self.assertEqual(run_json(STOP_HOOK, payload, "cursor"), {})

    def test_passing_guardrail_prints_no_opinion_for_claude(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = make_dirty_repo(tmp, "print('ok')\n")
            self.assertEqual(run_raw(STOP_HOOK, stop_payload("claude", repo), "claude"), "")

    def test_missing_git_still_runs_guardrail(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = make_dirty_repo(tmp)
            no_git_env = CLEAN_ENV | {"PATH": ""}
            res = run_json(STOP_HOOK, stop_payload("claude", repo), "claude", env=no_git_env)
            self.assertEqual(res["decision"], "block")


class TestDbtGateAcrossAgents(unittest.TestCase):
    def test_unbounded_run_asks_or_denies_per_agent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = make_dbt_repo(tmp)
            claude = run_json(PRE_GATE_HOOK, shell_payload("claude", repo, "dbt run"), "claude")
            self.assertEqual(claude["hookSpecificOutput"]["permissionDecision"], "ask")
            codex = run_json(PRE_GATE_HOOK, shell_payload("codex", repo, "dbt run"), "codex")
            self.assertEqual(codex["hookSpecificOutput"]["permissionDecision"], "deny")
            gemini = run_json(PRE_GATE_HOOK, shell_payload("gemini", repo, "dbt run"), "gemini")
            self.assertEqual(gemini["decision"], "deny")
            cursor = run_json(PRE_GATE_HOOK, shell_payload("cursor", repo, "dbt run"), "cursor")
            self.assertEqual(cursor["permission"], "ask")

    def test_bounded_run_is_allowed_per_agent(self) -> None:
        cmd = "dbt run --vars '{\"use_record_limit\": true}'"
        with tempfile.TemporaryDirectory() as tmp:
            repo = make_dbt_repo(tmp)
            self.assertEqual(run_raw(PRE_GATE_HOOK, shell_payload("claude", repo, cmd), "claude"), "")
            self.assertEqual(run_raw(PRE_GATE_HOOK, shell_payload("codex", repo, cmd), "codex"), "")
            self.assertEqual(run_json(PRE_GATE_HOOK, shell_payload("gemini", repo, cmd), "gemini"), {})
            self.assertEqual(run_raw(PRE_GATE_HOOK, shell_payload("cursor", repo, cmd), "cursor"), "{}")

    def test_cursor_non_dbt_command_has_no_opinion(self) -> None:
        # An explicit {"permission": "allow"} would pre-approve the command past the user's Cursor rules.
        with tempfile.TemporaryDirectory() as tmp:
            out = run_raw(PRE_GATE_HOOK, shell_payload("cursor", Path(tmp), "ls -la"), "cursor")
            self.assertEqual(out, "{}")

    def test_record_limit_false_is_not_bounded(self) -> None:
        cmd = "dbt run --vars '{\"use_record_limit\": false}'"
        with tempfile.TemporaryDirectory() as tmp:
            res = run_json(PRE_GATE_HOOK, shell_payload("claude", make_dbt_repo(tmp), cmd), "claude")
            self.assertEqual(res["hookSpecificOutput"]["permissionDecision"], "ask")

    def test_dbt_build_is_gated(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            res = run_json(PRE_GATE_HOOK, shell_payload("cursor", make_dbt_repo(tmp), "cd x && dbt build -s m"), "cursor")
            self.assertEqual(res["permission"], "ask")

    def test_invoke_dbt_ssl_wrapper_is_gated_across_agents(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = make_dbt_repo(tmp)
            cmd = r"powershell -NoProfile -File .\invoke_dbt_ssl.ps1 build --select my_model"
            claude = run_json(PRE_GATE_HOOK, shell_payload("claude", repo, cmd), "claude")
            self.assertEqual(claude["hookSpecificOutput"]["permissionDecision"], "ask")
            cursor = run_json(PRE_GATE_HOOK, shell_payload("cursor", repo, cmd), "cursor")
            self.assertEqual(cursor["permission"], "ask")

    def test_unknown_agent_warns_and_allows(self) -> None:
        """Truly unknown payloads warn to stderr but do not block (hook cannot speak the caller's reply format)."""
        payload = {"session_id": "s", "cwd": "/tmp", "custom_field": 1}
        proc = subprocess.run(
            [sys.executable, str(STOP_HOOK)],
            input=json.dumps(payload),
            capture_output=True,
            text=True,
            timeout=15,
            check=True,
        )
        self.assertEqual(proc.stdout.strip(), "")
        self.assertIn("unrecognised agent payload", proc.stderr)

    def test_claude_detected_by_own_fields_not_fallback(self) -> None:
        """Claude payloads match on hook_event_name, not on the catch-all fallback."""
        sys.path.insert(0, str(ROOT / "hooks"))
        try:
            from agent_io import detect_agent
        finally:
            sys.path.pop(0)

        self.assertEqual(detect_agent({"hook_event_name": "Stop", "cwd": "/tmp"}), "claude")
        self.assertEqual(detect_agent({"hook_event_name": "PreToolUse", "cwd": "/tmp"}), "claude")
        self.assertEqual(detect_agent({"hook_event_name": "SubagentStop", "cwd": "/tmp"}), "claude")
        # Unknown payload still returns None
        self.assertIsNone(detect_agent({"session_id": "s", "cwd": "/tmp"}))

    def test_non_shell_tool_is_ignored(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            payload = {"hook_event_name": "PreToolUse", "cwd": str(make_dbt_repo(tmp)), "tool_name": "Write", "tool_input": {"command": "dbt run"}}
            self.assertEqual(run_raw(PRE_GATE_HOOK, payload, "claude"), "")


if __name__ == "__main__":
    unittest.main()
