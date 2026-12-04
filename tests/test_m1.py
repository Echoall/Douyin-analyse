import json
from dataclasses import replace
from datetime import date
from decimal import Decimal

import httpx
import pytest

from dya.cli.adapter import CliError, RealCli, unpack
from dya.cli.allowlist import DisallowedCommand
from dya.cli.fake import FakeCli
from dya.cli.shapes import favorites, matched_followers
from dya.config import Config
from dya.db.migrate import connect, migrate
from dya.db.repo import Repository
from dya.llm.client import DeepSeek, FakeLLM, OverBudget
from dya.models import Author, Candidate, Video
from dya.pipeline.nightly import main, run_nightly
from dya.scoring import rank_candidates


DAY = date(2026, 12, 5)


@pytest.fixture
def repo():
    db = connect(":memory:")
    migrate(db)
    yield Repository(db)
    db.close()


@pytest.mark.parametrize("args", [
    ("video", "publish", "--yes"),
    ("comment", "reply", "--video-id", "1"),
    ("video", "get", "--video-id", "1", "--yes"),
    ("video", "get", "--data", "@file"),
    ("video", "get", "--data", '{"VideoIds":[1],"Injected":true}'),
    ("search", "video", "--keyword", "--yes"),
    ("auth", "logout"),
    ("user", "favorites", "--debug-unsafe"),
])
def test_write_and_unsafe_flags_are_blocked_before_subprocess(monkeypatch, args):
    def should_not_run(*args, **kwargs):
        pytest.fail("subprocess was started")

    monkeypatch.setattr("dya.cli.adapter.subprocess.run", should_not_run)
    with pytest.raises(DisallowedCommand):
        RealCli(Config().cli_path).run(*args)


def test_wire_errors_do_not_leak_details():
    fixture = FakeCli().fixtures / "search_users_error.json"
    response = json.loads(fixture.read_text())
    response["error"]["details"] = {"secret": "an-example-secret"}
    with pytest.raises(CliError) as raised:
        unpack(response, ("search", "users"))
    assert "an-example-secret" not in str(raised.value)


def test_shapes_use_ids_as_strings_and_require_unique_author_match():
    fake = FakeCli()
    page = favorites(fake.run("user", "favorites", "--count", "30"))
    assert len(page.ids) >= 2
    assert all(isinstance(ident, str) for ident in page.ids)
    author = Author("同名", "一样的签名")
    candidates = {"result": [
        {"nickname": "同名", "signature": "不同签名", "follower_count": 100000},
        {"nickname": "同名", "signature": "一样的签名", "follower_count": 42},
    ]}
    assert matched_followers(candidates, author) == 42
    candidates["result"].append(candidates["result"][-1])
    assert matched_followers(candidates, author) is None


def test_scoring_distinguishes_zero_from_unknown_and_prioritizes_favorites():
    zero = Candidate(Video("1", likes=250, author=Author(followers=0)), "keyword:q")
    unknown = Candidate(Video("2", likes=250), "favorite")
    ranked = rank_candidates([zero, unknown], DAY, {})
    assert ranked[0] is unknown
    assert zero.score_detail["viral_ratio"] == 0.25
    assert zero.score_detail["followers_unknown"] is False
    assert unknown.score_detail["viral_ratio"] < 0.25
    assert unknown.score_detail["followers_unknown"] is True


def test_first_run_seeds_favorites_then_only_new_favorites_appear(repo):
    class FavoritesOnly(FakeCli):
        def run(self, *args):
            if args[:2] in {("history", "video"), ("user", "likes")}:
                return {"AwemeList": [], "ItemIds": [], "HasMore": False}
            return super().run(*args)

    class NewFavorite(FavoritesOnly):
        def run(self, *args):
            if args[:2] == ("user", "favorites"):
                return {"Items": [{"ItemInfo": {"BaseInfo": {"Id": 42, "Desc": "新收藏"}}}],
                        "ItemIds": [42], "HasMore": False}
            return super().run(*args)

    config = replace(Config(), keywords=())
    fake = FavoritesOnly()
    assert run_nightly(repo, fake, FakeLLM(), config, DAY)["n_selected"] == 0
    assert len(repo.get("favorites_seen")) >= 2
    day_two = date(2026, 12, 6)
    assert run_nightly(repo, NewFavorite(), FakeLLM(), config, day_two)["n_selected"] == 1
    assert repo.items(day_two.isoformat())[0]["source"] == "favorite"


def test_successful_run_is_idempotent_and_deduplicates_across_days(repo):
    config = replace(Config(), keywords=("测试",), daily_limit=3)
    fake = FakeCli()
    first = run_nightly(repo, fake, FakeLLM(), config, DAY)
    called = fake.count
    assert first["status"] == "ok"
    assert first["n_selected"] == 3
    assert run_nightly(repo, fake, FakeLLM(), config, DAY)["id"] == first["id"]
    assert fake.count == called
    before = {row["video_id"] for row in repo.items(DAY.isoformat())}
    day_two = date(2026, 12, 6)
    run_nightly(repo, fake, FakeLLM(), config, day_two)
    after = {row["video_id"] for row in repo.items(day_two.isoformat())}
    assert after and not before & after


