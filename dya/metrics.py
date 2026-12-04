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


THRESHOLDS = {"open_days": 5, "avg_seconds": 600, "keep_rate": (0.2, 0.7), "ideas": 3}


def week(db, end_day, days=7):
    """近 7 天的使用度量，对照 PRD §6 的门槛。"""
    from datetime import date, timedelta
    end = date.fromisoformat(end_day)
    rows = []
    for offset in range(days - 1, -1, -1):
        day = (end - timedelta(days=offset)).isoformat()
        p = progress(db, day)
        opened = db.execute(
            "SELECT 1 FROM events WHERE type='open' AND json_extract(payload, '$.date')=? LIMIT 1", (day,)
        ).fetchone() is not None
        rows.append({"day": day, "opened": opened, **p})
    timed = [r["seconds"] for r in rows if r["seconds"] is not None]
    completed = sum(r["completed"] for r in rows)
    kept = sum(r["kept"] for r in rows)
    summary = {
        "open_days": sum(r["opened"] for r in rows),
        "avg_seconds": round(sum(timed) / len(timed)) if timed else None,
        "keep_rate": kept / completed if completed else None,
        "ideas": sum(r["ideas"] for r in rows),
    }
    low, high = THRESHOLDS["keep_rate"]
    passed = {
        "open_days": summary["open_days"] >= THRESHOLDS["open_days"],
        "avg_seconds": summary["avg_seconds"] is not None and summary["avg_seconds"] <= THRESHOLDS["avg_seconds"],
        "keep_rate": summary["keep_rate"] is not None and low <= summary["keep_rate"] <= high,
        "ideas": summary["ideas"] >= THRESHOLDS["ideas"],
    }
    return {"rows": rows, "summary": summary, "passed": passed}
