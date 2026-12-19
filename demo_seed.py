#!/usr/bin/env python3
"""
GeoPulse Analytics 39 — Synthetic Demo Data Generator
Run `python3 demo_seed.py` to populate `data/inflow.db` with 14 days of realistic
AI/GEO referrals, search traffic, user journeys, leads, and crawler logs so every
chart, Sankey diagram, China map, funnel, and Spider Monitor view works out of the box.
"""
import hashlib
import os
import random
import sqlite3
import time
from datetime import datetime, timedelta, timezone

TZ_BJ = timezone(timedelta(hours=8))
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.environ.get("GEO_PULSE_DATA_DIR", os.path.join(BASE_DIR, "data"))
DB_PATH = os.path.join(DATA_DIR, "inflow.db")
PRIMARY_SITE = os.environ.get("GEO_PULSE_PRIMARY_SITE", "example.com")

CHANNELS = [
    ("doubao", "ai", 18),
    ("deepseek", "ai", 14),
    ("chatgpt", "ai", 9),
    ("kimi", "ai", 6),
    ("baidu", "search", 20),
    ("bing", "search", 16),
    ("google", "search", 12),
    ("wechat", "social", 14),
    ("douyin", "social", 10),
    ("direct", "direct", 15),
    ("direct_dark", "direct", 10),
]

PAGES = [
    ("/", "官网首页 · GeoPulse Demo"),
    ("/products", "核心产品与方案介绍"),
    ("/pricing", "透明定价与套餐对比"),
    ("/docs", "快速接入文档中心"),
    ("/blog", "GEO 实战专栏与案例"),
    ("/cases", "客户增长实证案例"),
    ("/about", "关于团队与资质公示"),
]

REGIONS = [
    "广东·深圳", "北京", "上海", "浙江·杭州", "湖南·长沙",
    "江苏·苏州", "四川·成都", "湖北·武汉", "河南·郑州", "福建·厦门",
    "山东·青岛", "重庆", "美国·Newark", "日本·Tokyo",
]

DEVICES = [
    ("mobile", "iPhone · Safari"),
    ("mobile", "华为/鸿蒙 · Chrome"),
    ("mobile", "小米 · 微信内置"),
    ("pc", "Windows · Edge"),
    ("pc", "Windows · Chrome"),
    ("pc", "macOS · Chrome"),
]

SPIDERS = [
    ("Mozilla/5.0 (compatible; Baiduspider-render/2.0; +http://www.baidu.com/search/spider.html)", "北京", "116.179.*.*", "pc"),
    ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/159.0.0.0 Safari/537.36 (compatible; meta-webindexer/1.1)", "Sweden·Luleå", "185.89.*.*", "pc"),
    ("YisouSpider", "浙江·杭州", "106.8.*.*", "mobile"),
    ("Sogou web spider/4.0(+http://www.sogou.com/docs/help/webmasters.htm#07)", "北京", "123.126.*.*", "pc"),
    ("Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko; compatible; bingbot/2.0; +http://www.bing.com/bingbot.htm)", "美国·Redmond", "40.77.*.*", "pc"),
    ("Mozilla/5.0 (Linux; Android 11; Oppo Reno 6) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/157.0.8103.38 Mobile Safari/537.36", "上海", "101.91.*.*", "mobile"),
    ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/146.0.0.0 Safari/537.36 DoubaoWorkVM", "北京", "110.249.*.*", "pc"),
]


