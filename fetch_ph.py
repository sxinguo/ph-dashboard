# -*- coding: utf-8 -*-
"""Product Hunt GraphQL 抓取 + 幂等入库。

用法：
  python fetch_ph.py                 # 抓 UTC 昨天（featured）
  python fetch_ph.py --date 2026-12-10
  python fetch_ph.py --all           # 不筛 featured（约 2000+/天，慎用）
"""
import json
import sys
import time
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta, timezone

import config
import db
import domain_utils

API = "https://api.producthunt.com/v2/api/graphql"

QUERY = """
query($after: DateTime, $before: DateTime, $cursor: String) {
  posts(postedAfter: $after, postedBefore: $before, first: 20, after: $cursor,
        %s order: NEWEST) {
    totalCount
    edges {
      node {
        id
        name
        tagline
        votesCount
        commentsCount
        website
        url
        createdAt
        featuredAt
        topics(first: 5) { nodes { name } }
        productLinks { url type }
      }
    }
    pageInfo { hasNextPage endCursor }
  }
}
"""


def _query(featured_only: bool) -> str:
    return QUERY % ("featured: true," if featured_only else "")


def gql(query: str, variables: dict, token: str) -> dict:
    body = json.dumps({"query": query, "variables": variables}).encode("utf-8")
    opener = config.opener_with_proxy()
    last_error = None
    for attempt in range(1, 4):
        req = urllib.request.Request(
            API, data=body, method="POST",
            headers={
                "Content-Type": "application/json",
                "Accept": "application/json",
                "Authorization": f"Bearer {token}",
                "User-Agent": "ph-dashboard/1.0",
            },
        )
        try:
            with opener.open(req, timeout=35) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
            if data.get("errors"):
                raise RuntimeError(json.dumps(data["errors"], ensure_ascii=False)[:800])
            return data
        except urllib.error.HTTPError as exc:
            if exc.code == 429:
                try:
                    reset = int(exc.headers.get("x-rate-limit-reset") or 60)
                except (TypeError, ValueError):
                    reset = 60
                wait = min(max(reset + 5, 10), 900)
                print(f"  [429 限流] 等待 {wait} 秒后重试...", flush=True)
                time.sleep(wait)
                continue
            last_error = f"HTTP {exc.code}: {exc.reason}"
            if exc.code >= 500 and attempt < 3:
                time.sleep(3 * attempt)
                continue
            raise RuntimeError(last_error)
        except Exception as exc:  # TLS/超时/连接
            last_error = f"{type(exc).__name__}: {exc}"
            if attempt < 3:
                time.sleep(2 * attempt)
                continue
            raise RuntimeError(last_error)
    raise RuntimeError(last_error or "Product Hunt API 请求失败")


def default_day() -> str:
    return (datetime.now(timezone.utc).date() - timedelta(days=1)).isoformat()


def fetch_day(day: str, featured_only: bool = True, token: str = None,
              verbose: bool = True) -> dict:
    """拉取某天（UTC）产品并写库；返回统计。"""
    config.ensure_dirs()
    db.init_db()
    token = token or config.get_secret("PRODUCTHUNT_TOKEN")
    if not token:
        raise RuntimeError(
            "未配置 PRODUCTHUNT_TOKEN。请复制 .env.example 为 .env 并填入 token。"
        )
    after, before = f"{day}T00:00:00Z", f"{day}T23:59:59Z"
    query = _query(featured_only)
    cursor = None
    pages = 0
    total = None
    nodes = []
    fetched_at = db.now_iso()
    while True:
        variables = {"after": after, "before": before, "cursor": cursor}
        data = gql(query, variables, token)
        posts = data.get("data", {}).get("posts")
        if not posts:
            raise RuntimeError("Product Hunt 返回结构异常：缺少 posts")
        total = posts.get("totalCount")
        page_nodes = [edge["node"] for edge in posts.get("edges") or []]
        nodes.extend(page_nodes)
        pages += 1
        with db.connect() as conn:
            conn.execute(
                "INSERT INTO fetch_state(day, cursor, pages, total, done, updated_at) "
                "VALUES(?,?,?,?,?,?) ON CONFLICT(day) DO UPDATE SET "
                "cursor=excluded.cursor, pages=excluded.pages, total=excluded.total, "
                "done=excluded.done, updated_at=excluded.updated_at",
                (day, posts.get("pageInfo", {}).get("endCursor"), pages, total,
                 0 if posts.get("pageInfo", {}).get("hasNextPage") else 1, fetched_at),
            )
        if verbose:
            print(f"第 {pages} 页：累计 {len(nodes)}/{total}", flush=True)
        if not posts.get("pageInfo", {}).get("hasNextPage"):
            break
        cursor = posts["pageInfo"]["endCursor"]

    # 原始归档
    raw_path = config.RAW_DIR / f"ph_{day}.json"
    raw_path.write_text(
        json.dumps(
            {"date": day, "total": total, "featured_only": featured_only,
             "fetched_at": fetched_at, "posts": nodes},
            ensure_ascii=False, indent=1,
        ),
        encoding="utf-8",
    )

    count = 0
    for node in nodes:
        node = dict(node)
        node["_featured"] = bool(featured_only or node.get("featuredAt"))
        product = db.normalize_product(node, day, fetched_at)
        db.upsert_product(product)
        count += 1

    # 兼容旧版：写 data/ph_<day>.json（旧自动化仍可读；已解析域名从 DB 回填）
    legacy_posts = []
    for node in nodes:
        item = dict(node)
        key = domain_utils.ph_key(item.get("url") or "")
        existing = db.get_product(ph_key=key) if key else None
        item["real_website"] = (existing or {}).get("real_url") or "(未解析)"
        legacy_posts.append(item)
    legacy = config.DATA_DIR / f"ph_{day}.json"
    legacy.write_text(
        json.dumps(
            {"date": day, "total": total, "posts": legacy_posts},
            ensure_ascii=False, indent=1,
        ),
        encoding="utf-8",
    )

    return {"day": day, "total": total, "fetched": count, "pages": pages,
            "featured_only": featured_only, "raw": str(raw_path)}


def main():
    import argparse

    parser = argparse.ArgumentParser(description="抓取 Product Hunt 每日产品")
    parser.add_argument("--date", help="UTC 日期 YYYY-MM-DD，默认昨天")
    parser.add_argument("--daily", action="store_true", help="等价于默认昨天")
    parser.add_argument("--all", action="store_true", help="不筛 featured（可能 2000+ 条）")
    parser.add_argument("--featured", action="store_true", help="只抓 featured（默认）")
    args = parser.parse_args()
    day = args.date or default_day()
    cfg = config.load_config()
    featured_only = not args.all if (args.all or args.featured) else cfg.get("featured_only", True)
    try:
        stats = fetch_day(day, featured_only=bool(featured_only))
    except Exception as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        sys.exit(2)
    print(json.dumps(stats, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
