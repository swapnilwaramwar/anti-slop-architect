# Hooks, Pre-Commit & CI Customization

## 1. Installation Options

### Option A: Global Antigravity Plugin (Recommended)

Install once so the rule, hooks, and `repo-hardening` skill apply across all your projects:

```bash
git clone https://github.com/swapnilwaramwar/anti-slop-architect.git ~/.gemini/config/plugins/anti-slop-guardrails
```

To update later:

```bash
git -C ~/.gemini/config/plugins/anti-slop-guardrails pull --ff-only
```

### Option B: Skill-Only Installation (Codex / Claude Code / Project-Local)

If you want only the `repo-hardening` skill inside a team repository or another agent runtime:

```bash
# Project-local Antigravity / Codex skill
cp -r skills/repo-hardening .agents/skills/repo-hardening

# Or Claude Code global skill
cp -r skills/repo-hardening ~/.claude/skills/repo-hardening
```

---

## 2. Adding Guardrails to a Target Repository

Every target repository owns its own `scripts/verify_guardrails.py` (or `.agents/verify_guardrails.py`). Keeping the script inside the target repo guarantees:

1. Antigravity's `Stop` hook finds and executes it automatically on dirty workspaces.
2. Human developers run the exact same check via `pre-commit` or `make verify`.
3. CI enforces it regardless of which editor or agent wrote the commit.

### Wire Into `.pre-commit-config.yaml`

```yaml
repos:
  - repo: local
    hooks:
      - id: verify-guardrails
        name: Verify Repository Guardrails
        entry: python3 scripts/verify_guardrails.py
        language: system
        pass_filenames: false
```

### Wire Into GitHub Actions (`.github/workflows/guardrails.yml`)

```yaml
name: Guardrails
on: [push, pull_request]

jobs:
  verify:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"
      - run: python3 scripts/verify_guardrails.py
```

### Keep `AGENTS.md` Minimal

Once your rules live in `scripts/verify_guardrails.py`, replace long checklists in your project's `AGENTS.md` with:

````markdown
# Project Name

Brief one-sentence description of what this repository does.

Run deterministic checks after edits:

```bash
python3 scripts/verify_guardrails.py
```
````

---

## 3. Customizing Hooks

- **Increase `Stop` hook timeout:** Edit `SUBPROCESS_TIMEOUT_SEC` in [hooks/stop_verify.py](../hooks/stop_verify.py) and `timeout` in [hooks.json](../hooks.json) if your repo's `verify_guardrails.py` includes slower checks.
- **Adjust max auto-retry loops:** Change `MAX_CONTINUATIONS` (default `2`) in [hooks/stop_verify.py](../hooks/stop_verify.py).
- **Add new `PreToolUse` FinOps or safety gates:** Add matchers in [hooks.json](../hooks.json) and follow the JSON stdout protocol (`{"decision": "allow"}` or `{"decision": "ask", "reason": "..."}`) in a companion Python script under `hooks/`.
