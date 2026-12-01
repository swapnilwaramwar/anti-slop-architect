#!/usr/bin/env python3
"""Agent adapters: translate each coding agent's hook JSON to one neutral event and back.

The guardrail logic in stop_verify.py and pre_command_gate.py only sees `HookEvent` and
returns a `Decision`. This module owns every agent-specific field name and reply format,
so adding a new agent means adding one parse branch and one render branch here.
"""

from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass, field

AGENTS = ("antigravity", "claude", "codex", "gemini", "cursor")

# Environment variables some agents export with the project root.
PROJECT_DIR_ENV_VARS = ("CLAUDE_PROJECT_DIR", "GEMINI_PROJECT_DIR", "CURSOR_PROJECT_DIR")

# Shell tool names per agent (used only to ignore non-shell tool calls).
SHELL_TOOL_NAMES = {"run_command", "Bash", "run_shell_command"}


@dataclass
class HookEvent:
    """Agent-neutral view of a hook payload."""

    agent: str
    kind: str  # "stop" | "pre_shell" | "other"
    roots: list[str] = field(default_factory=list)
    command: str = ""
    # Stop-only fields.
    turn_finished_normally: bool = True  # False when the agent stopped for another reason (abort, error, limit).
    continuation_count: int | None = None  # Exact retry count when the agent reports one.
    already_continued: bool = False  # Boolean loop guard (Claude/Codex/Gemini `stop_hook_active`).


@dataclass
class Decision:
    """Agent-neutral result. action: "allow" | "block" (stop) or "allow" | "ask" (pre_shell)."""

    action: str = "allow"
    reason: str = ""


def detect_agent(payload: dict) -> str | None:
    """Guess which agent sent the payload from its shape.

    Returns None when the payload does not match any known agent.
    Claude Code is detected by its own hook_event_name fields (Stop,
    SubagentStop, PreToolUse), not by a catch-all fallback.
    """
    if "terminationReason" in payload or "toolCall" in payload:
        return "antigravity"
    if "cursor_version" in payload or "workspace_roots" in payload:
        return "cursor"
    event_name = payload.get("hook_event_name")
    if event_name in ("AfterAgent", "BeforeTool"):
        return "gemini"
    if "turn_id" in payload:
        return "codex"
    if event_name in ("Stop", "SubagentStop", "PreToolUse"):
        return "claude"
    return None


def _roots(payload: dict, extra_keys: tuple[str, ...]) -> list[str]:
    """Collect candidate workspace roots: cwd, agent-specific lists, then project-dir env vars."""
    roots: list[str] = []
    if payload.get("cwd"):
        roots.append(str(payload["cwd"]))
    for key in extra_keys:
        for value in payload.get(key) or []:
            if value:
                roots.append(str(value))
    for env_name in PROJECT_DIR_ENV_VARS:
        if os.environ.get(env_name):
            roots.append(os.environ[env_name])
    return roots


