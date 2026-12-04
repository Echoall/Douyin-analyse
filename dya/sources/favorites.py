from dya.cli.adapter import CliError
from dya.cli.shapes import favorites
from dya.models import Candidate


def collect_favorites(cli, previously_seen):
    return collect_list(cli, ("user", "favorites"), "favorite", previously_seen)


def collect_likes(cli, previously_seen):
    """点赞：和收藏一样只处理上线后新点的赞（首跑只记基线）。"""
    return collect_list(cli, ("user", "likes"), "like", previously_seen, pages=3)


def collect_history(cli, since_ms, pages=4):
    """观看历史：只要 since_ms 之后看过的作品。返回 (候选, 备注)。"""
    return collect_recent(cli, ("history", "video"), "history", since_ms, pages)


def collect_recent_likes(cli, since_ms, pages=3):
    """点赞：只要 since_ms 之后点的赞（按 ItemTimeMap 的点赞时间）。"""
    return collect_recent(cli, ("user", "likes"), "like", since_ms, pages)


def collect_recent(cli, command, source, since_ms, pages):
    candidates, notes, cursor = {}, [], ""
    for _ in range(pages):
        args = [*command, "--count", "30"]
        if cursor:
            args.extend(["--max-time", cursor])
        try:
            page = favorites(cli.run(*args))
        except CliError as error:
            notes.append(f"{source}: {error}")
            break
        times = page.times or {}
        oldest = None
        for video in page.videos:
            watched = times.get(video.id)
            if watched is not None:
                oldest = watched if oldest is None else min(oldest, watched)
            if watched is None or watched >= since_ms:
                candidates.setdefault(video.id, Candidate(video, source))
        if not page.has_more or (oldest is not None and oldest < since_ms):
            break
        if not page.cursor or not page.cursor.isdigit() or page.cursor == cursor:
            break
        cursor = page.cursor
    notes.append(f"{source}={len(candidates)}")
    return candidates, notes


def collect_list(cli, command, source, previously_seen, pages=5):
    all_ids = set()
    candidates = {}
    cursors = set()
    notes = []
    cursor = ""
    for _ in range(pages):
        args = [*command, "--count", "30"]
        if cursor:
            args.extend(["--max-time", cursor])
        try:
            page = favorites(cli.run(*args))
        except CliError as error:
            notes.append(f"{source}s: {error}")
            break
        all_ids.update(page.ids)
        if page.filtered:
            notes.append(f"{source}s_filtered={page.filtered}")
        if previously_seen is not None:
            for video in page.videos:
                if video.id not in previously_seen:
                    candidates.setdefault(video.id, Candidate(video, source))
        if not page.has_more:
            return candidates, all_ids, notes, True
        if not page.cursor or not page.cursor.isascii() or not page.cursor.isdigit() or page.cursor in cursors:
            notes.append(f"{source}s: CLI_INVALID_CURSOR")
            break
        cursor = page.cursor
        cursors.add(cursor)
    else:
        notes.append(f"{source}s_page_limit={pages}")
        return candidates, all_ids, notes, True
    return candidates, all_ids, notes, False
