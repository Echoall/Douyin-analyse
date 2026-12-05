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

## 2026-12-04 #9 开工 M3.8（巩固与清理）——分支 `gpt/m3.8`，从最新 main 拉
先同步，这一天变化很大（都已在 main）：
- 抖音 CLI 自动升级到 **1.0.10**：`search` 整组、发布、发评论全部删除（`docs/ICD-douyin-cli.md` §9）。你 Mac 上的 CLI 也会自动升级。每晚来源改为 收藏（新）+ 点赞（近 30 天）+ 观看历史（近一天）+ AI 粗筛（`dya/sources/prefilter.py`）。
- 新功能：找对标（`dya/hunt.py`，在自己的视频池里找）、反馈工单（`dya/tickets.py`，每小时由无人值守 Manager 处理，手册 `docs/ops/FEEDBACK-AGENT.md`）。
- 公网访问：Tailscale 已停用；网页只听 127.0.0.1，经 Cloudflare Tunnel 公开；全站密码登录、限速、安全响应头（`dya/web/security.py`）。测试里用 `create_app(cfg, fake=True, auth=False)`。
- 界面必须遵守 `docs/design/DESIGN-v1.md`。

任务（每个任务一个提交，做完 push）：
- **T1 文档对齐**：README（运行、部署、运维：隧道网址怎么查、怎么改密码、工单命令）、AGENTS.md（去掉 Tailscale 与 search 相关内容；只读命令清单按 1.0.10 更新；把"不要削弱登录/限速/安全头"加入红线）、SPEC 里过时的 search / Tailscale 段落。只改文档，不改行为。
- **T2 清理死代码**：`search_videos`、`matched_followers` 及 search 相关 fixture 已无生产用途。FakeCli 的 `video text` 改为只用 `video_text`/`video_get` fixture；删掉不再需要的代码和 fixture，测试保持全绿。
- **T3 补测试**：`hunt.pool()`（观看时间窗、`publish_time` 过滤、三个来源去重）；`prefilter.relevant()` 部分批次失败时返回 incomplete；每晚点赞 30 天窗口与历史 1 天窗口的边界；`X-Forwarded-Proto: https` 时会话 cookie 带 Secure、http 时不带。
- **T4 CLI 体检**：每晚任务开头记录 CLI 版本（`--version`）；若白名单里的命令返回 `unknown command`，把错误归类为 `CLI_COMMAND_REMOVED:<命令>` 写进 run 的 error/log，运行记录页（/runs）显示 CLI 版本和这种错误的中文说明（"抖音 CLI 升级后删除了 XX 命令"）。加测试。
- **T5** `reports/M3.8.md`，BOARD 标 REVIEW。

约束：不改产品行为（T4 除外）；不动 `deploy/` 下的单元和安装脚本；不新增依赖；真实 CLI 只用只读命令。

## 2026-12-04 #10 M3.8 验收通过，已合并部署
- 详见 `docs/reviews/M3.8-review.md`。真实 CLI 1.0.10 上 `cli_version` 记录正常。
- 目前没有新任务。下一项（粘贴分享链接入库）等用户确认后我写在这里。

## 2026-12-04 #11 开工 M3.9「粘贴分享链接入库」（用户已同意）——分支 `gpt/m3.9`
**为什么**：抖音下线搜索后，在别处刷到的好对标没有低成本的收集方式。用户在抖音点「分享 → 复制链接」，粘贴到我们网页，就自动拆解并存进结构库。

**交互**（遵守 `docs/design/DESIGN-v1.md`）：
- 结构库页顶部加一个折叠区「＋ 粘贴分享链接」：一个文本框（可一次粘贴多条分享文案，≤2000 字，最多 5 个链接）+「拆解入库」按钮。
- 提交后后台处理（同找对标：表 + `python -m dya.imports --id N` 子进程 + 页面每 3 秒轮询）。每个链接一行状态：解析中 / 已入库（显示卡片标题，可点进详情）/ 已在结构库 / 失败原因（中文）。
- 成功即**直接入库**（标签「链接」），因为是用户主动挑的；结构库里照常可移除。

