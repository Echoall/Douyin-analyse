import argparse
import fcntl
import json
import re
from contextlib import closing, contextmanager
from dataclasses import asdict
from datetime import date, datetime, time
from pathlib import Path

from dya.cli.adapter import REMOVED_CODE, CliError, RealCli
from dya.cli.fake import FakeCli
from dya.config import load_config
from dya.db.migrate import connect, migrate
from dya.db.repo import Repository
from dya.llm.card import generate_card
from dya.llm.client import DeepSeek, FakeLLM
from dya.models import Author, Candidate, Video
from dya.scoring import BEIJING, rank_candidates
from dya.sources.enrich import enrich
from dya.sources.favorites import collect_favorites, collect_history, collect_recent_likes
from dya.sources.prefilter import relevant


VERSION = re.compile(r"(?:douyin-open-cli version )?(v?\d+\.\d+\.\d+(?:[-+][a-zA-Z0-9.+-]+)?|fixture)")


def cli_version_notes(cli):
    try:
        value = cli.run("--version").get("version", "")
        match = VERSION.fullmatch(value) if isinstance(value, str) and len(value) <= 100 else None
        return [f"cli_version={match[1]}" if match else "cli_version=unknown"]
    except CliError as error:
        return ["cli_version=unknown", f"version: {error}"]


def removed_in(notes):
    for note in notes:
        _, marker, tail = note.partition(": ")
        code = tail.split(" [", 1)[0]
        if marker and REMOVED_CODE.fullmatch(code):
            return code
    return None


def retire_removed(notes):
    """点赞 / 观看历史已于 CLI 1.0.12 下线，用户（工单 #4）选择只靠收藏：
    这两条来源报「命令已删除」时视为永久缺席，不让 run 变 partial、不触发重试；
    每晚仍会试一次，抖音恢复后自动重新用上。"""
    out = []
    for note in notes:
        source, marker, tail = note.partition(": ")
        code = tail.split(" [", 1)[0]
        out.append(f"{source}_retired={code}" if marker and REMOVED_CODE.fullmatch(code) else note)
    return out


def restore_candidate(record):
    video = record["video"].copy()
    video["author"] = Author(**video["author"])
    return Candidate(Video(**video), record["source"])


def collect(repo, cli, day, keywords, llm=None, profile=""):
    key = f"nightly:{day}:sources"
    saved = repo.get(key, {})
    notes = []
    failed = False
    if "favorite" not in saved:
        seen = repo.get("favorites_seen")
        favorites, found, favorite_notes, complete = collect_favorites(cli, seen)
        notes.extend(favorite_notes)
        if complete:
            saved["favorite"] = list(map(asdict, favorites.values()))
            saved["favorite_notes"] = favorite_notes
            with repo.db:
                repo.put("favorites_seen", sorted(set(seen or []) | found))
                repo.put(key, saved)
        else:
            failed = True
            saved["favorite"] = list(map(asdict, favorites.values()))
    else:
        notes.extend(saved.get("favorite_notes", []))

    # CLI 1.0.10（2026-12-04）删除了视频搜索：关键词补充改为「前一天起新点的赞 + 刷到过的」，
    # 再由 AI 按账号定位和关键词粗筛（关键词只用来描述赛道）。
    since = int((datetime.combine(date.fromisoformat(day), time.min, BEIJING).timestamp() - 86400) * 1000)
    if "like" not in saved:
        # 点赞是明确的兴趣信号，取近 30 天；presented 去重保证每条只出现一次，旧赞会在几天内逐步消化
        likes, like_notes = collect_recent_likes(cli, since - 29 * 86400 * 1000)
        like_notes = retire_removed(like_notes)
        notes.extend(like_notes)
        kept, ok = relevant(llm, list(likes.values()), profile, keywords, 10) if likes else ([], True)
        if ok:
            saved["like"] = list(map(asdict, kept))
            notes.append(f"like_kept={len(kept)}")
        else:
            failed = True
            notes.append("like_prefilter: incomplete")
    if "history" not in saved:
        history, history_notes = collect_history(cli, since)
        history_notes = retire_removed(history_notes)
        notes.extend(history_notes)
        kept, ok = relevant(llm, list(history.values()), profile, keywords, 15) if history else ([], True)
        if ok:
            saved["history"] = list(map(asdict, kept))
            notes.append(f"history_kept={len(kept)}")
        else:
            failed = True
            notes.append("history_prefilter: incomplete")

    commit_sources = dict(saved)
    if "favorite_notes" not in commit_sources:
        commit_sources.pop("favorite", None)
    with repo.db:
        repo.put(key, commit_sources)

    presented = repo.presented(day)
    candidates = {}
    for source in ("favorite", "like", "history"):
        for record in saved.get(source, []):
            candidate = restore_candidate(record)
            if candidate.video.id not in presented:
                candidates.setdefault(candidate.video.id, candidate)
    return list(candidates.values()), notes, failed


