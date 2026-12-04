"""Create a consistent SQLite snapshot while the dashboard stays online."""

import argparse
import os
import sqlite3
import tempfile
from contextlib import closing
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from dya.config import load_config


def backup(database: Path, destination: Path, day: date, keep=14) -> Path | None:
    if not database.is_file():
        return None
    destination.mkdir(parents=True, exist_ok=True, mode=0o700)
    target = destination / f"dya-{day.isoformat()}.sqlite3"
    descriptor, name = tempfile.mkstemp(prefix=".dya-", suffix=".tmp", dir=destination)
    os.close(descriptor)
    staging = Path(name)
    try:
        with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as source:
            with closing(sqlite3.connect(staging)) as snapshot:
                source.backup(snapshot)
                if snapshot.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                    raise sqlite3.DatabaseError("backup failed integrity check")
        # Keep the temporary file owner-only. Replacing with a complete snapshot is atomic.
        staging.replace(target)
    finally:
        staging.unlink(missing_ok=True)
    completed = sorted(destination.glob("dya-????-??-??.sqlite3"), reverse=True)
    for previous in completed[keep:]:
        previous.unlink()
    return target


def main(argv=None):
    parser = argparse.ArgumentParser(description="备份抖音对标雷达数据库")
    parser.add_argument("--db", type=Path)
    parser.add_argument("--directory", type=Path)
    args = parser.parse_args(argv)
    database = args.db or load_config().db_path
    directory = args.directory or database.parent / "backups"
    day = datetime.now(ZoneInfo("Asia/Shanghai")).date()
    result = backup(database, directory, day)
    print(f"SQLite backup: {result.name}" if result else "SQLite database not created yet")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
