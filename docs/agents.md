# Using Anti-Slop Guardrails With Any Coding Agent

The guardrail logic lives in one place. Each agent gets a thin adapter ([hooks/agent_io.py](../hooks/agent_io.py))
that reads that agent's hook JSON and writes back the reply format it expects.

## 1. Support Matrix

| Agent | End-of-turn gate | dbt cost gate | Config to install |
| :--- | :--- | :--- | :--- |
| **Antigravity** | Yes, up to 2 retries | Asks the user | Root [hooks.json](../hooks.json) (plugin install) |
| **Claude Code** | Yes, 1 retry | Asks the user | [integrations/claude-code/settings.json](../integrations/claude-code/settings.json) |
| **Codex CLI** | Yes, 1 retry | Denies with a reason (Codex hooks cannot ask) | [integrations/codex/hooks.json](../integrations/codex/hooks.json) |
| **Gemini CLI** | Yes, 1 retry | Denies with a reason (Gemini hooks cannot ask) | [integrations/gemini-cli/settings.json](../integrations/gemini-cli/settings.json) |
| **Cursor** | Yes, up to 2 retries | Asks the user | [integrations/cursor/hooks.json](../integrations/cursor/hooks.json) |
| **Any other agent** (Aider, Copilot, Windsurf, ...) | No hook: the commit gate catches it | No | [pre-commit](../integrations/pre-commit/.pre-commit-config.yaml) or [plain git hook](../integrations/git/pre-commit), plus CI |

Claude Code, Codex and Gemini only report a yes/no "already continued" flag, so they get one retry.
Antigravity and Cursor report a count, so they get `MAX_CONTINUATIONS = 2`.

### Unrecognised agents

If a hook receives a payload shape it does not recognise, it prints a warning to stderr
("unrecognised agent payload, pass --agent NAME") and allows the turn. A hook cannot block a
caller whose reply format it does not know, so fail-closed is not possible here. Always pass
`--agent <name>` explicitly when installing for an agent not listed above.

## 2. Install

Clone once to a shared location. Every config file below points at it:

```bash
git clone https://github.com/swapnilwaramwar/anti-slop-architect.git ~/.anti-slop-guardrails
```

Then merge the `hooks` block of the matching file into your agent's config:

| Agent | Merge into (user-wide) | Or per project |
| :--- | :--- | :--- |
| Claude Code | `~/.claude/settings.json` | `.claude/settings.json` |
| Codex CLI | `~/.codex/hooks.json` | `.codex/hooks.json` (trusted projects only; review new hooks in `/hooks`) |
| Gemini CLI | `~/.gemini/settings.json` | `.gemini/settings.json` (review in `/hooks panel`) |
| Cursor | `~/.cursor/hooks.json` | `.cursor/hooks.json` |
| Antigravity | Clone to `~/.gemini/config/plugins/anti-slop-guardrails` instead (see [README](../README.md)). | |

If you clone somewhere else, replace `$HOME/.anti-slop-guardrails` in the config file.
Each command passes `--agent <name>`. Without it the hook guesses the agent from the payload shape.

## 3. Always-On Rule Without Copies

Keep the rule text in one file, [rules/AGENTS.md](../rules/AGENTS.md), and point each agent at it instead of copying it:

| Agent | How it reads `AGENTS.md` |
| :--- | :--- |
| Codex CLI, Cursor, Copilot, Antigravity | Read `AGENTS.md` in the repository natively. |
| Claude Code | Add the line `@AGENTS.md` to `CLAUDE.md`. |
| Gemini CLI | Set `"context": {"fileName": ["AGENTS.md", "GEMINI.md"]}` in `settings.json`. |
| Aider | `aider --read AGENTS.md` (or `read: AGENTS.md` in `.aider.conf.yml`). |

## 4. Adding Another Agent

1. Add the agent name to `AGENTS` in `hooks/agent_io.py`.
2. Add a branch to `parse_event` that maps its payload to `HookEvent`, and one to `render` for its reply.
3. Add its config under `integrations/<agent>/` with `--agent <name>` in every command.
4. Add its payload shapes to `stop_payload` / `shell_payload` in `tests/test_agents.py`.

`python3 scripts/verify_guardrails.py` checks every `integrations/*/*.json` file parses, points at existing hook scripts,
and passes a known `--agent` name.
