import os
#!/usr/bin/env python3
"""
GeoPulse Analytics — Deep Analytics Engine — GA4-Native Deep Analytics Engine (analytics_engine.py)
Transforms raw SQLite + GA4 Data API signals into full Google Analytics 4 intelligence:
1. 6-Stage Lead Generation Funnel + Channel/Page CVR Attribution
2. New vs Returning Analysis + DAU/WAU/MAU Stickiness + 7-Day Cohort Retention Matrix
3. Session Depth & Engagement Stay-Time Distribution + Events Explorer
4. 7x24 Day-of-Week x Hour-of-Day Activity & Conversion Heatmap
5. Tech & Demographics with Engagement Rate & Conversion Rate per Device/OS/Browser/City
6. Live Page Stream for GA4-parity "页面实时浏览概况"
"""
import sqlite3
from datetime import datetime, timedelta, timezone

from ga4_bridge import _BRIDGE_CTX, fetch_ga4_dashboard
from realtime_engine import CHANNEL_LABELS_ZH, _canonical_city_key, geocode_location, humanize_page_label

TZ_BJ = timezone(timedelta(hours=8))

HIGH_INTENT_PATHS = ("/riyu", "/hanyu", "/deyu", "/fayu", "/xiyu", "/course", "/news/curriculum/", "/news/guides/", "/about")


def _range_days(range_key):
    today = datetime.now(TZ_BJ).date()
    today_s = today.strftime("%Y-%m-%d")
    if range_key == "today":
        return today_s, today_s, 1
    if range_key == "yesterday":
        y = (today - timedelta(days=1)).strftime("%Y-%m-%d")
        return y, y, 1
    if range_key == "30d":
        return (today - timedelta(days=29)).strftime("%Y-%m-%d"), today_s, 30
    if range_key == "all":
        return "2020-01-01", today_s, 90
    return (today - timedelta(days=6)).strftime("%Y-%m-%d"), today_s, 7


