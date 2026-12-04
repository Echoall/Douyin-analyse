import json
import re
import sqlite3
from contextlib import closing
from dataclasses import replace
from datetime import date

import pytest
from fastapi.testclient import TestClient

from dya import hunt, tickets
from dya.cli.fake import FakeCli
from dya.config import Config
from dya.db.migrate import connect, migrate
from dya.db.repo import Repository
from dya.web.app import create_app

ORIGIN = "http://testserver"


def token(response):
    return re.search(r'name="csrf" value="([^"]+)"', response.text).group(1)


@pytest.fixture
def cfg(tmp_path, monkeypatch):
    monkeypatch.setattr("dya.web.app.today", lambda: "2026-12-05")
    return replace(Config(), db_path=tmp_path / "t.db", allowed_hosts=(*Config().allowed_hosts, "testserver"))


@pytest.fixture
def client(cfg, monkeypatch):
    monkeypatch.setattr("dya.web.app.subprocess.Popen", lambda *a, **k: None)  # 后台进程在测试里手动跑
    with TestClient(create_app(cfg, fake=True, auth=False)) as c:
        yield c


def test_migration_upgrades_v1_database(tmp_path):
    path = tmp_path / "old.db"
    with closing(sqlite3.connect(path)) as db:
        db.executescript(open("dya/db/schema.sql").read())
        db.execute("PRAGMA user_version = 1")
        db.commit()
    with closing(connect(path)) as db:
        migrate(db)
        migrate(db)  # 幂等
        columns = {row[1] for row in db.execute("PRAGMA table_info(kb_cards)")}
        assert "card" in columns
        assert db.execute("PRAGMA user_version").fetchone()[0] == 2
        assert db.execute("SELECT COUNT(*) FROM tickets").fetchone()[0] == 0


def test_ticket_lifecycle_and_pending(cfg):
    with closing(connect(cfg.db_path)) as db:
        migrate(db)
        ident = tickets.create(db, "简报里能不能显示视频时长？\n多一点细节", "idea", "/")
        assert [row["id"] for row in tickets.pending(db)] == [ident]
        tickets.add_message(db, ident, "manager", "已加上，刷新简报就能看到。", status="done")
        assert tickets.pending(db) == []
        assert tickets.unread_replies(db) == 1
        tickets.mark_seen(db)
        assert tickets.unread_replies(db) == 0
        tickets.add_message(db, ident, "user", "还是没看到")  # 追问会重开
        assert db.execute("SELECT status FROM tickets WHERE id=?", (ident,)).fetchone()[0] == "new"
        assert [row["id"] for row in tickets.pending(db)] == [ident]
        with pytest.raises(ValueError):
            tickets.create(db, "   ")


def test_ticket_cli(cfg, capsys):
    with closing(connect(cfg.db_path)) as db:
        migrate(db)
        ident = tickets.create(db, "看板数字看不懂", "question")
    assert tickets.main(["--db", str(cfg.db_path), "pending", "--count"]) == 0
    assert capsys.readouterr().out.strip() == "1"
    assert tickets.main(["--db", str(cfg.db_path), "reply", str(ident), "已在看板加了说明", "--status", "done"]) == 0
    tickets.main(["--db", str(cfg.db_path), "show", str(ident)])
    out = capsys.readouterr().out
    assert "Manager" in out and "已在看板加了说明" in out and "已处理" in out


def test_feedback_page_flow(client):
    page = client.get("/feedback")
    assert page.status_code == 200 and "Manager 每小时看一次" in page.text
    assert client.post("/feedback", data={"csrf": token(page), "text": "x"}).status_code == 403  # 无 Origin
    sent = client.post("/feedback", data={"csrf": token(page), "text": "结构库想按日期排序", "kind": "idea"},
                       headers={"Origin": ORIGIN, "Referer": ORIGIN + "/kb"})
    assert sent.status_code == 200 and "结构库想按日期排序" in sent.text and "待处理" in sent.text
    ident = int(re.search(r'id="t(\d+)"', sent.text).group(1))
    reply = client.post(f"/feedback/{ident}/reply", data={"csrf": token(sent), "body": "补充：最新的在上面"},
                        headers={"Origin": ORIGIN})
    assert "补充：最新的在上面" in reply.text


