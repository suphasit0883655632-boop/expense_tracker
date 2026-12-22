PRAGMA foreign_keys=ON;
CREATE TABLE IF NOT EXISTS meta (
 id INTEGER PRIMARY KEY CHECK(id=1), instance_id TEXT NOT NULL,
 revision INTEGER NOT NULL DEFAULT 0, schema_version INTEGER NOT NULL DEFAULT 3
);
CREATE TABLE IF NOT EXISTS accounts (
 id TEXT PRIMARY KEY, name TEXT NOT NULL, active INTEGER NOT NULL DEFAULT 1 CHECK(active IN(0,1)),
 owner_id TEXT, UNIQUE(owner_id,name)
);
-- Safe directory for cloud authorization. No passwords, hashes or session secrets.
CREATE TABLE IF NOT EXISTS access_members (
 id TEXT PRIMARY KEY,email TEXT NOT NULL UNIQUE COLLATE NOCASE,display_name TEXT NOT NULL,
 role TEXT NOT NULL CHECK(role IN('admin','user')),active INTEGER NOT NULL CHECK(active IN(0,1))
);
CREATE TABLE IF NOT EXISTS settings (
 id INTEGER PRIMARY KEY CHECK(id=1), vat TEXT NOT NULL DEFAULT '7',
 fee TEXT NOT NULL DEFAULT '1', tax TEXT NOT NULL DEFAULT '3'
);
INSERT OR IGNORE INTO settings(id) VALUES(1);
CREATE TABLE IF NOT EXISTS imports (
 id TEXT PRIMARY KEY, account TEXT NOT NULL REFERENCES accounts(id),
 kind TEXT NOT NULL CHECK(kind IN('orders','clicks','ads')), slot INTEGER NOT NULL CHECK(slot BETWEEN 1 AND 3),
 filename TEXT NOT NULL, archive_path TEXT, sha256 TEXT, dates TEXT NOT NULL,
 row_count INTEGER NOT NULL, status TEXT NOT NULL CHECK(status IN('imported','deleted')),
 created_at TEXT NOT NULL DEFAULT(strftime('%Y-%m-%dT%H:%M:%f+00:00','now')), actor TEXT
);
CREATE TABLE IF NOT EXISTS report_rows (
 id INTEGER PRIMARY KEY AUTOINCREMENT, account TEXT NOT NULL REFERENCES accounts(id), day TEXT NOT NULL,
 kind TEXT NOT NULL CHECK(kind IN('orders','clicks','ads')), slot INTEGER NOT NULL CHECK(slot BETWEEN 1 AND 3),
 import_id TEXT NOT NULL REFERENCES imports(id),
 sub1 TEXT NOT NULL, sub2 TEXT NOT NULL, order_id TEXT NOT NULL DEFAULT '', canceled INTEGER NOT NULL DEFAULT 0,
 confirmed INTEGER NOT NULL DEFAULT 0, gmv TEXT NOT NULL DEFAULT '0', commission TEXT NOT NULL DEFAULT '0',
 shopee TEXT NOT NULL DEFAULT '0', seller TEXT NOT NULL DEFAULT '0', spend TEXT NOT NULL DEFAULT '0',
 fb_clicks INTEGER NOT NULL DEFAULT 0, clicks INTEGER NOT NULL DEFAULT 0, raw TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS report_day_account_type ON report_rows(account,day,kind,slot);
CREATE INDEX IF NOT EXISTS report_day ON report_rows(day);
CREATE TABLE IF NOT EXISTS visitors (
 account TEXT NOT NULL REFERENCES accounts(id), day TEXT NOT NULL, sub1 TEXT NOT NULL, vst INTEGER NOT NULL CHECK(vst>=0),
 PRIMARY KEY(account,day,sub1)
);
CREATE TABLE IF NOT EXISTS income (
 id TEXT PRIMARY KEY, account TEXT NOT NULL REFERENCES accounts(id), day TEXT NOT NULL,
 name TEXT NOT NULL, amount TEXT NOT NULL, status TEXT NOT NULL CHECK(status IN('pending','paid')), note TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS goals (
 account TEXT NOT NULL REFERENCES accounts(id), month TEXT NOT NULL, half INTEGER NOT NULL CHECK(half IN(1,2)), sub1 TEXT NOT NULL,
 spend TEXT NOT NULL, orders INTEGER NOT NULL CHECK(orders>=0), vst INTEGER NOT NULL CHECK(vst>=0),
 PRIMARY KEY(account,month,half,sub1)
);
CREATE TABLE IF NOT EXISTS notes (
 account TEXT NOT NULL REFERENCES accounts(id), day TEXT NOT NULL, sub1 TEXT NOT NULL, sub2 TEXT NOT NULL, note TEXT NOT NULL,
 PRIMARY KEY(account,day,sub1,sub2)
);
-- V3: one transaction for members + permissions + business rows.
-- Passwords are stored as salted hashes; the V3 cloud snapshot is encrypted.
CREATE TABLE IF NOT EXISTS members(
 id TEXT PRIMARY KEY,email TEXT UNIQUE COLLATE NOCASE NOT NULL,display_name TEXT NOT NULL,password_hash TEXT NOT NULL,
 role TEXT NOT NULL CHECK(role IN('admin','user')),active INTEGER NOT NULL DEFAULT 1 CHECK(active IN(0,1)),last_login TEXT,
 auth_version INTEGER NOT NULL DEFAULT 1
);
