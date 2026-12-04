# 技术规格 · v1.0 对标雷达

版本：SPEC v1.0.2（2026-12-04，按 CLI 1.0.10 与当前部署对齐）。对应 [PRD-v1](PRD-v1.md)。CLI 字段以 [ICD-douyin-cli](ICD-douyin-cli.md) 为准，解析逻辑集中在 `dya/cli/shapes.py`，测试用 `tests/fixtures/cli/` 的脱敏真实结构。

## 1. 技术选型（ADR 摘要）

| 决策 | 选择 | 理由 |
|---|---|---|
| 语言 | Python 3.12 | VPS 自带；GPT 和 Manager 都能快速 review |
| Web | FastAPI + Jinja2 + HTMX，服务端渲染 | 没有前端构建链；手机端轻；部分刷新足够用 |
| 存储 | SQLite（WAL 模式），单文件 | 单用户；备份就是拷一个文件 |
| 依赖管理 | `pyproject.toml` + `requirements.lock`（`pip-compile` 生成），装在 venv 里 | VPS 上没有 uv，也没有 sudo |
| 定时 | systemd 用户定时器每 15 分钟启动 `nightly --scheduled` | 程序按北京时间和设置决定是否执行 |
| 访问 | 应用监听 `127.0.0.1:8787`，通过 Cloudflare Tunnel 提供 HTTPS | 公网入口需要密码登录 |
| 大模型 | DeepSeek，OpenAI 兼容的 `/chat/completions`，JSON 输出 | 便宜；中文好 |
| 抖音数据 | 调用官方 `douyin-open-cli` 子进程 | 唯一合规的数据通道 |

## 2. 目录结构

```
dya/
  config.py            # 读取 ~/.config/dya/config.toml 和环境变量；密钥只从文件或环境变量读
  cli/
    adapter.py         # CliAdapter 协议，加 RealCli（subprocess）
    fake.py            # FakeCli：从 tests/fixtures/cli/*.json 回放
    shapes.py          # CLI 响应 → 内部模型的解析（按 ICD），字段变化只改这里
    allowlist.py       # 只读命令白名单
  models.py            # dataclass：Video、Author、Candidate、Card、BriefItem…
  sources/
    favorites.py       # F1 增量收藏
    prefilter.py       # 结合账号定位和关键词筛选点赞、观看候选
    enrich.py          # video get 和 video text 补全
  scoring.py           # F4 + F8
  llm/
    client.py          # DeepSeek 客户端：重试、超时、计费、预算闸门
    prompts/card_v1.md # F5 提示词（版本化）
    card.py            # 调用 LLM，用 JSON schema 校验，失败时降级
  pipeline/nightly.py  # 主流程，按日期幂等
  db/
    schema.sql
    migrate.py
    repo.py
  web/
    app.py             # 路由
    templates/  static/
  metrics.py           # F11
deploy/                # systemd 单元、install.sh、backup.sh
tests/                 # pytest；fixtures/ 下只放脱敏或合成数据
reports/               # 每个里程碑的交付报告
docs/                  # PRD/SPEC/ICD/learning/reviews
tasks/BOARD.md         # 进度看板
```

## 3. 数据模型（schema.sql 要点）

```sql
videos(id TEXT PK,            -- 抖音作品 ID，按字符串保存（大整数）
       author_id TEXT, author_name TEXT, author_followers INTEGER NULL,
       title TEXT, publish_ts INTEGER, likes INTEGER, comments INTEGER,
       shares INTEGER, collects INTEGER NULL,
       text TEXT NULL, text_status TEXT,   -- ok | empty | error
       raw_json TEXT, first_seen_ts INTEGER, updated_ts INTEGER)
runs(id INTEGER PK, run_date TEXT UNIQUE,   -- 北京日期 YYYY-MM-DD
     status TEXT,                          -- running | ok | partial | failed
     started_ts, finished_ts, n_candidates, n_selected,
     cost_cny REAL, error TEXT, log TEXT)
brief_items(id INTEGER PK, run_date TEXT, video_id TEXT, source TEXT,  -- favorite | like | history，历史记录可能保留 keyword:<kw>
            rank INTEGER, score REAL, score_detail TEXT,              -- JSON
            card TEXT,                                                -- JSON；拆解失败时为 NULL
            card_status TEXT,                                         -- ok | title_only | failed | over_budget
            status TEXT DEFAULT 'pending',                            -- pending | kept | skipped
            note TEXT, acted_ts INTEGER,
            UNIQUE(run_date, video_id))
kb_cards(id INTEGER PK, video_id TEXT UNIQUE, brief_item_id INTEGER,
         hook_type TEXT, angle TEXT, beats TEXT, pain_point TEXT,
         takeaways TEXT, tags TEXT, note TEXT, created_ts INTEGER, deleted INTEGER DEFAULT 0)
keywords(id INTEGER PK, text TEXT UNIQUE, enabled INTEGER DEFAULT 1)
authors(key TEXT PK,           -- nickname + '\x1f' + signature
        unique_id TEXT, nickname TEXT, signature TEXT,
        followers INTEGER NULL, matched INTEGER, checked_ts INTEGER)
kv(key TEXT PK, value TEXT)      -- favorites_cursor、install_date、prefs 缓存
events(id INTEGER PK, ts INTEGER, type TEXT, payload TEXT)   -- open | act | finish …
llm_calls(id INTEGER PK, ts, run_date, model, in_tokens, out_tokens, cache_hit_tokens, cost_cny, ok)
```

