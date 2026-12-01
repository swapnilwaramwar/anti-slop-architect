# Anti-Slop Architect (`anti-slop-guardrails`)

**Turn fragile prose guidelines (`AGENTS.md`, READMEs, review checklists) into deterministic, fast-failing verification gates shared across AI coding agents, local Git commits, and CI/CD.**

[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10+-blue.svg)](https://www.python.org/downloads/)
[![CI](https://github.com/swapnilwaramwar/anti-slop-architect/actions/workflows/ci.yml/badge.svg)](https://github.com/swapnilwaramwar/anti-slop-architect/actions/workflows/ci.yml)

---

## Why This Exists

AI coding agents rarely break rules out of malice — they break them when rules live only in markdown prose. An unverified `AGENTS.md` note ("never bypass staging layers" or "always cap BigQuery dev scans") gets forgotten three turns into a refactor.

**Anti-Slop Architect** closes that loop:

```mermaid
flowchart LR
  Edit["Agent edits repository"] --> Stop["Stop Hook: stop_verify.py"]
  Stop -->|"Clean git tree or no guardrail script"| Allow["Exit fast -> hand back to user"]
  Stop -->|"Dirty workspace + scripts/verify_guardrails.py"| Run["Run verify_guardrails.py (20s cap)"]
  Run -->|"Exit 0"| Allow
  Run -->|"Violation (up to 2 retries)"| Fix["Return stderr/stdout -> Agent self-corrects"]
  Fix --> Edit
  Verify["Same verify_guardrails.py"] --> PreCommit["Local pre-commit"]
  Verify --> CI["GitHub Actions / GitLab CI"]
```

Instead of asking agents to *remember* your standards, you encode each invariant once in `scripts/verify_guardrails.py`, and **agents, developers, and CI all fail on the exact same rules**.

---

## What's Included

| Component | Path | Purpose |
| :--- | :--- | :--- |
| **Plugin Manifest** | [plugin.json](plugin.json) | Registers `anti-slop-guardrails` as a single toggleable Antigravity plugin. |
| **Closed-Loop `Stop` Hook** | [hooks.json](hooks.json) + [hooks/stop_verify.py](hooks/stop_verify.py) | Runs root or monorepo subproject `scripts/verify_guardrails.py` (or `.agents/verify_guardrails.py`) on dirty git subtrees before ending a turn; loops back up to 2 times on failure (`MAX_CONTINUATIONS = 2`) and skips clean/non-guardrail repos immediately. |
| **FinOps `PreToolUse` Hook** | [hooks.json](hooks.json) + [hooks/pre_command_gate.py](hooks/pre_command_gate.py) | Intercepts shell commands running `dbt`/`dbt.exe` or `invoke_dbt*.(ps1\|sh\|cmd\|bat)` `run`/`build` without `use_record_limit: true` in workspaces (including monorepo subprojects) defining `use_record_limit` in `dbt_project.yml`. |
| **Always-On Rule** | [rules/AGENTS.md](rules/AGENTS.md) | Instructs agents never to treat prose docs as enforcement, run repo-local `verify_guardrails.py` after edits, and keep workspace `AGENTS.md` files minimal. |
| **Repo Hardening Skill** | [skills/repo-hardening/SKILL.md](skills/repo-hardening/SKILL.md) | 5-step runbook + reference templates ([Python/AI-agent guardrails](skills/repo-hardening/references/python_ai_guardrails.md), [dbt/BigQuery guardrails](skills/repo-hardening/references/dbt_bigquery_guardrails.md), [Hypothesis state-machine tests](skills/repo-hardening/references/state_machine_testing.md)). |
| **Self-Checks & Tests** | [scripts/verify_guardrails.py](scripts/verify_guardrails.py) + [tests/test_hooks.py](tests/test_hooks.py) | Validates plugin/hook manifests, skill frontmatter/links, Python syntax, and hook stdin/stdout contracts offline. |

---

## Quick Start

### Works With Any Coding Agent

The same two hooks run under **Antigravity, Claude Code, Codex CLI, Gemini CLI and Cursor**. A small adapter ([hooks/agent_io.py](hooks/agent_io.py)) translates each agent's hook format. Agents without hooks (Aider, Copilot, others) are covered by the same check at commit time ([pre-commit](integrations/pre-commit/.pre-commit-config.yaml) or a [plain git hook](integrations/git/pre-commit)) and in CI.

For other agents, clone to `~/.anti-slop-guardrails` and merge one config file from [integrations/](integrations/). The full matrix, install steps and known limits are in **[docs/agents.md](docs/agents.md)**.

### 1. Install as an Antigravity Plugin (Global)

Clone directly into your Antigravity global plugins directory:

```bash
git clone https://github.com/swapnilwaramwar/anti-slop-architect.git ~/.gemini/config/plugins/anti-slop-guardrails
```

Antigravity discovers the plugin automatically — toggle it on or off anytime under **Customizations → Plugins → Anti-Slop Guardrails**.

> **Zero external dependencies:** Both hooks in `hooks/` use Python 3 standard library modules only (`json`, `re`, `subprocess`, `sys`, `pathlib`).

### 2. Harden Any Repository

Inside a target project, invoke the `repo-hardening` skill (or prompt the agent with one of the plugin's suggested prompts):

1. **Audit** `README.md`, `AGENTS.md`, and CI configs for rules enforced only by prose.
2. **Scaffold** `scripts/verify_guardrails.py` (fast `<2s` offline AST, SQL, schema-contract, and boundary checks).
3. **Wire** `.pre-commit-config.yaml`, CI workflows, and Antigravity's `Stop` hook to the same script.
4. **Shrink** your project's `AGENTS.md` down to its purpose and single verification command (`python3 scripts/verify_guardrails.py`).

For full setup details across projects, pre-commit, and CI, see [docs/hooks-and-customization.md](docs/hooks-and-customization.md) and [docs/architecture.md](docs/architecture.md).

---

## Verify This Repository

This repository dogfoods its own verification rule:

```bash
python3 scripts/verify_guardrails.py
```

Or run the hook unit tests directly:

```bash
python3 -m unittest discover -s tests -v
```

---

## Documentation

- [Using It With Any Coding Agent](docs/agents.md)
- [Architecture & Enforcement Layers](docs/architecture.md)
- [Hooks, Pre-Commit & CI Customization](docs/hooks-and-customization.md)
- [Python & AI-Agent Guardrails Reference](skills/repo-hardening/references/python_ai_guardrails.md)
- [dbt + BigQuery Guardrails Reference](skills/repo-hardening/references/dbt_bigquery_guardrails.md)
- [Stateful Property Testing & Graph Invariants](skills/repo-hardening/references/state_machine_testing.md)
- [Contributing Guide](CONTRIBUTING.md)
- [Security Policy](SECURITY.md)
- [Changelog](CHANGELOG.md)

---

## License

[MIT](LICENSE)
