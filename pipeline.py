# -*- coding: utf-8 -*-
"""每日流水线：抓取 → bsk 解析（best effort）→ RDAP → 生成 data.js。

两个调度器（服务内置定时、Windows 任务计划）都调用这里，保证只有一套逻辑。
"""
import json
import sys
import traceback

import build_data
import config
import db
import fetch_ph
import rdap_lookup
import resolve_bsk


def _progress(stats, name, status):
    done = stats.get("ok_count", 0) + stats.get("failed", 0) + \
        stats.get("store", 0) + stats.get("cached", 0)
    print(f"[resolve {done}/{stats.get('total', '?')}] {name}: {status}", flush=True)


def run_daily(day: str = None, trigger: str = "manual", do_resolve: bool = None,
              featured_only: bool = None, log_path: str = None) -> dict:
    config.ensure_dirs()
    db.init_db()
    db.reap_stale()
    db.import_history()
    cfg = config.load_config()
    if featured_only is None:
        featured_only = bool(cfg.get("featured_only", True))
    # 默认只抓产品；需要解析官网时由设置页“批量解析未解析”或手动流程触发
    if do_resolve is None:
        do_resolve = bool(cfg.get("auto_resolve", False))
    day = (day or fetch_ph.default_day())[:10]
    if db.has_active_job("daily"):
        print("已有 daily 任务在运行，跳过。", flush=True)
        return {"ok": False, "skipped": True, "reason": "active daily job"}
    job_id = db.create_job(
        "daily", trigger, day,
        {"day": day, "featured_only": featured_only, "do_resolve": do_resolve},
        log_path,
    )
    if job_id is None:
        print("任务锁已被占用，跳过。", flush=True)
        return {"ok": False, "skipped": True, "reason": "job lock"}
    db.mark_job_running(job_id)
    stats = {"day": day, "featured_only": featured_only}
    status = "success"
    error = None
    try:
        print(f"== 抓取 Product Hunt {day}（featured={featured_only}）==", flush=True)
        fetch_stats = fetch_ph.fetch_day(day, featured_only=featured_only)
        stats["fetch"] = fetch_stats
        db.set_setting("last_fetch_date", day)

        if do_resolve:
            print("== bsk 解析真实域名 ==", flush=True)
            try:
                res = resolve_bsk.resolve_pending(
                    limit=int(cfg.get("max_resolve_per_run", 80)),
                    progress=_progress,
                    day=day,
                    prefer_search=bool(cfg.get("prefer_search", False)),
                )
                stats["resolve"] = res
                if not res.get("ok"):
                    status = "partial"
                    stats["resolve_error"] = res.get("error") or res.get("detail") or "bsk 不可用"
                    print(f"[WARN] bsk 解析跳过：{stats['resolve_error']}", flush=True)
                elif res.get("error"):
                    status = "partial"
            except Exception as exc:
                status = "partial"
                stats["resolve_error"] = f"{type(exc).__name__}: {exc}"
                print(f"[WARN] bsk 解析失败：{stats['resolve_error']}", flush=True)

        print("== RDAP 域名注册日期 ==", flush=True)
        if do_resolve:
            try:
                stats["rdap"] = rdap_lookup.lookup_pending(limit=300)
            except Exception as exc:
                stats["rdap_error"] = f"{type(exc).__name__}: {exc}"
                print(f"[WARN] RDAP 失败：{stats['rdap_error']}", flush=True)
        else:
            print("（本次跳过：没有新解析官网）", flush=True)

        print("== 生成 data.js ==", flush=True)
        payload = build_data.build_and_write(day)
        stats["generated"] = {
            "day": payload.get("day"),
            "products": len(payload.get("posts") or []),
            "candidates": len(payload.get("candidates") or []),
            "keywords": len(payload.get("keywords") or []),
        }
        print("== 同步 Supabase ==", flush=True)
        try:
            import sync_to_supabase
            stats["supabase_sync"] = sync_to_supabase.sync_all()
            if not stats["supabase_sync"].get("ok"):
                print(f"[WARN] Supabase 同步跳过：{stats['supabase_sync'].get('error')}", flush=True)
        except Exception as exc:
            stats["supabase_sync_error"] = f"{type(exc).__name__}: {exc}"
            print(f"[WARN] Supabase 同步失败：{stats['supabase_sync_error']}", flush=True)
        db.finish_job(job_id, status, stats, None)
        print(f"== 完成：{status} ==", flush=True)
        return {"ok": True, "job_id": job_id, "status": status, "stats": stats}
    except Exception as exc:
        error = f"{type(exc).__name__}: {exc}"
        stats["traceback"] = traceback.format_exc(limit=6)
        db.finish_job(job_id, "failed", stats, error)
        print(f"[ERROR] {error}", file=sys.stderr, flush=True)
        return {"ok": False, "job_id": job_id, "status": "failed", "error": error,
                "stats": stats}


