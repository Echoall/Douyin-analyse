"""CLI payload normalization. Wire fields are documented in the M0 ICD."""

from dataclasses import dataclass

from dya.cli.adapter import CliError
from dya.models import Author, Video


@dataclass
class FavoritePage:
    videos: list[Video]
    ids: set[str]
    cursor: str
    has_more: bool
    filtered: int
    times: dict | None = None   # 作品 ID → 毫秒时间戳（点赞时间 ItemTimeMap / 观看时间 ItemDateMap）


def object_value(value):
    return value if isinstance(value, dict) else {}


def rows(value):
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, dict)]


def string(value):
    return str(value) if isinstance(value, (str, int)) and not isinstance(value, bool) else ""


def count(value, default=0):
    try:
        return max(0, int(value))
    except (ValueError, TypeError, OverflowError):
        return default


def video_id(value):
    result = string(value)
    return result if result.isascii() and result.isdigit() and 0 < int(result) < 2**63 else ""


def item_video(item, fallback_id=""):
    info = object_value(item.get("ItemInfo"))
    base = object_value(info.get("BaseInfo"))
    stats = object_value(info.get("StatisticsInfo"))
    accounts = [
        object_value(account.get("BaseInfo"))
        for account in object_value(item.get("RelatedUserInfo")).values()
        if isinstance(account, dict)
    ]
    owner = string(base.get("OpenUserId"))
    exact = next((account for account in accounts if owner and string(account.get("OpenId")) == owner), None)
    identities = {
        (string(account.get("Nickname")), string(account.get("Signature")), string(account.get("UniqueId")))
        for account in accounts if account.get("Nickname")
    }
    if exact:
        author = Author(string(exact.get("Nickname")), string(exact.get("Signature")), string(exact.get("UniqueId")))
    elif len(identities) == 1:
        author = Author(*next(iter(identities)))
    else:
        author = Author()
    return Video(
        id=video_id(base.get("Id")) or video_id(fallback_id),
        title=string(base.get("ItemTitle") or base.get("Desc") or base.get("Caption")),
        publish_ts=count(base.get("CreateTime")),
        likes=count(stats.get("DiggCountI64")),
        comments=count(stats.get("CommentCountI64")),
        shares=count(stats.get("ShareCountI64")),
        collects=count(stats.get("CollectCount"), None),
        author=author,
        link=string(object_value(info.get("ShareInfo")).get("Url")),
    )


def favorites(payload):
    """收藏、点赞、观看历史共用的列表解析（CLI 1.0.10 实测三者条目结构相同）。"""
    if not ({"Items", "AwemeList", "ItemIds", "FilterReason"} & payload.keys()):
        raise CliError("CLI_FAVORITES_SHAPE")
    filtered = {video_id(key) for key in object_value(payload.get("FilterReason"))} - {""}
    items = [item_video(item) for item in rows(payload.get("Items") or payload.get("AwemeList"))]
    raw_times = object_value(payload.get("ItemTimeMap") or payload.get("ItemDateMap"))
    times = {video_id(key): count(value) for key, value in raw_times.items()}
    item_ids = payload.get("ItemIds")
    ids = {video_id(value) for value in item_ids} if isinstance(item_ids, list) else set()
    ids.update(video.id for video in items)
    return FavoritePage(
        [item for item in items if item.id and item.id not in filtered],
        (ids | filtered) - {""},
        string(payload.get("Cursor")),
        payload.get("HasMore") is True,
        len(filtered),
        times,
    )


def search_videos(payload):
    if not ({"video_list", "cursor", "has_more", "search_id"} & payload.keys()):
        raise CliError("CLI_VIDEO_SEARCH_SHAPE")
    videos = []
    for item in rows(payload.get("video_list")):
        ident = video_id(item.get("item_id"))
        if not ident:
            continue
        text = string(item.get("high_quality_text")).strip()
        videos.append(Video(
            id=ident,
            title=string(item.get("title")),
            publish_ts=count(item.get("create_time")),
            likes=count(object_value(item.get("statistics")).get("digg_count")),
            author=Author(nickname=string(item.get("nickname"))),
            link=string(item.get("link")),
            text=text,
            text_status="ok" if text else "empty",
        ))
    return videos


def details(payload):
    if not ({"VideoInfo", "NotExistVideos"} & payload.keys()):
        raise CliError("CLI_VIDEO_DETAILS_SHAPE")
    result = {}
    for ident, item in object_value(payload.get("VideoInfo")).items():
        video = item_video(object_value(item), ident)
        if video.id:
            result[video.id] = video
    return result


def text_excerpt(payload):
    return string(payload.get("high_quality_text")).strip()


def matched_followers(payload, author):
    if not ({"result", "cursor", "has_more", "search_id"} & payload.keys()):
        raise CliError("CLI_USER_SEARCH_SHAPE")
    matches = [
        count(row.get("follower_count"), None)
        for row in rows(payload.get("result"))
        if row.get("nickname") == author.nickname and row.get("signature") == author.signature
    ]
    return matches[0] if len(matches) == 1 else None
