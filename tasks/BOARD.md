# 进度看板

状态：TODO → DOING → REVIEW（交付方标） → DONE（**只有 Manager 能标**）。🖐 = 需要用户本人操作。

| 里程碑 | 负责 | 内容 | 状态 |
|---|---|---|---|
| M0 接口实测 | Manager | VPS 装 CLI ✅、扫码登录 ✅、实测 6 个命令 ✅、ICD ✅、脱敏 fixtures ✅；🖐 DeepSeek key 待用户提供（M3 前需要） | DONE（key 除外） |
| M1 核心流水线 | GPT | 骨架、配置、schema、CLI 适配层（白名单+Fake）、LLM 客户端（预算闸门+Fake）、评分、nightly 流程，全部用 fake 跑通 | DONE（2026-12-04，见 docs/reviews/M1-review.md） |
| M2 Web 界面 | GPT | 简报页、动作、知识库、设置、运行日志、PWA、CSRF | REVIEW |
| M3 真实联调与部署 | Manager+GPT | 按 ICD 改 shapes、真实跑一晚、systemd user 单元、备份、只监听 Tailscale | TODO |
| M4 七天自用 | 🖐用户 + Manager | 每天 ≤10 分钟；Manager 每天看指标并调选样/提示词；第 7 天出验收报告 | TODO |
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

## 决策记录
- 2026-12-04 用户授权 Manager 全权决策；只在重要节点打扰用户。
- 2026-12-04 M0 实测后修订（SPEC v1.0.1）：收藏增量改"已见集合"；粉丝数改按昵称搜作者、昵称+签名一致才采用；新增收藏率、讨论度信号；文本以 `video text` 全文为准。
