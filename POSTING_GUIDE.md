# 开源发布与“求挑刺”发帖指南（GitHub / Show HN / Reddit / V2EX）

## 一、一键推送到 GitHub（本地命令）

```bash
cd /Users/amitabha/.gemini/antigravity/scratch/nbsp-core-minimal
git init -b main
git add .
git commit -m "feat: minimal NBSP Track I fork-conservation kernel, adversarial tests, and fixed TLA+ spec"

# 如果已安装 GitHub CLI (gh)：
gh repo create nbsp-core-minimal --public --source=. --remote=origin --push
```

---

## 二、Show HN / Reddit (`r/formalmethods`, `r/AI_Agents`) 英文发帖模板

**标题（建议二选一）**：
- `Show HN: A 200-line Python + TLA+ kernel for AI agent fork-budget conservation (please break it)`
- `Trying to falsify a minimal AI agent budget & provenance kernel (Python + TLA+) — looking for harsh review`

**正文**：
> Hi everyone,
>
> I've been thinking about failure modes when autonomous AI agents can fork sub-agents, spend finite tool/compute quotas, and execute async actions. Rather than writing another giant spec doc, I stripped it down to a zero-dependency 200-line Python kernel + a TLA+ spec + an exhaustive BFS checker covering just 3 invariants:
>
> 1. **Fork conservation**: spawning a child strictly transfers budget (`sum(balances) + spent == initial_supply`), never clones it.
> 2. **TOCTOU guard**: separates `check_action` and `execute_action` to expose dual-check double-spends (with an `unsafe_toctou=True` flag that deterministically reproduces the counterexample).
> 3. **Conservative provenance tainting**: blocks "independent" grants if grantor shares any upstream origin label with an isolated subject, plus a non-bypassable `SafeStop` that needs no lease or budget.
>
> Repo: `https://github.com/65901658ok-hue/nbsp-core-minimal` (runs with `python3 -m unittest` and `python3 spec/bfs_model_check.py`, zero pip installs).
>
> **What I specifically want torn apart:**
> - Does conservative set-union tainting inevitably collapse into "everything taints everything" in real multi-agent DAGs?
> - Optimistic commit-time recheck vs. explicit escrow/reservation for TOCTOU under contention?
> - Any flaws or vacuous properties in `spec/NBSP_ForkConservation.tla`?
>
> Harsh criticism is much more useful to me than polite feedback. Thanks!

---

## 三、V2EX（分享创造 / 程序员节点）中文发帖模板

**标题**：
`写了个 200 行零依赖的 AI Agent 预算守恒与溯源极简内核（含 TLA+ 规约和对抗测试），求各位狠狠挑刺`

**正文**：
> 最近在琢磨多 Agent 系统里三个很现实的安全 Bug：
> 1. 子 Agent 分叉（Fork）时配额被意外复制而不是划转，导致总预算凭空膨胀；
> 2. 检查余额和实际扣费异步分离导致的 TOCTOU 并发双花；
> 3. 被隔离的 Agent 通过共享同一上游控制者的兄弟节点“洗白”拿资助。
>
> 以前总爱写长篇规范文档，后来发现自己和 AI 互相审查纯属自嗨，干脆把废话全删掉，抽了最核心的 3 条不变量 + 紧急 SafeStop，写成一个零依赖的 Python 小内核 + 对抗测试 + TLA+ 规约（附纯 Python BFS 穷举器，没装 Java/TLC 也能 1 秒跑完）：
>
> `https://github.com/65901658ok-hue/nbsp-core-minimal`
>
> 特别想听大家拍砖的几个点：
> - 保守的污点并集追踪，在真实复杂 DAG 里是不是很快就会全网污染？
> - 提交时二次校验 vs 托管预扣（Escrow），在高并发 Agent 调度里哪种坑更少？
> - `spec/NBSP_ForkConservation.tla` 里有没有写漏的边界或无效性质？
>
> 欢迎直接提 Issue 或在楼下开喷，真 Bug 比客套夸奖有用一万倍。