def init_schema(conn):
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS events (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        ts_ms INTEGER NOT NULL,
        day_bj TEXT NOT NULL,
        hour_bj INTEGER NOT NULL,
        site TEXT NOT NULL,
        event TEXT NOT NULL,
        vid TEXT NOT NULL,
        sid TEXT NOT NULL,
        channel TEXT NOT NULL,
        channel_group TEXT NOT NULL,
        landing_path TEXT NOT NULL,
        path TEXT NOT NULL,
        referrer TEXT DEFAULT '',
        query TEXT DEFAULT '',
        device TEXT DEFAULT 'pc',
        target TEXT DEFAULT '',
        ai_link_type TEXT DEFAULT '',
        ai_doc_pos INTEGER,
        ai_inline_pos INTEGER,
        ai_doc_id TEXT DEFAULT '',
        ip_hash TEXT DEFAULT '',
        ua_short TEXT DEFAULT '',
        is_bot INTEGER DEFAULT 0,
        ip_masked TEXT DEFAULT '',
        region TEXT DEFAULT '',
        page_title TEXT DEFAULT '',
        trigger_text TEXT DEFAULT '',
        stay_sec INTEGER DEFAULT 0,
        lead_code TEXT DEFAULT ''
    );
    CREATE INDEX IF NOT EXISTS idx_events_day_site ON events(day_bj, site);
    CREATE INDEX IF NOT EXISTS idx_events_ts ON events(ts_ms);
    CREATE INDEX IF NOT EXISTS idx_events_vid ON events(vid);
    """)


def weighted_choice(items):
    total = sum(w for *_, w in items)
    r = random.uniform(0, total)
    acc = 0.0
    for item in items:
        acc += item[-1]
        if r <= acc:
            return item
    return items[-1]


def main():
    os.makedirs(DATA_DIR, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    init_schema(conn)

    now = datetime.now(TZ_BJ)
    rows = []
    random.seed(39)

    for day_offset in range(13, -1, -1):
        day_dt = (now - timedelta(days=day_offset)).replace(hour=0, minute=0, second=0, microsecond=0)
        day_str = day_dt.strftime("%Y-%m-%d")
        max_hour = now.hour if day_offset == 0 else 23
        visitor_count = random.randint(28, 55) if day_offset > 0 else max(12, int(2.5 * (max_hour + 1)))

        for i in range(visitor_count):
            ch, grp, _ = weighted_choice(CHANNELS)
            hour = random.randint(0, max_hour)
            minute = random.randint(0, 59) if not (day_offset == 0 and hour == max_hour) else random.randint(0, max(0, now.minute - 1))
            ts_dt = day_dt + timedelta(hours=hour, minutes=minute, seconds=random.randint(0, 59))
            ts_ms = int(ts_dt.timestamp() * 1000)

            vid = f"v_demo_{day_offset:02d}_{i:03d}"
            sid = f"s_{vid}"
            ip_hash = hashlib.sha256(vid.encode()).hexdigest()[:16]
            region = random.choice(REGIONS)
            device, os_br = random.choice(DEVICES)
            ip_masked = f"{random.randint(36, 222)}.{random.randint(10, 240)}.*.*"
            lead_code = f"L-{ip_hash[-4:].upper()}"

            lp, lp_title = random.choice(PAGES)
            ai_lt = "f_linkinlinenote" if ch == "doubao" else ""
            ai_pos = random.randint(1, 3) if ch == "doubao" else None

            depth = random.choices([1, 2, 3, 4], weights=[48, 28, 16, 8])[0]
            stay = 0
            for step in range(depth):
                pth, ptitle = (lp, lp_title) if step == 0 else random.choice(PAGES)
                stay += random.randint(12, 95) if step > 0 else 0
                rows.append((
                    ts_ms + step * 18000, day_str, hour, PRIMARY_SITE, "pv",
                    vid, sid, ch, grp, lp, pth,
                    f"https://{ch}.com/" if grp in ("ai", "search") else "",
                    "", device, "", ai_lt, ai_pos, 1 if ai_pos else None, "",
                    ip_hash, f"Mozilla/5.0 ({os_br})", 0, ip_masked, region,
                    ptitle, "", stay, lead_code,
                ))

            # Realistic conversion rate (~12% float_open, ~4% wecom_click)
            conv_roll = random.random()
            if conv_roll < 0.13:
                ev = "wecom_click" if conv_roll < 0.045 else "float_open"
                tgt = "wecom_general" if ev == "wecom_click" else "float_modal"
                rows.append((
                    ts_ms + depth * 20000, day_str, hour, PRIMARY_SITE, ev,
                    vid, sid, ch, grp, lp, lp, "", "", device, tgt,
                    ai_lt, ai_pos, 1 if ai_pos else None, "",
                    ip_hash, f"Mozilla/5.0 ({os_br})", 0, ip_masked, region,
                    lp_title, "立即咨询 / 免费预约演示", stay + 25, lead_code,
                ))

        # Add realistic spider crawls for each day
        spider_hits = random.randint(25, 55) if day_offset > 0 else random.randint(12, 24)
        for j in range(spider_hits):
            ua, reg, ipm, dev = random.choice(SPIDERS)
            hour = random.randint(0, max_hour)
            ts_dt = day_dt + timedelta(hours=hour, minutes=random.randint(0, 50), seconds=random.randint(0, 59))
            pth, ptitle = random.choice(PAGES)
            rows.append((
                int(ts_dt.timestamp() * 1000), day_str, hour, PRIMARY_SITE, "pv",
                f"bot_{day_offset}_{j}", f"sbot_{day_offset}_{j}", "direct", "direct",
                pth, pth, "", "", dev, "", "", None, None, "",
                f"bh{j:04d}", ua, 1, ipm, reg, ptitle, "", 0, "",
            ))

    # Add 4 live visitors in the last 15 minutes so Realtime Overview lights up immediately
    for k in range(4):
        ts_dt = now - timedelta(minutes=random.randint(1, 14), seconds=random.randint(0, 50))
        ch, grp = [("doubao", "ai"), ("deepseek", "ai"), ("baidu", "search"), ("wechat", "social")][k]
        pth, ptitle = PAGES[k % len(PAGES)]
        vid = f"v_live_{k:02d}"
        rows.append((
            int(ts_dt.timestamp() * 1000), now.strftime("%Y-%m-%d"), ts_dt.hour, PRIMARY_SITE, "pv",
            vid, f"s_{vid}", ch, grp, pth, pth, f"https://{ch}.com/", "",
            "mobile" if k % 2 == 0 else "pc", "", "f_linkinlinenote" if ch == "doubao" else "",
            1 if ch == "doubao" else None, 1 if ch == "doubao" else None, "",
            f"livehash{k}", "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/136.0",
            0, f"113.{10+k}.*.*", ["上海", "北京", "广东·深圳", "浙江·杭州"][k],
            ptitle, "", 42, f"L-LV0{k}",
        ))

    conn.executemany("""
        INSERT INTO events (
            ts_ms, day_bj, hour_bj, site, event, vid, sid, channel, channel_group,
            landing_path, path, referrer, query, device, target, ai_link_type,
            ai_doc_pos, ai_inline_pos, ai_doc_id, ip_hash, ua_short, is_bot,
            ip_masked, region, page_title, trigger_text, stay_sec, lead_code
        ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
    """, rows)
    conn.commit()
    conn.close()
    print(f"[OK] Seeded {len(rows)} demo rows into {DB_PATH} (site={PRIMARY_SITE})")


if __name__ == "__main__":
    main()
