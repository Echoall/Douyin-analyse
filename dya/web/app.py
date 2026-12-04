import hashlib
import hmac
import json
import os
import re
import secrets
import subprocess
import sys
from contextlib import asynccontextmanager
from datetime import date, datetime, time
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.trustedhost import TrustedHostMiddleware

from dya import metrics
from dya.config import load_config
from dya.db.migrate import connect, migrate
from dya.db.repo import Repository
from dya.llm.card import HOOKS
from dya.scoring import BEIJING
from dya.web.data import act, decode_item, library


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


def create_app(config=None, *, fake=False):
    config = config or load_config()
    secret = config.web_secret.encode() or secrets.token_bytes(32)
    templates = Jinja2Templates(directory=WEB_ROOT / "templates")

    @asynccontextmanager
    async def lifespan(app):
        db = connect(config.db_path)
        try:
            migrate(db)
        finally:
            db.close()
        yield

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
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
        response = templates.TemplateResponse(
            request=request, name=name, context={"csrf": token, **context}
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

    def render_brief(request, repo, day, partial=False):
        return page(
            request, "brief_panel.html" if partial else "brief.html", active="brief",
            day=day, items=[decode_item(row) for row in repo.items(day)],
            progress=metrics.progress(repo.db, day), run=repo.run(day), is_today=day == today(),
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
        if action not in {"keep", "skip", "note"}:
            raise HTTPException(404)
        note = form.get("note", "")
        if action == "note" and (not isinstance(note, str) or not 1 <= len(note.strip()) <= 200):
            raise HTTPException(422, "灵感备注须为 1–200 字")
        day = act(repo, ident, action, note.strip() if action == "note" else None)
        if day is None:
            raise HTTPException(404)
        if request.headers.get("HX-Request") == "true":
            return render_brief(request, repo, day, partial=True)
        return RedirectResponse(f"/?day={day}", status_code=303)

    @app.get("/kb")
    def knowledge(request: Request, hook: str = "", q: str = "", tag: str = "",
                  repo: Repository = Depends(repository)):
        cards = library(repo, hook=hook[:80], query=q[:200], tag=tag[:80])
        return page(request, "knowledge.html", active="kb", cards=cards, hooks=HOOKS,
                    hook=hook, query=q, tag=tag)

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
        history = repo.db.execute("SELECT * FROM runs ORDER BY run_date DESC LIMIT 30").fetchall()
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

    @app.get("/healthz")
    def health(repo: Repository = Depends(repository)):
        repo.db.execute("SELECT 1 FROM runs LIMIT 1")
        return {"status": "ok"}

    return app


app = create_app(fake=os.getenv("DYA_WEB_FAKE") == "1")
