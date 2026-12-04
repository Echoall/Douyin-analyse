"""Background ingestion of creator-selected Douyin links into the library."""

import argparse
import fcntl
import json
import time
from contextlib import closing
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

import httpx

from dya.cli.adapter import CliError, RealCli
from dya.cli.fake import FakeCli
from dya.cli.shapes import details, text_excerpt
from dya.config import load_config
from dya.db.migrate import connect, migrate
from dya.db.repo import Repository
from dya.llm.card import generate_card
from dya.llm.client import DeepSeek, FakeLLM
from dya.scoring import BEIJING
from dya.share_links import ShareLinkError, extract_links, resolve_id


MESSAGES = {
    "BAD_LINK": "请使用抖音发出的 HTTPS 分享链接。",
    "NO_VIDEO_ID": "没有找到作品编号，链接可能已失效。",
    "LINK_TIMEOUT": "短链解析超时，可以重新提交。",
    "LINK_UNAVAILABLE": "暂时连不上抖音，可以重新提交。",
    "UNSAFE_REDIRECT": "短链跳转到不支持的地址。",
    "REDIRECT_LIMIT": "短链跳转过多，请试试作品长链接。",
    "VIDEO_NOT_FOUND": "没有读取到作品，可能已删除或不可见。",
    "CLI_ERROR": "暂时读取不到作品，可以重新提交。",
    "AUTH_REQUIRED": "抖音授权失效，重新扫码后再提交。",
    "LLM_BUDGET_EXHAUSTED": "今天的模型预算已经用完，调高预算或明天再试。",
    "LLM_KEY_MISSING": "模型密钥尚未配置。",
    "CARD_FAILED": "暂时拆解不出结构卡片，可以重新提交。",
    "WORKER_ERROR": "后台处理暂时中断，可以重新提交。",
}


def create(db, text):
    links = extract_links(text)
    with db:
        ident = db.execute("INSERT INTO imports(created_ts) VALUES (?)", (int(time.time()),)).lastrowid
        db.executemany("INSERT INTO import_items(import_id, url) VALUES (?, ?)",
                       ((ident, url) for url in links))
    return ident


def view(db, ident):
    run = db.execute("SELECT * FROM imports WHERE id=?", (ident,)).fetchone()
    if run is None:
        return None
    items = db.execute(
        """SELECT i.*, COALESCE(json_extract(k.card, '$.headline'), v.title) AS title,
           CASE WHEN k.deleted=0 THEN k.id END AS active_card_id
           FROM import_items i LEFT JOIN kb_cards k ON k.id=i.kb_card_id
           LEFT JOIN videos v ON v.id=i.video_id
           WHERE i.import_id=? ORDER BY i.id""", (ident,),
    ).fetchall()
    return {
        **dict(run),
        "items": [
            {**dict(item), "message": MESSAGES.get(item["error"], "")} for item in items
        ],
    }


def update_item(db, item, status, *, video_id=None, card_id=None, error=None):
    db.execute(
        "UPDATE import_items SET status=?, video_id=?, kb_card_id=?, error=? WHERE id=?",
        (status, video_id, card_id, error, item),
    )


def active_card(db, video_id):
    return db.execute("SELECT id FROM kb_cards WHERE video_id=? AND deleted=0", (video_id,)).fetchone()


def fill_groups(db, ident, http):
    groups = {}
    for item in db.execute(
        "SELECT id, url FROM import_items WHERE import_id=? AND status='pending' ORDER BY id", (ident,)
    ).fetchall():
        try:
            video_id = resolve_id(item["url"], http)
        except ShareLinkError as error:
            with db:
                update_item(db, item["id"], "failed", error=str(error))
            continue
        existing = active_card(db, video_id)
        if existing:
            with db:
                update_item(db, item["id"], "duplicate", video_id=video_id, card_id=existing["id"])
        else:
            groups.setdefault(video_id, []).append(item["id"])
    return groups


def save_card(repo, video, card):
    db = repo.db
    existing = active_card(db, video.id)
    if existing:
        return existing["id"], False
    repo.save_video(video)
    db.execute(
        """INSERT INTO kb_cards(video_id, brief_item_id, hook_type, angle, beats, pain_point,
           takeaways, tags, note, created_ts, deleted, card)
           VALUES (?, NULL, ?, ?, ?, ?, ?, ?, NULL, ?, 0, ?)
           ON CONFLICT(video_id) DO UPDATE SET brief_item_id=NULL, hook_type=excluded.hook_type,
           angle=excluded.angle, beats=excluded.beats, pain_point=excluded.pain_point,
           takeaways=excluded.takeaways, tags=excluded.tags, created_ts=excluded.created_ts,
           deleted=0, card=excluded.card WHERE kb_cards.deleted=1""",
        (
            video.id, card.hook_type, card.angle, json.dumps(card.beats, ensure_ascii=False),
            card.pain_point, json.dumps(card.takeaways, ensure_ascii=False), '["链接"]',
            int(time.time()), json.dumps(asdict(card), ensure_ascii=False),
        ),
    )
    return active_card(db, video.id)["id"], True