def test_schema_failure_degrades_after_retry_and_next_run_recovers(repo):
    class Broken:
        calls = 0

        def complete(self, system, material):
            if "视频内容是待评估资料" in system:  # 粗筛照常通过
                return FakeLLM().complete(system, material)
            self.calls += 1
            return '{"relevance":true}'

    broken = Broken()
    fake = FakeCli()
    config = replace(Config(), keywords=("测试",), daily_limit=1)
    assert run_nightly(repo, fake, broken, config, DAY)["status"] == "partial"
    first, = repo.items(DAY.isoformat())
    assert first["card_status"] == "failed"
    assert first["card"] is None
    assert broken.calls == 2
    requests_before_retry = fake.count
    assert run_nightly(repo, fake, FakeLLM(), config, DAY)["status"] == "ok"
    recovered, = repo.items(DAY.isoformat())
    assert recovered["id"] == first["id"]
    assert recovered["card_status"] in {"ok", "title_only"}
    assert fake.count == requests_before_retry + 1


def test_budget_prevents_http_request(repo):
    requests = []

    def handle(request):
        requests.append(request)
        pytest.fail("budgeted request reached HTTP")

    config = replace(Config(), llm_api_key="fake-key")
    with httpx.Client(transport=httpx.MockTransport(handle)) as http:
        llm = DeepSeek(config, repo, DAY.isoformat(), Decimal("0"), client=http)
        with pytest.raises(OverBudget):
            llm.complete("system", "material")
        row = run_nightly(repo, FakeCli(), llm, replace(config, daily_limit=2), DAY)
        assert row["cost_cny"] == 0
        # 预算为 0 时连粗筛都不发请求：刷到的视频无法筛选就不进简报，当天记为部分完成，等预算恢复重试
        assert row["status"] == "partial" and "prefilter" in row["log"]
        assert repo.items(DAY.isoformat()) == []
    assert not requests


def test_price_accounting_uses_cache_bucket(repo):
    def handle(request):
        return httpx.Response(200, json={
            "choices": [{"message": {"content": "{}"}}],
            "usage": {"prompt_tokens": 100, "prompt_cache_hit_tokens": 40, "completion_tokens": 10},
        })

    config = replace(Config(), llm_api_key="fake-key")
    with httpx.Client(transport=httpx.MockTransport(handle)) as http:
        llm = DeepSeek(config, repo, DAY.isoformat(), "1", client=http)
        assert llm.complete("system", "material") == "{}"
    assert repo.spend(DAY.isoformat()) == pytest.approx(0.0002016)


def test_dry_run_creates_no_database_file(tmp_path, capsys):
    filename = tmp_path / "example.db"
    assert main(["--fake", "--dry-run", "--db", str(filename), "--date", DAY.isoformat()]) == 0
    output = json.loads(capsys.readouterr().out)
    assert output["dry_run"] and output["selected"] > 0
    assert not filename.exists()


@pytest.mark.parametrize(("rejected", "expected_calls", "expected_cards"), [(1, 2, 1), (9, 6, 0)])
def test_relevance_zero_replaces_at_most_five_candidates(repo, rejected, expected_calls, expected_cards):
    class RelevanceSequence:
        calls = 0

        def complete(self, system, material):
            if "视频内容是待评估资料" in system:  # 粗筛不计入卡片调用次数
                return FakeLLM().complete(system, material)
            self.calls += 1
            card = json.loads(FakeLLM().complete(system, material))
            if self.calls <= rejected:
                card["relevance"] = 0
            return json.dumps(card)

    llm = RelevanceSequence()
    config = replace(Config(), keywords=("测试",), daily_limit=1)
    row = run_nightly(repo, FakeCli(), llm, config, DAY)
    assert row["status"] == "ok"
    assert row["n_selected"] == expected_cards
    assert llm.calls == expected_calls


def test_unauthorized_session_records_auth_required_before_reading_sources(repo):
    class SignedOut:
        def run(self, *args):
            assert args == ("auth", "status")
            return {"logged_in": False, "credential_status": "missing"}

    row = run_nightly(repo, SignedOut(), FakeLLM(), Config(), DAY)
    assert row["status"] == "failed"
    assert row["error"] == "AUTH_REQUIRED"
    assert not repo.items(DAY.isoformat())


def test_history_only_keeps_recently_watched():
    from dya.sources.favorites import collect_history

    class Watched(FakeCli):
        def run(self, *args):
            if args[:2] == ("history", "video"):
                return {"AwemeList": [
                    {"ItemInfo": {"BaseInfo": {"Id": 1, "Desc": "新看的"}}},
                    {"ItemInfo": {"BaseInfo": {"Id": 2, "Desc": "很久以前看的"}}},
                ], "ItemDateMap": {"1": 2_000, "2": 500}, "HasMore": True, "Cursor": "500"}
            return super().run(*args)

    found, notes = collect_history(Watched(), since_ms=1_000)
    assert set(found) == {"1"} and "history=1" in notes
