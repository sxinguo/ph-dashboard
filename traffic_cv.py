# -*- coding: utf-8 -*-
"""从 traffic.cv（AITDK 的流量页）抓取域名流量数据。

页面是 SSR 的，结构示例：
  TOTAL VISITS / 12.05K
  TRAFFIC SOURCES / Direct 40.27% / Search 35.47% ...
  TOP KEYWORDS / keyword / traffic / volume / cpc
  CREATED / 2020-07-08
通过 bsk 打开 https://traffic.cv/<domain> 拿 HTML，再解析成站点指标和关键词。
"""
import html
import re
import time
from html.parser import HTMLParser

import db
import domain_utils
import resolve_bsk


class TrafficError(RuntimeError):
    pass


class _TextExtractor(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []
        self.skip = 0

    def handle_starttag(self, tag, attrs):
        if tag.lower() in ("script", "style", "noscript"):
            self.skip += 1
        if tag.lower() in ("br", "p", "div", "li", "tr", "section", "article",
                           "h1", "h2", "h3", "h4", "header", "footer"):
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag.lower() in ("script", "style", "noscript") and self.skip:
            self.skip -= 1
        if tag.lower() in ("p", "div", "li", "tr", "section", "article",
                           "h1", "h2", "h3", "h4", "header", "footer"):
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.skip:
            self.parts.append(data)

    def text(self):
        return html.unescape("".join(self.parts))


def _lines_from_html(page_html: str) -> list:
    parser = _TextExtractor()
    try:
        parser.feed(page_html)
    except Exception:
        pass
    lines = []
    for line in parser.text().splitlines():
        line = line.strip()
        if line:
            lines.append(line)
    return lines


def _parse_pct(value: str):
    m = re.match(r"^([\d.]+)\s*%$", value or "")
    return float(m.group(1)) if m else None


def _parse_money(value: str):
    text = (value or "").strip().replace("$", "").replace(",", "")
    try:
        return float(text)
    except ValueError:
        return None


def parse_traffic(text: str) -> dict:
    lines = [x.strip() for x in (text or "").splitlines() if x.strip()]
    if not lines:
        raise TrafficError("traffic.cv 返回为空")

    def idx(label):
        for i, line in enumerate(lines):
            if line.upper() == label:
                return i
        return -1

    def next_number(start, date=False):
        for line in lines[start:start + 12]:
            if date:
                m = re.match(r"^(\d{4}-\d{2}-\d{2})", line)
                if m:
                    return m.group(1)
            else:
                # 页面里常见 "12.05K+773.26%" 这种值+增长率连在一起
                m = re.match(r"^([\d.,]+(?:\.\d+)?[KMB]?)", line, re.I)
                if m:
                    return domain_utils.parse_number(m.group(1))
        return None

    visits = next_number(idx("TOTAL VISITS") + 1) if idx("TOTAL VISITS") >= 0 else None
    created = next_number(idx("CREATED") + 1, date=True) if idx("CREATED") >= 0 else None

    shares = {}
    src_idx = idx("TRAFFIC SOURCES")
    if src_idx >= 0:
        i = src_idx + 1
        while i < len(lines) - 1:
            label = lines[i].lower()
            if label in ("top regions", "top keywords", "whois information"):
                break
            if label in ("direct", "search", "referrals", "social", "display ads", "mail", "other"):
                pct = _parse_pct(lines[i + 1])
                if pct is not None:
                    shares[label] = pct
                i += 2
                continue
            i += 1

    keywords = []
    kw_idx = idx("TOP KEYWORDS")
    if kw_idx >= 0:
        i = kw_idx + 1
        while i < len(lines):
            line = lines[i]
            if line.upper() in ("WHOIS INFORMATION", "TOP REGIONS"):
                break
            if line.upper() in ("KEYWORD", "TRAFFIC", "VOLUME", "CPC"):
                i += 1
                continue
            if i + 3 >= len(lines):
                break
            traffic = domain_utils.parse_number(lines[i + 1])
            volume = domain_utils.parse_number(lines[i + 2])
            if traffic is None or volume is None:
                break
            keywords.append({
                "keyword": line,
                "traffic": traffic,
                "volume": volume,
                "cpc": _parse_money(lines[i + 3]),
            })
            i += 4

    data = {
        "visits": visits,
        "created": created,
        "search_share": shares.get("search"),
        "direct_share": shares.get("direct"),
        "social_share": shares.get("social"),
        "referral_share": shares.get("referrals"),
        "paid_share": shares.get("display ads"),
        "keywords": keywords,
        "shares": shares,
    }
    if visits is None and data["search_share"] is None and data["direct_share"] is None:
        raise TrafficError("traffic.cv 没有解析到流量数据（域名可能没有数据）")
    return data


def fetch_html(domain: str) -> str:
    status = resolve_bsk.daemon_status()
    if not status.get("ok"):
        raise TrafficError(
            "bsk 守护进程未运行。请先运行 start_bsk_daemon.cmd，并保持 Chrome 打开。"
        )
    browsers = resolve_bsk.browsers_status()
    if not browsers.get("ok"):
        raise TrafficError("bsk 没有检测到已连接的浏览器，请打开 Chrome 并确认扩展已连接。")

    url = f"https://traffic.cv/{domain}"
    sid = None
    try:
        sid, _name, _ = resolve_bsk.start_session()
        tab_id = resolve_bsk.ensure_agent_tab(sid)
        resolve_bsk.navigate(sid, tab_id, url)
        last_html = ""
        for attempt in range(3):
            time.sleep(2.0 if attempt == 0 else 3.0)
            try:
                code, out, err = resolve_bsk.bsk_run(
                    ["get-html", "--session", sid, "--tab-id", tab_id,
                     "--max-bytes", "1200000"],
                    timeout=35,
                )
            except resolve_bsk.BskError as exc:
                last_html = ""
                continue
            if code == 0 and out:
                last_html = out
                if "TOTAL VISITS" in out or "TRAFFIC SOURCES" in out:
                    return out
            # Cloudflare challenge 或页面还没渲染，稍后重试
        if "Just a moment" in last_html or "__cf_chl" in last_html:
            raise TrafficError(
                "traffic.cv 触发了 Cloudflare 验证。请先在 Chrome 里手动打开 "
                f"https://traffic.cv/{domain} 完成一次验证，再点抓取。"
            )
        if not last_html:
            raise TrafficError("没有拿到 traffic.cv 页面内容")
        return last_html
    finally:
        if sid:
            resolve_bsk.close_session(sid)


def fetch_and_save(domain: str) -> dict:
    domain = (domain or "").strip().lower()
    if not domain:
        raise TrafficError("域名不能为空")
    registrable = domain_utils.registrable_domain(domain) or domain

    page_html = fetch_html(registrable)
    lines = _lines_from_html(page_html)
    raw_text = "\n".join(lines)
    data = parse_traffic(raw_text)

    detail = db.get_site_detail(registrable) or {}
    site = detail.get("site") or {}
    payload = {
        "domain": registrable,
        "registration_date": data.get("created") or site.get("manual_registration_date") or "",
        "monthly_visits": data.get("visits"),
        "search_share": data.get("search_share"),
        "direct_share": data.get("direct_share"),
        "social_share": data.get("social_share"),
        "referral_share": data.get("referral_share"),
        "paid_share": data.get("paid_share"),
        "keywords": data.get("keywords") or [],
        "notes": site.get("notes") or "",
        "tags": site.get("tags") or "",
        "status": site.get("status") or "candidate",
    }
    result = db.upsert_site(registrable, payload)
    sync_result = None
    try:
        import sync_to_supabase
        sync_result = sync_to_supabase.sync_domain(registrable)
    except Exception as exc:
        sync_result = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
    return {
        "domain": registrable,
        "detail": result,
        "visits": data.get("visits"),
        "search_share": data.get("search_share"),
        "direct_share": data.get("direct_share"),
        "keywords": data.get("keywords") or [],
        "supabase": sync_result,
    }


if __name__ == "__main__":
    import json
    import sys

    if len(sys.argv) < 2:
        print("usage: python traffic_cv.py <domain>")
        sys.exit(2)
    try:
        print(json.dumps(fetch_and_save(sys.argv[1]), ensure_ascii=False, indent=1))
    except Exception as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        sys.exit(1)
