import hashlib
import hmac
import json
import os
import re
import secrets
import subprocess
import sys
from contextlib import asynccontextmanager, closing
from datetime import date, datetime, time
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.parse import quote, urlsplit

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.trustedhost import TrustedHostMiddleware

import asyncio
import base64
import tempfile

from dya import hunt as hunts, imports as share_imports, metrics, tickets
from dya.cli.adapter import CliError, RealCli
from dya.cli.fake import FakeCli
from dya.pipeline.nightly import needs_scan
from dya.config import load_config
from dya.db.migrate import connect, migrate
from dya.db.repo import Repository
from dya.llm.card import HOOKS
from dya.scoring import BEIJING
from dya.web.data import act, decode_item, library, run_details, undo
from dya.web import security


WEB_ROOT = Path(__file__).parent
COOKIE = "dya_csrf"


def today():
    return datetime.now(BEIJING).date().isoformat()


def origin(value):
    try:
        uri = urlsplit(value)
        if uri.scheme not in {"http", "https"} or not uri.hostname or uri.username:
            return None
        return uri.scheme, uri.hostname, uri.port or (443 if uri.scheme == "https" else 80)
    except ValueError:
        return None


def create_app(config=None, *, fake=False, auth=True):
    config = config or load_config()
    secret = config.web_secret.encode() or secrets.token_bytes(32)
    require_login = auth  # 下面有同名的 /auth 路由函数，先存下来避免被覆盖
    sessions = security.Sessions(secret, config.session_days, config.web_password_hash)
    throttle = security.Throttle()
    templates = Jinja2Templates(directory=WEB_ROOT / "templates")

    def wan(value):
        if value is None:
            return "—"
        value = int(value)
        if value >= 10000:
            return f"{value / 10000:.1f}".rstrip("0").rstrip(".") + "万"
        return f"{value:,}"

    def month_day(ts):
        return datetime.fromtimestamp(int(ts), BEIJING).strftime("%m/%d") if ts else ""

    def ago(days):
        if days is None:
            return ""
        return "今天" if days < 1 else f"{round(days)} 天前"

    templates.env.filters.update(wan=wan, md=month_day, ago=ago)

    @asynccontextmanager
    async def lifespan(app):
        db = connect(config.db_path)
        try:
            migrate(db)
        finally:
            db.close()
        yield

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    @app.middleware("http")
    async def guard(request: Request, call_next):
        path = request.url.path
        public = any(path == p or path.startswith(p) for p in security.PUBLIC_PATHS)
        if require_login and not public and not sessions.valid(request.cookies.get(security.SESSION_COOKIE, "")):
            if request.method == "GET":
                target = path + (f"?{request.url.query}" if request.url.query else "")
                response = RedirectResponse(f"/login?next={quote(target)}", status_code=303)
            else:
                response = HTMLResponse("请先登录", status_code=401)
        else:
            response = await call_next(request)
        for name, value in security.security_headers(request.url.scheme == "https").items():
            response.headers.setdefault(name, value)
        if not public:
            response.headers.setdefault("Cache-Control", "no-store")
        return response

    app.add_middleware(TrustedHostMiddleware, allowed_hosts=list(config.allowed_hosts), www_redirect=False)
    app.mount("/static", StaticFiles(directory=WEB_ROOT / "static"), name="static")

    def repository():
        db = connect(config.db_path, check_same_thread=False)
        try:
            yield Repository(db)
        finally:
            db.close()

    def sign(value):
        return hmac.new(secret, value.encode(), hashlib.sha256).hexdigest()

    def valid_token(token):
        seed, dot, digest = token.partition(".")
        return bool(
            dot and re.fullmatch(r"[A-Za-z0-9_-]{43}", seed)
            and re.fullmatch(r"[0-9a-f]{64}", digest)
            and hmac.compare_digest(sign(seed), digest)
        )

    def page(request, name, **context):
        token = request.cookies.get(COOKIE, "")
        new_cookie = not valid_token(token)
        if new_cookie:
            seed = secrets.token_urlsafe(32)
            token = f"{seed}.{sign(seed)}"
        now = datetime.now(BEIJING)
        masthead = f"{now.month} 月 {now.day} 日 · 周{'一二三四五六日'[now.weekday()]}"
        unread = 0
        try:
            with closing(connect(config.db_path)) as side:
                unread = tickets.unread_replies(side)
        except Exception:  # 角标失败不影响页面
            unread = 0
        response = templates.TemplateResponse(
            request=request, name=name,
            context={"csrf": token, "masthead": masthead, "unread": unread, **context},
        )
        if new_cookie:
            response.set_cookie(COOKIE, token, httponly=True, secure=request.url.scheme == "https", samesite="strict")
        return response

    async def verified_form(request: Request):
        expected = origin(str(request.url))
        supplied = request.headers.get("origin") or request.headers.get("referer", "")
        if expected is None or origin(supplied) != expected:
            raise HTTPException(403, "请求来源不符")
        form = await request.form()
        token = form.get("csrf", "")
        cookie = request.cookies.get(COOKIE, "")
        if not isinstance(token, str) or not valid_token(cookie) or not hmac.compare_digest(
            token.encode(), cookie.encode()
        ):
            raise HTTPException(403, "无效的安全令牌")
        return form

    def render_brief(request, repo, day, partial=False, last=None):
        items = [decode_item(row) for row in repo.items(day)]
        ratios = [item["save_ratio"] for item in items if item["save_ratio"] is not None]
        return page(
            request, "brief_panel.html" if partial else "brief.html", active="brief",
            day=day, items=items, save_max=max(ratios) if ratios else 1,
            progress=metrics.progress(repo.db, day), run=repo.run(day), is_today=day == today(),
            last=last,
        )

    @app.get("/")
    def brief(request: Request, day: date | None = None, repo: Repository = Depends(repository)):
        selected_day = day.isoformat() if day else today()
        with repo.db:
            metrics.once(repo.db, "open", selected_day)
        return render_brief(request, repo, selected_day)

    @app.post("/items/{ident}/{action}")
    def item_action(ident: int, action: str, request: Request, form=Depends(verified_form),
                    repo: Repository = Depends(repository)):
        if action == "undo":
            return undo_item(ident, request, repo)
        if action not in {"keep", "skip", "note"}:
            raise HTTPException(404)
        note = form.get("note", "")
        if action == "note" and (not isinstance(note, str) or not 1 <= len(note.strip()) <= 200):
            raise HTTPException(422, "灵感备注须为 1–200 字")
        day = act(repo, ident, action, note.strip() if action == "note" else None)
        if day is None:
            raise HTTPException(404)
        if request.headers.get("HX-Request") == "true":
            return render_brief(request, repo, day, partial=True, last={"id": ident, "action": action})
        return RedirectResponse(f"/?day={day}", status_code=303)

    def undo_item(ident, request, repo):
        day = undo(repo, ident)
        if day is None:
            raise HTTPException(404)
        if request.headers.get("HX-Request") == "true":
            return render_brief(request, repo, day, partial=True)
        return RedirectResponse(f"/?day={day}", status_code=303)

    def render_kb(request, repo, hook="", q="", tag="", imports=None, import_error=None, share_text=""):
        cards = library(repo, hook=hook[:80], query=q[:200], tag=tag[:80])
        counts = repo.db.execute(
            """SELECT COALESCE(hook_type, '其他') AS hook, COUNT(*) AS n FROM kb_cards
               WHERE deleted=0 GROUP BY 1 ORDER BY n DESC, hook"""
        ).fetchall()
        total = sum(row["n"] for row in counts)
        return page(request, "knowledge.html", active="kb", cards=cards, hooks=HOOKS,
                    hook=hook, query=q, tag=tag, counts=counts, total=total,
                    imports=imports, import_error=import_error, share_text=share_text)

    @app.get("/kb")
    def knowledge(request: Request, hook: str = "", q: str = "", tag: str = "",
                  import_id: int | None = None, repo: Repository = Depends(repository)):
        imports = share_imports.view(repo.db, import_id) if import_id is not None else None
        if import_id is not None and imports is None:
            raise HTTPException(404)
        return render_kb(request, repo, hook, q, tag, imports)

    @app.get("/kb/imports/{ident}/panel")
    def import_panel(ident: int, request: Request, repo: Repository = Depends(repository)):
        imports = share_imports.view(repo.db, ident)
        if imports is None:
            raise HTTPException(404)
        if request.headers.get("HX-Request") != "true":
            return RedirectResponse(f"/kb?import_id={ident}", status_code=303)
        response = page(request, "import_panel.html", active="kb", imports=imports)
        if imports["status"] not in {"queued", "running"}:
            response.headers["HX-Refresh"] = "true"
        return response

    @app.post("/kb/imports")
    def start_import(request: Request, form=Depends(verified_form), repo: Repository = Depends(repository)):
        share_text = form.get("share_text", "")
        try:
            ident = share_imports.create(repo.db, share_text)
        except ValueError as error:
            sample = share_text[:2000] if isinstance(share_text, str) else ""
            return render_kb(request, repo, import_error=str(error), share_text=sample)
        args = [sys.executable, "-m", "dya.imports", "--id", str(ident), "--db", str(config.db_path)]
        if fake:
            args.append("--fake")
        try:
            subprocess.Popen(args, start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError:
            share_imports.fail_pending(repo.db, ident)
        return RedirectResponse(f"/kb?import_id={ident}", status_code=303)

    @app.get("/kb/{ident}")
    def knowledge_detail(ident: int, request: Request, repo: Repository = Depends(repository)):
        records = library(repo, ident=ident)
        if not records:
            raise HTTPException(404)
        return page(request, "detail.html", active="kb", item=records[0])

    @app.post("/kb/{ident}/delete")
    def delete_card(ident: int, form=Depends(verified_form), repo: Repository = Depends(repository)):
        with repo.db:
            changed = repo.db.execute(
                "UPDATE kb_cards SET deleted=1 WHERE id=? AND deleted=0", (ident,)
            ).rowcount
        if not changed:
            raise HTTPException(404)
        return RedirectResponse("/kb", status_code=303)

    @app.post("/kb/{ident}/tags")
    def update_tags(ident: int, form=Depends(verified_form), repo: Repository = Depends(repository)):
        value = form.get("tags", "")
        if not isinstance(value, str) or len(value) > 250:
            raise HTTPException(422, "标签最多 250 字")
        tags = list(dict.fromkeys(tag.strip() for tag in value.replace("，", ",").split(",") if tag.strip()))
        with repo.db:
            changed = repo.db.execute(
                "UPDATE kb_cards SET tags=? WHERE id=? AND deleted=0",
                (json.dumps(tags, ensure_ascii=False), ident),
            ).rowcount
        if not changed:
            raise HTTPException(404)
        return RedirectResponse(f"/kb/{ident}", status_code=303)

    @app.get("/settings")
    def settings(request: Request, repo: Repository = Depends(repository)):
        preferred = sorted(
            ((hook, yes, no) for (kind, hook), (yes, no) in repo.preferences().items() if kind == "hook" and yes),
            key=lambda result: (-((result[1] + 1) / (result[1] + result[2] + 2)), -result[1], result[0]),
        )[:3]
        return page(
            request, "settings.html", active="settings",
            keywords="\n".join(repo.keywords(config.keywords)), preferred=preferred,
            run_time=repo.get("settings.run_time", config.run_time),
            daily_limit=repo.get("settings.daily_limit", config.daily_limit),
            budget=repo.get("settings.budget_cny", str(config.budget_cny)),
        )

    @app.post("/settings")
    def update_settings(form=Depends(verified_form), repo: Repository = Depends(repository)):
        try:
            entered_keywords = form["keywords"]
            if not isinstance(entered_keywords, str) or len(entered_keywords) > 500:
                raise ValueError
            keywords = list(dict.fromkeys(
                word.strip() for word in entered_keywords.replace("，", "\n").replace(",", "\n").splitlines()
                if word.strip()
            ))
            run_time = time.fromisoformat(form["run_time"])
            limit = int(form["daily_limit"])
            budget = Decimal(form["budget"])
            if (
                len(keywords) > 5 or any(len(word) > 80 or word.startswith("-") for word in keywords)
                or run_time.tzinfo is not None or not 1 <= limit <= 10
                or not budget.is_finite() or not 0 <= budget <= 100
            ):
                raise ValueError
        except (KeyError, TypeError, ValueError, InvalidOperation) as error:
            raise HTTPException(422, "请检查关键词、北京时间、卡片数和预算") from error

        with repo.db:
            repo.db.execute("DELETE FROM keywords")
            repo.db.executemany("INSERT INTO keywords(text) VALUES (?)", ((word,) for word in keywords))
            repo.put("keywords.configured", True)
            repo.put("settings.run_time", run_time.strftime("%H:%M"))
            repo.put("settings.daily_limit", limit)
            repo.put("settings.budget_cny", str(budget))
        return RedirectResponse("/settings", status_code=303)

    @app.get("/runs")
    def runs(request: Request, repo: Repository = Depends(repository)):
        rows = repo.db.execute("SELECT * FROM runs ORDER BY run_date DESC LIMIT 30").fetchall()
        history = [run_details(row) for row in rows]
        return page(request, "runs.html", active="runs", runs=history, day=today())

    @app.post("/runs/retry")
    def retry(form=Depends(verified_form), repo: Repository = Depends(repository)):
        day = today()
        check = repo.run(day)
        if check is None or check["status"] not in {"failed", "partial", "running"}:
            raise HTTPException(409, "今天没有需要重试的运行")
        args = [sys.executable, "-m", "dya.pipeline.nightly", "--db", str(config.db_path), "--date", day]
        if fake:
            args.append("--fake")
        subprocess.Popen(args, start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return RedirectResponse("/runs", status_code=303)

    cli = FakeCli() if fake else RealCli(config.cli_path, limit=1_000_000)
    qr_name = re.compile(r"douyin-login-\d{1,20}\.png")

    def auth_page(request, **context):
        response = page(request, "auth.html", active="auth", **context)
        response.headers["Cache-Control"] = "no-store"
        return response

    def auth_status():
        try:
            return cli.run("auth", "status"), None
        except CliError as error:
            return {}, error.code

    @app.get("/auth")
    def auth(request: Request):
        status, error = auth_status()
        return auth_page(request, status=status, error=error, scan=bool(error) or needs_scan(status))

    @app.post("/auth/begin")
    def auth_begin(request: Request, form=Depends(verified_form)):
        try:
            started = cli.run("auth", "login", "--begin")
        except CliError as error:
            status, _ = auth_status()
            return auth_page(request, status=status, error=error.code, scan=True)
        qr_data, path = None, Path(str(started.get("qr_image_path") or ""))
        trusted_dir = path.parent == Path(tempfile.gettempdir()) and qr_name.fullmatch(path.name)
        if (trusted_dir or (fake and path.name == "qr.png")) and path.is_file() and path.stat().st_size <= 512_000:
            qr_data = "data:image/png;base64," + base64.b64encode(path.read_bytes()).decode()
        link = str(started.get("verification_url") or "")
        status, _ = auth_status()
        return auth_page(
            request, status=status, error=None, pending=started.get("status") == "pending",
            qr=qr_data, link=link if link.startswith("https://") else "",
            expires=str(started.get("expires_at") or "")[:19].replace("T", " "),
        )

    @app.post("/auth/complete")
    def auth_complete(request: Request, form=Depends(verified_form)):
        try:
            result = cli.run("auth", "login", "--complete")
            outcome = str(result.get("status") or "")
        except CliError as error:
            outcome = error.code
        status, error = auth_status()
        return auth_page(request, status=status, error=error, outcome=outcome,
                         scan=bool(error) or needs_scan(status))

    @app.get("/stats")
    def stats(request: Request, repo: Repository = Depends(repository)):
        return page(request, "stats.html", active="stats", data=metrics.week(repo.db, today()),
                    thresholds=metrics.THRESHOLDS)

    # ---------- 找对标 ----------
    def hunt_rows(db, ident):
        rows = db.execute(
            """SELECT r.*, v.title, v.author_name, v.likes, v.collects, v.comments, v.shares, v.publish_ts,
               v.raw_json, v.author_followers FROM hunt_results r JOIN videos v ON v.id=r.video_id
               WHERE r.hunt_id=? ORDER BY r.rank""", (ident,)).fetchall()
        out = []
        for row in rows:
            item = decode_item(row)
            item["matched"] = json.loads(row["matched"] or "[]")
            out.append(item)
        return out

    def render_hunt(request, repo, ident=None, error=None, partial=False):
        db = repo.db
        history = db.execute("SELECT id, created_ts, query, status FROM hunts ORDER BY id DESC LIMIT 8").fetchall()
        current = None
        if ident is None and history:
            ident = history[0]["id"]
        if ident is not None:
            current = db.execute("SELECT * FROM hunts WHERE id=?", (ident,)).fetchone()
        return page(
            request, "hunt_panel.html" if partial else "hunt.html", active="hunt", history=history,
            hunt=current, plan=json.loads(current["plan"]) if current and current["plan"] else None,
            results=hunt_rows(db, ident) if current else [], error=error,
        )

    @app.get("/hunt")
    def hunt_page(request: Request, id: int | None = None, repo: Repository = Depends(repository)):
        return render_hunt(request, repo, id)

    @app.get("/hunt/{ident}/panel")
    def hunt_panel(ident: int, request: Request, repo: Repository = Depends(repository)):
        return render_hunt(request, repo, ident, partial=True)

    @app.post("/hunt")
    def hunt_create(request: Request, form=Depends(verified_form), repo: Repository = Depends(repository)):
        query = form.get("query", "")
        try:
            ident = hunts.create(repo.db, query if isinstance(query, str) else "")
        except ValueError as error:
            return render_hunt(request, repo, error=str(error))
        args = [sys.executable, "-m", "dya.hunt", "--id", str(ident), "--db", str(config.db_path)]
        if fake:
            args.append("--fake")
        subprocess.Popen(args, start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return RedirectResponse(f"/hunt?id={ident}", status_code=303)

    @app.post("/hunt/results/{rid}/{action}")
    def hunt_result_action(rid: int, action: str, request: Request, form=Depends(verified_form),
                           repo: Repository = Depends(repository)):
        if action == "keep":
            ident = hunts.keep(repo.db, rid)
        elif action == "skip":
            with repo.db:
                repo.db.execute("UPDATE hunt_results SET status='skipped' WHERE id=?", (rid,))
            row = repo.db.execute("SELECT hunt_id FROM hunt_results WHERE id=?", (rid,)).fetchone()
            ident = row["hunt_id"] if row else None
        else:
            raise HTTPException(404)
        if ident is None:
            raise HTTPException(404)
        if request.headers.get("HX-Request") == "true":
            return render_hunt(request, repo, ident, partial=True)
        return RedirectResponse(f"/hunt?id={ident}", status_code=303)

    # ---------- 反馈工单 ----------
    def render_feedback(request, repo, error=None, opened=None):
        db = repo.db
        rows = tickets.listing(db)
        threads = {row["id"]: tickets.messages(db, row["id"]) for row in rows}
        tickets.mark_seen(db)  # 先标已读，这一页的角标就不再显示
        return page(request, "feedback.html", active="feedback", tickets=rows, threads=threads,
                    kinds=tickets.KINDS, statuses=tickets.STATUSES, error=error, opened=opened)

    @app.get("/feedback")
    def feedback(request: Request, repo: Repository = Depends(repository)):
        return render_feedback(request, repo)

    @app.post("/feedback")
    def feedback_create(request: Request, form=Depends(verified_form), repo: Repository = Depends(repository)):
        text, kind = form.get("text", ""), form.get("kind", "idea")
        origin_page = urlsplit(request.headers.get("referer", "")).path
        try:
            ident = tickets.create(repo.db, text if isinstance(text, str) else "",
                                   kind if isinstance(kind, str) else "idea", origin_page)
        except ValueError as error:
            return render_feedback(request, repo, error=str(error))
        return RedirectResponse(f"/feedback#t{ident}", status_code=303)

    @app.post("/feedback/{ident}/reply")
    def feedback_reply(ident: int, request: Request, form=Depends(verified_form),
                       repo: Repository = Depends(repository)):
        body = form.get("body", "")
        try:
            ok = tickets.add_message(repo.db, ident, "user", body if isinstance(body, str) else "")
        except ValueError as error:
            return render_feedback(request, repo, error=str(error), opened=ident)
        if not ok:
            raise HTTPException(404)
        return RedirectResponse(f"/feedback#t{ident}", status_code=303)

    # ---------- 登录 ----------
    def safe_next(value):
        value = value if isinstance(value, str) else "/"
        return value if value.startswith("/") and not value.startswith("//") and "\\" not in value else "/"

    @app.get("/login")
    def login_page(request: Request, next: str = "/"):
        return page(request, "login.html", active="", next=safe_next(next), error=None,
                    configured=bool(config.web_password_hash))

    @app.post("/login")
    async def login(request: Request, form=Depends(verified_form)):
        ip = request.client.host if request.client else "?"
        target = safe_next(form.get("next", "/"))
        if not config.web_password_hash:
            return page(request, "login.html", active="", next=target, error="还没有设置密码。", configured=False)
        password = form.get("password", "")
        if throttle.blocked(ip):
            return page(request, "login.html", active="", next=target, configured=True,
                        error="尝试次数太多，已暂时锁定，请 15 分钟后再试。")
        if not isinstance(password, str) or not security.verify_password(password, config.web_password_hash):
            throttle.fail(ip)
            await asyncio.sleep(1)
            return page(request, "login.html", active="", next=target, configured=True, error="密码不对。")
        throttle.success(ip)
        response = RedirectResponse(target, status_code=303)
        response.set_cookie(security.SESSION_COOKIE, sessions.issue(), max_age=config.session_days * 86400,
                            httponly=True, secure=request.url.scheme == "https", samesite="lax", path="/")
        return response

    @app.post("/logout")
    def logout(form=Depends(verified_form)):
        response = RedirectResponse("/login", status_code=303)
        response.delete_cookie(security.SESSION_COOKIE, path="/")
        return response

    @app.get("/healthz")
    def health(repo: Repository = Depends(repository)):
        repo.db.execute("SELECT 1 FROM runs LIMIT 1")
        return {"status": "ok"}

    return app


app = create_app(fake=os.getenv("DYA_WEB_FAKE") == "1")
