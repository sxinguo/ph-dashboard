# -*- coding: utf-8 -*-
"""把本机 SQLite 数据迁移到 Supabase。

前提：
1. 已在 Supabase SQL Editor 运行 supabase/schema.sql
2. .env 或环境变量里有：
   SUPABASE_URL=https://xxxx.supabase.co
   SUPABASE_SERVICE_ROLE_KEY=...
"""
import json
import sys
import urllib.error
import urllib.request

import config
import db


def _env(name: str) -> str:
    config.load_env()
    return (config.get_secret(name) or "").strip()


def _rest_upsert(base: str, key: str, table: str, rows: list, conflict: str = None,
                 batch: int = 100) -> int:
    endpoint = f"{base}/rest/v1/{table}"
    if conflict:
        endpoint += f"?on_conflict={conflict}"
    headers = {
        "apikey": key,
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
        "Prefer": "resolution=merge-duplicates,return=minimal",
    }
    sent = 0
    for i in range(0, len(rows), batch):
        chunk = rows[i:i + batch]
        body = json.dumps(chunk, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(endpoint, data=body, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=90) as resp:
                if resp.status not in (200, 201, 204):
                    raise RuntimeError(f"{table}: HTTP {resp.status}")
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:800]
            raise RuntimeError(f"{table}: HTTP {exc.code} {detail}") from exc
        sent += len(chunk)
        print(f"  {table}: {sent}/{len(rows)}", flush=True)
    return sent


def _json(value, default):
    if value is None:
        return default
    if isinstance(value, (dict, list)):
        return value
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return default


def main():
    base = _env("SUPABASE_URL").rstrip("/")
    key = _env("SUPABASE_SERVICE_ROLE_KEY")
    if not base or not key:
        print(
            "缺少 SUPABASE_URL 或 SUPABASE_SERVICE_ROLE_KEY。\n"
            "请在 .env 里填写（service_role key 不要提交/分享）。",
            file=sys.stderr,
        )
        return 2

    conn = db.connect()
    conn.row_factory = db.sqlite3.Row
    counts = {}

    # sites 先迁移，keywords/snapshots 有 FK
    sites = [dict(r) for r in conn.execute("SELECT * FROM sites")]
    site_domain = {r["id"]: r["domain"] for r in sites}
    site_rows = [
        {
            "domain": s["domain"],
            "monthly_visits": s.get("monthly_visits"),
            "search_share": s.get("search_share"),
            "direct_share": s.get("direct_share"),
            "social_share": s.get("social_share"),
            "referral_share": s.get("referral_share"),
            "paid_share": s.get("paid_share"),
            "notes": s.get("notes") or "",
            "tags": s.get("tags") or "",
            "status": s.get("status") or "todo",
            "aitdk_updated_at": s.get("aitdk_updated_at"),
            "first_seen_at": s.get("first_seen_at") or "",
            "created_at": s.get("created_at") or "",
            "updated_at": s.get("updated_at") or "",
        }
        for s in sites
    ]
    counts["sites"] = _rest_upsert(base, key, "sites", site_rows, "domain")

    domain_meta = []
    for r in conn.execute("SELECT * FROM domain_meta"):
        r = dict(r)
        domain_meta.append({
            "domain": r["domain"],
            "registration_date": r.get("registration_date"),
            "registrar": r.get("registrar"),
            "rdap_status": r.get("rdap_status") or "pending",
            "rdap_error": r.get("rdap_error"),
            "rdap_raw_json": _json(r.get("rdap_raw_json"), None),
            "fetched_at": r.get("fetched_at"),
            "manual_registration_date": r.get("manual_registration_date"),
            "updated_at": r.get("updated_at") or "",
        })
    counts["domain_meta"] = _rest_upsert(base, key, "domain_meta", domain_meta, "domain")

    products = []
    for r in conn.execute("SELECT * FROM products"):
        r = dict(r)
        products.append({
            "ph_key": r["ph_key"],
            "name": r.get("name") or "",
            "tagline": r.get("tagline") or "",
            "ph_url": r.get("ph_url") or "",
            "website_url": r.get("website_url") or "",
            "real_url": r.get("real_url"),
            "domain": r.get("domain"),
            "registrable_domain": r.get("registrable_domain"),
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
    counts["products"] = _rest_upsert(base, key, "products", products, "ph_key")

    keywords = []
    for r in conn.execute("SELECT * FROM keywords"):
        r = dict(r)
        domain = site_domain.get(r.get("site_id"))
        if not domain:
            continue
        keywords.append({
            "domain": domain,
            "keyword": r.get("keyword") or "",
            "keyword_norm": r.get("keyword_norm") or "",
            "volume": r.get("volume"),
            "traffic": r.get("traffic"),
            "traffic_share": r.get("traffic_share"),
            "rank_position": r.get("position"),
            "cpc": r.get("cpc"),
            "created_at": r.get("created_at") or "",
            "updated_at": r.get("updated_at") or "",
        })
    counts["keywords"] = _rest_upsert(base, key, "keywords", keywords, "domain,keyword_norm")

    snapshots = []
    for r in conn.execute("SELECT * FROM snapshots"):
        r = dict(r)
        domain = site_domain.get(r.get("site_id"))
        if not domain:
            continue
        snapshots.append({
            "domain": domain,
            "captured_on": r.get("captured_on") or "",
            "monthly_visits": r.get("monthly_visits"),
            "search_share": r.get("search_share"),
            "direct_share": r.get("direct_share"),
            "social_share": r.get("social_share"),
            "referral_share": r.get("referral_share"),
            "paid_share": r.get("paid_share"),
            "keywords_json": _json(r.get("keywords_json"), []),
            "note": r.get("note") or "",
            "created_at": r.get("created_at") or "",
        })
    counts["snapshots"] = _rest_upsert(base, key, "snapshots", snapshots, "domain,captured_on")

    settings = []
    for r in conn.execute("SELECT * FROM settings"):
        r = dict(r)
        if r.get("key") == "config":
            continue
        settings.append({"key": r["key"], "value": r["value"], "updated_at": r["updated_at"]})
    counts["settings"] = _rest_upsert(base, key, "settings", settings, "key")

    fetch_state = []
    for r in conn.execute("SELECT * FROM fetch_state"):
        r = dict(r)
        fetch_state.append({
            "day": r["day"],
            "cursor": r.get("cursor"),
            "pages": r.get("pages") or 0,
            "total": r.get("total"),
            "done": r.get("done") or 0,
            "updated_at": r.get("updated_at") or "",
        })
    counts["fetch_state"] = _rest_upsert(base, key, "fetch_state", fetch_state, "day")

    conn.close()
    print("\n迁移完成：")
    for k, v in counts.items():
        print(f"  {k}: {v}")
    print("\n下一步：确认 Supabase 表里能看到数据，然后接入 Vercel API。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
