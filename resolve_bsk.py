# -*- coding: utf-8 -*-
"""用 bsk（BrowserSkill）把一个 Product Hunt /r/ 跳转链接解析成真实官网。

前提：
- Chrome 已打开，BrowserSkill 扩展已连接；
- bsk 守护进程在独立终端运行：`bsk daemon start --foreground`。
脚本只创建/关闭自己的 agent session，不关闭共享 daemon，不碰用户标签页。
"""
import json
import os
import re
import shutil
import subprocess
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from html import unescape as html_unescape
from pathlib import Path
from urllib.parse import parse_qs, quote_plus, unquote, urlparse

import config
import db
import domain_utils

KNOWN_BSK = r"C:\Users\zoesoft\.local\bin\bsk.exe"
CACHE_PATH = config.CACHE_DIR / "resolved.json"


class BskError(RuntimeError):
    pass


def bsk_path() -> str:
    return (
        os.environ.get("BSK_EXE")
        or shutil.which("bsk")
        or (KNOWN_BSK if Path(KNOWN_BSK).exists() else "")
    )


def bsk_run(args, timeout: int = 120):
    exe = bsk_path()
    if not exe:
        raise BskError("找不到 bsk.exe，请先安装 BrowserSkill 并设置 BSK_EXE")
    env = os.environ.copy()
    env["BSK_AUTO_START"] = "0"  # 守护进程必须已在外部启动
    env.setdefault("PYTHONIOENCODING", "utf-8")
    try:
        proc = subprocess.run(
            [exe, *args],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=timeout, env=env,
        )
    except subprocess.TimeoutExpired as exc:
        raise BskError(f"bsk 命令超时: {' '.join(args[:2])}") from exc
    return proc.returncode, proc.stdout or "", proc.stderr or ""


def parse_json(text: str):
    text = (text or "").strip()
    if not text:
        return None
    for i, ch in enumerate(text):
        if ch in "{[":
            try:
                return json.loads(text[i:])
            except ValueError:
                break
    for line in reversed(text.splitlines()):
        line = line.strip()
        if line.startswith("{") or line.startswith("["):
            try:
                return json.loads(line)
            except ValueError:
                continue
    return None


def daemon_status() -> dict:
    try:
        code, out, err = bsk_run(["status", "--json"], timeout=15)
    except BskError as exc:
        return {"ok": False, "error": str(exc)}
    data = parse_json(out)
    if code != 0:
        return {"ok": False, "error": (err or out or "bsk status 失败").strip()[:800],
                "raw": data}
    return {"ok": True, "raw": data}


def browsers_status() -> dict:
    try:
        code, out, err = bsk_run(["browsers", "--json"], timeout=20)
    except BskError as exc:
        return {"ok": False, "error": str(exc), "browsers": []}
    data = parse_json(out)
    if code != 0:
        return {"ok": False, "error": (err or out or "bsk browsers 失败").strip()[:800],
                "browsers": []}
    browsers = []
    if isinstance(data, dict):
        browsers = data.get("browsers") or data.get("instances") or []
    elif isinstance(data, list):
        browsers = data
    connected = [
        b for b in browsers
        if isinstance(b, dict) and (
            b.get("connected") is True or b.get("status") in ("connected", "ready", "verified")
        )
    ]
    return {"ok": bool(connected) or bool(browsers), "browsers": browsers,
            "connected": len(connected)}


def _session_id(data) -> str:
    if not isinstance(data, dict):
        return ""
    for key in ("session_id", "sessionId", "id", "session"):
        value = data.get(key)
        if isinstance(value, str) and value:
            return value
    for key in ("session", "data"):
        value = data.get(key)
        if isinstance(value, dict):
            found = _session_id(value)
            if found:
                return found
    return ""


