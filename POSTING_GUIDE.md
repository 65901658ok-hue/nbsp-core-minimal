# Open-Source Launch & Red-Team Posting Guide (Show HN / Reddit / V2EX)

Repo: `https://github.com/65901658ok-hue/nbsp-core-minimal`

---

## 1. Hacker News (Show HN)

**URL**: `https://github.com/65901658ok-hue/nbsp-core-minimal`

**Title (75 chars, fits HN's 80-char limit)**:
```
Show HN: Zero-dep Python + TLA+ budget kernel & LLM/MCP proxy for AI agents
```

**First comment (post immediately after submitting the URL)**:
```
Hi HN,

When autonomous AI agents can fork sub-agents, spend finite API/tool budgets, and execute async calls, three boring bugs keep showing up:

1. Fork budget cloning: spawning a child accidentally copies parent quota instead of transferring it.
2. Check-then-consume TOCTOU races: concurrent requests pass a balance check against balance 1, then both execute and overdraw.
3. Provenance laundering: a quarantined agent S gets indirectly funded via a sibling P sharing the same upstream origin/funder (K0).

I stripped a long spec draft down to a zero-dependency Python stdlib package:
- A 204-line reference kernel (`nbsp_core/ledger.py`) enforcing budget conservation, atomic commit validation, conservative provenance tainting, and a non-bypassable SafeStop (needs neither lease nor balance).
- A runnable OpenAI-compatible (`/v1/*`) and MCP (`/mcp`) HTTP budget-conservation proxy (`nbsp_core/proxy.py`). In tests, a 10-thread burst against balance 2 with a 50ms-delayed mock upstream yields exactly 2 HTTP 200s, 8 HTTP 402s, and 2 upstream calls in safe mode — while `--unsafe-toctou` deterministically reproduces live HTTP overdraw.
- A TLA+ spec checked in GitHub Actions CI with TLC (both safe pass & expected unsafe counterexample) plus a pure-Python bounded BFS checker (7,040 reachable states, 0 violations; finds a 3-step TOCTOU exploit in 1,208 states when unsafe).

Note on prior art: these map cleanly to OCap attenuation, IFC taint lattices, OCC vs. escrow, and non-self-attesting quorums. The specific reason I'm posting this is my own A113b rule ("multi-AI debates under one human operator ≠ independent review") — I want harsh Tier 3 human criticism.

What I'd most like torn apart:
1. For variable-cost LLM calls (cost only known after completion), how would you structure max-cost escrow + refund + crash recovery without stale locks?
2. Does conservative set-union tainting inevitably collapse into "everything taints everything" in real multi-agent DAGs?
3. Where should the minimal boundary sit between an in-kernel taint lattice and external Sybil-resistant attestation?
4. Any vacuous properties, fairness gaps, or mismatches in `spec/NBSP_ForkConservation.tla`?

Harsh criticism is much more useful than polite feedback.
```

---

## 2. Reddit (`r/formalmethods` & `r/AI_Agents`)

**Title (`r/formalmethods`)**:
```
Trying to falsify a minimal AI agent budget & provenance kernel (Python + TLA+ + live HTTP TOCTOU proxy)
```

**Title (`r/AI_Agents`)**:
```
Built a zero-dep OpenAI/MCP budget-conservation & SafeStop proxy backed by a 204-line Python kernel + TLA+ spec (please break it)
```

**Body**:
```
When autonomous AI agents can fork sub-agents and spend finite quotas asynchronously, three bugs keep biting:

1. **Fork budget cloning** instead of strict transfer (`sum(balances) + spent == initial_supply`).
2. **TOCTOU double-spend** between balance check and consumption under concurrent calls.
3. **Provenance laundering** where an isolated agent gets funded via a sibling sharing the same upstream controller.

I stripped everything down to a zero-dependency Python 3.9+ repo:
https://github.com/65901658ok-hue/nbsp-core-minimal

What's inside:
- `nbsp_core/ledger.py`: 204-line reference kernel with budget conservation, commit-time revalidation, conservative provenance tainting, and a non-bypassable `SafeStop` (works with 0 balance and revoked leases).
- `nbsp_core/proxy.py`: runnable HTTP proxy for OpenAI-compatible `/v1/*` and MCP `/mcp` calls (`python3 -m nbsp_core.proxy --port 8787 --supply 100`). Safe mode passes a 10-thread burst test against balance 2 with 2× HTTP 200 / 8× HTTP 402 / 2 upstream calls; `--unsafe-toctou` reliably reproduces a live HTTP overdraw.
- `spec/NBSP_ForkConservation.tla`: TLA+ spec run in CI with TLC (plus a pure-Python BFS checker: 7,040 states pass in safe mode, 3-step TOCTOU counterexample in 1,208 states when unsafe).

These concepts clearly map to prior art (OCap attenuation, IFC taint lattices, OCC vs. escrow, non-self-attesting quorums). We stopped trusting multi-AI self-review (our own A113b rule) and are actively looking for human red-teaming:
1. Best escrow/refund pattern for variable-cost LLM calls when workers crash mid-flight?
2. Does set-union tainting collapse into full-graph taint explosion in real multi-agent DAGs?
3. Any subtle bugs or vacuous properties in `spec/NBSP_ForkConservation.tla`?

Issues & PRs very welcome — harsh criticism beats polite feedback.
```

---

## 3. V2EX（分享创造 `create` 节点）

**标题**:
```
写了个零依赖的 AI Agent / MCP 预算守恒与 SafeStop 代理（附 200 行 Python 内核 + TLA+ 规约），求各位狠狠挑刺
```

**正文**:
```
最近在做多 Agent 预算与问责边界时，反复撞到三个很现实的工程 Bug：
1. 子 Agent 分叉（Fork）时配额被误复制而不是划转，导致总预算凭空膨胀；
2. 检查余额和实际扣费异步分离导致的 TOCTOU 并发双花；
3. 被隔离的 Agent 通过共享同一上游控制者的兄弟节点“洗白”拿资助。

以前总爱写长篇规范，后来自己立了条规矩：同一人类编排下的多 AI 互审不算独立审查，纯属自嗨。干脆把废话全删掉，抽了最硬的 3 条不变量 + 无视余额/租约的紧急 SafeStop，做成一个零依赖的 Python 项目丢上 GitHub 求真实人类毒打：

https://github.com/65901658ok-hue/nbsp-core-minimal

仓库里有什么（纯 Python 3.9+ 标准库，1 秒跑完）：
- `nbsp_core/ledger.py`：204 行形式化参考内核
- `nbsp_core/proxy.py`：可直接运行的 OpenAI `/v1/*` 和 MCP `/mcp` 预算守恒与熔断 HTTP 代理。单测里用 10 线程并发打向余额为 2、延迟 50ms 的模拟上游：安全模式精确返回 2 次 200、8 次 402、上游仅调用 2 次；开启 `--unsafe-toctou` 则会稳定复现真实 HTTP 并发透支
- `spec/NBSP_ForkConservation.tla`：GitHub Actions CI 里用 TLC 自动验证（同时附带纯 Python BFS 穷举器，安全模式 7,040 状态零违例，漏洞模式 1,208 状态捕获 3 步反例）

我们也把对应经典概念（OCap 衰减、IFC 污点格、OCC vs Escrow、非自证 Quorum）列在了 README 里。最想听大家拍砖的几个点：
- 真实 LLM 调用的 Token 费用在响应后才知晓，上限预扣 + 退差额 + 崩溃回收怎么做最稳？
- 保守的污点并集追踪在复杂多 Agent DAG 里是不是很快会全网污染？
- `spec/NBSP_ForkConservation.tla` 里有没有写漏的边界或无效性质？

欢迎直接提 Issue 或在楼下开喷，真 Bug 比客套夸奖有用一万倍。
```
