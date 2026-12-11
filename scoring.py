# -*- coding: utf-8 -*-
"""筛选规则、评分和关键词解析。"""
import domain_utils

STATUS_LABELS = {
    "todo": "待核查",
    "candidate": "候选",
    "watch": "关注",
    "rejected": "淘汰",
}


def evaluate(site: dict, meta: dict, settings: dict, votes: int = 0) -> dict:
    """根据手动 AITDK 数据和阈值计算四项通过标记与 0-100 评分。"""
    site = site or {}
    meta = meta or {}
    reg = meta.get("manual_registration_date") or meta.get("registration_date")
    age = domain_utils.domain_age_days(reg)
    visits = site.get("monthly_visits")
    search = site.get("search_share")
    direct = site.get("direct_share")

    max_age = settings.get("max_domain_age_days", 365)
    min_visits = settings.get("min_monthly_visits", 3000)
    min_search = settings.get("min_search_share", 20)
    min_direct = settings.get("min_direct_share", 20)

    age_known = age is not None
    visits_known = visits is not None
    search_known = search is not None
    direct_known = direct is not None

    pass_age = age_known and age <= max_age
    pass_traffic = visits_known and visits >= min_visits
    pass_search = search_known and search >= min_search
    pass_direct = direct_known and direct >= min_direct

    complete = age_known and visits_known and search_known and direct_known
    passed = pass_age and pass_traffic and pass_search and pass_direct

    score = 0.0
    if visits_known:
        score += min(float(visits) / 3000.0, 10.0) / 10.0 * 30.0
    if search_known:
        score += min(max(float(search), 0.0), 100.0) / 100.0 * 25.0
    if direct_known:
        score += min(max(float(direct), 0.0), 100.0) / 100.0 * 20.0
    if age_known:
        score += max(0.0, 1.0 - float(age) / 365.0) * 15.0
    score += min(max(float(votes or 0), 0.0) / 500.0, 1.0) * 10.0

    missing = []
    if not age_known:
        missing.append("注册日期")
    if not visits_known:
        missing.append("月访问")
    if not search_known:
        missing.append("搜索占比")
    if not direct_known:
        missing.append("直访占比")

    return {
        "age_days": age,
        "registration_date": reg,
        "pass_age": pass_age,
        "pass_traffic": pass_traffic,
        "pass_search": pass_search,
        "pass_direct": pass_direct,
        "age_known": age_known,
        "visits_known": visits_known,
        "search_known": search_known,
        "direct_known": direct_known,
        "complete": complete,
        "passed": passed,
        "score": round(score, 1),
        "missing": missing,
    }


def annotate_product(product: dict, settings: dict) -> dict:
    """给 /api/products 的一条产品加上评估字段。"""
    ev = evaluate(product.get("site") or {}, product.get("meta") or {},
                  settings, product.get("votes_count") or 0)
    product.update({f"eval_{k}": v for k, v in ev.items()})
    # 常用字段直接铺平，前端好读
    product["score"] = ev["score"]
    product["passed"] = ev["passed"]
    product["complete"] = ev["complete"]
    product["pass_age"] = ev["pass_age"]
    product["pass_traffic"] = ev["pass_traffic"]
    product["pass_search"] = ev["pass_search"]
    product["pass_direct"] = ev["pass_direct"]
    product["missing"] = ev["missing"]
    return product


def annotate_candidate(row: dict, settings: dict) -> dict:
    """给 /api/candidates 的一条站点加评估字段。"""
    meta = {
        "registration_date": row.get("registration_date"),
        "manual_registration_date": row.get("manual_registration_date"),
    }
    ev = evaluate(row, meta, settings, row.get("votes_count") or 0)
    row.update(ev)
    row["status_label"] = STATUS_LABELS.get(row.get("status"), row.get("status") or "")
    return row


# ---------------------------------------------------------------- 关键词

def _split_keyword_line(line: str):
    """返回 (keyword, volume_raw, traffic_raw)。"""
    if "|" in line:
        parts = [x.strip() for x in line.split("|")]
    elif "\t" in line:
        parts = [x.strip() for x in line.split("\t")]
    elif "," in line:
        parts = [x.strip() for x in line.split(",")]
        if len(parts) >= 2 and domain_utils.parse_number(parts[1]) is None:
            # 逗号只是关键词的一部分，例如 "ai headshot, photo enhancer"
            return line.strip(), None, None
    else:
        return line.strip(), None, None
    parts = [p for p in parts if p != ""]
    if not parts:
        return "", None, None
    keyword = parts[0]
    volume = parts[1] if len(parts) > 1 else None
    traffic = parts[2] if len(parts) > 2 else None
    return keyword, volume, traffic


def parse_keywords(text: str) -> list:
    """解析 AITDK 关键词文本：每行一个关键词，可带 | 搜索量 | 流量。"""
    if not text:
        return []
    result = {}
    for raw in str(text).splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        low = line.lower()
        if "keyword" in low and ("volume" in low or "搜索量" in low):
            continue
        keyword, volume_raw, traffic_raw = _split_keyword_line(line)
        norm = domain_utils.normalize_keyword(keyword)
        if not norm:
            continue
        item = {
            "keyword": keyword.strip(),
            "keyword_norm": norm,
            "volume": domain_utils.parse_number(volume_raw),
            "traffic": domain_utils.parse_number(traffic_raw),
        }
        prev = result.get(norm)
        if prev:
            # 同一关键词出现多次时取更大的数值
            for key in ("volume", "traffic"):
                if item[key] is not None and (prev[key] is None or item[key] > prev[key]):
                    prev[key] = item[key]
        else:
            result[norm] = item
    return list(result.values())


def keywords_to_text(keywords: list) -> str:
    lines = []
    for item in keywords or []:
        parts = [item.get("keyword") or ""]
        if item.get("volume") is not None:
            parts.append(str(item["volume"]))
        if item.get("traffic") is not None:
            parts.append(str(item["traffic"]))
        lines.append(" | ".join(parts))
    return "\n".join(lines)
