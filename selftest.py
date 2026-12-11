# -*- coding: utf-8 -*-
"""无网络自检：域名解析、关键词解析、筛选边界。"""
import sys
from datetime import datetime, timedelta, timezone

import domain_utils
import scoring

failures = []


def check(name, actual, expected):
    if actual != expected:
        failures.append(f"{name}: got {actual!r}, expected {expected!r}")
        print(f"[FAIL] {name}: {actual!r} != {expected!r}")
    else:
        print(f"[ok] {name}")


def main():
    # 可注册域名
    check("sub.example.com", domain_utils.registrable_domain("sub.example.com"), "example.com")
    check("www.example.com", domain_utils.registrable_domain("https://www.example.com/a/b"), "example.com")
    check("app.foo.co.uk", domain_utils.registrable_domain("https://app.foo.co.uk/x"), "foo.co.uk")
    check("x.com.au", domain_utils.registrable_domain("https://x.com.au"), "x.com.au")
    check("github.com", domain_utils.registrable_domain("https://github.com/a/b"), "github.com")
    check("IP", domain_utils.registrable_domain("http://127.0.0.1:8787"), "")

    # 跳转链接判定
    check("PH redirect", domain_utils.is_ph_redirect("https://www.producthunt.com/r/ABC?utm=x"), True)
    check("PH product page", domain_utils.is_ph_redirect("https://www.producthunt.com/products/x"), False)

    # 数字与关键词
    check("parse 1.2K", domain_utils.parse_number("1.2K"), 1200)
    check("parse 3M", domain_utils.parse_number("3M"), 3000000)
    check("parse comma", domain_utils.parse_number("1,234"), 1234)
    kws = scoring.parse_keywords(
        "ai headshot | 1200 | 300\n"
        "lead generation, 800, 120\n"
        "photo enhancer\n"
        "photo enhancer | 50 | 10\n"
        "keyword volume\n"
    )
    by_norm = {k["keyword_norm"]: k for k in kws}
    check("keyword count", len(kws), 3)
    check("pipe volume", by_norm["ai headshot"]["volume"], 1200)
    check("comma traffic", by_norm["lead generation"]["traffic"], 120)
    check("dedupe keeps max", by_norm["photo enhancer"]["volume"], 50)
    check("header skipped", "keyword volume" in by_norm, False)

    # 筛选边界
    base = dict(settings=dict(max_domain_age_days=365, min_monthly_visits=3000,
                              min_search_share=20, min_direct_share=20))
    today = datetime.now(timezone.utc).date()
    d365 = (today - timedelta(days=365)).isoformat()
    d366 = (today - timedelta(days=366)).isoformat()
    good = dict(monthly_visits=3000, search_share=20, direct_share=20)
    ev = scoring.evaluate(good, {"registration_date": d365}, base["settings"], 100)
    check("boundary passed", ev["passed"], True)
    check("boundary complete", ev["complete"], True)
    ev366 = scoring.evaluate(good, {"registration_date": d366}, base["settings"], 100)
    check("366 days fails age", ev366["pass_age"], False)
    ev_v = scoring.evaluate(dict(good, monthly_visits=2999), {"registration_date": d365},
                            base["settings"], 0)
    check("2999 fails traffic", ev_v["pass_traffic"], False)
    ev_s = scoring.evaluate(dict(good, search_share=19.9), {"registration_date": d365},
                            base["settings"], 0)
    check("19.9 fails search", ev_s["pass_search"], False)
    ev_d = scoring.evaluate(dict(good, direct_share=19.9), {"registration_date": d365},
                            base["settings"], 0)
    check("19.9 fails direct", ev_d["pass_direct"], False)
    ev_missing = scoring.evaluate({}, {}, base["settings"], 0)
    check("missing not passed", ev_missing["passed"], False)
    check("missing list", ev_missing["missing"], ["注册日期", "月访问", "搜索占比", "直访占比"])

    if failures:
        print(f"\n{len(failures)} FAIL(s)")
        return 1
    print("\nALL PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
