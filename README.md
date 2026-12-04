# Douyin-analyse · 抖音对标雷达

每天把新收藏、近 30 天的点赞和前一日以来的观看记录整理成结构卡片。手机上可以看简报、保存灵感、在自己的视频池里找对标，以及向 Manager 提交反馈。

- [产品需求](docs/PRD-v1.md) · [技术规格](docs/SPEC-v1.0.md) · [抖音 CLI 接口实测](docs/ICD-douyin-cli.md)
- [进度](tasks/BOARD.md) · [执行者守则](AGENTS.md) · [入门笔记](docs/learning/)

## 运行方式

需要 Python 3.11 或以上。从仓库根目录安装依赖并跑离线样例。

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.lock
python -m pytest -q
python -m dya.pipeline.nightly --fake --db ./dya-fake.db
```

`--fake` 使用脱敏样例和本地模型替身。省略 `--db` 时，测试模式写入独立的 `dya-fake.db`。`--dry-run` 在内存数据库里预演，不调用真实模型。

本地预览需要设置密码。运行 `python -m dya.web.security`，按提示输入至少 12 位的密码两次。将生成的哈希放进私有配置的 `web_password_hash`。真实模式使用 `~/.config/dya/config.toml`，可参照 `deploy/config.example.toml`。

```sh
DYA_DB_PATH=./dya-fake.db DYA_WEB_FAKE=1 python -m uvicorn dya.web.app:app --host 127.0.0.1 --port 8787
```

打开 `http://127.0.0.1:8787/`，用刚设置的密码登录。关键词用于模型筛选点赞和观看记录。找对标从个人视频池检索。

刷到想保留的抖音作品时，复制分享文案，在「结构库 → 粘贴分享链接」提交。每批最多 5 个链接、2000 字。拆解完成后会直接入库，带「链接」标签。

## 部署

在能运行 `systemctl --user` 的 Linux x86_64 部署账号下，从最新的 `main` 执行安装脚本。

```sh
bash deploy/install.sh
```

安装脚本会更新依赖和用户服务。首次运行生成权限为 600 的 `~/.config/dya/config.toml`，已有配置会保留。保持服务监听 `127.0.0.1:8787`，使用 Cloudflare Tunnel 对外提供 HTTPS。把 DeepSeek 密钥 `llm_api_key`、`web_password_hash` 和随机 `web_secret` 保存在该私有配置，核对 `allowed_hosts` 包含本机与使用中的隧道域名。保存后重启网页服务。

```sh
systemctl --user restart dya-web.service
curl -fsS http://127.0.0.1:8787/healthz
journalctl --user -u dya-tunnel.service -b -o cat |
  sed -nE 's#.*(https://[a-zA-Z0-9-]+\.trycloudflare\.com).*#\1#p' |
  tail -n 1
```

最后一条命令显示本次启动发布的临时 HTTPS 网址。手机打开该网址后用密码登录。Quick Tunnel 进程重启后会生成新网址，普通代码部署只需重启网页服务。改密码时在部署机重新运行 `.venv/bin/python -m dya.web.security`，替换私有配置中的哈希并重启网页服务。旧会话随密码变更失效。

## 运维

```sh
systemctl --user status dya-web.service dya-tunnel.service dya-nightly.timer dya-backup.timer dya-feedback.timer
journalctl --user -u dya-web.service -u dya-nightly.service -u dya-backup.service -n 80
systemctl --user start dya-nightly.service
.venv/bin/python -m dya.pipeline.nightly --date 2026-12-05 --dry-run
.venv/bin/python -m dya.pipeline.nightly --date 2026-12-05
```

定时器每 15 分钟检查一次，使用设置中的北京时间判断是否该执行，当天已成功就跳过。手动重跑时把示例日期换成实际日期。遇到 `AUTH_REQUIRED`，在已登录的网站点击重新扫码，完成抖音授权后到运行页重试。凭据和完整 CLI 响应只供本地排查。

备份在北京时间 04:30 执行，通过 SQLite 在线备份接口在数据库同目录的 `backups/` 留存最近 14 份。手动备份用 `.venv/bin/python -m dya.db.backup`。

反馈页是 `/feedback`，Manager 的用户定时器每小时检查待办。在部署仓库根目录可以查看和处理工单。

```sh
.venv/bin/python -m dya.tickets pending
.venv/bin/python -m dya.tickets show ID
.venv/bin/python -m dya.tickets status ID doing
.venv/bin/python -m dya.tickets reply ID --file 回复.md --status done
```

工单权限、处理流程和其他状态见[反馈工单处理手册](docs/ops/FEEDBACK-AGENT.md)。
