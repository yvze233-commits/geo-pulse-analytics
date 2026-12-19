import os
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from realtime_engine import humanize_page_label

TZ_BJ = timezone(timedelta(hours=8))

DISGUISED_MOBILE_SPIDER_RE = re.compile(
    r"(Chrome/157\.0\.8103\.38|"
    r"MI 8 Build/OPM1\.171019\.011|"
    r"Android 11; (?:CPH2185|V2055A)\) AppleWebKit/537\.36 \(KHTML, like Gecko\) Chrome/91\.0\.4472\.101|"
    r"Android 1[012]; (?:Oppo Reno 6|Vivo X70|Xiaomi 12|Huawei P40)\))",
    re.I,
)

DISGUISED_SPIDER_IP_PREFIXES = ("101.91.110.", "27.115.124.")

CATEGORY_LABELS = {
    "search": "搜索引擎蜘蛛",
    "ai": "AI 大模型蜘蛛",
    "headless": "无头与伪装巡检",
    "other": "SEO 工具与其他",
}


def is_disguised_spider(ua, ip_raw=""):
    if ua and DISGUISED_MOBILE_SPIDER_RE.search(ua):
        return True
    if ip_raw and any(ip_raw.startswith(pfx) for pfx in DISGUISED_SPIDER_IP_PREFIXES):
        # Known Shanghai headless QA/security-check C-blocks when paired with Android Chrome UA
        if ua and "Android" in ua and "MicroMessenger" not in ua:
            return True
    return False


def classify_spider(ua, ip_masked=""):
    u = ua or ""
    ul = u.lower()
    if "baiduspider" in ul:
        return "百度渲染蜘蛛 (Baiduspider)", "search"
    if "bingbot" in ul or "bingpreview" in ul:
        return "必应蜘蛛 (Bingbot)", "search"
    if "sogou" in ul:
        return "搜狗蜘蛛 (Sogou)", "search"
    if "yisouspider" in ul:
        return "夸克/神马蜘蛛 (YisouSpider)", "search"
    if "360spider" in ul:
        return "360 搜索蜘蛛 (360Spider)", "search"
    if "googlebot" in ul or "iphone os 9_1" in ul and "safari/601.1 (compa" in ul:
        return "谷歌移动渲染蜘蛛 (Googlebot)", "search"
    if "bytespider" in ul or "toutiaospider" in ul or "doubaoworkvm" in ul:
        return "豆包/字节蜘蛛 (Bytespider)", "ai"
    if "deepseek" in ul:
        return "DeepSeek 蜘蛛 (DeepSeekBot)", "ai"
    if "gptbot" in ul or "oai-searchbot" in ul or "chatgpt-user" in ul:
        return "OpenAI / ChatGPT 蜘蛛", "ai"
    if "claudebot" in ul or "perplexitybot" in ul:
        return "Claude / Perplexity 蜘蛛", "ai"
    if "meta-webindexer" in ul or "meta-externalagent" in ul or "meta-webi" in ul or "(compatible; m" in ul:
        return "Meta AI 索引蜘蛛 (Meta-WebIndexer)", "ai"
    if DISGUISED_MOBILE_SPIDER_RE.search(u):
        return "上海/郑州伪装手机巡检蜘蛛", "headless"
    if "headlesschrome" in ul or "headless" in ul:
        return "HeadlessChrome 无头渲染", "headless"
    if "lightpanda" in ul:
        return "Lightpanda 无头浏览器", "headless"
    if "ahrefsbot" in ul or "semrush" in ul or "dotbot" in ul or "mj12" in ul:
        return "Ahrefs / SEO 外链工具蜘蛛", "other"
    if "petalbot" in ul:
        return "华为花瓣搜索蜘蛛 (PetalBot)", "search"
    return "其他爬虫 / 扫描脚本", "other"


def _range_bounds(range_key):
    now_bj = datetime.now(TZ_BJ)
    today_str = now_bj.strftime("%Y-%m-%d")
    if range_key == "today":
        return today_str, today_str, True
    if range_key == "yesterday":
        y = (now_bj - timedelta(days=1)).strftime("%Y-%m-%d")
        return y, y, True
    if range_key == "30d":
        s = (now_bj - timedelta(days=29)).strftime("%Y-%m-%d")
        return s, today_str, False
    if range_key == "all":
        return "2020-01-01", today_str, False
    # default 7d
    s = (now_bj - timedelta(days=6)).strftime("%Y-%m-%d")
    return s, today_str, False


