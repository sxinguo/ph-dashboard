# -*- coding: utf-8 -*-
"""本机 AITDK 抓取队列 worker。

线上页面点“抓取 AITDK”时，Vercel 往 Supabase `fetch_requests` 写一条 pending；
这个 worker 在本机轮询领取，用 traffic.cv + bsk 抓取，结果写回 Supabase。

前提：
- .env 配好 SUPABASE_URL / SUPABASE_SERVICE_ROLE_KEY
- 另开终端运行 start_bsk_daemon.cmd，Chrome 保持打开
- 运行 start_traffic_worker.cmd（或 python.cmd traffic_worker.py --once）
"""
import argparse
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

import config
import db
import domain_utils
import resolve_bsk
import traffic_cv
from sync_to_supabase import _config

DOMAIN_RE = re.compile(r"^[a-z0-9][a-z0-9.-]*\.[a-z]{2,}$")


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _log(message: str) -> None:
    print(f"[{datetime.now().strftime('%H:%M:%S')}] {message}", flush=True)


def _request(base, key, method, path, body=None, prefer=None):
    headers = {
        "apikey": key,
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
    }
    if prefer:
        headers["Prefer"] = prefer
    data = None
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        f"{base}/rest/v1/{path}", data=data, headers=headers, method=method
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            text = resp.read().decode("utf-8", errors="replace")
            return json.loads(text) if text else None
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:500]
        raise RuntimeError(f"{method} {path.split('?')[0]} HTTP {exc.code}: {detail}") from exc


def _patch(base, key, request_id, payload):
    return _request(
        base, key, "PATCH", f"fetch_requests?id=eq.{request_id}",
        payload, "return=representation",
    )


def _reset_stale(base, key, minutes=15):
    cutoff = (datetime.now(timezone.utc) - timedelta(minutes=minutes)).replace(
        microsecond=0).isoformat()
    try:
        _request(
            base, key, "PATCH",
            f"fetch_requests?status=eq.claimed&claimed_at=lt.{urllib.parse.quote(cutoff)}",
            {"status": "pending", "claimed_at": None,
             "error": "本机 worker 处理超时，已重新排队"},
            "return=minimal",
        )
    except Exception as exc:
        _log(f"重置超时任务失败：{exc}")


def _claim(base, key):
    rows = _request(
        base, key, "GET",
        "fetch_requests?status=eq.pending&select=*&order=requested_at.asc&limit=5",
    ) or []
    for row in rows:
        updated = _patch(base, key, row["id"], {"status": "claimed", "claimed_at": _now()})
        if updated:
            return updated[0]
    return None


def _finish(base, key, request_id, status, error=None):
    _patch(base, key, request_id, {
        "status": status, "finished_at": _now(), "error": error,
    })


def _wait_for_bsk():
    status = resolve_bsk.daemon_status()
    if not status.get("ok"):
        raw = status.get("raw") or {}
        concise = raw.get("message") if isinstance(raw, dict) else ""
        return False, concise or status.get("error") or "bsk daemon 未运行"
    browsers = resolve_bsk.browsers_status()
    if not browsers.get("ok"):
        raw = browsers.get("raw") or {}
        concise = raw.get("message") if isinstance(raw, dict) else ""
        return False, concise or browsers.get("error") or "没有可用的 Chrome 浏览器"
    return True, ""


def _process(base, key, request):
    request_id = request["id"]
    raw = str(request.get("domain") or "").strip().lower()
    host = domain_utils.host_of(raw) if ("://" in raw or "/" in raw) else raw
    domain = domain_utils.registrable_domain(host) or ""
    if not DOMAIN_RE.match(domain):
        _finish(base, key, request_id, "error", f"域名不合法: {raw[:200]}")
        _log(f"跳过非法域名：{raw}")
        return True

    ready, reason = _wait_for_bsk()
    if not ready:
        _patch(base, key, request_id, {
            "status": "pending", "claimed_at": None,
            "error": f"等待 bsk：{reason}"[:800],
        })
        _log(f"bsk 未就绪，任务保留在队列：{reason}")
        return False

    _log(f"开始抓取 {domain}（request #{request_id}）")
    try:
        result = traffic_cv.fetch_and_save(domain)
        sync = result.get("supabase") or {}
        if sync and not sync.get("ok"):
            raise RuntimeError(f"抓取成功但同步 Supabase 失败：{sync.get('error')}")
        _finish(base, key, request_id, "done")
        _log(f"完成 {domain}: visits={result.get('visits')}, "
             f"keywords={len(result.get('keywords') or [])}")
        return True
    except Exception as exc:
        message = f"{type(exc).__name__}: {exc}"[:800]
        _finish(base, key, request_id, "error", message)
        _log(f"失败 {domain}：{message}")
        return True


def main():
    parser = argparse.ArgumentParser(description="AITDK fetch queue worker")
    parser.add_argument("--once", action="store_true", help="处理一轮后退出")
    parser.add_argument("--interval", type=int, default=5, help="轮询间隔秒数")
    args = parser.parse_args()

    config.ensure_dirs()
    db.init_db()
    base, key = _config()
    if not base or not key:
        print("缺少 SUPABASE_URL / SUPABASE_SERVICE_ROLE_KEY", file=sys.stderr)
        return 2

    _log("AITDK 队列 worker 启动")
    _reset_stale(base, key)
    while True:
        try:
            request = _claim(base, key)
        except Exception as exc:
            _log(f"读取队列失败：{exc}")
            if args.once:
                return 1
            time.sleep(max(args.interval, 10))
            continue

        if not request:
            if args.once:
                _log("没有待处理任务")
                return 0
            time.sleep(max(args.interval, 2))
            continue

        try:
            processed = _process(base, key, request)
        except Exception as exc:
            _log(f"处理任务 #{request.get('id')} 异常：{exc}")
            try:
                _finish(base, key, request["id"], "error", str(exc)[:800])
            except Exception:
                pass
            processed = True
        if not processed:
            if args.once:
                _log("bsk 未就绪，任务保留在队列，worker 退出")
                return 1
            time.sleep(max(args.interval, 15))


if __name__ == "__main__":
    sys.exit(main())