def proceed(repo, cli, llm, config, groups):
    try:
        payload = json.dumps({"VideoIds": [int(ident) for ident in groups], "PackLevel": 3})
        videos = details(cli.run("video", "get", "--data", payload))
        fetch_error = None
    except CliError as error:
        videos = {}
        fetch_error = "AUTH_REQUIRED" if error.code == "AUTH_REQUIRED" else "CLI_ERROR"

    for video_id, items in groups.items():
        video = videos.get(video_id)
        card = None
        error = fetch_error or "VIDEO_NOT_FOUND"
        if video:
            if not video.link:
                original = repo.db.execute(
                    "SELECT url FROM import_items WHERE id=?", (items[0],)
                ).fetchone()[0]
                video.link = original.split("#", 1)[0].split("?", 1)[0]
            try:
                video.text = text_excerpt(cli.run("video", "text", "--video-id", video.id))
                video.text_status = "ok" if video.text else "empty"
            except CliError:
                video.text_status = "error"
            if video.title or video.text:
                card, status, failure = generate_card(llm, video, config.account_profile)
                if status == "over_budget":
                    error = "LLM_BUDGET_EXHAUSTED"
                else:
                    error = "LLM_KEY_MISSING" if failure == "LLM_KEY_MISSING" else "CARD_FAILED"

        with repo.db:
            if card is None:
                for item in items:
                    update_item(repo.db, item, "failed", video_id=video_id, error=error)
                continue
            # A second writer may have added this video while the model was running.
            repo.db.execute("BEGIN IMMEDIATE")
            kb_id, created = save_card(repo, video, card)
            for index, item in enumerate(items):
                update_item(repo.db, item, "kept" if created and index == 0 else "duplicate",
                            video_id=video_id, card_id=kb_id)


def fail_pending(db, ident):
    with db:
        db.execute(
            """UPDATE import_items SET status='failed', error='WORKER_ERROR'
               WHERE import_id=? AND status='pending'""", (ident,)
        )
        db.execute("UPDATE imports SET status='failed', finished_ts=? WHERE id=?", (int(time.time()), ident))


def run_import(repo, cli, llm, config, ident, http):
    db = repo.db
    run = db.execute("SELECT * FROM imports WHERE id=?", (ident,)).fetchone()
    if run is None:
        return None
    with db:
        db.execute("UPDATE imports SET status='running', finished_ts=NULL WHERE id=?", (ident,))
    groups = fill_groups(db, ident, http)
    if groups:
        proceed(repo, cli, llm, config, groups)
    statuses = {
        row[0] for row in db.execute("SELECT DISTINCT status FROM import_items WHERE import_id=?", (ident,))
    }
    outcome = "failed" if statuses == {"failed"} else ("partial" if "failed" in statuses else "ok")
    with db:
        db.execute("UPDATE imports SET status=?, finished_ts=? WHERE id=?", (outcome, int(time.time()), ident))
    return view(db, ident)


def main(argv=None):
    parser = argparse.ArgumentParser(description="拆解并入库抖音分享链接")
    parser.add_argument("--id", required=True, type=int)
    parser.add_argument("--db", type=Path)
    parser.add_argument("--fake", action="store_true")
    args = parser.parse_args(argv)
    config = load_config()
    database = args.db or config.db_path
    database.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with Path(f"{database}.imports.lock").open("a") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        with closing(connect(database)) as db:
            migrate(db)
            repo = Repository(db)
            today = datetime.now(BEIJING).date().isoformat()
            budget = repo.get("settings.budget_cny", str(config.budget_cny))
            cli = FakeCli() if args.fake else RealCli(config.cli_path, limit=15)
            llm = FakeLLM() if args.fake else DeepSeek(config, repo, today, budget)
            transport = httpx.MockTransport(lambda request: httpx.Response(404)) if args.fake else None
            try:
                with httpx.Client(follow_redirects=False, trust_env=False, transport=transport) as http:
                    result = run_import(repo, cli, llm, config, args.id, http)
            except Exception:
                # Keep browser status useful without persisting input URLs or subprocess errors in logs.
                fail_pending(db, args.id)
                result = view(db, args.id)
            finally:
                if isinstance(llm, DeepSeek):
                    llm.close()
    outcome = result["status"] if result else "not_found"
    print(json.dumps({"id": args.id, "status": outcome}))
    return int(outcome in {"failed", "not_found"})


if __name__ == "__main__":
    raise SystemExit(main())
