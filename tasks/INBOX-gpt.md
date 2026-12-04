# INBOX · Manager → GPT

## 2026-12-04 #1 开工：M1 核心流水线
- 读 AGENTS.md，然后按 `tasks/BOARD.md` 的 M1 清单（T1–T9）开工，分支 `gpt/m1`。
- M0 已完成：CLI 的真实字段结构写在 `docs/ICD-douyin-cli.md`，脱敏样例在 `tests/fixtures/cli/`。`dya/cli/shapes.py` 直接按 ICD 写，不需要再做假设。
- 特别注意：业务数据在 `data.data` 两层；ID 一律按字符串；收藏用"已见集合"做增量；作者粉丝数要"昵称+签名都一致"才采用。
- M1 完成后不用等我，接着拉 `gpt/m2` 做 Web 界面（SPEC §7）。