def start_session() -> tuple:
    name = f"ph-resolver-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
    code, out, err = bsk_run(
        ["session", "start", "--json", "--name", name, "--no-focus"], timeout=60
    )
    data = parse_json(out)
    sid = _session_id(data)
    if code != 0 or not sid:
        # 尝试从 session list 中找刚创建的会话
        c2, o2, e2 = bsk_run(["session", "list", "--json"], timeout=20)
        listing = parse_json(o2)
        sessions = []
        if isinstance(listing, dict):
            sessions = listing.get("sessions") or []
        elif isinstance(listing, list):
            sessions = listing
        for item in sessions:
            if not isinstance(item, dict):
                continue
            item_name = str(item.get("name") or item.get("task_name") or "")
            if item_name.startswith("ph-resolver-"):
                sid = _session_id(item) or item.get("session_id") or ""
                if sid:
                    name = item_name
                    break
    if not sid:
        detail = (err or out or "").strip()[:800]
        raise BskError(
            "无法创建 bsk 会话。请确认 Chrome 已打开、BrowserSkill 扩展已连接，"
            "并在独立终端运行 start_bsk_daemon.cmd。"
            + (f" 详情: {detail}" if detail else "")
        )
    return sid, name, data


def _tabs(sid: str, scope: str = "agent") -> list:
    code, out, err = bsk_run(
        ["tab", "list", "--json", "--session", sid, "--scope", scope], timeout=20
    )
    data = parse_json(out)
    if isinstance(data, dict):
        return data.get("tabs") or []
    if isinstance(data, list):
        return data
    if code != 0:
        raise BskError(f"tab list 失败: {(err or out).strip()[:500]}")
    return []


def ensure_agent_tab(sid: str) -> str:
    tabs = _tabs(sid, "agent")
    for tab in tabs:
        if not isinstance(tab, dict):
            continue
        tab_id = tab.get("tab_id") or tab.get("id")
        if tab_id:
            return str(tab_id)
    code, out, err = bsk_run(
        ["tab", "create", "--session", sid, "--url", "about:blank", "--json"], timeout=30
    )
    data = parse_json(out)
    if isinstance(data, dict):
        for key in ("tab_id", "id"):
            if data.get(key):
                return str(data[key])
        tab = data.get("tab")
        if isinstance(tab, dict):
            for key in ("tab_id", "id"):
                if tab.get(key):
                    return str(tab[key])
    raise BskError(f"无法创建 agent 标签页: {(err or out).strip()[:500]}")


def tab_url(sid: str, tab_id: str) -> str:
    for tab in _tabs(sid, "all"):
        if not isinstance(tab, dict):
            continue
        if str(tab.get("tab_id") or tab.get("id") or "") == str(tab_id):
            return tab.get("url") or ""
    return ""


def _poll_final_url(sid: str, tab_id: str, start_url: str, timeout: float = 12.0) -> str:
    deadline = time.time() + timeout
    last = ""
    while time.time() < deadline:
        try:
            url = tab_url(sid, tab_id)
        except BskError:
            url = ""
        if url and url != start_url and "producthunt.com/r/" not in url:
            return url
        if url:
            last = url
        time.sleep(1.2)
    return last


def _step_navigate(sid: str, tab_id: str, url: str) -> bool:
    """兼容旧 bsk 版本的 sync + step 导航。"""
    try:
        code, out, err = bsk_run(
            ["cooperate", "sync", "--session", sid, "--json"], timeout=15
        )
    except BskError:
        return False
    data = parse_json(out)
    if code != 0 or not isinstance(data, dict):
        return False
    ctx = data.get("context_id") or data.get("context")
    obs = data.get("observation_id") or data.get("observation")
    if not ctx or not obs:
        return False
    try:
        code, out, err = bsk_run(
            ["step", "--session", sid, "--context", str(ctx), "--observation", str(obs),
             "--action", "navigate", "--params", json.dumps({"url": url}), "--policy", "target",
             "--json"],
            timeout=25,
        )
    except BskError:
        return False
    if code != 0:
        return False
    result = parse_json(out)
    return bool(result and (result.get("ok") is True or result.get("status") in ("ok", "success")))


