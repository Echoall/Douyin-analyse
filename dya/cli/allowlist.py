"""Only these exact command and option combinations may reach the CLI."""

import json
from collections.abc import Sequence


class DisallowedCommand(ValueError):
    pass


OPTIONS = {
    ("user", "favorites"): {"--count", "--max-time", "--min-time"},
    ("user", "likes"): {"--count", "--max-time", "--min-time"},
    ("history", "video"): {"--count", "--max-time", "--min-time"},
    ("search", "video"): {"--keyword", "--publish-time", "--sort-type", "--count"},
    ("search", "users"): {"--keyword", "--count"},
    ("video", "get"): {"--video-id", "--data"},
    ("video", "text"): {"--video-id"},
}

INTEGER_OPTIONS = {"--count", "--min-time", "--max-time", "--publish-time", "--sort-type", "--video-id"}


def check(args: Sequence[str]) -> None:
    if tuple(args) in {("auth", "status"), ("--version",),
                       ("auth", "login", "--begin"), ("auth", "login", "--complete"),
                       ("user", "follower-count")}:
        return
    command, tail = tuple(args[:2]), args[2:]
    allowed = OPTIONS.get(command, set())
    if not allowed or len(tail) % 2:
        raise DisallowedCommand("Unsupported CLI command")
    options = dict(zip(tail[::2], tail[1::2]))
    if len(options) * 2 != len(tail) or not options.keys() <= allowed:
        raise DisallowedCommand("Unsupported or repeated CLI option")
    for name, value in options.items():
        if not value or value.startswith("-") or "\0" in value:
            raise DisallowedCommand("Unsafe CLI argument")
        if name in INTEGER_OPTIONS and (not value.isascii() or not value.isdigit()):
            raise DisallowedCommand("Expected an integer CLI argument")
    if "--video-id" in options and not 0 < int(options["--video-id"]) < 2**63:
        raise DisallowedCommand("Invalid video ID")
    if command[0] == "search" and "--keyword" not in options:
        raise DisallowedCommand("Search keyword required")
    if command == ("video", "text") and "--video-id" not in options:
        raise DisallowedCommand("Video ID required")
    if command == ("video", "get"):
        if set(options) == {"--data"}:
            _check_batch(options["--data"])
        elif set(options) != {"--video-id"}:
            raise DisallowedCommand("Provide exactly one video ID input")


def _check_batch(value: str) -> None:
    try:
        body = json.loads(value)
        ids = body["VideoIds"]
        if (
            not body.keys() <= {"VideoIds", "PackLevel"}
            or body.get("PackLevel", 3) != 3
            or not isinstance(ids, list)
            or not 1 <= len(ids) <= 20
            or any(type(item) is not int or not 0 < item < 2**63 for item in ids)
        ):
            raise ValueError
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        raise DisallowedCommand("Invalid video lookup body") from exc
