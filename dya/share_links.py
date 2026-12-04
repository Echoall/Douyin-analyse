"""Read Douyin artwork IDs from copied share text and official redirects."""

import re
from urllib.parse import urljoin, urlsplit

import httpx


MAX_TEXT_LENGTH = 2000
MAX_LINKS = 5
MAX_HOPS = 3
HOP_TIMEOUT = 5
HOSTS = frozenset({"douyin.com", "v.douyin.com", "www.douyin.com", "iesdouyin.com", "www.iesdouyin.com"})
URL_PATTERN = re.compile(r"https?://[!-~]+", re.IGNORECASE)
VIDEO_PATH = re.compile(r"^/(?:share/)?(?:video|note)/([1-9][0-9]{0,18})/?$")
SHORT_PATH = re.compile(r"^/[A-Za-z0-9_-]{1,80}/?$")
REDIRECTS = {301, 302, 303, 307, 308}


class ShareLinkError(ValueError):
    pass


def extract_links(text):
    if not isinstance(text, str) or len(text) > MAX_TEXT_LENGTH:
        raise ValueError("分享文案最多 2000 字。")
    links = list(dict.fromkeys(
        match.group().rstrip(".,;!?)]}>'\"") for match in URL_PATTERN.finditer(text)
    ))
    if not links:
        raise ValueError("请粘贴包含抖音链接的分享文案。")
    if len(links) > MAX_LINKS:
        raise ValueError("一次最多提交 5 个链接。")
    return links


def validated_url(url):
    if not isinstance(url, str) or "\\" in url or any(ord(c) < 33 or ord(c) == 127 for c in url):
        raise ShareLinkError("BAD_LINK")
    try:
        parts = urlsplit(url)
        host = parts.hostname
    except ValueError as error:
        raise ShareLinkError("BAD_LINK") from error
    # Compare the entire authority to reject credentials, ports and alternate host spellings.
    if parts.scheme != "https" or host not in HOSTS or parts.netloc.lower() != host:
        raise ShareLinkError("BAD_LINK")
    return parts


def direct_id(parts):
    if parts.hostname == "v.douyin.com":
        return None
    match = VIDEO_PATH.fullmatch(parts.path)
    if match and int(match[1]) < 2**63:
        return match[1]
    return None


def resolve_id(url, http):
    parts = validated_url(url)
    ident = direct_id(parts)
    if ident:
        return ident
    if parts.hostname != "v.douyin.com" or not SHORT_PATH.fullmatch(parts.path):
        raise ShareLinkError("NO_VIDEO_ID")

    current = url
    for _ in range(MAX_HOPS):
        try:
            with http.stream("GET", current, follow_redirects=False, timeout=HOP_TIMEOUT) as response:
                location = response.headers.get("Location")
                if response.status_code not in REDIRECTS or not location:
                    raise ShareLinkError("NO_VIDEO_ID")
        except httpx.TimeoutException as error:
            raise ShareLinkError("LINK_TIMEOUT") from error
        except httpx.RequestError as error:
            raise ShareLinkError("LINK_UNAVAILABLE") from error
        if "\\" in location or any(ord(c) < 33 or ord(c) == 127 for c in location):
            raise ShareLinkError("UNSAFE_REDIRECT")
        try:
            current = urljoin(current, location)
            parts = validated_url(current)
        except ValueError as error:
            raise ShareLinkError("UNSAFE_REDIRECT") from error
        ident = direct_id(parts)
        if ident:
            return ident
    raise ShareLinkError("REDIRECT_LIMIT")
