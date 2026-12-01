# Architecture & Enforcement Model

**Anti-Slop Architect** organizes repository quality around three deterministic enforcement layers so AI coding agents, human contributors, and CI runners operate under one source of truth.

---

## 1. The Three Enforcement Layers

| Layer | Where It Lives | Target Latency | What It Catches |
| :--- | :--- | :--- | :--- |
| **Base (Static & Contract Gates)** | `scripts/verify_guardrails.py` | `< 2s` | AST/SQL anti-patterns (`SELECT *` on raw sources, wrapped partition predicates, `JOIN ON ... OR`), missing schema contracts, medallion/module boundary violations, broken doc-to-test references, manifest drift. |
| **Middle (Unit & Property Tests)** | `tests/` + `Hypothesis` state machines | `< 5–15s` | Edge-case regressions, merge/redirect cycles, uncompacted multi-hop chains, non-convergent iterative passes. |
| **Outer (Agent, Hook & CI Gates)** | `hooks/stop_verify.py`, `hooks/pre_command_gate.py`, `.pre-commit-config.yaml`, CI | Automatic | Stops agents from finishing with broken invariants; blocks unbounded warehouse runs; rejects non-compliant commits and PRs. |

---

## 2. Hook Runtime Contracts

### `Stop` Hook (`hooks/stop_verify.py`)

Invoked by Antigravity at the end of an agent turn (`hooks.json` -> `closed-loop-stop-gate`):

1. Reads JSON payload on `stdin` (`terminationReason`, `executionNum`, `cwd`, `workspacePaths`).
2. Allows immediately if:
   - `terminationReason != "NO_TOOL_CALL"`
   - `executionNum >= 2` (`MAX_CONTINUATIONS = 2`, preventing infinite loops)
   - No `scripts/verify_guardrails.py` or `.agents/verify_guardrails.py` exists at the workspace root or in depth 1–2 monorepo project subdirectories
   - `git status --porcelain -- .` shows a clean subtree for every discovered target (avoids unnecessary overhead on read-only sessions or untouched sibling projects)
3. When a root-level `verify_guardrails.py` dispatcher exists, runs it at the root; otherwise runs `python3 <script_path>` inside each dirty subproject with a `20s` timeout per target.
4. On failure or timeout, writes `{"decision": "continue", "reason": "..."}` to `stdout` with the trailing `2000` characters of aggregated `stdout`/`stderr`, forcing the agent to resolve violations before returning control.

### `PreToolUse` Hook (`hooks/pre_command_gate.py`)

Invoked before `run_command` (`hooks.json` -> `unbounded-dbt-run-gate`):

1. Allows immediately if `toolCall.name != "run_command"` or `CommandLine` does not invoke `dbt` / `dbt.exe` or `invoke_dbt*.(ps1|sh|cmd|bat)` with `run` or `build`.
2. Checks `cwd`, `workspacePaths`, any parent git monorepo root, and depth 1–2 project subdirectories for a `dbt_project.yml` containing `use_record_limit`.
3. If the workspace opts into `use_record_limit` and the command omits `use_record_limit: true`, emits:
   ```json
   {
     "decision": "ask",
     "reason": "Full BigQuery dbt run/build detected without `use_record_limit: true`. Confirm before scanning full partitions."
   }
   ```
   Otherwise emits `{"decision": "allow"}`.

---

## 3. Repository Structure

```text
anti-slop-architect/
├── AGENTS.md                         # Minimal workspace instruction + verify entrypoint
├── CHANGELOG.md
├── CONTRIBUTING.md
├── LICENSE                           # MIT
├── README.md
├── SECURITY.md
├── plugin.json                       # Antigravity plugin manifest
├── hooks.json                        # Hook event bindings (Stop, PreToolUse)
├── hooks/
│   ├── agent_io.py                   # Per-agent payload parsing and reply rendering
│   ├── stop_verify.py                # Closed-loop Stop verification gate
│   └── pre_command_gate.py           # FinOps dbt run/build confirmation gate
├── integrations/                     # Hook config per agent, plus git and pre-commit hooks
│   ├── claude-code/settings.json
│   ├── codex/hooks.json
│   ├── cursor/hooks.json
│   ├── gemini-cli/settings.json
│   ├── git/pre-commit
│   └── pre-commit/.pre-commit-config.yaml
├── rules/
│   └── AGENTS.md                     # Global always-on anti-slop rule
├── skills/
│   └── repo-hardening/
│       ├── SKILL.md                  # 5-step repository hardening runbook
│       └── references/
│           ├── dbt_bigquery_guardrails.md
│           ├── python_ai_guardrails.md
│           └── state_machine_testing.md
├── scripts/
│   └── verify_guardrails.py          # Self-checks for this plugin repository
├── tests/
│   ├── test_agents.py                # Cross-agent input/output contract tests
│   └── test_hooks.py                 # Offline unittest suite for both hooks
├── docs/
│   ├── agents.md                     # Per-agent support, install paths and limits
│   ├── architecture.md
│   └── hooks-and-customization.md
└── .github/
    └── workflows/
        └── ci.yml                    # GitHub Actions verification workflow
```
