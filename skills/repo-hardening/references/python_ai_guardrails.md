# Python & AI-Agent Deterministic Guardrails Reference

Use this reference when hardening Python services, MCP servers, RAG/GraphRAG pipelines, or AI-agent repositories so architectural boundaries, typed tool contracts, error-handling discipline, and doc-to-test parity are enforced offline in `<2s` using only the Python standard library.

---

## 1. `scripts/verify_guardrails.py` Template (Zero External Dependencies)

Uses Python's built-in `ast` module to inspect imports, signatures, and exception handlers without booting the app or calling external APIs:

```python
#!/usr/bin/env python3
"""Offline deterministic guardrails for Python & AI-agent repositories."""

from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = ROOT / "src"
DOCS_DIRS = (ROOT / "README.md", ROOT / "docs")

# Customize forbidden layer-to-layer imports: {source_subdir: forbidden_import_prefixes}
FORBIDDEN_IMPORTS: dict[str, tuple[str, ...]] = {
    "domain": ("api", "routes", "cli", "adapters"),
    "core": ("api", "routes", "cli"),
}

# Require explicit parameter & return type hints for agent tools / public contracts
TYPED_CONTRACT_DIRS = ("tools", "contracts", "schemas")

DOC_REF_RE = re.compile(r"\b((?:tests|scripts)/[a-zA-Z0-9_./-]+\.py)\b")
SECRET_PREFIX_RE = re.compile(r"\b(?:sk-[A-Za-z0-9]{20,}|AIza[0-9A-Za-z_-]{30,}|ghp_[A-Za-z0-9]{30,})\b")


def iter_python_files(base: Path) -> list[Path]:
    """Return sorted Python files under base when present."""
    if not base.is_dir():
        return []
    return sorted(p for p in base.rglob("*.py") if "__pycache__" not in p.parts)


def check_ast_rules(py_path: Path, errors: list[str]) -> None:
    """Enforce layer import boundaries, typed contracts, and safe error/subprocess handling."""
    rel = py_path.relative_to(ROOT)
    text = py_path.read_text(encoding="utf-8")

    if SECRET_PREFIX_RE.search(text):
        errors.append(f"{rel}: Possible hardcoded API credential detected.")

    try:
        tree = ast.parse(text, filename=str(rel))
    except SyntaxError as exc:
        errors.append(f"{rel}:{exc.lineno}: SyntaxError: {exc.msg}")
        return

    parts = set(py_path.relative_to(SRC_DIR).parts) if SRC_DIR in py_path.parents else set()
    active_forbidden = [
        prefix
        for layer, prefixes in FORBIDDEN_IMPORTS.items()
        if layer in parts
        for prefix in prefixes
    ]
    require_typed_sigs = any(d in parts for d in TYPED_CONTRACT_DIRS)

    for node in ast.walk(tree):
        # 1. Layer boundary check
        if active_forbidden and isinstance(node, ast.Import):
            for alias in node.names:
                top = alias.name.split(".")[0]
                if top in active_forbidden or any(f".{p}." in f".{alias.name}." for p in active_forbidden):
                    errors.append(f"{rel}:{node.lineno}: Forbidden layer import `{alias.name}`.")
        elif active_forbidden and isinstance(node, ast.ImportFrom) and node.module:
            mod_parts = set(node.module.split("."))
            hit = mod_parts.intersection(active_forbidden)
            if hit:
                errors.append(f"{rel}:{node.lineno}: Forbidden layer import from `{node.module}` ({sorted(hit)}).")

        # 2. Reject bare `except:` and silent `except ...: pass`
        if isinstance(node, ast.ExceptHandler):
            if node.type is None:
                errors.append(f"{rel}:{node.lineno}: Bare `except:` hides failures; catch specific exceptions.")
            if len(node.body) == 1 and isinstance(node.body[0], ast.Pass):
                errors.append(f"{rel}:{node.lineno}: Silent `except ...: pass` swallows errors; log or re-raise.")

        # 3. Reject `subprocess.*(..., shell=True)`
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            if node.func.attr in {"run", "Popen", "call", "check_call", "check_output"}:
                for kw in node.keywords:
                    if kw.arg == "shell" and isinstance(kw.value, ast.Constant) and kw.value.value is True:
                        errors.append(f"{rel}:{node.lineno}: Avoid `shell=True` in subprocess calls.")

        # 4. Require typed signatures in agent tools / schema contracts
        if require_typed_sigs and isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if node.name.startswith("_"):
                continue
            if node.returns is None:
                errors.append(f"{rel}:{node.lineno}: Public contract `{node.name}` is missing a return type annotation.")
            for arg in [*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs]:
                if arg.arg in {"self", "cls"}:
                    continue
                if arg.annotation is None:
                    errors.append(
                        f"{rel}:{node.lineno}: Parameter `{arg.arg}` in `{node.name}` is missing a type annotation."
                    )


def check_doc_parity(errors: list[str]) -> None:
    """Verify every tests/*.py or scripts/*.py path referenced in docs exists on disk."""
    doc_files: list[Path] = []
    for item in DOCS_DIRS:
        if item.is_file():
            doc_files.append(item)
        elif item.is_dir():
            doc_files.extend(sorted(item.rglob("*.md")))

    for doc in doc_files:
        text = doc.read_text(encoding="utf-8")
        for match in DOC_REF_RE.findall(text):
            if not (ROOT / match).is_file():
                errors.append(f"{doc.relative_to(ROOT)}: Documented file `{match}` does not exist on disk.")


def main() -> int:
    errors: list[str] = []
    for py_path in iter_python_files(SRC_DIR):
        check_ast_rules(py_path, errors)
    check_doc_parity(errors)

    if errors:
        print("Guardrail violations detected:")
        for err in errors:
            print(f" - {err}")
        return 1

    print("All Python & AI-agent guardrails passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
```

---

## 2. Pre-Commit & GitHub Actions Wiring

### `.pre-commit-config.yaml`

```yaml
repos:
  - repo: local
    hooks:
      - id: verify-guardrails
        name: Verify Python & AI Guardrails
        entry: python3 scripts/verify_guardrails.py
        language: system
        pass_filenames: false
        types: [python]
```

### `.github/workflows/guardrails.yml`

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
      - run: python3 -m pytest -q
```
