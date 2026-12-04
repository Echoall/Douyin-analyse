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

    checked = set()
    expiry = int(time.time()) - 7 * 24 * 3600
    for video in videos:
        author = video.author
        if not author.nickname or not author.unique_id:
            continue
        stored = repo.saved_author(author.key, expiry)
        if stored is not None:
            author.followers = stored["followers"]
            continue
        if author.key in checked or len(checked) >= 20:
            continue
        checked.add(author.key)
        try:
            users = cli.run("search", "users", "--keyword", author.nickname, "--count", "5")
            author.followers = matched_followers(users, author)
            repo.save_author(author)
        except CliError as error:
            notes.append(f"search_users: {error}")
    return notes
