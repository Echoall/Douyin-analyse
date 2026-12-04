# M3 验收记录 · 真实联调与部署

- 验收人：Manager；日期：2026-12-04；分支：`gpt/m3` @ 26edfe2；结论：**通过（DONE）**。

## 代码
- `pytest -q`：28 passed；`bash -n deploy/install.sh` 通过。
- Host 白名单为精确匹配（无通配符），配置非法时拒绝启动。✅
- 修复 1 处（Manager 直接提交）：systemd 的 `WorkingDirectory=` 不接受引号，安装脚本改为原样写入并拒绝含空白的路径。

## VPS 部署实测（~/apps/dya，`bash deploy/install.sh`）
| 检查 | 结果 |
|---|---|
| dya-web / dya-nightly.timer / dya-backup.timer | 全部 active |
| 监听地址 | 仅 `100.125.59.79:8787` |
| 经 Tailscale IP / MagicDNS 名访问 `/healthz` | 200 / 200 |
| Host: evil.example | 400 ✅ |
| 公网 IP:8787 | 不可达 ✅ |
| 数据目录与配置权限 | 700 / 600 ✅ |

## 真实夜间任务
- 第 1 次（真实 CLI）：183 秒，候选 38、入选 10；无 key → 卡片 `failed`，状态 `partial`。收藏基线已写入（符合"只处理上线后的新收藏"）。
- 第 2 次（重试）：2 秒，复用当天缓存的采集结果，**不再调用抖音接口**。因此"每 15 分钟重试直到成功"不会刷接口。✅

## 待办
- 🖐 用户提供 DeepSeek key → Manager 写入配置，核实模型名 / `thinking` 参数 / usage 字段，重试当天任务。
- 🖐 用户手机装 Tailscale，打开 `http://claude-vps.taild2f370.ts.net:8787` 验收体验。

## 真实 LLM 核实（key 到位后）
- `/models` 返回 `deepseek-flash`、`deepseek-v4-pro`；配置的模型名有效。
- 按客户端的请求形状（`thinking: disabled` + `response_format: json_object`）实测通过；usage 含 `prompt_tokens`、`completion_tokens`、`prompt_cache_hit_tokens`，与客户端解析一致。
- 重跑当天任务：27 秒，10/10 卡片 `ok`，10 次调用共 17,364 输入 / 2,516 输出 tokens，**¥0.0526**（约 ¥0.005/张，月成本约 ¥1.6）。
- 质量观察（进入 M4 调优）：10 张中 2 张面向小学家长，与"高中学习号"定位偏离（相关度 2）。M4 计划：收紧 `account_profile`（明确高中生本人、排除小学/家长向），并让相关度参与排序。
