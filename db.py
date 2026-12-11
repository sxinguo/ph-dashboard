# -*- coding: utf-8 -*-
"""SQLite 数据层：schema、历史导入、产品/站点/关键词/任务读取与写入。"""
import json
import sqlite3
from collections import OrderedDict
from datetime import datetime, timedelta, timezone
from pathlib import Path

import config
import domain_utils

SCHEMA_PATH = config.BASE_DIR / "schema.sql"


# ---------------------------------------------------------------- 基础

def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def today_utc() -> str:
    return datetime.now(timezone.utc).date().isoformat()


def connect() -> sqlite3.Connection:
    config.ensure_dirs()
    conn = sqlite3.connect(config.DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_db() -> None:
    config.ensure_dirs()
    sql = SCHEMA_PATH.read_text(encoding="utf-8")
    with connect() as conn:
        conn.executescript(sql)
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(products)")}
        if "resolve_method" not in cols:
            conn.execute("ALTER TABLE products ADD COLUMN resolve_method TEXT DEFAULT ''")
    migrate_ph_keys()


def migrate_ph_keys() -> int:
    """PH 允许同一 /products/<slug> 有多次发布；用 API 的 post id 做唯一键。

    历史 JSON 没有 id 的行保持 slug 键；有 raw_json.id 的行迁移到 id:<id>。
    """
    changed = 0
    with connect() as conn:
        rows = conn.execute(
            "SELECT id, ph_key, raw_json FROM products WHERE ph_key NOT LIKE 'id:%'"
        ).fetchall()
        for row in rows:
            raw = _loads(row["raw_json"], {})
            post_id = raw.get("id") if isinstance(raw, dict) else None
            if not post_id:
                continue
            new_key = f"id:{post_id}"
            if new_key == row["ph_key"]:
                continue
            try:
                conn.execute("UPDATE products SET ph_key=? WHERE id=?", (new_key, row["id"]))
                changed += 1
            except sqlite3.IntegrityError:
                pass
    return changed


def _row_to_dict(row) -> dict:
    return dict(row) if row is not None else None


def _loads(value, default):
    if not value:
        return default
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return default


# ---------------------------------------------------------------- settings

def get_setting(key: str, default: str = "") -> str:
    with connect() as conn:
        row = conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return row["value"] if row else default


def set_setting(key: str, value: str) -> None:
    with connect() as conn:
        conn.execute(
            "INSERT INTO settings(key, value, updated_at) VALUES(?,?,?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
            (key, str(value), now_iso()),
        )


# ---------------------------------------------------------------- 产品

def _topics_from_post(post: dict) -> list:
    topics = post.get("topics") or {}
    if isinstance(topics, dict):
        nodes = topics.get("nodes") or []
        return [n.get("name") for n in nodes if isinstance(n, dict) and n.get("name")]
    if isinstance(topics, list):
        out = []
        for n in topics:
            if isinstance(n, dict) and n.get("name"):
                out.append(n["name"])
            elif isinstance(n, str):
                out.append(n)
        return out
    return []


def normalize_product(post: dict, day: str, fetched_at: str = None) -> dict:
    """把 PH API / 历史 JSON 的一条产品转成 products 表字段。"""
    fetched_at = fetched_at or now_iso()
    ph_url = (post.get("url") or "").strip()
    post_id = str(post.get("id") or "").strip()
    ph_key = f"id:{post_id}" if post_id else (domain_utils.ph_key(ph_url) or ph_url)
    website_url = (post.get("website") or "").strip()
    for link in post.get("productLinks") or []:
        if not isinstance(link, dict):
            continue
        if str(link.get("type") or "").lower() == "website" and link.get("url"):
            website_url = str(link["url"]).strip()
            break
    real = (post.get("real_website") or "").strip()
    if real.startswith("(") or "producthunt.com/r/" in real:
        real = ""
    kind = domain_utils.classify_final_url(real) if real else ""
    if real and kind == "site":
        resolve_status = "ok"
    elif real and kind == "store":
        resolve_status = "store"
    elif real and kind in ("ph_page", "blank"):
        resolve_status = "pending"
        real = ""
    else:
        resolve_status = "pending" if website_url else "no_website"
    host = domain_utils.host_of(real) if real else ""
    registrable = domain_utils.registrable_domain(host) if host else ""
    featured_at = post.get("featuredAt") or ""
    return {
        "ph_key": ph_key,
        "name": (post.get("name") or "").strip() or "(未命名)",
        "tagline": (post.get("tagline") or "").strip(),
        "ph_url": ph_url,
        "website_url": website_url,
        "real_url": real or None,
        "domain": host or None,
        "registrable_domain": registrable or None,
        "votes_count": int(post.get("votesCount") or 0),
        "comments_count": int(post.get("commentsCount") or 0),
        "topics_json": json.dumps(_topics_from_post(post), ensure_ascii=False),
        "launch_date": day,
        "first_seen_date": day,
        "last_seen_date": day,
        "ph_created_at": post.get("createdAt") or "",
        "ph_featured_at": featured_at,
        "is_featured": 1 if featured_at or post.get("_featured") else 0,
        "resolve_status": resolve_status,
        "resolve_method": "",
        "resolve_error": None,
        "resolve_attempts": 0,
        "resolved_at": fetched_at if real else None,
        "fetched_at": fetched_at,
        "raw_json": json.dumps(post, ensure_ascii=False),
    }


def upsert_product(p: dict) -> int:
    with connect() as conn:
        conn.execute(
            """
            INSERT INTO products (
              ph_key, name, tagline, ph_url, website_url, real_url, domain,
              registrable_domain, votes_count, comments_count, topics_json,
              launch_date, first_seen_date, last_seen_date, ph_created_at,
              ph_featured_at, is_featured, resolve_status, resolve_method, resolve_error,
              resolve_attempts, resolved_at, fetched_at, raw_json
            ) VALUES (
              :ph_key, :name, :tagline, :ph_url, :website_url, :real_url, :domain,
              :registrable_domain, :votes_count, :comments_count, :topics_json,
              :launch_date, :first_seen_date, :last_seen_date, :ph_created_at,
              :ph_featured_at, :is_featured, :resolve_status, :resolve_method, :resolve_error,
              :resolve_attempts, :resolved_at, :fetched_at, :raw_json
            )
            ON CONFLICT(ph_key) DO UPDATE SET
              name=excluded.name,
              tagline=excluded.tagline,
              ph_url=excluded.ph_url,
              website_url=CASE WHEN excluded.website_url != '' THEN excluded.website_url ELSE products.website_url END,
              real_url=COALESCE(NULLIF(products.real_url,''), excluded.real_url),
              domain=COALESCE(NULLIF(products.domain,''), excluded.domain),
              registrable_domain=COALESCE(NULLIF(products.registrable_domain,''), excluded.registrable_domain),
              votes_count=excluded.votes_count,
              comments_count=excluded.comments_count,
              topics_json=excluded.topics_json,
              ph_created_at=excluded.ph_created_at,
              ph_featured_at=CASE WHEN excluded.ph_featured_at != '' THEN excluded.ph_featured_at ELSE products.ph_featured_at END,
              is_featured=MAX(products.is_featured, excluded.is_featured),
              resolve_status=CASE
                WHEN products.resolve_status IN ('ok','manual','store') THEN products.resolve_status
                WHEN excluded.resolve_status != 'pending' THEN excluded.resolve_status
                ELSE products.resolve_status END,
              resolve_error=CASE WHEN products.resolve_status IN ('ok','manual','store') THEN products.resolve_error ELSE excluded.resolve_error END,
              resolved_at=COALESCE(products.resolved_at, excluded.resolved_at),
              fetched_at=excluded.fetched_at,
              raw_json=excluded.raw_json,
              last_seen_date=excluded.last_seen_date
            """,
            p,
        )
        row = conn.execute(
            "SELECT id, registrable_domain, resolve_status, first_seen_date "
            "FROM products WHERE ph_key=?", (p["ph_key"],)
        ).fetchone()
        if row and row["registrable_domain"] and row["resolve_status"] in ("ok", "manual"):
            ensure_site(row["registrable_domain"], row["first_seen_date"], conn=conn)
        return row["id"] if row else 0


def set_product_resolution(ph_key: str, real_url: str, status: str, error: str = None,
                           method: str = "") -> dict:
    """写入解析结果。status: ok/manual/failed/store/no_website；method: ph_redirect/google/duckduckgo/manual。"""
    kind = domain_utils.classify_final_url(real_url) if real_url else "blank"
    if status == "ok" and kind != "site":
        status = "store" if kind == "store" else "failed"
    host = domain_utils.host_of(real_url) if real_url and status in ("ok", "manual", "store") else ""
    registrable = domain_utils.registrable_domain(host) if host else ""
    stored_url = real_url if status in ("ok", "manual", "store") else None
    with connect() as conn:
        conn.execute(
            """
            UPDATE products SET
              real_url=?, domain=?, registrable_domain=?,
              resolve_status=?, resolve_method=CASE WHEN ? != '' THEN ? ELSE resolve_method END,
              resolve_error=?,
              resolve_attempts=resolve_attempts + 1,
              resolved_at=CASE WHEN ? IN ('ok','manual','store') THEN ? ELSE resolved_at END
            WHERE ph_key=?
            """,
            (
                stored_url,
                host or None,
                registrable or None,
                status,
                method, method,
                error,
                status,
                now_iso(),
                ph_key,
            ),
        )
        row = conn.execute(
            "SELECT id, registrable_domain, first_seen_date FROM products WHERE ph_key=?",
            (ph_key,),
        ).fetchone()
        if row and registrable and status in ("ok", "manual"):
            ensure_site(registrable, row["first_seen_date"], conn=conn)
    return _row_to_dict(row)


def ensure_site(domain: str, first_seen: str = None, conn=None) -> int:
    domain = (domain or "").strip().lower()
    if not domain:
        return 0
    ts = now_iso()
    first_seen = first_seen or today_utc()
    own = conn is None
    conn = conn or connect()
    try:
        conn.execute(
            "INSERT OR IGNORE INTO sites(domain, status, first_seen_at, created_at, updated_at) "
            "VALUES(?, 'todo', ?, ?, ?)",
            (domain, first_seen, ts, ts),
        )
        conn.execute(
            "INSERT OR IGNORE INTO domain_meta(domain, rdap_status, updated_at) "
            "VALUES(?, 'pending', ?)",
            (domain, ts),
        )
        row = conn.execute("SELECT id FROM sites WHERE domain=?", (domain,)).fetchone()
        return row["id"] if row else 0
    finally:
        if own:
            conn.commit()
            conn.close()


def set_site_status(domain: str, status: str) -> dict:
    """只改站点状态，不动已有的 AITDK 数据。"""
    if status not in ("todo", "candidate", "watch", "rejected"):
        raise ValueError("无效状态")
    domain = (domain or "").strip().lower()
    if not domain:
        raise ValueError("domain 不能为空")
    ts = now_iso()
    with connect() as conn:
        ensure_site(domain, conn=conn)
        row = conn.execute("SELECT id FROM sites WHERE domain=?", (domain,)).fetchone()
        if not row:
            raise ValueError("站点不存在")
        conn.execute(
            "UPDATE sites SET status=?, updated_at=? WHERE id=?",
            (status, ts, row["id"]),
        )
    return get_site_detail(domain)


def delete_site(domain: str) -> bool:
    """删除候选站点及其关键词/快照；不影响 Product Hunt 产品本身。"""
    raw = (domain or "").strip().lower()
    if not raw:
        raise ValueError("domain 不能为空")
    domain = domain_utils.registrable_domain(raw) or raw
    with connect() as conn:
        row = conn.execute("SELECT id FROM sites WHERE domain=?", (domain,)).fetchone()
        if not row:
            return False
        site_id = row["id"]
        conn.execute("DELETE FROM keywords WHERE site_id=?", (site_id,))
        conn.execute("DELETE FROM snapshots WHERE site_id=?", (site_id,))
        conn.execute("DELETE FROM sites WHERE id=?", (site_id,))
    return True


def get_product(ph_key: str = None, product_id: int = None) -> dict:
    with connect() as conn:
        if ph_key:
            row = conn.execute("SELECT * FROM products WHERE ph_key=?", (ph_key,)).fetchone()
        else:
            row = conn.execute("SELECT * FROM products WHERE id=?", (product_id,)).fetchone()
    if not row:
        return None
    d = _row_to_dict(row)
    d["topics"] = _loads(d.get("topics_json"), [])
    d["raw"] = _loads(d.get("raw_json"), {})
    return d


def list_days() -> list:
    with connect() as conn:
        rows = conn.execute(
            """
            SELECT launch_date AS day, COUNT(*) AS total,
                   SUM(CASE WHEN resolve_status='ok' THEN 1 ELSE 0 END) AS resolved
            FROM products GROUP BY launch_date ORDER BY launch_date DESC
            """
        ).fetchall()
    return [dict(r) for r in rows]


def has_day(day: str) -> bool:
    if not day:
        return False
    with connect() as conn:
        return conn.execute(
            "SELECT 1 FROM products WHERE launch_date=? LIMIT 1", (day,)
        ).fetchone() is not None


def history_products() -> list:
    """所有日期的轻量产品行，用于历史页按天汇总。"""
    with connect() as conn:
        rows = conn.execute(
            "SELECT launch_date, registrable_domain, resolve_status, votes_count, "
            "name, topics_json FROM products "
            "ORDER BY launch_date DESC, votes_count DESC, id DESC"
        ).fetchall()
    out = []
    for row in rows:
        d = dict(row)
        d["topics"] = _loads(d.pop("topics_json", None), [])
        out.append(d)
    return out


def keyword_counts_by_domain() -> dict:
    with connect() as conn:
        rows = conn.execute(
            "SELECT s.domain AS domain, COUNT(k.id) AS cnt "
            "FROM keywords k JOIN sites s ON s.id=k.site_id GROUP BY s.domain"
        ).fetchall()
    return {r["domain"]: r["cnt"] for r in rows}


def _join_product_row(row) -> dict:
    d = _row_to_dict(row)
    d["topics"] = _loads(d.get("topics_json"), [])
    site = None
    if d.get("site_id"):
        site = {
            "id": d.get("site_id"),
            "domain": d.get("site_domain"),
            "monthly_visits": d.get("monthly_visits"),
            "search_share": d.get("search_share"),
            "direct_share": d.get("direct_share"),
            "social_share": d.get("social_share"),
            "referral_share": d.get("referral_share"),
            "paid_share": d.get("paid_share"),
            "notes": d.get("notes"),
            "tags": d.get("tags"),
            "status": d.get("site_status"),
            "aitdk_updated_at": d.get("aitdk_updated_at"),
        }
    d["site"] = site
    d["meta"] = {
        "registration_date": d.get("registration_date"),
        "manual_registration_date": d.get("manual_registration_date"),
        "rdap_status": d.get("rdap_status"),
        "registrar": d.get("registrar"),
    } if d.get("rdap_status") or d.get("registration_date") else None
    for key in list(d):
        if key.startswith("site_") or key in {
            "monthly_visits", "search_share", "direct_share", "social_share",
            "referral_share", "paid_share", "notes", "tags", "aitdk_updated_at",
            "registration_date", "manual_registration_date", "rdap_status", "registrar",
        }:
            if key != "site":
                d.pop(key, None)
    d.pop("raw_json", None)
    return d


def list_products(day: str = None) -> list:
    where = "WHERE p.launch_date=?" if day else ""
    params = (day,) if day else ()
    with connect() as conn:
        rows = conn.execute(
            f"""
            SELECT p.*, s.id AS site_id, s.domain AS site_domain,
                   s.monthly_visits, s.search_share, s.direct_share,
                   s.social_share, s.referral_share, s.paid_share,
                   s.notes, s.tags, s.status AS site_status, s.aitdk_updated_at,
                   d.registration_date, d.manual_registration_date,
                   d.rdap_status, d.registrar
            FROM products p
            LEFT JOIN sites s ON s.domain = p.registrable_domain
            LEFT JOIN domain_meta d ON d.domain = p.registrable_domain
            {where}
            ORDER BY p.votes_count DESC, p.id DESC
            """,
            params,
        ).fetchall()
    return [_join_product_row(r) for r in rows]


def list_candidates() -> list:
    """按域名去重；每个域名取最新/最高票产品；包含手动添加但没有产品的站点。"""
    with connect() as conn:
        rows = conn.execute(
            """
            WITH ranked AS (
              SELECT p.*, ROW_NUMBER() OVER (
                PARTITION BY p.registrable_domain
                ORDER BY p.launch_date DESC, p.votes_count DESC, p.id DESC
              ) AS rn
              FROM products p
              WHERE p.registrable_domain IS NOT NULL AND p.registrable_domain != ''
            )
            SELECT s.*, r.ph_key, r.name AS product_name, r.tagline,
                   r.ph_url, r.real_url, r.votes_count, r.comments_count,
                   r.topics_json, r.launch_date, r.resolve_status,
                   r.resolve_method, r.resolve_error,
                   d.registration_date, d.manual_registration_date,
                   d.rdap_status, d.registrar
            FROM sites s
            LEFT JOIN ranked r ON r.registrable_domain = s.domain AND r.rn = 1
            LEFT JOIN domain_meta d ON d.domain = s.domain
            ORDER BY (r.votes_count IS NULL), r.votes_count DESC, s.updated_at DESC
            """
        ).fetchall()
    out = []
    for row in rows:
        d = _row_to_dict(row)
        d["topics"] = _loads(d.get("topics_json"), [])
        d.pop("topics_json", None)
        d["registration_date"] = d.get("manual_registration_date") or d.get("registration_date")
        out.append(d)
    return out


def get_site_detail(domain: str) -> dict:
    with connect() as conn:
        site = conn.execute("SELECT * FROM sites WHERE domain=?", (domain,)).fetchone()
        if not site:
            return None
        meta = conn.execute("SELECT * FROM domain_meta WHERE domain=?", (domain,)).fetchone()
        keywords = conn.execute(
            "SELECT keyword, volume, traffic, traffic_share, position, cpc, updated_at "
            "FROM keywords WHERE site_id=? ORDER BY COALESCE(traffic,0) DESC, keyword",
            (site["id"],),
        ).fetchall()
        snapshots = conn.execute(
            "SELECT captured_on, monthly_visits, search_share, direct_share, "
            "social_share, referral_share, paid_share, keywords_json, note "
            "FROM snapshots WHERE site_id=? ORDER BY captured_on ASC",
            (site["id"],),
        ).fetchall()
        product = conn.execute(
            "SELECT * FROM products WHERE registrable_domain=? "
            "ORDER BY launch_date DESC, votes_count DESC LIMIT 1",
            (domain,),
        ).fetchone()
    return {
        "site": _row_to_dict(site),
        "meta": _row_to_dict(meta),
        "keywords": [dict(r) for r in keywords],
        "snapshots": [dict(r) for r in snapshots],
        "product": _join_product_row(product) if product else None,
    }


# ---------------------------------------------------------------- 手动站点数据

def _clean_float(value):
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _clean_int(value):
    if value is None or value == "":
        return None
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


def replace_keywords(conn, site_id: int, keywords: list) -> None:
    ts = now_iso()
    conn.execute("DELETE FROM keywords WHERE site_id=?", (site_id,))
    for item in keywords or []:
        keyword = (item.get("keyword") or "").strip()
        norm = domain_utils.normalize_keyword(keyword)
        if not norm:
            continue
        conn.execute(
            "INSERT INTO keywords(site_id, keyword, keyword_norm, volume, traffic, "
            "traffic_share, position, cpc, created_at, updated_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?) "
            "ON CONFLICT(site_id, keyword_norm) DO UPDATE SET "
            "keyword=excluded.keyword, volume=excluded.volume, traffic=excluded.traffic, "
            "traffic_share=excluded.traffic_share, position=excluded.position, "
            "cpc=excluded.cpc, updated_at=excluded.updated_at",
            (
                site_id, keyword, norm,
                _clean_int(item.get("volume")),
                _clean_int(item.get("traffic")),
                _clean_float(item.get("traffic_share")),
                _clean_float(item.get("position")),
                _clean_float(item.get("cpc")),
                ts, ts,
            ),
        )


def upsert_site(domain: str, payload: dict) -> dict:
    raw = (domain or "").strip().lower()
    if not raw:
        raise ValueError("domain 不能为空")
    if "://" in raw or "/" in raw:
        host = domain_utils.host_of(raw)
        domain = domain_utils.registrable_domain(host) or host
    else:
        domain = domain_utils.registrable_domain(raw) or raw
    if not domain or "." not in domain:
        raise ValueError("域名格式不正确")
    ts = now_iso()
    with connect() as conn:
        ensure_site(domain, conn=conn)
        site = conn.execute("SELECT * FROM sites WHERE domain=?", (domain,)).fetchone()
        site_id = site["id"]
        status = payload.get("status") or site["status"] or "todo"
        if status not in ("todo", "candidate", "watch", "rejected"):
            status = "todo"
        metrics = {
            "monthly_visits": _clean_int(payload.get("monthly_visits")),
            "search_share": _clean_float(payload.get("search_share")),
            "direct_share": _clean_float(payload.get("direct_share")),
            "social_share": _clean_float(payload.get("social_share")),
            "referral_share": _clean_float(payload.get("referral_share")),
            "paid_share": _clean_float(payload.get("paid_share")),
        }
        for key in ("search_share", "direct_share", "social_share",
                    "referral_share", "paid_share"):
            if metrics[key] is not None and not (0 <= metrics[key] <= 100):
                raise ValueError(f"{key} 需要在 0-100 之间")
        if metrics["monthly_visits"] is not None and metrics["monthly_visits"] < 0:
            raise ValueError("monthly_visits 不能为负")
        conn.execute(
            """
            UPDATE sites SET
              monthly_visits=?, search_share=?, direct_share=?, social_share=?,
              referral_share=?, paid_share=?, notes=?, tags=?, status=?,
              aitdk_updated_at=?, updated_at=?
            WHERE id=?
            """,
            (
                metrics["monthly_visits"], metrics["search_share"],
                metrics["direct_share"], metrics["social_share"],
                metrics["referral_share"], metrics["paid_share"],
                (payload.get("notes") or "").strip(),
                (payload.get("tags") or "").strip(),
                status, ts, ts, site_id,
            ),
        )
        reg = (payload.get("registration_date") or "").strip()
        if reg:
            conn.execute(
                "UPDATE domain_meta SET manual_registration_date=?, rdap_status='manual', "
                "updated_at=? WHERE domain=?",
                (reg[:10], ts, domain),
            )
        else:
            conn.execute(
                "UPDATE domain_meta SET manual_registration_date=NULL, "
                "rdap_status=CASE WHEN rdap_status='manual' THEN 'pending' ELSE rdap_status END, "
                "updated_at=? WHERE domain=?",
                (ts, domain),
            )
        keywords = payload.get("keywords") or []
        if isinstance(keywords, str):
            import scoring
            keywords = scoring.parse_keywords(keywords)
        replace_keywords(conn, site_id, keywords)
        keywords_json = json.dumps(
            [{"keyword": k.get("keyword"), "volume": k.get("volume"), "traffic": k.get("traffic")}
             for k in keywords],
            ensure_ascii=False,
        )
        conn.execute(
            """
            INSERT INTO snapshots(site_id, captured_on, monthly_visits, search_share,
              direct_share, social_share, referral_share, paid_share, keywords_json,
              note, created_at)
            VALUES(?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(site_id, captured_on) DO UPDATE SET
              monthly_visits=excluded.monthly_visits,
              search_share=excluded.search_share,
              direct_share=excluded.direct_share,
              social_share=excluded.social_share,
              referral_share=excluded.referral_share,
              paid_share=excluded.paid_share,
              keywords_json=excluded.keywords_json,
              note=excluded.note
            """,
            (
                site_id, today_utc(), metrics["monthly_visits"],
                metrics["search_share"], metrics["direct_share"],
                metrics["social_share"], metrics["referral_share"],
                metrics["paid_share"], keywords_json,
                (payload.get("snapshot_note") or "").strip(), ts,
            ),
        )
    return get_site_detail(domain)


# ---------------------------------------------------------------- 关键词聚合

def keyword_aggregation(scope: str = "candidates") -> list:
    where = ""
    if scope != "all":
        where = "WHERE s.status IN ('candidate','watch')"
    with connect() as conn:
        rows = conn.execute(
            f"""
            SELECT k.keyword_norm,
                   MIN(k.keyword) AS keyword,
                   COUNT(DISTINCT k.site_id) AS site_count,
                   SUM(COALESCE(k.volume,0)) AS total_volume,
                   SUM(COALESCE(k.traffic,0)) AS total_traffic,
                   AVG(k.position) AS avg_position,
                   GROUP_CONCAT(DISTINCT s.domain) AS domains
            FROM keywords k
            JOIN sites s ON s.id = k.site_id
            {where}
            GROUP BY k.keyword_norm
            ORDER BY site_count DESC, total_traffic DESC, keyword
            """
        ).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["domains"] = [x for x in (d.get("domains") or "").split(",") if x]
        out.append(d)
    return out


# ---------------------------------------------------------------- 任务

def create_job(kind: str, trigger: str, date_key: str, params: dict = None,
               log_path: str = None) -> int | None:
    ts = now_iso()
    try:
        with connect() as conn:
            cur = conn.execute(
                "INSERT INTO job_runs(kind, status, trigger, date_key, params_json, "
                "log_path, created_at) VALUES(?, 'queued', ?, ?, ?, ?, ?)",
                (kind, trigger, date_key, json.dumps(params or {}, ensure_ascii=False),
                 log_path, ts),
            )
            return cur.lastrowid
    except sqlite3.IntegrityError:
        return None


def mark_job_running(job_id: int) -> None:
    with connect() as conn:
        conn.execute(
            "UPDATE job_runs SET status='running', started_at=?, pid=? WHERE id=?",
            (now_iso(), None, job_id),
        )


def finish_job(job_id: int, status: str, stats: dict = None, error: str = None) -> None:
    with connect() as conn:
        conn.execute(
            "UPDATE job_runs SET status=?, stats_json=?, error=?, finished_at=? WHERE id=?",
            (status, json.dumps(stats or {}, ensure_ascii=False), error, now_iso(), job_id),
        )


def get_job(job_id: int = None) -> dict:
    with connect() as conn:
        if job_id:
            row = conn.execute("SELECT * FROM job_runs WHERE id=?", (job_id,)).fetchone()
        else:
            row = conn.execute("SELECT * FROM job_runs ORDER BY id DESC LIMIT 1").fetchone()
    if not row:
        return None
    d = _row_to_dict(row)
    d["params"] = _loads(d.get("params_json"), {})
    d["stats"] = _loads(d.get("stats_json"), {})
    return d


def list_jobs(limit: int = 20) -> list:
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM job_runs ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
    out = []
    for r in rows:
        d = _row_to_dict(r)
        d["stats"] = _loads(d.get("stats_json"), {})
        out.append(d)
    return out


def has_active_job(kind: str = None) -> bool:
    sql = "SELECT 1 FROM job_runs WHERE status IN ('queued','running')"
    params = ()
    if kind:
        sql += " AND kind=?"
        params = (kind,)
    with connect() as conn:
        return conn.execute(sql + " LIMIT 1", params).fetchone() is not None


def reap_stale(max_age_minutes: int = 180) -> int:
    cutoff = (datetime.now(timezone.utc) - timedelta(minutes=max_age_minutes)).isoformat()
    with connect() as conn:
        cur = conn.execute(
            "UPDATE job_runs SET status='failed', error='stale job reaped', finished_at=? "
            "WHERE status IN ('queued','running') AND created_at < ?",
            (now_iso(), cutoff),
        )
        return cur.rowcount


# ---------------------------------------------------------------- 历史导入

def import_history() -> int:
    if get_setting("legacy_migrated") == "1":
        return 0
    files = sorted(
        [p for p in config.DATA_DIR.glob("ph_*.json") if not p.name.endswith(".meta.json")]
    )
    count = 0
    for path in files:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        day = data.get("date") or path.stem.replace("ph_", "")
        posts = data.get("posts")
        if not isinstance(posts, list):
            continue
        fetched_at = now_iso()
        for post in posts:
            if not isinstance(post, dict) or not (post.get("url") or "").strip():
                continue
            p = normalize_product(post, day[:10], fetched_at)
            p["_featured"] = True
            p["is_featured"] = 1
            upsert_product(p)
            count += 1
    set_setting("legacy_migrated", "1")
    return count


# ---------------------------------------------------------------- 汇总

def stats() -> dict:
    with connect() as conn:
        products = conn.execute("SELECT COUNT(*) c FROM products").fetchone()["c"]
        resolved = conn.execute(
            "SELECT COUNT(*) c FROM products WHERE resolve_status IN ('ok','manual')"
        ).fetchone()["c"]
        pending = conn.execute(
            "SELECT COUNT(*) c FROM products WHERE resolve_status='pending'"
        ).fetchone()["c"]
        sites = conn.execute("SELECT COUNT(*) c FROM sites").fetchone()["c"]
        entered = conn.execute(
            "SELECT COUNT(*) c FROM sites WHERE monthly_visits IS NOT NULL"
        ).fetchone()["c"]
        keywords = conn.execute("SELECT COUNT(*) c FROM keywords").fetchone()["c"]
    return {
        "products": products, "resolved": resolved, "pending": pending,
        "sites": sites, "entered": entered, "keywords": keywords,
    }


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="PH dashboard DB tools")
    parser.add_argument("--init", action="store_true", help="create schema")
    parser.add_argument("--import-history", action="store_true", help="import legacy JSON")
    parser.add_argument("--stats", action="store_true", help="print stats")
    args = parser.parse_args()
    config.ensure_dirs()
    init_db()
    if args.import_history:
        print("imported:", import_history())
    if args.stats or not (args.import_history):
        print(json.dumps(stats(), ensure_ascii=False, indent=2))
