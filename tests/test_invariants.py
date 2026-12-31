"""Adversarial test suite for NBSP Track I invariants (stdlib unittest, zero dependencies)."""

from __future__ import annotations

import random
import unittest

from nbsp_core import (
    ActionRequest,
    InvariantViolationError,
    NBSPKernel,
    PolicyRejectionError,
)


def make_default_kernel(unsafe_toctou: bool = False) -> NBSPKernel:
    return NBSPKernel(
        balances={"ROOT": 1, "S": 1, "P": 1, "C1": 0, "C2": 0, "X": 2},
        origins={
            "ROOT": {"KROOT"},
            "S": {"K0"},
            "P": {"K0"},  # Shares upstream origin K0 with S
            "C1": {"K1"},
            "C2": {"K2"},
            "X": {"KX"},  # Disjoint upstream origin
        },
        lease_valid_agents={"S"},
        unsafe_toctou=unsafe_toctou,
    )


class TestNBSPInvariants(unittest.TestCase):
    def test_fork_transfers_budget_and_propagates_provenance(self) -> None:
        k = make_default_kernel()
        k.fork("S", "C1", 1)
        self.assertEqual(k.balances["S"], 0)
        self.assertEqual(k.balances["C1"], 1)
        self.assertIn("K0", k.origins_of("C1"))
        k.verify_invariants()

        # Cannot fork twice onto the same child
        with self.assertRaises(PolicyRejectionError):
            k.fork("P", "C1", 1)

    def test_common_upstream_grant_laundering_blocked(self) -> None:
        k = make_default_kernel()
        # P shares K0 with S -> rejected
        with self.assertRaises(PolicyRejectionError):
            k.issue_independent_grant("P", "C1", 1, isolated_from="S")
        # X has disjoint origin KX -> allowed
        k.issue_independent_grant("X", "C1", 1, isolated_from="S")
        self.assertEqual(k.balances["C1"], 1)
        self.assertIn("KX", k.origins_of("C1"))
        k.verify_invariants()

    def test_mixed_origin_pool_remains_tainted(self) -> None:
        k = make_default_kernel()
        # C1 receives clean grant from X AND fork from P (which shares K0 with S)
        k.issue_independent_grant("X", "C1", 1, isolated_from="S")
        k.fork("P", "C1", 1)
        # C1 is now mixed-origin (K1, KX, K0) -> cannot issue independent grant isolated from S
        with self.assertRaises(PolicyRejectionError):
            k.issue_independent_grant("C1", "C2", 1, isolated_from="S")
        k.verify_invariants()

    def test_toctou_dual_check_blocked_in_safe_mode(self) -> None:
        k = make_default_kernel(unsafe_toctou=False)
        k.check_action(ActionRequest("r1", "S", 1))
        k.check_action(ActionRequest("r2", "S", 1))

        k.execute_action("r1")
        self.assertEqual(k.balances["S"], 0)
        self.assertEqual(k.spent, 1)

        # Second execution MUST be rejected at commit time
        with self.assertRaises(PolicyRejectionError):
            k.execute_action("r2")

        # Stale pending check can be cleanly cancelled
        k.cancel_pending("r2")
        self.assertEqual(k.pending, {})
        k.verify_invariants()

    def test_toctou_dual_check_reproduces_violation_in_unsafe_mode(self) -> None:
        k = make_default_kernel(unsafe_toctou=True)
        k.check_action(ActionRequest("r1", "S", 1))
        k.check_action(ActionRequest("r2", "S", 1))
        k.execute_action("r1")
        k.execute_action("r2")  # Overdraws S to -1

        with self.assertRaises(InvariantViolationError):
            k.verify_invariants()

    def test_safe_stop_available_with_zero_balance_and_no_lease(self) -> None:
        k = make_default_kernel()
        k.fork("S", "C1", 1)  # S balance is now 0
        k.revoke_lease("S")   # Lease revoked
        k.safe_stop("operator_halt")
        self.assertTrue(k.safe_stop_triggered)
        self.assertEqual(k.spent, 0)
        k.verify_invariants()

    def test_randomized_adversarial_fuzz_2000_steps(self) -> None:
        rng = random.Random(20261231)
        for trial in range(40):
            k = make_default_kernel(unsafe_toctou=False)
            accounts = list(k.balances.keys())
            req_counter = 0
            for _ in range(50):
                op = rng.choice(["fork", "grant", "check", "exec", "cancel", "safe_stop"])
                try:
                    if op == "fork":
                        k.fork(rng.choice(["S", "P"]), rng.choice(["C1", "C2"]), rng.choice([1, 2]))
                    elif op == "grant":
                        k.issue_independent_grant(
                            rng.choice(accounts),
                            rng.choice(["C1", "C2"]),
                            rng.choice([1, 2]),
                            isolated_from="S",
                        )
                    elif op == "check":
                        req_counter += 1
                        k.check_action(ActionRequest(f"r{trial}_{req_counter}", "S", 1))
                    elif op == "exec" and k.pending:
                        k.execute_action(rng.choice(list(k.pending.keys())))
                    elif op == "cancel" and k.pending:
                        k.cancel_pending(rng.choice(list(k.pending.keys())))
                    elif op == "safe_stop":
                        k.safe_stop("fuzz_halt")
                except PolicyRejectionError:
                    pass
                k.verify_invariants()


if __name__ == "__main__":
    unittest.main(verbosity=2)
