# -*- coding: utf-8 -*-
"""URL / 域名 / 关键词的纯函数工具，不依赖第三方库。"""
import ipaddress
import re
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

# 常见多级公共后缀；覆盖 PH 产品绝大多数域名即可，不做完整 PSL。
MULTI_SUFFIXES = {
    "co.uk", "org.uk", "ac.uk", "gov.uk", "me.uk", "ltd.uk", "plc.uk",
    "com.au", "net.au", "org.au", "edu.au", "gov.au", "id.au",
    "co.jp", "ne.jp", "or.jp", "ac.jp", "go.jp",
    "co.kr", "or.kr", "ac.kr", "go.kr",
    "com.cn", "net.cn", "org.cn", "gov.cn", "edu.cn",
    "com.hk", "org.hk", "net.hk", "edu.hk",
    "com.tw", "org.tw", "net.tw", "edu.tw",
    "com.sg", "org.sg", "net.sg", "edu.sg",
    "com.br", "net.br", "org.br", "gov.br",
    "com.mx", "org.mx", "gob.mx",
    "com.ar", "org.ar", "net.ar",
    "co.in", "net.in", "org.in", "gen.in", "firm.in",
    "co.nz", "net.nz", "org.nz",
    "co.za", "org.za", "net.za",
    "com.tr", "org.tr", "net.tr",
    "com.sa", "com.ae", "co.il", "org.il",
    "com.ua", "com.pl", "com.ru", "co.id", "com.my", "com.ph",
    "co.th", "in.th", "co.ve", "com.co", "com.pe", "com.cl", "com.ec",
    "com.uy", "com.py", "com.bo",
}

# 不应作为 AITDK 站点的托管/商店域名（保留展示，但不进入候选）。
STORE_HOSTS = {
    "apps.apple.com", "itunes.apple.com", "play.google.com",
    "apps.microsoft.com", "chromewebstore.google.com",
    "github.com", "gitlab.com", "bitbucket.org",
    "twitter.com", "x.com", "youtube.com", "youtu.be",
    "linkedin.com", "www.linkedin.com", "discord.gg", "discord.com",
    "t.me", "telegram.me", "facebook.com", "www.facebook.com",
    "instagram.com", "www.instagram.com", "threads.net",
    "reddit.com", "www.reddit.com", "medium.com",
    "npmjs.com", "www.npmjs.com", "pypi.org",
    "huggingface.co", "vercel.com", "netlify.app",
}

PH_HOSTS = {"producthunt.com", "www.producthunt.com", "ph.co"}

TRACKING_PARAMS = {
    "utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content",
    "ref", "ref_src", "fbclid", "gclid", "mc_cid", "mc_eid", "igshid",
    "si", "s", "source",
}


def clean_url(url: str) -> str:
    """去掉跟踪参数、fragment 和尾部斜杠；无法解析时原样返回。"""
    if not url:
        return ""
    url = url.strip()
    try:
        u = urlparse(url)
        if not u.scheme:
            u = urlparse("https://" + url)
        query = [
            (k, v) for k, v in parse_qsl(u.query, keep_blank_values=True)
            if k.lower() not in TRACKING_PARAMS and not k.lower().startswith("utm_")
        ]
        path = u.path.rstrip("/") or "/"
        cleaned = urlunparse((u.scheme, u.netloc, path, u.params, urlencode(query), ""))
        return cleaned.rstrip("/") if cleaned.endswith("/") and path == "/" else cleaned
    except Exception:
        return url


def host_of(url: str) -> str:
    if not url:
        return ""
    try:
        u = urlparse(url if "://" in url else "https://" + url)
        host = (u.hostname or "").strip().lower().rstrip(".")
        return host
    except Exception:
        return ""


def is_ip_or_local(host: str) -> bool:
    if not host:
        return True
    if host in ("localhost",) or host.endswith(".local"):
        return True
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        return False


def registrable_domain(host_or_url: str) -> str:
    """返回可注册域名（近似 PSL）：app.foo.co.uk -> foo.co.uk。"""
    host = host_of(host_or_url) if "://" in host_or_url else host_or_url.strip().lower()
    host = host.rstrip(".")
    if not host or is_ip_or_local(host):
        return ""
    if host in STORE_HOSTS:
        return host
    labels = [x for x in host.split(".") if x]
    if len(labels) < 2:
        return ""
    if ".".join(labels[-2:]) in MULTI_SUFFIXES and len(labels) >= 3:
        return ".".join(labels[-3:])
    return ".".join(labels[-2:])


def is_ph_redirect(url: str) -> bool:
    host = host_of(url)
    path = urlparse(url).path if "://" in (url or "") else ""
    return host in PH_HOSTS and path.startswith("/r/")


def ph_key(url: str) -> str:
    """Product Hunt 产品唯一键：优先 /products/<slug>，否则整条 URL 去参数。"""
    if not url:
        return ""
    try:
        u = urlparse(url)
        parts = [p for p in u.path.split("/") if p]
        if len(parts) >= 2 and parts[0] == "products":
            return f"/products/{parts[1]}"
    except Exception:
        pass
    return clean_url(url)


def classify_final_url(url: str) -> str:
    """site | store | ph_page | blank。"""
    if not url or url.startswith("about:") or url.startswith("chrome:"):
        return "blank"
    host = host_of(url)
    if not host:
        return "blank"
    if host in PH_HOSTS:
        return "ph_page"
    if host in STORE_HOSTS or host.endswith(".github.io"):
        return "store"
    return "site"


def normalize_keyword(text: str) -> str:
    text = (text or "").strip().lower()
    text = re.sub(r"\s+", " ", text)
    return text.strip(" \t\r\n-|,;")


def parse_number(value) -> int | None:
    """解析 1,234 / 1.2K / 3M / 2.5B；失败返回 None。"""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return int(value)
    text = str(value).strip().replace(",", "").replace("，", "")
    if not text:
        return None
    multiplier = 1
    if text[-1:].upper() in {"K", "M", "B"}:
        multiplier = {"K": 1_000, "M": 1_000_000, "B": 1_000_000_000}[text[-1].upper()]
        text = text[:-1].strip()
    try:
        return int(round(float(text) * multiplier))
    except ValueError:
        return None


def domain_age_days(registration_date: str, today=None) -> int | None:
    """registration_date: YYYY-MM-DD 或 ISO 时间；返回天数。"""
    if not registration_date:
        return None
    from datetime import date, datetime, timezone

    text = str(registration_date).strip()
    parsed = None
    for fmt in ("%Y-%m-%d", "%Y/%m/%d"):
        try:
            parsed = datetime.strptime(text[:10], fmt).date()
            break
        except ValueError:
            continue
    if parsed is None:
        try:
            parsed = datetime.fromisoformat(text.replace("Z", "+00:00")).date()
        except ValueError:
            return None
    today = today or datetime.now(timezone.utc).date()
    return max(0, (today - parsed).days)
