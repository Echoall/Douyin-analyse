from dya.cli.shapes import search_videos
from dya.models import Candidate


def keyword_candidates(cli, keyword):
    data = cli.run("search", "video", "--keyword", keyword, "--publish-time", "7",
                   "--sort-type", "1", "--count", "10")
    return [Candidate(video, f"keyword:{keyword}") for video in search_videos(data)]