def navigate(sid: str, tab_id: str, url: str) -> str:
    try:
        code, out, err = bsk_run(
            ["navigate", url, "--session", sid, "--tab-id", tab_id,
             "--wait-until", "commit", "--timeout", "20s", "--json"],
            timeout=25,
        )
    except BskError:
        code, out, err = 1, "", "navigate timeout"
    final = _poll_final_url(sid, tab_id, url, timeout=12)
    if code != 0 or not final or "producthunt.com/r/" in final:
        # 回退到 cooperate sync + step
        if _step_navigate(sid, tab_id, url):
            final = _poll_final_url(sid, tab_id, url, timeout=12)
    return final


def classify_final(url: str) -> dict:
    kind = domain_utils.classify_final_url(url)
    host = domain_utils.host_of(url)
    registrable = domain_utils.registrable_domain(host) if host else ""
    return {"kind": kind, "url": domain_utils.clean_url(url), "host": host,
            "registrable": registrable}


def _looks_like_challenge(url: str) -> bool:
    low = (url or "").lower()
    return (
        "challenges.cloudflare.com" in low
        or "cdn-cgi/challenge" in low
        or "just a moment" in low
        or "attention required" in low
    )


SEARCH_SKIP_HOSTS = set(domain_utils.STORE_HOSTS) | {
    "producthunt.com", "huntscreens.com", "mf8.biz", "prweb.com", "prnewswire.com",
    "businesswire.com", "techcrunch.com", "betalist.com", "startupstash.com",
    "saasworthy.com", "g2.com", "capterra.com", "trustpilot.com", "wikipedia.org",
    "news.ycombinator.com", "indiehackers.com", "medium.com", "reddit.com",
    "quora.com", "slant.co", "github.io",
}

_google_blocked_until = 0.0


def _skip_host(host: str) -> bool:
    host = (host or "").lower()
    if not host:
        return True
    for item in SEARCH_SKIP_HOSTS:
        if host == item or host.endswith("." + item):
            return True
    return False


def _search_queries(name: str, tagline: str) -> list:
    name = (name or "").strip()
    tagline = re.sub(r"\s+", " ", (tagline or "")).strip()
    queries = []
    if name:
        if tagline:
            queries.append(f'"{name}" {tagline[:90]} -site:producthunt.com')
        queries.append(f'"{name}" official website -site:producthunt.com')
    elif tagline:
        queries.append(f'{tagline[:120]} -site:producthunt.com')
    return queries


def _ddg_candidates(query: str) -> list:
    url = "https://html.duckduckgo.com/html/?q=" + quote_plus(query)
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                          "AppleWebKit/537.36 (KHTML, like Gecko) "
                          "Chrome/131.0.0.0 Safari/537.36",
            "Accept-Language": "en-US,en;q=0.9",
        },
    )
    try:
        with config.opener_with_proxy().open(req, timeout=20) as resp:
            text = resp.read().decode("utf-8", errors="replace")
    except Exception:
        return []
    hrefs = re.findall(r'<a[^>]+class="result__a"[^>]+href="([^"]+)"', text)
    hrefs += re.findall(r'<a[^>]+href="([^"]+)"[^>]+class="result__a"', text)
    out = []
    seen = set()
    for raw in hrefs:
        href = html_unescape(raw)
        if href.startswith("//"):
            href = "https:" + href
        elif href.startswith("/"):
            href = "https://duckduckgo.com" + href
        parsed = urlparse(href)
        if "duckduckgo.com" in (parsed.hostname or ""):
            qs = parse_qs(parsed.query)
            target = (qs.get("uddg") or [""])[0]
            if target:
                href = unquote(target)
        info = classify_final(href)
        if info["kind"] not in ("site", "store") or not info["registrable"]:
            continue
        if _skip_host(info["host"]):
            continue
        key = info["registrable"]
        if key in seen:
            continue
        seen.add(key)
        out.append(info)
    return out


