/*! GeoPulse Analytics Probe v1.0 — Zero-blocking AI/GEO/Search Attribution & Conversion Tracker (MIT) */
(function () {
  'use strict';
  var CFG = window.GEO_PULSE_CONFIG || {};
  var CUR_SCRIPT = document.currentScript;
  var ENDPOINT = CFG.endpoint || (CUR_SCRIPT && CUR_SCRIPT.getAttribute('data-endpoint')) || (window.location.origin + '/api/collect');
  var VID_KEY = 'gp_vid_v1';
  var SESS_KEY = 'gp_sess_v1';
  var FT_KEY = 'gp_ft_v1';
  var NOTRACK_KEY = 'gp_notrack_v1';
  var SKIP_SESS_KEY = 'gp_skip_sess_v1';
  var CLASSROOM_REF_RE = CFG.classroomRefRe || null;
  var PAY_HOST = (CFG.payHost || '').toLowerCase();
  var INTERNAL_DOMAINS = Array.isArray(CFG.internalDomains) ? CFG.internalDomains : [];
  var FT_TTL_MS = 7 * 24 * 60 * 60 * 1000;

  function randId(prefix) {
    return prefix + '_' + Math.random().toString(36).slice(2, 10) + Date.now().toString(36).slice(-4);
  }

  function safeStoreGet(storage, key) {
    try { return storage.getItem(key); } catch (_) { return null; }
  }
  function safeStoreSet(storage, key, val) {
    try { storage.setItem(key, val); } catch (_) {}
  }

  function decodeFlowExtra(raw) {
    if (!raw) return null;
    try {
      var b64 = raw.replace(/-/g, '+').replace(/_/g, '/');
      while (b64.length % 4) b64 += '=';
      var obj = JSON.parse(atob(b64));
      return obj && typeof obj === 'object' ? obj : null;
    } catch (_) {
      return null;
    }
  }

  function parseQuery(search) {
    var out = {};
    if (!search || search.length < 2) return out;
    var parts = search.slice(1).split('&');
    for (var i = 0; i < parts.length; i++) {
      var kv = parts[i].split('=');
      if (!kv[0]) continue;
      try {
        out[decodeURIComponent(kv[0])] = decodeURIComponent((kv[1] || '').replace(/\+/g, ' '));
      } catch (_) {
        out[kv[0]] = kv[1] || '';
      }
    }
    return out;
  }

  function showNoTrackToast(msg) {
    try {
      var render = function () {
        if (!document.body) return;
        var el = document.createElement('div');
        el.textContent = msg;
        el.setAttribute(
          'style',
          'position:fixed;left:50%;bottom:26px;transform:translateX(-50%);z-index:999999;background:#140E0A;color:#FFF;padding:10px 18px;border-radius:999px;font-size:13px;font-weight:700;box-shadow:0 12px 28px rgba(0,0,0,0.24);pointer-events:none;font-family:-apple-system,BlinkMacSystemFont,"PingFang SC",sans-serif;'
        );
        document.body.appendChild(el);
        setTimeout(function () {
          if (el.parentNode) el.parentNode.removeChild(el);
        }, 3600);
      };
      if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', render, { once: true });
      else render();
    } catch (_) {}
  }

  // Self-exclude switch for internal QA / ops team (?cy_notrack=1 / ?cy_notrack=0)
  var initQ = parseQuery(window.location.search || '');
  if (initQ.gp_notrack === '1' || initQ.cy_notrack === '1') {
    safeStoreSet(localStorage, NOTRACK_KEY, '1');
    showNoTrackToast('已开启本机免统计：以后访问不再计入 GeoPulse 数据');
    return;
  }
  if (initQ.gp_notrack === '0' || initQ.cy_notrack === '0') {
    try { localStorage.removeItem(NOTRACK_KEY); } catch (_) {}
    showNoTrackToast('已恢复本机统计');
  }
  if (safeStoreGet(localStorage, NOTRACK_KEY) === '1') {
    return;
  }

  // Clear any legacy classroom skip flag so live classroom traffic is tagged separately as classroom_return
  try { sessionStorage.removeItem(SKIP_SESS_KEY); } catch (_) {}

  function detectInAppFromUa(ua) {
    if (!ua) return null;
    if (/MicroMessenger/i.test(ua)) return { channel: 'wechat', group: 'social' };
    if (/baiduboxapp|BaiduApp|BDApp/i.test(ua)) return { channel: 'baidu', group: 'search' };
    if (/Quark\//i.test(ua)) return { channel: 'quark', group: 'search' };
    if (/BytedanceWebview|aweme|Douyin/i.test(ua)) return { channel: 'douyin', group: 'social' };
    if (/NewsArticle/i.test(ua)) return { channel: 'toutiao', group: 'search' };
    if (/XiaoHongShu|xhs/i.test(ua)) return { channel: 'xiaohongshu', group: 'social' };
    if (/ZhihuHybrid/i.test(ua)) return { channel: 'zhihu', group: 'social' };
    if (/BiliApp/i.test(ua)) return { channel: 'bilibili', group: 'social' };
    if (/Weibo/i.test(ua)) return { channel: 'weibo', group: 'social' };
    if (/QQ\//i.test(ua)) return { channel: 'qq', group: 'social' };
    if (/UCBrowser/i.test(ua)) return { channel: 'uc', group: 'search' };
    return null;
  }

  function detectAttribution() {
    var q = parseQuery(window.location.search || '');
    var ref = document.referrer || '';
    var refHost = '';
    try {
      if (ref) refHost = new URL(ref).hostname.toLowerCase();
    } catch (_) {}
    var curHost = (window.location.hostname || '').toLowerCase();
    var ua = navigator.userAgent || '';
    var aiMeta = null;

    // 1. Doubao explicit inline-citation params (f_link_type / flow_extra)
    if (q.f_link_type || q.flow_extra) {
      var fe = decodeFlowExtra(q.flow_extra);
      aiMeta = {
        f_link_type: q.f_link_type || 'flow_extra',
        doc_position: fe && typeof fe.doc_position === 'number' ? fe.doc_position : null,
        inline_display_position: fe && typeof fe.inline_display_position === 'number' ? fe.inline_display_position : null,
        doc_id: (fe && fe.doc_id) || '',
      };
      return { channel: 'doubao', group: 'ai', aiMeta: aiMeta, ref: ref, isExternal: true };
    }

    // 2. Explicit utm_source (ChatGPT / AI / campaigns)
    var utm = (q.utm_source || q.ref || '').toLowerCase();
    if (utm) {
      if (utm.indexOf('chatgpt') > -1 || utm.indexOf('openai') > -1) return { channel: 'chatgpt', group: 'ai', aiMeta: null, ref: ref, isExternal: true };
      if (utm.indexOf('doubao') > -1) return { channel: 'doubao', group: 'ai', aiMeta: null, ref: ref, isExternal: true };
      if (utm.indexOf('deepseek') > -1) return { channel: 'deepseek', group: 'ai', aiMeta: null, ref: ref, isExternal: true };
      if (utm.indexOf('kimi') > -1 || utm.indexOf('moonshot') > -1) return { channel: 'kimi', group: 'ai', aiMeta: null, ref: ref, isExternal: true };
      if (utm.indexOf('perplexity') > -1) return { channel: 'perplexity', group: 'ai', aiMeta: null, ref: ref, isExternal: true };
      if (utm.indexOf('yuanbao') > -1 || utm.indexOf('hunyuan') > -1) return { channel: 'yuanbao', group: 'ai', aiMeta: null, ref: ref, isExternal: true };
      if (utm.indexOf('metaso') > -1) return { channel: 'metaso', group: 'ai', aiMeta: null, ref: ref, isExternal: true };
      if (utm.indexOf('google') > -1) return { channel: 'google', group: 'search', aiMeta: null, ref: ref, isExternal: true };
      if (utm.indexOf('baidu') > -1) return { channel: 'baidu', group: 'search', aiMeta: null, ref: ref, isExternal: true };
      if (utm.indexOf('bing') > -1) return { channel: 'bing', group: 'search', aiMeta: null, ref: ref, isExternal: true };
    }

    // 3a. Live classroom subdomain return (e.g. u4.internal.example.com -> tag separately as classroom_return)
    if (CLASSROOM_REF_RE && (CLASSROOM_REF_RE.test(curHost) || (refHost && CLASSROOM_REF_RE.test(refHost)))) {
      return { channel: 'classroom_return', group: 'referral', aiMeta: null, ref: ref, isExternal: true };
    }

    // 3b. Payment subdomain return (keep separate from direct!)
    if (PAY_HOST && refHost === PAY_HOST) {
      return { channel: 'pay_return', group: 'referral', aiMeta: null, ref: ref, isExternal: true };
    }

    // 3b. Same-site internal navigation -> keep existing session attribution (if any)
    if (refHost && (refHost === curHost || INTERNAL_DOMAINS.some(function (d) { return refHost.indexOf(d) > -1; }))) {
      return { isExternal: false };
    }

    // 4. External Referrer classification
    if (refHost) {
      var aiRules = [
        ['doubao', /doubao\.com$/],
        ['deepseek', /deepseek\.com$/],
        ['kimi', /(kimi\.moonshot\.cn|kimi\.ai|kimi\.com)$/],
        ['yuanbao', /yuanbao\.tencent\.com$/],
        ['chatgpt', /(chatgpt\.com|chat\.openai\.com)$/],
        ['perplexity', /perplexity\.ai$/],
        ['metaso', /metaso\.cn$/],
        ['wenxin', /(yiyan\.baidu\.com|chat\.baidu\.com)$/],
        ['tongyi', /(tongyi\.aliyun\.com|qianwen\.aliyun\.com)$/],
        ['chatglm', /chatglm\.cn$/],
        ['claude', /claude\.ai$/],
        ['gemini', /gemini\.google\.com$/],
        ['grok', /grok\.com$/],
      ];
      for (var a = 0; a < aiRules.length; a++) {
        if (aiRules[a][1].test(refHost)) {
          return { channel: aiRules[a][0], group: 'ai', aiMeta: null, ref: ref, isExternal: true };
        }
      }

      var searchRules = [
        ['google', /(^|\.)google\./],
        ['baidu', /(^|\.)baidu\.com$/],
        ['bing', /(^|\.)bing\.com$/],
        ['sogou', /(^|\.)sogou\.com$/],
        ['toutiao', /(so\.toutiao\.com|toutiao\.com)$/],
        ['so360', /(^|\.)so\.com$/],
        ['quark', /(quark\.cn|sm\.cn)$/],
      ];
      for (var s = 0; s < searchRules.length; s++) {
        if (searchRules[s][1].test(refHost)) {
          return { channel: searchRules[s][0], group: 'search', aiMeta: null, ref: ref, isExternal: true };
        }
      }

      var socialRules = [
        ['wechat', /(weixin\.qq\.com|wechat\.com)$/],
        ['zhihu', /(^|\.)zhihu\.com$/],
        ['xiaohongshu', /(^|\.)xiaohongshu\.com$/],
        ['douyin', /(^|\.)douyin\.com$/],
        ['bilibili', /(^|\.)bilibili\.com$/],
      ];
      for (var k = 0; k < socialRules.length; k++) {
        if (socialRules[k][1].test(refHost)) {
          return { channel: socialRules[k][0], group: 'social', aiMeta: null, ref: ref, isExternal: true };
        }
      }

      return { channel: 'referral', group: 'referral', aiMeta: null, ref: ref, isExternal: true };
    }

    // 5. No referrer (recover Chinese in-app browsers whose Referer was stripped)
    var inApp = detectInAppFromUa(ua);
    if (inApp) {
      return { channel: inApp.channel, group: inApp.group, aiMeta: null, ref: '', isExternal: true };
    }
    return { channel: 'direct', group: 'direct', aiMeta: null, ref: '', isExternal: false };
  }

  var vid = safeStoreGet(localStorage, VID_KEY);
  if (!vid) {
    vid = randId('v');
    safeStoreSet(localStorage, VID_KEY, vid);
  }

  var sess = null;
  try {
    var rawSess = safeStoreGet(sessionStorage, SESS_KEY);
    if (rawSess) sess = JSON.parse(rawSess);
  } catch (_) {}

  var ft = null;
  try {
    var rawFt = safeStoreGet(localStorage, FT_KEY);
    if (rawFt) {
      var parsedFt = JSON.parse(rawFt);
      if (parsedFt && parsedFt.ts && Date.now() - parsedFt.ts < FT_TTL_MS) ft = parsedFt;
    }
  } catch (_) {}

  var detected = detectAttribution();
  if (detected.isExternal && detected.channel && detected.channel !== 'direct' && (detected.channel !== 'classroom_return' || !ft)) {
    ft = {
      ts: Date.now(),
      channel: detected.channel,
      group: detected.group,
      aiMeta: detected.aiMeta || null,
      landing: window.location.pathname || '/',
      ref: detected.ref || '',
    };
    safeStoreSet(localStorage, FT_KEY, JSON.stringify(ft));
  }

  if (!sess || (detected.isExternal && detected.channel !== 'direct')) {
    var uaFallback = detectInAppFromUa(navigator.userAgent || '');
    var useChannel = (detected.isExternal && detected.channel !== 'direct')
      ? detected.channel
      : (ft ? ft.channel : (detected.channel && detected.channel !== 'direct' ? detected.channel : (uaFallback ? uaFallback.channel : 'direct')));
    var useGroup = (detected.isExternal && detected.channel !== 'direct')
      ? detected.group
      : (ft ? ft.group : (detected.channel && detected.channel !== 'direct' ? detected.group : (uaFallback ? uaFallback.group : 'direct')));
    var useAiMeta = (detected.isExternal && detected.channel !== 'direct') ? (detected.aiMeta || null) : (ft ? ft.aiMeta : null);
    var useRef = (detected.isExternal && detected.channel !== 'direct') ? (detected.ref || '') : (ft ? ft.ref : (detected.ref || ''));
    sess = {
      sid: (sess && sess.sid) || randId('s'),
      startTs: (sess && sess.startTs) || Date.now(),
      channel: useChannel,
      group: useGroup,
      aiMeta: useAiMeta,
      landing: window.location.pathname || '/',
      ref: useRef,
    };
    safeStoreSet(sessionStorage, SESS_KEY, JSON.stringify(sess));
  } else if (!sess.startTs) {
    sess.startTs = Date.now();
    safeStoreSet(sessionStorage, SESS_KEY, JSON.stringify(sess));
  }

  var device = window.innerWidth <= 820 || /Mobile|Android|iPhone|iPad/i.test(navigator.userAgent || '') ? 'mobile' : 'pc';

  function cleanText(str, maxLen) {
    return String(str || '').replace(/\s+/g, ' ').trim().slice(0, maxLen || 60);
  }

  function extractTriggerContext(el) {
    var pick = el.getAttribute && el.getAttribute('data-cy-pick');
    if (pick) return cleanText(pick, 76);
    var txt = cleanText(el.getAttribute('aria-label') || el.innerText || el.textContent, 42);
    // If on /course detail panel, prepend active course title for crystal-clear sales intent
    var courseTitleEl = document.getElementById('cy-detail-title');
    if (courseTitleEl) {
      var cTitle = cleanText(courseTitleEl.textContent, 34);
      if (cTitle && txt.indexOf(cTitle) === -1) {
        return cleanText(cTitle + (txt ? ' · ' + txt : ''), 76);
      }
    }
    // Check if inside a course card or modal
    var card = el.closest ? el.closest('.cy-course-card, .cy-fmodal-card, .jp-modal-card, .news-cta-box') : null;
    if (card) {
      var h = card.querySelector('h2, h3, .cy-course-name');
      if (h) {
        var ht = cleanText(h.textContent, 32);
        if (ht && txt.indexOf(ht) === -1) {
          return cleanText(ht + (txt ? ' · ' + txt : ''), 76);
        }
      }
    }
    return txt;
  }

  function send(eventType, target, triggerText) {
    try {
      var staySec = Math.max(0, Math.round((Date.now() - (sess.startTs || Date.now())) / 1000));
      var body = JSON.stringify({
        event: eventType,
        site: CFG.site || window.location.hostname || 'example.com',
        vid: vid,
        sid: sess.sid,
        channel: sess.channel,
        channel_group: sess.group,
        ai_meta: sess.aiMeta,
        landing_path: sess.landing,
        path: window.location.pathname || '/',
        page_title: cleanText(document.title, 96),
        trigger_text: cleanText(triggerText, 76),
        stay_sec: staySec,
        referrer: sess.ref || document.referrer || '',
        query: (window.location.search || '').slice(0, 380),
        device: device,
        target: target || '',
      });
      if (navigator.sendBeacon) {
        navigator.sendBeacon(ENDPOINT, new Blob([body], { type: 'text/plain;charset=UTF-8' }));
      } else if (window.fetch) {
        fetch(ENDPOINT, {
          method: 'POST',
          mode: 'cors',
          keepalive: true,
          headers: { 'Content-Type': 'text/plain;charset=UTF-8' },
          body: body,
        }).catch(function () {});
      }
    } catch (_) {}
  }

  // Expose helper for Scheme C drawer choice tracking (language tab / trial course pick / QR expand)
  window.__cyTrack = function (eventType, target, triggerText) {
    send(eventType || 'float_open', target || '', triggerText || '');
  };

  // Send PV once on load
  send('pv', '', '');

  // Track WeCom conversions, consult/drawer opens, and drawer user choices
  document.addEventListener(
    'click',
    function (e) {
      var el = e.target && e.target.closest ? e.target.closest('a, button, summary') : null;
      if (!el) return;
      if (el.tagName === 'A') {
        var href = el.getAttribute('href') || '';
        if (href.indexOf('work.weixin.qq.com') > -1) {
          var tgt = (el.getAttribute('data-gp-target') || 'wecom_general');
          send('wecom_click', tgt, extractTriggerContext(el));
          return;
        }
      }
      if (el.hasAttribute('data-cy-qr-expand')) {
        var pickTxt = cleanText(el.getAttribute('data-cy-pick') || '', 64);
        send('float_open', 'drawer_qr_expand', pickTxt ? ('展开扫码：' + pickTxt) : '展开二维码');
      } else if (el.hasAttribute('data-cy-float-consult')) {
        send('float_open', 'float_modal', extractTriggerContext(el));
      } else if (el.hasAttribute('data-open-consult')) {
        send('float_open', 'page_consult', extractTriggerContext(el));
      } else if (el.id === 'cy-detail-buy') {
        send('float_open', 'course_buy', extractTriggerContext(el));
      }
    },
    true
  );
})();
