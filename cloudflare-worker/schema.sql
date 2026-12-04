-- line-bridge/cloudflare-worker/schema.sql
-- Run: wrangler d1 execute line-trade-relay-db --file=schema.sql

CREATE TABLE IF NOT EXISTS messages (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  sender TEXT NOT NULL,
  text TEXT NOT NULL,
  group_name TEXT,
  ts TEXT NOT NULL,           -- ISO8601 from phone
  raw TEXT,                   -- JSON extras
  received_at TEXT DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_messages_ts ON messages(ts);
CREATE INDEX IF NOT EXISTS idx_messages_received ON messages(received_at);

-- Health check table
CREATE TABLE IF NOT EXISTS health (
  key TEXT PRIMARY KEY,
  value TEXT,
  updated_at TEXT DEFAULT (datetime('now'))
);