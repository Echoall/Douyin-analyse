# Douyin-analyse · 抖音对标雷达

每天凌晨自动把你的新收藏和赛道爆款拆成"结构卡片"，早上 10 分钟在手机上看完、入库，沉淀成自己的爆款结构库。v1 只给项目发起人自用。

- 产品需求：[docs/PRD-v1.md](docs/PRD-v1.md)
- 技术规格：[docs/SPEC-v1.0.md](docs/SPEC-v1.0.md)
- 抖音 CLI 接口实测：[docs/ICD-douyin-cli.md](docs/ICD-douyin-cli.md)
- 进度：[tasks/BOARD.md](tasks/BOARD.md)
- 执行者守则：[AGENTS.md](AGENTS.md)
- 入门笔记：[docs/learning/](docs/learning/)

## 运行方式
需要 Python 3.11 或以上。从仓库根目录安装依赖并跑离线样例。

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.lock
python -m pytest -q
python -m dya.pipeline.nightly --fake --date 2026-12-05
```

`--fake` 使用脱敏 CLI 样例和本地模型替身，默认写入与真实模式分开的 `dya-fake.db`。用 `--db PATH` 可指定其他数据库。加 `--dry-run` 可以用内存数据库预览。

真实模式读取 `~/.config/dya/config.toml`，参考 `deploy/config.example.toml`。启动前确认抖音 CLI 已授权，模型密钥放私有配置或 `DEEPSEEK_API_KEY`。

### 手机端页面

先生成当天的测试简报，再用同一个离线数据库启动页面。

```sh
python -m dya.pipeline.nightly --fake --db ./dya-fake.db
DYA_DB_PATH=./dya-fake.db DYA_WEB_FAKE=1 python -m uvicorn dya.web.app:app --host 127.0.0.1 --port 8787
```

打开 `http://127.0.0.1:8787/`。简报的入库和跳过会刷新处理进度，写灵感会自动入库。知识库支持全文、钩子和标签筛选。设置里的生成时间是北京时间，定时服务在 M3 接入。

## 部署

在连接 Tailscale 的 Linux 部署机上，使用能运行 `systemctl --user` 的账号。从最新的 `main` 检出仓库后运行安装脚本。

```sh
bash deploy/install.sh
```

安装脚本使用 Python 3.11 或以上、curl 和 systemd 用户服务。首次运行生成权限为 600 的 `~/.config/dya/config.toml`。重新运行会更新依赖及服务文件，并保留已有配置。

在私有配置文件中填入 DeepSeek 密钥 `llm_api_key`。服务默认监听 `100.125.59.79:8787`。如果部署机的 Tailscale IPv4 或 MagicDNS 名称不同，更新 `bind_host`、`allowed_hosts`。使用 MagicDNS 完整域名时，填入本机的确切域名。保存后运行 `systemctl --user restart dya-web.service`。手机连上 Tailscale 后，打开该地址。用 `/healthz` 检查服务状态。

## 运维

```sh
systemctl --user status dya-web.service dya-nightly.timer dya-backup.timer
journalctl --user -u dya-web.service -u dya-nightly.service -u dya-backup.service -n 80
systemctl --user start dya-nightly.service
.venv/bin/python -m dya.pipeline.nightly --date 2026-12-05 --dry-run
.venv/bin/python -m dya.pipeline.nightly --date 2026-12-05
```

定时器每 15 分钟检查一次。到设置页指定的北京时间才执行，当天已成功则跳过。临时手动重跑用最后一条命令并换成实际日期。服务连续失败时，可在运行日志看错误代码。

出现 `AUTH_REQUIRED` 时，在部署账号下运行 `douyin-open-cli auth login`，用抖音扫码确认。再运行 `douyin-open-cli auth status` 核对授权，在网页的运行日志页重试。日志和仓库都不要附授权二维码、凭据或完整响应。

备份在北京时间 04:30 通过 SQLite 在线备份接口执行，默认在数据库同目录的 `backups/` 保留 14 份。可以用 `.venv/bin/python -m dya.db.backup` 手动触发。
