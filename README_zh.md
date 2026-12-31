# nbsp-core-minimal（中文说明）

> **面向可分叉（Forkable）自治 AI Agent 的极简预算守恒与溯源内核、零依赖 OpenAI/MCP 预算熔断 HTTP 代理 + TLA+ 形式化模型 + 有界 BFS 检查器。**
>
> 零外部依赖（纯 Python 3.9+ 标准库），专门剥离一切宏大叙事，只保留最硬的 3 条安全不变量与可运行代理，丢到开源社区欢迎真实程序员挑刺。

## 解决什么工程问题？

当 AI Agent 可以派生子 Agent（Fork）、持有有限预算（API 额度 / 算力配额）并异步执行工具调用时，极易出现三类工程漏洞：

1. **Fork 预算凭空倍增**：派生子 Agent 时误复制父级余额，而非严格划转。
2. **检查-执行竞态（TOCTOU）**：两个并发请求在余额为 `1` 时同时通过检查（`CheckAction`），随后双双提交导致余额透支为负。
3. **同源资金洗白（Provenance Laundering）**：被终止/隔离的代理 `S`，借由共享同一上游控制方（`K0`）的兄弟节点 `P` 向子节点发放“看似独立”的资助。

## 快速运行

```bash
# 运行内核对抗测试 + HTTP 代理并发 TOCTOU 测试 + 2000 步随机调度模糊测试
python3 -m unittest discover -s tests -v

# 运行有界 BFS 状态空间穷举检查（对比安全模式 vs 故意开启 TOCTOU 漏洞模式）
python3 spec/bfs_model_check.py

# 启动零依赖 OpenAI/MCP 预算守恒与 SafeStop 代理（默认本地 Mock 模式，无需 API Key）
python3 -m nbsp_core.proxy --port 8787 --supply 100

# 转发至真实上游（如 OpenAI 或本地 MCP HTTP 服务）
python3 -m nbsp_core.proxy --port 8787 --supply 100 --upstream https://api.openai.com
```

代理提供控制面接口（`GET /nbsp/status`、`POST /nbsp/fork`、`POST /nbsp/grant`、`POST /nbsp/revoke-lease`、`POST /nbsp/safe-stop`）与数据面接口（`POST /v1/*`、`POST /mcp`）。在 `tests/test_proxy.py` 中，余额为 `2` 时 10 线程并发请求 50ms 延迟上游：安全模式精确放行 2 次 `200`、拦截 8 次 `402`、上游仅调用 2 次；开启 `--unsafe-toctou` 则会稳定复现真实 HTTP 并发透支（`balance < 0`）。

## 与既有计算机科学概念的对齐（Prior Art）

| NBSP 机制 | 对应经典领域 |
|---|---|
| Fork 严格划转（不复制） | **Object-Capability (OCap) 能力衰减** |
| 保守污点并集（`origins[c] \|= origins[p]`） | **信息流控制（IFC / Taint Lattice）** |
| 检查/执行分离 vs 原子提交/扣款 | **乐观并发控制（OCC）vs 托管预扣（Escrow）** |
| 独立见证与非自证（`A99` / `A113b`） | **拜占庭 / 非自证法定人数（Quorum）** |

NBSP 的增量在于：把这些不变量统一收敛到**可分叉、租约有界的自治 Agent 预算治理 + 无视租约与余额的紧急 SafeStop**，并提供可直接挂载到 OpenAI/MCP 流量的极简实现，同时诚实区分 Tier 2（多 AI 互审）与 Tier 3（外部独立人类审查）。

## 欢迎挑刺（最希望被拍砖的 4 个点）

1. **变长费用与预扣机制**：当前代理在安全模式下先锁并预扣固定费用；对于真实 LLM 调用（实际 Token 消耗在响应后才知晓），如何优雅处理上限预扣 + 退差额 + 异常崩溃回收？
2. **污点扩散爆炸**：保守并集污点追踪（`origins[child] |= origins[parent]`）在真实多 Agent 协作图里，会不会很快导致全网节点互相污染、彻底无法发放独立资助？
3. **现实女巫攻击边界**：内核只假设 `origins` 标签如实记录上游控制权，现实中同一控制者完全可以换壳注册两个 Key——内核层与外部认证层的最小接口该怎么划？
4. **TLA+ 规约审查**：请直接核查 `spec/NBSP_ForkConservation.tla`（已修复初稿中 `SumSet({balance[a] : a \in Accounts})` 对相同余额去重的经典 TLA+ Bug）。

完整英文文档与开源社区发帖文案见 `README.md` 与 `POSTING_GUIDE.md`。
