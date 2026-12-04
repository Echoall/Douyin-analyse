# AGENTS.md · 给执行者（GPT / Codex）的工作守则

你是本项目的**执行者**。Manager（Claude，在 VPS 上）负责产品决策、规格、验收和合并。用户只在重要节点出现，**不要向用户提问**，有问题写给 Manager（见 §4）。

## 1. 开工前必读（每次都要 `git pull` 后重读有变化的）
1. `tasks/INBOX-gpt.md` —— Manager 给你的最新指令，优先级最高
2. `tasks/BOARD.md` —— 当前里程碑和任务清单
3. `docs/PRD-v1.md`、`docs/SPEC-v1.0.md`、`docs/ICD-douyin-cli.md`

## 2. 范围纪律
- 只做 BOARD 上**当前里程碑**的任务。想加功能、改 spec、换依赖：先在 OUTBOX 提出（§4），Manager 同意后再做。
- 依赖只允许：`fastapi`、`uvicorn`、`jinja2`、`httpx`、`python-multipart`、`pytest`（以及它们的传递依赖）。需要别的先申请。不用 ORM，直接 `sqlite3`。
- 代码兼容 Python 3.11+（部署机是 3.12.3）。

## 3. 安全红线（违反即验收不通过）
- **不要运行真实的 `douyin-open-cli`**（你的 Mac 上它是登录状态，有写权限）。真实联调只由 Manager 在 VPS 上做。
- 测试只用 `FakeCli` + `tests/fixtures/cli/`（Manager 提交的脱敏数据）和 `FakeLLM`，**不联网**。
- 不提交任何密钥、token、真实抓取数据、数据库文件。新 fixture 只能由 Manager 提供。
- CLI 适配层必须有只读白名单（SPEC §6），永远不拼 `--yes`。
- 日志里不出现 token、API key、open_id、完整 CLI 响应。

## 4. 协作协议
- 分支：每个里程碑一个分支 `gpt/m1`、`gpt/m2`…，从最新 `main` 拉出。不要往 `main` 推。
- 提交：小步提交、频繁 push，提交信息用中文说明做了什么。
- **OUTBOX**：在你的分支上维护 `tasks/OUTBOX-gpt.md`，写进度、问题、需要 Manager 决定的事（每条带日期时间）。Manager 会盯你的分支。
- **INBOX**：Manager 在 `main` 上写 `tasks/INBOX-gpt.md`。每完成一个任务就 `git fetch origin main` 看一眼有没有新指令。
- 交付：里程碑完成后写 `reports/Mx.md`（做了什么、`pytest` 输出摘要、已知问题、与 spec 的偏离），在分支上把 BOARD 对应行改成 **REVIEW**，push。只有 Manager 能标 DONE 和合并。
- 等待验收期间**不要停**：可以从当前分支拉出下一个里程碑的分支继续做（例如 `gpt/m2` 基于 `gpt/m1`），验收意见回来再回头修。
- 遇到 spec 没写清楚的小事：按"最简单、可逆、符合 PRD 意图"自己决定，并在 OUTBOX 里记一笔。大事（影响数据模型、安全、用户体验主流程）才停下来问。

## 5. 完成标准（每个里程碑通用）
- `python -m pytest -q` 全绿；新代码有测试。
- 能用一条命令演示（M1：`python -m dya.pipeline.nightly --fake --date 2026-12-05` 生成简报行并打印摘要）。
- README 的"运行方式"同步更新。
