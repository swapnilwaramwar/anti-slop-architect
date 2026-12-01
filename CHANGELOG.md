# Changelog

All notable changes to `anti-slop-architect` are documented here.

## [Unreleased]

### Added
- Multi-agent support: `hooks/agent_io.py` adapters for Claude Code, Codex CLI, Gemini CLI and Cursor alongside Antigravity; `--agent` flag with payload auto-detection.
- Per-agent configs in `integrations/`, plus a pre-commit config and a plain git hook for agents without hooks.
- `docs/agents.md` support matrix; `tests/test_agents.py` cross-agent contract tests; `verify_guardrails.py` validates `integrations/*/*.json`.

### Fixed
- dbt gate now also catches `dbt build`, and treats `use_record_limit` as bounded only when set to `true`.
- Stop gate no longer skips the guardrail when `git` cannot run; it runs the check instead.

## [1.0.0] - 2026-11-30

### Added
- Antigravity plugin bundle (`plugin.json`, `hooks.json`, `rules/AGENTS.md`).
- Closed-loop `Stop` hook (`hooks/stop_verify.py`) running repo-local `verify_guardrails.py` on dirty git workspaces with bounded auto-continuation (`MAX_CONTINUATIONS = 2`).
- FinOps `PreToolUse` hook (`hooks/pre_command_gate.py`) prompting confirmation on unbounded `dbt run` commands when `dbt_project.yml` defines `use_record_limit`.
- `repo-hardening` skill (`skills/repo-hardening/SKILL.md`) with dbt/BigQuery and Hypothesis state-machine guardrail templates.
- Unit test suite (`tests/test_hooks.py`), self-verification script (`scripts/verify_guardrails.py`), GitHub Actions CI, `MIT` `LICENSE`, and full documentation under `docs/`.
