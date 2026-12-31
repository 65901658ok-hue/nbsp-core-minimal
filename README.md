# nbsp-core-minimal

[![Verify Invariants & TLA+ Model](https://github.com/65901658ok-hue/nbsp-core-minimal/actions/workflows/ci.yml/badge.svg)](https://github.com/65901658ok-hue/nbsp-core-minimal/actions/workflows/ci.yml)

> **A tiny, zero-dependency accounting & provenance kernel, runnable OpenAI/MCP budget-conservation HTTP proxy, TLA+ spec, and bounded BFS model checker for forkable autonomous AI agents.**
>
> Built specifically to invite **external adversarial review** ("please try to break this").

## Why does this exist?

When autonomous agents can spawn sub-agents (fork), hold spendable resource budgets (API credits, compute leases, tool quotas), and execute asynchronous actions, three boring but fatal bugs keep showing up:

1. **Fork Budget Multiplication**: Spawning a child agent accidentally clones the parent's quota instead of transferring it.
2. **Check-Then-Consume TOCTOU Races**: Two concurrent requests pass a balance check (`CheckAction`) against balance `1`, then both execute (`ExecuteAction`), driving balance negative.
3. **Provenance Laundering**: A terminated/quarantined agent `S` gets funded indirectly by a sibling `P` that shares the same upstream controller/funder (`K0`), bypassing "independent grant" policies.

`nbsp-core-minimal` strips away every non-essential abstraction and isolates **3 hard safety invariants + 1 liveness/emergency rule**:

1. **Budget Conservation**: `sum(balances) + spent == initial_supply` (forks transfer, never mint).
2. **Non-Negative Balances & Atomic Commit Guard**: Commit-time revalidation / atomic check-and-debit blocks TOCTOU double-spend.
3. **Conservative Provenance Tainting**: A grant isolated from `S` is rejected if `origins(grantor) ∩ origins(S) != ∅`. Mixed-origin pools stay tainted.
4. **Non-Bypassable Safe-Stop**: Emergency halt (`SafeStop`) requires neither a valid lease nor remaining budget.

---

## Quickstart (Zero Dependencies, Python 3.9+)

```bash
# 1. Run kernel + HTTP proxy concurrency tests + 2,000-step randomized schedule fuzzer
python3 -m unittest discover -s tests -v

# 2. Run exhaustive bounded BFS model checker (safe vs. intentionally-buggy TOCTOU mode)
python3 spec/bfs_model_check.py
```

If you have TLA+ / TLC (`tla2tools.jar`) installed:

```bash
# Safe configuration (should pass)
java -cp tla2tools.jar tlc2.TLC -deadlock -config spec/NBSP_ForkConservation.cfg spec/NBSP_ForkConservation.tla

# Intentionally unsafe TOCTOU configuration (should emit a counterexample trace)
java -cp tla2tools.jar tlc2.TLC -deadlock -config spec/NBSP_ForkConservation_TOCTOU.cfg spec/NBSP_ForkConservation.tla
```

---

## Live Budget Conservation & SafeStop HTTP Proxy (OpenAI / MCP)

`nbsp_core/proxy.py` wraps the unchanged 204-line `NBSPKernel` in a zero-dependency, multi-threaded HTTP proxy (`ThreadingHTTPServer`) for OpenAI-compatible `/v1/*` calls and MCP JSON-RPC `/mcp` tool calls.

```bash
# Local mock mode (no API key required)
python3 -m nbsp_core.proxy --port 8787 --supply 100

# Or forward to a real upstream LLM / MCP HTTP endpoint
python3 -m nbsp_core.proxy --port 8787 --supply 100 --upstream https://api.openai.com

# Intentionally reproduce live concurrent HTTP TOCTOU double-spends
python3 -m nbsp_core.proxy --port 8787 --supply 1 --unsafe-toctou
```

Example workflow:

```bash
# 1. Fork budget strictly from ROOT -> worker-1 (transfers 2, never clones)
curl -s -X POST http://127.0.0.1:8787/nbsp/fork \
  -H 'Content-Type: application/json' \
  -d '{"parent":"ROOT","child":"worker-1","amount":2}'

# 2. Call OpenAI-compatible endpoint (charges 1 from worker-1)
curl -s -X POST http://127.0.0.1:8787/v1/chat/completions \
  -H 'Content-Type: application/json' \
  -H 'X-NBSP-Agent: worker-1' \
  -H 'X-NBSP-Cost: 1' \
  -d '{"model":"gpt-4o-mini","messages":[{"role":"user","content":"hello"}]}'

# 3. Call MCP JSON-RPC tool endpoint (charges 1 from worker-1)
curl -s -X POST http://127.0.0.1:8787/mcp \
  -H 'Content-Type: application/json' \
  -H 'X-NBSP-Agent: worker-1' \
  -H 'X-NBSP-Cost: 1' \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"search"}}'

# 4. Third call fails closed with HTTP 402 (insufficient budget)
# 5. Inspect live invariant status
curl -s http://127.0.0.1:8787/nbsp/status

# 6. Trigger non-bypassable SafeStop (requires no lease or remaining balance; blocks /v1/* and /mcp with HTTP 503)
curl -s -X POST http://127.0.0.1:8787/nbsp/safe-stop \
  -H 'Content-Type: application/json' \
  -d '{"reason":"operator_halt"}'
```

Control-plane endpoints: `GET /nbsp/status`, `POST /nbsp/fork`, `POST /nbsp/grant`, `POST /nbsp/revoke-lease`, `POST /nbsp/safe-stop`.

In `tests/test_proxy.py`, a 10-thread concurrent HTTP burst against a 50ms-delayed mock upstream with balance `2` yields **exactly 2 HTTP `200`s, 8 HTTP `402`s, and 2 upstream calls** in safe mode — while `unsafe_toctou=True` reliably reproduces a live HTTP overdraw (`balance < 0`).

---

## Prior Art & Theoretical Positioning

NBSP does not pretend to invent distributed systems primitives from scratch. Here is how each mechanism maps to established CS literature:

| NBSP Mechanism | Closest Prior Art |
|---|---|
| Fork budget transfer (never clone) | **Object-Capability (OCap) attenuation** |
| Conservative origin tainting (`origins[c] \|= origins[p]`) | **Information Flow Control (IFC / Taint Lattice)** |
| Check/execute split vs. atomic guard | **Optimistic Concurrency Control (OCC) vs. Escrow / Pessimistic Reservation** |
| Independent witness / non-self-attestation (`A99`, `A113b`) | **Byzantine / Non-Self-Attesting Quorums** |

**What NBSP adds:** unifying these invariants specifically for **forkable, lease-bounded autonomous agents** with a **non-bypassable `SafeStop`**, runnable directly against OpenAI/MCP traffic, plus explicit **Tier 2 (multi-AI self-audit) vs. Tier 3 (independent human review) honesty (`A113b`)** — the exact reason this repo exists to be falsified externally.

---

## Please Break This (Open Red-Team Challenges)

We are actively looking for harsh technical criticism. Open an Issue or PR if you can break or improve any of the following:

1. **Concurrency & Reservation**: In `nbsp_core/ledger.py`, `check_action` + `execute_action` uses optimistic commit-time revalidation; in `nbsp_core/proxy.py`, safe mode uses an atomic lock + upfront debit before forwarding. For real variable-cost LLM calls (where token cost is only known *after* completion), how should upfront max-cost escrow + refund handle crashed workers and stale holds?
2. **Provenance Explosion / Taint Collapse**: Conservative set-union tainting (`origins[child] |= origins[parent]`) is sound in the toy model, but in a real multi-agent DAG does every account eventually become tainted by everything, making independent grants impossible?
3. **External Sybil Reality**: This model assumes `origins` labels truthfully reflect shared control/funders. Obviously, in the real world, two distinct keys can hide the same human/org. What is the cleanest interface boundary between an in-kernel taint lattice and external attestation?
4. **TLA+ Spec Audit**: Check `spec/NBSP_ForkConservation.tla` for vacuous properties, missing fairness assumptions, or subtle mismatches with `nbsp_core/ledger.py`. *(Note: an earlier draft had a classic TLA+ bug using `SumSet({balance[a] : a \in Accounts})`, which silently deduplicated equal balances; fixed to `SumBalances(Accounts)` summing over the domain.)*

---

## Explicit Non-Goals

- This is **not** a cryptocurrency, token standard, or blockchain.
- This does **not** claim to solve real-world identity / Sybil resistance or off-chain collusion.
- This is **not** a production distributed ledger — it is a minimal, readable reference kernel and local budget-guard proxy meant to be falsified before anything larger is built on top of it.

## License

MIT
