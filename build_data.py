# -*- coding: utf-8 -*-
"""从 SQLite 生成 data.js（静态只读回退），并保留旧版 {date,total,posts} 结构。"""
import json
import sys
from datetime import datetime, timezone

import config
import db
import scoring

DATA_JS = config.BASE_DIR / "data.js"


def _legacy_post(p: dict) -> dict:
    topics = [{"name": t} for t in (p.get("topics") or [])]
    site = p.get("site") or {}
    return {
        "name": p.get("name") or "",
        "tagline": p.get("tagline") or "",
        "votesCount": p.get("votes_count") or 0,
        "commentsCount": p.get("comments_count") or 0,
        "website": p.get("website_url") or "",
        "url": p.get("ph_url") or "",
        "real_website": p.get("real_url") or "(未解析)",
        "createdAt": p.get("ph_created_at") or "",
        "featuredAt": p.get("ph_featured_at") or "",
        "topics": {"nodes": topics},
        # 新字段（旧分析代码会忽略）
        "domain": p.get("registrable_domain") or "",
        "score": p.get("score", 0),
        "passed": bool(p.get("passed")),
        "status": site.get("status") or "todo",
        "monthly_visits": site.get("monthly_visits"),
        "search_share": site.get("search_share"),
        "direct_share": site.get("direct_share"),
    }


def build_history(raw_products: list, candidates: list, kw_counts: dict) -> list:
    """按上线日期汇总所有历史抓取数据。"""
    by_day = {}
    for p in raw_products:
        day = (p.get("launch_date") or "")[:10]
        if not day:
            continue
        e = by_day.setdefault(day, {
            "day": day, "total": 0, "resolved": 0, "ok": 0, "manual": 0,
            "store": 0, "pending": 0, "failed": 0, "no_website": 0,
            "domains": set(), "products": [], "topics": {},
        })
        e["total"] += 1
        status = p.get("resolve_status") or "pending"
        if status in ("ok", "manual"):
            e["resolved"] += 1
        e[status] = e.get(status, 0) + 1
        dom = p.get("registrable_domain")
        if dom and status in ("ok", "manual"):
            e["domains"].add(dom)
        for topic in p.get("topics") or []:
            e["topics"][topic] = e["topics"].get(topic, 0) + 1
        e["products"].append(p)
    cand = {c["domain"]: c for c in candidates}
    out = []
    for day, e in by_day.items():
        domains = e.pop("domains")
        products = e.pop("products")
        topics = e.pop("topics")
        e["sites"] = len(domains)
        e["entered"] = sum(
            1 for d in domains if cand.get(d, {}).get("monthly_visits") is not None
        )
        e["passed"] = sum(1 for d in domains if cand.get(d, {}).get("passed"))
        e["candidates"] = sum(
            1 for d in domains if cand.get(d, {}).get("status") in ("candidate", "watch")
        )
        e["keywords"] = sum(kw_counts.get(d, 0) for d in domains)
        e["top_topics"] = [
            t for t, _ in sorted(topics.items(), key=lambda x: (-x[1], x[0]))[:3]
        ]
        top = max(products, key=lambda x: x.get("votes_count") or 0, default=None)
        e["top_product"] = (top or {}).get("name") or ""
        e["top_votes"] = (top or {}).get("votes_count") or 0
        out.append(e)
    out.sort(key=lambda x: x["day"], reverse=True)
    return out


def build_payload(day: str = None, include_details: bool = True) -> dict:
    db.init_db()
    db.import_history()
    settings = config.load_config()
    days = db.list_days()
    selected = (day or (days[0]["day"] if days else db.today_utc()))[:10]
    products = db.list_products(selected)
    products = [scoring.annotate_product(dict(p), settings) for p in products]
    candidates = db.list_candidates()
    candidates = [scoring.annotate_candidate(dict(c), settings) for c in candidates]
    if include_details:
        for c in candidates:
            detail = db.get_site_detail(c["domain"])
            if detail:
                c["keywords"] = detail.get("keywords") or []
                c["snapshots"] = detail.get("snapshots") or []
                c["keywords_text"] = scoring.keywords_to_text(c["keywords"])
    keywords = db.keyword_aggregation("candidates")
    keywords_all = db.keyword_aggregation("all")
    history = build_history(db.history_products(), candidates,
                            db.keyword_counts_by_domain())
    last_job = db.get_job()
    stats = db.stats()
    kpis = {
        "products": len(products),
        "resolved": sum(1 for p in products if p.get("resolve_status") in ("ok", "manual")),
        "pending": sum(1 for p in products if p.get("resolve_status") == "pending"),
        "candidates": sum(1 for c in candidates if c.get("passed")),
        "entered": sum(1 for c in candidates if c.get("monthly_visits") is not None),
        "todo": sum(1 for c in candidates if c.get("status") == "todo"),
        "avg_score": round(
            sum(c.get("score", 0) for c in candidates if c.get("complete")) /
            max(1, sum(1 for c in candidates if c.get("complete"))), 1
        ),
        "keyword_count": len(keywords),
        "sites": stats.get("sites", 0),
        "shortlisted": sum(1 for c in candidates if c.get("status") in ("candidate", "watch")),
        "history_days": len(history),
        "history_products": sum(h.get("total", 0) for h in history),
        "history_resolved": sum(h.get("resolved", 0) for h in history),
    }
    payload = {
        "schema": 2,
        "generated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "date": selected,
        "day": selected,
        "days": days,
        "total": len(products),
        "products": products,
        "posts": [_legacy_post(p) for p in products],
        "candidates": candidates,
        "keywords": keywords,
        "keywords_all": keywords_all,
        "history": history,
        "settings": settings,
        "last_job": last_job,
        "stats": stats,
        "kpis": kpis,
    }
    return payload


def write_legacy_json(day: str) -> None:
    """把解析后的 real_website 回写到 data/ph_<day>.json，供旧自动化读取。"""
    if not day:
        return
    products = db.list_products(day)
    payload = {
        "date": day,
        "total": len(products),
        "posts": [_legacy_post(p) for p in products],
    }
    path = config.DATA_DIR / f"ph_{day}.json"
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")


def write_data_js(payload: dict = None, day: str = None) -> dict:
    payload = payload or build_payload(day)
    text = "window.PH_DATA = " + json.dumps(payload, ensure_ascii=False) + ";\n"
    DATA_JS.write_text(text, encoding="utf-8")
    write_legacy_json(payload.get("day"))
    return payload


def build_and_write(day: str = None) -> dict:
    return write_data_js(build_payload(day), day)


def main():
    import argparse

    parser = argparse.ArgumentParser(description="从 SQLite 生成 data.js")
    parser.add_argument("day", nargs="?", help="日期 YYYY-MM-DD，默认最新")
    parser.add_argument("--from-db", action="store_true", help="兼容参数")
    args = parser.parse_args()
    try:
        payload = build_and_write(args.day)
    except Exception as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        sys.exit(1)
    print(f"已生成 {DATA_JS}（{len(payload['posts'])} 条，日期 {payload['day']}）")


if __name__ == "__main__":
    main()
