#!/usr/bin/env python3
"""
GeoPulse Analytics v1.0 — Google Analytics 4 Bidirectional Bridge (ga4_bridge.py)
1. GeoPulse -> GA4 (Measurement Protocol):
   - Zero-latency async background queue forwarding real non-bot domestic traffic,
     AI/Search attribution, consult conversions & offline sales lead marks to GA4.
2. GA4 -> GeoPulse (Google Analytics Data API v1beta):
   - Zero-dependency RS256 JWT auth via OpenSSL + existing service account JSON,
     pulling Realtime, KPIs, daily trends, channels, pages, geo, devices & events
     with dual-source GeoPulse vs GA4 reconciliation.
"""
import base64
import hashlib
import json
import os
import queue
import sqlite3
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

TZ_BJ = timezone(timedelta(hours=8))

DEFAULT_PROPERTY_ID = os.environ.get("GEO_PULSE_GA4_PROPERTY_ID", os.environ.get("CY7_GA4_PROPERTY_ID", ""))
DEFAULT_MEASUREMENT_ID = os.environ.get("GEO_PULSE_GA4_MEASUREMENT_ID", os.environ.get("CY7_GA4_MEASUREMENT_ID", ""))
DEFAULT_API_SECRET = os.environ.get("GEO_PULSE_GA4_API_SECRET", os.environ.get("CY7_GA4_API_SECRET", ""))
GA4_REPORT_CACHE_TTL = 900  # 15 minutes (protects hourly GA4 Data API token quota)

_TOKEN_CACHE = {"token": "", "exp": 0}
_TOKEN_LOCK = threading.Lock()
_REPORT_CACHE = {}
_REPORT_LOCK = threading.Lock()

_MP_QUEUE = queue.Queue(maxsize=2000)
_MP_WORKER_STARTED = False
_MP_WORKER_LOCK = threading.Lock()
_BRIDGE_CTX = {}


def _b64u(data_bytes):
    return base64.urlsafe_b64encode(data_bytes).rstrip(b"=").decode("ascii")


def _sign_rs256_openssl(signing_input_bytes, private_key_pem):
    fd, tmp_key = tempfile.mkstemp(prefix="geopulse_ga4_", suffix=".pem")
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


