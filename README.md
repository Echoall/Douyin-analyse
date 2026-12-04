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
