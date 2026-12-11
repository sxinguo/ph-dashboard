# -*- coding: utf-8 -*-
"""用 RDAP 查域名注册日期（免费、无需 API key）。"""
import json
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone

import config
import db


def _fetch(domain: str, timeout: int = 15) -> dict:
    url = f"https://rdap.org/domain/{domain}"
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (compatible; ph-dashboard/1.0)",
            "Accept": "application/rdap+json, application/json",
        },
    )
    opener = config.opener_with_proxy()
    last_error = ""
    for attempt in range(3):
        try:
            with opener.open(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
            reg = ""
            for event in data.get("events") or []:
                action = str(event.get("eventAction") or "").lower()
                if action in ("registration", "registered"):
                    reg = event.get("eventDate") or ""
                    break
            registrar = ""
            for entity in data.get("entities") or []:
                roles = entity.get("roles") or []
                if "registrar" in roles:
                    vcard = entity.get("vcardArray") or []
                    if len(vcard) > 1 and isinstance(vcard[1], list):
                        for item in vcard[1]:
                            if isinstance(item, list) and item and item[0] == "fn":
                                registrar = item[3] if len(item) > 3 else ""
                                break
                    break
            return {
                "status": "ok" if reg else "not_found",
                "registration_date": reg[:10] if reg else "",
                "registrar": registrar,
                "raw": data,
                "error": "" if reg else "RDAP 响应里没有 registration 事件",
            }
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                return {"status": "not_found", "registration_date": "", "registrar": "",
                        "raw": None, "error": "domain not found in RDAP"}
            last_error = f"HTTP {exc.code}"
            if exc.code == 429:
                time.sleep(2 + attempt * 3)
                continue
            break
        except Exception as exc:  # 网络/TLS/超时
            last_error = f"{type(exc).__name__}: {exc}"
            if attempt < 2:
                time.sleep(1 + attempt * 2)
                continue
            break
    return {"status": "error", "registration_date": "", "registrar": "",
            "raw": None, "error": last_error or "unknown error"}


def _cache_expired(status: str, fetched_at: str) -> bool:
    if not fetched_at:
        return True
    try:
        when = datetime.fromisoformat(fetched_at.replace("Z", "+00:00"))
    except ValueError:
        return True
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    days = {"ok": 90, "not_found": 7, "error": 1}.get(status, 0)
    return datetime.now(timezone.utc) - when >= timedelta(days=days)


def lookup_domain(domain: str) -> dict:
    result = _fetch(domain)
    ts = db.now_iso()
    raw = json.dumps(result["raw"], ensure_ascii=False) if result["raw"] else None
    with db.connect() as conn:
        conn.execute(
            "UPDATE domain_meta SET registration_date=?, registrar=?, rdap_status=?, "
            "rdap_error=?, rdap_raw_json=?, fetched_at=?, updated_at=? WHERE domain=?",
            (
                result["registration_date"] or None,
                result["registrar"] or None,
                result["status"],
                result["error"] or None,
                raw,
                ts,
                ts,
                domain,
            ),
        )
    return result


def lookup_pending(limit: int = 200, force: bool = False) -> dict:
    """处理 pending/error/not_found 且缓存过期的域名。"""
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT domain, rdap_status, fetched_at, manual_registration_date "
            "FROM domain_meta ORDER BY domain"
        ).fetchall()
    todo = []
    for row in rows:
        if row["manual_registration_date"]:
            continue
        status = row["rdap_status"] or "pending"
        if force or status == "pending" or _cache_expired(status, row["fetched_at"]):
            todo.append(row["domain"])
    todo = todo[: max(0, int(limit))]
    stats = {"total": len(todo), "ok": 0, "not_found": 0, "error": 0}
    if not todo:
        return stats
    workers = max(1, int(config.load_config().get("rdap_concurrency", 4)))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(_fetch, d): d for d in todo}
        for fut in as_completed(futures):
            domain = futures[fut]
            try:
                result = fut.result()
            except Exception as exc:
                result = {"status": "error", "registration_date": "", "registrar": "",
                          "raw": None, "error": f"{type(exc).__name__}: {exc}"}
            ts = db.now_iso()
            raw = json.dumps(result["raw"], ensure_ascii=False) if result["raw"] else None
            with db.connect() as conn:
                conn.execute(
                    "UPDATE domain_meta SET registration_date=?, registrar=?, rdap_status=?, "
                    "rdap_error=?, rdap_raw_json=?, fetched_at=?, updated_at=? WHERE domain=?",
                    (
                        result["registration_date"] or None,
                        result["registrar"] or None,
                        result["status"],
                        result["error"] or None,
                        raw,
                        ts,
                        ts,
                        domain,
                    ),
                )
            stats[result["status"]] = stats.get(result["status"], 0) + 1
    return stats


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="RDAP 域名注册日期查询")
    parser.add_argument("domain", nargs="?", help="单个域名")
    parser.add_argument("--pending", action="store_true", help="处理待查询域名")
    parser.add_argument("--limit", type=int, default=200)
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()
    config.ensure_dirs()
    db.init_db()
    if args.domain:
        print(json.dumps(_fetch(args.domain), ensure_ascii=False, indent=2)[:2000])
        lookup_domain(args.domain)
    else:
        print(json.dumps(lookup_pending(args.limit, args.force), ensure_ascii=False, indent=2))