def init_ga4_bridge(db_path, db_lock, sa_key_path, data_dir):
    """Initialize GA4 tables & background Measurement Protocol worker (100% non-destructive)."""
    _BRIDGE_CTX["db_path"] = db_path
    _BRIDGE_CTX["db_lock"] = db_lock
    _BRIDGE_CTX["sa_key_path"] = sa_key_path
    _BRIDGE_CTX["data_dir"] = data_dir

    with db_lock:
        conn = sqlite3.connect(db_path, timeout=20.0)
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS ga4_settings (
                k TEXT PRIMARY KEY,
                v TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS ga4_mp_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts_ms INTEGER NOT NULL,
                day_bj TEXT NOT NULL,
                vid TEXT NOT NULL,
                event_name TEXT NOT NULL,
                cy7_event TEXT DEFAULT '',
                channel TEXT DEFAULT '',
                path TEXT DEFAULT '',
                region TEXT DEFAULT '',
                http_status INTEGER DEFAULT 0,
                ok INTEGER DEFAULT 0,
                error TEXT DEFAULT ''
            )
            """
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_ga4_mp_day ON ga4_mp_log(day_bj, ts_ms DESC)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_ga4_mp_dedup ON ga4_mp_log(vid, event_name, day_bj)")

        defaults = {
            "property_id": DEFAULT_PROPERTY_ID,
            "measurement_id": DEFAULT_MEASUREMENT_ID,
            "api_secret": DEFAULT_API_SECRET,
            "mp_enabled": "1",
        }
        for k, v in defaults.items():
            conn.execute("INSERT OR IGNORE INTO ga4_settings (k, v) VALUES (?, ?)", (k, v))
        conn.commit()
        conn.close()

    _ensure_mp_worker()


def get_ga4_config():
    db_path = _BRIDGE_CTX.get("db_path")
    db_lock = _BRIDGE_CTX.get("db_lock")
    cfg = {
        "property_id": DEFAULT_PROPERTY_ID,
        "measurement_id": DEFAULT_MEASUREMENT_ID,
        "api_secret": DEFAULT_API_SECRET,
        "mp_enabled": True,
    }
    if not db_path or not db_lock:
        return cfg
    try:
        with db_lock:
            conn = sqlite3.connect(db_path, timeout=15.0)
            rows = conn.execute("SELECT k, v FROM ga4_settings").fetchall()
            conn.close()
        m = {k: v for k, v in rows}
        cfg["property_id"] = m.get("property_id") or DEFAULT_PROPERTY_ID
        cfg["measurement_id"] = m.get("measurement_id") or DEFAULT_MEASUREMENT_ID
        cfg["api_secret"] = m.get("api_secret") or DEFAULT_API_SECRET
        cfg["mp_enabled"] = m.get("mp_enabled", "1") != "0"
    except Exception:
        pass
    return cfg


def update_ga4_config(updates):
    db_path = _BRIDGE_CTX.get("db_path")
    db_lock = _BRIDGE_CTX.get("db_lock")
    if not db_path or not db_lock:
        return get_ga4_config()
    allowed = {"property_id", "measurement_id", "api_secret", "mp_enabled"}
    with db_lock:
        conn = sqlite3.connect(db_path, timeout=15.0)
        for k, v in (updates or {}).items():
            if k not in allowed:
                continue
            if k == "mp_enabled":
                val = "1" if (v is True or str(v).lower() in ("1", "true", "on")) else "0"
            else:
                val = str(v or "").strip()[:120]
                if not val:
                    continue
            conn.execute("INSERT OR REPLACE INTO ga4_settings (k, v) VALUES (?, ?)", (k, val))
        conn.commit()
        conn.close()
    with _REPORT_LOCK:
        _REPORT_CACHE.clear()
    return get_ga4_config()


def get_sa_email():
    sa_path = _BRIDGE_CTX.get("sa_key_path", "")
    if not sa_path or not os.path.exists(sa_path):
        return ""
    try:
        with open(sa_path, "r", encoding="utf-8") as f:
            return json.load(f).get("client_email", "")
    except Exception:
        return ""


def _make_ga_client_id(vid):
    h = hashlib.sha256(str(vid or "anon").encode("utf-8")).hexdigest()
    p1 = int(h[:8], 16) % 2000000000 + 100000
    p2 = int(h[8:16], 16) % 2000000000 + 100000
    return f"{p1}.{p2}"


def _make_session_id(sid):
    h = hashlib.sha256(str(sid or "sess").encode("utf-8")).hexdigest()
    return int(h[:9], 16) % 2000000000 + 1700000000


def _channel_to_source_medium(channel, channel_group):
    ch = (channel or "direct").lower()
    cg = (channel_group or "direct").lower()
    if cg == "ai":
        return ch, "ai_citation"
    if cg == "search":
        return ch, "organic"
    if cg == "social":
        return ch, "social"
    if ch in ("direct", "direct_dark"):
        return "(direct)", "(none)"
    return ch, "referral"


def send_mp_event_sync(event_item, debug_check=False):
    cfg = get_ga4_config()
    mid = cfg["measurement_id"]
    secret = cfg["api_secret"]
    if not mid or not secret:
        return {"ok": False, "status": 0, "error": "missing measurement_id or api_secret"}

    vid = event_item.get("vid") or "cy7_sys"
    sid = event_item.get("sid") or vid
    event_name = event_item.get("event_name") or "page_view"
    path = event_item.get("path") or "/"
    site = event_item.get("site") or os.environ.get("GEO_PULSE_PRIMARY_SITE", "example.com")
    page_location = f"https://{site}{path}"
    channel = event_item.get("channel") or "direct"
    channel_group = event_item.get("channel_group") or "direct"
    src, med = _channel_to_source_medium(channel, channel_group)

    params = {
        "session_id": _make_session_id(sid),
        "engagement_time_msec": max(100, int(event_item.get("stay_sec") or 1) * 1000),
        "page_location": page_location,
        "page_title": (event_item.get("page_title") or path)[:100],
        "cy7_bridge": "server_mp",
        "cy7_channel": channel[:32],
        "cy7_channel_group": channel_group[:24],
        "cy7_region": (event_item.get("region") or "")[:40],
        "cy7_device": (event_item.get("device") or "pc")[:16],
        "source": src[:40],
        "medium": med[:32],
    }
    if event_item.get("referrer"):
        params["page_referrer"] = str(event_item["referrer"])[:200]
    if event_item.get("target"):
        params["cy7_target"] = str(event_item["target"])[:48]
    if event_item.get("trigger_text"):
        params["cy7_trigger"] = str(event_item["trigger_text"])[:60]
    if event_name in ("generate_lead", "qualify_lead", "close_convert_lead"):
        params["currency"] = "CNY"
        params["value"] = 1.0 if event_name == "generate_lead" else (10.0 if event_name == "qualify_lead" else 100.0)
    extra_params = event_item.get("extra_params")
    if isinstance(extra_params, dict):
        for ek, ev in extra_params.items():
            if ev is not None:
                params[str(ek)[:40]] = ev

    payload = {
        "client_id": _make_ga_client_id(vid),
        "events": [{"name": event_name, "params": params}],
    }
    if event_item.get("ts_ms"):
        # GA4 MP accepts timestamps up to 72 hours in the past (in microseconds)
        age_sec = time.time() - (event_item["ts_ms"] / 1000.0)
        if 0 <= age_sec < 70 * 3600:
            payload["timestamp_micros"] = int(event_item["ts_ms"]) * 1000

    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    qs = urllib.parse.urlencode({"measurement_id": mid, "api_secret": secret})
    url = f"https://www.google-analytics.com/mp/collect?{qs}"

    status_code = 0
    ok = False
    err_msg = ""
    validation_msgs = []
    try:
        req = urllib.request.Request(
            url,
            data=body,
            headers={"Content-Type": "application/json", "User-Agent": "GeoPulseAnalytics/1.0"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=8) as resp:
            status_code = resp.status
            ok = 200 <= status_code < 300
    except urllib.error.HTTPError as he:
        status_code = he.code
        err_msg = f"HTTP {he.code}"
    except Exception as e:
        err_msg = str(e)[:120]

    if debug_check:
        try:
            dreq = urllib.request.Request(
                f"https://www.google-analytics.com/debug/mp/collect?{qs}",
                data=body,
                headers={"Content-Type": "application/json", "User-Agent": "GeoPulseAnalytics/1.0"},
                method="POST",
            )
            with urllib.request.urlopen(dreq, timeout=8) as dresp:
                dj = json.loads(dresp.read().decode("utf-8", errors="ignore") or "{}")
                validation_msgs = dj.get("validationMessages") or []
        except Exception as de:
            validation_msgs = [{"description": str(de)[:100]}]

    # Persist audit row
    db_path = _BRIDGE_CTX.get("db_path")
    db_lock = _BRIDGE_CTX.get("db_lock")
    if db_path and db_lock:
        now_ms = int(time.time() * 1000)
        day_bj = datetime.fromtimestamp(now_ms / 1000.0, TZ_BJ).strftime("%Y-%m-%d")
        try:
            with db_lock:
                conn = sqlite3.connect(db_path, timeout=15.0)
                conn.execute(
                    """
                    INSERT INTO ga4_mp_log (
                        ts_ms, day_bj, vid, event_name, cy7_event, channel, path, region, http_status, ok, error
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        now_ms,
                        day_bj,
                        str(vid)[:64],
                        event_name[:40],
                        str(event_item.get("cy7_event") or "")[:32],
                        channel[:32],
                        path[:160],
                        str(event_item.get("region") or "")[:40],
                        status_code,
                        1 if ok else 0,
                        err_msg[:120],
                    ),
                )
                # Keep log table lean (last 3000 rows)
                conn.execute("DELETE FROM ga4_mp_log WHERE id < (SELECT COALESCE(MAX(id), 0) - 3000 FROM ga4_mp_log)")
                conn.commit()
                conn.close()
        except Exception:
            pass

    return {
        "ok": ok,
        "status": status_code,
        "error": err_msg,
        "eventName": event_name,
        "measurementId": mid,
        "validationMessages": validation_msgs,
    }


