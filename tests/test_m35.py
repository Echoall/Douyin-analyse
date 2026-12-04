import json
import re
from contextlib import closing
from dataclasses import replace
from datetime import date

import pytest
from fastapi.testclient import TestClient

from dya.cli.allowlist import DisallowedCommand, check
from dya.cli.fake import FakeCli
from dya.config import Config
from dya.db.migrate import connect, migrate
from dya.db.repo import Repository
from dya.llm.client import FakeLLM
from dya.pipeline.nightly import relevance_weight, rerank_by_relevance, run_nightly
from dya.web.app import create_app

DAY = date(2026, 12, 5)
ORIGIN = "http://testserver"


@pytest.fixture
def setup(tmp_path, monkeypatch):
    monkeypatch.setattr("dya.web.app.today", lambda: DAY.isoformat())
    cfg = replace(Config(), db_path=tmp_path / "b.db", daily_limit=3, keywords=("错题本",),
                  allowed_hosts=(*Config().allowed_hosts, "testserver"))
    with closing(connect(cfg.db_path)) as db:
        migrate(db)
        run_nightly(Repository(db), FakeCli(), FakeLLM(), cfg, DAY)
    with TestClient(create_app(cfg, fake=True)) as client:
        yield client, cfg


def token(response):
    return re.search(r'name="csrf" value="([^"]+)"', response.text).group(1)


@pytest.mark.parametrize("args", [
    ("auth", "login"), ("auth", "login", "--force"), ("auth", "login", "--begin", "--force"),
    ("auth", "logout"), ("auth", "login", "--complete", "--yes"),
])
def test_only_exact_login_commands_allowed(args):
    with pytest.raises(DisallowedCommand):
        check(args)


def test_login_commands_allowed():
    check(("auth", "login", "--begin"))
    check(("auth", "login", "--complete"))


def test_auth_page_flow_requires_csrf_and_shows_qr(setup):
    client, _ = setup
    page = client.get("/auth")
    assert page.status_code == 200 and "登录有效" in page.text
    assert page.headers["cache-control"] == "no-store"
    assert client.post("/auth/begin", data={"csrf": token(page)}).status_code == 403  # 没有 Origin
    begun = client.post("/auth/begin", data={"csrf": token(page)}, headers={"Origin": ORIGIN})
    assert begun.status_code == 200
    assert "data:image/png;base64," in begun.text and "在抖音中打开" in begun.text
    done = client.post("/auth/complete", data={"csrf": token(begun)}, headers={"Origin": ORIGIN})
    assert "登录成功" in done.text


def test_stats_page_reports_thresholds(setup):
    client, cfg = setup
    client.get("/")  # 记一次打开
    page = client.get("/stats")
    assert page.status_code == 200 and "七天看板" in page.text and "1 / 7" in page.text


def test_relevance_weight_and_rerank(setup):
    _, cfg = setup
    assert relevance_weight(json.dumps({"relevance": 3})) == pytest.approx(1.0)
    assert relevance_weight(json.dumps({"relevance": 1})) == pytest.approx(0.6)
    assert relevance_weight(None) == pytest.approx(0.8)
    with closing(connect(cfg.db_path)) as db:
        repo = Repository(db)
        items = repo.items(DAY.isoformat())
        first, last = items[0], items[-1]
        card = json.loads(first["card"]); card["relevance"] = 1
        boost = json.loads(last["card"]); boost["relevance"] = 3
        with db:
            db.execute("UPDATE brief_items SET card=?, score=1.0 WHERE id=?", (json.dumps(card), first["id"]))
            db.execute("UPDATE brief_items SET card=?, score=0.9 WHERE id=?", (json.dumps(boost), last["id"]))
        rerank_by_relevance(repo, DAY.isoformat())
        order = [row["id"] for row in repo.items(DAY.isoformat())]
        assert order.index(last["id"]) < order.index(first["id"])  # 0.9×1.0 > 1.0×0.6
