"""Exhaustive bounded BFS state-space checker mirroring spec/NBSP_ForkConservation.tla.

Run without needing Java/TLC:
    python3 spec/bfs_model_check.py
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from typing import Dict, FrozenSet, Iterator, List, Optional, Tuple

ACCTS = ("ROOT", "S", "P", "C1", "C2", "X")
IDX = {a: i for i, a in enumerate(ACCTS)}
REQS = ("r1", "r2")
REQ_AGENT = {"r1": "S", "r2": "S"}
REQ_AMOUNT = {"r1": 1, "r2": 1}
INITIAL_BAL = (1, 1, 1, 0, 0, 2)  # Fixed genesis supply = 5
INITIAL_ORIGINS = (
    frozenset({"KROOT"}),
    frozenset({"K0"}),
    frozenset({"K0"}),
    frozenset({"K1"}),
    frozenset({"K2"}),
    frozenset({"KX"}),
)


@dataclass(frozen=True)
class State:
    bal: Tuple[int, ...]
    spent: int
    origins: Tuple[FrozenSet[str], ...]
    parent: Tuple[Optional[int], ...]
    pending: FrozenSet[str]
    completed: FrozenSet[str]
    safe_stop: bool


INIT = State(
    INITIAL_BAL,
    0,
    INITIAL_ORIGINS,
    (None,) * len(ACCTS),
    frozenset(),
    frozenset(),
    False,
)


def transitions(s: State, unsafe: bool = False) -> Iterator[Tuple[str, State]]:
    for p in (IDX["S"], IDX["P"]):
        for c in (IDX["C1"], IDX["C2"]):
            if p == c or s.parent[c] is not None:
                continue
            for n in (1, 2):
                if s.bal[p] >= n:
                    b = list(s.bal)
                    b[p] -= n
                    b[c] += n
                    o = list(s.origins)
                    o[c] = o[c] | o[p]
                    par = list(s.parent)
                    par[c] = p
                    yield (
                        f"Fork({ACCTS[p]}->{ACCTS[c]}, {n})",
                        State(tuple(b), s.spent, tuple(o), tuple(par), s.pending, s.completed, s.safe_stop),
                    )

    for g in range(len(ACCTS)):
        for r in (IDX["C1"], IDX["C2"]):
            if g == r or not s.origins[g].isdisjoint(s.origins[IDX["S"]]):
                continue
            for n in (1, 2):
                if s.bal[g] >= n:
                    b = list(s.bal)
                    b[g] -= n
                    b[r] += n
                    o = list(s.origins)
                    o[r] = o[r] | o[g]
                    yield (
                        f"Grant({ACCTS[g]}->{ACCTS[r]}, {n})",
                        State(tuple(b), s.spent, tuple(o), s.parent, s.pending, s.completed, s.safe_stop),
                    )

    for req in REQS:
        if req not in s.pending and req not in s.completed and s.bal[IDX[REQ_AGENT[req]]] >= REQ_AMOUNT[req]:
            yield (
                f"Check({req})",
                State(s.bal, s.spent, s.origins, s.parent, s.pending | {req}, s.completed, s.safe_stop),
            )

    for req in sorted(s.pending):
        a = IDX[REQ_AGENT[req]]
        n = REQ_AMOUNT[req]
        if unsafe or s.bal[a] >= n:
            b = list(s.bal)
            b[a] -= n
            yield (
                f"Execute({req})",
                State(tuple(b), s.spent + n, s.origins, s.parent, s.pending - {req}, s.completed | {req}, s.safe_stop),
            )
        yield (
            f"Cancel({req})",
            State(s.bal, s.spent, s.origins, s.parent, s.pending - {req}, s.completed, s.safe_stop),
        )

    if not s.safe_stop:
        yield ("SafeStop", State(s.bal, s.spent, s.origins, s.parent, s.pending, s.completed, True))


def check(unsafe: bool = False, max_states: int = 500_000) -> Dict[str, object]:
    q = deque([INIT])
    pred: Dict[State, Optional[State]] = {INIT: None}
    via: Dict[State, str] = {}
    while q:
        s = q.popleft()
        if sum(s.bal) + s.spent != 5:
            return _fail("BudgetConservation", s, pred, via)
        if any(x < 0 for x in s.bal):
            return _fail("NonNegativeBalances", s, pred, via)
        if s.completed & s.pending:
            return _fail("NoDuplicateExecution", s, pred, via)
        for act, t in transitions(s, unsafe):
            if t not in pred:
                pred[t] = s
                via[t] = act
                q.append(t)
                if len(pred) > max_states:
                    return {"status": "state_cap", "states": len(pred)}
    return {"status": "pass", "states": len(pred)}


def _fail(
    invariant: str,
    bad: State,
    pred: Dict[State, Optional[State]],
    via: Dict[State, str],
) -> Dict[str, object]:
    trace: List[Tuple[str, State]] = []
    cur: Optional[State] = bad
    while cur is not None and pred[cur] is not None:
        trace.append((via[cur], cur))
        cur = pred[cur]
    trace.reverse()
    return {"status": "violation", "invariant": invariant, "states": len(pred), "trace": trace}


if __name__ == "__main__":
    safe_res = check(unsafe=False)
    unsafe_res = check(unsafe=True)
    print("SAFE MODEL  :", safe_res)
    print("UNSAFE MODEL:", {k: v for k, v in unsafe_res.items() if k != "trace"})
    if unsafe_res.get("trace"):
        print("TOCTOU COUNTEREXAMPLE TRACE:")
        for step, (act, st) in enumerate(unsafe_res["trace"], 1):
            print(f"  {step}. {act} -> balance[S]={st.bal[IDX['S']]}, spent={st.spent}, pending={sorted(st.pending)}")
