import json
import time

from dya import metrics
from dya.cli.adapter import REMOVED_CODE, REMOVED_PREFIX


def card_data(value, default):
    return json.loads(value) if value else default


def run_details(row):
    data = dict(row)
    data["cli_version"] = next(
        (line.partition("=")[2] for line in (data.get("log") or "").splitlines()
         if line.startswith("cli_version=")),
        "",
    )
    error = data.get("error") or ""
    data["removed_command"] = error.removeprefix(REMOVED_PREFIX) if REMOVED_CODE.fullmatch(error) else ""
    return data


BEAT_PREFIXES = ("开头：", "中段：", "结尾：", "开头:", "中段:", "结尾:")


def strip_beat(beat):
    for prefix in BEAT_PREFIXES:
        if beat.startswith(prefix):
            return beat[len(prefix):]
    return beat


def decode_item(row):
    data = dict(row)
    data["card"] = card_data(data.get("card"), None)
    raw = card_data(data.get("raw_json"), {})
    link = raw.get("link", "") or raw.get("share_url", "")
    data["link"] = link if isinstance(link, str) and link.startswith("https://") else ""
    # 展示用派生字段（设计规范 §2）：收藏是学习类内容的主信号；拿不到粉丝数时不显示倍数
    likes = data.get("likes") or 0
    collects = data.get("collects")
    data["save_ratio"] = (collects or 0) / likes if likes and collects is not None else None
    detail = card_data(data.get("score_detail"), {})
    data["viral_ratio"] = detail.get("viral_ratio")
    data["followers_known"] = bool(data.get("author_followers")) and not detail.get("followers_unknown", True)
    age = detail.get("age_days")
    if age is None and data.get("publish_ts"):
        age = max(0.0, (time.time() - data["publish_ts"]) / 86400)
    data["age_days"] = age
    data["daily_likes"] = round(likes / max(age or 1, 1)) if likes else 0
    if data["card"]:
        data["card"]["beats_display"] = [strip_beat(b) for b in data["card"].get("beats", [])]
    return data


def undo(repo, ident):
    """撤销一次入库 / 跳过 / 灵感：条目回到待处理，撤回因此产生的知识库卡片。"""
    db = repo.db
    with db:
        row = db.execute("SELECT * FROM brief_items WHERE id=?", (ident,)).fetchone()
        if row is None:
            return None
        if row["status"] == "pending":
            return row["run_date"]
        db.execute("UPDATE brief_items SET status='pending', note=NULL, acted_ts=NULL WHERE id=?", (ident,))
        db.execute("UPDATE kb_cards SET deleted=1 WHERE video_id=? AND brief_item_id=?", (row["video_id"], ident))
        metrics.record(db, "undo", row["run_date"], item_id=ident)
    return row["run_date"]


def act(repo, ident, action, note=None):
    db = repo.db
    with db:
        row = db.execute("SELECT * FROM brief_items WHERE id=?", (ident,)).fetchone()
        if row is None:
            return None
        day = row["run_date"]
        status = "skipped" if action == "skip" else "kept"
        note = note if action == "note" else row["note"]
        if (row["status"], row["note"]) == (status, note):
            return day
        now = int(time.time())
        db.execute(
            "UPDATE brief_items SET status=?, note=?, acted_ts=? WHERE id=?",
            (status, note, now, ident),
        )
        if status == "kept":
            card = card_data(row["card"], {})
            db.execute(
                """INSERT INTO kb_cards(video_id, brief_item_id, hook_type, angle, beats, pain_point,
                   takeaways, tags, note, created_ts, deleted, card) VALUES (?, ?, ?, ?, ?, ?, ?, '[]', ?, ?, 0, ?)
                   ON CONFLICT(video_id) DO UPDATE SET brief_item_id=excluded.brief_item_id,
                   hook_type=excluded.hook_type, angle=excluded.angle, beats=excluded.beats,
                   pain_point=excluded.pain_point, takeaways=excluded.takeaways, note=excluded.note,
                   card=excluded.card, deleted=0""",
                (
                    row["video_id"], ident, card.get("hook_type"), card.get("angle"),
                    json.dumps(card.get("beats", []), ensure_ascii=False), card.get("pain_point"),
                    json.dumps(card.get("takeaways", []), ensure_ascii=False), note, now, row["card"],
                ),
            )
        else:
            db.execute("UPDATE kb_cards SET deleted=1 WHERE video_id=?", (row["video_id"],))
        metrics.record(db, "act", day, item_id=ident, action=action)
        progress = metrics.progress(db, day)
        if progress["total"] and progress["completed"] == progress["total"]:
            metrics.once(db, "finish", day)
    return day


def library(repo, *, hook="", query="", tag="", ident=None):
    clauses = ["k.deleted=0"]
    parameters = []
    if ident is not None:
        clauses.append("k.id=?")
        parameters.append(ident)
    if hook:
        clauses.append("k.hook_type=?")
        parameters.append(hook)
    if query:
        clauses.append(
            """instr(lower(v.title || ' ' || COALESCE(v.text, '') || ' ' ||
               COALESCE(k.angle, '') || ' ' || COALESCE(k.note, '') || ' ' ||
               COALESCE(b.card, k.card, '') || ' ' || COALESCE(k.tags, '')), lower(?)) > 0"""
        )
        parameters.append(query)
    if tag:
        clauses.append("EXISTS(SELECT 1 FROM json_each(k.tags) WHERE value=?)")
        parameters.append(tag)
    records = repo.db.execute(
        """SELECT k.id, k.video_id, k.brief_item_id, k.hook_type, k.angle, k.beats, k.pain_point,
           k.takeaways, k.tags, k.note, k.created_ts, k.deleted,
           v.title, v.text, v.raw_json, v.author_name, v.likes, v.collects, v.comments,
           v.shares, v.publish_ts, COALESCE(b.card, k.card) AS card, b.card_status, b.score_detail
           FROM kb_cards k JOIN videos v ON v.id=k.video_id
           LEFT JOIN brief_items b ON b.id=k.brief_item_id
           WHERE """ + " AND ".join(clauses) + " ORDER BY k.created_ts DESC, k.id DESC",
        parameters,
    )
    return [
        {**decode_item(row), "tags": card_data(row["tags"], []),
         "takeaways": card_data(row["takeaways"], []), "beats": card_data(row["beats"], [])}
        for row in records
    ]
