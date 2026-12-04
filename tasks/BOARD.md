# 进度看板

状态：TODO → DOING → REVIEW（交付方标） → DONE（**只有 Manager 能标**）。🖐 = 需要用户本人操作。

| 里程碑 | 负责 | 内容 | 状态 |
|---|---|---|---|
| M0 接口实测 | Manager | VPS 装 CLI ✅、扫码登录 ✅、实测 6 个命令 ✅、ICD ✅、脱敏 fixtures ✅；🖐 DeepSeek key 待用户提供（M3 前需要） | DONE（key 除外） |
| M1 核心流水线 | GPT | 骨架、配置、schema、CLI 适配层（白名单+Fake）、LLM 客户端（预算闸门+Fake）、评分、nightly 流程，全部用 fake 跑通 | DONE（2026-12-04，见 docs/reviews/M1-review.md） |
| M2 Web 界面 | GPT | 简报页、动作、知识库、设置、运行日志、PWA、CSRF | DONE（2026-12-04，见 docs/reviews/M2-review.md） |
| M3 真实联调与部署 | Manager+GPT | 按 ICD 改 shapes、真实跑一晚、systemd user 单元、备份、只监听 Tailscale | DONE（2026-12-04，见 docs/reviews/M3-review.md） |
| M4 七天自用 | 🖐用户 + Manager | DOING（2026-12-04 起，首份真实简报已生成） | TODO |
| v1.1 | — | 选题 + 口播稿（v1.0 验收通过后写 PRD） | — |

## M1 任务清单（GPT）

- [x] T1 项目骨架：`pyproject.toml`、`requirements.lock`、`dya/` 包、`pytest` 可跑、`.gitignore`、`README` 运行方式
- [x] T2 `config.py`：读 `~/.config/dya/config.toml` + 环境变量，带默认值（PRD §9）；示例文件 `deploy/config.example.toml`
- [x] T3 `db/`：schema.sql（SPEC §3）、migrate、repo（upsert、按日期查询）
- [x] T4 `cli/`：白名单、RealCli（subprocess，超时，错误分类）、FakeCli、`shapes.py`（假设集中，全部标 `# ASSUMPTION(M0)`）
- [x] T5 `llm/`：DeepSeek 客户端（重试、超时、计费、预算闸门）、`prompts/card_v1.md`、schema 校验与降级、FakeLLM
- [x] T6 `scoring.py`：SPEC §4 第 7 步公式 + 偏好加权（基于 kept/skipped 统计）
- [x] T7 `pipeline/nightly.py`：SPEC §4 全流程，`--fake/--dry-run/--date`，幂等与断点续跑
- [x] T8 测试：SPEC §9 必测项全部覆盖
- [x] T9 `reports/M1.md` 交付报告，BOARD 标 REVIEW

## M3 任务清单

GPT（分支 `gpt/m3`）：
- [x] T1 Host 白名单（见 M2-review「必须在 M3 修复」），配置项 `allowed_hosts`，加测试
- [x] T2 `deploy/install.sh`：VPS 无 `python3-venv`、无 sudo → `python3 -m venv --without-pip` + get-pip.py；装 lock；建 700 目录；首次从示例生成 600 权限的 `config.toml`；幂等可重复执行
- [x] T3 systemd **user** 单元：`dya-web.service`（uvicorn 绑定配置中的 `bind_host`，默认 100.125.59.79:8787，`Restart=always`）
- [x] T4 定时：`dya-nightly.timer` 每 15 分钟触发（`OnCalendar=*:0/15`）；nightly 新增 `--scheduled` 模式：北京时间未到设置的 `run_time`、或当天已 ok 就立刻退出。这样设置页改时间无需改 systemd
- [x] T5 `dya-backup.timer`：每天 `sqlite3` 在线备份到 `~/.local/share/dya/backups/`，保留 14 份
- [x] T6 README「部署」与「运维」章节：安装、查看日志、手动重跑、重新扫码
- [x] T7 `reports/M3.md`，BOARD 标 REVIEW

Manager：真实 DeepSeek 调用核实（模型名、`thinking` 参数、usage 字段）→ 按 install.sh 在 VPS 部署 → 真实跑一晚 → 手机经 Tailscale 打开验收。