def test_unread_badge_appears_after_manager_reply(client, cfg):
    page = client.get("/feedback")
    client.post("/feedback", data={"csrf": token(page), "text": "需要导出功能"}, headers={"Origin": ORIGIN})
    with closing(connect(cfg.db_path)) as db:
        ident = db.execute("SELECT id FROM tickets").fetchone()[0]
        tickets.add_message(db, ident, "manager", "做好了", status="done")
    home = client.get("/kb")
    assert 'class="badge"' in home.text
    client.get("/feedback")  # 打开反馈页即视为已读
    assert 'class="badge"' not in client.get("/kb").text


def test_hunt_end_to_end_with_fakes(client, cfg):
    page = client.get("/hunt")
    assert client.post("/hunt", data={"csrf": token(page), "query": "短"}, headers={"Origin": ORIGIN}).status_code == 200
    created = client.post("/hunt", data={"csrf": token(page), "query": "想找先晒成绩再讲错题整理方法的口播"},
                          headers={"Origin": ORIGIN})
    assert created.status_code == 200 and "正在" in created.text
    with closing(connect(cfg.db_path)) as db:
        ident = db.execute("SELECT id FROM hunts").fetchone()[0]
        result = hunt.run_hunt(Repository(db), FakeCli(), hunt.FakeHuntLLM(), cfg, ident)
        assert result["status"] == "ok", result["error"]
        rows = db.execute("SELECT * FROM hunt_results ORDER BY rank").fetchall()
        assert rows and all(row["match"] >= 1 for row in rows)
        assert rows[0]["match"] >= rows[-1]["match"] and rows[0]["card"]
    done = client.get(f"/hunt?id={ident}")
    assert "AI 的理解" in done.text and "错题本" in done.text and "非常符合" in done.text
    rid = rows[0]["id"]
    kept = client.post(f"/hunt/results/{rid}/keep", data={"csrf": token(done)},
                       headers={"Origin": ORIGIN, "HX-Request": "true"})
    assert kept.status_code == 200 and 'id="hunt"' in kept.text
    library = client.get("/kb")
    headline = json.loads(rows[0]["card"])["headline"]
    assert headline in library.text and "找对标" in library.text


def test_hunt_plan_validation_rejects_junk():
    with pytest.raises(ValueError):
        hunt.validate_plan(json.dumps({"keywords": ["只有一个"]}))
    plan = hunt.validate_plan(json.dumps({"keywords": ["错题本", "-yes", "错题本", "提分"], "publish_time": 99,
                                          "sort": "weird", "must": "不是数组"}))
    assert plan["keywords"] == ["错题本", "提分"] and plan["publish_time"] == 0 and plan["sort"] == "likes"
    assert plan["must"] == []


def test_hunt_history_is_separated_and_marks_current(client, cfg):
    with closing(connect(cfg.db_path)) as db:
        repo = Repository(db)
        ids = []
        for query in ("想找先晒成绩再讲错题整理方法的口播", "想找高三学生自己出镜讲作息的视频"):
            with db:
                db.execute("UPDATE hunts SET status='ok' WHERE status IN ('queued','running')")
            ident = hunt.create(db, query)
            hunt.run_hunt(repo, FakeCli(), hunt.FakeHuntLLM(), cfg, ident)
            ids.append(ident)
    latest = client.get("/hunt")
    assert "找过的记录（2 次）" in latest.text and "正在看" in latest.text
    assert latest.text.count('aria-current="page"') == 2  # 顶部导航 + 当前这一次
    assert "回到最新一次" not in latest.text
    older = client.get(f"/hunt?id={ids[0]}")
    assert f'href="/hunt?id={ids[0]}" aria-current="page"' in older.text
    assert "回到最新一次" in older.text and "找到 " in older.text
