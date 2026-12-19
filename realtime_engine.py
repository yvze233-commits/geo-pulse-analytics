import os
#!/usr/bin/env python3
"""
GeoPulse Analytics — Realtime Command & User/Tech Engine — Realtime Command & User/Tech Engine (realtime_engine.py)
Powers:
1. GET /api/realtime?mode=merged|ga4|cy7
   - Exact GA4 Realtime Overview parity:
     * 30-min & 5-min Active Users + 30-bar minute-by-minute histogram
     * Geocoded city/country pins (China 180+ cities + Global hubs) for P5 Tactical Map
     * 6 Realtime Cards: First-User Source, Audience Segments, Page Titles & Screens,
       Event Counts, Key Conversion Events, User Attributes (Device/OS/Geo)
     * Live User Snapshot (individual visitor minute-by-minute event timeline)
2. GET /api/user-tech?range=...
   - Combined cy7 + GA4 Demographics (Geo map/table) & Tech (Devices, OS, Browsers)
"""
import re
import sqlite3
import threading
import time
from datetime import datetime, timedelta, timezone

from ga4_bridge import (
    _BRIDGE_CTX,
    _ga4_api_post,
    _get_ga4_access_token,
    _i,
    get_ga4_config,
)

TZ_BJ = timezone(timedelta(hours=8))
PRIMARY_SITE = os.environ.get("GEO_PULSE_PRIMARY_SITE", "example.com")

_RT_GA4_CACHE = {"ts": 0.0, "data": None}
_RT_GA4_LOCK = threading.Lock()
RT_GA4_TTL = 180.0  # 3 minutes (protects hourly GA4 Realtime API token quota)

# ---------------------------------------------------------------------------
# Comprehensive China + Global Geocoder (Normalized Chinese Name + [lon, lat])
# ---------------------------------------------------------------------------
CITY_COORDS = {
    # Tier-1 & Municipalities
    "北京": (116.40, 39.90), "上海": (121.47, 31.23), "广州": (113.26, 23.13), "深圳": (114.06, 22.54),
    "天津": (117.20, 39.08), "重庆": (106.55, 29.56), "香港": (114.17, 22.32), "澳门": (113.54, 22.20),
    "台北": (121.56, 25.03), "台湾": (121.00, 23.70),
    # Guangdong
    "佛山": (113.12, 23.02), "东莞": (113.75, 23.02), "珠海": (113.57, 22.27), "惠州": (114.42, 23.11),
    "中山": (113.39, 22.52), "江门": (113.08, 22.58), "汕头": (116.68, 23.35), "湛江": (110.36, 21.27),
    "肇庆": (112.47, 23.05), "茂名": (110.92, 21.66), "揭阳": (116.37, 23.55), "梅州": (116.12, 24.29),
    "清远": (113.06, 23.68), "韶关": (113.60, 24.81), "潮州": (116.62, 23.66), "河源": (114.70, 23.74),
    "云浮": (112.04, 22.92), "阳江": (111.98, 21.86), "汕尾": (115.37, 22.79), "广东": (113.26, 23.13),
    # Yangtze River Delta
    "杭州": (120.15, 30.28), "宁波": (121.55, 29.87), "温州": (120.70, 28.00), "嘉兴": (120.76, 30.75),
    "绍兴": (120.58, 30.00), "金华": (119.65, 29.08), "台州": (121.42, 28.66), "湖州": (120.09, 30.89),
    "丽水": (119.92, 28.47), "衢州": (118.87, 28.94), "舟山": (122.21, 29.99), "浙江": (120.15, 30.28),
    "南京": (118.80, 32.06), "苏州": (120.59, 31.30), "无锡": (120.31, 31.49), "常州": (119.97, 31.81),
    "南通": (120.89, 31.98), "徐州": (117.28, 34.21), "扬州": (119.41, 32.39), "盐城": (120.16, 33.35),
    "泰州": (119.92, 32.46), "镇江": (119.42, 32.19), "淮安": (119.02, 33.61), "连云港": (119.22, 34.60),
    "宿迁": (118.28, 33.96), "江苏": (118.80, 32.06),
    "合肥": (117.23, 31.82), "芜湖": (118.43, 31.35), "蚌埠": (117.39, 32.92), "阜阳": (115.81, 32.89),
    "安庆": (117.06, 30.54), "马鞍山": (118.51, 31.67), "滁州": (118.32, 32.30), "宿州": (116.96, 33.65),
    "六安": (116.52, 31.74), "黄山": (118.34, 29.71), "安徽": (117.23, 31.82),
    # Central & Southwest
    "武汉": (114.30, 30.60), "宜昌": (111.29, 30.69), "襄阳": (112.12, 32.01), "荆州": (112.24, 30.33),
    "十堰": (110.80, 32.63), "黄石": (115.04, 30.20), "湖北": (114.30, 30.60),
    "长沙": (112.94, 28.23), "株洲": (113.13, 27.83), "湘潭": (112.94, 27.83), "衡阳": (112.57, 26.89),
    "岳阳": (113.13, 29.36), "常德": (111.70, 29.03), "郴州": (113.01, 25.77), "邵阳": (111.47, 27.24),
    "永州": (111.61, 26.42), "怀化": (110.00, 27.57), "娄底": (112.00, 27.70), "张家界": (110.48, 29.12), "湖南": (112.94, 28.23),
    "郑州": (113.63, 34.75), "洛阳": (112.45, 34.62), "新乡": (113.93, 35.30), "南阳": (112.53, 32.99),
    "开封": (114.31, 34.80), "安阳": (114.39, 36.10), "商丘": (115.66, 34.41), "许昌": (113.85, 34.04),
    "平顶山": (113.19, 33.77), "周口": (114.70, 33.63), "信阳": (114.09, 32.15), "河南": (113.63, 34.75),
    "南昌": (115.86, 28.68), "赣州": (114.94, 25.83), "九江": (116.00, 29.71), "上饶": (117.94, 28.45),
    "宜春": (114.42, 27.81), "吉安": (114.99, 27.11), "抚州": (116.36, 27.95), "江西": (115.86, 28.68),
    "成都": (104.07, 30.67), "绵阳": (104.68, 31.47), "德阳": (104.40, 31.13), "南充": (106.11, 30.84),
    "宜宾": (104.64, 28.75), "泸州": (105.44, 28.87), "乐山": (103.77, 29.55), "眉山": (103.85, 30.08),
    "达州": (107.47, 31.21), "四川": (104.07, 30.67),
    "贵阳": (106.63, 26.65), "遵义": (106.93, 27.73), "贵州": (106.63, 26.65),
    "昆明": (102.83, 24.88), "曲靖": (103.80, 25.49), "大理": (100.27, 25.61), "云南": (102.83, 24.88),
    "拉萨": (91.11, 29.65), "西藏": (91.11, 29.65),
    # Fujian & South
    "福州": (119.30, 26.08), "厦门": (118.09, 24.48), "泉州": (118.68, 24.87), "漳州": (117.65, 24.51),
    "莆田": (119.01, 25.45), "宁德": (119.55, 26.67), "龙岩": (117.02, 25.08), "福建": (119.30, 26.08),
    "南宁": (108.37, 22.82), "柳州": (109.43, 24.33), "桂林": (110.29, 25.27), "玉林": (110.18, 22.65),
    "北海": (109.12, 21.48), "广西": (108.37, 22.82),
    "海口": (110.20, 20.04), "三亚": (109.51, 18.25), "海南": (110.20, 20.04),
    # North & Shandong & Northeast & Northwest
    "济南": (117.12, 36.65), "青岛": (120.38, 36.07), "烟台": (121.45, 37.46), "潍坊": (119.16, 36.71),
    "临沂": (118.36, 35.10), "济宁": (116.59, 35.41), "淄博": (118.05, 36.81), "威海": (122.12, 37.51),
    "泰安": (117.09, 36.20), "德州": (116.36, 37.44), "菏泽": (115.48, 35.23), "山东": (117.12, 36.65),
    "石家庄": (114.51, 38.04), "唐山": (118.18, 39.63), "保定": (115.46, 38.87), "廊坊": (116.68, 39.54),
    "邯郸": (114.54, 36.63), "沧州": (116.84, 38.30), "秦皇岛": (119.60, 39.94), "河北": (114.51, 38.04),
    "太原": (112.55, 37.87), "大同": (113.30, 40.08), "运城": (111.01, 35.03), "山西": (112.55, 37.87),
    "呼和浩特": (111.75, 40.84), "包头": (109.84, 40.66), "鄂尔多斯": (109.78, 39.61), "内蒙古": (111.75, 40.84),
    "沈阳": (123.43, 41.80), "大连": (121.61, 38.91), "鞍山": (122.99, 41.11), "辽宁": (123.43, 41.80),
    "长春": (125.32, 43.82), "吉林": (126.55, 43.84),
    "哈尔滨": (126.53, 45.80), "大庆": (125.10, 46.59), "黑龙江": (126.53, 45.80),
    "西安": (108.94, 34.34), "咸阳": (108.71, 34.33), "宝鸡": (107.24, 34.36), "陕西": (108.94, 34.34),
    "兰州": (103.83, 36.06), "甘肃": (103.83, 36.06),
    "银川": (106.23, 38.49), "宁夏": (106.23, 38.49),
    "西宁": (101.78, 36.62), "青海": (101.78, 36.62),
    "乌鲁木齐": (87.62, 43.83), "新疆": (87.62, 43.83),
    # Global Hubs
    "东京": (139.69, 35.69), "大阪": (135.50, 34.69), "日本": (138.25, 36.20),
    "首尔": (126.98, 37.57), "釜山": (129.08, 35.18), "韩国": (127.77, 35.91),
    "新加坡": (103.82, 1.35), "吉隆坡": (101.69, 3.14), "美里": (113.99, 4.40), "马来西亚": (101.98, 4.21),
    "曼谷": (100.50, 13.76), "泰国": (100.99, 15.87), "越南": (105.85, 21.03), "印尼": (106.85, -6.21),
    "悉尼": (151.21, -33.87), "墨尔本": (144.96, -37.81), "澳大利亚": (133.78, -25.27), "新西兰": (174.78, -41.29),
    "伦敦": (-0.13, 51.51), "英国": (-1.50, 52.50), "柏林": (13.40, 52.52), "法兰克福": (8.68, 50.11),
    "德国": (10.45, 51.17), "巴黎": (2.35, 48.86), "法国": (2.21, 46.23), "西班牙": (-3.70, 40.42),
    "意大利": (12.50, 41.90), "荷兰": (4.90, 52.37), "俄罗斯": (37.62, 55.76),
    "纽约": (-74.01, 40.71), "洛杉矶": (-118.24, 34.05), "旧金山": (-122.42, 37.77), "圣何塞": (-121.89, 37.34),
    "西雅图": (-122.33, 47.61), "美国": (-98.58, 39.83), "多伦多": (-79.38, 43.65), "温哥华": (-123.12, 49.28),
    "加拿大": (-106.35, 56.13), "中国": (114.30, 30.60),
}

