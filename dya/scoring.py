import math
from datetime import datetime, time
from zoneinfo import ZoneInfo


BEIJING = ZoneInfo("Asia/Shanghai")


def rate(totals, key):
    kept, skipped = totals.get(key, (0, 0))
    return (kept + 1) / (kept + skipped + 2)


def preference(source, totals, hook=None):
    kind, _, keyword = source.partition(":")
    values = [rate(totals, ("source", kind))]
    if keyword:
        values.append(rate(totals, ("keyword", keyword)))
    if hook:
        values.append(rate(totals, ("hook", hook)))
    return sum(values) / len(values)


def rank_candidates(candidates, day, totals, known_hooks=None):
    if not candidates:
        return []
    known_hooks = known_hooks or {}
    reference = datetime.combine(day, time(), BEIJING).timestamp()
    raw = []
    for candidate in candidates:
        video = candidate.video
        age = max(0, (reference - video.publish_ts) / 86400) if video.publish_ts else 7
        followers = video.author.followers
        ratio = video.likes / (max(followers, 1000) if followers is not None else max(age, 1) * 1000)
        raw.append((
            math.log1p(ratio), (video.collects or 0) / max(video.likes, 1),
            video.comments / max(video.likes, 1), math.exp(-age / 7),
            ratio, age, followers is None,
        ))

    ranges = [(min(col), max(col)) for col in zip(*raw)]

    def normalize(value, index):
        lower, upper = ranges[index]
        return (value - lower) / (upper - lower) if upper != lower else 0.5

    for candidate, (viral, save, talk, fresh, ratio, age, unknown) in zip(candidates, raw):
        hook = known_hooks.get(candidate.video.id)
        pref = preference(candidate.source, totals, hook)
        candidate.score = (
            0.35 * normalize(viral, 0) + 0.20 * normalize(save, 1)
            + 0.10 * normalize(talk, 2) + 0.10 * fresh + 0.25 * pref
            + {"favorite": 1.0, "like": 0.5}.get(candidate.source, 0.0)
        )
        candidate.score_detail = {
            "viral_ratio": ratio, "followers_unknown": unknown, "save_rate": save,
            "talk_rate": talk, "fresh": fresh, "age_days": age, "pref_weight": pref,
            "hook_preference": hook,
        }
    return sorted(candidates, key=lambda item: (-item.score, -item.video.publish_ts, item.video.id))
