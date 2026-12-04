import json
import time


def record(db, kind, day, **values):
    db.execute(
        "INSERT INTO events(ts, type, payload) VALUES (?, ?, ?)",
        (int(time.time()), kind, json.dumps({"date": day, **values}, ensure_ascii=False)),
    )


def once(db, kind, day):
    if db.execute(
        "SELECT 1 FROM events WHERE type=? AND json_extract(payload, '$.date')=? LIMIT 1",
        (kind, day),
    ).fetchone() is None:
        record(db, kind, day)


def progress(db, day):
    totals = db.execute(
        """SELECT COUNT(*) AS total, COUNT(CASE WHEN status != 'pending' THEN 1 END) AS completed,
           COUNT(CASE WHEN status = 'kept' THEN 1 END) AS kept,
           COUNT(CASE WHEN note IS NOT NULL AND note != '' THEN 1 END) AS ideas
           FROM brief_items WHERE run_date=?""", (day,)
    ).fetchone()
    start, finish = db.execute(
        """SELECT MIN(CASE WHEN type='open' THEN ts END), MIN(CASE WHEN type='finish' THEN ts END)
           FROM events WHERE json_extract(payload, '$.date')=?""", (day,)
    ).fetchone()
    return {**dict(totals), "seconds": max(0, finish - start) if start is not None and finish is not None else None}
