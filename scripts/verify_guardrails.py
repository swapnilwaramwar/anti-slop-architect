#!/usr/bin/env python3
"""Self-verification guardrails for the anti-slop-architect repository."""

from __future__ import annotations

import json
import py_compile
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REQUIRED_PLUGIN_KEYS = ("name", "displayName", "version", "license", "description", "repository")
FRONTMATTER_RE = re.compile(r"^---\n(.*?)\n---\n", re.DOTALL)
LOCAL_MD_LINK_RE = re.compile(r"\[[^\]]+\]\((\./[^)#]+)\)")
# Split literals keep this file from matching itself. `\\{1,2}` catches both C:\Users\ and the
# escaped C:\\Users\\ form found in JSON and Python strings.
PERSONAL_PATH_RE = re.compile(r"(?:/" + r"Users/[^/\s]+/|[A-Za-z]:\\{1,2}" + r"Users\\{1,2}[^\\\s]+\\{1,2})")


def check_plugin_manifest(errors: list[str]) -> None:
    """Validate plugin.json required metadata."""
    manifest_path = ROOT / "plugin.json"
    if not manifest_path.is_file():
        errors.append("Missing plugin.json at repository root.")
        return
    try:
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        errors.append(f"Invalid JSON in plugin.json: {exc}")
        return
    for key in REQUIRED_PLUGIN_KEYS:
        val = data.get(key)
        if not isinstance(val, str) or not val.strip():
            errors.append(f"plugin.json missing required non-empty string field '{key}'.")


def check_hooks_manifest(errors: list[str]) -> None:
    """Validate hooks.json and ensure all referenced Python hook files exist."""
    hooks_path = ROOT / "hooks.json"
    if not hooks_path.is_file():
        errors.append("Missing hooks.json at repository root.")
        return
    try:
        data = json.loads(hooks_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        errors.append(f"Invalid JSON in hooks.json: {exc}")
        return

    commands: list[str] = []
    for group in data.values():
        if not isinstance(group, dict):
            continue
        for entries in group.values():
            if not isinstance(entries, list):
                continue
            for entry in entries:
                if isinstance(entry, dict) and isinstance(entry.get("command"), str):
                    commands.append(entry["command"])
                for nested in entry.get("hooks") or []:
                    if isinstance(nested, dict) and isinstance(nested.get("command"), str):
                        commands.append(nested["command"])

    if not commands:
        errors.append("hooks.json defines no hook commands.")
        return

    for cmd in commands:
        parts = cmd.split()
        script_tokens = [p for p in parts if p.endswith(".py")]
        if not script_tokens:
            errors.append(f"hooks.json command '{cmd}' does not reference a .py script.")
            continue
        for rel in script_tokens:
            if not (ROOT / rel).is_file():
                errors.append(f"hooks.json references missing script '{rel}'.")


KNOWN_AGENTS = ("antigravity", "claude", "codex", "gemini", "cursor")
HOOK_SCRIPT_RE = re.compile(r"hooks/([A-Za-z0-9_]+\.py)")
AGENT_FLAG_RE = re.compile(r"--agent[ =]([a-z-]+)")


def _iter_strings(node: object):
    """Yield every string value nested anywhere in parsed JSON."""
    if isinstance(node, str):
        yield node
    elif isinstance(node, dict):
        for value in node.values():
            yield from _iter_strings(value)
    elif isinstance(node, list):
        for value in node:
            yield from _iter_strings(value)


def check_integrations(errors: list[str]) -> None:
    """Validate per-agent hook configs: valid JSON, existing hook scripts, known --agent names."""
    config_files = sorted((ROOT / "integrations").glob("*/*.json"))
    if not config_files:
        errors.append("No integrations/*/*.json agent configs found.")
        return
    for config in config_files:
        rel = config.relative_to(ROOT)
        try:
            data = json.loads(config.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            errors.append(f"{rel}: invalid JSON: {exc}")
            continue
        commands = [s for s in _iter_strings(data) if HOOK_SCRIPT_RE.search(s)]
        if not commands:
            errors.append(f"{rel}: references no hook scripts.")
        for cmd in commands:
            for script in HOOK_SCRIPT_RE.findall(cmd):
                if not (ROOT / "hooks" / script).is_file():
                    errors.append(f"{rel}: references missing hook script 'hooks/{script}'.")
            agent = AGENT_FLAG_RE.search(cmd)
            if not agent or agent.group(1) not in KNOWN_AGENTS:
                errors.append(f"{rel}: command '{cmd}' must pass --agent with one of {KNOWN_AGENTS}.")


def check_skills(errors: list[str]) -> None:
    """Validate SKILL.md frontmatter and relative reference links."""
    skills_dir = ROOT / "skills"
    if not skills_dir.is_dir():
        errors.append("Missing skills/ directory.")
        return

    skill_files = list(skills_dir.glob("*/SKILL.md"))
    if not skill_files:
        errors.append("No skills/*/SKILL.md files found.")
        return

    for skill_md in skill_files:
        text = skill_md.read_text(encoding="utf-8")
        m = FRONTMATTER_RE.match(text)
        if not m:
            errors.append(f"{skill_md.relative_to(ROOT)}: missing YAML frontmatter.")
        else:
            fm = m.group(1)
            if "name:" not in fm or "description:" not in fm:
                errors.append(f"{skill_md.relative_to(ROOT)}: frontmatter must define name and description.")
        for rel_link in LOCAL_MD_LINK_RE.findall(text):
            target = (skill_md.parent / rel_link).resolve()
            if not target.is_file():
                errors.append(f"{skill_md.relative_to(ROOT)}: broken link '{rel_link}'.")


def check_python_syntax_and_hygiene(errors: list[str]) -> None:
    """Compile all Python files and ensure no hardcoded user paths leaked into repo files."""
    for py_file in sorted(ROOT.rglob("*.py")):
        try:
            py_compile.compile(str(py_file), doraise=True)
        except py_compile.PyCompileError as exc:
            errors.append(f"Python syntax error in {py_file.relative_to(ROOT)}: {exc}")

    for path in sorted(ROOT.rglob("*")):
        if not path.is_file() or ".git" in path.parts:
            continue
        if path.suffix not in {".py", ".md", ".json", ".yml", ".yaml", ".txt"}:
            continue
        content = path.read_text(encoding="utf-8")
        if PERSONAL_PATH_RE.search(content):
            errors.append(f"{path.relative_to(ROOT)}: contains hardcoded personal home path.")


def run_unit_tests(errors: list[str]) -> None:
    """Execute the hook unit test suite."""
    proc = subprocess.run(
        [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-v"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        combined = "\n".join(p for p in (proc.stdout, proc.stderr) if p).strip()
        errors.append(f"Unit tests failed:\n{combined}")


def main() -> int:
    errors: list[str] = []
    check_plugin_manifest(errors)
    check_hooks_manifest(errors)
    check_integrations(errors)
    check_skills(errors)
    check_python_syntax_and_hygiene(errors)
    run_unit_tests(errors)

    if errors:
        print("Anti-Slop Architect guardrails failed:")
        for err in errors:
            print(f" - {err}")
        return 1

    print("All anti-slop-architect guardrails and hook tests passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
