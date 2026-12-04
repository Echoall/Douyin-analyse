"""公网访问的安全层：密码登录、签名会话、登录限速、安全响应头。

- 密码只存 scrypt 哈希（config: web_password_hash），明文不落盘。
- 会话 cookie：HMAC 签名，HttpOnly + Secure + SameSite=Lax，默认 30 天。
- 登录失败限速：同一 IP 15 分钟 5 次、全站 1 小时 30 次，超过即锁定，期间连正确密码也拒绝。
- 所有页面（除登录页、静态文件、健康检查）都要求登录。
"""
import base64
import hashlib
import hmac
import secrets
import time
from collections import deque

SESSION_COOKIE = "dya_session"
SCRYPT = {"n": 2 ** 14, "r": 8, "p": 1, "dklen": 32}
PUBLIC_PATHS = ("/login", "/static/", "/healthz")


def hash_password(password, salt=None):
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, **SCRYPT)
    return "scrypt$" + base64.b64encode(salt).decode() + "$" + base64.b64encode(digest).decode()


def verify_password(password, stored):
    try:
        scheme, salt, digest = stored.split("$")
        if scheme != "scrypt":
            return False
        expected = base64.b64decode(digest)
        actual = hashlib.scrypt(password.encode(), salt=base64.b64decode(salt), **SCRYPT)
        return hmac.compare_digest(actual, expected)
    except (ValueError, TypeError):
        return False


class Sessions:
    def __init__(self, secret: bytes, days: int = 30, password_hash: str = ""):
        # 把密码哈希混进签名密钥：改密码后所有旧会话自动失效
        self.key = hashlib.sha256(secret + b"|" + password_hash.encode()).digest()
        self.ttl = days * 86400

    def issue(self):
        payload = f"{int(time.time())}.{secrets.token_urlsafe(16)}"
        return payload + "." + hmac.new(self.key, payload.encode(), hashlib.sha256).hexdigest()

    def valid(self, token):
        try:
            issued, nonce, signature = token.split(".")
            payload = f"{issued}.{nonce}"
            good = hmac.compare_digest(hmac.new(self.key, payload.encode(), hashlib.sha256).hexdigest(), signature)
            return good and 0 <= time.time() - int(issued) <= self.ttl
        except (ValueError, AttributeError):
            return False


class Throttle:
    def __init__(self, per_ip=5, per_ip_window=900, total=30, total_window=3600):
        self.per_ip, self.per_ip_window = per_ip, per_ip_window
        self.total, self.total_window = total, total_window
        self.by_ip: dict[str, deque] = {}
        self.all: deque = deque()

    def _trim(self, queue, window, now):
        while queue and now - queue[0] > window:
            queue.popleft()

    def blocked(self, ip, now=None):
        now = now or time.time()
        queue = self.by_ip.setdefault(ip, deque())
        self._trim(queue, self.per_ip_window, now)
        self._trim(self.all, self.total_window, now)
        return len(queue) >= self.per_ip or len(self.all) >= self.total

    def fail(self, ip, now=None):
        now = now or time.time()
        self.by_ip.setdefault(ip, deque()).append(now)
        self.all.append(now)
        if len(self.by_ip) > 10_000:  # 防止被大量 IP 撑爆内存
            self.by_ip.clear()

    def success(self, ip):
        self.by_ip.pop(ip, None)


def security_headers(https: bool):
    headers = {
        "Content-Security-Policy": (
            "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data:; connect-src 'self'; form-action 'self'; "
            "frame-ancestors 'none'; base-uri 'none'; object-src 'none'"
        ),
        "X-Content-Type-Options": "nosniff",
        "X-Frame-Options": "DENY",
        "Referrer-Policy": "same-origin",
        "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=()",
        "Cross-Origin-Opener-Policy": "same-origin",
    }
    if https:
        headers["Strict-Transport-Security"] = "max-age=31536000"
    return headers


if __name__ == "__main__":
    import getpass
    import sys
    first = getpass.getpass("新密码：")
    if len(first) < 12 or first != getpass.getpass("再输一次："):
        sys.exit("两次不一致或少于 12 位")
    print(hash_password(first))
