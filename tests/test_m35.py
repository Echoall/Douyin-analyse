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
    with TestClient(create_app(cfg, fake=True, auth=False)) as client:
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
    assert page.status_code == 200 and "七天试用" in page.text and "1<span>/7</span>" in page.text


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


def test_undo_restores_pending_and_removes_card(setup):
    client, cfg = setup
    home = client.get("/")
    ident = re.search(r'data-id="(\d+)"', home.text).group(1)
    kept = client.post(f"/items/{ident}/keep", data={"csrf": token(home)},
                       headers={"Origin": ORIGIN, "HX-Request": "true"})
    assert f'data-undo="{ident}"' in kept.text and "已入库" in kept.text
    assert client.post(f"/items/{ident}/undo", data={"csrf": "bad"}, headers={"Origin": ORIGIN}).status_code == 403
    undone = client.post(f"/items/{ident}/undo", data={"csrf": token(home)},
                         headers={"Origin": ORIGIN, "HX-Request": "true"})
    assert 'data-done="0"' in undone.text and "data-undo" not in undone.text
    with closing(connect(cfg.db_path)) as db:
        assert db.execute("SELECT COUNT(*) FROM kb_cards WHERE deleted=0").fetchone()[0] == 0
        assert db.execute("SELECT status FROM brief_items WHERE id=?", (ident,)).fetchone()[0] == "pending"


def test_no_percentages_over_100_and_no_estimated_multiplier(setup):
    client, cfg = setup
    with closing(connect(cfg.db_path)) as db, db:
        db.execute("UPDATE videos SET collects = likes * 2")
        db.execute("UPDATE brief_items SET score_detail = json_set(score_detail, '$.followers_unknown', json('true'))")
    page = client.get("/").text
    assert "比赞还多" in page
    assert not re.search(r"赞的 (\d{3,})%", page)
    assert "日均赞" in page and "赞 / 粉丝" not in page


EXPIRED = {"logged_in": False, "credential_status": "expired", "expires_at": "2026-12-04T08:37:57+01:00"}
MISSING = {"logged_in": False, "credential_status": "missing", "reauthorization_required": True,
           "reauthorization_reason": "credentials_missing"}


def test_expired_access_token_refreshes_instead_of_failing(tmp_path):
    cfg = replace(Config(), db_path=tmp_path / "x.db", daily_limit=2, keywords=("错题本",))
    cli = FakeCli(auth=EXPIRED)
    with closing(connect(cfg.db_path)) as db:
        migrate(db)
        run = run_nightly(Repository(db), cli, FakeLLM(), cfg, DAY)
    assert run["status"] == "ok" and run["error"] is None
    assert ("user", "favorites", "--count", "1") in cli.calls  # 用只读调用触发续期


def test_missing_credentials_fail_fast_without_business_calls(tmp_path):
    cfg = replace(Config(), db_path=tmp_path / "y.db", daily_limit=2, keywords=("错题本",))
    cli = FakeCli(auth=MISSING)
    with closing(connect(cfg.db_path)) as db:
        migrate(db)
        run = run_nightly(Repository(db), cli, FakeLLM(), cfg, DAY)
    assert run["status"] == "failed" and run["error"] == "AUTH_REQUIRED"
    assert cli.calls == [("--version",), ("auth", "status")]


def test_auth_page_does_not_ask_to_rescan_when_token_merely_expired(setup, monkeypatch):
    client, _ = setup
    monkeypatch.setattr(FakeCli, "run", lambda self, *a: dict(EXPIRED) if a == ("auth", "status") else {})
    page = client.get("/auth")
    assert "登录有效" in page.text and "自动续期" in page.text and "需要重新扫码" not in page.text