## M3.5 任务清单（✅ DONE 2026-12-04，Manager 实现，见 reports/M3.5.md）
- [x] T1 网页内重新扫码登录（PRD F10）：新增 `/auth` 页。调用 `auth login --begin` 显示二维码图片和 `verification_url`（手机上可"在抖音中打开"），按钮触发 `auth login --complete`。白名单只新增这两个精确组合，不允许 `--force` 以外的参数；二维码只在该页内联显示、不落仓库。登录失效时简报页红条链接到此页。
- [x] T2 七天验证看板（PRD §6、F11）：新增 `/stats`：近 7 天打开天数、每天处理用时、入库率、灵感条数，并标出是否达到 PRD §6 门槛。
- [x] T3 拆解失败卡片的体验：`failed` / `over_budget` 卡片显示标题、互动数据和"原因 + 何时自动重试"，入库按钮仍可用。
- [x] T5 相关度参与最终排序（见 INBOX #6）
- [x] T4 `reports/M3.5.md`，BOARD 标 REVIEW。

## M3.6 「晨报」视觉重设计 ✅ DONE（2026-12-04，用户确认后由 Manager 实现）
- 规范：`docs/design/DESIGN-v1.md`；新增 `POST /items/{id}/undo`、`static/app.js`（渐进增强）；全部页面改为纸/墨/朱砂排版。
- 验收：39 项测试；390×844 / 1280 宽 / 夜读 / 禁用 JS 四种情况截图核对 §9 各条。

## M3.7 找对标 + 反馈工单 ✅ DONE（2026-12-04 晚，Manager 实现）
- 找对标：描述 → AI 拆判断标准 → 在「近 7 天刷到 + 点赞 + 收藏」视频池里粗判 → 前 14 条取全文精判 → 前 6 条出拆解卡片；可入库（标签「找对标」）。
- 反馈工单：网页 `/feedback` 提交 / 追问；`dya-feedback.timer` 每小时 :07 检查，有待处理工单才启动无人值守 Claude Code（独立克隆 `~/apps/dya-agent`，手册 `docs/ops/FEEDBACK-AGENT.md`），处理后在工单下回复。端到端自检通过。
- **平台变化**：抖音 CLI 12-04 22:46 自动升级到 1.0.10，视频搜索 / 用户搜索 / 发布 / 发评论全部下线（ICD §9）。每晚关键词补充改为「近 30 天点赞 + 近一天刷到 + AI 粗筛」。

## M3.8 巩固与清理（GPT，分支 `gpt/m3.8`）— DONE（2026-12-04，见 docs/reviews/M3.8-review.md）
- [x] T1 文档对齐（README / AGENTS / SPEC）
- [x] T2 清理 search 相关死代码与 fixture
- [x] T3 补测试：hunt 视频池、粗筛失败、来源时间窗、Secure cookie
- [x] T4 CLI 体检：记录版本；命令被删时报 CLI_COMMAND_REMOVED 并在 /runs 说明
- [x] T5 reports/M3.8.md

## M3.9 粘贴分享链接入库（GPT，分支 `gpt/m3.9`）— REVIEW
- 规格见 INBOX #11。重点：短链逐跳解析 + 主机白名单（SSRF 防护）、后台处理、直接入库（标签「链接」）。

## 决策记录
- 2026-12-04 用户授权 Manager 全权决策；只在重要节点打扰用户。
- 2026-12-04 用户同意做「粘贴分享链接入库」（回复「1」），派给 GPT 为 M3.9。
- 2026-12-04 用户要求改为公网访问：Tailscale 停用；网页只监听 127.0.0.1，经 Cloudflare Tunnel（quick tunnel，HTTPS，无入站端口）公开；全站密码登录 + 限速锁定 + 安全响应头。已知限制：quick tunnel 网址在隧道进程重启（如 VPS 重启）后会变，稳定网址需要域名（可选 DuckDNS 或自有域名 + 命名隧道）。
- 2026-12-04 搜索下线后的取舍（Manager 决定，可在反馈里推翻）：点赞取近 30 天（每条只出现一次），观看历史只取近一天并经 AI 粗筛；找对标只在自己的视频池里找。
- 2026-12-04 用户确认「晨报」设计（回复「好的」），Manager 直接实现 M3.6。
- 2026-12-04 GPT 会话停止，M3.5 由 Manager 直接实现并部署。
- 2026-12-04 M3.5 加入网页内重新扫码，避免以后每次登录过期都要找 Manager。
- 2026-12-04 M3 定时方案：timer 每 15 分钟触发 + 程序内判断是否到点，替代固定 OnCalendar，使设置页的生成时间直接生效。
- 2026-12-04 M0 实测后修订（SPEC v1.0.1）：收藏增量改"已见集合"；粉丝数改按昵称搜作者、昵称+签名一致才采用；新增收藏率、讨论度信号；文本以 `video text` 全文为准。
