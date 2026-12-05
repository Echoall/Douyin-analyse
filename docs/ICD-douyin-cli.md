# ICD · douyin-open-cli 接口实测记录

- 实测日期：2026-12-04；CLI 版本：0.0.39（linux/amd64，VPS）；账号：项目发起人本人（已扫码，全部默认 scope 已请求）。
- 脱敏样例：`tests/fixtures/cli/*.json`，由 `tools/sanitize_fixture.py` 生成。**结构与真实响应一致，文本、昵称、ID、URL 均为假数据。**
- CLI 每 24h 自动更新，任何字段变化都记在本文末尾"变更日志"，并同步更新 `dya/cli/shapes.py`。

## 0. 通用外壳

所有命令 stdout 都是 JSON：

```
成功: {"ok": true,  "data": {"err_no": 0, "err_msg": "success", "log_id": "...", "data": {...业务...}}, "meta": {...}}
失败: {"ok": false, "error": {"code": "API_ERROR"|"AUTH_REQUIRED"|..., "message": "...", "retryable": bool, "log_id": "...", "details": {...}}, ...}
```

- 注意**两层 data**：业务字段在 `data.data`（`auth status` 例外，业务字段直接在 `data`）。
- 失败时进程退出码非 0（实测 1）；`error.details` 含请求 URL，**不得写入日志**（含 open_id）。只记 `code`、`log_id`。
- 大整数 ID：一律按字符串处理（JSON 里可能是 int，解析时用 `parse_int=str` 或在边界转 str）。

## 1. `auth status`

`data.logged_in`(bool)、`data.credential_status`("valid"|"missing"|...)、`data.expires_at`(RFC3339)、`data.missing_scopes`(list)。Access Token 约 6 小时有效，业务命令会自动用 refresh token 续期；只有返回 `AUTH_REQUIRED` 才需要重新扫码。

## 2. `user favorites --count N`（F1）

`data.data`：`Cursor`(int)、`HasMore`(bool)、`ItemIds`(list[int])、`Items`(list)、`FilterReason`(dict: 作品ID→原因)。

每个 Item：
```
ItemInfo.BaseInfo: Id, CreateTime(秒，作品发布时间), GroupId, OpenUserId, Desc(描述+话题), Caption, ItemTitle(可能为空)
ItemInfo.StatisticsInfo: CommentCountI64, DiggCountI64, ShareCountI64, CollectCount
ItemInfo.ShareInfo.Url, ItemInfo.VideoInfo.Cover.UrlList[0]
RelatedUserInfo: { "<id>.<suffix>": {BaseInfo: OpenId, ShortId, Nickname, Signature, UniqueId} }  ← 作者，可能有多个键指向同一作者
```

实测要点：
- **返回里没有"收藏时间"**，`CreateTime` 是作品发布时间。增量方案改为"已见集合"：首次运行把当前收藏 ID 全部记为基线（不产出），之后不在集合里的 ID 就是新收藏。（SPEC §4.3 已改）
- 部分作品会被平台过滤，只出现在 `FilterReason`（实测原因 `block_douyin_connector_privacy_video`），不在 `Items` 里。正常跳过，计数写进运行日志。
- 实测账号当前收藏很少（2 条可见），分页逻辑按 `HasMore`+`Cursor` 写，但不要依赖它产生大量数据。

## 3. `search video --keyword K --publish-time 7 --sort-type 1 --count 10`（F2）

`data.data`：`cursor`、`has_more`、`search_id`、`video_list[]`：
```
item_id(str), title, create_time(秒), duration(毫秒), cover, avatar, nickname, link,
statistics: {digg_count}       ← 只有点赞数
high_quality_text              ← 可能为空，最长约 3500 字（截断）
```
- 请求 10 条实测返回 9 条；结果里混有与赛道弱相关或推广类作品，靠 LLM 相关度过滤。
- **没有作者 ID、没有粉丝数、没有评论/分享/收藏数** → 需要 `video get` 补全。

## 4. `video get --data '{"VideoIds":[id,...],"PackLevel":3}'`

对**别人的作品**可用（实测）。`data.data.VideoInfo` 是 `{作品ID: Item}`，Item 结构同第 2 节；`data.data.NotExistVideos`(list)。每次 ≤20 个 ID。能拿到四项互动数据和作者 Nickname、Signature、UniqueId，**仍然没有粉丝数**。

## 5. `video text --video-id ID`

`data.data.high_quality_text`：**完整文本**（实测 10582 字，而搜索结果截断为 3500）；搜索里为空的作品，这里也取到了（1186 字）。以本接口为准，搜索里的文本只当兜底。

## 6. `search users --keyword 昵称 --count 5`（作者粉丝数）