def resolve_via_ddg(name: str, tagline: str) -> dict | None:
    tokens = [t for t in re.findall(r"[a-z0-9]{4,}", (name or "").lower())]
    for query in _search_queries(name, tagline):
        candidates = _ddg_candidates(query)
        if not candidates:
            continue
        candidates.sort(
            key=lambda c: 0 if any(t in c["registrable"].replace(".", "") for t in tokens) else 1
        )
        best = candidates[0]
        if best["kind"] == "store":
            return {"status": "store", "url": best["url"], "domain": best["host"],
                    "registrable": best["registrable"], "method": "duckduckgo"}
        scheme = urlparse(best["url"]).scheme or "https"
        root = f"{scheme}://{best['registrable']}/"
        return {"status": "ok", "url": root, "domain": best["registrable"],
                "registrable": best["registrable"], "method": "duckduckgo"}
    return None


def resolve_via_google(sid: str, tab_id: str, name: str, tagline: str) -> dict | None:
    """Google 兜底；被 CAPTCHA/同意页拦截时 30 分钟内不再尝试。"""
    global _google_blocked_until
    if time.time() < _google_blocked_until:
        return None
    name = (name or "").strip()
    if not name:
        return None
    query = f'"{name}" official website -site:producthunt.com'
    url = "https://www.google.com/search?hl=en&num=10&btnI=1&q=" + quote_plus(query)
    try:
        final = navigate(sid, tab_id, url)
    except BskError:
        return None
    low = (final or "").lower()
    if "/sorry/" in low or "unusual traffic" in low or "consent.google" in low:
        _google_blocked_until = time.time() + 1800
        print("[google] 触发人机验证/同意页，30 分钟内改用 DuckDuckGo", flush=True)
        return None
    info = classify_final(final)
    if "google." in (info["host"] or "") or "google." in low:
        _google_blocked_until = time.time() + 1800
        print("[google] 没有直接跳到结果页，30 分钟内改用 DuckDuckGo", flush=True)
        return None
    if (
        info["kind"] in ("site", "store") and info["registrable"]
        and "google." not in info["host"] and not _skip_host(info["host"])
    ):
        root = info["url"]
        if info["kind"] == "site":
            scheme = urlparse(info["url"]).scheme or "https"
            root = f"{scheme}://{info['registrable']}/"
        return {"status": info["kind"], "url": root, "domain": info["registrable"],
                "registrable": info["registrable"], "method": "google"}
    return None


def search_fallback(sid: str, tab_id: str, product: dict) -> dict | None:
    """先 Google（用户指定），被拦截后用 DuckDuckGo HTML。"""
    name = product.get("name") or ""
    tagline = product.get("tagline") or ""
    found = resolve_via_google(sid, tab_id, name, tagline)
    if found:
        return found
    return resolve_via_ddg(name, tagline)


def _resolve_ph(sid: str, tab_id: str, ph_url: str) -> dict:
    final = navigate(sid, tab_id, ph_url)
    if not final:
        return {"status": "failed", "error": "跳转后没有拿到 URL"}
    if "producthunt.com/r/" in final:
        return {"status": "failed", "error": "仍停留在 PH /r/ 跳转（可能被 Cloudflare 拦截）"}
    if _looks_like_challenge(final):
        return {"status": "failed", "error": "Cloudflare challenge"}
    info = classify_final(final)
    if info["kind"] == "site" and info["registrable"]:
        return {"status": "ok", "url": info["url"], "domain": info["host"],
                "registrable": info["registrable"], "method": "ph_redirect"}
    if info["kind"] == "store":
        return {"status": "store", "url": info["url"], "domain": info["host"],
                "registrable": info["registrable"], "method": "ph_redirect"}
    if info["kind"] == "ph_page":
        return {"status": "failed", "error": "PH 页面，不是产品官网"}
    return {"status": "failed", "error": f"无法分类的落地页: {final[:200]}"}


