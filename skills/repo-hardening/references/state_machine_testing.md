# Stateful Property Testing & Graph Invariants Reference

Use this reference for pipelines that maintain stateful assignments, survivor-ID merges, tombstone redirects, or iterative connected components.

---

## 1. Hypothesis `RuleBasedStateMachine` Template

Simulates arbitrary event arrivals, bridging events, oldest-ID survivor merges, and multi-hop redirects (`A -> B -> C -> D -> E`) to catch fixed-hop SQL truncation bugs or stale active loser IDs before shipping SQL changes.

```python
#!/usr/bin/env python3
"""Property-based state machine verifying episode merge & redirect invariants."""

from __future__ import annotations

from dataclasses import dataclass
from hypothesis import settings
from hypothesis.stateful import Bundle, RuleBasedStateMachine, invariant, rule
from hypothesis import strategies as st


@dataclass(frozen=True)
class Event:
    esk: str
    vin: str
    ts: int


class EpisodeMergeStateMachine(RuleBasedStateMachine):
    """Models incremental episode assignment, oldest-ID survival, and redirects."""

    events = Bundle("events")

    def __init__(self) -> None:
        super().__init__()
        self.next_seq = 0
        self.all_events: dict[str, Event] = {}
        self.active_assignment: dict[str, str] = {}   # esk -> issue_record_id
        self.redirects: dict[str, str] = {}           # loser_id -> survivor_id
        self.issue_inception: dict[str, int] = {}     # issue_id -> earliest event ts

    def _resolve_transitive(self, issue_id: str) -> str:
        seen: set[str] = set()
        curr = issue_id
        while curr in self.redirects:
            assert curr not in seen, f"Redirect cycle detected at {curr}"
            seen.add(curr)
            curr = self.redirects[curr]
        return curr

    @rule(
        target=events,
        vin=st.sampled_from(["VIN001", "VIN002"]),
        ts=st.integers(min_value=1, max_value=10_000),
    )
    def arrive_singleton(self, vin: str, ts: int) -> str:
        self.next_seq += 1
        esk = f"esk_{self.next_seq:04d}"
        issue_id = f"iss_{self.next_seq:04d}"
        self.all_events[esk] = Event(esk=esk, vin=vin, ts=ts)
        self.active_assignment[esk] = issue_id
        self.issue_inception[issue_id] = ts
        return esk

    @rule(a=events, b=events)
    def bridge_events(self, a: str, b: str) -> None:
        if a == b or self.all_events[a].vin != self.all_events[b].vin:
            return

        rep_a = self._resolve_transitive(self.active_assignment[a])
        rep_b = self._resolve_transitive(self.active_assignment[b])
        if rep_a == rep_b:
            return

        # Oldest-ID Survivor Rule: earliest inception timestamp, tie-broken by ID
        winner, loser = min(
            [(rep_a, rep_b), (rep_b, rep_a)],
            key=lambda pair: (self.issue_inception[pair[0]], pair[0]),
        )
        self.redirects[loser] = winner

        # Re-point all events from loser -> winner and compact existing redirects
        for esk, curr_issue in list(self.active_assignment.items()):
            if curr_issue == loser:
                self.active_assignment[esk] = winner
        for old_loser, target in list(self.redirects.items()):
            if target == loser:
                self.redirects[old_loser] = winner

    @invariant()
    def no_active_loser_ids(self) -> None:
        active_ids = set(self.active_assignment.values())
        overlap = active_ids.intersection(self.redirects.keys())
        assert not overlap, f"Retired loser IDs still active: {overlap}"

    @invariant()
    def redirects_point_to_active_roots(self) -> None:
        for loser, survivor in self.redirects.items():
            assert loser != survivor, f"Self-loop redirect on {loser}"
            assert survivor not in self.redirects, (
                f"Multi-hop uncompacted redirect {loser} -> {survivor} -> {self.redirects[survivor]}"
            )


TestEpisodeMerge = EpisodeMergeStateMachine.TestCase
TestEpisodeMerge.settings = settings(max_examples=200, stateful_step_count=40)
```

---

## 2. dbt Singular SQL Invariant Templates

### `tests/assert_components_converged.sql`
Ensures iterative label propagation (e.g. `int_event_components_08` vs `int_event_components_09`) reached a fixed point with zero unconverged nodes:

```sql
-- Fails if any linked node changed component_id on the final propagation pass
SELECT
    p9.esk,
    p8.component_id AS pass_08_component_id,
    p9.component_id AS pass_09_component_id
FROM {{ ref('int_event_components_09') }} p9
INNER JOIN {{ ref('int_event_components_08') }} p8
    ON p9.esk = p8.esk
WHERE p9.component_id != p8.component_id
```

### `tests/assert_no_redirect_cycles.sql`
Ensures `ISSUE_REDIRECT_V` has zero self-loops, zero cycles, and zero uncompacted multi-hop chains where a `survivor_issue_record_id` also appears as a `loser_issue_record_id`:

```sql
-- Fails on self-loops or uncompacted multi-hop / cyclic redirects
SELECT
    r1.loser_issue_record_id,
    r1.survivor_issue_record_id
FROM {{ ref('ISSUE_REDIRECT_V') }} r1
LEFT JOIN {{ ref('ISSUE_REDIRECT_V') }} r2
    ON r1.survivor_issue_record_id = r2.loser_issue_record_id
WHERE r1.loser_issue_record_id = r1.survivor_issue_record_id
   OR r2.loser_issue_record_id IS NOT NULL
```