- 用**昵称**搜可以；用抖音号（UniqueId 数字）搜返回 `28001007 参数不合法`（实测）。
- `data.data.result[]`：`uid`、`nickname`、`signature`、`follower_count`、`following_count`、`verification_type`、`custom_verify`、`avatar_thumb`…… **没有 UniqueId/OpenId**。
- **匹配规则**：`nickname` 与 `signature` 都和 `video get` 里的作者完全一致才算命中；否则粉丝数记为未知（不要猜）。同名不同人很常见（实测第 2 个结果粉丝 80 万，与目标同名前缀）。
- 每个作者缓存 7 天；每晚最多查 20 个新作者。

## 7. `user follower-count`、`video list`

- `user follower-count` → `data.data.follower_count`，只有当前值。
- `video list --count N` → 结构同收藏（键名 `AwemeList`），只能查自己的作品（v1.0 暂不使用）。

## 8. 限速与调用预算（Manager 决定）

两次调用间隔 ≥1 秒；每晚总调用 ≤150 次。实测单次延迟 0.3–1.5 秒。

## 9. CLI 1.0.10（2026-12-04 22:46 北京，自动升级）重大变化
- **删除**：`search` 整组命令（视频/综合/图文/用户/图片搜索）；服务端视频搜索返回 `28001056 该能力API已下线，不再支持调用`。`video upload/publish`、`comment create/reply` 也已删除。
- **保留**：`user favorites/likes/following/profile/follower-count/mutuals`、`video get/list/text/parse`、`history video/live/comment`、`comment list/reply-list`、`auth`、`avatar`。
- `user likes`：`data.data` 含 `AwemeList`、`ItemIds`、`ItemTimeMap`（作品 ID→点赞毫秒时间）、`Cursor`、`HasMore`、`FilterReason`。
- `history video`：`data.data` 含 `AwemeList`、`ItemDateMap`（作品 ID→观看毫秒时间）、`Cursor`、`HasMore`、`Total`。条目结构与收藏相同（ItemInfo / RelatedUserInfo / StatisticsInfo）。
- 影响：关键词补充改为"新点赞 + 近一天刷到过 + AI 粗筛"；作者粉丝数无法再查（只用缓存）；找对标只能在自己的视频池里找。

## 10. 2026-12-05 00:57（北京）VPS 实测：继续收紧
- `video get`（单条与批量）：`28001056 该能力API已下线，不再支持调用` —— 任何作品都无法取详情。
- `video text`：对别人的作品返回 `28001007 只能查自己的视频`；本人作品仍可用。（12-04 23:2x 时还能取别人的全文）
- 仍可用：`user favorites / likes`、`history video`（条目自带标题、描述、四项互动数据、作者昵称）。
- 影响：对标作品只剩列表里的标题 + 描述 + 互动数据，没有全文；拆解卡片只能 `title_only`。

## 11. 2026-12-05 01:31（北京）VPS 实测：几乎全部关闭
| 命令 | 状态 |
|---|---|
| `user favorites` | ✅ 可用（别人的作品：标题、描述、四项互动数据、作者） |
| `video list` | ✅ 可用（本人作品） |
| `video text` | ⚠️ 只能查本人作品（`28001007`） |
| `comment list` | 未测（本人作品） |
| `user likes`、`history video`、`user profile`、`user following`、`video get`、`user follower-count` | ❌ `28001056 已下线` |
- CLI 1.0.12 已发布（尚未安装）。
- 令牌续期触发改用 `user favorites --count 1`。

## 12. 2026-12-05 10:08（北京）VPS 实测：CLI 自动升级到 1.0.12
- 顶层命令只剩 `auth`、`self`、`user`（仅 `favorites`）、`video`（`list`、`text`、`parse`）。
- `user likes`、`history video`、`user follower-count` 在 1.0.12 里**命令本身已删除**（`unknown command`），不再是接口报错。
- `video parse` 与 `video text` 调用同一个接口（`--dry-run` 对比），只是别名。
- 登录正常：`auth status` 为 `valid`，三个必需权限都在，`missing_scopes` 为空。
- 12-05 03:00 的每晚任务因此只拿到收藏来源（3 条候选），run 记为 `partial`，错误 `CLI_COMMAND_REMOVED:history video`。

## 变更日志
- 2026-12-04：建档，完成 M0 实测（第 1–7 节）。
- 2026-12-04 19:20（北京）：实测 Access Token 过期后 `auth status` 返回 `logged_in=false, credential_status=expired`；调用任一业务命令（`user follower-count`）后自动续期，状态回到 `valid`，新令牌约 6 小时有效。夜间任务据此改为：只有 missing/invalid/要求重新授权才判 AUTH_REQUIRED，expired 时先用 `user follower-count` 触发续期。