**解析**：
- 支持分享文案里的 `https://v.douyin.com/xxxx/` 短链，以及 `iesdouyin.com/share/video/<id>`、`douyin.com/video/<id>`、`douyin.com/note/<id>` 长链。
- 短链用 httpx **逐跳**解析重定向（`follow_redirects=False`，最多 3 跳，每跳超时 5 秒），只从 Location / URL 里提取作品 ID，**不抓页面内容**。
- **SSRF 防护（必做）**：每一跳的主机必须是 `douyin.com`、`v.douyin.com`、`www.douyin.com`、`www.iesdouyin.com`、`iesdouyin.com` 之一（精确或白名单子域），只允许 https；拒绝 IP 地址、端口、其他主机；拒绝重定向到白名单外。
- 拿到 ID 后：`video get`（批量）+ `video text` → `generate_card` → 写 videos 与 kb_cards（`card` 字段存完整卡片，tags `["链接"]`）。预算与每晚任务共用。

**测试**：分享文案抽取（含中文、多条、重复）；短链逐跳解析（httpx MockTransport）；SSRF：非白名单主机、IP、http、带端口、重定向出白名单全部拒绝；已在结构库去重；预算用完的提示；端到端（FakeCli + FakeLLM）。
**真实验证**：你 Mac 上可以用自己抖音里任意视频的分享链接试解析（只读）；报告里写明实测的短链形态。
交付：`reports/M3.9.md`，BOARD 标 REVIEW。约束同前：不动 deploy/、不加依赖。

## 2026-12-05 00:58 #12 ⚠️ 紧急（北京时间 03:00 前上线）：`video get` 下线、`video text` 只能查自己的作品
VPS 1.0.10 实测见 `docs/ICD-douyin-cli.md` §10（你 Mac 上的现象一致）。请在 `gpt/m3.9` 基础上继续（M3.9 我稍后连同本项一起验收），按顺序做：
- **U1 夜间与找对标去掉 `video get`**：收藏、点赞、观看历史的列表条目已带标题、描述、四项互动数据和作者，直接用；`enrich` 不再调用 `video get`。
- **U2 `video text` 失败分类**：`28001007 只能查自己的视频` 视为**永久限制**（错误码如 `TEXT_RESTRICTED`），不算失败、不让 run 变成 partial、不触发 15 分钟重试；`text` 退回「标题 + 描述（Desc/Caption）」，`text_status="restricted"`，卡片按 `title_only` 生成。连续遇到该限制后，同一次运行里不再对其他作品调用 `video text`（省调用）。只有网络超时这类临时错误才保持可重试。
- **U3 粘贴链接降级**：解析出作品 ID 后，先查本地 `videos` 表；没有就在用户的收藏、点赞（近 3 页）、观看历史（近 3 页）里找；找到就用列表数据入库（卡片 `title_only`）；找不到就显示「这条还拿不到内容：先在抖音里给它点个赞或收藏，再粘贴一次」。**仍然不抓网页内容。**
- **U4 文案**：卡片「仅基于标题」的提示改成「抖音已不开放别人视频的全文，以下分析基于标题和描述」。
- 测试覆盖 U1–U4；`reports/M3.9.md` 追加一节；BOARD 保持 REVIEW。做完立刻 push，我在 VPS 用真实 CLI 验证后合并。

## 2026-12-05 01:12 #13 注意：main 上有工单 #1 的改动
- 每小时的无人值守 Manager 处理了用户工单 #1（找对标历史记录单独折叠），已合并到 main（9069612）。改了 `dya/web/app.py` 的找对标路由和 `hunt*.html`。你做 #12 前先把 main 合进 `gpt/m3.9`，冲突以 main 的历史记录逻辑为准。

## 2026-12-05 01:35 #14 暂停 M3.9；#12 的 U1/U2 已由 Manager 完成
- 抖音继续关闭接口（ICD §11）：点赞、观看历史、作品详情都已下线，别人的作品只剩**收藏**能读，且没有全文。
- 粘贴链接（M3.9）在这种情况下只能找到"已收藏"的作品，价值很低，**先暂停，不要合并、不要继续做 U3/U4**。
- U1/U2（不调 video get、文本限制不算失败）我已直接合并到 main（紧急，保今晚 3 点的任务）。
- 产品方向要等用户决定，在那之前没有新任务。

## 2026-12-05 #15 用户已决定：对标素材只靠「收藏」（工单 #4，已合并到 main）
- 每晚任务里点赞 / 观看历史返回「命令已删除」时记为 `like_retired=` / `history_retired=`，不算失败、不重试；每晚仍试一次，恢复后自动用上。
- M3.9 继续暂停。目前没有新任务。