## 4. 每晚流程（`python -m dya.pipeline.nightly [--date] [--dry-run] [--fake] [--scheduled]`）

1. **加锁并检查幂等**：当天的 run 已经是 `ok` 时直接退出；是 `failed` 或 `partial` 时从失败的步骤继续（各步骤写库都是 upsert）。
2. **检查登录**：执行 `auth status`。票据缺失或失效且需要重新授权时，run 标记 `AUTH_REQUIRED`，页面提示重新扫码。Access Token 过期时，先尝试用 `user follower-count` 触发续期。
3. **采集收藏（F1）**：分页读取 `user favorites`（最多 5 页）。接口不返回收藏时间，所以用"已见集合"（`kv.favorites_seen`，JSON 数组）判断新收藏：首次运行把当前全部收藏 ID 写成基线、不产出；之后不在集合里的 ID 才算新收藏，处理后加入集合。被平台过滤的条目（`FilterReason`）跳过并计数。
4. **补充候选（F2）**：用 `user likes` 从运行日的北京时间零点往前取 30 天点赞（最多 3 页），用 `history video` 从前一日零点起取观看记录（最多 4 页）。按点赞或观看时间过滤，再由模型结合账号定位和关键词粗筛，分别保留最多 10 条和 15 条。
5. **去重（F3）**：排除 `brief_items` 里出现过的作品和 `kb_cards` 里已有的作品。
6. **补全**：
   - 对候选作品分批执行 `video get`（每批 ≤20）：拿到评论、点赞、分享、收藏数，以及作者的 Nickname、Signature、UniqueId。
   - 逐条执行 `video text` 取全文。空响应记为 `text_status=empty`，调用失败记为 `text_status=error`。已有文本可以用作回退。
   - 查 `authors` 表中 7 天内更新且昵称和签名匹配的已有粉丝数。没有匹配缓存时记为 NULL。
   - 任何一步失败都只记在这一条上，不中断整个流程。
7. **评分（F4/F8）**：
   - `viral_ratio = likes / max(author_followers, 1000)`；粉丝数为 NULL 时用 `likes / max(age_days, 1) / 1000` 代替，并在 score_detail 里标 `followers_unknown`。
   - `save_rate = collects / max(likes, 1)`：学习类内容的"干货度"信号（收藏多说明值得回看）。
   - `talk_rate = comments / max(likes, 1)`：讨论度。
   - `fresh = exp(-age_days / 7)`。
   - `score = 0.35·norm(log(1+viral_ratio)) + 0.20·norm(save_rate) + 0.10·norm(talk_rate) + 0.10·fresh + 0.25·pref_weight(source, keyword, hook_type)`，`norm` 是当晚候选内的 min-max 归一化（候选只有 1 条时取 0.5）。
   - 收藏来源加 1.0，保证排在前面。
   - 相关度由第 8 步给出。相关度为 0 的卡片不展示，由下一名递补（最多递补 5 次）。最终展示顺序用原分数乘以 `0.4 + 0.2 × relevance`，降级项按相关度 2 计算。
8. **拆解（F5）**：按评分从高到低逐条调用 LLM，每次调用前检查当日预算，超出后剩余条目记为 `over_budget`。LLM 输出必须通过 JSON schema 校验（见 §5），失败重试 1 次，仍失败记为 `failed`，页面只显示原始标题和数据。
9. **落库**：写入最多 `daily_limit` 条 `brief_items`；run 状态改为 `ok` 或 `partial`；记录花费。

Dry-run：不调用 LLM，卡片用占位符代替；`--fake`：CLI 用 FakeCli，LLM 用 FakeLLM。

## 5. 卡片 JSON schema（prompt `card_v1`）