def resolve_one(sid: str, tab_id: str, product: dict, prefer_search: bool = False) -> dict:
    """解析产品官网。

    默认先跟随 PH /r/ 跳转；prefer_search=True 时先用 Google/DuckDuckGo
    搜索（PH 被 Cloudflare 拦截时更快）。搜索失败仍会回退到 PH 跳转。
    """
    ph_url = (product.get("website_url") or "").strip()
    if prefer_search:
        fallback = search_fallback(sid, tab_id, product)
        if fallback:
            return fallback
    first = _resolve_ph(sid, tab_id, ph_url) if ph_url else {
        "status": "failed", "error": "没有 PH 跳转链接"
    }
    if first.get("status") in ("ok", "store"):
        return first
    fallback = search_fallback(sid, tab_id, product)
    if fallback:
        return fallback
    return {
        "status": "failed",
        "error": f"PH 跳转失败（{first.get('error', '')}）；Google/DuckDuckGo 也没找到官网",
    }


# ---------------------------------------------------------------- 缓存

def _load_cache() -> dict:
    try:
        return json.loads(CACHE_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save_cache(cache: dict) -> None:
    config.ensure_dirs()
    tmp = CACHE_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(cache, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, CACHE_PATH)


# ---------------------------------------------------------------- 批量

def resolve_pending(limit: int = None, progress=None, day: str = None,
                    prefer_search: bool = False) -> dict:
    """解析 products 中 pending/failed 且有 website_url 的产品。

    day 不为空时只解析该上线日期的产品；prefer_search 先走搜索。
    连续 2 条 PH 跳转没成功时，本次批量自动切到搜索优先。
    """
    config.ensure_dirs()
    db.init_db()
    status = daemon_status()
    if not status.get("ok"):
        return {
            "ok": False,
            "error": "bsk 守护进程未运行。请在独立终端运行 start_bsk_daemon.cmd，"
                     "并保持 Chrome 打开。",
            "detail": status.get("error", ""),
            "total": 0, "ok_count": 0, "failed": 0, "skipped": 0,
        }
    browsers = browsers_status()
    if not browsers.get("ok"):
        return {
            "ok": False,
            "error": "bsk 没有检测到已连接的浏览器。请打开 Chrome 并确认 BrowserSkill 扩展已连接。",
            "detail": browsers.get("error", ""),
            "total": 0, "ok_count": 0, "failed": 0, "skipped": 0,
        }

    cfg = config.load_config()
    limit = int(limit if limit is not None else cfg.get("max_resolve_per_run", 80))
    settle = float(cfg.get("bsk_settle_seconds", 3))
    day_key = (day or "")[:10]
    day_filter = " AND launch_date = ?" if day_key else ""
    params = ([day_key] if day_key else []) + [max(0, limit)]
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT ph_key, name, tagline, website_url FROM products "
            "WHERE (resolve_status='pending' OR (resolve_status='failed' AND resolve_attempts < 3)) "
            "AND website_url != ''"
            + day_filter +
            " ORDER BY votes_count DESC, id DESC LIMIT ?",
            params,
        ).fetchall()
    todo = [dict(r) for r in rows]
    stats = {"ok": True, "total": len(todo), "ok_count": 0, "failed": 0,
             "store": 0, "cached": 0, "skipped": 0}
    if not todo:
        return stats

    cache = _load_cache()
    uncached = []
    for item in todo:
        hit = cache.get(item["website_url"])
        if hit and hit.get("status") in ("ok", "store") and hit.get("at"):
            try:
                age = datetime.fromisoformat(hit["at"])
                if age.tzinfo is None:
                    age = age.replace(tzinfo=timezone.utc)
                if datetime.now(timezone.utc) - age < timedelta(days=30):
                    db.set_product_resolution(
                        item["ph_key"], hit.get("url", ""), hit["status"], None,
                        hit.get("method", ""),
                    )
                    stats["cached"] += 1
                    stats["ok_count" if hit["status"] == "ok" else "store"] += 1
                    if progress:
                        progress(stats, item["name"], "cached")
                    continue
            except ValueError:
                pass
        uncached.append(item)

    if not uncached:
        return stats

    sid = None
    tab_id = None
    consecutive_failures = 0
    ph_fail_streak = 0
    use_search_first = bool(prefer_search)
    try:
        sid, name, _ = start_session()
        tab_id = ensure_agent_tab(sid)
        total = len(todo)
        for idx, item in enumerate(uncached, 1):
            try:
                result = resolve_one(sid, tab_id, item, prefer_search=use_search_first)
            except BskError as exc:
                result = {"status": "failed", "error": str(exc)}
            status_value = result.get("status", "failed")
            method = result.get("method", "")
            if status_value in ("ok", "store"):
                db.set_product_resolution(
                    item["ph_key"], result.get("url", ""), status_value, None, method
                )
                cache[item["website_url"]] = {
                    "status": status_value, "url": result.get("url", ""),
                    "method": method, "at": db.now_iso(),
                }
                stats["ok_count" if status_value == "ok" else "store"] += 1
                stats[f"method_{method or 'unknown'}"] = \
                    stats.get(f"method_{method or 'unknown'}", 0) + 1
                consecutive_failures = 0
                if method == "ph_redirect":
                    ph_fail_streak = 0
                else:
                    ph_fail_streak += 1
            else:
                db.set_product_resolution(
                    item["ph_key"], "", "failed", result.get("error", "unknown"), ""
                )
                stats["failed"] += 1
                consecutive_failures += 1
                ph_fail_streak += 1
            if ph_fail_streak >= 2 and not use_search_first:
                use_search_first = True
                print("[resolve] PH 跳转连续失败，后续改用搜索优先", flush=True)
            if progress:
                progress(stats, item["name"], status_value)
            if consecutive_failures >= 3:
                stats["error"] = "连续 3 条失败，疑似 Cloudflare/浏览器异常，已提前停止"
                stats["skipped"] = len(uncached) - idx
                break
            try:
                navigate(sid, tab_id, "about:blank")
            except BskError:
                pass
            time.sleep(max(0.0, settle))
    finally:
        if sid:
            close_session(sid)
        _save_cache(cache)
    return stats


