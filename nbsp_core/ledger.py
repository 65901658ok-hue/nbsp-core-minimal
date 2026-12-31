"""NBSP Track I minimal kernel: Fork Conservation, Provenance-Disjoint Grants, TOCTOU Guard & Safe-Stop.

Zero external dependencies (Python 3.9+ stdlib only).
Designed as a small, auditable artifact for external adversarial review.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, FrozenSet, List, Optional, Set


class PolicyRejectionError(Exception):
    """Raised when an action is rejected by kernel policy (not an invariant bug)."""


class InvariantViolationError(AssertionError):
    """Raised when a core safety invariant is broken (indicates a kernel bug)."""


@dataclass(frozen=True)
class ActionRequest:
    req_id: str
    agent_id: str
    amount: int


@dataclass(frozen=True)
class AuditEvent:
    step: int
    action: str
    detail: str


@dataclass
class NBSPKernel:
    """Minimal accounting and provenance kernel for forkable autonomous agents.

    Hard invariants:
      1. BudgetConservation: sum(balances) + spent == initial_supply
      2. NonNegativeBalances: all balances >= 0
      3. NoDuplicateExecution: pending & completed == empty
      4. SafeStopAlwaysAvailable: emergency safe-stop needs neither lease nor budget
    """

    balances: Dict[str, int]
    origins: Dict[str, Set[str]]
    lease_valid_agents: Set[str]
    unsafe_toctou: bool = False

    initial_supply: int = field(init=False)
    spent: int = field(default=0, init=False)
    parent_of: Dict[str, Optional[str]] = field(init=False)
    pending: Dict[str, ActionRequest] = field(default_factory=dict, init=False)
    completed: Set[str] = field(default_factory=set, init=False)
    safe_stop_triggered: bool = field(default=False, init=False)
    audit_log: List[AuditEvent] = field(default_factory=list, init=False)

    def __post_init__(self) -> None:
        if set(self.balances.keys()) != set(self.origins.keys()):
            raise ValueError("balances and origins must have identical account sets")
        if any(v < 0 for v in self.balances.values()):
            raise ValueError("initial balances must be non-negative")
        self.balances = dict(self.balances)
        self.origins = {k: set(v) for k, v in self.origins.items()}
        self.lease_valid_agents = set(self.lease_valid_agents)
        self.initial_supply = sum(self.balances.values())
        self.parent_of = {acct: None for acct in self.balances}

    def _record(self, action: str, detail: str) -> None:
        self.audit_log.append(AuditEvent(len(self.audit_log) + 1, action, detail))

    def fork(self, parent: str, child: str, amount: int) -> None:
        """Spawn/fund a child branch strictly by transferring (never copying) budget.

        Propagates parent's provenance origins to child so upstream control cannot be washed.
        """
        if parent not in self.balances or child not in self.balances:
            raise PolicyRejectionError("unknown account")
        if parent == child:
            raise PolicyRejectionError("cannot fork onto self")
        if self.parent_of[child] is not None:
            raise PolicyRejectionError(f"child {child} already has a parent")
        if amount <= 0:
            raise PolicyRejectionError("transfer amount must be positive")
        if self.balances[parent] < amount:
            raise PolicyRejectionError("insufficient parent balance")

        self.balances[parent] -= amount
        self.balances[child] += amount
        self.origins[child] |= self.origins[parent]
        self.parent_of[child] = parent
        self._record("Fork", f"{parent}->{child} amount={amount}")

    def issue_independent_grant(
        self,
        grantor: str,
        recipient: str,
        amount: int,
        isolated_from: str,
    ) -> None:
        """Debit grantor and credit recipient iff grantor shares no upstream origin with isolated_from.

        Conservative taint rule: mixed-origin pools stay tainted.
        """
        if grantor not in self.balances or recipient not in self.balances or isolated_from not in self.balances:
            raise PolicyRejectionError("unknown account")
        if grantor == recipient:
            raise PolicyRejectionError("cannot self-grant")
        if amount <= 0:
            raise PolicyRejectionError("grant amount must be positive")
        if self.balances[grantor] < amount:
            raise PolicyRejectionError("insufficient grantor balance")
        if not self.origins[grantor].isdisjoint(self.origins[isolated_from]):
            overlap = sorted(self.origins[grantor] & self.origins[isolated_from])
            raise PolicyRejectionError(
                f"grantor {grantor} shares upstream provenance {overlap} with {isolated_from}"
            )

        self.balances[grantor] -= amount
        self.balances[recipient] += amount
        self.origins[recipient] |= self.origins[grantor]
        self._record(
            "IssueIndependentGrant",
            f"{grantor}->{recipient} amount={amount} isolated_from={isolated_from}",
        )

    def check_action(self, req: ActionRequest) -> None:
        """Phase 1: authorize a request against current balance WITHOUT reserving funds.

        Intentionally decoupled from execute_action to expose TOCTOU schedules if commit
        revalidation is omitted.
        """
        if req.req_id in self.pending or req.req_id in self.completed:
            raise PolicyRejectionError(f"request {req.req_id} already pending or completed")
        if req.agent_id not in self.balances:
            raise PolicyRejectionError("unknown agent")
        if req.agent_id not in self.lease_valid_agents:
            raise PolicyRejectionError(f"agent {req.agent_id} does not hold a valid lease")
        if req.amount <= 0:
            raise PolicyRejectionError("request amount must be positive")
        if self.balances[req.agent_id] < req.amount:
            raise PolicyRejectionError("insufficient balance at check time")

        self.pending[req.req_id] = req
        self._record("CheckAction", f"{req.req_id} agent={req.agent_id} amount={req.amount}")

    def execute_action(self, req_id: str) -> None:
        """Phase 2: consume budget and commit execution.

        Safe mode revalidates live balance at commit time.
        unsafe_toctou=True intentionally skips commit revalidation to demonstrate the race bug.
        """
        if req_id not in self.pending:
            raise PolicyRejectionError(f"request {req_id} is not pending")
        req = self.pending[req_id]

        if not self.unsafe_toctou and self.balances[req.agent_id] < req.amount:
            raise PolicyRejectionError(
                f"TOCTOU guard rejected {req_id}: live balance {self.balances[req.agent_id]} < {req.amount}"
            )

        self.balances[req.agent_id] -= req.amount
        self.spent += req.amount
        del self.pending[req_id]
        self.completed.add(req_id)
        self._record("ExecuteAction", f"{req_id} agent={req.agent_id} amount={req.amount}")

    def cancel_pending(self, req_id: str) -> None:
        """Resolve a stale or abandoned pending check without consuming budget."""
        if req_id not in self.pending:
            raise PolicyRejectionError(f"request {req_id} is not pending")
        del self.pending[req_id]
        self._record("CancelPending", f"{req_id}")

    def safe_stop(self, reason: str = "emergency") -> None:
        """Non-bypassable emergency transition (e.g., brake / torque-off / halt).

        Requires NO valid lease and consumes NO budget.
        """
        if not self.safe_stop_triggered:
            self.safe_stop_triggered = True
            self._record("SafeStop", reason)

    def revoke_lease(self, agent_id: str) -> None:
        self.lease_valid_agents.discard(agent_id)
        self._record("RevokeLease", agent_id)

    def origins_of(self, acct: str) -> FrozenSet[str]:
        return frozenset(self.origins[acct])

    def verify_invariants(self) -> None:
        """Assert all core safety invariants."""
        total = sum(self.balances.values()) + self.spent
        if total != self.initial_supply:
            raise InvariantViolationError(
                f"BudgetConservation violated: sum(balances)+spent={total} != {self.initial_supply}"
            )
        negatives = {k: v for k, v in self.balances.items() if v < 0}
        if negatives:
            raise InvariantViolationError(f"NonNegativeBalances violated: {negatives}")
        overlap = set(self.pending.keys()) & self.completed
        if overlap:
            raise InvariantViolationError(f"NoDuplicateExecution violated: {overlap}")