EN_TO_ZH = {
    "beijing": "北京", "shanghai": "上海", "guangzhou": "广州", "shenzhen": "深圳",
    "tianjin": "天津", "chongqing": "重庆", "hangzhou": "杭州", "chengdu": "成都",
    "wuhan": "武汉", "nanjing": "南京", "xian": "西安", "xi'an": "西安",
    "suzhou": "苏州", "changsha": "长沙", "zhangjiajie": "张家界", "zhengzhou": "郑州", "hefei": "合肥",
    "foshan": "佛山", "dongguan": "东莞", "zhuhai": "珠海", "huizhou": "惠州",
    "zhongshan": "中山", "jiangmen": "江门", "shantou": "汕头", "zhanjiang": "湛江",
    "ningbo": "宁波", "wenzhou": "温州", "wuxi": "无锡", "changzhou": "常州",
    "nantong": "南通", "fuzhou": "福州", "xiamen": "厦门", "quanzhou": "泉州",
    "jinan": "济南", "qingdao": "青岛", "yantai": "烟台", "shenyang": "沈阳",
    "dalian": "大连", "changchun": "长春", "harbin": "哈尔滨", "shijiazhuang": "石家庄",
    "taiyuan": "太原", "kunming": "昆明", "guiyang": "贵阳", "nanning": "南宁",
    "nanchang": "南昌", "haikou": "海口", "sanya": "三亚", "lanzhou": "兰州",
    "urumqi": "乌鲁木齐", "hohhot": "呼和浩特", "yinchuan": "银川", "xining": "西宁",
    "hong kong": "香港", "macau": "澳门", "macao": "澳门", "taipei": "台北", "taiwan": "台湾",
    "tokyo": "东京", "osaka": "大阪", "japan": "日本",
    "seoul": "首尔", "busan": "釜山", "south korea": "韩国", "korea": "韩国",
    "singapore": "新加坡", "kuala lumpur": "吉隆坡", "miri": "美里", "malaysia": "马来西亚",
    "bangkok": "曼谷", "thailand": "泰国", "vietnam": "越南", "indonesia": "印尼",
    "sydney": "悉尼", "melbourne": "墨尔本", "australia": "澳大利亚", "new zealand": "新西兰",
    "london": "伦敦", "united kingdom": "英国", "uk": "英国",
    "berlin": "柏林", "frankfurt": "法兰克福", "germany": "德国",
    "paris": "巴黎", "france": "法国", "spain": "西班牙", "italy": "意大利",
    "netherlands": "荷兰", "russia": "俄罗斯",
    "new york": "纽约", "los angeles": "洛杉矶", "san francisco": "旧金山",
    "san jose": "圣何塞", "seattle": "西雅图", "united states": "美国", "usa": "美国",
    "toronto": "多伦多", "vancouver": "温哥华", "canada": "加拿大", "china": "中国",
}

