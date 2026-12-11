-- Product Hunt 新站监控后台 schema
-- 由 db.py 在启动时执行；幂等（IF NOT EXISTS）。

PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;

CREATE TABLE IF NOT EXISTS products (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ph_key TEXT NOT NULL UNIQUE,                 -- /products/<slug>
  name TEXT NOT NULL,
  tagline TEXT DEFAULT '',
  ph_url TEXT NOT NULL,
  website_url TEXT DEFAULT '',                 -- PH 跳转链接
  real_url TEXT,                               -- 解析后的真实官网
  domain TEXT,                                 -- 完整 host
  registrable_domain TEXT,                     -- 可注册域名（站点键）
  votes_count INTEGER DEFAULT 0,
  comments_count INTEGER DEFAULT 0,
  topics_json TEXT DEFAULT '[]',
  launch_date TEXT NOT NULL,                   -- PH 榜单 UTC 日期 YYYY-MM-DD
  first_seen_date TEXT NOT NULL,
  last_seen_date TEXT NOT NULL,
  ph_created_at TEXT,
  ph_featured_at TEXT,
  is_featured INTEGER DEFAULT 0,
  resolve_status TEXT NOT NULL DEFAULT 'pending'
    CHECK (resolve_status IN ('pending','ok','failed','no_website','store','manual')),
  resolve_method TEXT DEFAULT '',              -- ph_redirect | google | duckduckgo | manual
  resolve_error TEXT,
  resolve_attempts INTEGER DEFAULT 0,
  resolved_at TEXT,
  fetched_at TEXT NOT NULL,
  raw_json TEXT
);

CREATE INDEX IF NOT EXISTS idx_products_launch ON products(launch_date);
CREATE INDEX IF NOT EXISTS idx_products_domain ON products(registrable_domain);
CREATE INDEX IF NOT EXISTS idx_products_resolve ON products(resolve_status);

CREATE TABLE IF NOT EXISTS sites (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  domain TEXT NOT NULL UNIQUE,                 -- 可注册域名
  monthly_visits INTEGER,
  search_share REAL,
  direct_share REAL,
  social_share REAL,
  referral_share REAL,
  paid_share REAL,
  notes TEXT DEFAULT '',
  tags TEXT DEFAULT '',
  status TEXT NOT NULL DEFAULT 'todo'
    CHECK (status IN ('todo','candidate','watch','rejected')),
  aitdk_updated_at TEXT,
  first_seen_at TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS domain_meta (
  domain TEXT PRIMARY KEY,
  registration_date TEXT,
  registrar TEXT,
  rdap_status TEXT NOT NULL DEFAULT 'pending'
    CHECK (rdap_status IN ('pending','ok','not_found','error','manual')),
  rdap_error TEXT,
  rdap_raw_json TEXT,
  fetched_at TEXT,
  manual_registration_date TEXT,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS keywords (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  site_id INTEGER NOT NULL REFERENCES sites(id) ON DELETE CASCADE,
  keyword TEXT NOT NULL,
  keyword_norm TEXT NOT NULL,
  volume INTEGER,
  traffic INTEGER,
  traffic_share REAL,
  position REAL,
  cpc REAL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  UNIQUE (site_id, keyword_norm)
);

CREATE INDEX IF NOT EXISTS idx_keywords_norm ON keywords(keyword_norm);

CREATE TABLE IF NOT EXISTS snapshots (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  site_id INTEGER NOT NULL REFERENCES sites(id) ON DELETE CASCADE,
  captured_on TEXT NOT NULL,
  monthly_visits INTEGER,
  search_share REAL,
  direct_share REAL,
  social_share REAL,
  referral_share REAL,
  paid_share REAL,
  keywords_json TEXT DEFAULT '[]',
  note TEXT DEFAULT '',
  created_at TEXT NOT NULL,
  UNIQUE (site_id, captured_on)
);

CREATE TABLE IF NOT EXISTS job_runs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  kind TEXT NOT NULL,                          -- daily | resolve | rebuild
  status TEXT NOT NULL
    CHECK (status IN ('queued','running','success','partial','failed','skipped')),
  trigger TEXT NOT NULL DEFAULT 'manual',       -- task | scheduler | manual | ui
  date_key TEXT NOT NULL DEFAULT '',
  params_json TEXT DEFAULT '{}',
  stats_json TEXT DEFAULT '{}',
  error TEXT,
  log_path TEXT,
  pid INTEGER,
  started_at TEXT,
  finished_at TEXT,
  created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_jobs_created ON job_runs(created_at DESC);
CREATE UNIQUE INDEX IF NOT EXISTS ux_jobs_active
  ON job_runs(kind, date_key)
  WHERE status IN ('queued','running');

CREATE TABLE IF NOT EXISTS settings (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS fetch_state (
  day TEXT PRIMARY KEY,
  cursor TEXT,
  pages INTEGER DEFAULT 0,
  total INTEGER,
  done INTEGER DEFAULT 0,
  updated_at TEXT NOT NULL
);