def build_brief(repo, llm, config, day, ranked):
    limit = int(repo.get("settings.daily_limit", config.daily_limit))
    resolved = repo.get(f"nightly:{day}:irrelevant", [])
    irrelevant = set(resolved)
    prior = {row["video_id"]: row for row in repo.items(day)}
    acted = {ident for ident, item in prior.items() if item["status"] != "pending"}
    ranked = sorted(ranked, key=lambda candidate: candidate.video.id not in acted)
    notes = []
    selected_ids = set()
    failed = False
    over_budget = False
    for candidate in ranked[:limit + 5]:
        if len(selected_ids) >= limit:
            break
        video = candidate.video
        previous = prior.get(video.id)
        if video.id in irrelevant:
            continue
        if previous and (previous["card_status"] in {"ok", "title_only"} or previous["status"] != "pending"):
            selected_ids.add(video.id)
            with repo.db:
                repo.save_video(video)
                repo.db.execute(
                    "UPDATE brief_items SET rank=? WHERE id=?", (len(selected_ids), previous["id"])
                )
            continue

        if over_budget:
            card, card_status, error = None, "over_budget", None
        else:
            card, card_status, error = generate_card(llm, video, config.account_profile)
            over_budget = card_status == "over_budget"

        if card and card.relevance == 0:
            irrelevant.add(video.id)
            with repo.db:
                if previous:
                    repo.db.execute("DELETE FROM brief_items WHERE id=? AND status='pending'", (previous["id"],))
                repo.put(f"nightly:{day}:irrelevant", sorted(irrelevant))
            continue

        if error:
            failed = True
            notes.append(f"card: {error}")
        selected_ids.add(video.id)
        with repo.db:
            repo.save_video(video)
            repo.save_item(day, candidate, len(selected_ids), card, card_status)

    if over_budget:
        notes.append("LLM_BUDGET_EXHAUSTED")
    with repo.db:
        repo.db.executemany(
            "DELETE FROM brief_items WHERE id=? AND status='pending'",
            ((item["id"],) for ident, item in prior.items() if ident not in selected_ids),
        )
    return notes, failed


def relevance_weight(card_json):
    """相关度参与展示排序：3→×1.0，2→×0.8，1→×0.6；没有卡片按 2 处理。"""
    relevance = 2
    if card_json:
        try:
            relevance = int(json.loads(card_json).get("relevance", 2))
        except (TypeError, ValueError):
            relevance = 2
    return 0.4 + 0.2 * max(0, min(3, relevance))


def rerank_by_relevance(repo, day):
    rows = repo.items(day)
    ordered = sorted(rows, key=lambda row: -((row["score"] or 0) * relevance_weight(row["card"])))
    with repo.db:
        repo.db.executemany(
            "UPDATE brief_items SET rank=? WHERE id=?",
            ((position, row["id"]) for position, row in enumerate(ordered, start=1)),
        )


def needs_scan(auth):
    """只有凭据缺失 / 无效 / CLI 明确要求重新授权时才需要扫码。

    Access Token 只有几小时；`auth status` 在它过期后会报 logged_in=false、
    credential_status=expired，但下一次业务调用会用 refresh token 自动续期（ICD §1）。
    """
    status = auth.get("credential_status")
    if status in {"missing", "invalid"} or auth.get("reauthorization_reason") == "credentials_missing":
        return True
    return not auth.get("logged_in") and status != "expired"


def ensure_auth(cli):
    auth = cli.run("auth", "status")
    if needs_scan(auth):
        raise CliError("AUTH_REQUIRED")
    if not auth.get("logged_in"):
        # 令牌过期：用一次最便宜的只读调用触发续期；续期失败时 CLI 返回 AUTH_REQUIRED 等错误码
        cli.run("user", "favorites", "--count", "1")  # follower-count 已于 2026-12-05 下线


