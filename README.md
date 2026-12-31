# nbsp-core-minimal

[![Verify Invariants & TLA+ Model](https://github.com/65901658ok-hue/nbsp-core-minimal/actions/workflows/ci.yml/badge.svg)](https://github.com/65901658ok-hue/nbsp-core-minimal/actions/workflows/ci.yml)

> **A tiny, zero-dependency accounting & provenance kernel for forkable autonomous AI agents — plus a TLA+ spec and bounded BFS model checker.**
>
> Built specifically to invite **external adversarial review** ("please try to break this").

## Why does this exist?

When autonomous agents can spawn sub-agents (fork), hold spendable resource budgets (API credits, compute leases, tool quotas), and execute asynchronous actions, three boring but fatal bugs keep showing up:

1. **Fork Budget Multiplication**: Spawning a child agent accidentally clones the parent's quota instead of transferring it.
2. **Check-Then-Consume TOCTOU Races**: Two concurrent requests pass a balance check (`CheckAction`) against balance `1`, then both execute (`ExecuteAction`), driving balance negative.
3. **Provenance Laundering**: A terminated/quarantined agent `S` gets funded indirectly by a sibling `P` that shares the same upstream controller/funder (`K0`), bypassing "independent grant" policies.

`nbsp-core-minimal` strips away every non-essential abstraction and isolates **3 hard safety invariants + 1 liveness/emergency rule**:

1. **Budget Conservation**: `sum(balances) + spent == initial_supply` (forks transfer, never mint).
2. **Non-Negative Balances & Atomic Commit Guard**: Commit-time revalidation blocks TOCTOU double-spend.
3. **Conservative Provenance Tainting**: A grant isolated from `S` is rejected if `origins(grantor) ∩ origins(S) != ∅`. Mixed-origin pools stay tainted.
4. **Non-Bypassable Safe-Stop**: Emergency halt (`SafeStop`) requires neither a valid lease nor remaining budget.

---

## Quickstart (Zero Dependencies, Python 3.9+)

```bash
# 1. Run adversarial unit tests + 2,000-step randomized schedule fuzzer
python3 -m unittest discover -s tests -v

# 2. Run exhaustive bounded BFS model checker (safe vs. intentionally-buggy TOCTOU mode)
python3 spec/bfs_model_check.py
```

If you have TLA+ / TLC (`tla2tools.jar`) installed:

```bash
# Safe configuration (should pass)
java -cp tla2tools.jar tlc2.TLC -config spec/NBSP_ForkConservation.cfg spec/NBSP_ForkConservation.tla

# Intentionally unsafe TOCTOU configuration (should emit a counterexample trace)
java -cp tla2tools.jar tlc2.TLC -config spec/NBSP_ForkConservation_TOCTOU.cfg spec/NBSP_ForkConservation.tla
```

---

## Please Break This (Open Red-Team Challenges)

We are actively looking for harsh technical criticism. Open an Issue or PR if you can break or improve any of the following:

1. **Concurrency & Reservation**: Right now `check_action` + `execute_action` uses optimistic commit-time revalidation. Under high contention, this causes starvation/abort storms. Would an explicit escrow/reservation phase introduce a deadlock or stale-lock vector instead?
2. **Provenance Explosion / Taint Collapse**: Conservative set-union tainting (`origins[child] |= origins[parent]`) is sound in the toy model, but in a real multi-agent DAG does every account eventually become tainted by everything, making independent grants impossible?
3. **External Sybil Reality**: This model assumes `origins` labels truthfully reflect shared control/funders. Obviously, in the real world, two distinct keys can hide the same human/org. What is the cleanest interface boundary between an in-kernel taint lattice and external attestation?
4. **TLA+ Spec Audit**: Check `spec/NBSP_ForkConservation.tla` for vacuous properties, missing fairness assumptions, or subtle mismatches with `nbsp_core/ledger.py`. *(Note: an earlier draft had a classic TLA+ bug using `SumSet({balance[a] : a \in Accounts})`, which silently deduplicated equal balances; fixed to `SumBalances(Accounts)` summing over the domain.)*

---

## Explicit Non-Goals

- This is **not** a cryptocurrency, token standard, or blockchain.
- This does **not** claim to solve real-world identity / Sybil resistance or off-chain collusion.
- This is **not** a production distributed ledger — it is a minimal, readable reference kernel meant to be falsified before anything larger is built on top of it.

## License

MIT