```json
{
  "relevance": 0,
  "headline": "一句话看点（≤30字）",
  "why_viral": ["≤3 条，每条 ≤40 字"],
  "hook_type": "反常识|提问|痛点直击|结果前置|身份代入|数字清单|冲突对比|情绪共鸣|其他",
  "angle": "选题角度（≤30字）",
  "beats": ["开头…", "中段…", "结尾…"],
  "pain_point": "受众痛点（≤40字）",
  "takeaways": ["可迁移到我账号的做法，1–2 条"],
  "risk": ["未成年人/搬运/夸大/焦虑营销 等，可为空"],
  "basis": "text|title_only"
}
```

relevance 取 0–3。提示词给模型的信息只有：我的账号定位（配置项）、作品标题、文本（截断到 3000 字）、互动数据。要求模型**只抽结构，不复述原文**。

## 6. CLI 适配层约束

- 运行只读白名单包含 `--version`、`auth status`、`user follower-count`、`user favorites`、`user likes`、`history video`、`video get`、`video text`。授权页只接受精确的 `auth login --begin` 与 `auth login --complete`。所有命令和参数都经白名单校验，禁止 `--yes`。
- 每次调用：超时 60 秒；解析 stdout 里的 JSON；作品业务数据在 `data.data`，认证响应在 `data`（ICD §0）；`ok=false` 或退出码非 0 时抛 `CliError(code, log_id, retryable)`，日志只记 code 和 log_id；`error.details` 含 open_id，**丢弃不存**。
- 固定可执行文件路径（配置项），设置环境变量 `DOUYIN_OPEN_CLI_CONFIG_DIR` 不变。
- 两次调用之间间隔 ≥1 秒（自我限速）；每晚调用总数 ≤150。

## 7. Web

| 路由 | 说明 |
|---|---|
| `GET /` | 今日简报。进度条和卡片列表；记录 `open` 事件 |
| `POST /items/{id}/keep` · `/skip` · `/note` | HTMX 返回卡片片段；note 需要 ≤200 字 |
| `GET /kb` | 知识库，参数 `?hook=&q=&tag=` |
| `GET /kb/{id}` | 卡片详情，原文折叠 |
| `POST /kb/{id}/delete` · `/tags` | 删除卡片 / 修改标签 |
| `GET /settings` · `POST /settings` | 关键词、时间、上限、预算；Top3 偏好 |
| `GET /runs` · `POST /runs/retry` | 运行日志；重试当天任务（后台子进程） |
| `GET /auth` · `POST /auth/begin` · `POST /auth/complete` | 抖音授权和重新扫码 |
| `GET /stats` | 七天验收指标 |
| `GET /hunt` · `POST /hunt` | 用描述在个人视频池中找对标 |
| `GET /feedback` · `POST /feedback` | 查看和提交反馈工单 |
| `GET /login` · `POST /login` | 密码登录 |
| `GET /healthz` | 健康检查 |

- 安全要求包括密码登录、签名会话、登录限速、Host 白名单和安全响应头。POST 校验本站 `Origin` 或 `Referer` 以及表单 CSRF。HTMX 从本地静态目录加载。
- 体验：375px 宽度可用；卡片默认折叠到只显示 headline、why_viral 和数据，点开再看全部；动作按钮高度 ≥44px。
- PWA：manifest 和图标，方便添加到手机主屏。

## 8. 部署与运维（M3；2026-12-04 改为公网访问）

> 现状：网页只监听 `127.0.0.1:8787`；`dya-tunnel.service` 运行 Cloudflare quick tunnel 提供公网 HTTPS（`*.trycloudflare.com`），不开放任何入站端口。全站需要密码登录（`web_password_hash`，scrypt），失败限速锁定，响应头含 CSP / HSTS / X-Frame-Options。

- 目录：代码放 `~/apps/dya`（git checkout）；数据放 `~/.local/share/dya/dya.db`；配置放 `~/.config/dya/config.toml`（权限 600）。
- systemd user 单元：`dya-web.service` 提供本地网页，`dya-tunnel.service` 提供临时公网网址，`dya-nightly.timer` 检查简报生成时间，`dya-backup.timer` 每天备份数据库并保留 14 份，`dya-feedback.timer` 每小时检查工单。
- 日志：journald；应用日志里不能出现 token、API key 或完整 CLI 响应。

## 9. 测试与验收

- `pytest` 全部用 FakeCli 和 FakeLLM，不联网。fixtures 只能放合成数据或 Manager 脱敏后提交的数据。
- 必测：白名单拦截写命令；评分的边界（粉丝数为 0 或缺失）；幂等重跑；预算闸门；schema 校验失败时降级；游标在首次运行时只记录不产出；HTMX 动作写库；CSRF 拒绝。
- 每个里程碑交付 `reports/Mx.md`：做了什么、测试结果、已知问题、偏离 spec 的地方（偏离需要提前在 BOARD 里提出，Manager 批准后才能做）。
