# -*- coding: utf-8 -*-
"""本地监控后台服务：静态页面 + JSON API + CSV + 内置定时。

仅绑定 127.0.0.1，无登录。不要改成 0.0.0.0。
"""
import csv
import html
import io
import json
import os
import subprocess
import sys
import threading
import time
import traceback
import urllib.parse
import urllib.request
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import build_data
import config
import db
import resolve_bsk
import scoring
import traffic_cv

ASSETS_DIR = (config.BASE_DIR / "assets").resolve()
LOG_DIR = config.LOGS_DIR
CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0
_log_lock = threading.Lock()
_translations_lock = threading.Lock()
TRANSLATIONS_PATH = config.CACHE_DIR / "translations.json"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")


def log_line(message: str) -> None:
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    line = f"[{ts}] {message}"
    print(line, flush=True)
    try:
        config.ensure_dirs()
        path = LOG_DIR / f"server_{datetime.now():%Y-%m-%d}.log"
        with _log_lock, path.open("a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    except OSError:
        pass


def tail_file(path: Path, lines: int = 200) -> str:
    try:
        data = path.read_text(encoding="utf-8", errors="replace").splitlines()
        return "\n".join(data[-lines:])
    except OSError:
        return ""


# ---------------------------------------------------------------- 翻译（服务端缓存）
def _clean_translation(text: str) -> str:
    text = text or ""
    for ch in ("​", "‌", "‍", "﻿"):
        text = text.replace(ch, "")
    return text.strip()


def load_translations() -> dict:
    try:
        data = json.loads(TRANSLATIONS_PATH.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return {}
        return {
            key: _clean_translation(value) if isinstance(value, str) else value
            for key, value in data.items()
        }
    except (OSError, ValueError):
        return {}


def save_translations(cache: dict) -> None:
    config.ensure_dirs()
    tmp = TRANSLATIONS_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(cache, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, TRANSLATIONS_PATH)


def _google_translate(text: str) -> str:
    if not text:
        return ""
    q = urllib.parse.quote(text[:480])
    url = ("https://translate.googleapis.com/translate_a/single"
           f"?client=gtx&sl=en&tl=zh-CN&dt=t&q={q}")
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with config.opener_with_proxy().open(req, timeout=12) as resp:
        data = json.loads(resp.read().decode("utf-8", errors="replace"))
    segments = data[0] if isinstance(data, list) and data and isinstance(data[0], list) else []
    out = "".join(
        seg[0] for seg in segments
        if isinstance(seg, list) and seg and isinstance(seg[0], str)
    )
    return _clean_translation(html.unescape(out))


def _mymemory_translate(text: str) -> str:
    if not text:
        return ""
    q = urllib.parse.quote(text[:480])
    url = f"https://api.mymemory.translated.net/get?langpair=en%7Czh-CN&q={q}"
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with config.opener_with_proxy().open(req, timeout=12) as resp:
        data = json.loads(resp.read().decode("utf-8", errors="replace"))
    out = (data.get("responseData") or {}).get("translatedText") or ""
    if "MYMEMORY WARNING" in out.upper():
        return ""
    return _clean_translation(html.unescape(out)) if data.get("responseStatus") == 200 else ""


def translate_text(text: str) -> str:
    """Google 免费端点优先；失败再用 MyMemory。"""
    try:
        out = _google_translate(text)
        if out:
            return out
    except Exception:
        pass
    try:
        return _mymemory_translate(text)
    except Exception:
        return ""


def translate_batch(texts: list) -> tuple:
    clean = []
    seen = set()
    for item in texts or []:
        text = str(item or "").strip()
        if text and text not in seen:
            seen.add(text)
            clean.append(text)
    clean = clean[:50]
    with _translations_lock:
        cache = load_translations()
    todo = [t for t in clean if t not in cache]
    if todo:
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(translate_text, todo))
        with _translations_lock:
            cache = load_translations()
            for text, zh in zip(todo, results):
                if zh:
                    cache[text] = zh
            save_translations(cache)
    with _translations_lock:
        cache = load_translations()
    translations = {t: cache[t] for t in clean if t in cache}
    failed = [t for t in clean if t not in cache]
    return translations, failed


def sync_supabase(action: str, *args):
    """本地写操作后尽力同步到 Supabase；失败只记日志，不影响本地使用。"""
    try:
        import sync_to_supabase
        result = getattr(sync_to_supabase, action)(*args)
        if isinstance(result, dict) and not result.get("ok"):
            log_line(f"Supabase sync skipped: {result.get('error')}")
        return result
    except Exception as exc:
        log_line(f"Supabase sync warning: {type(exc).__name__}: {exc}")
        return None


def ensure_bsk_daemon(wait_seconds: float = 8.0) -> dict:
    """确保 bsk 守护进程在运行；本地服务启动/抓取时自动拉起，不用单独开终端。"""
    status = resolve_bsk.daemon_status()
    if status.get("ok"):
        return status
    bsk = resolve_bsk.bsk_path()
    if not bsk:
        return {"ok": False, "error": "找不到 bsk.exe，请检查 BrowserSkill 安装"}
    config.ensure_dirs()
    env = os.environ.copy()
    env["BSK_AUTO_START"] = "0"
    log_path = LOG_DIR / "bsk_daemon.log"
    try:
        log = open(log_path, "a", encoding="utf-8")
    except OSError:
        log = subprocess.DEVNULL
    try:
        subprocess.Popen(
            [bsk, "daemon", "start", "--foreground"],
            cwd=str(config.BASE_DIR), env=env,
            stdout=log, stderr=subprocess.STDOUT,
            creationflags=CREATE_NO_WINDOW,
        )
    except Exception as exc:
        if log is not subprocess.DEVNULL:
            log.close()
        return {"ok": False, "error": f"启动 bsk 失败：{exc}"}
    deadline = time.time() + wait_seconds
    while time.time() < deadline:
        time.sleep(0.5)
        status = resolve_bsk.daemon_status()
        if status.get("ok"):
            log_line("bsk 守护进程已自动启动")
            return status
    return {"ok": False, "error": "bsk 守护进程启动超时，请查看 logs/bsk_daemon.log"}


def latest_log_path() -> Path:
    job = db.get_job()
    if job and job.get("log_path"):
        path = Path(job["log_path"])
        if path.exists():
            return path
    candidates = sorted(
        list(LOG_DIR.glob("job_*.log")) + list(LOG_DIR.glob("run_*.log")),
        key=lambda p: p.stat().st_mtime if p.exists() else 0,
        reverse=True,
    )
    if candidates:
        return candidates[0]
    server_logs = sorted(
        LOG_DIR.glob("server_*.log"),
        key=lambda p: p.stat().st_mtime if p.exists() else 0,
        reverse=True,
    )
    return server_logs[0] if server_logs else (LOG_DIR / "server.log")


def launch_pipeline(args: list, kind: str) -> dict:
    """启动 pipeline.py 子进程；返回日志路径。"""
    config.ensure_dirs()
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    log_path = LOG_DIR / f"job_{kind}_{stamp}.log"
    cmd = [sys.executable, str(config.BASE_DIR / "pipeline.py"), *args,
           "--log-path", str(log_path)]
    log_file = open(log_path, "a", encoding="utf-8")
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    try:
        proc = subprocess.Popen(
            cmd, cwd=str(config.BASE_DIR), stdout=log_file, stderr=subprocess.STDOUT,
            creationflags=CREATE_NO_WINDOW, env=env,
        )
    except Exception:
        log_file.close()
        raise
    log_file.close()
    log_line(f"启动 {kind} 任务 pid={proc.pid} log={log_path.name}")
    return {"pid": proc.pid, "log_path": str(log_path)}


def _safe_cell(value) -> str:
    text = "" if value is None else str(value)
    if text[:1] in ("=", "+", "-", "@"):
        return "'" + text
    return text


def _csv_bytes(headers: list, rows: list) -> bytes:
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\r\n")
    writer.writerow(headers)
    for row in rows:
        writer.writerow([_safe_cell(x) for x in row])
    return ("﻿" + buf.getvalue()).encode("utf-8")


def _num(value, default=""):
    return "" if value is None else value


class Handler(BaseHTTPRequestHandler):
    server_version = "PHDashboard/2.0"
    protocol_version = "HTTP/1.1"

    # ---------------------------------------------------------- 基础响应
    def log_message(self, fmt, *args):
        log_line("%s - %s" % (self.address_string(), fmt % args))

    def _send_bytes(self, body: bytes, content_type: str, status: int = 200,
                    extra: dict = None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, data, status: int = 200):
        body = json.dumps(data, ensure_ascii=False, default=str).encode("utf-8")
        self._send_bytes(body, "application/json; charset=utf-8", status)

    def _error(self, status: int, message: str):
        self._json({"ok": False, "error": message}, status)

    def _read_json(self) -> dict:
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length > 1_000_000:
            raise ValueError("请求体过大")
        raw = self.rfile.read(length) if length else b"{}"
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            raise ValueError("JSON 格式错误")
        if not isinstance(data, dict):
            raise ValueError("请求体需要是对象")
        return data

    def _origin_ok(self) -> bool:
        origin = self.headers.get("Origin")
        if not origin:
            return True
        port = self.server.server_port
        allowed = {f"http://127.0.0.1:{port}", f"http://localhost:{port}"}
        return origin in allowed

    def _host_ok(self) -> bool:
        host = (self.headers.get("Host") or "").lower()
        if not host:
            return True
        port = self.server.server_port
        return host in (f"127.0.0.1:{port}", f"localhost:{port}")

    # ---------------------------------------------------------- GET
    def do_GET(self):
        if not self._host_ok():
            return self._error(400, "invalid host")
        parsed = urlparse(self.path)
        path = parsed.path
        query = parse_qs(parsed.query)
        try:
            if path in ("/", "/index.html"):
                return self._serve_file(config.BASE_DIR / "index.html", "text/html; charset=utf-8")
            if path == "/data.js":
                return self._serve_file(config.BASE_DIR / "data.js", "application/javascript; charset=utf-8")
            if path.startswith("/assets/"):
                return self._serve_asset(path[len("/assets/"):])
            if path == "/favicon.ico":
                icon = config.BASE_DIR / "favicon.ico"
                if icon.exists():
                    return self._serve_file(icon, "image/x-icon")
                return self._send_bytes(b"", "image/x-icon", 204)
            if path == "/api/health":
                return self._json({
                    "ok": True, "mode": "server",
                    "now": db.now_iso(),
                    "token_configured": bool(config.get_secret("PRODUCTHUNT_TOKEN")),
                    "python": sys.version.split()[0],
                })
            if path == "/api/state":
                day = (query.get("day") or [None])[0]
                payload = build_data.build_payload(day)
                payload["server_mode"] = True
                payload["token_configured"] = bool(config.get_secret("PRODUCTHUNT_TOKEN"))
                return self._json(payload)
            if path == "/api/site":
                domain = (query.get("domain") or [""])[0]
                detail = db.get_site_detail(domain)
                if not detail:
                    return self._error(404, "site not found")
                return self._json(detail)
            if path == "/api/job":
                job_id = (query.get("id") or [None])[0]
                job = db.get_job(int(job_id)) if job_id else db.get_job()
                return self._json({"ok": True, "job": job})
            if path == "/api/jobs":
                limit = int((query.get("limit") or ["20"])[0] or 20)
                return self._json({"ok": True, "jobs": db.list_jobs(min(limit, 100))})
            if path == "/api/bsk-status":
                return self._json({
                    "ok": True,
                    "daemon": resolve_bsk.daemon_status(),
                    "browsers": resolve_bsk.browsers_status(),
                })
            if path == "/api/logs":
                tail = int((query.get("tail") or ["200"])[0] or 200)
                log_path = latest_log_path()
                return self._json({"ok": True, "file": log_path.name,
                                   "lines": tail_file(log_path, min(tail, 1000))})
            if path == "/api/export/candidates.csv":
                return self._export_candidates()
            if path == "/api/export/keywords.csv":
                return self._export_keywords((query.get("scope") or ["candidates"])[0])
            if path == "/api/export/history.csv":
                return self._export_history()
            return self._error(404, "not found")
        except ValueError as exc:
            return self._error(400, str(exc))
        except Exception as exc:
            log_line("GET error: " + traceback.format_exc(limit=4))
            return self._error(500, f"{type(exc).__name__}: {exc}")

    # ---------------------------------------------------------- POST
    def do_POST(self):
        if not self._host_ok():
            return self._error(400, "invalid host")
        if not self._origin_ok():
            return self._error(403, "invalid origin")
        path = urlparse(self.path).path
        try:
            body = self._read_json()
            if path == "/api/site":
                domain = (body.get("domain") or "").strip()
                detail = db.upsert_site(domain, body)
                build_data.build_and_write()
                sync_supabase("sync_domain", domain)
                return self._json({"ok": True, "detail": detail})
            if path == "/api/site/delete":
                domain = (body.get("domain") or "").strip()
                if not domain:
                    return self._error(400, "domain 不能为空")
                if not db.delete_site(domain):
                    return self._error(404, "站点不存在")
                build_data.build_and_write()
                sync_supabase("delete_remote_domain", domain)
                return self._json({"ok": True, "domain": domain})
            if path == "/api/candidate":
                ph_key = (body.get("ph_key") or "").strip()
                if not ph_key:
                    return self._error(400, "ph_key 不能为空")
                product = db.get_product(ph_key=ph_key)
                if not product:
                    return self._error(404, "产品不存在")
                if product.get("resolve_status") not in ("ok", "manual"):
                    return self._error(400, "请先解析或手动填写真实域名")
                domain = product.get("registrable_domain") or ""
                if not domain:
                    return self._error(400, "没有可注册域名")
                detail = db.set_site_status(domain, "candidate")
                build_data.build_and_write()
                sync_supabase("sync_domain", domain)
                return self._json({"ok": True, "domain": domain, "detail": detail})
            if path == "/api/traffic":
                domain = (body.get("domain") or "").strip()
                if not domain:
                    return self._error(400, "domain 不能为空")
                bsk = ensure_bsk_daemon()
                if not bsk.get("ok"):
                    return self._error(502, f"bsk 未就绪：{bsk.get('error')}")
                try:
                    result = traffic_cv.fetch_and_save(domain)
                except traffic_cv.TrafficError as exc:
                    return self._error(502, str(exc))
                except Exception as exc:
                    return self._error(500, f"{type(exc).__name__}: {exc}")
                build_data.build_and_write()
                return self._json({"ok": True, **result})
            if path == "/api/product/domain":
                ph_key = (body.get("ph_key") or "").strip()
                value = (body.get("value") or "").strip()
                if not ph_key:
                    return self._error(400, "ph_key 不能为空")
                result = resolve_bsk.manual_resolve(ph_key, value)
                build_data.build_and_write()
                sync_supabase("sync_product", ph_key)
                return self._json({"ok": True, "result": result})
            if path == "/api/settings":
                saved = config.save_config(body)
                build_data.build_and_write()
                sync_supabase("sync_settings")
                return self._json({"ok": True, "settings": saved})
            if path == "/api/translate":
                texts = body.get("texts")
                if not isinstance(texts, list):
                    return self._error(400, "texts 需要是数组")
                translations, failed = translate_batch(texts)
                return self._json({"ok": True, "translations": translations,
                                   "failed": failed})
            if path == "/api/run":
                if db.has_active_job("daily"):
                    return self._json({"ok": False, "skipped": True,
                                       "error": "已有抓取任务在运行"})
                args = ["daily", "--trigger", "ui"]
                if body.get("date"):
                    args += ["--date", str(body["date"])[:10]]
                if body.get("no_resolve"):
                    args.append("--no-resolve")
                info = launch_pipeline(args, "daily")
                return self._json({"ok": True, "started": True, **info})
            if path == "/api/resolve":
                if db.has_active_job("resolve"):
                    return self._json({"ok": False, "skipped": True,
                                       "error": "已有解析任务在运行"})
                limit = body.get("limit")
                args = ["resolve", "--trigger", "ui"]
                if limit:
                    args += ["--limit", str(int(limit))]
                info = launch_pipeline(args, "resolve")
                return self._json({"ok": True, "started": True, **info})
            if path == "/api/rebuild":
                payload = build_data.build_and_write()
                return self._json({"ok": True, "day": payload.get("day"),
                                   "products": len(payload.get("posts") or [])})
            if path == "/api/rdap":
                import rdap_lookup
                domain = (body.get("domain") or "").strip()
                if not domain:
                    return self._error(400, "domain 不能为空")
                result = rdap_lookup.lookup_domain(domain)
                build_data.build_and_write()
                sync_supabase("sync_meta", domain)
                return self._json({"ok": True, "result": result})
            return self._error(404, "not found")
        except ValueError as exc:
            return self._error(400, str(exc))
        except Exception as exc:
            log_line("POST error: " + traceback.format_exc(limit=4))
            return self._error(500, f"{type(exc).__name__}: {exc}")

    # ---------------------------------------------------------- 静态
    def _serve_file(self, path: Path, content_type: str):
        try:
            body = path.read_bytes()
        except OSError:
            return self._error(404, "file not found")
        self._send_bytes(body, content_type)

    def _serve_asset(self, relative: str):
        if ".." in relative.replace("\\", "/").split("/"):
            return self._error(404, "asset not found")
        safe = (ASSETS_DIR / relative).resolve()
        if safe != ASSETS_DIR and ASSETS_DIR not in safe.parents:
            return self._error(404, "asset not found")
        if not safe.is_file():
            return self._error(404, "asset not found")
        import mimetypes
        ctype = mimetypes.guess_type(str(safe))[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype in ("application/javascript", "application/json"):
            ctype += "; charset=utf-8"
        self._send_bytes(safe.read_bytes(), ctype)

    # ---------------------------------------------------------- CSV
    def _export_candidates(self):
        payload = build_data.build_payload()
        headers = ["域名", "产品", "简介", "上线日期", "票数", "域名年龄(天)", "月访问",
                   "搜索占比%", "直访占比%", "评分", "通过", "状态", "关键词数",
                   "备注", "官网", "PH 链接"]
        rows = []
        for c in payload.get("candidates") or []:
            rows.append([
                c.get("domain"), c.get("product_name") or "",
                c.get("tagline") or "", c.get("launch_date") or "",
                c.get("votes_count") if c.get("votes_count") is not None else "",
                _num(c.get("age_days")), _num(c.get("monthly_visits")),
                _num(c.get("search_share")), _num(c.get("direct_share")),
                c.get("score", ""), "是" if c.get("passed") else "否",
                c.get("status_label") or c.get("status") or "",
                len(c.get("keywords") or []), c.get("notes") or "",
                c.get("real_url") or "", c.get("ph_url") or "",
            ])
        body = _csv_bytes(headers, rows)
        self._send_bytes(body, "text/csv; charset=utf-8", 200, {
            "Content-Disposition": 'attachment; filename="ph_candidates.csv"'
        })

    def _export_keywords(self, scope: str):
        rows_raw = db.keyword_aggregation(scope)
        headers = ["关键词", "站点数", "合计搜索量", "合计流量", "平均排名", "站点列表"]
        rows = [
            [r.get("keyword"), r.get("site_count"), r.get("total_volume"),
             r.get("total_traffic"),
             round(r.get("avg_position"), 1) if r.get("avg_position") is not None else "",
             ", ".join(r.get("domains") or [])]
            for r in rows_raw
        ]
        body = _csv_bytes(headers, rows)
        self._send_bytes(body, "text/csv; charset=utf-8", 200, {
            "Content-Disposition": 'attachment; filename="ph_keywords.csv"'
        })

    def _export_history(self):
        payload = build_data.build_payload()
        headers = ["日期", "新品数", "已解析", "待解析", "失败", "商店", "无官网", "站点数",
                   "已录入", "达标", "关键词", "最高票产品", "最高票数", "话题"]
        rows = []
        for h in payload.get("history") or []:
            rows.append([
                h.get("day"), h.get("total"), h.get("resolved"),
                h.get("pending"), h.get("failed"), h.get("store"), h.get("no_website"),
                h.get("sites"), h.get("entered"), h.get("passed"),
                h.get("keywords"), h.get("top_product"), h.get("top_votes"),
                ", ".join(h.get("top_topics") or []),
            ])
        body = _csv_bytes(headers, rows)
        self._send_bytes(body, "text/csv; charset=utf-8", 200, {
            "Content-Disposition": 'attachment; filename="ph_history.csv"'
        })


# ---------------------------------------------------------------- 内置定时

class Scheduler(threading.Thread):
    daemon = True

    def __init__(self):
        super().__init__(name="ph-scheduler")

    def run(self):
        log_line("内置定时线程已启动")
        while True:
            try:
                self.tick()
            except Exception:
                log_line("scheduler error: " + traceback.format_exc(limit=4))
            time.sleep(30)

    def tick(self):
        cfg = config.load_config()
        if not cfg.get("schedule_enabled", True):
            return
        now = datetime.now()
        if now.strftime("%H:%M") < cfg.get("schedule_time", "08:05"):
            return
        target = (datetime.now(timezone.utc).date() - timedelta(days=1)).isoformat()
        if db.get_setting("last_fetch_date") == target:
            return
        if db.has_day(target):
            return
        # 当天已经尝试过就不再每 30 秒重试
        today = now.date().isoformat()
        if db.get_setting("scheduler_last_attempt", "").startswith(today):
            return
        if db.has_active_job("daily"):
            return
        db.set_setting("scheduler_last_attempt", db.now_iso())
        try:
            info = launch_pipeline(["daily", "--trigger", "scheduler"], "daily")
            log_line(f"内置定时启动 daily（{target}）pid={info['pid']}")
        except Exception as exc:
            log_line(f"内置定时启动失败: {exc}")


def main():
    import argparse

    parser = argparse.ArgumentParser(description="PH dashboard 本地服务")
    parser.add_argument("--port", type=int, default=None)
    parser.add_argument("--open", action="store_true", help="启动后打开浏览器")
    args = parser.parse_args()
    config.ensure_dirs()
    db.init_db()
    db.import_history()
    cfg = config.load_config()
    port = args.port or int(cfg.get("server_port", 8787))
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.daemon_threads = True
    Scheduler().start()
    threading.Thread(target=ensure_bsk_daemon, daemon=True).start()
    url = f"http://127.0.0.1:{port}"
    log_line(f"服务已启动 {url}")
    print(f"打开 {url}  （Ctrl+C 停止）")
    if args.open:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        log_line("服务停止")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
