from contextlib import closing
from dataclasses import replace
from datetime import date
from subprocess import CompletedProcess

import pytest
from fastapi.testclient import TestClient

from dya.cli.adapter import CliError, RealCli, unpack
from dya.cli.fake import FakeCli
from dya.config import Config
from dya.db.migrate import connect, migrate
from dya.db.repo import Repository
from dya.llm.client import FakeLLM
from dya.pipeline.nightly import run_nightly
from dya.web.app import create_app


DAY = date(2026, 12, 5)


@pytest.mark.parametrize("stream", ["stderr", "stdout"])
def test_cli_recognizes_cobra_unknown_command_without_storing_output(monkeypatch, stream):
    sent = []

    def no_network(args, **kwargs):
        sent.append(args)
        message = 'Error: unknown command "private-token-sample" for "douyin-open-cli user"'
        return CompletedProcess(args, 1, stdout=message if stream == "stdout" else "",
                                stderr=message if stream == "stderr" else "")

    monkeypatch.setattr("dya.cli.adapter.subprocess.run", no_network)
    with pytest.raises(CliError) as caught:
        RealCli(Config().cli_path).run("user", "likes", "--count", "30")
    assert caught.value.code == "CLI_COMMAND_REMOVED:user likes"
    assert str(caught.value) == "CLI_COMMAND_REMOVED:user likes"
    assert sent[0][-4:] == ["user", "likes", "--count", "30"]


def test_cli_recognizes_json_unknown_command_and_preserves_other_error_codes():
    response = {"ok": False, "error": {"code": "BAD", "message": "unknown command x"}}
    with pytest.raises(CliError, match="CLI_COMMAND_REMOVED:history video"):
        unpack(response, ("history", "video"))
    response["error"]["message"] = "the network is temporarily unavailable"
    with pytest.raises(CliError, match="^BAD$"):
        unpack(response, ("history", "video"))


@pytest.mark.parametrize("command", [("user", "likes"), ("history", "video"), ("video", "text"), ("auth", "status")])
def test_nightly_persists_version_and_removed_command_and_web_explains_it(tmp_path, command):
    cfg = replace(Config(), db_path=tmp_path / "brief.db", daily_limit=2, allowed_hosts=("testserver",))

    class MissingCommand(FakeCli):
        def run(self, *args):
            if args == ("--version",):
                return {"version": "douyin-open-cli version 1.0.10"}
            if args[:2] == command:
                raise CliError("CLI_COMMAND_REMOVED:" + " ".join(command))
            return super().run(*args)

    code = "CLI_COMMAND_REMOVED:" + " ".join(command)
    with closing(connect(cfg.db_path)) as db:
        migrate(db)
        repo = Repository(db)
        run = run_nightly(repo, MissingCommand(), FakeLLM(), cfg, DAY)
        assert "cli_version=1.0.10" in run["log"] and code in run["log"]
        if command in {("user", "likes"), ("history", "video")}:
            # 工单 #4：点赞 / 观看历史下线后只靠收藏，不算失败、不重试
            source = "like" if command == ("user", "likes") else "history"
            assert run["status"] == "ok" and run["error"] is None
            assert f"{source}_retired={code}" in run["log"]
            assert repo.get(f"nightly:{DAY}:sources")[source] == []
            return
        assert run["status"] == ("failed" if command == ("auth", "status") else "partial")
        assert run["error"] == code
    with TestClient(create_app(cfg, fake=True, auth=False)) as client:
        response = client.get("/runs")
        assert response.status_code == 200
        assert "CLI 版本 1.0.10" in response.text
        assert f"抖音 CLI 升级后删除了 {' '.join(command)} 命令" in response.text


def test_unrecognized_cli_version_output_is_not_saved(tmp_path):
    cfg = replace(Config(), db_path=tmp_path / "brief.db")

    class NoisyVersion(FakeCli):
        def run(self, *args):
            if args == ("--version",):
                return {"version": "something unexpected: private-token-sample"}
            return super().run(*args)

    with closing(connect(cfg.db_path)) as db:
        migrate(db)
        run = run_nightly(Repository(db), NoisyVersion(), FakeLLM(), cfg, DAY)
        assert "cli_version=unknown" in run["log"]
        assert "private-token-sample" not in run["log"]
