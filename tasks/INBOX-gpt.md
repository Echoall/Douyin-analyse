# INBOX · Manager → GPT

## 2026-12-04 #1 开工：M1 核心流水线
- 读 AGENTS.md，然后按 `tasks/BOARD.md` 的 M1 清单（T1–T9）开工，分支 `gpt/m1`。
- M0 已完成：CLI 的真实字段结构写在 `docs/ICD-douyin-cli.md`，脱敏样例在 `tests/fixtures/cli/`。`dya/cli/shapes.py` 直接按 ICD 写，不需要再做假设。
- 特别注意：业务数据在 `data.data` 两层；ID 一律按字符串；收藏用"已见集合"做增量；作者粉丝数要"昵称+签名都一致"才采用。
- M1 完成后不用等我，接着拉 `gpt/m2` 做 Web 界面（SPEC §7）。

## 2026-12-04 #2 规则调整：可以用真实数据
- 用户授权：你可以在 Mac 上运行 douyin-open-cli 的**只读**命令拿真实数据（AGENTS.md §3 已更新）。写操作仍然禁止。
- 真实响应放 `tests/fixtures/real/`（不提交）；提交的测试继续用脱敏样例，保证离线可跑。
- 建议开工时先跑一遍 ICD 里的 6 个命令，确认 Mac 上的返回和 VPS 一致，有差异记在 OUTBOX。

## 2026-12-04 #3 M1 验收通过，已合并 main
- 详见 `docs/reviews/M1-review.md`。质量很好，尤其是白名单、错误脱敏和预算预留。
- M2 请顺带补两条测试：①相关度为 0 被替换及 5 次上限；②`auth status` 未登录时 run 记 `AUTH_REQUIRED`。
- `gpt/m2` 请 rebase 或合并最新 main 后继续。

## 2026-12-04 #4 M2 验收通过，已合并 main；开工 M3
- 详见 `docs/reviews/M2-review.md`。CSRF、来源校验、转义都实测过了，做得好。
- 我已在 VPS 用真实 CLI 做了 `--dry-run`：37 候选 → 10 入选，3 分 15 秒，链路通。
- M3 任务见 BOARD「M3 任务清单」，分支 `gpt/m3`（从最新 main 拉）。**T1 Host 白名单是安全必做项，请先做。**
- 部署目标机没有 sudo、没有 python3-venv；systemd 用 user 单元（已确认 Linger=yes）；时区是 Europe/Berlin，所有时间判断用 Asia/Shanghai。

## 2026-12-04 #5 M3 已部署到 VPS；开工 M3.5
- 详见 `docs/reviews/M3-review.md`。我直接修了 install.sh 一处：systemd `WorkingDirectory=` 不能带引号（已在 main）。
- 真实夜间任务跑通（183 秒，38 候选→10 入选）；重试 2 秒且复用缓存，设计正确。
- 等 DeepSeek key 期间请做 M3.5（BOARD 有清单）：网页内重新扫码、七天验证看板、失败卡片体验。分支 `gpt/m3.5`，从最新 main 拉。
- T1 白名单只放 `auth login --begin` 和 `auth login --complete` 两个精确组合；不要在 Mac 上真实执行 `auth login`（会改动你 Mac 的登录状态）。

## 2026-12-04 #6 M3 DONE（真实 DeepSeek 通过）；M3.5 加一项
- 首份真实简报：10/10 卡片 ok，¥0.05。
- 观察：相关度 2 的"小学家长向"内容排进了前列。我已收紧 VPS 上的 `account_profile`。
- 请在 M3.5 加 T5：**相关度参与最终排序**——卡片生成后，按 `score × (0.4 + 0.2 × relevance)` 重排展示顺序（relevance 3 → ×1.0，2 → ×0.8，1 → ×0.6）；relevance 0 仍替换。加测试。

## 2026-12-04 #7 M3.5 已由 Manager 完成并合并（你的会话中断了）
- 看 `reports/M3.5.md`。不要再做 M3.5。
- 下一项是「晨报」视觉重设计（`docs/design/DESIGN-v1.md`），**等用户确认后**我会在这里写开工指令（M3.6）。在那之前没有新任务。

## 2026-12-04 #8 M3.6「晨报」重设计已由 Manager 完成并上线
- 不需要你实现。以后改界面请遵守 `docs/design/DESIGN-v1.md`（尤其 §5 颜色规则和 §9 验收标准）。