def query_ga4_analytics_suite(range_key="7d", site_filter=None, exclude_test=True, force_ga4=False):
    site_filter = site_filter or os.environ.get("GEO_PULSE_PRIMARY_SITE", "example.com")
    """Unified GA4-first analytics bundle powering Snapshot, Funnel, Acquisition, Retention, Demographics & Tech."""
    db_path = _BRIDGE_CTX.get("db_path")
    db_lock = _BRIDGE_CTX.get("db_lock")
    start_day, end_day, span_days = _range_days(range_key)

    ga4 = fetch_ga4_dashboard(range_key=range_key, force_refresh=force_ga4)
    if not db_path or not db_lock:
        return {"ok": True, "ga4": ga4}

    with db_lock:
        conn = sqlite3.connect(db_path, timeout=15.0)
        conn.row_factory = sqlite3.Row

        test_vids = {r[0] for r in conn.execute("SELECT vid FROM lead_marks WHERE status = 'test'")} if exclude_test else set()
        marks_map = {r["vid"]: r["status"] for r in conn.execute("SELECT vid, status FROM lead_marks").fetchall()}

        # 1. Historical first-seen day per visitor (for TRUE New vs Returning + Cohort Retention!)
        first_seen_sql = "SELECT vid, MIN(day_bj) AS first_day FROM events WHERE is_bot = 0"
        first_params = []
        if site_filter and site_filter != "all":
            first_seen_sql += " AND site = ?"
            first_params.append(site_filter)
        first_seen_sql += " GROUP BY vid"
        first_seen = {r["vid"]: r["first_day"] for r in conn.execute(first_seen_sql, first_params).fetchall()}

        # 2. Range events
        ev_sql = """
            SELECT ts_ms, day_bj, hour_bj, event, vid, sid, channel, channel_group,
                   landing_path, path, page_title, device, os_browser, region, stay_sec
            FROM events
            WHERE is_bot = 0 AND day_bj >= ? AND day_bj <= ?
        """
        ev_params = [start_day, end_day]
        if site_filter and site_filter != "all":
            ev_sql += " AND site = ?"
            ev_params.append(site_filter)
        ev_sql += " ORDER BY ts_ms ASC"
        rows = [r for r in conn.execute(ev_sql, ev_params).fetchall() if r["vid"] not in test_vids]

        # 2b. Previous-period events for Period-Over-Period comparison curves (include hour_bj!)
        prev_rows = []
        p_start, p_end = "", ""
        if span_days in (1, 7, 30):
            s_dt = datetime.strptime(start_day, "%Y-%m-%d").date()
            p_end = (s_dt - timedelta(days=1)).strftime("%Y-%m-%d")
            p_start = (s_dt - timedelta(days=span_days)).strftime("%Y-%m-%d")
            p_sql = "SELECT day_bj, hour_bj, event, vid, sid, stay_sec FROM events WHERE is_bot = 0 AND day_bj >= ? AND day_bj <= ?"
            p_params = [p_start, p_end]
            if site_filter and site_filter != "all":
                p_sql += " AND site = ?"
                p_params.append(site_filter)
            prev_rows = [r for r in conn.execute(p_sql, p_params).fetchall() if r["vid"] not in test_vids]
        first_db_day = min(first_seen.values()) if first_seen else start_day

        # 3. Stickiness (DAU / WAU / MAU) & 7-Day Cohort Retention (last 30 days)
        today_d = datetime.now(TZ_BJ).date()
        d30 = (today_d - timedelta(days=29)).strftime("%Y-%m-%d")
        d7 = (today_d - timedelta(days=6)).strftime("%Y-%m-%d")
        today_s = today_d.strftime("%Y-%m-%d")
        coh_sql = "SELECT vid, day_bj FROM events WHERE is_bot = 0 AND day_bj >= ?"
        coh_params = [d30]
        if site_filter and site_filter != "all":
            coh_sql += " AND site = ?"
            coh_params.append(site_filter)
        coh_rows = [r for r in conn.execute(coh_sql, coh_params).fetchall() if r["vid"] not in test_vids]
        conn.close()

    # -----------------------------------------------------------------------
    # Compute Stickiness (DAU / WAU / MAU) & 7-Day Cohort Matrix
    # -----------------------------------------------------------------------
    dau_set, wau_set, mau_set = set(), set(), set()
    vid_days = {}
    for r in coh_rows:
        v, d = r["vid"], r["day_bj"]
        mau_set.add(v)
        if d >= d7:
            wau_set.add(v)
        if d == today_s:
            dau_set.add(v)
        vid_days.setdefault(v, set()).add(d)

    dau, wau, mau = len(dau_set), len(wau_set), len(mau_set)
    stickiness = {
        "dau": dau,
        "wau": wau,
        "mau": mau,
        "dauWau": round(dau / wau * 100, 1) if wau else 0.0,
        "dauMau": round(dau / mau * 100, 1) if mau else 0.0,
        "wauMau": round(wau / mau * 100, 1) if mau else 0.0,
    }

    # Last 7 cohorts (D0..D6)
    cohorts = []
    for offset in range(6, -1, -1):
        c_date = today_d - timedelta(days=offset)
        c_str = c_date.strftime("%Y-%m-%d")
        c_vids = [v for v, fd in first_seen.items() if fd == c_str and v not in test_vids]
        base = len(c_vids)
        cells = []
        for day_n in range(0, 7):
            t_date = c_date + timedelta(days=day_n)
            if t_date > today_d:
                cells.append(None)
            else:
                t_str = t_date.strftime("%Y-%m-%d")
                if day_n == 0:
                    cells.append({"n": base, "pct": 100.0 if base else 0.0})
                else:
                    ret = sum(1 for v in c_vids if t_str in vid_days.get(v, set()))
                    cells.append({"n": ret, "pct": round(ret / base * 100, 1) if base else 0.0})
        cohorts.append({"day": c_str[5:], "fullDay": c_str, "newUsers": base, "cells": cells})

    # -----------------------------------------------------------------------
    # Per-Session & Per-Visitor Deep Aggregation (GA4 Engagement Definition!)
    # GA4 Engaged Session = (>= 2 page views) OR (duration >= 10s) OR (key conversion event)
    # -----------------------------------------------------------------------
    sessions = {}  # sid -> dict
    visitors = {}  # vid -> dict
    heatmap = [[0] * 24 for _ in range(7)]  # [dow 0=Mon..6=Sun][hour 0..23]
    heatmap_leads = [[0] * 24 for _ in range(7)]
    ev_counts = {"page_view": 0, "session_start": 0, "first_visit": 0, "consult_qr_open": 0, "generate_lead": 0, "qualify_lead": 0, "close_convert_lead": 0}
    ev_users = {k: set() for k in ev_counts}
    daily_map = {}  # day_bj -> metrics

    for r in rows:
        v = r["vid"]
        s = r["sid"] or v
        ts = r["ts_ms"]
        day = r["day_bj"]
        hr = int(r["hour_bj"] or 0)
        ev = r["event"]
        pth = r["path"] or "/"

        # Day-of-week heatmap
        try:
            dow = datetime.strptime(day, "%Y-%m-%d").weekday()
        except Exception:
            dow = 0
        if 0 <= dow < 7 and 0 <= hr < 24:
            if ev == "pv":
                heatmap[dow][hr] += 1
            elif ev in ("wecom_click", "float_open"):
                heatmap_leads[dow][hr] += 1

        # Visitor record
        is_new = first_seen.get(v, day) >= start_day
        if v not in visitors:
            visitors[v] = {
                "vid": v, "isNew": is_new, "firstChannel": r["channel"] or "direct",
                "firstGroup": r["channel_group"] or "direct", "landing": r["landing_path"] or pth,
                "device": "mobile" if r["device"] == "mobile" else "pc",
                "osBrowser": (r["os_browser"] or "").strip() or ("手机浏览器" if r["device"] == "mobile" else "桌面浏览器"),
                "region": r["region"] or "", "pvs": 0, "sessions": set(), "maxStay": 0,
                "highIntent": False, "qr": False, "wecom": False, "mark": marks_map.get(v, "pending"),
            }
        vr = visitors[v]
        vr["sessions"].add(s)
        if r["stay_sec"] and r["stay_sec"] > vr["maxStay"]:
            vr["maxStay"] = r["stay_sec"]
        if any(pth.startswith(hp) for hp in HIGH_INTENT_PATHS):
            vr["highIntent"] = True

        # Session record
        if s not in sessions:
            sessions[s] = {
                "sid": s, "vid": v, "day": day, "hour": hr, "channel": r["channel"] or "direct",
                "group": r["channel_group"] or "direct", "landing": r["landing_path"] or pth,
                "device": vr["device"], "osBrowser": vr["osBrowser"], "region": vr["region"],
                "minTs": ts, "maxTs": ts, "maxStay": int(r["stay_sec"] or 0),
                "pvs": 0, "conv": False, "events": 0,
            }
            ev_counts["session_start"] += 1
            ev_users["session_start"].add(v)
            if is_new and len(vr["sessions"]) == 1:
                ev_counts["first_visit"] += 1
                ev_users["first_visit"].add(v)

        sr = sessions[s]
        sr["maxTs"] = max(sr["maxTs"], ts)
        sr["maxStay"] = max(sr["maxStay"], int(r["stay_sec"] or 0))
        sr["events"] += 1

        # Daily series bucket
        if day not in daily_map:
            daily_map[day] = {"day": day, "label": day[5:], "uvs": set(), "newUvs": set(), "sids": set(), "engagedSids": set(), "pv": 0, "leads": set(), "events": 0}
        dm = daily_map[day]
        dm["uvs"].add(v)
        if is_new:
            dm["newUvs"].add(v)
        dm["sids"].add(s)
        dm["events"] += 1

        if ev == "pv":
            sr["pvs"] += 1
            vr["pvs"] += 1
            dm["pv"] += 1
            ev_counts["page_view"] += 1
            ev_users["page_view"].add(v)
        elif ev == "float_open":
            sr["conv"] = True
            vr["qr"] = True
            dm["leads"].add(v)
            ev_counts["consult_qr_open"] += 1
            ev_users["consult_qr_open"].add(v)
        elif ev == "wecom_click":
            sr["conv"] = True
            vr["wecom"] = True
            dm["leads"].add(v)
            ev_counts["generate_lead"] += 1
            ev_users["generate_lead"].add(v)

    # Mark GA4-style Engaged Sessions + Duration & Depth Buckets
    depth_buckets = {"1 页 (单页)": 0, "2 页": 0, "3-4 页": 0, "5+ 页 (深度)": 0}
    stay_buckets = {"< 10 秒": 0, "10-30 秒": 0, "30-120 秒": 0, "2-5 分钟": 0, "5 分钟+": 0}
    engaged_sids = set()
    engaged_vids = set()
    total_dur = 0

    for sr in sessions.values():
        dur = max(sr["maxStay"], int((sr["maxTs"] - sr["minTs"]) / 1000))
        dur = min(dur, 1800)  # cap idle tabs at 30m
        sr["dur"] = dur
        total_dur += dur
        is_eng = (sr["pvs"] >= 2) or (dur >= 10) or sr["conv"]
        sr["engaged"] = is_eng
        if is_eng:
            engaged_sids.add(sr["sid"])
            engaged_vids.add(sr["vid"])
            if sr["day"] in daily_map:
                daily_map[sr["day"]]["engagedSids"].add(sr["sid"])

        p = sr["pvs"]
        if p <= 1:
            depth_buckets["1 页 (单页)"] += 1
        elif p == 2:
            depth_buckets["2 页"] += 1
        elif p <= 4:
            depth_buckets["3-4 页"] += 1
        else:
            depth_buckets["5+ 页 (深度)"] += 1

        if dur < 10:
            stay_buckets["< 10 秒"] += 1
        elif dur < 30:
            stay_buckets["10-30 秒"] += 1
        elif dur < 120:
            stay_buckets["30-120 秒"] += 1
        elif dur < 300:
            stay_buckets["2-5 分钟"] += 1
        else:
            stay_buckets["5 分钟+"] += 1

    # Sales CRM marks counted as key events
    for vr in visitors.values():
        if vr["mark"] == "confirmed":
            ev_counts["qualify_lead"] += 1
            ev_users["qualify_lead"].add(vr["vid"])
        elif vr["mark"] == "converted":
            ev_counts["qualify_lead"] += 1
            ev_users["qualify_lead"].add(vr["vid"])
            ev_counts["close_convert_lead"] += 1
            ev_users["close_convert_lead"].add(vr["vid"])

    total_uv = len(visitors)
    new_uv = sum(1 for v in visitors.values() if v["isNew"])
    ret_uv = total_uv - new_uv
    total_sess = len(sessions)
    eng_sess = len(engaged_sids)
    eng_rate = round(eng_sess / total_sess * 100, 1) if total_sess else 0.0
    bounce_rate = round(100.0 - eng_rate, 1) if total_sess else 0.0
    avg_dur = int(round(total_dur / total_sess)) if total_sess else 0
    total_pv = ev_counts["page_view"]
    total_events = sum(ev_counts.values())
    lead_vids = [v for v in visitors.values() if v["qr"] or v["wecom"]]

    # -----------------------------------------------------------------------
    # 1. 6-Stage Strictly Monotonic Lead Generation Funnel (GA4 "挖掘潜在客户")
    # -----------------------------------------------------------------------
    st1 = total_uv
    st2 = sum(1 for v in visitors.values() if v["highIntent"] or v["vid"] in engaged_vids or v["qr"] or v["wecom"])
    st3 = sum(1 for v in visitors.values() if v["vid"] in engaged_vids or v["qr"] or v["wecom"])
    st4 = sum(1 for v in visitors.values() if v["qr"] or v["wecom"])
    st5 = sum(1 for v in visitors.values() if v["wecom"])
    st6 = sum(1 for v in visitors.values() if v["mark"] in ("confirmed", "converted"))
    funnel_stages = [
        {"step": 1, "name": "全站活跃访客 (Active Users)", "key": "uv", "count": st1},
        {"step": 2, "name": "高意向课程/攻略触达 (Course & Guide)", "key": "intent", "count": st2},
        {"step": 3, "name": "有效深度互动 (Engaged · ≥2页/≥10秒)", "key": "engaged", "count": st3},
        {"step": 4, "name": "触发咨询意向 (弹窗/企微)", "key": "qr", "count": st4},
        {"step": 5, "name": "直达企业微信 (generate_lead)", "key": "wecom", "count": st5},
        {"step": 6, "name": "销售已认领 / 成交 (qualify_lead)", "key": "qualified", "count": st6},
    ]
    for i, st in enumerate(funnel_stages):
        st["ofTotal"] = round(st["count"] / st1 * 100, 1) if st1 else 0.0
        prev_c = funnel_stages[i - 1]["count"] if i > 0 else st1
        st["stepRate"] = round(st["count"] / prev_c * 100, 1) if prev_c else 0.0

    # -----------------------------------------------------------------------
    # 2. First-User Acquisition vs Session Traffic Acquisition
    # -----------------------------------------------------------------------
    fu_map = {}
    ch_lp_map = {}  # ch -> { path -> {path, label, users, leads, wecom} }
    for vr in visitors.values():
        ch = vr["firstChannel"]
        d = fu_map.setdefault(ch, {"channel": ch, "label": CHANNEL_LABELS_ZH.get(ch, ch), "group": vr["firstGroup"], "users": 0, "newUsers": 0, "engaged": 0, "leads": 0, "wecom": 0})
        d["users"] += 1
        if vr["isNew"]:
            d["newUsers"] += 1
        if vr["vid"] in engaged_vids:
            d["engaged"] += 1
        if vr["qr"] or vr["wecom"]:
            d["leads"] += 1
        if vr["wecom"]:
            d["wecom"] += 1
        # Per-channel landing page drilldown
        lp = vr["landing"] or "/"
        lp_d = ch_lp_map.setdefault(ch, {}).setdefault(lp, {"path": lp, "label": humanize_page_label(lp, ""), "users": 0, "leads": 0, "wecom": 0})
        lp_d["users"] += 1
        if vr["qr"] or vr["wecom"]:
            lp_d["leads"] += 1
        if vr["wecom"]:
            lp_d["wecom"] += 1
    channel_landing_pages = {}
    for ch, lps in ch_lp_map.items():
        channel_landing_pages[ch] = sorted(
            [
                {**x, "cvr": round(x["leads"] / x["users"] * 100, 1) if x["users"] else 0.0}
                for x in lps.values()
            ],
            key=lambda x: (-x["users"], -x["leads"]),
        )[:15]
    first_user_acq = sorted(
        [
            {
                **d,
                "engagementRate": round(d["engaged"] / d["users"] * 100, 1) if d["users"] else 0.0,
                "cvr": round(d["leads"] / d["users"] * 100, 1) if d["users"] else 0.0,
            }
            for d in fu_map.values()
        ],
        key=lambda x: (-x["users"], -x["leads"]),
    )

    sess_ch_map = {}
    for sr in sessions.values():
        ch = sr["channel"]
        d = sess_ch_map.setdefault(ch, {"channel": ch, "label": CHANNEL_LABELS_ZH.get(ch, ch), "group": sr["group"], "vids": set(), "sessions": 0, "engaged": 0, "dur": 0, "events": 0, "convSess": 0})
        d["vids"].add(sr["vid"])
        d["sessions"] += 1
        if sr["engaged"]:
            d["engaged"] += 1
        d["dur"] += sr["dur"]
        d["events"] += sr["events"]
        if sr["conv"]:
            d["convSess"] += 1
    session_acq = sorted(
        [
            {
                "channel": d["channel"], "label": d["label"], "group": d["group"],
                "users": len(d["vids"]), "sessions": d["sessions"], "engagedSessions": d["engaged"],
                "engagementRate": round(d["engaged"] / d["sessions"] * 100, 1) if d["sessions"] else 0.0,
                "avgDuration": int(round(d["dur"] / d["sessions"])) if d["sessions"] else 0,
                "eventsPerSession": round(d["events"] / d["sessions"], 2) if d["sessions"] else 0.0,
                "leads": d["convSess"],
                "cvr": round(d["convSess"] / d["sessions"] * 100, 1) if d["sessions"] else 0.0,
            }
            for d in sess_ch_map.values()
        ],
        key=lambda x: (-x["sessions"], -x["users"]),
    )

    # -----------------------------------------------------------------------
    # 3. New vs Returning Performance Comparison (Education Goldmine!)
    # -----------------------------------------------------------------------
    new_list = [v for v in visitors.values() if v["isNew"]]
    ret_list = [v for v in visitors.values() if not v["isNew"]]

    def _summarize_segment(vlist, label, key):
        cnt = len(vlist)
        if not cnt:
            return {"key": key, "label": label, "users": 0, "share": 0.0, "avgPages": 0.0, "engagementRate": 0.0, "leads": 0, "cvr": 0.0}
        eng = sum(1 for v in vlist if v["vid"] in engaged_vids)
        lds = sum(1 for v in vlist if v["qr"] or v["wecom"])
        pvs = sum(v["pvs"] for v in vlist)
        return {
            "key": key, "label": label, "users": cnt,
            "share": round(cnt / total_uv * 100, 1) if total_uv else 0.0,
            "avgPages": round(pvs / cnt, 2),
            "engagementRate": round(eng / cnt * 100, 1),
            "leads": lds,
            "cvr": round(lds / cnt * 100, 1),
        }

    new_vs_returning = [
        _summarize_segment(new_list, "新访客 (New Users)", "new"),
        _summarize_segment(ret_list, "回访老客 (Returning Users)", "returning"),
    ]

    # -----------------------------------------------------------------------
    # 4. Tech & Demographics with Engagement Rate & Lead CVR
    # -----------------------------------------------------------------------
    dev_stats, os_stats, browser_stats, city_stats, prov_stats = {}, {}, {}, {}, {}
    for vr in visitors.values():
        is_e = 1 if vr["vid"] in engaged_vids else 0
        is_l = 1 if (vr["qr"] or vr["wecom"]) else 0

        # Device
        dk = vr["device"]
        dl = "手机端 Mobile" if dk == "mobile" else "桌面端 Desktop"
        d = dev_stats.setdefault(dk, {"label": dl, "users": 0, "engaged": 0, "leads": 0, "pvs": 0})
        d["users"] += 1; d["engaged"] += is_e; d["leads"] += is_l; d["pvs"] += vr["pvs"]

        # Parse OS / Browser cleanly from "Windows · Chrome"
        osb = vr["osBrowser"]
        if "·" in osb:
            os_n, br_n = [x.strip() for x in osb.split("·", 1)]
        else:
            os_n, br_n = osb, osb
        o = os_stats.setdefault(os_n, {"label": os_n, "users": 0, "engaged": 0, "leads": 0})
        o["users"] += 1; o["engaged"] += is_e; o["leads"] += is_l
        b = browser_stats.setdefault(br_n, {"label": br_n, "users": 0, "engaged": 0, "leads": 0})
        b["users"] += 1; b["engaged"] += is_e; b["leads"] += is_l

        # Geo (include "未知/历史未解析" so sum of all cities === 100% of activeUsers!)
        if vr["region"]:
            lbl, lon, lat, is_cn = geocode_location(vr["region"])
            ck = _canonical_city_key(lbl)
            c = city_stats.setdefault(ck, {"label": lbl, "lon": lon, "lat": lat, "isChina": is_cn, "users": 0, "engaged": 0, "leads": 0, "pvs": 0})
            c["users"] += 1; c["engaged"] += is_e; c["leads"] += is_l; c["pvs"] += vr["pvs"]

            prov = vr["region"].split("·", 1)[0].rstrip("省市自治区")
            if prov:
                p = prov_stats.setdefault(prov, {"label": prov, "users": 0, "engaged": 0, "leads": 0})
                p["users"] += 1; p["engaged"] += is_e; p["leads"] += is_l
        else:
            c = city_stats.setdefault("历史未解析", {"label": "历史未解析地区", "lon": None, "lat": None, "isChina": True, "users": 0, "engaged": 0, "leads": 0, "pvs": 0})
            c["users"] += 1; c["engaged"] += is_e; c["leads"] += is_l; c["pvs"] += vr["pvs"]

    def _fin(m, limit=20):
        return sorted(
            [
                {
                    **d,
                    "share": round(d["users"] / total_uv * 100, 1) if total_uv else 0.0,
                    "engagementRate": round(d["engaged"] / d["users"] * 100, 1) if d["users"] else 0.0,
                    "cvr": round(d["leads"] / d["users"] * 100, 1) if d["users"] else 0.0,
                }
                for d in m.values()
            ],
            key=lambda x: (-x["users"], -x["leads"]),
        )[:limit]

    # Build Trend Series: 24-hour HOURLY for today/yesterday, exact calendar DAILY for 7d/30d/all!
    if span_days == 1:
        cur_hr = {h: {"uvs": set(), "sids": set(), "eng": set(), "pv": 0, "leads": set(), "events": 0} for h in range(24)}
        for r in rows:
            h = max(0, min(23, int(r["hour_bj"] or 0)))
            s = r["sid"] or r["vid"]
            cur_hr[h]["uvs"].add(r["vid"]); cur_hr[h]["sids"].add(s); cur_hr[h]["events"] += 1
            if r["event"] == "pv":
                cur_hr[h]["pv"] += 1
            elif r["event"] in ("wecom_click", "float_open"):
                cur_hr[h]["leads"].add(r["vid"])
            if s in engaged_sids:
                cur_hr[h]["eng"].add(s)
        max_h = datetime.now(TZ_BJ).hour if range_key == "today" else 23
        daily_series = [
            {
                "day": f"{start_day} {h:02d}:00",
                "label": f"{h:02d}:00",
                "activeUsers": len(cur_hr[h]["uvs"]),
                "newUsers": len(cur_hr[h]["uvs"]),
                "sessions": len(cur_hr[h]["sids"]),
                "engagedSessions": len(cur_hr[h]["eng"]),
                "engagementRate": round(len(cur_hr[h]["eng"]) / len(cur_hr[h]["sids"]) * 100, 1) if cur_hr[h]["sids"] else 0.0,
                "pageViews": cur_hr[h]["pv"],
                "leads": len(cur_hr[h]["leads"]),
                "events": cur_hr[h]["events"],
            }
            for h in range(0, max_h + 1)
        ]
    else:
        # Fill full calendar days for 7d/30d so no dates are skipped
        if span_days in (7, 30):
            s_dt = datetime.strptime(start_day, "%Y-%m-%d").date()
            all_days = [(s_dt + timedelta(days=i)).strftime("%Y-%m-%d") for i in range(span_days)]
        else:
            all_days = sorted(daily_map.keys())
        daily_series = []
        for dy in all_days:
            dm = daily_map.get(dy)
            if dm:
                sc = len(dm["sids"])
                ec = len(dm["engagedSids"])
                daily_series.append({
                    "day": dy, "label": dy[5:],
                    "activeUsers": len(dm["uvs"]), "newUsers": len(dm["newUvs"]),
                    "sessions": sc, "engagedSessions": ec,
                    "engagementRate": round(ec / sc * 100, 1) if sc else 0.0,
                    "pageViews": dm["pv"], "leads": len(dm["leads"]), "events": dm["events"],
                })
            else:
                daily_series.append({
                    "day": dy, "label": dy[5:], "activeUsers": 0, "newUsers": 0,
                    "sessions": 0, "engagedSessions": 0, "engagementRate": 0.0,
                    "pageViews": 0, "leads": 0, "events": 0,
                })

    # Events Explorer (merge GA4 official events + cy7 events cleanly)
    ev_merged = {}
    for k, cnt in ev_counts.items():
        if cnt > 0:
            u = len(ev_users[k])
            ev_merged[k] = {
                "name": k, "count": cnt, "users": u, "perUser": round(cnt / u, 2) if u else 0.0,
                "isKey": k in ("generate_lead", "consult_qr_open", "qualify_lead", "close_convert_lead"),
                "source": "cy7",
            }
    for ge in ga4.get("events") or []:
        nm = ge["name"]
        if nm in ev_merged:
            ev_merged[nm]["count"] = max(ev_merged[nm]["count"], ge["count"])
            ev_merged[nm]["users"] = max(ev_merged[nm]["users"], ge["users"])
            ev_merged[nm]["source"] = "dual"
        else:
            ev_merged[nm] = {
                "name": nm, "count": ge["count"], "users": ge["users"], "perUser": ge.get("perUser", 1.0),
                "isKey": nm in ("generate_lead", "consult_qr_open", "qualify_lead", "close_convert_lead"),
                "source": "ga4",
            }
    events_explorer = sorted(ev_merged.values(), key=lambda x: (-int(x["isKey"]), -x["count"]))

    # Find Peak Hour/Day insight from 7x24 heatmap (both PV & Leads)
    dow_names = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]
    peak_dow, peak_hr, peak_val = 0, 14, 0
    lpeak_dow, lpeak_hr, lpeak_val = 0, 14, 0
    for d_i in range(7):
        for h_i in range(24):
            if heatmap[d_i][h_i] > peak_val:
                peak_val = heatmap[d_i][h_i]
                peak_dow, peak_hr = d_i, h_i
            if heatmap_leads[d_i][h_i] > lpeak_val:
                lpeak_val = heatmap_leads[d_i][h_i]
                lpeak_dow, lpeak_hr = d_i, h_i

    # -----------------------------------------------------------------------
    # 5. Previous-Period Comparison (Calendar-Aligned, null before DB start!) + Channel Stack + Exact Sankey
    # -----------------------------------------------------------------------
    p_uvs, p_sids, p_leads, p_wecom, p_eng_sids = set(), set(), set(), set(), set()
    p_pv = 0
    p_sess_pvs = {}
    p_day_map = {}
    p_hr_map = {h: {"uvs": set(), "sids": set(), "eng": set(), "pv": 0, "leads": set()} for h in range(24)}
    for r in prev_rows:
        v, s, d, ev = r["vid"], r["sid"] or r["vid"], r["day_bj"], r["event"]
        h = max(0, min(23, int(r["hour_bj"] or 0)))
        p_uvs.add(v); p_sids.add(s)
        pm = p_day_map.setdefault(d, {"uvs": set(), "sids": set(), "eng": set(), "pv": 0, "leads": set()})
        pm["uvs"].add(v); pm["sids"].add(s)
        p_hr_map[h]["uvs"].add(v); p_hr_map[h]["sids"].add(s)
        if ev == "pv":
            p_pv += 1; pm["pv"] += 1; p_hr_map[h]["pv"] += 1
            p_sess_pvs[s] = p_sess_pvs.get(s, 0) + 1
        elif ev in ("wecom_click", "float_open"):
            p_leads.add(v); pm["leads"].add(v); p_hr_map[h]["leads"].add(v); p_eng_sids.add(s)
            if ev == "wecom_click":
                p_wecom.add(v)
        if (r["stay_sec"] or 0) >= 10:
            p_eng_sids.add(s)
    for s, cnt in p_sess_pvs.items():
        if cnt >= 2:
            p_eng_sids.add(s)
    for r in prev_rows:
        s = r["sid"] or r["vid"]
        if s in p_eng_sids:
            p_day_map[r["day_bj"]]["eng"].add(s)
            p_hr_map[max(0, min(23, int(r["hour_bj"] or 0)))]["eng"].add(s)

    if span_days == 1 and p_start:
        prev_daily_sorted = [
            {
                "day": f"{p_start} {h:02d}:00",
                "activeUsers": len(p_hr_map[h]["uvs"]),
                "sessions": len(p_hr_map[h]["sids"]),
                "engagedSessions": len(p_hr_map[h]["eng"]),
                "engagementRate": round(len(p_hr_map[h]["eng"]) / len(p_hr_map[h]["sids"]) * 100, 1) if p_hr_map[h]["sids"] else 0.0,
                "pageViews": p_hr_map[h]["pv"],
                "leads": len(p_hr_map[h]["leads"]),
            }
            for h in range(len(daily_series))
        ]
    elif span_days in (7, 30) and p_start:
        ps_dt = datetime.strptime(p_start, "%Y-%m-%d").date()
        prev_daily_sorted = []
        for i in range(span_days):
            pdy = (ps_dt + timedelta(days=i)).strftime("%Y-%m-%d")
            if pdy < first_db_day:
                # Before DB existed: emit null so comparison dashed line breaks honestly instead of plunging to 0!
                prev_daily_sorted.append({
                    "day": pdy, "activeUsers": None, "sessions": None, "engagedSessions": None,
                    "engagementRate": None, "pageViews": None, "leads": None,
                })
            else:
                m = p_day_map.get(pdy)
                sc = len(m["sids"]) if m else 0
                ec = len(m["eng"]) if m else 0
                prev_daily_sorted.append({
                    "day": pdy,
                    "activeUsers": len(m["uvs"]) if m else 0,
                    "sessions": sc,
                    "engagedSessions": ec,
                    "engagementRate": round(ec / sc * 100, 1) if sc else 0.0,
                    "pageViews": m["pv"] if m else 0,
                    "leads": len(m["leads"]) if m else 0,
                })
    else:
        prev_daily_sorted = []
    # Compute exact valid data days in current & previous periods (prevents fake 7d-vs-3d +165% delta!)
    if span_days == 1:
        curr_valid_days = 1
        prev_valid_days = 1 if (p_start and p_start >= first_db_day) else 0
    elif span_days in (7, 30):
        s_dt_c = datetime.strptime(start_day, "%Y-%m-%d").date()
        curr_valid_days = sum(1 for i in range(span_days) if (s_dt_c + timedelta(days=i)).strftime("%Y-%m-%d") >= first_db_day)
        prev_valid_days = sum(1 for x in prev_daily_sorted if x.get("activeUsers") is not None)
    else:
        curr_valid_days = max(1, len(daily_series))
        prev_valid_days = 0

    prev_kpis = {
        "activeUsers": len(p_uvs),
        "sessions": len(p_sids),
        "engagedSessions": len(p_eng_sids),
        "engagementRate": round(len(p_eng_sids) / len(p_sids) * 100, 1) if p_sids else 0.0,
        "pageViews": p_pv,
        "keyEvents": len(p_leads),
        "wecomUsers": len(p_wecom),
        "cvr": round(len(p_leads) / len(p_uvs) * 100, 1) if p_uvs else 0.0,
        "currDays": curr_valid_days,
        "prevDays": prev_valid_days,
        "isPartialPrev": bool(prev_valid_days > 0 and prev_valid_days < curr_valid_days),
        "firstDbDay": first_db_day,
    }

    # Stacked Channel Breakdown (Hourly for today/yesterday, calendar-aligned daily for 7d/30d)
    if span_days == 1:
        max_h = datetime.now(TZ_BJ).hour if range_key == "today" else 23
        ch_hr = {h: {"day": f"{start_day} {h:02d}:00", "label": f"{h:02d}:00", "ai": 0, "search": 0, "social": 0, "direct": 0, "other": 0} for h in range(max_h + 1)}
        for sr in sessions.values():
            h = max(0, min(max_h, int(sr.get("hour", 0))))
            g = sr["group"]
            bucket = g if g in ("ai", "search", "social", "direct") else "other"
            ch_hr[h][bucket] += 1
        channel_daily_stack = [ch_hr[h] for h in range(max_h + 1)]
    else:
        ch_day_map = {}
        if span_days in (7, 30):
            s_dt = datetime.strptime(start_day, "%Y-%m-%d").date()
            for i in range(span_days):
                dy = (s_dt + timedelta(days=i)).strftime("%Y-%m-%d")
                ch_day_map[dy] = {"day": dy, "label": dy[5:], "ai": 0, "search": 0, "social": 0, "direct": 0, "other": 0}
        for sr in sessions.values():
            d = sr["day"]
            g = sr["group"]
            bucket = g if g in ("ai", "search", "social", "direct") else "other"
            m = ch_day_map.setdefault(d, {"day": d, "label": d[5:], "ai": 0, "search": 0, "social": 0, "direct": 0, "other": 0})
            m[bucket] += 1
        channel_daily_stack = [m for _, m in sorted(ch_day_map.items())]

    # GA4 Path Exploration Sankey (Forward + Exact Reverse Leads, 100% Conservation of Flow!)
    def _landing_bucket(pth):
        p = (pth or "/").split("?")[0].lower()
        if p in ("", "/", "/index.html", "/pc", "/pc/", "/mobile", "/mobile/"):
            return "官网首页"
        if "/japan" in p or "/riyu" in p or "日语" in p:
            return "核心产品页"
        if "/hanyu" in p or "韩语" in p:
            return "专题落地页"
        if "/germany" in p or "/french" in p or "/franch" in p or "/deyu" in p or "/fayu" in p:
            return "德法语课程页"
        if "/global" in p or "/study" in p:
            return "全球留学页"
        if "/news/" in p or p == "/news":
            return "测评与攻略文章"
        if "/course" in p:
            return "课程选课中心"
        if "/faculty" in p or "/about" in p or "/results" in p:
            return "品牌与师资页"
        return "其他内容页"

    link_c_l = {}
    link_l_o = {}
    triplet_map = {}
    top_ch_names = {c["label"] for c in first_user_acq[:7]}
    for vr in visitors.values():
        ch_lbl = CHANNEL_LABELS_ZH.get(vr["firstChannel"], vr["firstChannel"])
        if ch_lbl not in top_ch_names:
            ch_lbl = "其他渠道"
        src_node = f"渠道·{ch_lbl}"
        mid_node = f"着陆·{_landing_bucket(vr['landing'])}"
        if vr["wecom"]:
            out_node = "结果·直达企业微信"
        elif vr["qr"]:
            out_node = "结果·弹窗扫码咨询"
        elif vr["vid"] in engaged_vids:
            out_node = "结果·深度阅读离开"
        else:
            out_node = "结果·单页跳出"
        link_c_l[(src_node, mid_node)] = link_c_l.get((src_node, mid_node), 0) + 1
        link_l_o[(mid_node, out_node)] = link_l_o.get((mid_node, out_node), 0) + 1
        triplet_map[(src_node, mid_node, out_node)] = triplet_map.get((src_node, mid_node, out_node), 0) + 1

    sankey_nodes = set()
    sankey_links = []
    for (s, t), val in sorted(link_c_l.items(), key=lambda x: -x[1]):
        if val >= 1:
            sankey_nodes.add(s); sankey_nodes.add(t)
            sankey_links.append({"source": s, "target": t, "value": val})
    for (s, t), val in sorted(link_l_o.items(), key=lambda x: -x[1]):
        if val >= 1:
            sankey_nodes.add(s); sankey_nodes.add(t)
            sankey_links.append({"source": s, "target": t, "value": val})
    sankey_data = {"nodes": [{"name": n} for n in sorted(sankey_nodes)], "links": sankey_links}
    sankey_triplets = [
        {"ch": c, "lp": l, "out": o, "v": val}
        for (c, l, o), val in sorted(triplet_map.items(), key=lambda x: -x[1])
    ]

    # Miku Smart Insights (All view jump targets verified against v8.0 6-view nav!)
    miku_insights = []
    devs_fin = _fin(dev_stats, 5)
    if len(devs_fin) >= 2 and devs_fin[0]["cvr"] > 0 and devs_fin[1]["cvr"] > 0:
        hi_d, lo_d = (devs_fin[0], devs_fin[1]) if devs_fin[0]["cvr"] >= devs_fin[1]["cvr"] else (devs_fin[1], devs_fin[0])
        mult = round(hi_d["cvr"] / max(0.1, lo_d["cvr"]), 1)
        miku_insights.append({
            "tag": "终端转化机会", "view": "audience", "tone": "teal",
            "title": f"{hi_d['label'].split(' ')[0]}转化率达 {hi_d['cvr']}%，是{lo_d['label'].split(' ')[0]}的 {mult} 倍",
            "desc": f"当前{hi_d['label'].split(' ')[0]}贡献 {hi_d['leads']} 条线索（占比 {hi_d['share']}%），建议优先打磨移动端首屏咨询入口。",
        })
    top_cvr_ch = sorted([c for c in first_user_acq if c["users"] >= 8 and c["leads"] > 0 and c["channel"] not in ("pay_return", "classroom_return")], key=lambda x: -x["cvr"])
    if top_cvr_ch:
        bc = top_cvr_ch[0]
        miku_insights.append({
            "tag": "高ROI获客渠道", "view": "acquisition", "tone": "pink",
            "title": f"「{bc['label']}」线索转化率领跑全站（{bc['cvr']}%）",
            "desc": f"{bc['users']} 位访客产出 {bc['leads']} 条线索，互动率 {bc['engagementRate']}%，可加大该渠道内容投放。",
        })
    if new_vs_returning[1]["users"] > 0 and new_vs_returning[0]["cvr"] > 0:
        rmult = round(new_vs_returning[1]["cvr"] / new_vs_returning[0]["cvr"], 1)
        miku_insights.append({
            "tag": "回访留存杠杆", "view": "retention", "tone": "ai",
            "title": f"回访老客转化率 {new_vs_returning[1]['cvr']}%，达到新访客的 {rmult} 倍",
            "desc": f"回访学员人均阅读 {new_vs_returning[1]['avgPages']} 页（新客 {new_vs_returning[0]['avgPages']} 页），品牌词与口碑测评页二次承接极关键。",
        })
    if lpeak_val > 0:
        miku_insights.append({
            "tag": "黄金咨询时段", "view": "audience", "tone": "amber",
            "title": f"咨询转化最高峰出现在 {dow_names[lpeak_dow]} {lpeak_hr:02d}:00-{lpeak_hr:02d}:59",
            "desc": f"该时段单小时触发 {lpeak_val} 次咨询，建议在此前 1-2 小时发布抖音/小红书与安排企微秒回值班。",
        })

    return {
        "ok": True,
        "range": range_key,
        "spanDays": span_days,
        "firstDbDay": first_db_day,
        "snapshotKpis": {
            "activeUsers": total_uv,
            "newUsers": new_uv,
            "returningUsers": ret_uv,
            "sessions": total_sess,
            "engagedSessions": eng_sess,
            "engagementRate": eng_rate,
            "bounceRate": bounce_rate,
            "avgDuration": avg_dur,
            "pageViews": total_pv,
            "eventCount": total_events,
            "keyEvents": len(lead_vids),
            "wecomUsers": st5,
            "qrOnlyUsers": max(0, len(lead_vids) - st5),
            "cvr": round(len(lead_vids) / total_uv * 100, 1) if total_uv else 0.0,
        },
        "prevKpis": prev_kpis,
        "dailySeries": daily_series,
        "prevDailySeries": prev_daily_sorted,
        "channelDailyStack": channel_daily_stack,
        "channelLandingPages": channel_landing_pages,
        "sankey": sankey_data,
        "sankeyTriplets": sankey_triplets,
        "mikuInsights": miku_insights,
        "funnel": funnel_stages,
        "firstUserAcquisition": first_user_acq,
        "sessionAcquisition": session_acq,
        "newVsReturning": new_vs_returning,
        "stickiness": stickiness,
        "cohorts": cohorts,
        "depthBuckets": [{"label": k, "count": v} for k, v in depth_buckets.items()],
        "stayBuckets": [{"label": k, "count": v} for k, v in stay_buckets.items()],
        "eventsExplorer": events_explorer,
        "heatmap": {
            "dowLabels": dow_names,
            "pvGrid": heatmap,
            "leadGrid": heatmap_leads,
            "peakLabel": f"{dow_names[peak_dow]} {peak_hr:02d}:00-{peak_hr:02d}:59（{peak_val} PV）" if peak_val else "累计中",
            "leadPeakLabel": f"{dow_names[lpeak_dow]} {lpeak_hr:02d}:00-{lpeak_hr:02d}:59（{lpeak_val} 次咨询转化）" if lpeak_val else "累计中",
        },
        "demographics": {
            "cities": _fin(city_stats, 1000),
            "provinces": _fin(prov_stats, 60),
            "ga4Languages": ga4.get("languages") or [],
            "ga4Geos": ga4.get("geos") or [],
        },
        "tech": {
            "devices": _fin(dev_stats, 10),
            "os": _fin(os_stats, 100),
            "browsers": _fin(browser_stats, 100),
            "ga4Devices": ga4.get("devices") or [],
            "ga4Os": ga4.get("operatingSystems") or [],
            "ga4Browsers": ga4.get("browsers") or [],
            "ga4Resolutions": ga4.get("resolutions") or [],
        },
        "ga4": ga4,
    }
