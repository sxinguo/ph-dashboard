# -*- coding: utf-8 -*-
"""把本机新增/更新的数据增量同步到 Supabase。

- products: 本地优先（线上 manual 修正过的产品会跳过）
- sites: 只有本地 updated_at 更新/远端不存在时才写；已有站点只更新指标，
  不覆盖线上 notes/status/tags
- domain_meta: 只补远端不存在的域名
- keywords/snapshots: 跟随被同步的站点；关键词先 upsert，再删除本地已不存在的旧词
"""
import json
import sys
import urllib.parse
import urllib.request
from datetime import datetime, timezone

import config
import db
from migrate_to_supabase import _env, _json, _rest_upsert


def _remote_rows(base, key, path):
    req = urllib.request.Request(
        f"{base}/rest/v1/{path}",
        headers={"apikey": key, "Authorization": f"Bearer {key}"},
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def _parse_ts(value):
    if not value:
        return None
    text = str(value).strip().replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def _local_is_newer(local_value, remote_value):
    """本地时间戳是否严格晚于远端；解析失败时按字符串比较。"""
    local = _parse_ts(local_value)
    remote = _parse_ts(remote_value)
    if local and remote:
        return local > remote
    return (local_value or "") > (remote_value or "")


def _product_rows(conn):
    rows = []
    for r in conn.execute("SELECT * FROM products"):
        r = dict(r)
        rows.append({
            "ph_key": r["ph_key"], "name": r.get("name") or "",
            "tagline": r.get("tagline") or "", "ph_url": r.get("ph_url") or "",
            "website_url": r.get("website_url") or "", "real_url": r.get("real_url"),
            "domain": r.get("domain"), "registrable_domain": r.get("registrable_domain"),
            "votes_count": r.get("votes_count") or 0,
            "comments_count": r.get("comments_count") or 0,
            "topics_json": _json(r.get("topics_json"), []),
            "launch_date": r.get("launch_date") or "",
            "first_seen_date": r.get("first_seen_date") or "",
            "last_seen_date": r.get("last_seen_date") or "",
            "ph_created_at": r.get("ph_created_at"),
            "ph_featured_at": r.get("ph_featured_at"),
            "is_featured": r.get("is_featured") or 0,
            "resolve_status": r.get("resolve_status") or "pending",
            "resolve_method": r.get("resolve_method") or "",
            "resolve_error": r.get("resolve_error"),
            "resolve_attempts": r.get("resolve_attempts") or 0,
            "resolved_at": r.get("resolved_at"),
            "fetched_at": r.get("fetched_at") or "",
            "raw_json": _json(r.get("raw_json"), None),
        })
    return rows


def _sync_keywords(base, key, domain, keywords):
    """先写入本地关键词，再删除本地已不存在的旧词。"""
    if not keywords:
        return
    _rest_upsert(base, key, "keywords", keywords, "domain,keyword_norm")
    local_norms = {k["keyword_norm"] for k in keywords}
    try:
        remote = _remote_rows(
            base, key,
            f"keywords?select=id,keyword_norm&domain=eq.{urllib.parse.quote(domain)}",
        )
    except Exception:
        return
    stale = [str(r["id"]) for r in remote if r.get("keyword_norm") not in local_norms]
    if not stale:
        return
    req = urllib.request.Request(
        f"{base}/rest/v1/keywords?id=in.({','.join(stale)})",
        headers={"apikey": key, "Authorization": f"Bearer {key}"},
        method="DELETE",
    )
    try:
        urllib.request.urlopen(req, timeout=30).read()
    except Exception:
        pass


def _site_sync(conn, base, key, domain):
    r = conn.execute("SELECT * FROM sites WHERE domain=?", (domain,)).fetchone()
    if not r:
        return False
    r = dict(r)
    row = {
        "domain": domain,
        "monthly_visits": r.get("monthly_visits"),
        "search_share": r.get("search_share"),
        "direct_share": r.get("direct_share"),
        "social_share": r.get("social_share"),
        "referral_share": r.get("referral_share"),
        "paid_share": r.get("paid_share"),
        "notes": r.get("notes") or "",
        "tags": r.get("tags") or "",
        "status": r.get("status") or "todo",
        "aitdk_updated_at": r.get("aitdk_updated_at"),
        # first_seen_at/created_at 是 NOT NULL 且无默认值
        "first_seen_at": r.get("first_seen_at") or "",
        "created_at": r.get("created_at") or "",
        "updated_at": r.get("updated_at") or "",
    }
    _rest_upsert(base, key, "sites", [row], "domain")

    meta = conn.execute("SELECT * FROM domain_meta WHERE domain=?", (domain,)).fetchone()
    if meta:
        m = dict(meta)
        _rest_upsert(base, key, "domain_meta", [{
            "domain": domain,
            "registration_date": m.get("registration_date"),
            "registrar": m.get("registrar"),
            "rdap_status": m.get("rdap_status") or "pending",
            "rdap_error": m.get("rdap_error"),
            "rdap_raw_json": _json(m.get("rdap_raw_json"), None),
            "fetched_at": m.get("fetched_at"),
            "manual_registration_date": m.get("manual_registration_date"),
            "updated_at": m.get("updated_at") or "",
        }], "domain")

    site_id = r["id"]
    keywords = []
    for k in conn.execute("SELECT * FROM keywords WHERE site_id=?", (site_id,)):
        k = dict(k)
        keywords.append({
            "domain": domain, "keyword": k.get("keyword") or "",
            "keyword_norm": k.get("keyword_norm") or "",
            "volume": k.get("volume"), "traffic": k.get("traffic"),
            "traffic_share": k.get("traffic_share"),
            "rank_position": k.get("position"), "cpc": k.get("cpc"),
            "created_at": k.get("created_at") or "",
            "updated_at": k.get("updated_at") or "",
        })
    _sync_keywords(base, key, domain, keywords)

    snapshots = []
    for s in conn.execute("SELECT * FROM snapshots WHERE site_id=?", (site_id,)):
        s = dict(s)
        snapshots.append({
            "domain": domain, "captured_on": s.get("captured_on") or "",
            "monthly_visits": s.get("monthly_visits"),
            "search_share": s.get("search_share"),
            "direct_share": s.get("direct_share"),
            "social_share": s.get("social_share"),
            "referral_share": s.get("referral_share"),
            "paid_share": s.get("paid_share"),
            "keywords_json": _json(s.get("keywords_json"), []),
            "note": s.get("note") or "", "created_at": s.get("created_at") or "",
        })
    if snapshots:
        _rest_upsert(base, key, "snapshots", snapshots, "domain,captured_on")
    return True


def _config():
    base = _env("SUPABASE_URL").rstrip("/")
    key = _env("SUPABASE_SERVICE_ROLE_KEY")
    return base, key


def sync_domain(domain: str) -> dict:
    """把单个站点（traffic/bsk 后）同步到 Supabase。"""
    base, key = _config()
    if not base or not key:
        return {"ok": False, "error": "Supabase 未配置"}
    conn = db.connect()
    remote = {r["domain"]: r for r in _remote_rows(base, key, "sites?select=domain,updated_at")}
    local = conn.execute("SELECT * FROM sites WHERE domain=?", (domain,)).fetchone()
    if not local:
        conn.close()
        return {"ok": True, "synced": 0}
    local = dict(local)
    r = remote.get(domain)
    if r and not _local_is_newer(local.get("updated_at"), r.get("updated_at")):
        conn.close()
        return {"ok": True, "synced": 0, "skipped": "remote newer"}
    _site_sync(conn, base, key, domain)
    conn.close()
    return {"ok": True, "synced": 1}


def sync_meta(domain: str) -> dict:
    """同步单个域名的注册日期/RDAP 信息。"""
    base, key = _config()
    if not base or not key:
        return {"ok": False, "error": "Supabase 未配置"}
    conn = db.connect()
    m = conn.execute("SELECT * FROM domain_meta WHERE domain=?", (domain,)).fetchone()
    conn.close()
    if not m:
        return {"ok": True, "synced": 0}
    m = dict(m)
    _rest_upsert(base, key, "domain_meta", [{
        "domain": domain,
        "registration_date": m.get("registration_date"),
        "registrar": m.get("registrar"),
        "rdap_status": m.get("rdap_status") or "pending",
        "rdap_error": m.get("rdap_error"),
        "rdap_raw_json": _json(m.get("rdap_raw_json"), None),
        "fetched_at": m.get("fetched_at"),
        "manual_registration_date": m.get("manual_registration_date"),
        "updated_at": m.get("updated_at") or "",
    }], "domain")
    return {"ok": True, "synced": 1}


def sync_product(ph_key: str) -> dict:
    """同步单个产品（本地修正真实网址后）。"""
    base, key = _config()
    if not base or not key:
        return {"ok": False, "error": "Supabase 未配置"}
    conn = db.connect()
    rows = [p for p in _product_rows(conn) if p["ph_key"] == ph_key]
    conn.close()
    if not rows:
        return {"ok": True, "synced": 0}
    _rest_upsert(base, key, "products", rows, "ph_key")
    return {"ok": True, "synced": 1}


def sync_settings() -> dict:
    """把本机 config.json 推到 Supabase（线上只读展示用）。"""
    base, key = _config()
    if not base or not key:
        return {"ok": False, "error": "Supabase 未配置"}
    cfg = config.load_config()
    row = {
        "key": "config",
        "value": json.dumps(cfg, ensure_ascii=False),
        "updated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
    }
    _rest_upsert(base, key, "settings", [row], "key")
    return {"ok": True, "synced": 1}


def delete_remote_domain(domain: str) -> dict:
    """本机删除站点后，同步删除 Supabase 对应记录。"""
    base, key = _config()
    if not base or not key:
        return {"ok": False, "error": "Supabase 未配置"}
    domain = (domain or "").strip().lower()
    if not domain:
        return {"ok": False, "error": "domain 为空"}
    for table in ("sites", "domain_meta"):
        req = urllib.request.Request(
            f"{base}/rest/v1/{table}?domain=eq.{urllib.parse.quote(domain)}",
            headers={"apikey": key, "Authorization": f"Bearer {key}"},
            method="DELETE",
        )
        try:
            urllib.request.urlopen(req, timeout=30).read()
        except Exception:
            pass
    return {"ok": True, "domain": domain}


def sync_all() -> dict:
    base, key = _config()
    if not base or not key:
        return {"ok": False, "error": "Supabase 未配置"}
    conn = db.connect()
    remote_sites = {r["domain"]: r for r in _remote_rows(base, key, "sites?select=domain,updated_at")}
    remote_meta = {
        r["domain"]: r for r in _remote_rows(
            base, key,
            "domain_meta?select=domain,updated_at,manual_registration_date,registration_date",
        )
    }
    manual_products = {
        r["ph_key"] for r in _remote_rows(
            base, key, "products?select=ph_key,resolve_status&resolve_status=eq.manual")
    }

    counts = {"products": 0, "sites": 0, "domain_meta": 0, "settings": 0,
              "skipped_products": 0}

    products = [p for p in _product_rows(conn) if p["ph_key"] not in manual_products]
    counts["skipped_products"] = len(manual_products)
    if products:
        counts["products"] = _rest_upsert(base, key, "products", products, "ph_key")

    synced = 0
    for s in [dict(r) for r in conn.execute("SELECT * FROM sites")]:
        domain = s["domain"]
        remote = remote_sites.get(domain)
        if remote and not _local_is_newer(s.get("updated_at"), remote.get("updated_at")):
            continue
        _site_sync(conn, base, key, domain)
        synced += 1
    counts["sites"] = synced

    meta_rows = []
    for m in [dict(r) for r in conn.execute("SELECT * FROM domain_meta")]:
        domain = m["domain"]
        remote = remote_meta.get(domain)
        if remote and not _local_is_newer(m.get("updated_at"), remote.get("updated_at")):
            continue
        meta_rows.append({
            "domain": domain,
            "registration_date": m.get("registration_date"),
            "registrar": m.get("registrar"),
            "rdap_status": m.get("rdap_status") or "pending",
            "rdap_error": m.get("rdap_error"),
            "rdap_raw_json": _json(m.get("rdap_raw_json"), None),
            "fetched_at": m.get("fetched_at"),
            "manual_registration_date": m.get("manual_registration_date"),
            "updated_at": m.get("updated_at") or "",
        })
    if meta_rows:
        counts["domain_meta"] = _rest_upsert(base, key, "domain_meta", meta_rows, "domain")

    try:
        counts["settings"] = sync_settings().get("synced", 0)
    except Exception as exc:
        counts["settings_error"] = f"{type(exc).__name__}: {exc}"

    conn.close()
    return {"ok": True, **counts}


if __name__ == "__main__":
    result = sync_domain(sys.argv[1]) if len(sys.argv) > 1 else sync_all()
    print(json.dumps(result, ensure_ascii=False, indent=1))
    if not result.get("ok"):
        sys.exit(1)
