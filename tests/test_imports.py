import json
import re
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
from threading import Event

import httpx
import pytest
from fastapi.testclient import TestClient

from dya import imports
from dya.cli.fake import FakeCli
from dya.config import Config
from dya.db.migrate import connect, migrate
from dya.db.repo import Repository
from dya.llm.client import DeepSeek, FakeLLM, OverBudget
from dya.share_links import ShareLinkError, extract_links, resolve_id
from dya.web.app import create_app


VIDEO = "https://www.douyin.com/video/7123456789012345678"


def test_pasted_chinese_share_text_extracts_distinct_links_and_enforces_limits():
    text = "复制打开抖音，看这个视频 https://v.douyin.com/test1/，还有 " + VIDEO + "！\n" + VIDEO
    assert extract_links(text) == ["https://v.douyin.com/test1/", VIDEO]
    assert extract_links(f"<{VIDEO}>") == [VIDEO]
    with pytest.raises(ValueError, match="2000"):
        extract_links("先" * 2001)
    with pytest.raises(ValueError, match="5 个"):
        extract_links("\n".join(f"https://v.douyin.com/sample{n}/" for n in range(6)))
    with pytest.raises(ValueError, match="抖音链接"):
        extract_links("只有标题")


@pytest.mark.parametrize("url", [
    "http://www.douyin.com/video/3",
    "https://example.invalid/video/3",
    "https://www.douyin.com.example.invalid/video/3",
    "https://127.0.0.1/video/3",
    "https://www.douyin.com:443/video/3",
    "https://name@www.douyin.com/video/3",
])
def test_unsafe_urls_are_rejected_before_network(url):
    def forbidden(_):
        pytest.fail("a blocked URL reached the network")

    with httpx.Client(transport=httpx.MockTransport(forbidden)) as client:
        with pytest.raises(ShareLinkError, match="BAD_LINK"):
            resolve_id(url, client)


@pytest.mark.parametrize("location", [
    "https://example.invalid/video/3",
    "https://10.0.0.1/video/3",
    "http://www.iesdouyin.com/share/video/3",
    "https://www.iesdouyin.com:8443/share/video/3",
])
def test_each_redirect_is_checked_before_the_next_request(location):
    seen = []

    def redirect(request):
        seen.append(request.url.host)
        return httpx.Response(302, headers={"Location": location})

    with httpx.Client(follow_redirects=True, transport=httpx.MockTransport(redirect)) as client:
        with pytest.raises(ShareLinkError, match="UNSAFE_REDIRECT"):
            resolve_id("https://v.douyin.com/start/", client)
    assert seen == ["v.douyin.com"]


def test_short_link_walks_only_redirect_headers_and_does_not_fetch_destination():
    calls = []
    locations = ["/second/", "https://www.douyin.com/prepare/", f"{VIDEO}?from=share"]

    class HeadersOnly(httpx.SyncByteStream):
        def __iter__(self):
            pytest.fail("the parser read a response body")

    def respond(request):
        calls.append((request.url.host, request.url.path))
        target = locations[len(calls) - 1]
        return httpx.Response(302, headers={"Location": target}, stream=HeadersOnly())

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        assert resolve_id("https://v.douyin.com/start/", client) == "7123456789012345678"
        assert resolve_id("https://www.iesdouyin.com/share/video/123/", client) == "123"
        assert resolve_id("https://douyin.com/note/456/", client) == "456"
    assert calls == [("v.douyin.com", "/start/"), ("v.douyin.com", "/second/"), ("www.douyin.com", "/prepare/")]


def test_short_link_stops_after_three_hops():
    paths = []

    def respond(request):
        paths.append(request.url.path)
        return httpx.Response(302, headers={"Location": f"/next{len(paths)}/"})

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        with pytest.raises(ShareLinkError, match="REDIRECT_LIMIT"):
            resolve_id("https://v.douyin.com/start/", client)
    assert paths == ["/start/", "/next1/", "/next2/"]


@pytest.fixture
def cfg(tmp_path):
    return replace(Config(), db_path=tmp_path / "test.db", allowed_hosts=("testserver",))


def fixture_video(cli):
    payload = cli.fixture("video_get", "video", "get")
    return next(iter(payload["VideoInfo"]))


