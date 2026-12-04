import re
from contextlib import closing
from dataclasses import replace
from datetime import date

import pytest
from fastapi.testclient import TestClient

from dya.cli.fake import FakeCli
from dya.config import Config
from dya.db.migrate import connect, migrate
from dya.db.repo import Repository
from dya.llm.client import FakeLLM
from dya.pipeline.nightly import run_nightly
from dya.web.app import create_app


DAY = date(2026, 12, 5)
ORIGIN = "http://testserver"


@pytest.fixture
def web(tmp_path, monkeypatch):
    monkeypatch.setattr("dya.web.app.today", lambda: DAY.isoformat())
    cfg = replace(Config(), db_path=tmp_path / "brief.db", daily_limit=2, keywords=("错题本",),
                  allowed_hosts=(*Config().allowed_hosts, "testserver", "claude-vps.office.ts.net"))
    with closing(connect(cfg.db_path)) as db:
        migrate(db)
        repo = Repository(db)
        assert run_nightly(repo, FakeCli(), FakeLLM(), cfg, DAY)["n_selected"] == 2
        ids = [item["id"] for item in repo.items(DAY.isoformat())]
    with TestClient(create_app(cfg, fake=True, auth=False)) as client:
        yield client, ids, cfg


def csrf(response):
    return re.search(r'name="csrf" value="([^"]+)"', response.text).group(1)


def test_brief_actions_htmx_and_library(web):
    client, ids, config = web
    home = client.get("/")
    assert home.status_code == 200
    assert 'id="count"><b>0</b> / 2' in home.text
    token = csrf(home)
    keep = client.post(f"/items/{ids[0]}/note",
                       data={"csrf": token, "note": "把原题放在前面"},
                       headers={"Origin": ORIGIN, "HX-Request": "true"})
    assert keep.status_code == 200
    assert "<!doctype html>" not in keep.text
    assert 'id="brief"' in keep.text and 'data-done="1"' in keep.text
    assert "已入库" in keep.text
    skip = client.post(f"/items/{ids[1]}/skip", data={"csrf": token},
                       headers={"Referer": f"{ORIGIN}/", "HX-Request": "true"})
    assert "今天的看完了" in skip.text and 'data-done="2"' in skip.text

    library = client.get("/kb", params={"hook": "提问", "q": "原题"})
    assert "把原题放在前面" in library.text
    with closing(connect(config.db_path)) as db:
        kb_id = db.execute("SELECT id FROM kb_cards").fetchone()[0]
        history = dict(db.execute("SELECT type, COUNT(*) FROM events GROUP BY type").fetchall())
        assert history == {"open": 1, "act": 2, "finish": 1}
    details = client.get(f"/kb/{kb_id}")
    assert "原文（仅备查" in details.text
    assert client.post(f"/kb/{kb_id}/tags", data={"csrf": token, "tags": "选题，备课"},
                       headers={"Origin": ORIGIN}, follow_redirects=False).status_code == 303
    assert "把原题放在前面" in client.get("/kb", params={"tag": "备课"}).text
    assert client.post(f"/kb/{kb_id}/delete", data={"csrf": token},
                       headers={"Origin": ORIGIN}, follow_redirects=False).status_code == 303
    assert client.get(f"/kb/{kb_id}").status_code == 404


def test_csrf_rejects_cross_origin_absent_origin_and_bad_token(web):
    client, ids, _ = web
    token = csrf(client.get("/"))
    endpoint = f"/items/{ids[0]}/keep"
    assert client.post(endpoint, data={"csrf": token}).status_code == 403
    assert client.post(endpoint, data={"csrf": token},
                       headers={"Origin": "http://testserver.evil.example"}).status_code == 403
    assert client.post(endpoint, data={"csrf": "invalid"}, headers={"Origin": ORIGIN}).status_code == 403
    assert 'id="count"><b>0</b> / 2' in client.get("/").text


def test_host_allowlist_rejects_other_tailscale_names_and_accepts_configured_names(web):
    client, _, _ = web
    for host in ("unknown.example", "another.office.ts.net", "localhost.unknown.example"):
        denied = client.get("/", headers={"Host": host})
        assert denied.status_code == 400
        assert "晨报" not in denied.text
        assert not denied.cookies
    for host in ("127.0.0.1:8787", "localhost", "claude-vps.office.ts.net"):
        assert client.get("/", headers={"Host": host}).status_code == 200


def test_save_settings_health_manifest_and_retry(web, monkeypatch):
    client, _, config = web
    assert client.get("/healthz").json() == {"status": "ok"}
    assert client.get("/static/manifest.webmanifest").json()["start_url"] == "/"
    settings = client.get("/settings")
    token = csrf(settings)
    saved = client.post("/settings", data={
        "csrf": token, "keywords": "课堂提问\n复习笔记", "daily_limit": "5",
        "budget": "0.25", "run_time": "04:30",
    }, headers={"Origin": ORIGIN})
    assert saved.status_code == 200
    assert "课堂提问" in saved.text and 'value="04:30"' in saved.text
    with closing(connect(config.db_path)) as db, db:
        repo = Repository(db)
        assert repo.keywords(config.keywords) == ["课堂提问", "复习笔记"]
        assert repo.get("settings.budget_cny") == "0.25"
        db.execute("UPDATE runs SET status='failed', error='AUTH_REQUIRED'")
    assert "重新扫码" in client.get("/runs").text
    launched = []
    monkeypatch.setattr("dya.web.app.subprocess.Popen", lambda args, **opts: launched.append(args))
    retry = client.post("/runs/retry", data={"csrf": token}, headers={"Origin": ORIGIN},
                        follow_redirects=False)
    assert retry.status_code == 303
    assert len(launched) == 1
    assert "dya.pipeline.nightly" in launched[0]
    assert "--fake" in launched[0]
