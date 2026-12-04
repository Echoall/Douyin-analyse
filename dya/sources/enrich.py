import time

from dya.cli.adapter import CliError
from dya.cli.shapes import text_excerpt


# 2026-12-05 实测（ICD §10）：video get 已下线；video text 对别人的作品返回"只能查自己的视频"。
# 这两种是永久限制：不算失败、不触发重试，文本退回标题与描述。
PERMANENT = ("28001056", "28001007")


def permanent(error):
    return any(code in str(error.code) for code in PERMANENT)


def enrich(cli, repo, candidates):
    videos = [candidate.video for candidate in candidates]
    notes = []
    restricted = False
    for video in videos:
        if restricted:
            video.text_status = "restricted" if not video.text else video.text_status
            continue
        try:
            full_text = text_excerpt(cli.run("video", "text", "--video-id", video.id))
            video.text = full_text or video.text
            video.text_status = "ok" if video.text else "empty"
        except CliError as error:
            if permanent(error):
                restricted = True  # 同一次运行里不再对其他作品调用
                video.text_status = "restricted"
                notes_tag = f"text_restricted={error.code}"
                if notes_tag not in notes:
                    notes.append(notes_tag)
                continue
            video.text_status = "ok" if video.text else "error"
            notes.append(f"video_text: {error}")

    # CLI 1.0.10 起「搜索用户」已下线（2026-12-04 实测），作者粉丝数只用缓存里已有的
    expiry = int(time.time()) - 7 * 24 * 3600
    for video in videos:
        author = video.author
        if author.nickname:
            stored = repo.saved_author(author.key, expiry)
            if stored is not None:
                author.followers = stored["followers"]
    return notes
