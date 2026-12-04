"""反馈工单：用户在网页提交，Manager（Claude）每小时处理并在工单下回复。

命令行（供 Manager / 每小时的无人值守进程使用）：
  python -m dya.tickets pending            # 需要处理的工单（新建，或用户追加了消息）
  python -m dya.tickets pending --count    # 只输出数量（定时器用来判断要不要启动处理进程）
  python -m dya.tickets show ID
  python -m dya.tickets list [--all]
  python -m dya.tickets status ID doing|done|needinfo|wontfix
  python -m dya.tickets reply ID "回复内容" [--status done]   # 回复内容也可用 --file 路径
"""
import argparse
import sys
import time
from contextlib import closing
from pathlib import Path

from dya.config import load_config
from dya.db.migrate import connect, migrate

KINDS = {"bug": "问题", "idea": "想要的功能", "question": "疑问"}
STATUSES = {"new": "待处理", "doing": "处理中", "done": "已处理", "needinfo": "等你补充", "wontfix": "暂不做"}
MAX_BODY = 4000


def create(db, text, kind="idea", page=""):
    text = (text or "").strip()
    if not 1 <= len(text) <= 2000:
        raise ValueError("反馈内容须为 1–2000 字")
    kind = kind if kind in KINDS else "idea"
    now = int(time.time())
    title = text.splitlines()[0][:60]
    with db:
        ident = db.execute(
            "INSERT INTO tickets(created_ts, updated_ts, kind, page, status, title) VALUES (?, ?, ?, ?, 'new', ?)",
            (now, now, kind, (page or "")[:200], title),
        ).lastrowid
        db.execute("INSERT INTO ticket_messages(ticket_id, ts, author, body) VALUES (?, ?, 'user', ?)",
                   (ident, now, text))
    return ident


def add_message(db, ident, author, body, status=None):
    body = (body or "").strip()
    if not 1 <= len(body) <= MAX_BODY:
        raise ValueError("消息须为 1–%d 字" % MAX_BODY)
    if author not in {"user", "manager"}:
        raise ValueError("author")
    row = db.execute("SELECT status FROM tickets WHERE id=?", (ident,)).fetchone()
    if row is None:
        return False
    now = int(time.time())
    if author == "user":
        # 用户追问会把已处理 / 等补充的工单重新打开
        status = "new" if row["status"] in {"done", "needinfo", "wontfix"} else row["status"]
    with db:
        db.execute("INSERT INTO ticket_messages(ticket_id, ts, author, body) VALUES (?, ?, ?, ?)",
                   (ident, now, author, body))
        db.execute("UPDATE tickets SET updated_ts=?, status=COALESCE(?, status) WHERE id=?",
                   (now, status if status in STATUSES else None, ident))
    return True


def set_status(db, ident, status):
    if status not in STATUSES:
        raise ValueError("status")
    with db:
        return db.execute("UPDATE tickets SET status=?, updated_ts=? WHERE id=?",
                          (status, int(time.time()), ident)).rowcount == 1


def messages(db, ident):
    return db.execute("SELECT * FROM ticket_messages WHERE ticket_id=? ORDER BY ts, id", (ident,)).fetchall()


def listing(db, include_closed=True):
    where = "" if include_closed else "WHERE t.status NOT IN ('done', 'wontfix')"
    return db.execute(
        f"""SELECT t.*, (SELECT COUNT(*) FROM ticket_messages m WHERE m.ticket_id=t.id) AS n,
            (SELECT author FROM ticket_messages m WHERE m.ticket_id=t.id ORDER BY ts DESC, id DESC LIMIT 1) AS last_author,
            (SELECT MAX(ts) FROM ticket_messages m WHERE m.ticket_id=t.id AND author='manager') AS last_reply
            FROM tickets t {where} ORDER BY CASE t.status WHEN 'new' THEN 0 WHEN 'doing' THEN 1 WHEN 'needinfo' THEN 2 ELSE 3 END,
            t.updated_ts DESC"""
    ).fetchall()


def pending(db):
    """需要 Manager 处理：状态为 new 或 doing，或者最后一条消息来自用户。"""
    return [row for row in listing(db, include_closed=True)
            if row["status"] in {"new", "doing"} or row["last_author"] == "user"]


def unread_replies(db):
    """用户还没看过的 Manager 回复条数（导航栏角标）。"""
    # seen_ts 存的是用户看到过的最后一条 Manager 消息的 id（按 id 比较，避免同一秒的歧义）
    return db.execute(
        """SELECT COUNT(*) FROM tickets t WHERE EXISTS (SELECT 1 FROM ticket_messages m WHERE m.ticket_id=t.id
           AND m.author='manager' AND m.id > COALESCE(t.seen_ts, 0))"""
    ).fetchone()[0]


def mark_seen(db):
    with db:
        db.execute("""UPDATE tickets SET seen_ts = COALESCE((SELECT MAX(id) FROM ticket_messages m
                      WHERE m.ticket_id = tickets.id AND m.author = 'manager'), seen_ts)""")


def _fmt(ts):
    return time.strftime("%m-%d %H:%M", time.localtime(ts))


def main(argv=None):
    parser = argparse.ArgumentParser(description="反馈工单")
    parser.add_argument("--db", type=Path)
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("pending"); p.add_argument("--count", action="store_true")
    p = sub.add_parser("list"); p.add_argument("--all", action="store_true")
    p = sub.add_parser("show"); p.add_argument("id", type=int)
    p = sub.add_parser("status"); p.add_argument("id", type=int); p.add_argument("status", choices=sorted(STATUSES))
    p = sub.add_parser("reply"); p.add_argument("id", type=int); p.add_argument("body", nargs="?")
    p.add_argument("--file", type=Path); p.add_argument("--status", choices=sorted(STATUSES))
    args = parser.parse_args(argv)
    db_path = args.db or load_config().db_path
    with closing(connect(db_path)) as db:
        migrate(db)
        if args.cmd == "pending":
            rows = pending(db)
            if args.count:
                print(len(rows)); return 0
            for row in rows:
                print(f"#{row['id']} [{STATUSES[row['status']]}] {KINDS.get(row['kind'], row['kind'])} · {row['title']}")
            return 0
        if args.cmd == "list":
            for row in listing(db, include_closed=args.all):
                print(f"#{row['id']} [{STATUSES[row['status']]}] {_fmt(row['updated_ts'])} {row['title']}")
            return 0
        if args.cmd == "show":
            row = db.execute("SELECT * FROM tickets WHERE id=?", (args.id,)).fetchone()
            if row is None:
                print("没有这个工单", file=sys.stderr); return 1
            print(f"#{row['id']} {KINDS.get(row['kind'], row['kind'])} · {STATUSES[row['status']]} · 来自页面 {row['page'] or '-'}")
            for m in messages(db, args.id):
                who = "用户" if m["author"] == "user" else "Manager"
                print(f"\n--- {who} {_fmt(m['ts'])} ---\n{m['body']}")
            return 0
        if args.cmd == "status":
            return 0 if set_status(db, args.id, args.status) else 1
        if args.cmd == "reply":
            body = args.file.read_text(encoding="utf-8") if args.file else (args.body or sys.stdin.read())
            return 0 if add_message(db, args.id, "manager", body, args.status) else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
