"""把真实 CLI 输出脱敏成测试 fixture：保留结构和数值类型，替换所有可识别内容。

用法：python3 -I tools/sanitize_fixture.py IN.json OUT.json [--seed NAME]
只由 Manager 在 VPS 上运行；真实输入永远不进仓库。
"""
import hashlib
import json
import re
import sys

TEXT_KEYS = {"high_quality_text", "Desc", "Caption", "title", "ItemTitle", "signature", "Signature", "custom_verify"}
NAME_KEYS = {"nickname", "Nickname"}
ID_STR_KEYS = {"OpenId", "OpenUserId", "OpenUniqueId", "open_id", "uid", "UniqueId", "log_id", "search_id", "Uri"}
ID_INT_KEYS = {"Id", "GroupId", "ShortId", "item_id", "ItemIds", "room_id"}
URL_RE = re.compile(r"^https?://")
FILLER = "这是一段用于测试的合成口播文本，内容与任何真实作品无关。"


def h(s, n=8):
    return hashlib.sha256(str(s).encode()).hexdigest()[:n]


def fake_int_id(v):
    return int("7" + str(int(h(v, 15), 16))[:18].rjust(18, "0"))


def fake_text(v, key):
    if not v:
        return v
    n = min(len(v), 600)
    base = f"[{key}#{h(v,4)}]" + FILLER * (n // len(FILLER) + 1)
    return base[:n]


def walk(o, key=None):
    if isinstance(o, dict):
        out = {}
        for k, v in o.items():
            nk = str(fake_int_id(k.split(".")[0])) + ("." + h(k, 6) if "." in k else "") if re.fullmatch(r"\d{15,}(\.\d+)?", k) else k
            out[nk] = walk(v, k)
        return out
    if isinstance(o, list):
        return [walk(x, key) for x in o]
    if isinstance(o, str):
        if key in NAME_KEYS:
            return "作者" + h(o, 4)
        if key in TEXT_KEYS:
            return fake_text(o, key)
        if key in ID_STR_KEYS:
            return ("fake_" + h(o, 20)) if not o.isdigit() else str(fake_int_id(o))
        if URL_RE.match(o):
            return "https://example.invalid/" + h(o, 10)
        if re.fullmatch(r"\d{15,}", o):
            return str(fake_int_id(o))
        return o
    if isinstance(o, int) and not isinstance(o, bool) and key in ID_INT_KEYS:
        return fake_int_id(o)
    return o


if __name__ == "__main__":
    src, dst = sys.argv[1], sys.argv[2]
    data = json.load(open(src, encoding="utf-8"))
    data = walk(data)
    if isinstance(data, dict) and isinstance(data.get("error"), dict):
        data["error"].pop("details", None)
    json.dump(data, open(dst, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
