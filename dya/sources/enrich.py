import json
import time

from dya.cli.adapter import CliError
from dya.cli.shapes import details, matched_followers, text_excerpt


def enrich(cli, repo, candidates):
    videos = [candidate.video for candidate in candidates]
    notes = []
    for start in range(0, len(videos), 20):
        batch = videos[start:start + 20]
        data = json.dumps({"VideoIds": [int(video.id) for video in batch], "PackLevel": 3})
        try:
            records = details(cli.run("video", "get", "--data", data))
        except CliError as error:
            notes.append(f"video_get: {error}")
            continue
        for video in batch:
            full = records.get(video.id)
            if full is None:
                continue
            video.title = full.title or video.title
            video.publish_ts = full.publish_ts or video.publish_ts
            video.likes = full.likes or video.likes
            video.comments = full.comments
            video.shares = full.shares
            video.collects = full.collects
            if full.author.nickname:
                video.author = full.author
            video.link = full.link or video.link

    for video in videos:
        try:
            full_text = text_excerpt(cli.run("video", "text", "--video-id", video.id))
            video.text = full_text or video.text
            video.text_status = "ok" if video.text else "empty"
        except CliError as error:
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