CHANNEL_LABELS_ZH = {
    "doubao": "豆包 AI", "deepseek": "DeepSeek", "kimi": "Kimi", "yuanbao": "腾讯元宝",
    "chatgpt": "ChatGPT", "perplexity": "Perplexity", "metaso": "秘塔搜索",
    "wenxin": "文心一言", "tongyi": "通义千问", "chatglm": "智谱清言",
    "claude": "Claude", "gemini": "Gemini", "grok": "Grok",
    "google": "谷歌搜索", "baidu": "百度搜索", "bing": "必应搜索", "sogou": "搜狗搜索",
    "toutiao": "头条搜索", "so360": "360 搜索", "quark": "夸克/神马",
    "wechat": "微信生态", "zhihu": "知乎", "xiaohongshu": "小红书", "douyin": "抖音",
    "bilibili": "B 站", "uc": "UC 浏览器", "qq": "QQ 内置", "weibo": "微博",
    "pay_return": "收银台回访", "classroom_return": "直播间回流", "direct": "品牌直达", "direct_dark": "深页暗流量", "referral": "其他外链",
}

PATH_SHORT_ZH = [
    ("/course/jp-0-n1", "日语 0-N1 班"), ("/course/jp-0-n2", "日语 0-N2 班"),
    ("/course/gaokao-jp", "高考/考研日语"), ("/course/kr-0-topik6", "韩语 0-T6 班"),
    ("/study/japan", "日本留学专题"), ("/study/korea", "韩国留学专题"),
    ("/tools/50yin", "五十音点读表"), ("/tools/40yin", "四十音点读表"),
    ("/products", "核心产品"), ("/pricing", "定价方案"), ("/docs", "文档中心"),
    ("/blog", "博客专栏"), ("/cases", "客户案例"), ("/solutions", "解决方案"),
    ("/course", "课程购买"), ("/about", "关于我们"), ("/faculty", "师资团队"),
    ("/results", "学员实证墙"), ("/complaint", "服务投诉"), ("/feedback", "服务投诉"),
    ("/app", "APP 下载"), ("/sitemap.html", "全站地图"),
]


def humanize_page_label(path="", raw_title=""):
    p = (path or "").strip()
    if p in ("", "/", "/index"):
        if not raw_title or "官网首页" in raw_title:
            return "官网首页"
    for prefix, lbl in PATH_SHORT_ZH:
        if p == prefix or p.startswith(prefix + "/"):
            return lbl
    t = (raw_title or "").strip()
    if t:
        # Clean SEO suffix & underscores for concise display
        if t.startswith("官网首页"):
            return "官网首页"
        if t.startswith("关于我们"):
            return "关于我们"
        short_t = re.split(r"[-_|｜_：:]", t)[0].strip()
        if short_t:
            return short_t[:18] + ("…" if len(short_t) > 18 else "")
        return t[:18]
    if p.startswith("/news/"):
        return "资讯文章"
    return p or "官网首页"


def geocode_location(region_str="", country="", city=""):
    """Normalize Chinese or GA4 English region/city/country into (label, lon, lat, is_china)."""
    # 1. Clean English GA4 city/country
    c_en = (city or "").strip()
    co_en = (country or "").strip()
    if c_en.lower() in ("(not set)", "not set", ""):
        c_en = ""
    if co_en.lower() in ("(not set)", "not set", ""):
        co_en = ""

    if region_str:
        reg = region_str.strip()
        if "·" in reg:
            p1, p2 = [x.strip() for x in reg.split("·", 1)]
            p2_clean = p2.rstrip("市州盟区县")
            p1_clean = p1.rstrip("省市自治区")
            if p2_clean in CITY_COORDS:
                lon, lat = CITY_COORDS[p2_clean]
                is_cn = p1_clean not in ("美国", "日本", "韩国", "马来西亚", "新加坡", "英国", "德国", "法国", "澳大利亚", "加拿大")
                return (f"{p1_clean}·{p2_clean}" if p1_clean != p2_clean else p2_clean, lon, lat, is_cn)
            if p2.lower() in EN_TO_ZH:
                zh = EN_TO_ZH[p2.lower()]
                lon, lat = CITY_COORDS.get(zh, (114.30, 30.60))
                return (zh, lon, lat, p1_clean in ("中国", "广东", "江苏", "浙江", "北京", "上海", "四川"))
            if p1_clean in CITY_COORDS:
                lon, lat = CITY_COORDS[p1_clean]
                is_cn = p1_clean not in ("美国", "日本", "韩国", "马来西亚", "新加坡", "英国", "德国", "法国", "澳大利亚", "加拿大")
                return (reg, lon, lat, is_cn)
        else:
            r_clean = reg.rstrip("省市自治区")
            if r_clean in CITY_COORDS:
                lon, lat = CITY_COORDS[r_clean]
                is_cn = r_clean not in ("美国", "日本", "韩国", "马来西亚", "新加坡", "英国", "德国", "法国", "澳大利亚", "加拿大")
                return (r_clean, lon, lat, is_cn)
            if reg.lower() in EN_TO_ZH:
                zh = EN_TO_ZH[reg.lower()]
                lon, lat = CITY_COORDS.get(zh, (114.30, 30.60))
                return (zh, lon, lat, zh not in ("美国", "日本", "韩国", "马来西亚", "新加坡", "英国", "德国", "法国", "澳大利亚", "加拿大"))

    if c_en:
        zh_c = EN_TO_ZH.get(c_en.lower(), c_en)
        zh_co = EN_TO_ZH.get(co_en.lower(), co_en)
        if zh_c in CITY_COORDS:
            lon, lat = CITY_COORDS[zh_c]
            is_cn = (co_en.lower() in ("china", "hong kong", "taiwan", "macau", ""))
            lbl = zh_c if is_cn else (f"{zh_co}·{zh_c}" if zh_co and zh_co != zh_c else zh_c)
            return (lbl, lon, lat, is_cn)
        if zh_co in CITY_COORDS:
            lon, lat = CITY_COORDS[zh_co]
            is_cn = (co_en.lower() in ("china", "hong kong", "taiwan", "macau"))
            return (f"{zh_co}·{zh_c}" if zh_co else zh_c, lon, lat, is_cn)

    if co_en:
        zh_co = EN_TO_ZH.get(co_en.lower(), co_en)
        if zh_co in CITY_COORDS:
            lon, lat = CITY_COORDS[zh_co]
            return (zh_co, lon, lat, co_en.lower() in ("china", "hong kong", "taiwan", "macau"))

    return ("未知地区", None, None, True)