def parse_event(agent: str, payload: dict) -> HookEvent:
    """Convert one agent's raw hook payload into a HookEvent."""
    if agent == "antigravity":
        roots = _roots(payload, ("workspacePaths",))
        tool_call = payload.get("toolCall")
        if tool_call is not None:
            if (tool_call or {}).get("name") not in SHELL_TOOL_NAMES:
                return HookEvent(agent, "other", roots)
            command = str(((tool_call or {}).get("args") or {}).get("CommandLine") or "")
            return HookEvent(agent, "pre_shell", roots, command=command)
        return HookEvent(
            agent,
            "stop",
            roots,
            turn_finished_normally=payload.get("terminationReason") == "NO_TOOL_CALL",
            continuation_count=int(payload.get("executionNum") or 0),
        )

    if agent == "cursor":
        roots = _roots(payload, ("workspace_roots",))
        event_name = payload.get("hook_event_name")
        if event_name == "beforeShellExecution" or ("command" in payload and event_name != "stop"):
            return HookEvent(agent, "pre_shell", roots, command=str(payload.get("command") or ""))
        if event_name == "stop" or "loop_count" in payload or "status" in payload:
            return HookEvent(
                agent,
                "stop",
                roots,
                turn_finished_normally=payload.get("status", "completed") == "completed",
                continuation_count=int(payload.get("loop_count") or 0),
            )
        return HookEvent(agent, "other", roots)

    # Claude Code, Codex CLI and Gemini CLI share one payload shape.
    roots = _roots(payload, ())
    event_name = payload.get("hook_event_name")
    if event_name in ("Stop", "AfterAgent") or "stop_hook_active" in payload:
        return HookEvent(agent, "stop", roots, already_continued=bool(payload.get("stop_hook_active")))
    if event_name in ("PreToolUse", "BeforeTool") or "tool_name" in payload:
        if payload.get("tool_name") not in SHELL_TOOL_NAMES:
            return HookEvent(agent, "other", roots)
        command = str((payload.get("tool_input") or {}).get("command") or "")
        return HookEvent(agent, "pre_shell", roots, command=command)
    return HookEvent(agent, "other", roots)


def render(agent: str, kind: str, decision: Decision) -> str:
    """Return the stdout text this agent expects for the decision. Empty string = no opinion."""
    if agent == "antigravity":
        if decision.action == "allow":
            return json.dumps({"decision": "allow"})
        return json.dumps({"decision": "continue" if kind == "stop" else "ask", "reason": decision.reason})

    if agent == "cursor":
        if kind == "stop":
            return json.dumps({"followup_message": decision.reason} if decision.action == "block" else {})
        if decision.action == "allow":
            # No opinion: an explicit {"permission": "allow"} would pre-approve the command
            # and skip the user's own Cursor approval rules.
            return "{}"
        return json.dumps({"permission": "ask", "user_message": decision.reason, "agent_message": decision.reason})

    # Claude / Codex / Gemini. "Allow" prints nothing so the agent's own permission rules still apply.
    if decision.action == "allow":
        return "{}" if agent == "gemini" else ""
    if kind == "stop":
        return json.dumps({"decision": "deny" if agent == "gemini" else "block", "reason": decision.reason})
    if agent == "claude":
        return json.dumps(
            {
                "hookSpecificOutput": {
                    "hookEventName": "PreToolUse",
                    "permissionDecision": "ask",
                    "permissionDecisionReason": decision.reason,
                }
            }
        )
    # Codex and Gemini cannot prompt the user from a hook ("ask" fails open), so deny with guidance.
    deny_reason = decision.reason + " This agent cannot ask the user from a hook: ask the user in chat, then re-run with the limit or after explicit approval."
    if agent == "codex":
        return json.dumps(
            {
                "hookSpecificOutput": {
                    "hookEventName": "PreToolUse",
                    "permissionDecision": "deny",
                    "permissionDecisionReason": deny_reason,
                }
            }
        )
    return json.dumps({"decision": "deny", "reason": deny_reason})


def agent_from_argv(argv: list[str]) -> str | None:
    """Read `--agent NAME` or `--agent=NAME` from argv; None when absent or unknown."""
    for index, arg in enumerate(argv):
        value = None
        if arg == "--agent" and index + 1 < len(argv):
            value = argv[index + 1]
        elif arg.startswith("--agent="):
            value = arg.split("=", 1)[1]
        if value is not None:
            value = value.strip().lower()
            aliases = {"claude-code": "claude", "gemini-cli": "gemini", "codex-cli": "codex"}
            value = aliases.get(value, value)
            return value if value in AGENTS else None
    return None


def read_payload() -> dict | None:
    """Parse stdin JSON (tolerating a UTF-8 BOM). None when stdin is not a JSON object."""
    raw = sys.stdin.read().lstrip("﻿")
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None


def emit(agent: str, kind: str, decision: Decision) -> None:
    """Print the agent-specific reply and exit 0."""
    text = render(agent, kind, decision)
    if text:
        print(text)
    sys.exit(0)
