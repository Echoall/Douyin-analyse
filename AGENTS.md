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
- **真实数据可以用**：用户已授权你在 Mac 上直接运行 `douyin-open-cli` 的**只读命令**（`auth status`、`user favorites`、`user likes`、`history video`、`video get`、`video text`、`video list`、`user follower-count`、`--version`、`--help`）获取真实数据，用于开发、调试和对照 ICD。
- **永远不执行写操作**：不传 `--yes`，不调用 `video upload/publish`、`comment create/reply`、`avatar` / `high-code-avatar` 的写命令、`auth logout`。这是保护用户账号，不是数据问题。
- **真实数据不进 git**：仓库是公开的。真实响应存到 `tests/fixtures/real/`（已在 .gitignore）。提交的自动化测试仍只依赖 `tests/fixtures/cli/` 的脱敏样例和 FakeLLM，保证任何机器上都能离线跑。需要新的可提交样例时，用 `python3 -I tools/sanitize_fixture.py 真实.json 输出.json` 脱敏后再提交。
- 不提交任何密钥、token、数据库文件；日志里不出现 token、API key、完整 CLI 响应。
- CLI 适配层按 SPEC §6 校验命令和参数。网页仅为用户发起的授权开放 `auth login --begin` 和 `auth login --complete` 两个精确组合。测试使用模拟数据，执行者在 Mac 上只运行只读组合。
- 网页只监听本机，由 Cloudflare Tunnel 提供公网 HTTPS。保留密码登录、限速、Host 白名单、同源及 CSRF 校验和安全响应头。
- 发现真实数据与 ICD 不一致：在 OUTBOX 记下差异，按真实数据实现，Manager 会更新 ICD。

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
