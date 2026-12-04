import json
from pathlib import Path

from dya.cli.adapter import unpack
from dya.cli.allowlist import check
from dya.cli.shapes import details, search_videos


class FakeCli:
    def __init__(self, fixtures: Path | None = None, auth: dict | None = None):
        self.fixtures = fixtures or Path(__file__).resolve().parents[2] / "tests/fixtures/cli"
        self.count = 0
        self.calls = []
        self.auth = auth

    def fixture(self, name, *args):
        return unpack(json.loads((self.fixtures / f"{name}.json").read_text()), args)

    def run(self, *args: str) -> dict:
        check(args)
        self.count += 1
        self.calls.append(args)
        command = args[:2]
        opts = dict(zip(args[2::2], args[3::2]))
        if args == ("--version",):
            return {"version": "fixture"}
        if command == ("auth", "status"):
            return self.auth or {"logged_in": True, "credential_status": "valid", "expires_at": "2026-12-05T08:00:00+01:00"}
        if args == ("auth", "login", "--begin"):
            return {"status": "pending", "qr_image_path": str(self.fixtures.parent / "qr.png"),
                    "verification_url": "https://example.invalid/scan", "expires_at": "2026-12-05T03:00:00+01:00",
                    "retry_after_seconds": 1}
        if args == ("auth", "login", "--complete"):
            return {"status": "success"}
        name = "_".join(command).replace("-", "_")
        content = self.fixture(name, *args)
        if command == ("history", "video"):
            # 离线测试不依赖真实观看时间：去掉时间映射，让候选池每天固定（时间窗口另有单测）
            content = {key: value for key, value in content.items() if key != "ItemDateMap"}
        if command in {("user", "favorites"), ("user", "likes"), ("history", "video")} and "--max-time" in opts:
            return {"Items": [], "AwemeList": [], "ItemIds": [], "HasMore": False}
        if command == ("video", "get"):
            ids = json.loads(opts["--data"])["VideoIds"] if "--data" in opts else [opts["--video-id"]]
            wanted = set(map(str, ids))
            available = content.get("VideoInfo", {})
            return {
                "VideoInfo": {key: value for key, value in available.items() if key in wanted},
                "NotExistVideos": sorted(wanted - available.keys()),
            }
        if command == ("video", "text"):
            searchable = self.fixture("search_video", "search", "video")
            text_by_id = {video.id: video.text for video in search_videos(searchable)}
            known = details(self.fixture("video_get", "video", "get"))
            ident = opts["--video-id"]
            if ident in known:
                return {**content}
            return {"high_quality_text": text_by_id.get(ident, "")}
        return content