def query_spider_monitor(db_path, range_key="7d", site_filter=None):
    site_filter = site_filter or os.environ.get("GEO_PULSE_PRIMARY_SITE", "example.com")
    start_day, end_day, is_hourly = _range_bounds(range_key)
    today_str = datetime.now(TZ_BJ).strftime("%Y-%m-%d")
    now_hour = datetime.now(TZ_BJ).hour

    conn = sqlite3.connect(db_path, timeout=10)
    conn.row_factory = sqlite3.Row
    try:
        where_site = "" if site_filter == "all" else " AND site = ?"
        params = [start_day, end_day] + ([] if site_filter == "all" else [site_filter])

        rows = conn.execute(
            f"""
            SELECT id, ts_ms, day_bj, hour_bj, site, path, page_title, region, ip_masked, device, ua_short
            FROM events
            WHERE is_bot = 1 AND day_bj >= ? AND day_bj <= ?{where_site}
            ORDER BY ts_ms DESC
            """,
            params,
        ).fetchall()

        today_params = [today_str] + ([] if site_filter == "all" else [site_filter])
        today_hits = conn.execute(
            f"SELECT COUNT(*) FROM events WHERE is_bot = 1 AND day_bj = ?{where_site}",
            today_params,
        ).fetchone()[0]
    finally:
        conn.close()

    total_hits = len(rows)
    cat_counts = {"search": 0, "ai": 0, "headless": 0, "other": 0}
    spider_agg = {}
    page_agg = {}
    trend_buckets = {}
    logs = []

    if is_hourly:
        max_h = now_hour if range_key == "today" else 23
        for h in range(0, max_h + 1):
            k = f"{h:02d}:00"
            trend_buckets[k] = {"label": k, "search": 0, "ai": 0, "headless": 0, "other": 0, "total": 0}
    else:
        if range_key == "all":
            days_in = sorted({r["day_bj"] for r in rows})
            for d in days_in:
                trend_buckets[d] = {"label": d[5:], "search": 0, "ai": 0, "headless": 0, "other": 0, "total": 0}
        else:
            d0 = datetime.strptime(start_day, "%Y-%m-%d")
            d1 = datetime.strptime(end_day, "%Y-%m-%d")
            cur = d0
            while cur <= d1:
                ds = cur.strftime("%Y-%m-%d")
                trend_buckets[ds] = {"label": ds[5:], "search": 0, "ai": 0, "headless": 0, "other": 0, "total": 0}
                cur += timedelta(days=1)

    for r in rows:
        ua = r["ua_short"] or ""
        ipm = r["ip_masked"] or ""
        sname, cat = classify_spider(ua, ipm)
        cat_counts[cat] = cat_counts.get(cat, 0) + 1

        path = r["path"] or "/"
        ptitle = r["page_title"] or ""
        plabel = humanize_page_label(path, ptitle)
        dt_str = datetime.fromtimestamp((r["ts_ms"] or 0) / 1000.0, TZ_BJ).strftime("%m-%d %H:%M:%S")

        # Trend bucket
        bkey = f"{int(r['hour_bj'] or 0):02d}:00" if is_hourly else (r["day_bj"] or "")
        if bkey not in trend_buckets:
            trend_buckets[bkey] = {
                "label": bkey if is_hourly else bkey[5:],
                "search": 0, "ai": 0, "headless": 0, "other": 0, "total": 0,
            }
        trend_buckets[bkey][cat] += 1
        trend_buckets[bkey]["total"] += 1

        # By spider
        sp = spider_agg.setdefault(sname, {
            "name": sname,
            "category": cat,
            "categoryLabel": CATEGORY_LABELS.get(cat, cat),
            "hits": 0,
            "pages": {},
            "paths": set(),
            "lastSeen": dt_str,
        })
        sp["hits"] += 1
        sp["pages"][plabel] = sp["pages"].get(plabel, 0) + 1
        sp["paths"].add(path)

        # By page
        pg = page_agg.setdefault(path, {
            "path": path,
            "label": plabel,
            "hits": 0,
            "spiders": {},
            "lastSeen": dt_str,
        })
        pg["hits"] += 1
        pg["spiders"][sname] = pg["spiders"].get(sname, 0) + 1

        if len(logs) < 400:
            logs.append({
                "time": dt_str,
                "spiderName": sname,
                "category": cat,
                "categoryLabel": CATEGORY_LABELS.get(cat, cat),
                "path": path,
                "pageLabel": plabel,
                "region": r["region"] or "未知",
                "ipMasked": ipm or "-",
                "device": r["device"] or "pc",
                "uaShort": ua,
            })

    by_spider = []
    for sp in sorted(spider_agg.values(), key=lambda x: -x["hits"]):
        top_pg = max(sp["pages"].items(), key=lambda kv: kv[1])[0] if sp["pages"] else "/"
        by_spider.append({
            "name": sp["name"],
            "category": sp["category"],
            "categoryLabel": sp["categoryLabel"],
            "hits": sp["hits"],
            "uniquePages": len(sp["paths"]),
            "share": round(sp["hits"] * 100.0 / total_hits, 1) if total_hits else 0.0,
            "topPage": top_pg,
            "lastSeen": sp["lastSeen"],
        })

    by_page = []
    for pg in sorted(page_agg.values(), key=lambda x: -x["hits"])[:120]:
        top_spiders = [k for k, _ in sorted(pg["spiders"].items(), key=lambda kv: -kv[1])[:4]]
        by_page.append({
            "path": pg["path"],
            "label": pg["label"],
            "hits": pg["hits"],
            "spiderCount": len(pg["spiders"]),
            "spidersText": "、".join(s.split(" (")[0] for s in top_spiders),
            "lastSeen": pg["lastSeen"],
        })

    trend = [trend_buckets[k] for k in sorted(trend_buckets.keys())]

    return {
        "ok": True,
        "range": range_key,
        "site": site_filter,
        "startDay": start_day,
        "endDay": end_day,
        "summary": {
            "totalHits": total_hits,
            "uniquePages": len(page_agg),
            "spiderTypes": len(spider_agg),
            "searchHits": cat_counts["search"],
            "aiHits": cat_counts["ai"],
            "headlessHits": cat_counts["headless"],
            "otherHits": cat_counts["other"],
            "todayHits": today_hits,
        },
        "trend": trend,
        "bySpider": by_spider,
        "byPage": by_page,
        "logs": logs,
    }