def _canonical_city_key(label):
    """Deduplication key so '广东·广州' and '广州' merge into one pin."""
    if not label:
        return "unknown"
    if "·" in label:
        parts = label.split("·", 1)
        if parts[0] in ("马来西亚", "日本", "韩国", "美国", "英国", "德国", "法国", "澳大利亚", "加拿大"):
            return label
        return parts[1]
    return label


def _fetch_ga4_realtime_raw(force=False):
    now = time.time()
    with _RT_GA4_LOCK:
        if not force and _RT_GA4_CACHE["data"] is not None and (now - _RT_GA4_CACHE["ts"]) < RT_GA4_TTL:
            return _RT_GA4_CACHE["data"]

    cfg = get_ga4_config()
    pid = cfg.get("property_id") or os.environ.get("GEO_PULSE_GA4_PROPERTY_ID", "")
    out = {
        "connected": False,
        "error": "",
        "active30m": 0,
        "active5m": 0,
        "perMinute": [{"minAgo": m, "users": 0, "events": 0} for m in range(29, -1, -1)],
        "locations": [],
        "byPage": [],
        "byEvent": [],
        "byKeyEvent": [],
        "byAudience": [],
        "byUserAttr": [],
        "bySource": [],
    }
    try:
        token = _get_ga4_access_token()
        out["connected"] = True

        # 1. minutesAgo (30-min histogram + 5m count)
        try:
            m_res = _ga4_api_post(
                pid,
                "runRealtimeReport",
                {
                    "dimensions": [{"name": "minutesAgo"}],
                    "metrics": [{"name": "activeUsers"}, {"name": "eventCount"}],
                },
                token,
            )
            min_map = {}
            for r in m_res.get("rows") or []:
                m_ago = _i(r["dimensionValues"][0]["value"])
                u = _i(r["metricValues"][0]["value"])
                ev = _i(r["metricValues"][1]["value"])
                if 0 <= m_ago < 30:
                    min_map[m_ago] = (u, ev)
            per_min = []
            u5 = 0
            for m in range(29, -1, -1):
                u, ev = min_map.get(m, (0, 0))
                per_min.append({"minAgo": m, "users": u, "events": ev})
                if m < 5:
                    u5 = max(u5, u)
            out["perMinute"] = per_min
            out["active5m"] = u5
        except Exception:
            pass

        # 2. Totals (exact 30m activeUsers)
        try:
            tot_res = _ga4_api_post(
                pid,
                "runRealtimeReport",
                {"metrics": [{"name": "activeUsers"}, {"name": "screenPageViews"}, {"name": "eventCount"}]},
                token,
            )
            t_rows = tot_res.get("rows") or []
            if t_rows:
                out["active30m"] = _i(t_rows[0]["metricValues"][0]["value"])
        except Exception:
            pass

        # 3. Geo (country + city)
        try:
            g_res = _ga4_api_post(
                pid,
                "runRealtimeReport",
                {
                    "dimensions": [{"name": "country"}, {"name": "city"}],
                    "metrics": [{"name": "activeUsers"}, {"name": "screenPageViews"}],
                    "limit": 30,
                },
                token,
            )
            locs = []
            for r in g_res.get("rows") or []:
                co = r["dimensionValues"][0]["value"]
                ci = r["dimensionValues"][1]["value"]
                u = _i(r["metricValues"][0]["value"])
                pv = _i(r["metricValues"][1]["value"])
                lbl, lon, lat, is_cn = geocode_location("", co, ci)
                # Skip GA4 (not set) ghost rows (caused by server MP pings without client IP geo)
                if lbl == "未知地区":
                    continue
                locs.append({
                    "label": lbl,
                    "cityKey": _canonical_city_key(lbl),
                    "lon": lon,
                    "lat": lat,
                    "isChina": is_cn,
                    "users": u,
                    "views": pv,
                    "source": "ga4",
                })
            out["locations"] = locs
            if out["active30m"] == 0 and locs:
                out["active30m"] = sum(x["users"] for x in locs)
        except Exception:
            pass

        # 4. Pages (unifiedScreenName)
        try:
            p_res = _ga4_api_post(
                pid,
                "runRealtimeReport",
                {
                    "dimensions": [{"name": "unifiedScreenName"}],
                    "metrics": [{"name": "screenPageViews"}, {"name": "activeUsers"}],
                    "limit": 15,
                },
                token,
            )
            out["byPage"] = [
                {
                    "title": humanize_page_label("", r["dimensionValues"][0]["value"]),
                    "rawTitle": r["dimensionValues"][0]["value"][:68],
                    "path": "",
                    "views": _i(r["metricValues"][0]["value"]),
                    "users": _i(r["metricValues"][1]["value"]),
                    "source": "ga4",
                }
                for r in (p_res.get("rows") or [])
            ]
        except Exception:
            pass

        # 5. Events (eventName)
        try:
            e_res = _ga4_api_post(
                pid,
                "runRealtimeReport",
                {
                    "dimensions": [{"name": "eventName"}],
                    "metrics": [{"name": "eventCount"}, {"name": "activeUsers"}],
                    "limit": 20,
                },
                token,
            )
            key_set = {"generate_lead", "consult_qr_open", "qualify_lead", "close_convert_lead"}
            evs, kevs = [], []
            for r in e_res.get("rows") or []:
                nm = r["dimensionValues"][0]["value"]
                cnt = _i(r["metricValues"][0]["value"])
                u = _i(r["metricValues"][1]["value"])
                item = {"name": nm, "count": cnt, "users": u, "source": "ga4"}
                evs.append(item)
                if nm in key_set:
                    kevs.append(item)
            out["byEvent"] = evs
            out["byKeyEvent"] = kevs
        except Exception:
            pass

        # 6. Devices & Audience
        try:
            d_res = _ga4_api_post(
                pid,
                "runRealtimeReport",
                {
                    "dimensions": [{"name": "deviceCategory"}],
                    "metrics": [{"name": "activeUsers"}],
                },
                token,
            )
            dev_map = {"desktop": "桌面端 Desktop", "mobile": "手机端 Mobile", "tablet": "平板 Tablet"}
            out["byUserAttr"] = [
                {
                    "label": dev_map.get(r["dimensionValues"][0]["value"], r["dimensionValues"][0]["value"]),
                    "users": _i(r["metricValues"][0]["value"]),
                    "source": "ga4",
                }
                for r in (d_res.get("rows") or [])
            ]
        except Exception:
            pass

        try:
            a_res = _ga4_api_post(
                pid,
                "runRealtimeReport",
                {
                    "dimensions": [{"name": "audienceName"}],
                    "metrics": [{"name": "activeUsers"}],
                    "limit": 8,
                },
                token,
            )
            out["byAudience"] = [
                {
                    "label": r["dimensionValues"][0]["value"],
                    "users": _i(r["metricValues"][0]["value"]),
                    "source": "ga4",
                }
                for r in (a_res.get("rows") or [])
            ]
        except Exception:
            if out["active30m"] > 0:
                out["byAudience"] = [{"label": "All Users", "users": out["active30m"], "source": "ga4"}]

    except Exception as e:
        out["connected"] = False
        out["error"] = str(e)[:180]

    with _RT_GA4_LOCK:
        _RT_GA4_CACHE["ts"] = time.time()
        _RT_GA4_CACHE["data"] = out
    return out