def _mp_worker_loop():
    while True:
        item = _MP_QUEUE.get()
        try:
            send_mp_event_sync(item, debug_check=False)
        except Exception:
            pass
        finally:
            _MP_QUEUE.task_done()


def _ensure_mp_worker():
    global _MP_WORKER_STARTED
    with _MP_WORKER_LOCK:
        if not _MP_WORKER_STARTED:
            t = threading.Thread(target=_mp_worker_loop, name="geopulse-ga4-mp", daemon=True)
            t.start()
            _MP_WORKER_STARTED = True


def enqueue_cy7_event_to_ga4(event_data):
    """Non-blocking hook called right after /api/collect or /api/lead-mark."""
    cfg = get_ga4_config()
    if not cfg.get("mp_enabled"):
        return False
    if event_data.get("is_bot"):
        return False
    site = event_data.get("site") or os.environ.get("GEO_PULSE_PRIMARY_SITE", "example.com")
    if site != os.environ.get("GEO_PULSE_PRIMARY_SITE", "example.com"):
        return False

    # Skip visitors explicitly marked as internal test
    db_path = _BRIDGE_CTX.get("db_path")
    db_lock = _BRIDGE_CTX.get("db_lock")
    vid = event_data.get("vid") or ""
    if vid and db_path and db_lock and not event_data.get("force_send"):
        try:
            with db_lock:
                conn = sqlite3.connect(db_path, timeout=5.0)
                row = conn.execute("SELECT status FROM lead_marks WHERE vid = ?", (vid,)).fetchone()
                conn.close()
            if row and row[0] == "test":
                return False
        except Exception:
            pass

    cy7_ev = event_data.get("cy7_event") or event_data.get("event") or "pv"
    # Prevent GA4 double-counting: GTM already fires browser page_view with real _ga client_id & IP geo.
    # Only forward high-value conversion/CRM events via server-side MP unless force_send is explicitly set.
    if cy7_ev == "pv" and not event_data.get("force_send"):
        return False
    if cy7_ev == "pv":
        ga_name = "page_view"
    elif cy7_ev == "wecom_click":
        ga_name = "generate_lead"
    elif cy7_ev == "float_open":
        ga_name = "consult_qr_open"
    elif cy7_ev == "lead_confirmed":
        ga_name = "qualify_lead"
    elif cy7_ev == "lead_converted":
        ga_name = "close_convert_lead"
    else:
        ga_name = cy7_ev

    item = dict(event_data)
    item["event_name"] = ga_name
    item["cy7_event"] = cy7_ev
    try:
        _MP_QUEUE.put_nowait(item)
        return True
    except queue.Full:
        return False