def test_import_ui_worker_batch_dedup_and_detail(cfg, monkeypatch):
    launches = []
    monkeypatch.setattr("dya.web.app.subprocess.Popen", lambda args, **kwargs: launches.append(args))
    cli = FakeCli()
    first = fixture_video(cli)
    second = str(int(first) + 1)

    with TestClient(create_app(cfg, fake=True, auth=False)) as client:
        kb = client.get("/kb")
        csrf = re.search(r'name="csrf" value="([^"]+)"', kb.text)[1]
        assert "粘贴分享链接" in kb.text
        assert client.post("/kb/imports", data={"csrf": csrf, "share_text": VIDEO}).status_code == 403
        submitted = client.post(
            "/kb/imports", headers={"Origin": "http://testserver"},
            data={"csrf": csrf, "share_text": f"好案例 https://v.douyin.com/one/\n"
                  f"https://www.douyin.com/note/{first}\nhttps://douyin.com/video/{second}"},
            follow_redirects=False,
        )
        assert submitted.status_code == 303
        page = client.get(submitted.headers["location"])
        assert 'hx-trigger="every 3s"' in page.text and page.text.count("解析中") == 3
        batch = int(submitted.headers["location"].split("=", 1)[1])
        assert launches[0][1:5] == ["-m", "dya.imports", "--id", str(batch)]
        assert launches[0][-1] == "--fake"

        def redirect(request):
            assert request.url.host == "v.douyin.com"
            return httpx.Response(302, headers={"Location": f"https://www.iesdouyin.com/share/video/{first}/"})

        with closing(connect(cfg.db_path)) as db, httpx.Client(transport=httpx.MockTransport(redirect)) as http:
            result = imports.run_import(Repository(db), cli, FakeLLM(), cfg, batch, http)
            assert result["status"] == "partial"
            assert [item["status"] for item in result["items"]] == ["kept", "duplicate", "failed"]
            assert result["items"][2]["error"] == "VIDEO_NOT_FOUND"
            record = db.execute("SELECT id, card, tags FROM kb_cards").fetchone()
            assert record["tags"] == '["链接"]' and json.loads(record["card"])["relevance"] == 2
            assert len([call for call in cli.calls if call[:2] == ("video", "get")]) == 1

            duplicate = imports.create(db, f"https://www.douyin.com/video/{first}")
            before = cli.count
            repeated = imports.run_import(Repository(db), cli, FakeLLM(), cfg, duplicate, http)
            assert repeated["items"][0]["status"] == "duplicate" and cli.count == before

        result_panel = client.get(f"/kb/imports/{batch}/panel", headers={"HX-Request": "true"})
        assert result_panel.headers.get("HX-Refresh") == "true"
        assert "已入库" in result_panel.text and "已在结构库" in result_panel.text
        assert "没有读取到作品" in result_panel.text and 'hx-trigger="every 3s"' not in result_panel.text
        assert "结构库还是空的" not in client.get(f"/kb?import_id={batch}").text
        detail = client.get(f"/kb/{record['id']}")
        assert "从练习中找出可验证的卡点" in detail.text
        assert "链接" in client.get("/kb", params={"tag": "链接"}).text
        deleted = client.post(f"/kb/{record['id']}/delete", headers={"Origin": "http://testserver"},
                              data={"csrf": csrf}, follow_redirects=False)
        assert deleted.status_code == 303
        assert client.get(f"/kb/{record['id']}").status_code == 404


def test_budget_exhaustion_leaves_article_unimported(cfg):
    cli = FakeCli()
    video_id = fixture_video(cli)

    def forbidden(request):
        pytest.fail("budget exhausted before request")

    with closing(connect(cfg.db_path)) as db:
        migrate(db)
        repo = Repository(db)
        with db:
            repo.record_llm("2026-12-05", "nightly", 10, 10, 0, 1, True)
        batch = imports.create(db, f"https://douyin.com/video/{video_id}")
        configured = replace(cfg, llm_api_key="fixture")
        with httpx.Client(transport=httpx.MockTransport(forbidden)) as client:
            llm = DeepSeek(configured, repo, "2026-12-05", 1, client=client)
            result = imports.run_import(repo, cli, llm, configured, batch, client)
        assert result["status"] == "failed"
        assert result["items"][0]["error"] == "LLM_BUDGET_EXHAUSTED"
        assert "今天的模型预算已经用完" in result["items"][0]["message"]
        assert db.execute("SELECT COUNT(*) FROM kb_cards").fetchone()[0] == 0


def test_reservations_share_the_budget_across_two_connections(cfg):
    with closing(connect(cfg.db_path)) as db:
        migrate(db)
    entered = Event()
    release = Event()

    def first_request(request):
        entered.set()
        assert release.wait(5)
        return httpx.Response(200, json={
            "choices": [{"message": {"content": "{}"}}],
            "usage": {"prompt_tokens": 100, "completion_tokens": 10},
        })

    def second_request(request):
        pytest.fail("a second process spent the reserved budget")

    def complete(respond):
        with closing(connect(cfg.db_path)) as db, httpx.Client(transport=httpx.MockTransport(respond)) as http:
            cfg_secret = replace(cfg, llm_api_key="fixture")
            llm = DeepSeek(cfg_secret, Repository(db), "2026-12-05", "0.008", client=http)
            return llm.complete("system", "input")

    with ThreadPoolExecutor(2) as executor:
        first = executor.submit(complete, first_request)
        try:
            assert entered.wait(5)
            other = executor.submit(complete, second_request)
            with pytest.raises(OverBudget):
                other.result(timeout=5)
        finally:
            release.set()
        assert first.result(timeout=5) == "{}"
