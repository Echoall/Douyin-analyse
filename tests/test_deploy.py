from contextlib import closing
from datetime import date, datetime, timedelta, timezone
import json
import sqlite3

import pytest

from dya.config import load_config
from dya.db.backup import backup
from dya.db.migrate import connect, migrate
from dya.db.repo import Repository
from dya.pipeline.nightly import main, scheduled_skip
from dya.scoring import BEIJING


def test_schedule_uses_beijing_and_web_setting():
    with closing(connect(":memory:")) as db:
        migrate(db)
        repo = Repository(db)
        due = datetime(2026, 12, 4, 19, tzinfo=timezone.utc).astimezone(BEIJING)
        assert due.date() == date(2026, 12, 5)
        assert scheduled_skip(repo, due, due.date(), "03:00") is None
        assert scheduled_skip(repo, due, date(2026, 12, 4), "03:00") == "NOT_TODAY"
        with db:
            repo.put("settings.run_time", "04:00")
        assert scheduled_skip(repo, due, due.date(), "03:00") == "NOT_DUE"
        with db:
            repo.start(due.date().isoformat())
            repo.finish(due.date().isoformat(), "ok", 0, 0, [])
        assert scheduled_skip(repo, due + timedelta(hours=1), due.date(), "03:00") == "ALREADY_OK"


def test_scheduled_skip_does_not_instantiate_cli(tmp_path, monkeypatch, capsys):
    def should_not_construct(*args, **kwargs):
        pytest.fail("scheduled skip reached CLI")

    monkeypatch.setattr("dya.pipeline.nightly.RealCli", should_not_construct)
    db = tmp_path / "dya.db"
    assert main(["--scheduled", "--date", "2020-01-01", "--db", str(db)]) == 0
    assert json.loads(capsys.readouterr().out)["reason"] == "NOT_TODAY"
    with closing(connect(db)) as connection:
        assert connection.execute("SELECT COUNT(*) FROM runs").fetchone()[0] == 0


def test_online_backup_includes_wal_and_retains_recent_14(tmp_path):
    db = tmp_path / "dya.db"
    backups = tmp_path / "backups"
    first_day = date(2026, 12, 1)
    assert backup(db, backups, first_day) is None
    with closing(connect(db)) as writer:
        migrate(writer)
        with writer:
            writer.execute("INSERT INTO keywords(text) VALUES (?)", ("从 WAL 备份",))
        assert db.with_suffix(".db-wal").exists()
        for offset in range(16):
            latest = backup(db, backups, first_day + timedelta(days=offset))
        with closing(sqlite3.connect(latest)) as restored:
            assert restored.execute("SELECT text FROM keywords").fetchone()[0] == "从 WAL 备份"
        with writer:
            writer.execute("UPDATE keywords SET text=?", ("更新",))
        assert backup(db, backups, first_day + timedelta(days=15)) == latest
        with closing(sqlite3.connect(latest)) as restored:
            assert restored.execute("SELECT text FROM keywords").fetchone()[0] == "更新"
    assert len(list(backups.glob("dya-*.sqlite3"))) == 14
    assert not (backups / "dya-2026-12-02.sqlite3").exists()
    assert latest.stat().st_mode & 0o777 == 0o600
    assert not list(backups.glob(".dya-*.tmp"))


def test_host_configuration_accepts_names_and_suffix_wildcards_only(tmp_path, monkeypatch):
    monkeypatch.setenv("DYA_ALLOWED_HOSTS", "CLAUDE-VPS,*.trycloudflare.com,127.0.0.1")
    cfg = load_config(tmp_path / "absent.toml")
    assert cfg.bind_host == "127.0.0.1"  # 只监听本机，公网经 Cloudflare Tunnel 进来
    assert cfg.bind_port == 8787
    assert cfg.allowed_hosts == ("claude-vps", "*.trycloudflare.com", "127.0.0.1")
    for bad in ("*", "a*.b", "*.", "evil.com/x"):
        monkeypatch.setenv("DYA_ALLOWED_HOSTS", bad)
        with pytest.raises(ValueError, match="allowed_hosts"):
            load_config(tmp_path / "absent.toml")
