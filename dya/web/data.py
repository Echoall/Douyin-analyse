import json
import time

from dya import metrics


def card_data(value, default):
    return json.loads(value) if value else default


def decode_item(row):
    data = dict(row)
    data["card"] = card_data(data.get("card"), None)
    raw = card_data(data.get("raw_json"), {})
    link = raw.get("link", "")
    data["link"] = link if link.startswith("https://") else ""
    return data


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
                   takeaways, tags, note, created_ts, deleted) VALUES (?, ?, ?, ?, ?, ?, ?, '[]', ?, ?, 0)
                   ON CONFLICT(video_id) DO UPDATE SET brief_item_id=excluded.brief_item_id,
                   hook_type=excluded.hook_type, angle=excluded.angle, beats=excluded.beats,
                   pain_point=excluded.pain_point, takeaways=excluded.takeaways, note=excluded.note, deleted=0""",
                (
                    row["video_id"], ident, card.get("hook_type"), card.get("angle"),
                    json.dumps(card.get("beats", []), ensure_ascii=False), card.get("pain_point"),
                    json.dumps(card.get("takeaways", []), ensure_ascii=False), note, now,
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
               COALESCE(b.card, '') || ' ' || COALESCE(k.tags, '')), lower(?)) > 0"""
        )
        parameters.append(query)
    if tag:
        clauses.append("EXISTS(SELECT 1 FROM json_each(k.tags) WHERE value=?)")
        parameters.append(tag)
    records = repo.db.execute(
        """SELECT k.*, v.title, v.text, v.raw_json, v.author_name, b.card, b.card_status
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
