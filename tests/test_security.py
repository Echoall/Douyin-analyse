import re
import time
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from dya.config import Config
from dya.web import security
from dya.web.app import create_app

ORIGIN = "http://testserver"
PASSWORD = "correct-horse-battery-9"


def token(response):
    return re.search(r'name="csrf" value="([^"]+)"', response.text).group(1)


@pytest.fixture
def client(tmp_path):
    cfg = replace(Config(), db_path=tmp_path / "s.db", web_password_hash=security.hash_password(PASSWORD),
                  allowed_hosts=("testserver", "*.trycloudflare.com"))
    with TestClient(create_app(cfg, fake=True)) as c:
        yield c


def login(client, password=PASSWORD, next_path="/"):
    page = client.get("/login")
    return client.post("/login", data={"csrf": token(page), "password": password, "next": next_path},
                       headers={"Origin": ORIGIN}, follow_redirects=False)


def test_password_hash_roundtrip():
    stored = security.hash_password("abc123def456")
    assert security.verify_password("abc123def456", stored)
    assert not security.verify_password("abc123def457", stored)
    assert not security.verify_password("x", "garbage")


def test_every_page_requires_login(client):
    for path in ("/", "/kb", "/hunt", "/feedback", "/settings", "/auth", "/stats", "/runs"):
        response = client.get(path, follow_redirects=False)
        assert response.status_code == 303 and response.headers["location"].startswith("/login?next=")
    assert client.post("/items/1/keep", data={}, follow_redirects=False).status_code == 401
    assert client.get("/healthz").status_code == 200
    assert client.get("/static/app.css").status_code == 200


def test_login_then_access_and_logout(client):
    bad = login(client, "wrong-password")
    assert bad.status_code == 200 and "密码不对" in bad.text
    good = login(client, next_path="/kb")
    assert good.status_code == 303 and good.headers["location"] == "/kb"
    cookie = good.headers["set-cookie"]
    assert "HttpOnly" in cookie and "SameSite=lax" in cookie.replace("Lax", "lax")
    assert client.get("/kb").status_code == 200
    settings = client.get("/settings")
    out = client.post("/logout", data={"csrf": token(settings)}, headers={"Origin": ORIGIN}, follow_redirects=False)
    assert out.status_code == 303
    assert client.get("/kb", follow_redirects=False).status_code == 303


def test_open_redirect_blocked(client):
    response = login(client, next_path="//evil.example/x")
    assert response.headers["location"] == "/"


def test_bruteforce_lockout(client):
    for _ in range(5):
        login(client, "nope-nope-nope")
    locked = login(client)  # 即使密码正确也拒绝
    assert "已暂时锁定" in locked.text


def test_security_headers_and_hosts(client):
    response = client.get("/login")
    csp = response.headers["content-security-policy"]
    assert "frame-ancestors 'none'" in csp and "script-src 'self'" in csp
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert client.get("/login", headers={"Host": "abc-def.trycloudflare.com"}).status_code == 200
    assert client.get("/login", headers={"Host": "evil.example"}).status_code == 400
    assert "<script>" not in response.text


def test_session_expiry_and_password_rotation():
    s = security.Sessions(b"k", days=1, password_hash="a")
    tok = s.issue()
    assert s.valid(tok)
    assert not security.Sessions(b"k", days=1, password_hash="b").valid(tok)  # 改密码后旧会话失效
    issued = str(int(time.time()) - 2 * 86400)
    old = s.issue().split(".")
    forged = f"{issued}.{old[1]}." + __import__("hmac").new(s.key, f"{issued}.{old[1]}".encode(), "sha256").hexdigest()
    assert not s.valid(forged)


@pytest.mark.parametrize("scheme", ["http", "https"])
def test_secure_session_cookie_follows_trusted_forwarded_proto(tmp_path, scheme):
    from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

    config = replace(Config(), db_path=tmp_path / "proxy.db",
                     web_password_hash=security.hash_password(PASSWORD),
                     allowed_hosts=("testserver",))
    app = ProxyHeadersMiddleware(create_app(config, fake=True), trusted_hosts="127.0.0.1")
    with TestClient(app, client=("127.0.0.1", 5000)) as browser:
        forwarded = {"X-Forwarded-Proto": scheme}
        csrf = token(browser.get("/login", headers=forwarded))
        # The ASGI transport is HTTP in both cases. Reproduce the cookies
        # the browser would send to the external scheme through the tunnel.
        response = browser.post(
            "/login",
            data={"csrf": csrf, "password": PASSWORD},
            headers={**forwarded, "Origin": f"{scheme}://testserver", "Cookie": f"dya_csrf={csrf}"},
            follow_redirects=False,
        )
    assert response.status_code == 303
    session = next(header for header in response.headers.get_list("set-cookie")
                   if header.startswith(f"{security.SESSION_COOKIE}="))
    assert ("; Secure" in session) == (scheme == "https")
