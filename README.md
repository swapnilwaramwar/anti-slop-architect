# Anti-Slop Guardrails (Antigravity Plugin)

An Antigravity plugin that turns fragile prose guidelines (`AGENTS.md`, developer docs, review checklists) into **deterministic, fast-failing verification gates** shared across Antigravity coding agents, local Git commits, and CI/CD.

---

## What's Included

| Component | Path | Purpose |
| :--- | :--- | :--- |
| **Plugin Manifest** | `plugin.json` | Registers the bundle as a single toggleable plugin in Antigravity Customizations. |
| **Closed-Loop `Stop` Hook** | `hooks.json` + `hooks/stop_verify.py` | Runs `scripts/verify_guardrails.py` (or `.agents/verify_guardrails.py`) automatically when a git workspace has changes before the agent finishes a turn; loops back up to 2 times on failure and exits in `<10ms` if the repo has no guardrail script. |
| **FinOps `PreToolUse` Hook** | `hooks.json` + `hooks/pre_command_gate.py` | Prompts for confirmation before unbounded `dbt run` commands in repos defining `use_record_limit` in `dbt_project.yml`. |
| **Always-On Rule** | `rules/AGENTS.md` | Minimal guardrail rule preferring deterministic checks over prose warnings. |
| **Repo Hardening Skill** | `skills/repo-hardening/SKILL.md` | 5-step runbook + reference templates (`references/dbt_bigquery_guardrails.md`, `references/state_machine_testing.md`) for AST/SQL linters, schema contracts, `Hypothesis` state-machine tests, pre-commit, and CI wiring. |

---

## Quick Install

Clone directly into your Antigravity global plugins directory:

```bash
git clone https://github.com/swapnilwaramwar/anti-slop-architect.git ~/.gemini/config/plugins/anti-slop-guardrails
```

Antigravity auto-discovers the plugin immediately — toggle it on or off anytime from **Customizations → Plugins → Anti-Slop Guardrails**.

---

## How It Works With Your Repositories

1. Invoke the **`repo-hardening`** skill in any project to audit prose docs and scaffold `scripts/verify_guardrails.py`, `.pre-commit-config.yaml`, and CI jobs.
2. Once `scripts/verify_guardrails.py` exists in a repo, the plugin's **`Stop` hook** automatically runs it whenever the agent edits files, ensuring the agent fixes violations before handing work back to you.
3. The exact same `scripts/verify_guardrails.py` runs in local `pre-commit` and CI (`.gitlab-ci.yml` / GitHub Actions).
