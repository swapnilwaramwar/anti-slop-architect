# Contributing to Anti-Slop Architect

Contributions, new guardrail templates, hook improvements, and bug reports are welcome.

---

## Local Setup

```bash
git clone https://github.com/swapnilwaramwar/anti-slop-architect.git
cd anti-slop-architect
```

No third-party Python packages are required — everything runs on Python 3.10+ standard library modules.

---

## Verification Before Opening a PR

Run the repository's self-verification entrypoint:

```bash
python3 scripts/verify_guardrails.py
```

This checks:
1. `plugin.json` and `hooks.json` schema integrity and script references.
2. `skills/*/SKILL.md` frontmatter and local markdown links.
3. Python compilation across all `.py` files and absence of hardcoded personal paths.
4. All hook unit tests in `tests/test_hooks.py`.

---

## Guidelines

1. Keep hooks dependency-free (Python standard library only) and fast (`< 10ms` no-op exit path).
2. Add or update unit tests in `tests/test_hooks.py` whenever changing hook behavior.
3. Keep reference templates under `skills/repo-hardening/references/` domain-neutral and free of confidential or environment-specific identifiers.