def backfill_today_to_ga4(limit=80):
    """Backfill today's real non-bot primary-site events not yet forwarded to GA4 MP."""
    db_path = _BRIDGE_CTX.get("db_path")
    db_lock = _BRIDGE_CTX.get("db_lock")
    if not db_path or not db_lock:
        return {"ok": False, "queued": 0, "error": "bridge not initialized"}
    today_bj = datetime.now(TZ_BJ).strftime("%Y-%m-%d")
    with db_lock:
        conn = sqlite3.connect(db_path, timeout=15.0)
        conn.row_factory = sqlite3.Row
        test_vids = {r[0] for r in conn.execute("SELECT vid FROM lead_marks WHERE status = 'test'")}
        already = {
            (r[0], r[1])
            for r in conn.execute("SELECT vid, event_name FROM ga4_mp_log WHERE day_bj = ? AND ok = 1", (today_bj,))
        }
        primary_site = os.environ.get("GEO_PULSE_PRIMARY_SITE", "example.com")
        rows = conn.execute(
            """
            SELECT ts_ms, site, event, vid, sid, channel, channel_group, path, referrer,
                   device, target, region, page_title, trigger_text, stay_sec
            FROM events
            WHERE is_bot = 0 AND site = ? AND day_bj = ?
            ORDER BY ts_ms ASC
            LIMIT ?
            """,
            (primary_site, today_bj, limit * 3),
        ).fetchall()
        conn.close()

    queued = 0
    seen_batch = set()
    for r in rows:
        if r["vid"] in test_vids:
            continue
        ga_name = "page_view" if r["event"] == "pv" else ("generate_lead" if r["event"] == "wecom_click" else "consult_qr_open")
        dedup_key = (r["vid"], ga_name)
        if dedup_key in already or dedup_key in seen_batch:
            continue
        seen_batch.add(dedup_key)
        ok = enqueue_cy7_event_to_ga4(
            {
                "ts_ms": r["ts_ms"],
                "site": r["site"],
                "cy7_event": r["event"],
                "vid": r["vid"],
                "sid": r["sid"],
                "channel": r["channel"],
                "channel_group": r["channel_group"],
                "path": r["path"],
                "referrer": r["referrer"],
                "device": r["device"],
                "target": r["target"],
                "region": r["region"],
                "page_title": r["page_title"],
                "trigger_text": r["trigger_text"],
                "stay_sec": r["stay_sec"],
                "is_bot": 0,
                "force_send": True,
            }
        )
        if ok:
            queued += 1
        if queued >= limit:
            break
    return {"ok": True, "day": today_bj, "queued": queued}


