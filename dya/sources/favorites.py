from dya.cli.adapter import CliError
from dya.cli.shapes import favorites
from dya.models import Candidate


def collect_favorites(cli, previously_seen):
    all_ids = set()
    candidates = {}
    cursors = set()
    notes = []
    cursor = ""
    for _ in range(5):
        args = ["user", "favorites", "--count", "30"]
        if cursor:
            args.extend(["--max-time", cursor])
        try:
            page = favorites(cli.run(*args))
        except CliError as error:
            notes.append(f"favorites: {error}")
            break
        all_ids.update(page.ids)
        if page.filtered:
            notes.append(f"favorites_filtered={page.filtered}")
        if previously_seen is not None:
            for video in page.videos:
                if video.id not in previously_seen:
                    candidates.setdefault(video.id, Candidate(video, "favorite"))
        if not page.has_more:
            return candidates, all_ids, notes, True
        if not page.cursor or not page.cursor.isascii() or not page.cursor.isdigit() or page.cursor in cursors:
            notes.append("favorites: CLI_INVALID_CURSOR")
            break
        cursor = page.cursor
        cursors.add(cursor)
    else:
        notes.append("favorites_page_limit=5")
        return candidates, all_ids, notes, True
    return candidates, all_ids, notes, False
