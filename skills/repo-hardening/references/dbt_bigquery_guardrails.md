# dbt + BigQuery Deterministic Guardrails Reference

Use this reference when hardening a `dbt-bigquery` repository so FinOps rules, medallion DAG boundaries, schema contracts, and doc-to-test parity are enforced offline in `<2s`.

---

## 1. `scripts/verify_guardrails.py` Template

Uses `sqlglot` when installed (with a graceful regex/AST fallback) plus `target/manifest.json` (when present) and raw `.sql`/`.yml` inspection:

```python
#!/usr/bin/env python3
"""Offline deterministic guardrails for dbt-bigquery repositories."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

try:
    import sqlglot
    from sqlglot import exp
except ImportError:
    sqlglot = None
    exp = None

try:
    import yaml
except ImportError:
    yaml = None

ROOT = Path(__file__).resolve().parents[1]
MODELS_DIR = ROOT / "models"
DOCS_DIR = ROOT / "docs"
MANIFEST_PATH = ROOT / "target" / "manifest.json"

PARTITION_COLUMNS = ("OPEN_DATE", "EVENT_ISSUE_MODIFIED_DATE")
CONTRACT_MODELS = ("ISSUE_SUMMARY_V", "ISSUE_REDIRECT_V", "int_canonical_events")
LINK_MODEL_STEMS = ("int_deterministic_links",)

JINJA_BLOCK_RE = re.compile(r"\{\{.*?\}\}|\{%.*?%\}|\{#.*?#\}", re.DOTALL)
SELECT_STAR_RE = re.compile(r"\bSELECT\s+\*\s+FROM\b", re.IGNORECASE)
SOURCE_CALL_RE = re.compile(r"\{\{\s*source\(", re.IGNORECASE)
WRAPPED_PARTITION_RE = re.compile(
    r"\bWHERE\b.*?\b(?:CAST|SAFE_CAST|TIMESTAMP|DATE|DATETIME|normalize_timestamp)\s*\([^)]*\b("
    + "|".join(PARTITION_COLUMNS)
    + r")\b",
    re.IGNORECASE | re.DOTALL,
)
OR_JOIN_RE = re.compile(r"\bJOIN\b[\s\S]*?\bON\b[\s\S]*?\bOR\b", re.IGNORECASE)
DOC_TEST_REF_RE = re.compile(r"\b(tests/[a-zA-Z0-9_./-]+\.sql)\b")


def strip_jinja(sql: str) -> str:
    """Replace Jinja blocks with safe SQL placeholders for AST parsing."""
    sql = re.sub(r"\{\{[^}]*\}\}", "__jinja_expr__", sql)
    sql = re.sub(r"\{%.*?%\}", " ", sql, flags=re.DOTALL)
    sql = re.sub(r"\{#.*?#\}", " ", sql, flags=re.DOTALL)
    return sql


def check_staging_sql(path: Path, text: str, errors: list[str]) -> None:
    """Enforce no SELECT * on source() and raw partition filter pushdown."""
    if SOURCE_CALL_RE.search(text) and SELECT_STAR_RE.search(text):
        errors.append(
            f"{path.relative_to(ROOT)}: Avoid `SELECT *` against `source()`; project explicit columns."
        )

    if WRAPPED_PARTITION_RE.search(text):
        errors.append(
            f"{path.relative_to(ROOT)}: Do not wrap partition columns {PARTITION_COLUMNS} "
            "inside CAST/macros in WHERE; filter the raw column directly."
        )

    if sqlglot is not None:
        cleaned = strip_jinja(text)
        try:
            trees = sqlglot.parse(cleaned, read="bigquery")
        except sqlglot.errors.ParseError:
            trees = []
        for tree in trees:
            if tree is None:
                continue
            for where in tree.find_all(exp.Where):
                for fn in where.find_all((exp.Cast, exp.TryCast, exp.Anonymous)):
                    cols = {c.name.upper() for c in fn.find_all(exp.Column)}
                    hit = cols.intersection(PARTITION_COLUMNS)
                    if hit:
                        errors.append(
                            f"{path.relative_to(ROOT)}: Partition column {sorted(hit)} wrapped in "
                            f"{fn.sql(dialect='bigquery')} inside WHERE."
                        )


def check_link_models(path: Path, text: str, errors: list[str]) -> None:
    """Reject OR predicates inside JOIN ON clauses."""
    if sqlglot is not None:
        try:
            trees = sqlglot.parse(strip_jinja(text), read="bigquery")
        except sqlglot.errors.ParseError:
            trees = []
        for tree in trees:
            if tree is None:
                continue
            for join in tree.find_all(exp.Join):
                on_expr = join.args.get("on")
                if on_expr is not None and any(on_expr.find_all(exp.Or)):
                    errors.append(
                        f"{path.relative_to(ROOT)}: JOIN ON contains `OR`; split into separate "
                        "equi-join `UNION ALL` branches."
                    )
                    return

    for stmt in text.split(";"):
        if OR_JOIN_RE.search(stmt):
            errors.append(
                f"{path.relative_to(ROOT)}: JOIN ON appears to contain `OR`; use separate "
                "equi-join `UNION ALL` branches."
            )
            return


def check_incremental_predicates(path: Path, text: str, errors: list[str]) -> None:
    """Require incremental_predicates on materialized='incremental' models."""
    if re.search(r"materialized\s*=\s*['\"]incremental['\"]", text):
        if "incremental_predicates" not in text:
            errors.append(
                f"{path.relative_to(ROOT)}: Incremental model is missing `incremental_predicates`."
            )


def check_contracts(errors: list[str]) -> None:
    """Verify critical boundary models enforce dbt contracts in schema YAML."""
    if yaml is None:
        return

    found_models: dict[str, dict] = {}
    for yml_path in MODELS_DIR.rglob("*.yml"):
        try:
            data = yaml.safe_load(yml_path.read_text(encoding="utf-8")) or {}
        except Exception:
            continue
        for model in data.get("models") or []:
            if isinstance(model, dict) and model.get("name"):
                found_models[model["name"]] = model

    for name in CONTRACT_MODELS:
        model = found_models.get(name)
        if not model:
            continue
        contract = (model.get("config") or {}).get("contract") or {}
        if contract.get("enforced") is not True:
            errors.append(
                f"Schema contract missing for `{name}`: set `config: {{contract: {{enforced: true}}}}`."
            )


def check_medallion_dag(errors: list[str]) -> None:
    """Enforce staging -> intermediate -> marts layer boundaries."""
    if MANIFEST_PATH.is_file():
        manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
        nodes = manifest.get("nodes", {})
        for node in nodes.values():
            if node.get("resource_type") != "model":
                continue
            rel = node.get("original_file_path", "")
            deps = node.get("depends_on", {}).get("nodes", [])
            if rel.startswith("models/marts/"):
                for dep in deps:
                    if dep.startswith("source.") or (
                        dep in nodes and nodes[dep].get("original_file_path", "").startswith("models/staging/")
                    ):
                        errors.append(f"{rel}: Marts model must not depend directly on {dep}.")
            elif rel.startswith("models/staging/"):
                for dep in deps:
                    if dep in nodes and nodes[dep].get("original_file_path", "").startswith("models/intermediate/"):
                        errors.append(f"{rel}: Staging model must not depend on intermediate model {dep}.")
        return

    # Fallback static ref/source check if target/manifest.json has not been compiled yet
    for sql_path in (MODELS_DIR / "marts").glob("*.sql"):
        text = sql_path.read_text(encoding="utf-8")
        if SOURCE_CALL_RE.search(text) or re.search(r"ref\(\s*['\"]stg_", text):
            errors.append(
                f"{sql_path.relative_to(ROOT)}: Marts model references source() or stg_* directly."
            )
    for sql_path in (MODELS_DIR / "staging").glob("*.sql"):
        text = sql_path.read_text(encoding="utf-8")
        if re.search(r"ref\(\s*['\"]int_", text):
            errors.append(
                f"{sql_path.relative_to(ROOT)}: Staging model references intermediate model `int_*`."
            )


def check_doc_test_parity(errors: list[str]) -> None:
    """Ensure every tests/*.sql file documented in docs/ actually exists on disk."""
    if not DOCS_DIR.is_dir():
        return
    for doc_path in DOCS_DIR.glob("*.md"):
        content = doc_path.read_text(encoding="utf-8")
        for match in DOC_TEST_REF_RE.findall(content):
            if not (ROOT / match).is_file():
                errors.append(
                    f"{doc_path.relative_to(ROOT)}: Documented test `{match}` does not exist on disk."
                )


def main() -> int:
    errors: list[str] = []

    if (MODELS_DIR / "staging").is_dir():
        for sql_path in sorted((MODELS_DIR / "staging").rglob("*.sql")):
            check_staging_sql(sql_path, sql_path.read_text(encoding="utf-8"), errors)

    for sql_path in sorted(MODELS_DIR.rglob("*.sql")):
        text = sql_path.read_text(encoding="utf-8")
        if sql_path.stem in LINK_MODEL_STEMS:
            check_link_models(sql_path, text, errors)
        check_incremental_predicates(sql_path, text, errors)

    check_contracts(errors)
    check_medallion_dag(errors)
    check_doc_test_parity(errors)

    if errors:
        print("Guardrail violations detected:")
        for err in errors:
            print(f" - {err}")
        return 1

    print("All dbt/BigQuery guardrails passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
```

---

## 2. Pre-Commit & CI Wiring

### `.pre-commit-config.yaml`

```yaml
repos:
  - repo: local
    hooks:
      - id: verify-guardrails
        name: Verify dbt & BigQuery Guardrails
        entry: python3 scripts/verify_guardrails.py
        language: system
        pass_filenames: false
        files: ^(models/|tests/|docs/|dbt_project\.yml)
```

### `.gitlab-ci.yml` Job Snippet

```yaml
guardrails_and_unit_tests:
  stage: test
  script:
    - python3 scripts/verify_guardrails.py
    - dbt parse --profiles-dir .
    - dbt test --profiles-dir . --select test_type:unit

warehouse_smoke_test:
  stage: test
  needs: ["guardrails_and_unit_tests"]
  script:
    - dbt run --profiles-dir . --full-refresh --vars '{"use_record_limit": true, "record_limit": 100}'
    - dbt run --profiles-dir . --vars '{"use_record_limit": true, "record_limit": 100}'
    - dbt test --profiles-dir . --vars '{"use_record_limit": true, "record_limit": 100}'
```
