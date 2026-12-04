# M2 验收记录 · Web 界面

- 验收人：Manager；日期：2026-12-04；分支：`gpt/m2` @ b8c7954；结论：**通过，已合并 main**；1 项安全加固转入 M3 必做。

## 复现
- `pytest -q`：23 passed（含 M1 验收要求补的两条）。
- 用 fake 库起 uvicorn，curl 实测：
  | 用例 | 结果 |
  |---|---|
  | GET / · /kb · /settings · /runs · /healthz | 200 |
  | POST 无 Origin | 403 ✅ |
  | POST Origin=evil.example | 403 ✅ |
  | POST 错误 CSRF token | 403 ✅ |
  | POST 正确来源 + token | 303 ✅ |
  | `/kb?q=<script>…` 回显 | 已转义 ✅ |
  | **Host: evil.example 的 GET /** | **200 ❌ → 需要 Host 白名单** |
- **真实 CLI 预演**（VPS，`--dry-run`，不调 LLM、不写库）：status=ok，候选 37、入选 10，耗时 3 分 15 秒，无错误。真实数据链路打通。

## 审查要点
- ✅ CSRF：HMAC 签名的双提交 cookie（httponly、samesite=strict）+ Origin/Referer 校验。
- ✅ 输入校验：备注 1–200 字、标签 ≤250 字、关键词 ≤5 个且不能以 `-` 开头（防止变成 CLI 参数）、预算 0–100。
- ✅ HTMX 本地托管，无外部 CDN；关闭了 /docs、/openapi。
- ✅ 重试走后台子进程，夜间任务自身有文件锁，不会并发。

## 必须在 M3 修复
- **DNS 重绑定**：服务器不校验 Host。手机连着 Tailscale 时访问恶意网页，攻击者可把自己的域名解析到 100.125.59.79，同源读取简报并取得 CSRF token。修复：`TrustedHostMiddleware`，`allowed_hosts` 可配置，默认 `100.125.59.79`、`claude-vps`、`*.ts.net` 下的本机 MagicDNS 名、`127.0.0.1`/`localhost`（测试用）；加测试。
