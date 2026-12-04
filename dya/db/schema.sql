CREATE TABLE IF NOT EXISTS videos (
    id TEXT PRIMARY KEY, author_id TEXT, author_name TEXT, author_followers INTEGER,
    title TEXT, publish_ts INTEGER, likes INTEGER, comments INTEGER, shares INTEGER,
    collects INTEGER, text TEXT, text_status TEXT, raw_json TEXT,
    first_seen_ts INTEGER, updated_ts INTEGER
);
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY, run_date TEXT UNIQUE NOT NULL, status TEXT NOT NULL,
    started_ts INTEGER, finished_ts INTEGER, n_candidates INTEGER DEFAULT 0,
    n_selected INTEGER DEFAULT 0, cost_cny REAL DEFAULT 0, error TEXT, log TEXT
);
CREATE TABLE IF NOT EXISTS brief_items (
    id INTEGER PRIMARY KEY, run_date TEXT NOT NULL, video_id TEXT NOT NULL REFERENCES videos(id),
    source TEXT NOT NULL, rank INTEGER, score REAL, score_detail TEXT, card TEXT,
    card_status TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'pending',
    note TEXT, acted_ts INTEGER, UNIQUE(run_date, video_id)
);
CREATE INDEX IF NOT EXISTS brief_items_video ON brief_items(video_id);
CREATE TABLE IF NOT EXISTS kb_cards (
    id INTEGER PRIMARY KEY, video_id TEXT UNIQUE NOT NULL REFERENCES videos(id),
    brief_item_id INTEGER REFERENCES brief_items(id), hook_type TEXT, angle TEXT, beats TEXT,
    pain_point TEXT, takeaways TEXT, tags TEXT, note TEXT, created_ts INTEGER,
    deleted INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS keywords (
    id INTEGER PRIMARY KEY, text TEXT UNIQUE NOT NULL, enabled INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS authors (
    key TEXT PRIMARY KEY, unique_id TEXT, nickname TEXT, signature TEXT,
    followers INTEGER, matched INTEGER, checked_ts INTEGER
);
CREATE TABLE IF NOT EXISTS kv (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY, ts INTEGER, type TEXT, payload TEXT
);
CREATE TABLE IF NOT EXISTS llm_calls (
    id INTEGER PRIMARY KEY, ts INTEGER, run_date TEXT, model TEXT,
    in_tokens INTEGER, out_tokens INTEGER, cache_hit_tokens INTEGER, cost_cny REAL, ok INTEGER
);
CREATE INDEX IF NOT EXISTS llm_calls_date ON llm_calls(run_date);
