import json
from contextlib import closing
from datetime import date, datetime, time

from dya.db.migrate import connect, migrate
from dya.db.repo import Repository
from dya.hunt import pool
from dya.llm.client import LLMError
from dya.models import Candidate, Video
from dya.pipeline.nightly import collect
from dya.scoring import BEIJING
from dya.sources.prefilter import relevant


SECOND = 1
DAY = 86400
RUN_DAY = date(2026, 12, 5)
MIDNIGHT = int(datetime.combine(RUN_DAY, time.min, BEIJING).timestamp())


def list_payload(rows, timing=None, key="AwemeList"):
    result = {
        key: [
            {"ItemInfo": {"BaseInfo": {"Id": ident, "CreateTime": posted, "Desc": f"样本 {ident}"}}}
            for ident, posted, _ in rows
        ],
        "ItemIds": [ident for ident, _, _ in rows],
        "HasMore": False,
    }
    if timing:
        result[timing] = {str(ident): observed for ident, _, observed in rows}
    return result


class ClipHistory:
    def __init__(self, *, history=(), likes=(), favorites=()):
        self.payloads = {
            ("history", "video"): list_payload(history, "ItemDateMap"),
            ("user", "likes"): list_payload(likes, "ItemTimeMap"),
            ("user", "favorites"): list_payload(favorites, key="Items"),
        }

    def run(self, *args):
        return self.payloads[args[:2]]


def test_hunt_pool_filters_watch_and_publish_windows_and_deduplicates_all_sources():
    watch_edge = (MIDNIGHT - 7 * DAY) * 1000
    posted_edge = MIDNIGHT - 7 * DAY
    recent = MIDNIGHT - 3600
    cli = ClipHistory(
        history=[
            (1, recent, watch_edge + 2000),
            (2, recent, watch_edge),
            (3, recent, watch_edge - 1),
            (4, posted_edge - SECOND, watch_edge),
            (5, posted_edge, watch_edge),
        ],
        likes=[(1, recent, 0), (6, recent, 0)],
        favorites=[(1, recent, 0), (6, recent, 0), (7, recent, 0)],
    )
    found = {c.video.id: c.source for c in pool(cli, {"publish_time": 7}, [], now=MIDNIGHT)}
    assert found == {
        "1": "hunt:history", "2": "hunt:history", "5": "hunt:history",
        "6": "hunt:like", "7": "hunt:favorite",
    }
    without_publish_filter = {c.video.id for c in pool(cli, {"publish_time": 0}, [], now=MIDNIGHT)}
    assert "4" in without_publish_filter
    assert "3" not in without_publish_filter


def test_prefilter_keeps_successful_batches_and_reports_incomplete():
    class Batches:
        def complete(self, _, material):
            index = json.loads(material)["videos"][0]["i"]
            if index == 40:
                raise LLMError("LLM_HTTP_503")
            return json.dumps({"keep": [index]})

    candidates = [Candidate(Video(str(n + 1)), "history") for n in range(82)]
    selected, complete = relevant(Batches(), candidates, "账号", ["关键词"], 10)
    assert not complete
    assert [candidate.video.id for candidate in selected] == ["1", "81"]


def test_nightly_uses_inclusive_beijing_cutoffs_for_likes_and_history():
    history_edge = (MIDNIGHT - DAY) * 1000
    likes_edge = (MIDNIGHT - 30 * DAY) * 1000
    recent = MIDNIGHT - 3600
    cli = ClipHistory(
        history=[(4, recent, history_edge + 1), (5, recent, history_edge), (6, recent, history_edge - 1)],
        likes=[(1, recent, likes_edge + 1), (2, recent, likes_edge), (3, recent, likes_edge - 1)],
    )

    class AllRelevant:
        def complete(self, _, material):
            return json.dumps({"keep": [video["i"] for video in json.loads(material)["videos"]]})

    with closing(connect(":memory:")) as database:
        migrate(database)
        repo = Repository(database)
        selected, _, failed = collect(repo, cli, RUN_DAY.isoformat(), ["关键词"], AllRelevant(), "账号")
    assert not failed
    assert {item.video.id: item.source for item in selected} == {
        "1": "like", "2": "like", "4": "history", "5": "history",
    }