def run_nightly(repo, cli, llm, config, run_date):
    day = run_date.isoformat()
    previous = repo.run(day)
    if previous and previous["status"] == "ok":
        return previous

    with repo.db:
        repo.start(day)
    version_notes = cli_version_notes(cli)
    try:
        ensure_auth(cli)
    except CliError as error:
        notes = [*version_notes, f"auth: {error}"]
        with repo.db:
            repo.finish(day, "failed", 0, len(repo.items(day)), notes, removed_in(notes) or error.code)
        return repo.run(day)

    keywords = repo.keywords(config.keywords)
    candidates, notes, sources_failed = collect(repo, cli, day, keywords, llm, config.account_profile)
    notes[:0] = version_notes
    notes.append(f"candidates={len(candidates)}")
    key = f"nightly:{day}:enriched"
    enriched = repo.get(key)
    ids = [candidate.video.id for candidate in candidates]
    if enriched is not None and [entry["video"]["id"] for entry in enriched] == ids:
        candidates = [restore_candidate(entry) for entry in enriched]
        enrichment_notes = []
        enrichment_errors = []
    else:
        enrichment_notes = enrich(cli, repo, candidates)
        with repo.db:
            # 「只能查自己的视频」等永久限制不是失败：照常缓存，不让 run 变 partial、不触发重试
            if not [n for n in enrichment_notes if not n.startswith("text_restricted=")]:
                repo.put(key, list(map(asdict, candidates)))
    notes.extend(enrichment_notes)
    enrichment_errors = [n for n in enrichment_notes if not n.startswith("text_restricted=")]

    retained_cards = {}
    for row in repo.items(day):
        if row["card"]:
            retained_cards[row["video_id"]] = json.loads(row["card"]).get("hook_type")
    ranked = rank_candidates(candidates, run_date, repo.preferences(), retained_cards)
    card_notes, cards_failed = build_brief(repo, llm, config, day, ranked)
    rerank_by_relevance(repo, day)
    notes.extend(card_notes)

    with repo.db:
        removed = removed_in(notes)
        errors = sources_failed or bool(enrichment_errors) or cards_failed or removed
        status = "partial" if errors else "ok"
        repo.finish(day, status, len(candidates), len(repo.items(day)), notes, removed)
    return repo.run(day)


@contextmanager
def run_lock(db_path):
    lock_path = Path(f"{db_path}.nightly.lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with lock_path.open("a") as lock_file:
        fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def summarize(row):
    return {
        "date": row["run_date"], "status": row["status"], "candidates": row["n_candidates"],
        "selected": row["n_selected"], "cost_cny": row["cost_cny"], "error": row["error"],
    }


def scheduled_skip(repo, now, requested_day, default_time):
    if requested_day != now.date():
        return "NOT_TODAY"
    due = time.fromisoformat(repo.get("settings.run_time", default_time))
    if now.time() < due:
        return "NOT_DUE"
    existing = repo.run(requested_day.isoformat())
    if existing and existing["status"] == "ok":
        return "ALREADY_OK"
    return None


def main(argv=None):
    parser = argparse.ArgumentParser(description="生成抖音对标简报")
    parser.add_argument("--date", type=date.fromisoformat, default=datetime.now(BEIJING).date())
    parser.add_argument("--config", type=Path)
    parser.add_argument("--db", type=Path)
    parser.add_argument("--fake", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--scheduled", action="store_true")
    args = parser.parse_args(argv)
    config = load_config(args.config)
    db_path = args.db or (config.db_path.with_name("dya-fake.db") if args.fake else config.db_path)

    def execute(db):
        migrate(db)
        repo = Repository(db)
        now = datetime.now(BEIJING)
        if args.scheduled:
            skip = scheduled_skip(repo, now, args.date, config.run_time)
            if skip:
                return {"date": args.date.isoformat(), "status": "skipped", "reason": skip}, 0
        counter_key = f"cli_billing:{now.date().isoformat()}"

        def record_call():
            with repo.db:
                count = repo.get(counter_key, 0)
                if count >= 150:
                    raise CliError("CLI_CALL_LIMIT")
                repo.put(counter_key, count + 1)

        cli = FakeCli() if args.fake else RealCli(config.cli_path, on_call=record_call)
        budget = repo.get("settings.budget_cny", str(config.budget_cny))
        llm = FakeLLM() if args.fake or args.dry_run else DeepSeek(config, repo, args.date.isoformat(), budget)
        try:
            row = run_nightly(repo, cli, llm, config, args.date)
            return summarize(row), int(row["status"] == "failed")
        finally:
            if isinstance(llm, DeepSeek):
                llm.close()

    try:
        if args.dry_run:
            with closing(connect(":memory:")) as preview:
                if db_path.exists():
                    from sqlite3 import connect as sqlite_connect

                    with closing(sqlite_connect(db_path.resolve().as_uri() + "?mode=ro", uri=True)) as current:
                        current.backup(preview)
                migrate(preview)
                preview.execute("DELETE FROM runs WHERE run_date=?", (args.date.isoformat(),))
                preview.commit()
                result, exit_code = execute(preview)
        else:
            with run_lock(db_path), closing(connect(db_path)) as db:
                result, exit_code = execute(db)
    except BlockingIOError:
        print(json.dumps({"date": args.date.isoformat(), "status": "busy"}, ensure_ascii=False))
        return 2

    print(json.dumps({**result, "dry_run": args.dry_run}, ensure_ascii=False))
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