# =============================================================================
# GA4 Data API v1beta (Pull Reports into cy7)
# =============================================================================
def _get_ga4_access_token():
    sa_path = _BRIDGE_CTX.get("sa_key_path", "")
    if not sa_path or not os.path.exists(sa_path):
        raise RuntimeError("服务账号密钥文件缺失 (请配置 GEO_PULSE_GSC_KEY_PATH)")

    now_s = int(time.time())
    with _TOKEN_LOCK:
        if _TOKEN_CACHE["token"] and now_s < _TOKEN_CACHE["exp"] - 120:
            return _TOKEN_CACHE["token"]

        with open(sa_path, "r", encoding="utf-8") as kf:
            key = json.load(kf)
        hdr = _b64u(json.dumps({"alg": "RS256", "typ": "JWT"}, separators=(",", ":")).encode("utf-8"))
        claim = _b64u(
            json.dumps(
                {
                    "iss": key["client_email"],
                    "scope": "https://www.googleapis.com/auth/analytics.readonly",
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

        req = urllib.request.Request(
            "https://oauth2.googleapis.com/token",
            data=f"grant_type=urn:ietf:params:oauth:grant-type:jwt-bearer&assertion={assertion}".encode("utf-8"),
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            tok = json.loads(resp.read().decode("utf-8"))
        access_token = tok.get("access_token")
        if not access_token:
            raise RuntimeError(f"OAuth Token 获取失败: {tok.get('error', 'unknown')}")
        _TOKEN_CACHE["token"] = access_token
        _TOKEN_CACHE["exp"] = now_s + int(tok.get("expires_in") or 3500)
        return access_token


def _ga4_api_post(property_id, method_name, body_obj, access_token):
    url = f"https://analyticsdata.googleapis.com/v1beta/properties/{property_id}:{method_name}"
    req = urllib.request.Request(
        url,
        data=json.dumps(body_obj).encode("utf-8"),
        headers={"Authorization": f"Bearer {access_token}", "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as he:
        err_body = he.read().decode("utf-8", errors="ignore")
        try:
            ej = json.loads(err_body)
            msg = ej.get("error", {}).get("message", err_body[:200])
            status = ej.get("error", {}).get("status", f"HTTP_{he.code}")
        except Exception:
            msg = err_body[:200]
            status = f"HTTP_{he.code}"
        raise RuntimeError(f"{status}: {msg}")


def _range_to_ga4_dates(range_key):
    if range_key == "today":
        return "today", "today", "今日"
    if range_key == "yesterday":
        return "yesterday", "yesterday", "昨日"
    if range_key == "30d":
        return "29daysAgo", "today", "近 30 天"
    if range_key == "all":
        return "89daysAgo", "today", "近 90 天"
    return "6daysAgo", "today", "近 7 天"


def _f(v):
    try:
        return float(v or 0)
    except Exception:
        return 0.0


def _i(v):
    try:
        return int(round(float(v or 0)))
    except Exception:
        return 0


def _query_mp_stats_and_cy7_compare(range_key):
    """Fetch MP sync metrics + cy7 native numbers for dual-source reconciliation."""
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

    mp_summary = {"todayOk": 0, "todayFail": 0, "rangeOk": 0, "rangeFail": 0, "rangeLeadsOk": 0, "queueSize": _MP_QUEUE.qsize(), "recentLogs": []}
    cy7_cmp = {"uv": 0, "pv": 0, "sessions": 0, "leads": 0, "aiUv": 0, "searchUv": 0}
    if not db_path or not db_lock:
        return mp_summary, cy7_cmp

    with db_lock:
        conn = sqlite3.connect(db_path, timeout=15.0)
        conn.row_factory = sqlite3.Row
        r_today = conn.execute(
            "SELECT SUM(CASE WHEN ok=1 THEN 1 ELSE 0 END) okc, SUM(CASE WHEN ok=0 THEN 1 ELSE 0 END) failc FROM ga4_mp_log WHERE day_bj = ?",
            (today_bj,),
        ).fetchone()
        mp_summary["todayOk"] = int(r_today["okc"] or 0)
        mp_summary["todayFail"] = int(r_today["failc"] or 0)

        r_rng = conn.execute(
            """
            SELECT
                SUM(CASE WHEN ok=1 THEN 1 ELSE 0 END) okc,
                SUM(CASE WHEN ok=0 THEN 1 ELSE 0 END) failc,
                SUM(CASE WHEN ok=1 AND event_name IN ('generate_lead','consult_qr_open','qualify_lead','close_convert_lead') THEN 1 ELSE 0 END) leadc
            FROM ga4_mp_log WHERE day_bj >= ? AND day_bj <= ?
            """,
            (start_day, end_day),
        ).fetchone()
        mp_summary["rangeOk"] = int(r_rng["okc"] or 0)
        mp_summary["rangeFail"] = int(r_rng["failc"] or 0)
        mp_summary["rangeLeadsOk"] = int(r_rng["leadc"] or 0)

        logs = conn.execute(
            "SELECT ts_ms, vid, event_name, cy7_event, channel, path, region, http_status, ok, error FROM ga4_mp_log ORDER BY id DESC LIMIT 20"
        ).fetchall()
        mp_summary["recentLogs"] = [
            {
                "time": datetime.fromtimestamp(l["ts_ms"] / 1000.0, TZ_BJ).strftime("%m-%d %H:%M:%S"),
                "vid": l["vid"][:12],
                "eventName": l["event_name"],
                "cy7Event": l["cy7_event"],
                "channel": l["channel"],
                "path": l["path"],
                "region": l["region"],
                "status": l["http_status"],
                "ok": bool(l["ok"]),
                "error": l["error"],
            }
            for l in logs
        ]

        test_vids = {r[0] for r in conn.execute("SELECT vid FROM lead_marks WHERE status = 'test'")}
        primary_site = os.environ.get("GEO_PULSE_PRIMARY_SITE", "example.com")
        ev_rows = conn.execute(
            "SELECT vid, sid, event, channel_group FROM events WHERE is_bot=0 AND site=? AND day_bj >= ? AND day_bj <= ?",
            (primary_site, start_day, end_day),
        ).fetchall()
        conn.close()

    uvs, sids, lead_uvs, ai_uvs, search_uvs = set(), set(), set(), set(), set()
    pvs = 0
    for r in ev_rows:
        v = r["vid"]
        if v in test_vids:
            continue
        uvs.add(v)
        if r["sid"]:
            sids.add(r["sid"])
        if r["event"] == "pv":
            pvs += 1
        elif r["event"] in ("wecom_click", "float_open"):
            lead_uvs.add(v)
        if r["channel_group"] == "ai":
            ai_uvs.add(v)
        elif r["channel_group"] == "search":
            search_uvs.add(v)

    cy7_cmp = {
        "uv": len(uvs),
        "pv": pvs,
        "sessions": len(sids),
        "leads": len(lead_uvs),
        "aiUv": len(ai_uvs),
        "searchUv": len(search_uvs),
    }
    return mp_summary, cy7_cmp


def fetch_ga4_dashboard(range_key="7d", force_refresh=False):
    cfg = get_ga4_config()
    sa_email = get_sa_email()
    mp_summary, cy7_cmp = _query_mp_stats_and_cy7_compare(range_key)
    start_d, end_d, range_label = _range_to_ga4_dates(range_key)

    base_meta = {
        "range": range_key,
        "rangeLabel": range_label,
        "propertyId": cfg["property_id"],
        "measurementId": cfg["measurement_id"],
        "mpEnabled": cfg["mp_enabled"],
        "saEmail": sa_email,
        "mp": mp_summary,
        "cy7Compare": cy7_cmp,
    }

    now = time.time()
    cache_key = (cfg["property_id"], range_key)
    with _REPORT_LOCK:
        hit = _REPORT_CACHE.get(cache_key)
        if not force_refresh and hit and (now - hit[0]) < GA4_REPORT_CACHE_TTL:
            out = dict(hit[1])
            out["mp"] = mp_summary
            out["cy7Compare"] = cy7_cmp
            out["mpEnabled"] = cfg["mp_enabled"]
            out["fromCache"] = True
            return out

    try:
        token = _get_ga4_access_token()
        pid = cfg["property_id"]

        # 1. Realtime (last 30 minutes)
        rt_raw = _ga4_api_post(
            pid,
            "runRealtimeReport",
            {
                "dimensions": [{"name": "country"}, {"name": "city"}],
                "metrics": [{"name": "activeUsers"}, {"name": "screenPageViews"}],
                "limit": 12,
            },
            token,
        )
        rt_users = 0
        rt_pvs = 0
        rt_geos = []
        for row in rt_raw.get("rows") or []:
            dv = [d.get("value", "") for d in row.get("dimensionValues", [])]
            mv = [m.get("value", "0") for m in row.get("metricValues", [])]
            u = _i(mv[0] if len(mv) > 0 else 0)
            p = _i(mv[1] if len(mv) > 1 else 0)
            rt_users += u
            rt_pvs += p
            rt_geos.append({"country": dv[0] if len(dv) > 0 else "", "city": dv[1] if len(dv) > 1 else "", "users": u, "views": p})

        # 2-12. Ultra-fast GA4 batchRunReports (all core + advanced dimensions in 3 parallel/batched HTTP calls)
        b1 = _ga4_api_post(
            pid,
            "batchRunReports",
            {
                "requests": [
                    {
                        "dateRanges": [{"startDate": start_d, "endDate": end_d}],
                        "metrics": [
                            {"name": "activeUsers"}, {"name": "newUsers"}, {"name": "sessions"},
                            {"name": "screenPageViews"}, {"name": "engagedSessions"}, {"name": "engagementRate"},
                            {"name": "averageSessionDuration"}, {"name": "bounceRate"}, {"name": "eventCount"},
                        ],
                    },
                    {
                        "dateRanges": [{"startDate": start_d, "endDate": end_d}],
                        "dimensions": [{"name": "date"}],
                        "metrics": [
                            {"name": "activeUsers"}, {"name": "newUsers"}, {"name": "sessions"},
                            {"name": "screenPageViews"}, {"name": "engagedSessions"},
                            {"name": "averageSessionDuration"}, {"name": "eventCount"},
                        ],
                        "orderBys": [{"dimension": {"dimensionName": "date"}}],
                    },
                    {
                        "dateRanges": [{"startDate": start_d, "endDate": end_d}],
                        "dimensions": [{"name": "firstUserDefaultChannelGroup"}, {"name": "firstUserSourceMedium"}],
                        "metrics": [
                            {"name": "totalUsers"}, {"name": "newUsers"}, {"name": "engagedSessions"},
                            {"name": "engagementRate"}, {"name": "eventCount"},
                        ],
                        "orderBys": [{"metric": {"metricName": "totalUsers"}, "desc": True}],
                        "limit": 15,
                    },
                    {
                        "dateRanges": [{"startDate": start_d, "endDate": end_d}],
                        "dimensions": [{"name": "sessionDefaultChannelGroup"}, {"name": "sessionSourceMedium"}],
                        "metrics": [
                            {"name": "activeUsers"}, {"name": "sessions"}, {"name": "engagedSessions"},
                            {"name": "engagementRate"}, {"name": "averageSessionDuration"},
                            {"name": "eventsPerSession"}, {"name": "eventCount"},
                        ],
                        "orderBys": [{"metric": {"metricName": "activeUsers"}, "desc": True}],
                        "limit": 15,
                    },
                    {
                        "dateRanges": [{"startDate": start_d, "endDate": end_d}],
                        "dimensions": [{"name": "pagePath"}, {"name": "pageTitle"}],
                        "metrics": [
                            {"name": "screenPageViews"}, {"name": "activeUsers"},
                            {"name": "screenPageViewsPerUser"}, {"name": "averageSessionDuration"},
                            {"name": "bounceRate"}, {"name": "eventCount"},
                        ],
                        "orderBys": [{"metric": {"metricName": "screenPageViews"}, "desc": True}],
                        "limit": 20,
                    },
                ]
            },
            token,
        ).get("reports") or []

        b2 = _ga4_api_post(
            pid,
            "batchRunReports",
            {
                "requests": [
                    {
                        "dateRanges": [{"startDate": start_d, "endDate": end_d}],
                        "dimensions": [{"name": "eventName"}],
                        "metrics": [{"name": "eventCount"}, {"name": "totalUsers"}, {"name": "eventCountPerUser"}],
                        "orderBys": [{"metric": {"metricName": "eventCount"}, "desc": True}],
                        "limit": 20,
                    },
                    {
                        "dateRanges": [{"startDate": start_d, "endDate": end_d}],
                        "dimensions": [{"name": "newVsReturning"}],
                        "metrics": [
                            {"name": "activeUsers"}, {"name": "sessions"}, {"name": "engagedSessions"},
                            {"name": "engagementRate"}, {"name": "averageSessionDuration"}, {"name": "screenPageViews"},
                        ],
                    },
                    {
                        "dateRanges": [{"startDate": start_d, "endDate": end_d}],
                        "dimensions": [{"name": "country"}, {"name": "city"}],
                        "metrics": [{"name": "activeUsers"}, {"name": "newUsers"}, {"name": "sessions"}, {"name": "engagementRate"}],
                        "orderBys": [{"metric": {"metricName": "activeUsers"}, "desc": True}],
                        "limit": 20,
                    },
                    {
                        "dateRanges": [{"startDate": start_d, "endDate": end_d}],
                        "dimensions": [{"name": "language"}],
                        "metrics": [{"name": "activeUsers"}, {"name": "sessions"}, {"name": "engagementRate"}],
                        "orderBys": [{"metric": {"metricName": "activeUsers"}, "desc": True}],
                        "limit": 10,
                    },
                    {
                        "dateRanges": [{"startDate": start_d, "endDate": end_d}],
                        "dimensions": [{"name": "deviceCategory"}],
                        "metrics": [{"name": "activeUsers"}, {"name": "sessions"}, {"name": "engagementRate"}, {"name": "averageSessionDuration"}],
                        "orderBys": [{"metric": {"metricName": "activeUsers"}, "desc": True}],
                    },
                ]
            },
            token,
        ).get("reports") or []

        b3 = _ga4_api_post(
            pid,
            "batchRunReports",
            {
                "requests": [
                    {
                        "dateRanges": [{"startDate": start_d, "endDate": end_d}],
                        "dimensions": [{"name": "operatingSystem"}],
                        "metrics": [{"name": "activeUsers"}, {"name": "sessions"}, {"name": "engagementRate"}],
                        "orderBys": [{"metric": {"metricName": "activeUsers"}, "desc": True}],
                        "limit": 10,
                    },
                    {
                        "dateRanges": [{"startDate": start_d, "endDate": end_d}],
                        "dimensions": [{"name": "browser"}],
                        "metrics": [{"name": "activeUsers"}, {"name": "sessions"}, {"name": "engagementRate"}],
                        "orderBys": [{"metric": {"metricName": "activeUsers"}, "desc": True}],
                        "limit": 10,
                    },
                    {
                        "dateRanges": [{"startDate": start_d, "endDate": end_d}],
                        "dimensions": [{"name": "screenResolution"}],
                        "metrics": [{"name": "activeUsers"}, {"name": "sessions"}],
                        "orderBys": [{"metric": {"metricName": "activeUsers"}, "desc": True}],
                        "limit": 10,
                    },
                ]
            },
            token,
        ).get("reports") or []

        def _rep(arr, idx):
            return arr[idx] if idx < len(arr) else {}

        t_vals = (_rep(b1, 0).get("rows") or [{}])[0].get("metricValues", [])
        kpis = {
            "activeUsers": _i(t_vals[0].get("value")) if len(t_vals) > 0 else 0,
            "newUsers": _i(t_vals[1].get("value")) if len(t_vals) > 1 else 0,
            "sessions": _i(t_vals[2].get("value")) if len(t_vals) > 2 else 0,
            "pageViews": _i(t_vals[3].get("value")) if len(t_vals) > 3 else 0,
            "engagedSessions": _i(t_vals[4].get("value")) if len(t_vals) > 4 else 0,
            "engagementRate": round(_f(t_vals[5].get("value")) * 100, 1) if len(t_vals) > 5 else 0.0,
            "avgSessionDuration": _i(t_vals[6].get("value")) if len(t_vals) > 6 else 0,
            "bounceRate": round(_f(t_vals[7].get("value")) * 100, 1) if len(t_vals) > 7 else 0.0,
            "eventCount": _i(t_vals[8].get("value")) if len(t_vals) > 8 else 0,
        }

        daily = []
        for row in _rep(b1, 1).get("rows") or []:
            d_raw = row["dimensionValues"][0]["value"]
            d_fmt = f"{d_raw[4:6]}-{d_raw[6:8]}" if len(d_raw) == 8 else d_raw
            mv = [m.get("value", "0") for m in row.get("metricValues", [])]
            daily.append({
                "date": d_fmt, "activeUsers": _i(mv[0]), "newUsers": _i(mv[1]), "sessions": _i(mv[2]),
                "pageViews": _i(mv[3]), "engagedSessions": _i(mv[4]), "avgDuration": _i(mv[5]), "events": _i(mv[6]),
            })

        first_user_channels = [
            {
                "group": r["dimensionValues"][0]["value"],
                "sourceMedium": r["dimensionValues"][1]["value"],
                "users": _i(r["metricValues"][0]["value"]),
                "newUsers": _i(r["metricValues"][1]["value"]),
                "engagedSessions": _i(r["metricValues"][2]["value"]),
                "engagementRate": round(_f(r["metricValues"][3]["value"]) * 100, 1),
                "events": _i(r["metricValues"][4]["value"]),
            }
            for r in (_rep(b1, 2).get("rows") or [])
        ]

        channels = [
            {
                "group": r["dimensionValues"][0]["value"],
                "sourceMedium": r["dimensionValues"][1]["value"],
                "users": _i(r["metricValues"][0]["value"]),
                "sessions": _i(r["metricValues"][1]["value"]),
                "engagedSessions": _i(r["metricValues"][2]["value"]),
                "engagementRate": round(_f(r["metricValues"][3]["value"]) * 100, 1),
                "avgDuration": _i(r["metricValues"][4]["value"]),
                "eventsPerSession": round(_f(r["metricValues"][5]["value"]), 2),
                "events": _i(r["metricValues"][6]["value"]),
            }
            for r in (_rep(b1, 3).get("rows") or [])
        ]

        pages = [
            {
                "path": r["dimensionValues"][0]["value"],
                "title": r["dimensionValues"][1]["value"][:64],
                "views": _i(r["metricValues"][0]["value"]),
                "users": _i(r["metricValues"][1]["value"]),
                "viewsPerUser": round(_f(r["metricValues"][2]["value"]), 2),
                "avgDuration": _i(r["metricValues"][3]["value"]),
                "bounceRate": round(_f(r["metricValues"][4]["value"]) * 100, 1),
                "events": _i(r["metricValues"][5]["value"]),
            }
            for r in (_rep(b1, 4).get("rows") or [])
        ]

        events = [
            {
                "name": r["dimensionValues"][0]["value"],
                "count": _i(r["metricValues"][0]["value"]),
                "users": _i(r["metricValues"][1]["value"]),
                "perUser": round(_f(r["metricValues"][2]["value"]), 2),
            }
            for r in (_rep(b2, 0).get("rows") or [])
        ]

        new_vs_ret = [
            {
                "type": r["dimensionValues"][0]["value"],
                "users": _i(r["metricValues"][0]["value"]),
                "sessions": _i(r["metricValues"][1]["value"]),
                "engagedSessions": _i(r["metricValues"][2]["value"]),
                "engagementRate": round(_f(r["metricValues"][3]["value"]) * 100, 1),
                "avgDuration": _i(r["metricValues"][4]["value"]),
                "views": _i(r["metricValues"][5]["value"]),
            }
            for r in (_rep(b2, 1).get("rows") or [])
        ]

        geos = [
            {
                "country": r["dimensionValues"][0]["value"],
                "city": r["dimensionValues"][1]["value"],
                "users": _i(r["metricValues"][0]["value"]),
                "newUsers": _i(r["metricValues"][1]["value"]),
                "sessions": _i(r["metricValues"][2]["value"]),
                "engagementRate": round(_f(r["metricValues"][3]["value"]) * 100, 1),
            }
            for r in (_rep(b2, 2).get("rows") or [])
        ]

        languages = [
            {
                "language": r["dimensionValues"][0]["value"],
                "users": _i(r["metricValues"][0]["value"]),
                "sessions": _i(r["metricValues"][1]["value"]),
                "engagementRate": round(_f(r["metricValues"][2]["value"]) * 100, 1),
            }
            for r in (_rep(b2, 3).get("rows") or [])
        ]

        devices = [
            {
                "device": r["dimensionValues"][0]["value"],
                "users": _i(r["metricValues"][0]["value"]),
                "sessions": _i(r["metricValues"][1]["value"]),
                "engagementRate": round(_f(r["metricValues"][2]["value"]) * 100, 1),
                "avgDuration": _i(r["metricValues"][3]["value"]),
            }
            for r in (_rep(b2, 4).get("rows") or [])
        ]

        operating_systems = [
            {
                "os": r["dimensionValues"][0]["value"],
                "users": _i(r["metricValues"][0]["value"]),
                "sessions": _i(r["metricValues"][1]["value"]),
                "engagementRate": round(_f(r["metricValues"][2]["value"]) * 100, 1),
            }
            for r in (_rep(b3, 0).get("rows") or [])
        ]

        browsers = [
            {
                "browser": r["dimensionValues"][0]["value"],
                "users": _i(r["metricValues"][0]["value"]),
                "sessions": _i(r["metricValues"][1]["value"]),
                "engagementRate": round(_f(r["metricValues"][2]["value"]) * 100, 1),
            }
            for r in (_rep(b3, 1).get("rows") or [])
        ]

        resolutions = [
            {
                "resolution": r["dimensionValues"][0]["value"],
                "users": _i(r["metricValues"][0]["value"]),
                "sessions": _i(r["metricValues"][1]["value"]),
            }
            for r in (_rep(b3, 2).get("rows") or [])
        ]

        result = {
            **base_meta,
            "ok": True,
            "ga4Connected": True,
            "updatedAt": datetime.now(TZ_BJ).strftime("%m-%d %H:%M:%S"),
            "fromCache": False,
            "realtime": {"activeUsers": rt_users, "pageViews": rt_pvs, "geos": rt_geos},
            "kpis": kpis,
            "daily": daily,
            "firstUserChannels": first_user_channels,
            "channels": channels,
            "pages": pages,
            "geos": geos,
            "languages": languages,
            "devices": devices,
            "operatingSystems": operating_systems,
            "browsers": browsers,
            "resolutions": resolutions,
            "newVsReturning": new_vs_ret,
            "events": events,
        }
        with _REPORT_LOCK:
            _REPORT_CACHE[cache_key] = (time.time(), result)
        return result

    except Exception as e:
        err_str = str(e)
        needs_viewer = "PERMISSION_DENIED" in err_str or "403" in err_str
        return {
            **base_meta,
            "ok": True,
            "ga4Connected": False,
            "needsViewerGrant": needs_viewer,
            "ga4Error": err_str[:220],
            "updatedAt": datetime.now(TZ_BJ).strftime("%m-%d %H:%M:%S"),
            "realtime": {"activeUsers": 0, "pageViews": 0, "geos": []},
            "kpis": {
                "activeUsers": 0, "newUsers": 0, "sessions": 0, "pageViews": 0,
                "engagedSessions": 0, "engagementRate": 0.0, "avgSessionDuration": 0,
                "bounceRate": 0.0, "eventCount": 0,
            },
            "daily": [],
            "channels": [],
            "pages": [],
            "geos": [],
            "devices": [],
            "events": [],
        }