def close_session(sid: str) -> None:
    if not sid:
        return
    for args in (["close", sid, "--json"], ["session", "stop", sid, "--json"]):
        try:
            code, _, _ = bsk_run(args, timeout=20)
            if code == 0:
                return
        except BskError:
            continue


# ---------------------------------------------------------------- 手动

def manual_resolve(ph_key: str, value: str) -> dict:
    value = (value or "").strip()
    if not value:
        raise ValueError("域名不能为空")
    if "://" not in value:
        value = "https://" + value
    info = classify_final(value)
    if info["kind"] == "site" and info["registrable"]:
        db.set_product_resolution(ph_key, info["url"], "manual", None, "manual")
        return {"status": "manual", **info}
    if info["kind"] == "store":
        db.set_product_resolution(ph_key, info["url"], "store", None, "manual")
        return {"status": "store", **info}
    raise ValueError("这个地址不是有效的产品官网")


def main():
    import argparse

    parser = argparse.ArgumentParser(description="bsk 解析 PH 跳转链接")
    parser.add_argument("--pending", action="store_true", default=True)
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--day", help="只解析该上线日期（YYYY-MM-DD）的产品")
    parser.add_argument("--search-first", action="store_true",
                        help="先 Google/DuckDuckGo 搜索，再回退 PH 跳转")
    parser.add_argument("--status", action="store_true", help="只看 bsk 状态")
    args = parser.parse_args()
    config.ensure_dirs()
    db.init_db()
    if args.status:
        print(json.dumps({"daemon": daemon_status(), "browsers": browsers_status()},
                         ensure_ascii=False, indent=2))
        return
    result = resolve_pending(args.limit, progress=lambda s, name, st:
                             print(f"[{s['ok_count'] + s['failed'] + s['store'] + s['cached']}/"
                                   f"{s['total']}] {name}: {st}", flush=True),
                             day=args.day, prefer_search=args.search_first)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