def run_resolve(trigger: str = "manual", limit: int = None, log_path: str = None) -> dict:
    config.ensure_dirs()
    db.init_db()
    db.reap_stale()
    if db.has_active_job("resolve"):
        print("已有 resolve 任务在运行，跳过。", flush=True)
        return {"ok": False, "skipped": True, "reason": "active resolve job"}
    job_id = db.create_job("resolve", trigger, db.today_utc(),
                           {"limit": limit}, log_path)
    if job_id is None:
        return {"ok": False, "skipped": True, "reason": "job lock"}
    db.mark_job_running(job_id)
    stats = {}
    status = "success"
    try:
        res = resolve_bsk.resolve_pending(limit=limit, progress=_progress)
        stats["resolve"] = res
        if not res.get("ok"):
            status = "partial"
            stats["resolve_error"] = res.get("error") or res.get("detail")
        try:
            stats["rdap"] = rdap_lookup.lookup_pending(limit=300)
        except Exception as exc:
            stats["rdap_error"] = f"{type(exc).__name__}: {exc}"
        payload = build_data.build_and_write()
        stats["generated"] = {"day": payload.get("day"),
                              "products": len(payload.get("posts") or [])}
        try:
            import sync_to_supabase
            stats["supabase_sync"] = sync_to_supabase.sync_all()
        except Exception as exc:
            stats["supabase_sync_error"] = f"{type(exc).__name__}: {exc}"
        db.finish_job(job_id, status, stats, None)
        return {"ok": status == "success", "job_id": job_id, "status": status, "stats": stats}
    except Exception as exc:
        error = f"{type(exc).__name__}: {exc}"
        stats["traceback"] = traceback.format_exc(limit=6)
        db.finish_job(job_id, "failed", stats, error)
        return {"ok": False, "job_id": job_id, "status": "failed", "error": error}


def run_rebuild(trigger: str = "manual") -> dict:
    config.ensure_dirs()
    db.init_db()
    db.import_history()
    payload = build_data.build_and_write()
    return {"ok": True, "day": payload.get("day"),
            "products": len(payload.get("posts") or []),
            "candidates": len(payload.get("candidates") or [])}


def main():
    import argparse

    parser = argparse.ArgumentParser(description="PH dashboard 流水线")
    sub = parser.add_subparsers(dest="cmd")
    daily = sub.add_parser("daily")
    daily.add_argument("--date")
    daily.add_argument("--trigger", default="manual")
    daily.add_argument("--no-resolve", action="store_true")
    daily.add_argument("--resolve", action="store_true")
    daily.add_argument("--all", action="store_true")
    daily.add_argument("--log-path")
    resolve = sub.add_parser("resolve")
    resolve.add_argument("--limit", type=int)
    resolve.add_argument("--trigger", default="manual")
    resolve.add_argument("--log-path")
    sub.add_parser("rebuild")
    args = parser.parse_args()

    if args.cmd == "daily":
        do_resolve = None
        if args.no_resolve:
            do_resolve = False
        elif args.resolve:
            do_resolve = True
        result = run_daily(
            args.date, args.trigger, do_resolve=do_resolve,
            featured_only=False if args.all else None, log_path=args.log_path,
        )
    elif args.cmd == "resolve":
        result = run_resolve(args.trigger, args.limit, args.log_path)
    else:
        result = run_rebuild()
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if not result.get("ok") and not result.get("skipped"):
        sys.exit(1)


if __name__ == "__main__":
    main()
