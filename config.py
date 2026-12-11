# -*- coding: utf-8 -*-
"""项目配置、路径和 .env 读取。

设计原则：
- 敏感信息（Product Hunt token）只放 .env 或环境变量，不写进代码。
- 用户可改的阈值/调度放 config.json，方便查看和备份。
- 所有路径都基于本文件所在目录，项目可以整体移动。
"""
import json
import os
import tempfile
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
RAW_DIR = DATA_DIR / "raw"
CACHE_DIR = DATA_DIR / "cache"
LOGS_DIR = BASE_DIR / "logs"
DB_PATH = DATA_DIR / "app.db"
CONFIG_PATH = BASE_DIR / "config.json"
ENV_PATH = BASE_DIR / ".env"

DEFAULTS = {
    # 三条筛选规则（可在设置页修改）
    "max_domain_age_days": 365,
    "min_monthly_visits": 3000,
    "min_search_share": 20.0,
    "min_direct_share": 20.0,
    # 抓取
    "featured_only": True,
    "max_resolve_per_run": 50,
    "prefer_search": False,
    "auto_resolve": False,
    "bsk_settle_seconds": 2.0,
    # 调度
    "schedule_enabled": True,
    "schedule_time": "08:05",
    # 服务
    "server_port": 8787,
    # 网络
    "rdap_concurrency": 4,
    "ph_proxy": "",
}


def ensure_dirs():
    for d in (DATA_DIR, RAW_DIR, CACHE_DIR, LOGS_DIR):
        d.mkdir(parents=True, exist_ok=True)


def load_env(path: Path = ENV_PATH) -> dict:
    """读取 .env；已有环境变量优先，不覆盖。"""
    values = {}
    if not path.exists():
        return values
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return values
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key:
            values[key] = value
            os.environ.setdefault(key, value)
    return values


def load_config() -> dict:
    """读取 config.json，缺失时用默认值创建。"""
    cfg = dict(DEFAULTS)
    if CONFIG_PATH.exists():
        try:
            raw = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                cfg.update(raw)
        except (OSError, ValueError):
            # 配置损坏时保留默认值，不阻塞启动
            pass
    else:
        try:
            save_config(cfg)
        except OSError:
            pass
    return cfg


def validate_config(cfg: dict) -> dict:
    """把用户输入收敛到合理范围，非法值抛 ValueError。"""
    out = dict(DEFAULTS)
    out.update(cfg or {})

    def num(key, lo, hi, cast):
        try:
            value = cast(out[key])
        except (TypeError, ValueError):
            raise ValueError(f"{key} 不是有效数字")
        if value < lo or value > hi:
            raise ValueError(f"{key} 需要在 {lo} 到 {hi} 之间")
        out[key] = value

    num("max_domain_age_days", 1, 3650, int)
    num("min_monthly_visits", 0, 100_000_000, int)
    num("min_search_share", 0, 100, float)
    num("min_direct_share", 0, 100, float)
    num("max_resolve_per_run", 0, 500, int)
    num("bsk_settle_seconds", 0, 30, float)
    num("server_port", 1024, 65535, int)
    num("rdap_concurrency", 1, 12, int)
    out["featured_only"] = bool(out.get("featured_only", True))
    out["prefer_search"] = bool(out.get("prefer_search", False))
    out["auto_resolve"] = bool(out.get("auto_resolve", False))
    out["schedule_enabled"] = bool(out.get("schedule_enabled", True))
    out["ph_proxy"] = str(out.get("ph_proxy") or "").strip()

    schedule_time = str(out.get("schedule_time") or "08:05")
    try:
        hh, mm = schedule_time.split(":")
        if not (0 <= int(hh) <= 23 and 0 <= int(mm) <= 59):
            raise ValueError
    except (ValueError, AttributeError):
        raise ValueError("schedule_time 需要是 HH:MM")
    out["schedule_time"] = f"{int(hh):02d}:{int(mm):02d}"
    return out


def save_config(cfg: dict) -> dict:
    cfg = validate_config(cfg)
    ensure_dirs()
    tmp = tempfile.NamedTemporaryFile(
        "w", encoding="utf-8", dir=str(BASE_DIR), delete=False, suffix=".tmp"
    )
    try:
        json.dump(cfg, tmp, ensure_ascii=False, indent=2)
        tmp.write("\n")
        tmp.close()
        os.replace(tmp.name, CONFIG_PATH)
    finally:
        if os.path.exists(tmp.name):
            try:
                os.unlink(tmp.name)
            except OSError:
                pass
    return cfg


def get_secret(name: str, default: str = "") -> str:
    value = os.environ.get(name)
    if value:
        return value
    load_env()
    return os.environ.get(name, default)


def get_proxy() -> str:
    cfg = load_config()
    return (
        cfg.get("ph_proxy")
        or os.environ.get("HTTPS_PROXY")
        or os.environ.get("https_proxy")
        or os.environ.get("HTTP_PROXY")
        or os.environ.get("http_proxy")
        or ""
    )


def proxy_handler():
    """给 urllib 用；没有代理时返回 None。"""
    proxy = get_proxy()
    if not proxy:
        return None
    import urllib.request

    return urllib.request.ProxyHandler({"http": proxy, "https": proxy})


def opener_with_proxy():
    """构建 urllib opener（自动带系统/配置代理）。"""
    import urllib.request

    handler = proxy_handler()
    if handler is None:
        return urllib.request.build_opener()
    return urllib.request.build_opener(handler)


if __name__ == "__main__":
    ensure_dirs()
    load_env()
    cfg = load_config()
    print("BASE_DIR:", BASE_DIR)
    print("DB_PATH:", DB_PATH)
    print("config:", json.dumps(cfg, ensure_ascii=False, indent=2))
    print("PRODUCTHUNT_TOKEN:", "已配置" if get_secret("PRODUCTHUNT_TOKEN") else "未配置")
