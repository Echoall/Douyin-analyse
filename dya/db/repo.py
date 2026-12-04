import json
import sqlite3
import time
from dataclasses import asdict

from dya.models import Author, Candidate, Card, Video


class Repository:
    def __init__(self, db: sqlite3.Connection):
        self.db = db

    def get(self, key, default=None):
        row = self.db.execute("SELECT value FROM kv WHERE key = ?", (key,)).fetchone()
        return json.loads(row["value"]) if row else default

    def put(self, key, value):
        self.db.execute(
            "INSERT INTO kv VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, json.dumps(value, ensure_ascii=False)),
        )

    def run(self, day):
        return self.db.execute("SELECT * FROM runs WHERE run_date = ?", (day,)).fetchone()

    def start(self, day):
        self.db.execute(
            """INSERT INTO runs(run_date, status, started_ts) VALUES (?, 'running', ?)
               ON CONFLICT(run_date) DO UPDATE SET status='running', started_ts=excluded.started_ts,
               finished_ts=NULL, error=NULL""",
            (day, int(time.time())),
        )

    def finish(self, day, status, candidates, selected, notes, error=None):
        self.db.execute(
            """UPDATE runs SET status=?, finished_ts=?, n_candidates=?, n_selected=?,
               cost_cny=?, log=?, error=? WHERE run_date=?""",
            (status, int(time.time()), candidates, selected, self.spend(day), "\n".join(notes), error, day),
        )

    def keywords(self, defaults):
        existing = self.db.execute("SELECT text, enabled FROM keywords ORDER BY id").fetchall()
        if not existing and not self.get("keywords.configured", False):
            return list(defaults)
        return [row["text"] for row in existing if row["enabled"]]

    def presented(self, day):
        return {
            row[0] for row in self.db.execute(
                """SELECT video_id FROM brief_items WHERE run_date <> ?
                   UNION SELECT k.video_id FROM kb_cards k
                   WHERE NOT EXISTS (SELECT 1 FROM brief_items b
                     WHERE b.run_date = ? AND b.video_id = k.video_id)""", (day, day)
            )
        }

    def save_video(self, video: Video):
        now = int(time.time())
        self.db.execute(
            """INSERT INTO videos VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(id) DO UPDATE SET author_id=excluded.author_id,
               author_name=excluded.author_name, author_followers=excluded.author_followers,
               title=excluded.title, publish_ts=excluded.publish_ts, likes=excluded.likes,
               comments=excluded.comments, shares=excluded.shares, collects=excluded.collects,
               text=excluded.text, text_status=excluded.text_status, raw_json=excluded.raw_json,
               updated_ts=excluded.updated_ts""",
            (
                video.id, video.author.unique_id, video.author.nickname, video.author.followers,
                video.title, video.publish_ts, video.likes, video.comments, video.shares,
                video.collects, video.text, video.text_status,
                json.dumps({"link": video.link}, ensure_ascii=False), now, now,
            ),
        )

    def save_item(self, day, candidate: Candidate, rank, card: Card | None, status):
        self.db.execute(
            """INSERT INTO brief_items(run_date, video_id, source, rank, score, score_detail,
               card, card_status) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(run_date, video_id) DO UPDATE SET
               rank=excluded.rank, score=excluded.score, score_detail=excluded.score_detail,
               card=excluded.card, card_status=excluded.card_status""",
            (
                day, candidate.video.id, candidate.source, rank, candidate.score,
                json.dumps(candidate.score_detail, ensure_ascii=False),
                json.dumps(asdict(card), ensure_ascii=False) if card else None, status,
            ),
        )

    def items(self, day):
        return self.db.execute(
            """SELECT b.*, v.title, v.author_name, v.author_followers, v.likes, v.comments,
               v.collects, v.shares, v.raw_json, v.publish_ts
               FROM brief_items b JOIN videos v ON v.id = b.video_id
               WHERE b.run_date = ? ORDER BY b.rank, b.id""",
            (day,),
        ).fetchall()

    def saved_author(self, key, checked_since):
        return self.db.execute(
            "SELECT followers FROM authors WHERE key = ? AND checked_ts >= ?",
            (key, checked_since),
        ).fetchone()

    def save_author(self, author: Author):
        self.db.execute(
            """INSERT INTO authors VALUES (?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(key) DO UPDATE SET unique_id=excluded.unique_id,
               followers=excluded.followers, matched=excluded.matched, checked_ts=excluded.checked_ts""",
            (author.key, author.unique_id, author.nickname, author.signature,
             author.followers, author.followers is not None, int(time.time())),
        )

    def preferences(self):
        totals = {}
        for row in self.db.execute(
            "SELECT source, card, status FROM brief_items WHERE status IN ('kept', 'skipped')"
        ):
            source = row["source"]
            keys = [("source", source.split(":", 1)[0])]
            if source.startswith("keyword:"):
                keys.append(("keyword", source.split(":", 1)[1]))
            if row["card"]:
                hook = json.loads(row["card"]).get("hook_type")
                if hook:
                    keys.append(("hook", hook))
            for key in keys:
                counts = totals.setdefault(key, [0, 0])
                counts[0 if row["status"] == "kept" else 1] += 1
        return totals

    def spend(self, day):
        return self.db.execute(
            "SELECT COALESCE(SUM(cost_cny), 0) FROM llm_calls WHERE run_date = ?", (day,)
        ).fetchone()[0]

    def record_llm(self, day, model, in_tokens, out_tokens, cache_hits, cost, ok):
        return self.db.execute(
            """INSERT INTO llm_calls(ts, run_date, model, in_tokens, out_tokens, cache_hit_tokens,
               cost_cny, ok) VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (int(time.time()), day, model, in_tokens, out_tokens, cache_hits, float(cost), ok),
        ).lastrowid

    def settle_llm(self, request_id, in_tokens, out_tokens, cache_hits, cost, ok):
        self.db.execute(
            """UPDATE llm_calls SET in_tokens=?, out_tokens=?, cache_hit_tokens=?,
               cost_cny=?, ok=? WHERE id=?""",
            (in_tokens, out_tokens, cache_hits, float(cost), ok, request_id),
        )
