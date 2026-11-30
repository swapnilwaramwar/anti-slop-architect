---
name: repo-hardening
description: >-
  Audits a repository for unenforced prose rules and doc-to-code drift, then
  scaffolds deterministic architecture checks, AST/SQL linters, schema contracts,
  stateful property tests, pre-commit hooks, and CI gates. Use this skill when
  the user wants to harden a codebase against AI-generated slop, convert
  review/FinOps guidelines into automated checks, or wire verification workflows.
---

# Repo Hardening Runbook

Convert fragile natural-language guidelines into deterministic, fast-failing verification layers shared by coding agents, local developers, and CI.

## Steps

1. **Audit Prose Docs & CI for Unenforced Rules**
   - Inspect `README.md`, `AGENTS.md`, `docs/`, and CI configs (`.gitlab-ci.yml`, `.github/workflows/`).
   - List every constraint currently enforced only by human reading (e.g., FinOps SQL rules, layer boundaries, naming conventions, documented tests that do not exist on disk).
2. **Build Base-Layer Deterministic Gates (`scripts/verify_guardrails.py`)**
   - Implement a fast (`<2s`) offline script checking AST/SQL/manifest invariants and medallion/module layer boundaries.
   - Enable strict compiler/schema contracts (e.g., dbt `contract: { enforced: true }`, strict type checking) at external data boundaries.
   - For dbt/BigQuery projects, consult [dbt_bigquery_guardrails.md](./references/dbt_bigquery_guardrails.md).
   - For Python services, MCP servers, and AI-agent repos, consult [python_ai_guardrails.md](./references/python_ai_guardrails.md).
3. **Add Middle-Layer Unit & State-Machine Verification**
   - Add offline unit tests covering edge cases, junk-token filtering, and incremental state logic.
   - For merge/redirect/stateful pipelines or multi-hop graphs, add property-based state-machine tests or convergence invariants per [state_machine_testing.md](./references/state_machine_testing.md).
4. **Wire One Command Across All Workflows**
   - Point `.pre-commit-config.yaml`, CI pipelines, and Antigravity's `Stop` hook to the same `scripts/verify_guardrails.py` entrypoint so agents, humans, and CI enforce identical invariants.
5. **Shrink Prose Instructions**
   - Keep `AGENTS.md` minimal (purpose + single verification command) and verify all checks pass end-to-end.