def _query_cy7_realtime_raw():
    db_path = _BRIDGE_CTX.get("db_path")
    db_lock = _BRIDGE_CTX.get("db_lock")
    now_ms = int(time.time() * 1000)
    cut_30m = now_ms - 30 * 60 * 1000
    cut_5m = now_ms - 5 * 60 * 1000

    empty = {
        "active30m": 0,
        "active5m": 0,
        "perMinute": [{"minAgo": m, "users": 0, "events": 0} for m in range(29, -1, -1)],
        "locations": [],
        "bySource": [],
        "byAudience": [],
        "byPage": [],
        "byEvent": [],
        "byKeyEvent": [],
        "byUserAttr": [],
        "snapshotUsers": [],
        "activeVisitors": [],
        "liveStream": [],
    }
    if not db_path or not db_lock:
        return empty

    with db_lock:
        conn = sqlite3.connect(db_path, timeout=15.0)
        conn.row_factory = sqlite3.Row
        test_vids = {r[0] for r in conn.execute("SELECT vid FROM lead_marks WHERE status = 'test'")}
        rows = conn.execute(
            """
            SELECT ts_ms, event, vid, sid, channel, channel_group, path, page_title,
                   device, target, region, os_browser, lead_code, trigger_text
            FROM events
            WHERE is_bot = 0 AND site = ? AND ts_ms >= ?
            ORDER BY ts_ms DESC
            """,
            (PRIMARY_SITE, cut_30m),
        ).fetchall()
        conn.close()

    rows = [r for r in rows if r["vid"] not in test_vids]
    if not rows:
        return empty

    vids_30 = set()
    vids_5 = set()
    min_vids = {m: set() for m in range(30)}
    min_evs = {m: 0 for m in range(30)}

    loc_map = {}  # cityKey -> dict
    src_vids = {}  # channel -> set(vid)
    aud_vids = {
        "All Users · 全部活跃访客": set(),
        "SEO 搜索引擎访客": set(),
        "GEO AI 大模型访客": set(),
        "企微/扫码高意向线索": set(),
        "移动端访客 (Mobile)": set(),
        "桌面端访客 (Desktop)": set(),
    }
    page_map = {}  # path -> {title, views, vids}
    ev_counts = {}  # event_name -> {count, vids}
    attr_vids = {}  # attr_label -> set(vid)
    user_sessions = {}  # vid -> snapshot dict

    for r in rows:
        v = r["vid"]
        ts = r["ts_ms"]
        vids_30.add(v)
        if ts >= cut_5m:
            vids_5.add(v)
        m_ago = max(0, min(29, int((now_ms - ts) // 60000)))
        min_vids[m_ago].add(v)
        min_evs[m_ago] += 1

        # Geo
        lbl, lon, lat, is_cn = geocode_location(r["region"] or "")
        ckey = _canonical_city_key(lbl)
        if ckey not in loc_map:
            loc_map[ckey] = {
                "label": lbl, "cityKey": ckey, "lon": lon, "lat": lat, "isChina": is_cn,
                "vids": set(), "views": 0, "topPage": r["page_title"] or r["path"], "source": "cy7",
            }
        loc_map[ckey]["vids"].add(v)
        if r["event"] == "pv":
            loc_map[ckey]["views"] += 1

        # Source
        ch = r["channel"] or "direct"
        ch_lbl = CHANNEL_LABELS_ZH.get(ch, ch)
        src_vids.setdefault(ch_lbl, set()).add(v)

        # Audience
        aud_vids["All Users · 全部活跃访客"].add(v)
        if r["channel_group"] == "search":
            aud_vids["SEO 搜索引擎访客"].add(v)
        elif r["channel_group"] == "ai":
            aud_vids["GEO AI 大模型访客"].add(v)
        if r["event"] in ("wecom_click", "float_open"):
            aud_vids["企微/扫码高意向线索"].add(v)
        if r["device"] == "mobile":
            aud_vids["移动端访客 (Mobile)"].add(v)
        else:
            aud_vids["桌面端访客 (Desktop)"].add(v)

        # Page (clean short Chinese name!)
        if r["event"] == "pv":
            pth = r["path"] or "/"
            ptitle = humanize_page_label(pth, r["page_title"] or "")
            if pth not in page_map:
                page_map[pth] = {"title": ptitle, "rawTitle": (r["page_title"] or pth)[:68], "path": pth, "views": 0, "vids": set(), "source": "cy7"}
            page_map[pth]["views"] += 1
            page_map[pth]["vids"].add(v)

        # Event mapping to GA4 standard names
        ev_name = "page_view" if r["event"] == "pv" else ("generate_lead" if r["event"] == "wecom_click" else "consult_qr_open")
        if ev_name not in ev_counts:
            ev_counts[ev_name] = {"name": ev_name, "count": 0, "vids": set(), "source": "cy7"}
        ev_counts[ev_name]["count"] += 1
        ev_counts[ev_name]["vids"].add(v)

        # User Attr (OS/Browser + Device)
        attr = r["os_browser"] or ("手机端" if r["device"] == "mobile" else "桌面端")
        attr_vids.setdefault(attr, set()).add(v)

        # Aggregated Active Visitor (1 visitor = 1 clean row!)
        if v not in user_sessions:
            user_sessions[v] = {
                "vid": v,
                "sid": r["sid"] or v,
                "rawLeadCode": r["lead_code"] or f"L-{v[-4:].upper()}",
                "region": lbl,
                "isChina": is_cn,
                "lon": lon,
                "lat": lat,
                "channel": ch,
                "channelGroup": r["channel_group"] or "direct",
                "channelLabel": ch_lbl,
                "device": r["device"] or "pc",
                "osBrowser": attr,
                "firstTs": ts,
                "lastTs": ts,
                "hasWecom": False,
                "hasQr": False,
                "pvCount": 0,
                "timeline": [],
            }
        us = user_sessions[v]
        us["firstTs"] = min(us["firstTs"], ts)
        us["lastTs"] = max(us["lastTs"], ts)
        if r["event"] == "pv":
            us["pvCount"] += 1
        elif r["event"] == "wecom_click":
            us["hasWecom"] = True
        elif r["event"] == "float_open":
            us["hasQr"] = True
        us["timeline"].append({
            "ts": ts,
            "time": datetime.fromtimestamp(ts / 1000.0, TZ_BJ).strftime("%H:%M:%S"),
            "event": ev_name,
            "path": r["path"] or "/",
            "label": humanize_page_label(r["path"] or "/", r["page_title"] or r["trigger_text"] or ""),
        })

    per_min = [{"minAgo": m, "users": len(min_vids[m]), "events": min_evs[m]} for m in range(29, -1, -1)]
    locations = sorted(
        [
            {
                "label": d["label"], "cityKey": d["cityKey"], "lon": d["lon"], "lat": d["lat"],
                "isChina": d["isChina"], "users": len(d["vids"]), "views": d["views"],
                "topPage": d["topPage"], "source": "cy7",
            }
            for d in loc_map.values()
        ],
        key=lambda x: (-x["users"], -x["views"]),
    )
    by_source = sorted(
        [{"label": k, "users": len(v), "source": "cy7"} for k, v in src_vids.items()],
        key=lambda x: -x["users"],
    )
    by_audience = [
        {"label": k, "users": len(v), "source": "cy7"}
        for k, v in aud_vids.items()
        if len(v) > 0
    ]
    by_page = sorted(
        [{"title": d["title"], "path": d["path"], "views": d["views"], "users": len(d["vids"]), "source": "cy7"} for d in page_map.values()],
        key=lambda x: (-x["views"], -x["users"]),
    )[:15]
    by_event = sorted(
        [{"name": d["name"], "count": d["count"], "users": len(d["vids"]), "source": "cy7"} for d in ev_counts.values()],
        key=lambda x: -x["count"],
    )
    by_key_event = [e for e in by_event if e["name"] in ("generate_lead", "consult_qr_open", "qualify_lead", "close_convert_lead")]
    by_user_attr = sorted(
        [{"label": k, "users": len(v), "source": "cy7"} for k, v in attr_vids.items()],
        key=lambda x: -x["users"],
    )[:10]

    snapshots = sorted(user_sessions.values(), key=lambda x: -x["lastTs"])
    # Detect rapid stateless burst (e.g., >=3 distinct 1-PV visitors with identical region+osBrowser+channel within 60s)
    burst_vids = set()
    for i, a in enumerate(snapshots):
        if a["pvCount"] > 2 or a["hasWecom"] or a["hasQr"]:
            continue
        cluster = [a["vid"]]
        for j, b in enumerate(snapshots):
            if i == j:
                continue
            if b["region"] == a["region"] and b["osBrowser"] == a["osBrowser"] and b["channel"] == a["channel"] and abs(b["lastTs"] - a["lastTs"]) <= 60000:
                cluster.append(b["vid"])
        if len(cluster) >= 3:
            burst_vids.update(cluster)

    active_visitors = []
    for s in snapshots[:50]:
        is_lead = bool(s["hasWecom"] or s["hasQr"])
        tl_asc = list(reversed(s["timeline"]))  # oldest -> newest
        trail = []
        for ev in tl_asc:
            lbl_p = ev["label"]
            if not trail or trail[-1] != lbl_p:
                trail.append(lbl_p)
        s["isLead"] = is_lead
        s["leadCode"] = s["rawLeadCode"] if is_lead else f"V-{s['vid'][-4:].upper()}"
        s["status"] = "wecom" if s["hasWecom"] else ("qr" if s["hasQr"] else "browsing")
        s["statusLabel"] = "直达企微" if s["hasWecom"] else ("已弹扫码" if s["hasQr"] else "浏览中")
        s["lastTime"] = datetime.fromtimestamp(s["lastTs"] / 1000.0, TZ_BJ).strftime("%H:%M:%S")
        s["lastAgoSec"] = max(1, int((now_ms - s["lastTs"]) / 1000))
        s["eventCount"] = len(s["timeline"])
        s["pageCount"] = max(1, s["pvCount"])
        s["trail"] = trail[-5:]
        s["currentPage"] = trail[-1] if trail else "官网首页"
        s["suspectBurst"] = s["vid"] in burst_vids
        s["timeline"] = s["timeline"][:15]
        active_visitors.append({
            "vid": s["vid"], "sid": s["sid"], "visitorCode": s["leadCode"], "isLead": is_lead,
            "status": s["status"], "statusLabel": s["statusLabel"],
            "region": s["region"], "isChina": s["isChina"],
            "channel": s["channel"], "channelGroup": s["channelGroup"], "channelLabel": s["channelLabel"],
            "device": s["device"], "osBrowser": s["osBrowser"],
            "lastTime": s["lastTime"], "agoSec": s["lastAgoSec"],
            "pageCount": s["pageCount"], "trail": s["trail"], "currentPage": s["currentPage"],
            "suspectBurst": s["suspectBurst"], "site": PRIMARY_SITE,
        })

    live_stream = []
    for r in rows[:30]:
        ev_name = "page_view" if r["event"] == "pv" else ("generate_lead" if r["event"] == "wecom_click" else "consult_qr_open")
        lbl_loc, _, _, _ = geocode_location(r["region"] or "")
        live_stream.append({
            "vid": r["vid"],
            "sid": r["sid"] or r["vid"],
            "tsMs": r["ts_ms"],
            "site": PRIMARY_SITE,
            "time": datetime.fromtimestamp(r["ts_ms"] / 1000.0, TZ_BJ).strftime("%H:%M:%S"),
            "agoSec": max(1, int((now_ms - r["ts_ms"]) / 1000)),
            "leadCode": r["lead_code"] or f"V-{r['vid'][-4:].upper()}",
            "region": lbl_loc,
            "channelLabel": CHANNEL_LABELS_ZH.get(r["channel"] or "direct", r["channel"] or "direct"),
            "event": ev_name,
            "title": humanize_page_label(r["path"] or "/", r["page_title"] or r["trigger_text"] or ""),
            "path": r["path"] or "/",
            "device": r["device"] or "pc",
            "osBrowser": r["os_browser"] or "",
        })

    return {
        "active30m": len(vids_30),
        "active5m": len(vids_5),
        "perMinute": per_min,
        "locations": locations,
        "bySource": by_source,
        "byAudience": by_audience,
        "byPage": by_page,
        "byEvent": by_event,
        "byKeyEvent": by_key_event,
        "byUserAttr": by_user_attr,
        "snapshotUsers": snapshots[:15],
        "activeVisitors": active_visitors,
        "liveStream": live_stream,
    }


def fetch_realtime_overview(mode="merged", force=False):
    mode = mode if mode in ("merged", "ga4", "cy7") else "merged"
    ga4 = _fetch_ga4_realtime_raw(force=force)
    cy7 = _query_cy7_realtime_raw()
    now_str = datetime.now(TZ_BJ).strftime("%H:%M:%S")

    if mode == "ga4":
        return {
            "ok": True,
            "mode": "ga4",
            "updatedAt": now_str,
            "ga4Connected": ga4["connected"],
            "ga4Error": ga4["error"],
            "active30m": ga4["active30m"],
            "active5m": ga4["active5m"],
            "cy7Active30m": cy7["active30m"],
            "ga4Active30m": ga4["active30m"],
            "perMinute": ga4["perMinute"],
            "locations": ga4["locations"],
            "overseasLocations": [x for x in ga4["locations"] if not x.get("isChina")],
            "bySource": ga4["bySource"] or cy7["bySource"],
            "byAudience": ga4["byAudience"],
            "byPage": ga4["byPage"],
            "byEvent": ga4["byEvent"],
            "byKeyEvent": ga4["byKeyEvent"],
            "byUserAttr": ga4["byUserAttr"],
            "snapshotUsers": cy7["snapshotUsers"],
            "activeVisitors": cy7["activeVisitors"],
            "liveStream": cy7["liveStream"],
        }

    if mode == "cy7":
        return {
            "ok": True,
            "mode": "cy7",
            "updatedAt": now_str,
            "ga4Connected": ga4["connected"],
            "ga4Error": ga4["error"],
            "active30m": cy7["active30m"],
            "active5m": cy7["active5m"],
            "cy7Active30m": cy7["active30m"],
            "ga4Active30m": ga4["active30m"],
            "perMinute": cy7["perMinute"],
            "locations": cy7["locations"],
            "overseasLocations": [x for x in cy7["locations"] if not x.get("isChina")],
            "bySource": cy7["bySource"],
            "byAudience": cy7["byAudience"],
            "byPage": cy7["byPage"],
            "byEvent": cy7["byEvent"],
            "byKeyEvent": cy7["byKeyEvent"],
            "byUserAttr": cy7["byUserAttr"],
            "snapshotUsers": cy7["snapshotUsers"],
            "activeVisitors": cy7["activeVisitors"],
            "liveStream": cy7["liveStream"],
        }

    # Merged Dual-Source Mode (Mathematically consistent: never double-count MP ghosts)
    per_min = []
    for i in range(30):
        c_m = cy7["perMinute"][i]
        g_m = ga4["perMinute"][i]
        per_min.append({
            "minAgo": c_m["minAgo"],
            "users": max(c_m["users"], g_m["users"]),
            "cy7Users": c_m["users"],
            "ga4Users": g_m["users"],
            "events": max(c_m["events"], g_m["events"]),
        })

    # Merge locations without double-counting the same users geolocated differently by cy7 vs GA4!
    # Both probes track the same primary site, so true active30m is max(local_probe, ga4_clean), NEVER sum!
    ga4_clean_30m = sum(x["users"] for x in ga4["locations"]) if ga4["locations"] else 0
    merged_active_30m = max(cy7["active30m"], ga4_clean_30m)
    merged_active_5m = min(merged_active_30m, max(cy7["active5m"], ga4["active5m"]))

    merged_locs = {}
    for loc in cy7["locations"]:
        merged_locs[loc["cityKey"]] = dict(loc)
    # Mark overlapping cities as dual first
    ga4_extra_candidates = []
    for loc in ga4["locations"]:
        k = loc["cityKey"]
        if k in merged_locs:
            merged_locs[k]["users"] = max(merged_locs[k]["users"], loc["users"])
            merged_locs[k]["views"] = max(merged_locs[k]["views"], loc["views"])
            merged_locs[k]["source"] = "dual"
        else:
            ga4_extra_candidates.append(loc)
    # Only add non-overlapping GA4 cities up to the remaining delta so sum(locations) === merged_active_30m!
    cur_loc_sum = sum(x["users"] for x in merged_locs.values())
    rem_delta = max(0, merged_active_30m - cur_loc_sum)
    # Prefer specific cities over generic "中国"
    ga4_extra_candidates.sort(key=lambda x: (x["label"] == "中国", -x["users"]))
    for loc in ga4_extra_candidates:
        if rem_delta <= 0:
            break
        take = min(loc["users"], rem_delta)
        item = dict(loc)
        item["users"] = take
        merged_locs[loc["cityKey"]] = item
        rem_delta -= take
    loc_list = sorted(merged_locs.values(), key=lambda x: (-x["users"], -x["views"]))
    merged_active_30m = max(merged_active_30m, sum(x["users"] for x in loc_list))

    # Ensure source card accounts for GA4-only visitors transparently so sums reconcile!
    merged_sources = [dict(s) for s in cy7["bySource"]]
    cy7_src_sum = sum(s["users"] for s in merged_sources)
    if merged_active_30m > cy7_src_sum:
        merged_sources.append({
            "label": "GA4 浏览器直报（未经过自建探针）",
            "users": merged_active_30m - cy7_src_sum,
            "source": "ga4",
        })

    # Merge Events (prefer GA4 rich events like scroll/user_engagement + cy7 conversions)
    ev_map = {}
    for e in ga4["byEvent"]:
        ev_map[e["name"]] = dict(e)
    for e in cy7["byEvent"]:
        if e["name"] in ev_map:
            ev_map[e["name"]]["count"] = max(ev_map[e["name"]]["count"], e["count"])
            ev_map[e["name"]]["users"] = max(ev_map[e["name"]]["users"], e["users"])
            ev_map[e["name"]]["source"] = "dual"
        else:
            ev_map[e["name"]] = dict(e)
    merged_evs = sorted(ev_map.values(), key=lambda x: -x["count"])
    merged_kevs = [e for e in merged_evs if e["name"] in ("generate_lead", "consult_qr_open", "qualify_lead", "close_convert_lead")]

    # Merge Pages (combine cy7 + GA4 pages, deduplicating by title prefix)
    merged_pages = list(cy7["byPage"])
    seen_titles = {p["title"][:18] for p in merged_pages}
    for gp in ga4["byPage"]:
        if gp["title"][:18] not in seen_titles:
            merged_pages.append(gp)
            seen_titles.add(gp["title"][:18])
    merged_pages = sorted(merged_pages, key=lambda x: -x["views"])[:15]

    return {
        "ok": True,
        "mode": "merged",
        "updatedAt": now_str,
        "ga4Connected": ga4["connected"],
        "ga4Error": ga4["error"],
        "active30m": merged_active_30m,
        "active5m": merged_active_5m,
        "cy7Active30m": cy7["active30m"],
        "ga4Active30m": ga4_clean_30m,
        "perMinute": per_min,
        "locations": loc_list,
        "overseasLocations": [x for x in loc_list if not x.get("isChina")],
        "bySource": merged_sources,
        "byAudience": cy7["byAudience"] or ga4["byAudience"],
        "byPage": merged_pages,
        "byEvent": merged_evs,
        "byKeyEvent": merged_kevs,
        "byUserAttr": cy7["byUserAttr"] or ga4["byUserAttr"],
        "snapshotUsers": cy7["snapshotUsers"],
        "activeVisitors": cy7["activeVisitors"],
        "liveStream": cy7["liveStream"],
    }


def query_user_tech_intel(range_key="7d", site_filter=PRIMARY_SITE, exclude_test=True):
    """Comprehensive Geo + Device + OS/Browser intelligence for User & Tech view."""
    db_path = _BRIDGE_CTX.get("db_path")
    db_lock = _BRIDGE_CTX.get("db_lock")
    today_bj = datetime.now(TZ_BJ).strftime("%Y-%m-%d")
    if range_key == "today":
        start_day, end_day = today_bj, today_bj
    elif range_key == "yesterday":
        y = (datetime.now(TZ_BJ).date() - timedelta(days=1)).strftime("%Y-%m-%d")
        start_day, end_day = y, y
    elif range_key == "30d":
        start_day, end_day = (datetime.now(TZ_BJ).date() - timedelta(days=29)).strftime("%Y-%m-%d"), today_bj
    elif range_key == "all":
        start_day, end_day = "2020-01-01", today_bj
    else:
        start_day, end_day = (datetime.now(TZ_BJ).date() - timedelta(days=6)).strftime("%Y-%m-%d"), today_bj

    if not db_path or not db_lock:
        return {"ok": True, "geos": [], "devices": [], "osBrowsers": [], "provinces": []}

    with db_lock:
        conn = sqlite3.connect(db_path, timeout=15.0)
        conn.row_factory = sqlite3.Row
        test_vids = {r[0] for r in conn.execute("SELECT vid FROM lead_marks WHERE status = 'test'")} if exclude_test else set()
        sql = "SELECT vid, event, region, device, os_browser FROM events WHERE is_bot = 0 AND day_bj >= ? AND day_bj <= ?"
        params = [start_day, end_day]
        if site_filter and site_filter != "all":
            sql += " AND site = ?"
            params.append(site_filter)
        rows = conn.execute(sql, params).fetchall()
        conn.close()

    geo_map = {}
    prov_map = {}
    dev_map = {"mobile": set(), "pc": set()}
    os_map = {}
    all_vids = set()

    for r in rows:
        v = r["vid"]
        if v in test_vids:
            continue
        all_vids.add(v)
        dev = "mobile" if r["device"] == "mobile" else "pc"
        dev_map[dev].add(v)

        osb = (r["os_browser"] or "").strip() or ("手机浏览器" if dev == "mobile" else "桌面浏览器")
        os_map.setdefault(osb, set()).add(v)

        reg = (r["region"] or "").strip()
        if reg:
            lbl, lon, lat, is_cn = geocode_location(reg)
            ckey = _canonical_city_key(lbl)
            if ckey not in geo_map:
                geo_map[ckey] = {"label": lbl, "cityKey": ckey, "lon": lon, "lat": lat, "isChina": is_cn, "vids": set(), "pv": 0, "leads": set()}
            geo_map[ckey]["vids"].add(v)
            if r["event"] == "pv":
                geo_map[ckey]["pv"] += 1
            elif r["event"] in ("wecom_click", "float_open"):
                geo_map[ckey]["leads"].add(v)

            prov = reg.split("·", 1)[0].rstrip("省市自治区")
            if prov:
                prov_map.setdefault(prov, set()).add(v)

    total_uv = max(1, len(all_vids))
    geos = sorted(
        [
            {
                "label": d["label"], "cityKey": d["cityKey"], "lon": d["lon"], "lat": d["lat"],
                "isChina": d["isChina"], "uv": len(d["vids"]), "pv": d["pv"], "leads": len(d["leads"]),
                "share": round(len(d["vids"]) / total_uv * 100, 1),
            }
            for d in geo_map.values()
        ],
        key=lambda x: (-x["uv"], -x["pv"]),
    )[:30]
    provinces = sorted(
        [{"name": k, "uv": len(v), "share": round(len(v) / total_uv * 100, 1)} for k, v in prov_map.items()],
        key=lambda x: -x["uv"],
    )[:20]
    devices = [
        {"key": "mobile", "label": "手机端 Mobile", "uv": len(dev_map["mobile"]), "share": round(len(dev_map["mobile"]) / total_uv * 100, 1)},
        {"key": "pc", "label": "桌面端 Desktop", "uv": len(dev_map["pc"]), "share": round(len(dev_map["pc"]) / total_uv * 100, 1)},
    ]
    os_browsers = sorted(
        [{"label": k, "uv": len(v), "share": round(len(v) / total_uv * 100, 1)} for k, v in os_map.items()],
        key=lambda x: -x["uv"],
    )[:14]

    return {
        "ok": True,
        "totalUv": len(all_vids),
        "geos": geos,
        "provinces": provinces,
        "devices": devices,
        "osBrowsers": os_browsers,
    }
