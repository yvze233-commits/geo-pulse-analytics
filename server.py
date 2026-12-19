#!/usr/bin/env python3
"""
GeoPulse Analytics v1.0 — Self-Hosted GEO, GA4 & AI Crawler Intelligence
Clean Executive Edition:
- Global test-traffic exclusion across KPIs, trends, channels, landing pages & leads
- Human-readable Chinese page/trail labels + course SKU decoding
- Offline ip2region_v4.xdb (0.06ms IP-to-city) + pconline prefecture fallback
- Per-visitor deduplicated sales leads + status funnel + persistent marks
"""
import base64
import csv
import hashlib
import io
import ipaddress
import json
import os
import re
import socket
import sqlite3
import subprocess
import tempfile
import struct
import threading
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlparse
from ga4_bridge import (
    backfill_today_to_ga4,
    enqueue_cy7_event_to_ga4,
    fetch_ga4_dashboard,
    get_ga4_config,
    init_ga4_bridge,
    send_mp_event_sync,
    update_ga4_config,
)
from realtime_engine import fetch_realtime_overview, query_user_tech_intel
from spiders_engine import is_disguised_spider, query_spider_monitor
from analytics_engine import query_ga4_analytics_suite

def _load_dotenv_if_present():
    env_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
    if not os.path.exists(env_path):
        return
    try:
        with open(env_path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                k = k.strip()
                v = v.strip().strip('"').strip("'")
                if k and k not in os.environ:
                    os.environ[k] = v
    except Exception:
        pass

_load_dotenv_if_present()


HOST = os.environ.get("GEO_PULSE_HOST", os.environ.get("CY7_HOST", "127.0.0.1"))
PORT = int(os.environ.get("GEO_PULSE_PORT", os.environ.get("CY7_PORT", "8790")))
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.join(BASE_DIR, "static")
DATA_DIR = os.environ.get("GEO_PULSE_DATA_DIR", os.environ.get("CY7_DATA_DIR", os.path.join(BASE_DIR, "data")))
DB_PATH = os.path.join(DATA_DIR, "inflow.db")
XDB_PATH = os.environ.get("GEO_PULSE_XDB_PATH", os.environ.get("CY7_XDB_PATH", os.path.join(DATA_DIR, "ip2region_v4.xdb")))
GSC_KEY_PATH = os.environ.get("GEO_PULSE_GSC_KEY_PATH", os.environ.get("CY7_GSC_KEY_PATH", os.path.join(DATA_DIR, "google-service-account.json")))
PRIMARY_SITE = os.environ.get("GEO_PULSE_PRIMARY_SITE", "example.com")
STAGING_SITE = os.environ.get("GEO_PULSE_STAGING_SITE", "staging.example.com")
INTERNAL_DOMAINS = [x.strip().lower() for x in os.environ.get("GEO_PULSE_INTERNAL_DOMAINS", PRIMARY_SITE).split(",") if x.strip()]
PAY_RETURN_HOST = os.environ.get("GEO_PULSE_PAY_HOST", "").strip().lower()
GSC_SITE_URL = os.environ.get("GEO_PULSE_GSC_SITE_URL", f"https://{PRIMARY_SITE}/")
BRAND_KEYWORDS_RE = re.compile(os.environ.get("GEO_PULSE_BRAND_RE", r"geopulse|example"), re.I)
GSC_CACHE_PATH = os.path.join(DATA_DIR, "gsc_keywords_cache.json")
GSC_CACHE_TTL = 7200
GSC_LOCK = threading.Lock()
STATS_CACHE = {}
STATS_CACHE_TTL = 30.0
STATS_CACHE_LOCK = threading.Lock()


def invalidate_stats_cache():
    with STATS_CACHE_LOCK:
        STATS_CACHE.clear()


def query_stats_cached_bytes(range_key="7d", site_filter=PRIMARY_SITE, exclude_test=True):
    key = (range_key, site_filter, bool(exclude_test))
    now = time.time()
    with STATS_CACHE_LOCK:
        hit = STATS_CACHE.get(key)
        if hit and (now - hit[0]) < STATS_CACHE_TTL:
            return hit[1]
    data = query_stats(range_key, site_filter, exclude_test=exclude_test)
    body = json.dumps(data, ensure_ascii=False).encode("utf-8")
    with STATS_CACHE_LOCK:
        STATS_CACHE[key] = (time.time(), body)
        if len(STATS_CACHE) > 32:
            STATS_CACHE.clear()
    return body
_cl_pat = os.environ.get("GEO_PULSE_CLASSROOM_RE", "").strip()
BLOCKED_CLASSROOM_RE = re.compile(_cl_pat, re.I) if _cl_pat else None
PASSCODE = os.environ.get("GEO_PULSE_PASSCODE", os.environ.get("CY7_PASSCODE", "demo2026"))
SALT = os.environ.get("GEO_PULSE_SALT", os.environ.get("CY7_SALT", "change-me-in-production-salt"))
AUTH_TOKEN = hashlib.sha256(f"{PASSCODE}:{SALT}".encode("utf-8")).hexdigest()

TZ_BJ = timezone(timedelta(hours=8))

CHANNEL_LABELS = {
    "doubao": "豆包 AI",
    "deepseek": "DeepSeek",
    "kimi": "Kimi",
    "yuanbao": "腾讯元宝",
    "chatgpt": "ChatGPT",
    "perplexity": "Perplexity",
    "metaso": "秘塔搜索",
    "wenxin": "文心一言",
    "tongyi": "通义千问",
    "chatglm": "智谱清言",
    "claude": "Claude",
    "gemini": "Gemini",
    "grok": "Grok",
    "google": "谷歌搜索",
    "baidu": "百度搜索",
    "bing": "必应搜索",
    "sogou": "搜狗搜索",
    "toutiao": "头条搜索",
    "so360": "360 搜索",
    "quark": "夸克/神马",
    "wechat": "微信生态",
    "zhihu": "知乎",
    "xiaohongshu": "小红书",
    "douyin": "抖音",
    "bilibili": "B 站",
    "uc": "UC 浏览器",
    "qq": "QQ 内置",
    "weibo": "微博",
    "pay_return": "收银台回访",
    "classroom_return": "直播间回流",
    "direct": "品牌直达",
    "direct_dark": "深页暗流量",
    "referral": "其他外链",
}

COUNTRY_ZH = {
    "United States": "美国",
    "Japan": "日本",
    "South Korea": "韩国",
    "Korea": "韩国",
    "Germany": "德国",
    "France": "法国",
    "United Kingdom": "英国",
    "Singapore": "新加坡",
    "Canada": "加拿大",
    "Australia": "澳大利亚",
    "Hong Kong": "中国香港",
    "Taiwan": "中国台湾",
    "Macau": "中国澳门",
    "Malaysia": "马来西亚",
    "Thailand": "泰国",
    "Russia": "俄罗斯",
    "Netherlands": "荷兰",
}

COURSE_SKU_MAP = {
    "38": "日语 0-N1 萃学班 (¥8,680)",
    "39": "日语 0-N2 进阶班 (¥6,480)",
    "55": "日语 0-N3 实用班 (¥3,680)",
    "60": "日语 0-N4 基础班 (¥3,000)",
    "61": "日语 0-N5 入门班 (¥2,000)",
    "57": "韩语 0-T6 明星班 (¥8,280)",
    "58": "韩语 0-T4 中阶班 (¥6,080)",
    "59": "韩语 0-T2 初阶班 (¥3,280)",
}

LEAD_STATUS_LABELS = {
    "pending": "待核对",
    "confirmed": "已认领(我的客户)",
    "converted": "已报名成交",
    "test": "内部测试",
}

PATH_SHORT_LABELS = [
    ("/course/jp-0-n1", "日语 0-N1 班"),
    ("/course/jp-0-n2", "日语 0-N2 班"),
    ("/course/gaokao-jp", "高考/考研日语"),
    ("/course/kr-0-topik6", "韩语 0-T6 班"),
    ("/study/japan", "日本留学专题"),
    ("/study/korea", "韩国留学专题"),
    ("/tools/50yin", "五十音点读表"),
    ("/tools/40yin", "四十音点读表"),
    ("/products", "核心产品"),
    ("/pricing", "定价方案"),
    ("/docs", "文档中心"),
    ("/blog", "博客专栏"),
    ("/cases", "客户案例"),
    ("/global", "全球留学"),
    ("/course", "课程购买"),
    ("/about", "关于我们"),
    ("/faculty", "师资团队"),
    ("/results", "学员实证墙"),
    ("/complaint", "服务投诉"),
    ("/feedback", "服务投诉"),
    ("/app", "APP 下载"),
    ("/news/curriculum", "课程攻略"),
    ("/news/guides", "考情指南"),
    ("/news/faculty", "师资专访"),
    ("/news/qualifications", "资质核验"),
    ("/news/stories", "学员案例"),
    ("/news/accredited", "媒体认证"),
    ("/news", "资讯中心"),
    ("/sitemap.html", "全站地图"),
]

BOT_RE = re.compile(
    r"(bot|spider|crawler|slurp|mediapartners|lightpanda|headlesschrome|headless|phantomjs|selenium|playwright|puppeteer|"
    r"lighthouse|pingdom|uptime|curl/|wget/|python-requests|go-http-client|axios/|node-fetch|okhttp|libwww|java/|"
    r"scrapy|zgrab|censys|shodan|ahrefs|semrush|mj12|dotbot|petalbot|bytespider|gptbot|claudebot|oai-searchbot|perplexitybot|"
    r"bingpreview|facebookexternalhit|twitterbot|slackbot|discordbot|telegrambot)",
    re.I,
)
SPAM_REF_RE = re.compile(r"^http://m\.baidu\.com/s\?wd=[a-z]{4,16}[0-9]{1,4}[a-z]{1,4}$", re.I)

DB_LOCK = threading.Lock()
GEO_MEM_CACHE = {}
GEO_INFLIGHT = set()
GEO_LOCK = threading.Lock()


class XdbV4Searcher:
    HEADER_LEN = 256
    VECTOR_COLS = 256
    VECTOR_SIZE = 8
    SEG_SIZE = 14

    def __init__(self, path):
        self.buf = None
        if path and os.path.isfile(path):
            try:
                with open(path, "rb") as f:
                    self.buf = f.read()
            except Exception:
                self.buf = None

    def search_raw(self, ip_str):
        if not self.buf or not ip_str or "." not in ip_str:
            return ""
        try:
            ip = struct.unpack("!I", socket.inet_aton(ip_str))[0]
        except OSError:
            return ""
        il0 = (ip >> 24) & 0xFF
        il1 = (ip >> 16) & 0xFF
        idx = self.HEADER_LEN + il0 * self.VECTOR_COLS * self.VECTOR_SIZE + il1 * self.VECTOR_SIZE
        if idx + 8 > len(self.buf):
            return ""
        s_ptr, e_ptr = struct.unpack_from("<II", self.buf, idx)
        if s_ptr == 0 or e_ptr == 0:
            return ""
        l, h = 0, (e_ptr - s_ptr) // self.SEG_SIZE
        while l <= h:
            m = (l + h) >> 1
            p = s_ptr + m * self.SEG_SIZE
            sip, eip, dlen, dptr = struct.unpack_from("<IIHI", self.buf, p)
            if ip < sip:
                h = m - 1
            elif ip > eip:
                l = m + 1
            else:
                return self.buf[dptr : dptr + dlen].decode("utf-8", errors="ignore")
        return ""

    def search_region(self, ip_str):
        raw = self.search_raw(ip_str)
        if not raw:
            return "", False
        parts = [p.strip() for p in raw.split("|")]
        country = parts[0] if len(parts) > 0 and parts[0] != "0" else ""
        prov = parts[1] if len(parts) > 1 and parts[1] != "0" else ""
        city = parts[2] if len(parts) > 2 and parts[2] != "0" else ""
        isp = parts[3] if len(parts) > 3 and parts[3] != "0" else ""

        def clean_cn(s):
            return (
                s.replace("省", "")
                .replace("市", "")
                .replace("壮族自治区", "")
                .replace("回族自治区", "")
                .replace("维吾尔自治区", "")
                .replace("自治区", "")
                .replace("特别行政区", "")
                .strip()
            )

        if country == "中国":
            p_c = clean_cn(prov)
            c_c = clean_cn(city)
            if p_c and c_c:
                return (p_c if p_c == c_c else f"{p_c}·{c_c}"), True
            if p_c or c_c:
                return (p_c or c_c), True
            return (f"中国·{isp}" if isp else "中国"), False

        if country:
            c_zh = COUNTRY_ZH.get(country, country)
            sub = city or prov
            if sub:
                return f"{c_zh}·{sub}", True
            return c_zh, True
        return "", False


XDB = XdbV4Searcher(XDB_PATH)


CITY_ZH = {
    "Tokyo": "东京",
    "Osaka": "大阪",
    "Toyama": "富山",
    "Nagoya": "名古屋",
    "Kyoto": "京都",
    "Fukuoka": "福冈",
    "Seoul": "首尔",
    "Busan": "釜山",
    "Incheon": "仁川",
    "Edinburgh": "爱丁堡",
    "London": "伦敦",
    "Washington, D.C.": "华盛顿",
    "New York": "纽约",
    "Los Angeles": "洛杉矶",
    "San Francisco": "旧金山",
    "Overland Park": "堪萨斯",
    "The Dalles": "达尔斯",
    "Putrajaya": "布城",
    "Kuala Lumpur": "吉隆坡",
    "Singapore": "新加坡",
    "Sydney": "悉尼",
    "Melbourne": "墨尔本",
    "Toronto": "多伦多",
    "Vancouver": "温哥华",
    "Paris": "巴黎",
    "Berlin": "柏林",
    "Munich": "慕尼黑",
    "Frankfurt": "法兰克福",
}


def normalize_region_display(reg):
    if not reg:
        return ""
    if reg == "湖南·青园":
        return "湖南·长沙"
    out = reg
    for en, zh in COUNTRY_ZH.items():
        if out.startswith(en + "·"):
            out = zh + out[len(en):]
            break
        if out == en:
            return zh
    if "·" in out:
        p1, p2 = out.split("·", 1)
        if p2 in CITY_ZH:
            out = f"{p1}·{CITY_ZH[p2]}"
    return out


def get_db():
    os.makedirs(DATA_DIR, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=15, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with DB_LOCK:
        conn = get_db()
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        conn.execute(
            """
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
                os_browser TEXT DEFAULT '',
                stay_sec INTEGER DEFAULT 0,
                lead_code TEXT DEFAULT ''
            );
            """
        )
        existing_cols = {r["name"] for r in conn.execute("PRAGMA table_info(events)").fetchall()}
        for col, col_def in [
            ("ip_masked", "TEXT DEFAULT ''"),
            ("region", "TEXT DEFAULT ''"),
            ("page_title", "TEXT DEFAULT ''"),
            ("trigger_text", "TEXT DEFAULT ''"),
            ("os_browser", "TEXT DEFAULT ''"),
            ("stay_sec", "INTEGER DEFAULT 0"),
            ("lead_code", "TEXT DEFAULT ''"),
        ]:
            if col not in existing_cols:
                conn.execute(f"ALTER TABLE events ADD COLUMN {col} {col_def};")

        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS ip_geo_cache (
                ip TEXT PRIMARY KEY,
                region TEXT NOT NULL,
                updated_at INTEGER NOT NULL
            );
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS lead_marks (
                vid TEXT PRIMARY KEY,
                status TEXT NOT NULL DEFAULT 'pending',
                note TEXT DEFAULT '',
                updated_at INTEGER NOT NULL
            );
            """
        )
        conn.execute("UPDATE events SET region = '湖南·长沙' WHERE region = '湖南·青园'")
        conn.execute("UPDATE ip_geo_cache SET region = '湖南·长沙' WHERE region = '湖南·青园'")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_events_day_site ON events(day_bj, site, is_bot);")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_events_ts ON events(ts_ms DESC);")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_events_channel ON events(channel, day_bj);")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_events_sid ON events(sid, ts_ms ASC);")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_events_vid ON events(vid, ts_ms ASC);")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_events_event_day ON events(event, day_bj, is_bot);")
        conn.commit()
        conn.close()
    init_ga4_bridge(DB_PATH, DB_LOCK, GSC_KEY_PATH, DATA_DIR)


def safe_str(val, max_len=256):
    if val is None:
        return ""
    return str(val).strip()[:max_len]


def safe_int(val, default=None):
    if val is None or val == "":
        return default
    try:
        return int(val)
    except (ValueError, TypeError):
        return default


def mask_ip(ip_str):
    ip_str = safe_str(ip_str, 64)
    if not ip_str:
        return ""
    if "." in ip_str:
        parts = ip_str.split(".")
        if len(parts) == 4:
            return f"{parts[0]}.{parts[1]}.*.*"
    if ":" in ip_str:
        parts = ip_str.split(":")
        return ":".join(parts[:3]) + ":*"
    return ip_str[:16]


def is_public_ip(ip_str):
    try:
        obj = ipaddress.ip_address(ip_str)
        return not (obj.is_private or obj.is_loopback or obj.is_reserved or obj.is_link_local or obj.is_multicast)
    except ValueError:
        return False


def is_internal_referrer(ref):
    if not ref:
        return False
    try:
        host = (urlparse(ref).hostname or "").lower()
        return any(d in host for d in INTERNAL_DOMAINS) or host == STAGING_SITE
    except Exception:
        return False



def recover_channel_server_side(channel, channel_group, ua, raw_ref, landing_path="/"):
    if raw_ref and BLOCKED_CLASSROOM_RE and BLOCKED_CLASSROOM_RE.search(raw_ref):
        return "classroom_return", "referral"
    if channel != "direct":
        return channel, channel_group
    if raw_ref and PAY_RETURN_HOST and PAY_RETURN_HOST in raw_ref.lower():
        return "pay_return", "referral"
    if not ua:
        return channel, channel_group
    rules = [
        (r"MicroMessenger", "wechat", "social"),
        (r"baiduboxapp|BaiduApp|BDApp", "baidu", "search"),
        (r"Quark/", "quark", "search"),
        (r"BytedanceWebview|aweme|Douyin", "douyin", "social"),
        (r"NewsArticle", "toutiao", "search"),
        (r"XiaoHongShu", "xiaohongshu", "social"),
        (r"ZhihuHybrid", "zhihu", "social"),
        (r"BiliApp", "bilibili", "social"),
        (r"Weibo", "weibo", "social"),
        (r"QQ/", "qq", "social"),
        (r"UCBrowser", "uc", "search"),
    ]
    for pat, ch, grp in rules:
        if re.search(pat, ua, re.I):
            return ch, grp
    lp = (landing_path or "/").strip().lower().rstrip("/")
    if lp not in ("", "/index", "/index.html"):
        return "direct_dark", "dark"
    return "direct", "direct"


def clean_external_referrer(ref):
    if not ref or is_internal_referrer(ref):
        return ""
    return ref


def visitor_lead_code(vid):
    cleaned = re.sub(r"[^a-zA-Z0-9]", "", vid or "")
    suffix = cleaned[-4:].upper() if len(cleaned) >= 4 else (cleaned.upper().ljust(4, "0") or "0000")
    return f"L-{suffix}"


def parse_os_browser(ua):
    ua = ua or ""
    if not ua:
        return ""
    os_name = "桌面端"
    if re.search(r"iPhone", ua, re.I):
        os_name = "iPhone"
    elif re.search(r"iPad", ua, re.I):
        os_name = "iPad"
    elif re.search(r"OpenHarmony|HarmonyOS|Huawei|HONOR", ua, re.I):
        os_name = "华为/鸿蒙"
    elif re.search(r"Android", ua, re.I):
        if re.search(r"Xiaomi|Redmi|Mi\s|MI\s", ua):
            os_name = "小米"
        elif re.search(r"OPPO|PBEM|PBCM", ua, re.I):
            os_name = "OPPO"
        elif re.search(r"vivo|V\d{4}", ua, re.I):
            os_name = "vivo"
        else:
            os_name = "安卓"
    elif re.search(r"Windows", ua, re.I):
        os_name = "Windows"
    elif re.search(r"Macintosh|Mac OS X", ua, re.I):
        os_name = "macOS"
    elif re.search(r"Linux", ua, re.I):
        os_name = "Linux"

    br = "浏览器"
    if re.search(r"MicroMessenger", ua, re.I):
        br = "微信内置"
    elif re.search(r"Doubao|BytedanceWebview|Toutiao", ua, re.I):
        br = "字节/豆包"
    elif re.search(r"baiduboxapp|Baidu", ua, re.I):
        br = "百度 App"
    elif re.search(r"Quark", ua, re.I):
        br = "夸克"
    elif re.search(r"UCBrowser", ua, re.I):
        br = "UC"
    elif re.search(r"Edg/|EdgA/|EdgiOS/", ua, re.I):
        br = "Edge"
    elif re.search(r"Firefox/|FxiOS/", ua, re.I):
        br = "Firefox"
    elif re.search(r"Chrome/|CriOS/", ua, re.I):
        br = "Chrome"
    elif re.search(r"Safari/", ua, re.I):
        br = "Safari"

    return f"{os_name} · {br}"



def normalize_os_browser_for_channel(os_br, channel):
    os_br = os_br or ""
    if not os_br:
        return "微信内置" if channel == "wechat" else ""
    if channel == "wechat" and "微信" not in os_br:
        os_part = os_br.split("·")[0].strip() if "·" in os_br else os_br
        return f"{os_part} · 微信内置"
    return os_br


def _deep_unquote(s):
    v = (s or "").strip()
    for _ in range(3):
        nv = unquote(v)
        if nv == v:
            break
        v = nv
    return v.strip()


def extract_search_keyword(referrer, query):
    for raw in (query or "", referrer or ""):
        if not raw:
            continue
        q_str = raw.split("?", 1)[1] if "?" in raw else (raw[1:] if raw.startswith("?") else "")
        if not q_str:
            continue
        qs = parse_qs(q_str)
        for key in ("wd", "word", "q", "query", "keyword", "utm_term", "bs"):
            vals = qs.get(key)
            if vals and vals[0].strip():
                kw = _deep_unquote(vals[0])
                if 1 <= len(kw) <= 60:
                    return kw
    return ""


def extract_prev_keyword(referrer, cur_kw=""):
    if not referrer or "?" not in referrer:
        return ""
    q_str = referrer.split("?", 1)[1]
    qs = parse_qs(q_str)
    vals = qs.get("oq")
    if vals and vals[0].strip():
        oq = _deep_unquote(vals[0])
        if 1 <= len(oq) <= 60 and oq.lower() != (cur_kw or "").strip().lower():
            return oq
    return ""


def extract_baidu_serp_rank(referrer):
    if not referrer or "baidu.com" not in referrer:
        return None
    m = re.search(r"[?&]order=(\d{1,2})\b", referrer)
    if m:
        val = int(m.group(1))
        if 1 <= val <= 50:
            return val
    return None


def humanize_path(path, page_title="", query="", title_cache=None):
    """Turn URL path into concise, human-friendly Chinese page label."""
    p = (path or "/").strip()
    if p in ("", "/", "/index"):
        return "官网首页"
    if p.startswith("/course") and query:
        qs = parse_qs(query.lstrip("?"))
        cid = (qs.get("id") or [""])[0].strip()
        if cid in COURSE_SKU_MAP:
            return COURSE_SKU_MAP[cid]
    # Check stored title for news articles
    pt = page_title or (title_cache.get(p, "") if title_cache else "")
    if p.startswith("/news/") and p.endswith(".html"):
        if pt:
            short_t = re.split(r"[-_|｜_：:]", pt)[0].strip()
            if short_t:
                return short_t[:16]
        m = re.match(r"^/news/([^/]+)/(\d+)\.html$", p)
        if m:
            cat_map = {
                "guides": "考情指南",
                "curriculum": "课程攻略",
                "faculty": "师资专访",
                "qualifications": "资质核验",
                "stories": "学员案例",
                "accredited": "媒体认证",
            }
            return f"{cat_map.get(m.group(1), '资讯')} #{m.group(2)}"
    for prefix, label in PATH_SHORT_LABELS:
        if p == prefix or p.startswith(prefix + "/"):
            return label
    if pt:
        short_t = re.split(r"[-_|｜_]", pt)[0].strip()
        if short_t:
            return short_t[:16]
    return p


def infer_intent_label(path, page_title="", trigger_text="", target="", query="", title_cache=None):
    if (path or "").startswith("/course") and query:
        qs = parse_qs(query.lstrip("?"))
        cid = (qs.get("id") or [""])[0].strip()
        if cid in COURSE_SKU_MAP:
            return COURSE_SKU_MAP[cid]

    trig = (trigger_text or "").strip()
    if trig and len(trig) <= 36 and trig not in ("立即免费咨询", "领资料 · 约试听", "直接跳转企业微信"):
        return trig

    if target == "wecom_korea":
        return "韩语专属咨询"

    return humanize_path(path, page_title=page_title, query=query, title_cache=title_cache)


def _fetch_ip_region_online(ip_str):
    try:
        url = f"https://whois.pconline.com.cn/ipJson.jsp?ip={ip_str}&json=true"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=2.5) as r:
            obj = json.loads(r.read().decode("gbk", errors="ignore"))
        prov = (
            (obj.get("pro") or "")
            .replace("省", "")
            .replace("市", "")
            .replace("自治区", "")
            .replace("特别行政区", "")
            .strip()
        )
        city = (obj.get("city") or "").replace("市", "").strip()
        if prov and city:
            return prov if prov == city else f"{prov}·{city}"
        if prov or city:
            return prov or city
    except Exception:
        pass
    try:
        url = f"http://ip-api.com/json/{ip_str}?lang=zh-CN&fields=status,country,regionName,city"
        req = urllib.request.Request(url, headers={"User-Agent": "GeoPulseAnalytics/1.0"})
        with urllib.request.urlopen(req, timeout=2.0) as r:
            obj = json.loads(r.read().decode("utf-8", errors="ignore"))
        if obj.get("status") == "success":
            country = (obj.get("country") or "").strip()
            prov = (obj.get("regionName") or "").replace("省", "").replace("市", "").replace("自治区", "").strip()
            city = (obj.get("city") or "").replace("市", "").strip()
            if country == "中国":
                if prov and city and prov != city:
                    return normalize_region_display(f"{prov}·{city}")
                return prov or city or "中国"
            parts = [p for p in (COUNTRY_ZH.get(country, country), city or prov) if p]
            return "·".join(parts) if parts else ""
    except Exception:
        pass
    return ""


def resolve_ip_instant(ip_str, vid):
    if not ip_str or not is_public_ip(ip_str):
        return ("内网/本机" if ip_str else ""), False

    with GEO_LOCK:
        if ip_str in GEO_MEM_CACHE:
            return GEO_MEM_CACHE[ip_str], False

    xdb_reg, is_exact = XDB.search_region(ip_str)
    if is_exact and xdb_reg:
        xdb_reg = normalize_region_display(xdb_reg)
        with GEO_LOCK:
            GEO_MEM_CACHE[ip_str] = xdb_reg
        return xdb_reg, False

    try:
        conn = get_db()
        row = conn.execute("SELECT region FROM ip_geo_cache WHERE ip = ?", (ip_str,)).fetchone()
        conn.close()
        if row and row["region"]:
            reg = normalize_region_display(row["region"])
            with GEO_LOCK:
                GEO_MEM_CACHE[ip_str] = reg
            return reg, False
    except Exception:
        pass

    return (xdb_reg or ""), True


def schedule_ip_geo_refine(ip_str, vid, sid):
    if not ip_str or not is_public_ip(ip_str):
        return
    with GEO_LOCK:
        if ip_str in GEO_MEM_CACHE or ip_str in GEO_INFLIGHT:
            return
        GEO_INFLIGHT.add(ip_str)

    def _worker():
        try:
            region = normalize_region_display(_fetch_ip_region_online(ip_str))
            if region:
                now_ts = int(time.time())
                with GEO_LOCK:
                    GEO_MEM_CACHE[ip_str] = region
                with DB_LOCK:
                    conn = get_db()
                    conn.execute(
                        "INSERT OR REPLACE INTO ip_geo_cache (ip, region, updated_at) VALUES (?, ?, ?)",
                        (ip_str, region, now_ts),
                    )
                    conn.execute(
                        "UPDATE events SET region = ? WHERE (sid = ? OR vid = ?) AND (region = '' OR region LIKE '中国·%' OR region = '中国')",
                        (region, sid, vid),
                    )
                    conn.commit()
                    conn.close()
        except Exception:
            pass
        finally:
            with GEO_LOCK:
                GEO_INFLIGHT.discard(ip_str)

    threading.Thread(target=_worker, daemon=True).start()


def decode_flow_extra(raw):
    if not raw:
        return {}
    try:
        padded = raw + "=" * (-len(raw) % 4)
        decoded = base64.b64decode(padded).decode("utf-8", errors="ignore")
        obj = json.loads(decoded)
        if isinstance(obj, dict):
            return obj
    except Exception:
        pass
    return {}


def parse_range_bounds(range_key):
    now_bj = datetime.now(TZ_BJ)
    today_str = now_bj.strftime("%Y-%m-%d")
    if range_key == "today":
        prev_day = (now_bj - timedelta(days=1)).strftime("%Y-%m-%d")
        return today_str, today_str, prev_day, prev_day, "hour"
    if range_key == "yesterday":
        y = (now_bj - timedelta(days=1)).strftime("%Y-%m-%d")
        p = (now_bj - timedelta(days=2)).strftime("%Y-%m-%d")
        return y, y, p, p, "hour"
    if range_key == "30d":
        start = (now_bj - timedelta(days=29)).strftime("%Y-%m-%d")
        p_end = (now_bj - timedelta(days=30)).strftime("%Y-%m-%d")
        p_start = (now_bj - timedelta(days=59)).strftime("%Y-%m-%d")
        return start, today_str, p_start, p_end, "day"
    if range_key == "all":
        return "2020-01-01", "2099-12-31", "1999-01-01", "1999-01-01", "day"
    start = (now_bj - timedelta(days=6)).strftime("%Y-%m-%d")
    p_end = (now_bj - timedelta(days=7)).strftime("%Y-%m-%d")
    p_start = (now_bj - timedelta(days=13)).strftime("%Y-%m-%d")
    return start, today_str, p_start, p_end, "day"


EVENT_SELECT_COLS = """
    id, ts_ms, site, event, vid, sid, channel, channel_group, landing_path, path,
    referrer, query, device, target, ai_link_type, ai_doc_pos, ai_inline_pos, ai_doc_id,
    ua_short, ip_masked, region, page_title, trigger_text, os_browser, stay_sec, lead_code
"""


def load_lead_marks(conn):
    rows = conn.execute("SELECT vid, status, note, updated_at FROM lead_marks").fetchall()
    return {r["vid"]: {"status": r["status"], "note": r["note"] or "", "updatedAt": r["updated_at"]} for r in rows}


def load_path_title_cache(conn):
    rows = conn.execute(
        "SELECT path, page_title FROM events WHERE page_title != '' GROUP BY path ORDER BY id DESC"
    ).fetchall()
    return {r["path"]: r["page_title"] for r in rows}


def make_trail_steps(raw_steps, title_cache):
    """raw_steps: list of (path, page_title, query)"""
    steps = []
    for p, pt, q in raw_steps:
        lbl = humanize_path(p, page_title=pt, query=q, title_cache=title_cache)
        if not steps or steps[-1]["label"] != lbl:
            steps.append({"path": p, "label": lbl})
    return steps[-8:]


def enrich_event_rows(conn, rows, marks_map=None, title_cache=None):
    if not rows:
        return []
    marks_map = marks_map if marks_map is not None else load_lead_marks(conn)
    title_cache = title_cache if title_cache is not None else load_path_title_cache(conn)
    sids = list({r["sid"] for r in rows if r["sid"]})
    session_meta = {}
    if sids:
        placeholders = ",".join("?" for _ in sids)
        s_rows = conn.execute(
            f"""
            SELECT sid, ts_ms, event, path, page_title, query, stay_sec, region
            FROM events
            WHERE is_bot = 0 AND sid IN ({placeholders})
            ORDER BY ts_ms ASC, id ASC
            """,
            sids,
        ).fetchall()
        for sr in s_rows:
            sid = sr["sid"]
            info = session_meta.get(sid)
            if not info:
                info = {"minTs": sr["ts_ms"], "maxTs": sr["ts_ms"], "maxStay": sr["stay_sec"] or 0, "pvCount": 0, "rawSteps": [], "region": sr["region"] or ""}
                session_meta[sid] = info
            info["minTs"] = min(info["minTs"], sr["ts_ms"])
            info["maxTs"] = max(info["maxTs"], sr["ts_ms"])
            info["maxStay"] = max(info["maxStay"], sr["stay_sec"] or 0)
            if not info["region"] and sr["region"]:
                info["region"] = sr["region"]
            if sr["event"] == "pv":
                info["pvCount"] += 1
            info["rawSteps"].append((sr["path"] or "/", sr["page_title"] or "", sr["query"] or ""))

    out = []
    for r in rows:
        dt = datetime.fromtimestamp(r["ts_ms"] / 1000.0, TZ_BJ)
        ext_ref = clean_external_referrer(r["referrer"])
        ref_host = ""
        if ext_ref:
            try:
                ref_host = urlparse(ext_ref).netloc
            except Exception:
                ref_host = ext_ref[:40]

        sm = session_meta.get(r["sid"], {})
        span_sec = max(0, int((sm.get("maxTs", r["ts_ms"]) - sm.get("minTs", r["ts_ms"])) / 1000))
        duration_sec = max(span_sec, r["stay_sec"] or 0, sm.get("maxStay", 0))
        trail_steps = make_trail_steps(
            sm.get("rawSteps") or [(r["landing_path"], "", ""), (r["path"], r["page_title"] or "", r["query"] or "")],
            title_cache,
        )
        region = normalize_region_display(r["region"] or sm.get("region") or "")
        os_br = r["os_browser"] or parse_os_browser(r["ua_short"])
        kw = extract_search_keyword(ext_ref, r["query"])
        prev_kw = extract_prev_keyword(ext_ref, kw)
        baidu_rank = extract_baidu_serp_rank(ext_ref)
        intent_label = infer_intent_label(r["path"], r["page_title"], r["trigger_text"], r["target"], r["query"], title_cache)
        mk = marks_map.get(r["vid"], {"status": "pending", "note": ""})

        out.append(
            {
                "id": r["id"],
                "leadCode": visitor_lead_code(r["vid"]),
                "isLead": False,
                "tsMs": r["ts_ms"],
                "timeStr": dt.strftime("%m-%d %H:%M:%S"),
                "fullTimeStr": dt.strftime("%Y-%m-%d %H:%M:%S"),
                "site": r["site"],
                "event": r["event"],
                "vid": r["vid"],
                "sid": r["sid"],
                "channel": r["channel"],
                "channelLabel": CHANNEL_LABELS.get(r["channel"], r["channel"]),
                "group": r["channel_group"],
                "landingPath": r["landing_path"],
                "path": r["path"],
                "query": r["query"] or "",
                "pageTitle": r["page_title"] or "",
                "triggerText": r["trigger_text"] or "",
                "intentLabel": intent_label,
                "referrer": ext_ref,
                "refHost": ref_host,
                "searchKeyword": kw,
                "prevKeyword": prev_kw,
                "searchRank": baidu_rank,
                "device": r["device"],
                "osBrowser": normalize_os_browser_for_channel(os_br, r["channel"]),
                "ipMasked": r["ip_masked"] or "",
                "region": region,
                "target": r["target"] or "",
                "aiLinkType": r["ai_link_type"] or "",
                "aiDocPos": r["ai_doc_pos"],
                "aiDocId": r["ai_doc_id"] or "",
                "trail": [s["label"] for s in trail_steps],
                "trailSteps": trail_steps,
                "pageCount": max(1, sm.get("pvCount", 1)),
                "durationSec": duration_sec,
                "markStatus": mk["status"],
                "markNote": mk["note"],
            }
        )
    return out


def build_deduped_leads(conn, base_w_sql, params, wecom_only=False, limit=200, marks_map=None, title_cache=None, exclude_test=False):
    marks_map = marks_map if marks_map is not None else load_lead_marks(conn)
    title_cache = title_cache if title_cache is not None else load_path_title_cache(conn)
    ev_cond = "event = 'wecom_click'" if wecom_only else "event IN ('wecom_click', 'float_open')"
    vid_rows = conn.execute(
        f"""
        SELECT vid, MAX(ts_ms) AS last_conv_ts
        FROM events
        WHERE {base_w_sql} AND {ev_cond}
        GROUP BY vid
        ORDER BY last_conv_ts DESC
        LIMIT ?
        """,
        params + [limit],
    ).fetchall()

    if not vid_rows:
        return []

    vids = [r["vid"] for r in vid_rows]
    placeholders = ",".join("?" for _ in vids)
    all_rows = conn.execute(
        f"""
        SELECT {EVENT_SELECT_COLS}
        FROM events
        WHERE is_bot = 0 AND vid IN ({placeholders})
        ORDER BY ts_ms ASC, id ASC
        """,
        vids,
    ).fetchall()

    by_vid = {}
    for r in all_rows:
        by_vid.setdefault(r["vid"], []).append(r)

    leads = []
    for vr in vid_rows:
        vid = vr["vid"]
        mk = marks_map.get(vid, {"status": "pending", "note": ""})
        if exclude_test and mk["status"] == "test":
            continue
        evs = by_vid.get(vid, [])
        if not evs:
            continue

        ext_ev = next((e for e in evs if e["channel_group"] in ("ai", "search", "social", "referral")), None) or next((e for e in evs if e["channel"] == "direct_dark"), evs[0])
        wecom_evs = [e for e in evs if e["event"] == "wecom_click"]
        float_evs = [e for e in evs if e["event"] == "float_open"]
        pv_evs = [e for e in evs if e["event"] == "pv"]

        primary_ev = wecom_evs[-1] if wecom_evs else (float_evs[-1] if float_evs else evs[-1])
        latest_conv_ev = (wecom_evs + float_evs)[-1] if (wecom_evs or float_evs) else evs[-1]

        sess_bounds = {}
        raw_steps = []
        region = ""
        ip_masked = ""
        os_br = ""
        search_kw = ""
        baidu_rank = None
        ai_doc_pos = None
        ai_link_type = ""
        ai_doc_id = ""
        ref_url = ""
        best_course_query = ""

        for e in evs:
            sb = sess_bounds.get(e["sid"])
            if not sb:
                sb = [e["ts_ms"], e["ts_ms"], e["stay_sec"] or 0]
                sess_bounds[e["sid"]] = sb
            else:
                sb[0] = min(sb[0], e["ts_ms"])
                sb[1] = max(sb[1], e["ts_ms"])
                sb[2] = max(sb[2], e["stay_sec"] or 0)

            raw_steps.append((e["path"] or "/", e["page_title"] or "", e["query"] or ""))

            reg_n = normalize_region_display(e["region"])
            if reg_n and (not region or region.startswith("中国·") or region == "中国"):
                region = reg_n
            if e["ip_masked"]:
                ip_masked = e["ip_masked"]
            if e["os_browser"]:
                os_br = e["os_browser"]
            elif not os_br and e["ua_short"]:
                os_br = parse_os_browser(e["ua_short"])
            ext_r = clean_external_referrer(e["referrer"])
            if not search_kw:
                search_kw = extract_search_keyword(ext_r, e["query"])
            if baidu_rank is None:
                baidu_rank = extract_baidu_serp_rank(ext_r)
            if ai_doc_pos is None and e["ai_doc_pos"] is not None:
                ai_doc_pos = e["ai_doc_pos"]
            if not ai_link_type and e["ai_link_type"]:
                ai_link_type = e["ai_link_type"]
            if not ai_doc_id and e["ai_doc_id"]:
                ai_doc_id = e["ai_doc_id"]
            if not ref_url and ext_r:
                ref_url = ext_r
            if (e["path"] or "").startswith("/course") and "id=" in (e["query"] or ""):
                best_course_query = e["query"]

        trail_steps = make_trail_steps(raw_steps, title_cache)
        total_dur = sum(max(int((s_max - s_min) / 1000), s_stay) for s_min, s_max, s_stay in sess_bounds.values())
        dt_last = datetime.fromtimestamp(latest_conv_ev["ts_ms"] / 1000.0, TZ_BJ)
        dt_first = datetime.fromtimestamp(evs[0]["ts_ms"] / 1000.0, TZ_BJ)
        ref_host = ""
        if ref_url:
            try:
                ref_host = urlparse(ref_url).netloc
            except Exception:
                ref_host = ref_url[:40]

        has_wecom = len(wecom_evs) > 0
        target = primary_ev["target"] or ""
        if has_wecom and any(e["target"] == "wecom_korea" for e in wecom_evs):
            target = "wecom_korea"

        trig_text = primary_ev["trigger_text"] or next(
            (e["trigger_text"] for e in reversed(wecom_evs + float_evs) if e["trigger_text"]), ""
        )
        intent_label = infer_intent_label(
            primary_ev["path"], primary_ev["page_title"], trig_text, target, primary_ev["query"] or best_course_query, title_cache
        )

        leads.append(
            {
                "id": primary_ev["id"],
                "leadCode": visitor_lead_code(vid),
                "isLead": True,
                "tsMs": latest_conv_ev["ts_ms"],
                "timeStr": dt_last.strftime("%m-%d %H:%M:%S"),
                "fullTimeStr": dt_last.strftime("%Y-%m-%d %H:%M:%S"),
                "firstTimeStr": dt_first.strftime("%m-%d %H:%M"),
                "fullFirstTimeStr": dt_first.strftime("%Y-%m-%d %H:%M:%S"),
                "site": primary_ev["site"],
                "event": "wecom_click" if has_wecom else "float_open",
                "leadStage": "wecom" if has_wecom else "qr_intent",
                "vid": vid,
                "sid": primary_ev["sid"],
                "channel": ext_ev["channel"],
                "channelLabel": CHANNEL_LABELS.get(ext_ev["channel"], ext_ev["channel"]),
                "group": ext_ev["channel_group"],
                "landingPath": evs[0]["landing_path"],
                "path": primary_ev["path"],
                "pageTitle": primary_ev["page_title"] or "",
                "triggerText": trig_text,
                "intentLabel": intent_label,
                "referrer": ref_url,
                "refHost": ref_host,
                "searchKeyword": search_kw,
                "searchRank": baidu_rank,
                "device": primary_ev["device"],
                "osBrowser": normalize_os_browser_for_channel(os_br, ext_ev["channel"]),
                "ipMasked": ip_masked,
                "region": region,
                "target": target,
                "aiLinkType": ai_link_type,
                "aiDocPos": ai_doc_pos,
                "aiDocId": ai_doc_id,
                "trail": [s["label"] for s in trail_steps],
                "trailSteps": trail_steps,
                "pageCount": max(1, len(pv_evs)),
                "sessionCount": max(1, len(sess_bounds)),
                "wecomCount": len(wecom_evs),
                "floatCount": len(float_evs),
                "totalTriggers": len(wecom_evs) + len(float_evs),
                "durationSec": total_dur,
                "markStatus": mk["status"],
                "markNote": mk["note"],
            }
        )
    return leads



def build_deduped_visitors(conn, base_w_sql, params, channel_group_filter=None, limit=150, marks_map=None, title_cache=None, exclude_test=True):
    """Aggregate ALL events by visitor (vid) so 1 real visitor = 1 clean row (zero PV spam)."""
    marks_map = marks_map if marks_map is not None else load_lead_marks(conn)
    title_cache = title_cache if title_cache is not None else load_path_title_cache(conn)
    grp_clause = " AND channel_group = ?" if channel_group_filter else ""
    q_params = params + ([channel_group_filter] if channel_group_filter else [])
    vis_rows = conn.execute(
        f"""
        SELECT vid, MAX(ts_ms) AS last_ts
        FROM events
        WHERE {base_w_sql}{grp_clause}
        GROUP BY vid
        ORDER BY last_ts DESC
        LIMIT ?
        """,
        q_params + [limit * 2],
    ).fetchall()
    if not vis_rows:
        return []

    vids = [r["vid"] for r in vis_rows]
    all_ev_rows = []
    for i in range(0, len(vids), 500):
        chunk = vids[i : i + 500]
        placeholders = ",".join("?" for _ in chunk)
        all_ev_rows.extend(
            conn.execute(
                f"""
                SELECT {EVENT_SELECT_COLS}
                FROM events
                WHERE is_bot = 0 AND vid IN ({placeholders})
                ORDER BY ts_ms ASC, id ASC
                """,
                chunk,
            ).fetchall()
        )

    by_vid = {}
    for e in all_ev_rows:
        by_vid.setdefault(e["vid"], []).append(e)

    out = []
    for vr in vis_rows:
        vid = vr["vid"]
        mk = marks_map.get(vid, {"status": "pending", "note": ""})
        if exclude_test and mk["status"] == "test":
            continue
        evs = by_vid.get(vid) or []
        if not evs:
            continue

        wecom_evs = [e for e in evs if e["event"] == "wecom_click"]
        float_evs = [e for e in evs if e["event"] == "float_open"]
        has_wecom = len(wecom_evs) > 0
        has_float = len(float_evs) > 0
        primary_ev = wecom_evs[-1] if has_wecom else (float_evs[-1] if has_float else evs[-1])
        latest_ev = evs[-1]

        ext_ev = (
            next((e for e in evs if e["channel_group"] in ("ai", "search", "social", "referral")), None)
            or next((e for e in evs if e["channel"] == "direct_dark"), evs[0])
        )

        # Build clean deduped visitor trail across sessions
        raw_steps = []
        best_course_query = ""
        pv_count = 0
        region = ""
        ip_masked = ""
        os_br = ""
        ai_meta_ev = None
        for e in evs:
            if e["event"] == "pv":
                pv_count += 1
            if e["landing_path"]:
                raw_steps.append((e["landing_path"], "", ""))
            if e["path"]:
                raw_steps.append((e["path"], e["page_title"] or "", e["query"] or ""))
            if not best_course_query and e["path"] == "/course" and e["query"]:
                best_course_query = e["query"]
            if e["region"] and not region:
                region = e["region"]
            if e["ip_masked"] and not ip_masked:
                ip_masked = e["ip_masked"]
            if (e["os_browser"] or e["ua_short"]) and not os_br:
                os_br = e["os_browser"] or parse_os_browser(e["ua_short"])
            if not ai_meta_ev and (e["ai_doc_pos"] is not None or e["ai_link_type"]):
                ai_meta_ev = e

        trail_steps = make_trail_steps(raw_steps, title_cache)
        dt_last = datetime.fromtimestamp(latest_ev["ts_ms"] / 1000.0, TZ_BJ)
        dt_first = datetime.fromtimestamp(evs[0]["ts_ms"] / 1000.0, TZ_BJ)
        span_sec = max(0, int((latest_ev["ts_ms"] - evs[0]["ts_ms"]) / 1000))
        max_stay = max((e["stay_sec"] or 0) for e in evs)
        duration_sec = min(7200, max(span_sec, max_stay))

        ref_url = clean_external_referrer(ext_ev["referrer"])
        ref_host = ""
        if ref_url:
            try:
                ref_host = urlparse(ref_url).hostname or ""
            except Exception:
                ref_host = ""

        kw = extract_search_keyword(ref_url, ext_ev["query"])
        prev_kw = extract_prev_keyword(ref_url, kw)
        baidu_rank = extract_baidu_serp_rank(ref_url)
        target = primary_ev["target"] or ""
        trig_text = primary_ev["trigger_text"] or ""
        intent_label = infer_intent_label(
            primary_ev["path"], primary_ev["page_title"], trig_text, target, primary_ev["query"] or best_course_query, title_cache
        )
        ch = ext_ev["channel"]
        os_br = normalize_os_browser_for_channel(os_br, ch)

        out.append(
            {
                "id": primary_ev["id"],
                "leadCode": visitor_lead_code(vid),
                "isLead": has_wecom or has_float,
                "tsMs": latest_ev["ts_ms"],
                "timeStr": dt_last.strftime("%m-%d %H:%M:%S"),
                "fullTimeStr": dt_last.strftime("%Y-%m-%d %H:%M:%S"),
                "firstTimeStr": dt_first.strftime("%m-%d %H:%M"),
                "site": primary_ev["site"],
                "event": "wecom_click" if has_wecom else ("float_open" if has_float else "pv"),
                "leadStage": "wecom" if has_wecom else ("qr_intent" if has_float else "visit"),
                "vid": vid,
                "sid": primary_ev["sid"],
                "channel": ch,
                "channelLabel": CHANNEL_LABELS.get(ch, ch),
                "group": ext_ev["channel_group"],
                "landingPath": evs[0]["landing_path"],
                "path": primary_ev["path"],
                "query": primary_ev["query"] or "",
                "pageTitle": primary_ev["page_title"] or "",
                "triggerText": trig_text,
                "intentLabel": intent_label,
                "referrer": ref_url,
                "refHost": ref_host,
                "searchKeyword": kw,
                "prevKeyword": prev_kw,
                "searchRank": baidu_rank,
                "device": primary_ev["device"],
                "osBrowser": normalize_os_browser_for_channel(os_br, ext_ev["channel"]),
                "ipMasked": ip_masked,
                "region": normalize_region_display(region),
                "target": target,
                "aiLinkType": ai_meta_ev["ai_link_type"] if ai_meta_ev else "",
                "aiDocPos": ai_meta_ev["ai_doc_pos"] if ai_meta_ev else None,
                "aiDocId": ai_meta_ev["ai_doc_id"] if ai_meta_ev else "",
                "trail": [s["label"] for s in trail_steps],
                "trailSteps": trail_steps,
                "pageCount": max(1, pv_count),
                "convCount": len(wecom_evs) + len(float_evs),
                "wecomCount": len(wecom_evs),
                "floatCount": len(float_evs),
                "sessionCount": len({e["sid"] for e in evs}),
                "durationSec": duration_sec,
                "markStatus": mk["status"],
                "markNote": mk["note"],
            }
        )
        if len(out) >= limit:
            break
    return out


def query_stats(range_key="7d", site_filter=PRIMARY_SITE, exclude_test=True):
    start_day, end_day, prev_start, prev_end, granularity = parse_range_bounds(range_key)

    base_where = ["is_bot = 0", "day_bj >= ?", "day_bj <= ?"]
    params = [start_day, end_day]
    prev_where = ["is_bot = 0", "day_bj >= ?", "day_bj <= ?"]
    prev_params = [prev_start, prev_end]

    if site_filter and site_filter != "all":
        base_where.append("site = ?")
        params.append(site_filter)
        prev_where.append("site = ?")
        prev_params.append(site_filter)

    base_w_sql = " AND ".join(base_where)
    test_clause = " AND vid NOT IN (SELECT vid FROM lead_marks WHERE status = 'test')" if exclude_test else ""
    w_sql = base_w_sql + test_clause
    pw_sql = " AND ".join(prev_where) + test_clause

    conn = get_db()
    try:
        marks_map = load_lead_marks(conn)
        title_cache = load_path_title_cache(conn)

        row = conn.execute(
            f"""
            SELECT
                COUNT(*) AS total_events,
                COUNT(CASE WHEN event = 'pv' THEN 1 END) AS pv,
                COUNT(DISTINCT vid) AS uv,
                COUNT(DISTINCT sid) AS sessions,
                COUNT(DISTINCT CASE WHEN channel_group = 'ai' THEN vid END) AS ai_uv,
                COUNT(CASE WHEN event = 'pv' AND channel_group = 'ai' THEN 1 END) AS ai_pv,
                COUNT(CASE WHEN channel_group = 'ai' THEN 1 END) AS ai_events,
                COUNT(DISTINCT CASE WHEN channel_group = 'search' THEN vid END) AS search_uv,
                COUNT(CASE WHEN event = 'pv' AND channel_group = 'search' THEN 1 END) AS search_pv,
                COUNT(CASE WHEN channel_group = 'search' THEN 1 END) AS search_events,
                COUNT(CASE WHEN event = 'wecom_click' THEN 1 END) AS wecom_clicks,
                COUNT(CASE WHEN event = 'wecom_click' AND target = 'wecom_korea' THEN 1 END) AS wecom_korea,
                COUNT(CASE WHEN event = 'wecom_click' AND target != 'wecom_korea' THEN 1 END) AS wecom_general,
                COUNT(CASE WHEN event = 'float_open' THEN 1 END) AS float_opens,
                COUNT(CASE WHEN event IN ('wecom_click', 'float_open') THEN 1 END) AS conv_total,
                COUNT(DISTINCT CASE WHEN event = 'wecom_click' THEN vid END) AS converted_uv,
                COUNT(DISTINCT CASE WHEN event IN ('wecom_click', 'float_open') THEN vid END) AS intent_uv
            FROM events
            WHERE {w_sql}
            """,
            params,
        ).fetchone()

        prow = conn.execute(
            f"""
            SELECT
                COUNT(DISTINCT vid) AS uv,
                COUNT(DISTINCT CASE WHEN channel_group = 'ai' THEN vid END) AS ai_uv,
                COUNT(DISTINCT CASE WHEN channel_group = 'search' THEN vid END) AS search_uv,
                COUNT(DISTINCT CASE WHEN event IN ('wecom_click', 'float_open') THEN vid END) AS intent_uv,
                COUNT(DISTINCT CASE WHEN event = 'wecom_click' THEN vid END) AS converted_uv
            FROM events
            WHERE {pw_sql}
            """,
            prev_params,
        ).fetchone()

        uv = row["uv"] or 0
        ai_uv = row["ai_uv"] or 0
        search_uv = row["search_uv"] or 0
        wecom_clicks = row["wecom_clicks"] or 0
        float_opens = row["float_opens"] or 0
        conv_total = row["conv_total"] or 0
        converted_uv = row["converted_uv"] or 0
        intent_uv = row["intent_uv"] or 0
        qr_only_uv = max(0, intent_uv - converted_uv)

        # Build ALL leads (including test) without silent truncation
        all_conv_leads = build_deduped_leads(conn, base_w_sql, params, wecom_only=False, limit=1000, marks_map=marks_map, title_cache=title_cache, exclude_test=False)
        all_wecom_leads = build_deduped_leads(conn, base_w_sql, params, wecom_only=True, limit=1000, marks_map=marks_map, title_cache=title_cache, exclude_test=False)

        funnel_counts = {"valid": 0, "pending": 0, "confirmed": 0, "converted": 0, "test": 0}
        for ld in all_conv_leads:
            st = ld["markStatus"]
            if st == "test":
                funnel_counts["test"] += 1
            else:
                funnel_counts["valid"] += 1
                if st in funnel_counts:
                    funnel_counts[st] += 1
                else:
                    funnel_counts["pending"] += 1

        summary = {
            "pv": row["pv"] or 0,
            "uv": uv,
            "sessions": row["sessions"] or 0,
            "aiUv": ai_uv,
            "aiPv": row["ai_pv"] or 0,
            "aiShare": round((ai_uv / uv) * 100, 1) if uv else 0.0,
            "searchUv": search_uv,
            "searchPv": row["search_pv"] or 0,
            "searchShare": round((search_uv / uv) * 100, 1) if uv else 0.0,
            "wecomClicks": wecom_clicks,
            "wecomKorea": row["wecom_korea"] or 0,
            "wecomGeneral": row["wecom_general"] or 0,
            "floatOpens": float_opens,
            "convTotal": conv_total,
            "uniqueLeadCount": intent_uv,
            "uniqueWecomUv": converted_uv,
            "uniqueQrOnlyUv": qr_only_uv,
            "cvr": round((intent_uv / uv) * 100, 1) if uv else 0.0,
            "wecomCvr": round((converted_uv / uv) * 100, 1) if uv else 0.0,
            "hiddenTestLeads": funnel_counts["test"],
            "prev": {
                "uv": prow["uv"] or 0,
                "aiUv": prow["ai_uv"] or 0,
                "searchUv": prow["search_uv"] or 0,
                "uniqueLeadCount": prow["intent_uv"] or 0,
                "uniqueWecomUv": prow["converted_uv"] or 0,
            },
        }

        tab_counts = {
            "conv": funnel_counts["valid"] if exclude_test else len(all_conv_leads),
            "wecom": len([x for x in all_wecom_leads if (not exclude_test or x["markStatus"] != "test")]),
            "all": uv,
            "ai": ai_uv,
            "search": search_uv,
        }

        # 2. Trend series
        trend = []
        if granularity == "hour":
            rows = conn.execute(
                f"""
                SELECT hour_bj AS bucket,
                    COUNT(DISTINCT vid) AS uv,
                    COUNT(CASE WHEN event = 'pv' THEN 1 END) AS pv,
                    COUNT(DISTINCT CASE WHEN channel_group = 'ai' THEN vid END) AS ai_uv,
                    COUNT(DISTINCT CASE WHEN channel_group = 'search' THEN vid END) AS search_uv,
                    COUNT(DISTINCT CASE WHEN event = 'wecom_click' THEN vid END) AS wecom_uv,
                    COUNT(DISTINCT CASE WHEN event IN ('wecom_click', 'float_open') THEN vid END) AS lead_uv
                FROM events
                WHERE {w_sql}
                GROUP BY hour_bj
                """,
                params,
            ).fetchall()
            by_h = {r["bucket"]: r for r in rows}
            for h in range(24):
                r = by_h.get(h)
                trend.append(
                    {
                        "label": f"{h:02d}:00",
                        "uv": r["uv"] if r else 0,
                        "pv": r["pv"] if r else 0,
                        "aiUv": r["ai_uv"] if r else 0,
                        "searchUv": r["search_uv"] if r else 0,
                        "wecomClicks": r["wecom_uv"] if r else 0,
                        "convTotal": r["lead_uv"] if r else 0,
                    }
                )
        else:
            rows = conn.execute(
                f"""
                SELECT day_bj AS bucket,
                    COUNT(DISTINCT vid) AS uv,
                    COUNT(CASE WHEN event = 'pv' THEN 1 END) AS pv,
                    COUNT(DISTINCT CASE WHEN channel_group = 'ai' THEN vid END) AS ai_uv,
                    COUNT(DISTINCT CASE WHEN channel_group = 'search' THEN vid END) AS search_uv,
                    COUNT(DISTINCT CASE WHEN event = 'wecom_click' THEN vid END) AS wecom_uv,
                    COUNT(DISTINCT CASE WHEN event IN ('wecom_click', 'float_open') THEN vid END) AS lead_uv
                FROM events
                WHERE {w_sql}
                GROUP BY day_bj
                ORDER BY day_bj ASC
                """,
                params,
            ).fetchall()
            by_d = {r["bucket"]: r for r in rows}
            if range_key in ("7d", "30d"):
                days_n = 7 if range_key == "7d" else 30
                now_bj = datetime.now(TZ_BJ)
                for offset in range(days_n - 1, -1, -1):
                    d_str = (now_bj - timedelta(days=offset)).strftime("%Y-%m-%d")
                    r = by_d.get(d_str)
                    trend.append(
                        {
                            "label": d_str[5:],
                            "fullDate": d_str,
                            "uv": r["uv"] if r else 0,
                            "pv": r["pv"] if r else 0,
                            "aiUv": r["ai_uv"] if r else 0,
                            "searchUv": r["search_uv"] if r else 0,
                            "wecomClicks": r["wecom_uv"] if r else 0,
                            "convTotal": r["lead_uv"] if r else 0,
                        }
                    )
            else:
                for r in rows:
                    trend.append(
                        {
                            "label": r["bucket"][5:],
                            "fullDate": r["bucket"],
                            "uv": r["uv"],
                            "pv": r["pv"],
                            "aiUv": r["ai_uv"],
                            "searchUv": r["search_uv"],
                            "wecomClicks": r["wecom_uv"],
                            "convTotal": r["lead_uv"],
                        }
                    )

        # 3. Channels breakdown
        ch_rows = conn.execute(
            f"""
            SELECT channel, channel_group,
                COUNT(DISTINCT vid) AS uv,
                COUNT(CASE WHEN event = 'pv' THEN 1 END) AS pv,
                COUNT(DISTINCT sid) AS sessions,
                COUNT(DISTINCT CASE WHEN event = 'wecom_click' THEN vid END) AS wecom_uv,
                COUNT(DISTINCT CASE WHEN event IN ('wecom_click', 'float_open') THEN vid END) AS lead_uv
            FROM events
            WHERE {w_sql}
            GROUP BY channel, channel_group
            ORDER BY uv DESC, pv DESC
            """,
            params,
        ).fetchall()
        channels = []
        for r in ch_rows:
            c_uv = r["uv"] or 0
            channels.append(
                {
                    "channel": r["channel"],
                    "label": CHANNEL_LABELS.get(r["channel"], r["channel"]),
                    "group": r["channel_group"],
                    "uv": c_uv,
                    "pv": r["pv"] or 0,
                    "sessions": r["sessions"] or 0,
                    "wecomClicks": r["wecom_uv"] or 0,
                    "leadUv": r["lead_uv"] or 0,
                    "cvr": round(((r["lead_uv"] or 0) / c_uv) * 100, 1) if c_uv else 0.0,
                }
            )

        # 4. Doubao & AI Citation Insights
        pos_rows = conn.execute(
            f"""
            SELECT ai_doc_pos, COUNT(DISTINCT sid) AS cnt
            FROM events
            WHERE {w_sql} AND channel = 'doubao' AND ai_doc_pos IS NOT NULL
            GROUP BY ai_doc_pos
            ORDER BY ai_doc_pos ASC
            """,
            params,
        ).fetchall()
        doubao_positions = [{"rank": r["ai_doc_pos"] + 1, "count": r["cnt"]} for r in pos_rows]
        top1_cnt = sum(p["count"] for p in doubao_positions if p["rank"] == 1)
        top3_cnt = sum(p["count"] for p in doubao_positions if p["rank"] <= 3)
        ranked_total = sum(p["count"] for p in doubao_positions)
        avg_rank = round(sum(p["rank"] * p["count"] for p in doubao_positions) / ranked_total, 2) if ranked_total else None

        ai_engines = [c for c in channels if c["group"] == "ai"]
        ai_insights = {
            "totalAiUv": ai_uv,
            "rankedSessions": ranked_total,
            "top1Count": top1_cnt,
            "top1Rate": round((top1_cnt / ranked_total) * 100, 1) if ranked_total else 0.0,
            "top3Count": top3_cnt,
            "avgRank": avg_rank,
            "doubaoPositions": doubao_positions,
            "engines": ai_engines,
        }

        # 5. Top Landing Pages (with humanized Chinese labels!)
        lp_rows = conn.execute(
            f"""
            SELECT landing_path,
                COUNT(DISTINCT vid) AS uv,
                COUNT(CASE WHEN event = 'pv' THEN 1 END) AS pv,
                COUNT(DISTINCT CASE WHEN channel_group = 'ai' THEN vid END) AS ai_uv,
                COUNT(DISTINCT CASE WHEN channel_group = 'search' THEN vid END) AS search_uv,
                COUNT(DISTINCT CASE WHEN event IN ('wecom_click', 'float_open') THEN vid END) AS lead_uv
            FROM events
            WHERE {w_sql}
            GROUP BY landing_path
            ORDER BY uv DESC, pv DESC
            LIMIT 15
            """,
            params,
        ).fetchall()
        landing_pages = []
        for r in lp_rows:
            lp = r["landing_path"]
            top_ch = conn.execute(
                f"""
                SELECT channel, COUNT(DISTINCT vid) AS c
                FROM events
                WHERE {w_sql} AND landing_path = ?
                GROUP BY channel
                ORDER BY c DESC
                LIMIT 1
                """,
                params + [lp],
            ).fetchone()
            landing_pages.append(
                {
                    "path": lp,
                    "label": humanize_path(lp, title_cache=title_cache),
                    "uv": r["uv"] or 0,
                    "pv": r["pv"] or 0,
                    "aiUv": r["ai_uv"] or 0,
                    "searchUv": r["search_uv"] or 0,
                    "leadUv": r["lead_uv"] or 0,
                    "topChannel": top_ch["channel"] if top_ch else "direct",
                    "topChannelLabel": CHANNEL_LABELS.get(top_ch["channel"], top_ch["channel"]) if top_ch else "品牌直达",
                }
            )

        # 6. Streams — 1 visitor = 1 lean deduped row (zero truncation & zero duplicated ai/search copies!)
        raw_recent = build_deduped_visitors(conn, base_w_sql, params, channel_group_filter=None, limit=2500, marks_map=marks_map, title_cache=title_cache, exclude_test=exclude_test)
        recent_events = [
            {
                "leadCode": v["leadCode"], "isLead": v["isLead"], "tsMs": v["tsMs"],
                "timeStr": v["timeStr"], "fullTimeStr": v["fullTimeStr"], "site": v["site"],
                "event": v["event"], "vid": v["vid"], "sid": v["sid"],
                "channel": v["channel"], "channelLabel": v["channelLabel"], "group": v["group"],
                "path": v["path"], "intentLabel": v["intentLabel"], "searchKeyword": v["searchKeyword"],
                "device": v["device"], "osBrowser": v["osBrowser"], "ipMasked": v["ipMasked"],
                "region": v["region"], "target": v["target"], "trail": v["trail"][-5:],
                "pageCount": v["pageCount"], "wecomCount": v["wecomCount"], "floatCount": v["floatCount"],
                "durationSec": v["durationSec"], "markStatus": v["markStatus"], "markNote": v["markNote"],
            }
            for v in raw_recent
        ]
        ai_events = []
        search_events = []

        site_rows = conn.execute(
            "SELECT site, COUNT(*) AS cnt FROM events WHERE is_bot = 0 GROUP BY site ORDER BY cnt DESC"
        ).fetchall()
        sites = [{"site": r["site"], "count": r["cnt"]} for r in site_rows]
        staging_count = next((s["count"] for s in sites if s["site"] == STAGING_SITE), 0)

        return {
            "ok": True,
            "range": range_key,
            "site": site_filter,
            "excludeTest": exclude_test,
            "granularity": granularity,
            "updatedAt": datetime.now(TZ_BJ).strftime("%Y-%m-%d %H:%M:%S"),
            "summary": summary,
            "tabCounts": tab_counts,
            "funnelCounts": funnel_counts,
            "stagingCount": staging_count,
            "trend": trend,
            "channels": channels,
            "aiInsights": ai_insights,
            "landingPages": landing_pages,
            "convEvents": all_conv_leads,
            "wecomEvents": all_wecom_leads,
            "recentEvents": recent_events,
            "aiEvents": ai_events,
            "searchEvents": search_events,
            "sites": sites,
        }
    finally:
        conn.close()


def query_visitor_journey(vid="", sid=""):
    conn = get_db()
    try:
        marks_map = load_lead_marks(conn)
        title_cache = load_path_title_cache(conn)
        target_vid = vid
        if not target_vid and sid:
            r = conn.execute("SELECT vid FROM events WHERE sid = ? LIMIT 1", [sid]).fetchone()
            if r:
                target_vid = r["vid"]
        if not target_vid:
            return {"ok": False, "error": "missing vid or sid"}

        rows = conn.execute(
            f"SELECT {EVENT_SELECT_COLS} FROM events WHERE is_bot = 0 AND vid = ? ORDER BY ts_ms ASC, id ASC LIMIT 300",
            [target_vid],
        ).fetchall()
        if not rows:
            return {"ok": True, "events": [], "summary": None}

        enriched = enrich_event_rows(conn, rows, marks_map, title_cache)
        ext_ev = next((e for e in enriched if e["group"] in ("ai", "search", "social", "referral")), None) or next((e for e in enriched if e["channel"] == "direct_dark"), enriched[0])
        wecom_evs = [e for e in enriched if e["event"] == "wecom_click"]
        float_evs = [e for e in enriched if e["event"] == "float_open"]
        pv_evs = [e for e in enriched if e["event"] == "pv"]

        sess_order = {}
        sess_bounds = {}
        raw_steps = []
        for e in enriched:
            if e["sid"] not in sess_order:
                sess_order[e["sid"]] = len(sess_order) + 1
            e["visitNum"] = sess_order[e["sid"]]
            sb = sess_bounds.get(e["sid"])
            if not sb:
                sb = [e["tsMs"], e["tsMs"], e["durationSec"] or 0]
                sess_bounds[e["sid"]] = sb
            else:
                sb[1] = max(sb[1], e["tsMs"])
                sb[2] = max(sb[2], e["durationSec"] or 0)
            raw_steps.append((e["path"], e["pageTitle"], e["query"]))

        trail_steps = make_trail_steps(raw_steps, title_cache)
        total_dur = sum(max(int((b[1] - b[0]) / 1000), b[2]) for b in sess_bounds.values())
        region = next((e["region"] for e in reversed(enriched) if e["region"] and not e["region"].startswith("中国·")), "") or next((e["region"] for e in reversed(enriched) if e["region"]), "")
        mk = marks_map.get(target_vid, {"status": "pending", "note": ""})

        return {
            "ok": True,
            "summary": {
                "leadCode": visitor_lead_code(target_vid),
                "vid": target_vid,
                "site": enriched[-1]["site"],
                "channel": ext_ev["channel"],
                "channelLabel": ext_ev["channelLabel"],
                "group": ext_ev["group"],
                "region": region,
                "ipMasked": next((e["ipMasked"] for e in reversed(enriched) if e["ipMasked"]), ""),
                "osBrowser": next((e["osBrowser"] for e in reversed(enriched) if e["osBrowser"]), ""),
                "device": enriched[-1]["device"],
                "referrer": next((e["referrer"] for e in enriched if e["referrer"]), ""),
                "searchKeyword": next((e["searchKeyword"] for e in enriched if e["searchKeyword"]), ""),
                "searchRank": next((e["searchRank"] for e in enriched if e["searchRank"] is not None), None),
                "aiDocPos": next((e["aiDocPos"] for e in enriched if e["aiDocPos"] is not None), None),
                "firstTime": enriched[0]["fullTimeStr"],
                "lastTime": enriched[-1]["fullTimeStr"],
                "durationSec": total_dur,
                "trail": [s["label"] for s in trail_steps],
                "trailSteps": trail_steps,
                "visitorSessions": len(sess_order),
                "visitorTotalPv": max(1, len(pv_evs)),
                "wecomCount": len(wecom_evs),
                "floatCount": len(float_evs),
                "hasWecom": len(wecom_evs) > 0,
                "markStatus": mk["status"],
                "markNote": mk["note"],
            },
            "events": enriched,
        }
    finally:
        conn.close()




def _b64u(data_bytes):
    return base64.urlsafe_b64encode(data_bytes).rstrip(b"=").decode("ascii")


def _sign_rs256_openssl(signing_input_bytes, private_key_pem):
    fd, tmp_key = tempfile.mkstemp(prefix="geopulse_gsc_", suffix=".pem")
    try:
        os.chmod(tmp_key, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as kf:
            kf.write(private_key_pem)
        proc = subprocess.run(
            ["openssl", "dgst", "-sha256", "-sign", tmp_key],
            input=signing_input_bytes,
            capture_output=True,
            timeout=10,
            check=True,
        )
        return proc.stdout
    finally:
        if os.path.exists(tmp_key):
            try:
                os.remove(tmp_key)
            except Exception:
                pass


def fetch_gsc_keywords(days=28, force_refresh=False):
    days = max(7, min(90, int(days or 28)))
    if not os.path.exists(GSC_KEY_PATH):
        return {"ok": False, "error": "GSC 密钥未配置", "rows": []}

    with GSC_LOCK:
        if not force_refresh and os.path.exists(GSC_CACHE_PATH):
            try:
                with open(GSC_CACHE_PATH, "r", encoding="utf-8") as cf:
                    cached = json.load(cf)
                if cached.get("days") == days and (time.time() - cached.get("fetchedAt", 0)) < GSC_CACHE_TTL:
                    return cached
            except Exception:
                pass

        try:
            with open(GSC_KEY_PATH, "r", encoding="utf-8") as kf:
                key = json.load(kf)
            now_s = int(time.time())
            hdr = _b64u(json.dumps({"alg": "RS256", "typ": "JWT"}, separators=(",", ":")).encode("utf-8"))
            claim = _b64u(
                json.dumps(
                    {
                        "iss": key["client_email"],
                        "scope": "https://www.googleapis.com/auth/webmasters.readonly",
                        "aud": "https://oauth2.googleapis.com/token",
                        "exp": now_s + 3600,
                        "iat": now_s,
                    },
                    separators=(",", ":"),
                ).encode("utf-8")
            )
            signing_input = f"{hdr}.{claim}".encode("ascii")
            sig = _b64u(_sign_rs256_openssl(signing_input, key["private_key"]))
            assertion = f"{hdr}.{claim}.{sig}"

            token_req = urllib.request.Request(
                "https://oauth2.googleapis.com/token",
                data=f"grant_type=urn:ietf:params:oauth:grant-type:jwt-bearer&assertion={assertion}".encode("utf-8"),
                headers={"Content-Type": "application/x-www-form-urlencoded"},
                method="POST",
            )
            with urllib.request.urlopen(token_req, timeout=15) as tr:
                token_data = json.loads(tr.read().decode("utf-8"))
            access_token = token_data.get("access_token")
            if not access_token:
                return {"ok": False, "error": "GSC Token 获取失败", "rows": []}

            end_dt = datetime.now(TZ_BJ).date()
            start_dt = end_dt - timedelta(days=days)
            body = json.dumps(
                {
                    "startDate": start_dt.strftime("%Y-%m-%d"),
                    "endDate": end_dt.strftime("%Y-%m-%d"),
                    "dimensions": ["query", "page"],
                    "rowLimit": 120,
                }
            ).encode("utf-8")
            q_req = urllib.request.Request(
                f"https://www.googleapis.com/webmasters/v3/sites/{urllib.request.quote(GSC_SITE_URL, safe='')}/searchAnalytics/query",
                data=body,
                headers={"Authorization": f"Bearer {access_token}", "Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(q_req, timeout=20) as qr:
                raw_data = json.loads(qr.read().decode("utf-8"))

            out = {
                "ok": True,
                "days": days,
                "startDate": start_dt.strftime("%Y-%m-%d"),
                "endDate": end_dt.strftime("%Y-%m-%d"),
                "fetchedAt": time.time(),
                "updatedAt": datetime.now(TZ_BJ).strftime("%m-%d %H:%M"),
                "rows": raw_data.get("rows") or [],
            }
            with open(GSC_CACHE_PATH, "w", encoding="utf-8") as cf:
                json.dump(out, cf, ensure_ascii=False)
            return out
        except Exception as e:
            if os.path.exists(GSC_CACHE_PATH):
                try:
                    with open(GSC_CACHE_PATH, "r", encoding="utf-8") as cf:
                        cached = json.load(cf)
                    cached["staleNote"] = f"缓存数据（实时拉取暂遇波动：{str(e)[:60]}）"
                    return cached
                except Exception:
                    pass
            return {"ok": False, "error": str(e)[:120], "rows": []}


def query_keywords_intel(days=28, force_refresh=False, site_filter=PRIMARY_SITE, exclude_test=True):
    gsc = fetch_gsc_keywords(days=days, force_refresh=force_refresh)
    brand_re = BRAND_KEYWORDS_RE

    with DB_LOCK:
        conn = get_db()
        title_cache = load_path_title_cache(conn)
        test_clause = " AND vid NOT IN (SELECT vid FROM lead_marks WHERE status = 'test')" if exclude_test else ""
        site_clause = " AND site = ?" if (site_filter and site_filter != "all") else ""
        params = [site_filter] if site_clause else []
        rt_rows = conn.execute(
            f"""
            SELECT ts_ms, channel, landing_path, path, referrer, query, region, vid
            FROM events
            WHERE is_bot = 0 {site_clause} {test_clause}
              AND (IFNULL(referrer, '') LIKE '%wd=%' OR IFNULL(referrer, '') LIKE '%word=%'
                   OR IFNULL(referrer, '') LIKE '%oq=%' OR IFNULL(referrer, '') LIKE '%query=%' OR IFNULL(referrer, '') LIKE '%?q=%' OR IFNULL(referrer, '') LIKE '%&q=%'
                   OR IFNULL(query, '') LIKE '%utm_term=%')
            ORDER BY ts_ms DESC
            LIMIT 500
            """,
            params,
        ).fetchall()
        conn.close()

    gsc_queries = []
    tot_clicks = 0
    tot_imp = 0
    nb_clicks = 0
    nb_imp = 0
    nb_count = 0
    for r in gsc.get("rows") or []:
        keys = r.get("keys") or []
        if not keys:
            continue
        q_txt = keys[0]
        page_url = keys[1] if len(keys) > 1 else "/"
        page_path = urlparse(page_url).path or "/"
        clicks = int(r.get("clicks") or 0)
        imp = int(r.get("impressions") or 0)
        ctr = round((r.get("ctr") or 0) * 100, 1)
        pos = round(float(r.get("position") or 0), 1)
        is_brand = bool(brand_re.search(q_txt))
        tot_clicks += clicks
        tot_imp += imp
        if not is_brand:
            nb_clicks += clicks
            nb_imp += imp
            nb_count += 1
        gsc_queries.append(
            {
                "query": q_txt,
                "clicks": clicks,
                "impressions": imp,
                "ctr": ctr,
                "position": pos,
                "page": page_path,
                "pageLabel": humanize_path(page_path, title_cache=title_cache),
                "isBrand": is_brand,
            }
        )

    # Aggregate real-time Baidu / search referrer keywords
    rt_map = {}
    for r in rt_rows:
        kw = extract_search_keyword(r["referrer"], r["query"])
        prev_kw = extract_prev_keyword(r["referrer"], kw)
        if not kw and not prev_kw:
            continue
        k = (kw, prev_kw, r["channel"])
        if k not in rt_map:
            dt = datetime.fromtimestamp(r["ts_ms"] / 1000.0, TZ_BJ)
            rt_map[k] = {
                "keyword": kw or "(未传当前词)",
                "prevKeyword": prev_kw,
                "channel": r["channel"],
                "channelLabel": CHANNEL_LABELS.get(r["channel"], r["channel"]),
                "count": 0,
                "vids": set(),
                "regions": [],
                "landingLabel": humanize_path(r["landing_path"], title_cache=title_cache),
                "latestTime": dt.strftime("%m-%d %H:%M"),
            }
        entry = rt_map[k]
        entry["count"] += 1
        entry["vids"].add(r["vid"])
        reg = normalize_region_display(r["region"] or "")
        if reg and reg not in entry["regions"] and len(entry["regions"]) < 4:
            entry["regions"].append(reg)

    realtime_list = []
    for entry in sorted(rt_map.values(), key=lambda x: (-x["count"], x["latestTime"])):
        realtime_list.append(
            {
                "keyword": entry["keyword"],
                "prevKeyword": entry["prevKeyword"],
                "channel": entry["channel"],
                "channelLabel": entry["channelLabel"],
                "count": entry["count"],
                "uv": len(entry["vids"]),
                "regions": entry["regions"],
                "landingLabel": entry["landingLabel"],
                "latestTime": entry["latestTime"],
            }
        )

    return {
        "ok": True,
        "gscOk": bool(gsc.get("ok")),
        "gscError": gsc.get("error", ""),
        "staleNote": gsc.get("staleNote", ""),
        "startDate": gsc.get("startDate", ""),
        "endDate": gsc.get("endDate", ""),
        "updatedAt": gsc.get("updatedAt", ""),
        "summary": {
            "totalClicks": tot_clicks,
            "totalImpressions": tot_imp,
            "queryCount": len(gsc_queries),
            "nonBrandCount": nb_count,
            "nonBrandClicks": nb_clicks,
            "nonBrandImpressions": nb_imp,
            "realtimeCount": len(realtime_list),
            "competitorHits": len([x for x in realtime_list if x["prevKeyword"]]),
        },
        "gscQueries": gsc_queries,
        "realtimeKeywords": realtime_list,
    }


class PulseHandler(BaseHTTPRequestHandler):
    server_version = "GeoPulseAnalytics/1.0"

    def log_message(self, fmt, *args):
        pass

    def _safe_write(self, data):
        try:
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _cors_headers(self):
        origin = self.headers.get("Origin") or "*"
        self.send_header("Access-Control-Allow-Origin", origin)
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Auth-Token")
        self.send_header("Access-Control-Max-Age", "86400")

    def _send_json(self, data, status=200):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        try:
            self.send_response(status)
            self._cors_headers()
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self._safe_write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _is_authed(self, qs):
        tok = self.headers.get("X-Auth-Token") or (qs.get("token", [""])[0])
        return tok == AUTH_TOKEN

    def do_OPTIONS(self):
        self.send_response(204)
        self._cors_headers()
        self.end_headers()

    def do_HEAD(self):
        self.send_response(200)
        self._cors_headers()
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()

    def do_GET(self):
        parsed = urlparse(self.path)
        pathname = parsed.path
        qs = parse_qs(parsed.query)

        if pathname == "/api/health":
            ga4_cfg = get_ga4_config()
            self._send_json({
                "ok": True,
                "service": "geo-pulse-analytics",
                "primarySite": PRIMARY_SITE,
                "stagingSite": STAGING_SITE,
                "version": "8.0",
                "theme": "miku-ga4-echarts",
                "gscConfigured": os.path.exists(GSC_KEY_PATH),
                "ga4Configured": bool(ga4_cfg.get("property_id") and ga4_cfg.get("measurement_id")),
                "ga4PropertyId": ga4_cfg.get("property_id", ""),
                "ga4MeasurementId": ga4_cfg.get("measurement_id", ""),
                "ga4MpEnabled": bool(ga4_cfg.get("mp_enabled", True)),
                "xdbLoaded": bool(XDB.buf),
                "time": datetime.now(TZ_BJ).isoformat(),
            })
            return

        if pathname == "/api/stats":
            if not self._is_authed(qs):
                self._send_json({"ok": False, "error": "unauthorized"}, status=401)
                return
            range_key = qs.get("range", ["7d"])[0]
            site_filter = qs.get("site", [PRIMARY_SITE])[0]
            exclude_test = qs.get("exclude_test", ["1"])[0] != "0"
            body = query_stats_cached_bytes(range_key, site_filter, exclude_test=exclude_test)
            try:
                self.send_response(200)
                self._cors_headers()
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self._safe_write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass
            return

        if pathname == "/api/keywords":
            if not self._is_authed(qs):
                self._send_json({"ok": False, "error": "unauthorized"}, status=401)
                return
            days = safe_int(qs.get("days", ["28"])[0], 28) or 28
            force_refresh = qs.get("refresh", ["0"])[0] == "1"
            site_filter = qs.get("site", [PRIMARY_SITE])[0]
            exclude_test = qs.get("exclude_test", ["1"])[0] != "0"
            self._send_json(query_keywords_intel(days=days, force_refresh=force_refresh, site_filter=site_filter, exclude_test=exclude_test))
            return

        if pathname == "/api/ga4":
            if not self._is_authed(qs):
                self._send_json({"ok": False, "error": "unauthorized"}, status=401)
                return
            range_key = qs.get("range", ["7d"])[0]
            force_refresh = qs.get("refresh", ["0"])[0] == "1"
            self._send_json(fetch_ga4_dashboard(range_key=range_key, force_refresh=force_refresh))
            return

        if pathname == "/api/realtime":
            if not self._is_authed(qs):
                self._send_json({"ok": False, "error": "unauthorized"}, status=401)
                return
            mode = qs.get("mode", ["merged"])[0]
            force_refresh = qs.get("refresh", ["0"])[0] == "1"
            self._send_json(fetch_realtime_overview(mode=mode, force=force_refresh))
            return

        if pathname == "/api/user-tech":
            if not self._is_authed(qs):
                self._send_json({"ok": False, "error": "unauthorized"}, status=401)
                return
            range_key = qs.get("range", ["7d"])[0]
            site_filter = qs.get("site", [PRIMARY_SITE])[0]
            exclude_test = qs.get("exclude_test", ["1"])[0] != "0"
            self._send_json(query_user_tech_intel(range_key=range_key, site_filter=site_filter, exclude_test=exclude_test))
            return

        if pathname == "/api/analytics":
            if not self._is_authed(qs):
                self._send_json({"ok": False, "error": "unauthorized"}, status=401)
                return
            range_key = qs.get("range", ["7d"])[0]
            site_filter = qs.get("site", [PRIMARY_SITE])[0]
            exclude_test = qs.get("exclude_test", ["1"])[0] != "0"
            force_ga4 = qs.get("refresh", ["0"])[0] == "1"
            self._send_json(query_ga4_analytics_suite(range_key=range_key, site_filter=site_filter, exclude_test=exclude_test, force_ga4=force_ga4))
            return

        if pathname == "/api/spiders":
            if not self._is_authed(qs):
                self._send_json({"ok": False, "error": "unauthorized"}, status=401)
                return
            range_key = qs.get("range", ["7d"])[0]
            site_filter = qs.get("site", [PRIMARY_SITE])[0]
            self._send_json(query_spider_monitor(DB_PATH, range_key=range_key, site_filter=site_filter))
            return

        if pathname == "/api/visitor":
            if not self._is_authed(qs):
                self._send_json({"ok": False, "error": "unauthorized"}, status=401)
                return
            vid = safe_str(qs.get("vid", [""])[0], 64)
            sid = safe_str(qs.get("sid", [""])[0], 64)
            self._send_json(query_visitor_journey(vid=vid, sid=sid))
            return

        if pathname == "/api/export.csv":
            if not self._is_authed(qs):
                self._send_json({"ok": False, "error": "unauthorized"}, status=401)
                return
            range_key = qs.get("range", ["7d"])[0]
            site_filter = qs.get("site", [PRIMARY_SITE])[0]
            mode = qs.get("mode", ["all"])[0]
            start_day, end_day, _, _, _ = parse_range_bounds(range_key)

            where_parts = ["is_bot = 0", "day_bj >= ?", "day_bj <= ?"]
            p = [start_day, end_day]
            if site_filter and site_filter != "all":
                where_parts.append("site = ?")
                p.append(site_filter)
            w_sql = " AND ".join(where_parts)

            buf = io.StringIO()
            buf.write("\ufeff")
            w = csv.writer(buf)

            conn = get_db()
            try:
                marks_map = load_lead_marks(conn)
                title_cache = load_path_title_cache(conn)
                if mode == "leads":
                    leads = build_deduped_leads(conn, w_sql, p, wecom_only=False, limit=5000, marks_map=marks_map, title_cache=title_cache, exclude_test=True)
                    w.writerow([
                        "客户线索号(按人去重)", "对账状态", "跟进备注", "最近触发时间(北京)", "首次到访时间",
                        "归属地省市", "脱敏IP", "首次引流渠道", "最高转化阶段", "直达企微次数", "弹窗扫码次数",
                        "累计来访次数", "意向课程/页面", "触发入口文案", "完整浏览轨迹(中文)", "浏览总页数",
                        "累计停留(秒)", "设备环境", "搜索词/排名位次", "原始来路", "站点",
                    ])
                    for e in leads:
                        stage = ("已直达企微·韩语" if e["target"] == "wecom_korea" else "已直达企微·通用") if e["leadStage"] == "wecom" else "仅弹窗扫码意向"
                        kw_or_rank = e["searchKeyword"]
                        if not kw_or_rank and e["channel"] == "doubao" and e["aiDocPos"] is not None:
                            kw_or_rank = f"豆包引用第#{e['aiDocPos'] + 1}位"
                        elif not kw_or_rank and e["searchRank"] is not None:
                            kw_or_rank = f"百度移动第#{e['searchRank']}位"
                        w.writerow([
                            e["leadCode"], LEAD_STATUS_LABELS.get(e["markStatus"], "待核对"), e["markNote"],
                            e["fullTimeStr"], e["fullFirstTimeStr"], e["region"] or "未知", e["ipMasked"],
                            e["channelLabel"], stage, e["wecomCount"], e["floatCount"], e["sessionCount"],
                            e["intentLabel"], e["triggerText"], " → ".join(e["trail"]), e["pageCount"],
                            e["durationSec"], e["osBrowser"] or e["device"], kw_or_rank, e["referrer"], e["site"],
                        ])
                else:
                    rows = conn.execute(
                        f"SELECT {EVENT_SELECT_COLS} FROM events WHERE {w_sql} AND vid NOT IN (SELECT vid FROM lead_marks WHERE status = 'test') ORDER BY ts_ms DESC LIMIT 5000", p
                    ).fetchall()
                    enriched = enrich_event_rows(conn, rows, marks_map, title_cache)
                    w.writerow([
                        "访客线索号", "精确时间(北京)", "归属地省市", "脱敏IP", "来源渠道", "渠道大类",
                        "动作类型", "意向课程/页面", "触发按钮文案", "完整浏览轨迹(中文)", "浏览页数",
                        "停留时长(秒)", "设备环境", "搜索词/排名位次", "原始来路", "站点",
                    ])
                    for e in enriched:
                        act = "页面浏览"
                        if e["event"] == "wecom_click":
                            act = "直达企微·韩语" if e["target"] == "wecom_korea" else "直达企微·通用"
                        elif e["event"] == "float_open":
                            act = "弹窗扫码·选课购买" if e["target"] == "course_buy" else "弹窗扫码·咨询入口"
                        kw_or_rank = e["searchKeyword"]
                        if not kw_or_rank and e["channel"] == "doubao" and e["aiDocPos"] is not None:
                            kw_or_rank = f"豆包引用第#{e['aiDocPos'] + 1}位"
                        elif not kw_or_rank and e["searchRank"] is not None:
                            kw_or_rank = f"百度移动第#{e['searchRank']}位"
                        w.writerow([
                            e["leadCode"], e["fullTimeStr"], e["region"] or "未知", e["ipMasked"],
                            e["channelLabel"], e["group"], act, e["intentLabel"], e["triggerText"],
                            " → ".join(e["trail"]), e["pageCount"], e["durationSec"],
                            e["osBrowser"] or e["device"], kw_or_rank, e["referrer"], e["site"],
                        ])
            finally:
                conn.close()

            csv_bytes = buf.getvalue().encode("utf-8")
            fname = f"geopulse-leads-{range_key}.csv" if mode == "leads" else f"geopulse-events-{range_key}.csv"
            self.send_response(200)
            self._cors_headers()
            self.send_header("Content-Type", "text/csv; charset=utf-8")
            self.send_header("Content-Disposition", f'attachment; filename="{fname}"')
            self.send_header("Content-Length", str(len(csv_bytes)))
            self.end_headers()
            self._safe_write(csv_bytes)
            return

        rel = "index.html" if pathname in ("/", "") else pathname.lstrip("/")
        if ".." in rel:
            self.send_error(403)
            return
        file_path = os.path.join(STATIC_DIR, rel)
        if not os.path.isfile(file_path):
            file_path = os.path.join(STATIC_DIR, "index.html")
        ctype = "text/html; charset=utf-8"
        if file_path.endswith(".css"):
            ctype = "text/css; charset=utf-8"
        elif file_path.endswith(".js"):
            ctype = "application/javascript; charset=utf-8"
        elif file_path.endswith(".json"):
            ctype = "application/json; charset=utf-8"
        elif file_path.endswith(".svg"):
            ctype = "image/svg+xml"
        elif file_path.endswith(".png"):
            ctype = "image/png"
        elif file_path.endswith(".jpg") or file_path.endswith(".jpeg"):
            ctype = "image/jpeg"
        elif file_path.endswith(".webp"):
            ctype = "image/webp"
        elif file_path.endswith(".ico"):
            ctype = "image/x-icon"
        with open(file_path, "rb") as f:
            data = f.read()
        try:
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Cache-Control", "no-cache" if file_path.endswith(".html") else "public, max-age=300")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self._safe_write(data)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_POST(self):
        parsed = urlparse(self.path)
        pathname = parsed.path
        qs = parse_qs(parsed.query)

        length = int(self.headers.get("Content-Length") or 0)
        if length > 32768:
            self._send_json({"ok": False, "error": "payload too large"}, status=413)
            return
        raw = self.rfile.read(length) if length > 0 else b"{}"
        try:
            payload = json.loads(raw.decode("utf-8", errors="ignore") or "{}")
            if not isinstance(payload, dict):
                payload = {}
        except Exception:
            payload = {}

        if pathname == "/api/auth":
            code = safe_str(payload.get("passcode"), 64)
            if code == PASSCODE:
                self._send_json({"ok": True, "token": AUTH_TOKEN})
            else:
                self._send_json({"ok": False, "error": "访问口令不正确"}, status=401)
            return

        if pathname == "/api/lead-mark":
            if not self._is_authed(qs):
                self._send_json({"ok": False, "error": "unauthorized"}, status=401)
                return
            vid = safe_str(payload.get("vid"), 64)
            status = safe_str(payload.get("status"), 24)
            note = safe_str(payload.get("note"), 200)
            if not vid or status not in LEAD_STATUS_LABELS:
                self._send_json({"ok": False, "error": "invalid vid or status"}, status=400)
                return
            now_ts = int(time.time())
            with DB_LOCK:
                conn = get_db()
                conn.execute(
                    "INSERT OR REPLACE INTO lead_marks (vid, status, note, updated_at) VALUES (?, ?, ?, ?)",
                    (vid, status, note, now_ts),
                )
                conn.commit()
                conn.close()
            invalidate_stats_cache()
            if status in ("confirmed", "converted"):
                enqueue_cy7_event_to_ga4({
                    "vid": vid,
                    "sid": vid,
                    "site": PRIMARY_SITE,
                    "cy7_event": f"lead_{status}",
                    "channel": "crm_sales",
                    "channel_group": "direct",
                    "path": "/sales-lead-marked",
                    "page_title": f"销售标记:{LEAD_STATUS_LABELS.get(status, status)}",
                    "trigger_text": note[:60] if note else LEAD_STATUS_LABELS.get(status, status),
                    "is_bot": 0,
                    "force_send": True,
                })
            self._send_json({"ok": True, "vid": vid, "status": status, "note": note})
            return

        if pathname == "/api/ga4/config":
            if not self._is_authed(qs):
                self._send_json({"ok": False, "error": "unauthorized"}, status=401)
                return
            updated = update_ga4_config(payload)
            self._send_json({
                "ok": True,
                "propertyId": updated["property_id"],
                "measurementId": updated["measurement_id"],
                "mpEnabled": updated["mp_enabled"],
            })
            return

        if pathname == "/api/ga4/mp-test":
            if not self._is_authed(qs):
                self._send_json({"ok": False, "error": "unauthorized"}, status=401)
                return
            res = send_mp_event_sync({
                "vid": "cy7_mp_diag",
                "sid": f"diag_{int(time.time())}",
                "site": PRIMARY_SITE,
                "event_name": "cy7_mp_ping",
                "cy7_event": "mp_test",
                "channel": "cy7_admin",
                "channel_group": "direct",
                "path": "/cy7-ga4-diagnostic",
                "page_title": "cy7 GA4 连通性自检",
                "region": "系统自检",
                "device": "pc",
                "stay_sec": 3,
            }, debug_check=True)
            self._send_json(res)
            return

        if pathname == "/api/ga4/backfill-today":
            if not self._is_authed(qs):
                self._send_json({"ok": False, "error": "unauthorized"}, status=401)
                return
            limit = max(1, min(200, safe_int(payload.get("limit"), 80) or 80))
            self._send_json(backfill_today_to_ga4(limit=limit))
            return

        if pathname == "/api/clear-staging":
            if not self._is_authed(qs):
                self._send_json({"ok": False, "error": "unauthorized"}, status=401)
                return
            with DB_LOCK:
                conn = get_db()
                cur = conn.execute("DELETE FROM events WHERE site = ?", (STAGING_SITE,))
                deleted = cur.rowcount
                conn.commit()
                conn.close()
            invalidate_stats_cache()
            self._send_json({"ok": True, "deleted": deleted})
            return

        if pathname == "/api/collect":
            now_ms = int(time.time() * 1000)
            now_bj = datetime.fromtimestamp(now_ms / 1000.0, TZ_BJ)
            day_bj = now_bj.strftime("%Y-%m-%d")
            hour_bj = now_bj.hour

            ua = safe_str(self.headers.get("User-Agent"), 240)
            raw_ref_pre = safe_str(payload.get("referrer"), 400)
            xff = safe_str(self.headers.get("X-Forwarded-For") or self.client_address[0], 80).split(",")[0].strip()
            is_bot = 1 if (not ua or BOT_RE.search(ua) or SPAM_REF_RE.search(raw_ref_pre) or is_disguised_spider(ua, xff)) else 0
            ip_hash = hashlib.sha256(f"{xff}:{SALT}:{day_bj}".encode("utf-8")).hexdigest()[:16]
            ip_masked = mask_ip(xff)
            os_browser = parse_os_browser(ua)

            site = safe_str(payload.get("site"), 80) or PRIMARY_SITE
            event = safe_str(payload.get("event"), 32) or "pv"
            if event not in ("pv", "wecom_click", "float_open"):
                event = "pv"
            vid = safe_str(payload.get("vid"), 64) or f"ip_{ip_hash}"
            sid = safe_str(payload.get("sid"), 64) or f"s_{ip_hash}"

            region, needs_refine = resolve_ip_instant(xff, vid)

            channel = safe_str(payload.get("channel"), 32).lower() or "direct"
            channel_group = safe_str(payload.get("channel_group"), 24).lower() or "direct"
            landing_path = safe_str(payload.get("landing_path"), 240) or "/"
            path = safe_str(payload.get("path"), 240) or "/"
            raw_referrer = safe_str(payload.get("referrer"), 400)
            if BLOCKED_CLASSROOM_RE and (BLOCKED_CLASSROOM_RE.search(site) or BLOCKED_CLASSROOM_RE.search(raw_referrer)):
                channel = "classroom_return"
                channel_group = "referral"
            referrer = clean_external_referrer(raw_referrer)
            channel, channel_group = recover_channel_server_side(channel, channel_group, ua, raw_referrer, landing_path)
            query = safe_str(payload.get("query"), 400)
            device = "mobile" if safe_str(payload.get("device"), 16) == "mobile" else "pc"
            target = safe_str(payload.get("target"), 64)
            page_title = safe_str(payload.get("page_title"), 100)
            trigger_text = safe_str(payload.get("trigger_text"), 80)
            stay_sec = max(0, min(86400, safe_int(payload.get("stay_sec"), 0) or 0))

            ai_meta = payload.get("ai_meta") if isinstance(payload.get("ai_meta"), dict) else {}
            if not ai_meta and "flow_extra=" in query:
                q_parsed = parse_qs(query.lstrip("?"))
                fe = decode_flow_extra(q_parsed.get("flow_extra", [""])[0])
                if fe:
                    ai_meta = {
                        "f_link_type": q_parsed.get("f_link_type", [""])[0],
                        "doc_position": fe.get("doc_position"),
                        "inline_display_position": fe.get("inline_display_position"),
                        "doc_id": fe.get("doc_id", ""),
                    }
                    if channel in ("direct", "direct_dark", "referral"):
                        channel = "doubao"
                        channel_group = "ai"

            ai_link_type = safe_str(ai_meta.get("f_link_type"), 64)
            ai_doc_pos = safe_int(ai_meta.get("doc_position"))
            ai_inline_pos = safe_int(ai_meta.get("inline_display_position"))
            ai_doc_id = safe_str(ai_meta.get("doc_id"), 96)
            lead_code = visitor_lead_code(vid)

            os_browser = normalize_os_browser_for_channel(os_browser, channel)
            with DB_LOCK:
                conn = get_db()
                # 2.5s debounce for duplicate conversion taps by the same visitor
                if event in ("wecom_click", "float_open"):
                    dup = conn.execute(
                        "SELECT 1 FROM events WHERE vid = ? AND event = ? AND path = ? AND target = ? AND trigger_text = ? AND ts_ms >= ? LIMIT 1",
                        (vid, event, path, target, trigger_text, now_ms - 2500),
                    ).fetchone()
                    if dup:
                        conn.close()
                        self.send_response(204)
                        self._cors_headers()
                        self.end_headers()
                        return
                conn.execute(
                    """
                    INSERT INTO events (
                        ts_ms, day_bj, hour_bj, site, event, vid, sid,
                        channel, channel_group, landing_path, path, referrer, query,
                        device, target, ai_link_type, ai_doc_pos, ai_inline_pos, ai_doc_id,
                        ip_hash, ua_short, is_bot,
                        ip_masked, region, page_title, trigger_text, os_browser, stay_sec, lead_code
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        now_ms, day_bj, hour_bj, site, event, vid, sid,
                        channel, channel_group, landing_path, path, referrer, query,
                        device, target, ai_link_type, ai_doc_pos, ai_inline_pos, ai_doc_id,
                        ip_hash, ua[:140], is_bot,
                        ip_masked, region, page_title, trigger_text, os_browser, stay_sec, lead_code,
                    ),
                )
                conn.commit()
                conn.close()

            if needs_refine and not is_bot:
                schedule_ip_geo_refine(xff, vid, sid)

            if not is_bot and site == PRIMARY_SITE:
                enqueue_cy7_event_to_ga4({
                    "ts_ms": now_ms,
                    "site": site,
                    "cy7_event": event,
                    "vid": vid,
                    "sid": sid,
                    "channel": channel,
                    "channel_group": channel_group,
                    "path": path,
                    "referrer": referrer,
                    "device": device,
                    "target": target,
                    "region": region,
                    "page_title": page_title,
                    "trigger_text": trigger_text,
                    "stay_sec": stay_sec,
                    "is_bot": 0,
                })

            self.send_response(204)
            self._cors_headers()
            self.end_headers()
            return

        self.send_error(404)


if __name__ == "__main__":
    init_db()
    srv = ThreadingHTTPServer((HOST, PORT), PulseHandler)
    print(f"[cy7-phantom-analytics v6.0] Listening on http://{HOST}:{PORT} (XDB={'OK' if XDB.buf else 'NONE'}, GA4_ENGINE=READY, DB={DB_PATH})", flush=True)
    srv.serve_forever()
