# Anti-Slop Verification Rule

- Never treat prose documentation (`AGENTS.md`, `README.md`, comments) as enforcement for recurring bugs, FinOps guardrails, or architectural boundaries.
- Whenever a recurring defect or review rule is discovered, encode it as a deterministic check (`scripts/verify_guardrails.py`, schema contracts, types, custom lint rules, or unit/property tests) so invalid states fail automatically.
- If the workspace contains `scripts/verify_guardrails.py` (or `.agents/verify_guardrails.py`), run it after making edits and resolve all violations before finishing.
- Keep workspace `AGENTS.md` files minimal: state the project's purpose and the single verification entrypoint command (`make verify` or `python3 scripts/verify_guardrails.py`).
