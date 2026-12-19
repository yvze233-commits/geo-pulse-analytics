(() => {
  'use strict';

  const TOKEN_KEY = 'geopulse_analytics_token';
  const PALETTE = ['#39C5BB', '#E4007F', '#7C6CF6', '#F59E0B', '#0EA5E9', '#10B981', '#64748B'];

  const METRIC_CFG = {
    activeUsers: { label: '活跃用户', color: '#39C5BB', prevKey: 'activeUsers', unit: '人' },
    sessions: { label: '会话数', color: '#7C6CF6', prevKey: 'sessions', unit: '次' },
    engagementRate: { label: '互动率', color: '#10B981', prevKey: 'engagementRate', unit: '%', isPct: true },
    pageViews: { label: '浏览量 PV', color: '#0EA5E9', prevKey: 'pageViews', unit: '次' },
    leads: { label: '关键转化', color: '#E4007F', prevKey: 'leads', unit: '人' },
  };

  const AI_CHANNELS = new Set(['doubao', 'deepseek', 'kimi', 'yuanbao', 'chatgpt', 'perplexity', 'metaso', 'wenxin', 'tongyi', 'chatglm', 'claude', 'gemini', 'grok']);
  const SEARCH_CHANNELS = new Set(['google', 'baidu', 'bing', 'sogou', 'toutiao', 'so360', 'quark']);
  const SOCIAL_CHANNELS = new Set(['wechat', 'zhihu', 'xiaohongshu', 'douyin', 'bilibili', 'uc', 'qq', 'weibo']);
  function channelToGroup(ch) {
    if (AI_CHANNELS.has(ch)) return 'ai';
    if (SEARCH_CHANNELS.has(ch)) return 'search';
    if (SOCIAL_CHANNELS.has(ch)) return 'social';
    return 'direct';
  }

  const state = {
    token: localStorage.getItem(TOKEN_KEY) || '',
    range: '7d',
    site: 'example.com',
    activeView: 'home',
    comparePrev: true,
    excludeTest: true,
    selectedMetrics: new Set(['activeUsers', 'leads']),
    sankeyLockNode: '', // '' or exact node name e.g. '结果·弹窗扫码咨询' / '渠道·百度搜索'
    rtMode: 'merged',
    acqDim: 'session',
    hmMode: 'pv',
    audDim: 'cities',
    crmMode: 'leads', // 'leads' | 'visitors'
    statusFilter: 'valid',
    wecomOnly: false,
    visFilter: 'all',
    leadSearch: '',
    visSearch: '',
    streamPage: 1,
    chinaLoaded: false,
    rtData: null,
    anData: null,
    statsData: null,
    kwData: null,
    spData: null,
    spDim: 'spider',
    spCat: 'all',
    spSearch: '',
    spPage: 1,
    explorers: {},
    charts: {},
    drawerCopy: '',
    drawerVid: '',
    drawerStatus: 'pending',
  };

  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s == null ? '' : s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
  const fmtNum = (n) => Number(n || 0).toLocaleString('zh-CN');
  function fmtDur(sec) {
    const s = Math.max(0, Number(sec || 0));
    if (s < 60) return s + '秒';
    const m = Math.floor(s / 60), r = s % 60;
    return m < 60 ? (m + '分' + (r ? r + '秒' : '')) : (Math.floor(m / 60) + '时' + (m % 60) + '分');
  }

  let toastTimer = null;
  function showToast(msg) {
    const t = $('toast'); if (!t) return;
    t.textContent = msg; t.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { t.hidden = true; }, 2500);
  }
  async function copyText(text, msg = '已复制') {
    try {
      if (navigator.clipboard?.writeText) await navigator.clipboard.writeText(text);
      else { const ta = document.createElement('textarea'); ta.value = text; ta.style.position = 'fixed'; ta.style.opacity = '0'; document.body.appendChild(ta); ta.select(); document.execCommand('copy'); document.body.removeChild(ta); }
      showToast(msg);
    } catch { showToast('复制失败'); }
  }

  function getChart(id) {
    const el = $(id);
    if (!el || typeof window.echarts === 'undefined') return null;
    if (!state.charts[id]) {
      state.charts[id] = window.echarts.init(el);
    }
    return state.charts[id];
  }
  function resizeVisibleCharts() {
    requestAnimationFrame(() => {
      Object.values(state.charts).forEach((ch) => {
        try { if (ch && !ch.isDisposed()) ch.resize(); } catch (_) {}
      });
    });
  }
  window.addEventListener('resize', resizeVisibleCharts);

  // Normalize Aliyun DataV China GeoJSON province names cleanly (strip 省/市/自治区)
  async function ensureChinaMap() {
    if (state.chinaLoaded || typeof window.echarts === 'undefined') return;
    try {
      const geo = await fetch('/china.json').then((r) => r.json());
      if (geo && geo.features) {
        geo.features.forEach((f) => {
          if (f.properties && f.properties.name) {
            f.properties.name = f.properties.name.replace(/(省|市|自治区|回族自治区|维吾尔自治区|壮族自治区|特别行政区)$/, '');
          }
        });
        window.echarts.registerMap('china', geo);
        state.chinaLoaded = true;
      }
    } catch (e) { console.error('china.json load error:', e); }
  }

  function pillCls(ch, grp) {
    if (ch === 'doubao') return 'is-doubao';
    if (ch === 'classroom_return') return 'is-classroom';
    if (grp === 'ai') return 'is-ai';
    if (grp === 'search') return 'is-search';
    if (grp === 'social') return 'is-social';
    return '';
  }
  function evCls(name) {
    if (['generate_lead', 'consult_qr_open', 'qualify_lead', 'close_convert_lead'].includes(name)) return 'is-conv';
    if (name === 'page_view') return 'is-pv';
    return '';
  }
  function evCn(name) {
    return ({
      page_view: '页面浏览', session_start: '会话开始', first_visit: '首次访问',
      user_engagement: '有效互动', scroll: '滚动', generate_lead: '直达企微',
      consult_qr_open: '咨询扫码', qualify_lead: '销售认领', close_convert_lead: '已成交',
    })[name] || '';
  }
  function actLbl(e) {
    if (e.event === 'wecom_click') return e.target === 'wecom_korea' ? '直达企微 · 韩语' : '直达企微 · 咨询';
    if (e.event === 'float_open') return e.target === 'course_buy' ? '弹窗扫码 · 购课' : '弹窗扫码 · 咨询';
    return '页面浏览';
  }
  function buildCopyCard(e) {
    return [
      `【GeoPulse 线索对账 ${e.leadCode || ''}】`,
      `• 最近时间：${e.fullTimeStr || e.timeStr}（北京）`,
      `• 地区：${e.region || '未知'}${e.ipMasked ? '（' + e.ipMasked + '）' : ''}`,
      `• 渠道：${e.channelLabel}${e.searchKeyword ? ` · 搜「${e.searchKeyword}」` : ''}`,
      `• 阶段：${actLbl(e)}（直达 ${e.wecomCount || 0} · 扫码 ${e.floatCount || 0}）`,
      `• 意向：${e.intentLabel || e.path}`,
      `• 轨迹：${(e.trail && e.trail.length ? e.trail : [e.path]).join(' → ')}（${e.pageCount || 1}页 · ${fmtDur(e.durationSec)}）`,
      `• 环境：${e.osBrowser || (e.device === 'mobile' ? '手机端' : '桌面端')}`,
    ].join('\n');
  }
  function setDelta(el, curr, prev, isPct = false, pk = null) {
    if (!el) return;
    el.classList.remove('is-up', 'is-down');
    el.removeAttribute('title');
    if (state.range === 'all' || !state.comparePrev) { el.textContent = state.range === 'all' ? '全周期' : '未对比'; return; }
    const prevDays = pk && typeof pk.prevDays === 'number' ? pk.prevDays : null;
    const currDays = pk && typeof pk.currDays === 'number' ? pk.currDays : null;
    const isPartial = Boolean(pk && pk.isPartialPrev && prevDays > 0 && currDays > 0);
    if (prevDays === 0) {
      el.textContent = '上期无记录';
      el.title = `数据库从 ${(pk.firstDbDay || '12-09').slice(5)} 开始记录，上一周期无历史数据`;
      return;
    }
    if (!prev && !curr) { el.textContent = '持平'; return; }
    if (!prev && curr > 0) { el.textContent = '上期无记录'; return; }

    if (isPartial && !isPct) {
      const currAvg = curr / currDays;
      const prevAvg = prev / prevDays;
      const diff = Math.round(((currAvg - prevAvg) / prevAvg) * 100);
      el.title = `上周期仅 ${prevDays} 天有数据（${(pk.firstDbDay || '2026-12-09').slice(5)} 起建库），已按日均对比：本期 ${currAvg.toFixed(1)}/天 vs 上期 ${prevAvg.toFixed(1)}/天`;
      if (diff > 0) { el.textContent = `日均 ↗ +${diff}%`; el.classList.add('is-up'); }
      else if (diff < 0) { el.textContent = `日均 ↘ ${diff}%`; el.classList.add('is-down'); }
      else el.textContent = '日均持平';
      return;
    }

    const diff = isPct ? Number((curr - prev).toFixed(1)) : Math.round(((curr - prev) / prev) * 100);
    if (isPartial && isPct) {
      el.title = `上周期仅 ${prevDays} 天有数据（${(pk.firstDbDay || '2026-12-09').slice(5)} 起建库）`;
    }
    if (diff > 0) { el.textContent = (isPct ? `↗ +${diff}pp` : `↗ +${diff}%`); el.classList.add('is-up'); }
    else if (diff < 0) { el.textContent = (isPct ? `↘ ${diff}pp` : `↘ ${diff}%`); el.classList.add('is-down'); }
    else el.textContent = '持平';
  }

  function showLock(msg = '') { $('app-shell').hidden = true; $('lock-screen').hidden = false; $('lock-err').textContent = msg; setTimeout(() => $('lock-input')?.focus(), 40); }
  function showApp() { $('lock-screen').hidden = true; $('app-shell').hidden = false; }

  const VALID_VIEWS = new Set(['home', 'realtime', 'explore', 'acquisition', 'retention', 'audience', 'spiders']);
  function switchView(view) {
    state.activeView = VALID_VIEWS.has(view) ? view : 'home';
    document.querySelectorAll('#view-nav .nav-btn').forEach((b) => b.classList.toggle('is-active', b.dataset.view === state.activeView));
    document.querySelectorAll('[data-view-panel]').forEach((s) => { s.hidden = s.dataset.viewPanel !== state.activeView; });
    $('sidebar')?.classList.remove('is-open');
    if ($('sidebar-backdrop')) $('sidebar-backdrop').hidden = true;

    // Smart topbar: hide historical range & compare toggle on Realtime view!
    const isRt = state.activeView === 'realtime';
    if ($('range-group')) $('range-group').hidden = isRt;
    if ($('compare-wrap')) $('compare-wrap').hidden = isRt;
    if ($('rt-window-pill')) $('rt-window-pill').hidden = !isRt;

    if (state.activeView === 'realtime') { fetchRealtime(false); renderRealtimeCharts(); }
    if (state.activeView === 'home') renderHomeView();
    if (state.activeView === 'explore') renderExploreView();
    if (state.activeView === 'acquisition') { if (!state.kwData) fetchKeywords(false); renderAcquisitionView(); }
    if (state.activeView === 'retention') renderRetentionView();
    if (state.activeView === 'audience') renderAudienceView();
    if (state.activeView === 'spiders') { if (!state.spData) fetchSpiders(); renderSpidersView(); }
    resizeVisibleCharts();
  }

  // =========================================================================
  // REUSABLE GA4 DATA EXPLORER (Persistent IME-Safe Search + Exact Weighted Totals!)
  // =========================================================================
  function renderExplorer(containerId, opts) {
    const box = $(containerId); if (!box) return;
    const key = opts.id || containerId;
    if (!state.explorers[key]) state.explorers[key] = { q: '', sortKey: opts.defaultSort || null, sortDir: opts.defaultDir || 'desc', page: 1, pageSize: opts.pageSize || 10 };
    const ex = state.explorers[key];
    box._exOpts = opts;

    // Build persistent shell ONCE per explorer key (never destroys <input> during Chinese IME!)
    if (box.dataset.exKey !== key || !box.querySelector(':scope > .ex-bar')) {
      box.dataset.exKey = key;
      box.innerHTML = `
        <div class="ex-bar">
          <input type="search" class="ga-search" data-ex-q value="${esc(ex.q)}" placeholder="${esc(opts.searchPlaceholder || '🔍 搜索过滤...')}">
          <div class="ex-r">
            <span class="pg-txt" data-ex-range></span>
            <button type="button" class="pg-btn" data-ex-p>‹</button>
            <button type="button" class="pg-btn" data-ex-n>›</button>
          </div>
        </div>
        <div class="table-wrap" data-ex-slot></div>`;

      const inp = box.querySelector('[data-ex-q]');
      let composing = false;
      inp.addEventListener('compositionstart', () => { composing = true; });
      inp.addEventListener('compositionend', (e) => {
        composing = false;
        ex.q = e.target.value; ex.page = 1;
        paintExplorerBody(box, ex, box._exOpts);
      });
      inp.addEventListener('input', (e) => {
        if (composing) return;
        ex.q = e.target.value; ex.page = 1;
        paintExplorerBody(box, ex, box._exOpts);
      });
      box.querySelector('[data-ex-p]').addEventListener('click', () => {
        if (ex.page > 1) { ex.page--; paintExplorerBody(box, ex, box._exOpts); }
      });
      box.querySelector('[data-ex-n]').addEventListener('click', () => {
        ex.page++; paintExplorerBody(box, ex, box._exOpts);
      });
    } else {
      const inp = box.querySelector('[data-ex-q]');
      if (inp && document.activeElement !== inp) {
        inp.value = ex.q;
        inp.placeholder = opts.searchPlaceholder || '🔍 搜索过滤...';
      }
    }
    paintExplorerBody(box, ex, opts);
  }

  function paintExplorerBody(box, ex, opts) {
    const cols = opts.columns || [], raw = opts.rows || [];
    const q = (ex.q || '').trim().toLowerCase();
    const filtered = q ? raw.filter((r) => opts.searchText(r).toLowerCase().includes(q)) : raw;
    const sorted = [...filtered];
    if (ex.sortKey) {
      sorted.sort((a, b) => (ex.sortDir === 'asc' ? 1 : -1) * (Number(a[ex.sortKey] ?? 0) - Number(b[ex.sortKey] ?? 0)));
    }
    const totalPages = Math.max(1, Math.ceil(sorted.length / ex.pageSize));
    if (ex.page > totalPages) ex.page = totalPages;
    if (ex.page < 1) ex.page = 1;
    const start = (ex.page - 1) * ex.pageSize;
    const pageRows = sorted.slice(start, start + ex.pageSize);

    const colMax = {}, colSum = {};
    cols.forEach((c) => {
      if (c.bar || c.sum || c.weightKey) {
        let mx = 0, sm = 0;
        filtered.forEach((r) => { const v = Number(r[c.key] || 0); if (v > mx) mx = v; sm += v; });
        colMax[c.key] = mx || 1;
        colSum[c.key] = sm;
      }
    });

    const th = cols.map((c) => {
      const isS = ex.sortKey === c.key;
      const arr = c.sortable ? (isS ? (ex.sortDir === 'asc' ? ' ▲' : ' ▼') : ' ⇅') : '';
      return `<th class="${c.num ? 'num' : ''}${c.sortable ? ' is-sort' : ''}${isS ? ' is-sorted' : ''}" ${c.sortable ? `data-sk="${esc(c.key)}"` : ''}>${esc(c.label)}${arr}</th>`;
    }).join('');

    const ov = (!q && opts.totalOverride) ? opts.totalOverride : null;
    const totRow = opts.showTotal && filtered.length
      ? `<tr class="tot-row">${cols.map((c, i) => {
          if (i === 0) return `<td>${esc(opts.totalLabel || '总计 / 汇总')} <span class="sub">(${filtered.length} 项)</span></td>`;
          if (c.totalRender) return `<td class="${c.num ? 'num' : ''}">${c.totalRender(filtered, colSum, ov)}</td>`;
          if (ov && ov[c.key] != null) return `<td class="${c.num ? 'num' : ''}">${ov[c.key]}</td>`;
          if (c.weightKey) {
            let numSum = 0, denSum = 0;
            filtered.forEach((r) => { const w = Number(r[c.weightKey] || 0); numSum += Number(r[c.key] || 0) * w; denSum += w; });
            const wAvg = denSum > 0 ? (numSum / denSum) : 0;
            return `<td class="num">${c.format ? c.format(Number(wAvg.toFixed(1))) : (wAvg.toFixed(1) + (c.suffix || ''))}</td>`;
          }
          if (c.sum) return `<td class="num">${fmtNum(colSum[c.key])}${c.showShare ? ' <span class="sub">100%</span>' : ''}</td>`;
          return `<td class="${c.num ? 'num' : ''}">—</td>`;
        }).join('')}</tr>`
      : '';

    const body = pageRows.length
      ? pageRows.map((r) => `<tr>${cols.map((c) => {
          if (c.render) return `<td class="${c.num ? 'num' : ''}">${c.render(r, colMax, colSum)}</td>`;
          const v = r[c.key];
          if (c.bar) {
            const num = Number(v || 0);
            const w = Math.max(num > 0 ? 4 : 0, Math.round((num / (colMax[c.key] || 1)) * 100));
            const denom = (!q && c.shareDenom) ? c.shareDenom : colSum[c.key];
            const sh = c.showShare && denom > 0 ? Number(((num / denom) * 100).toFixed(1)) : null;
            return `<td class="num"><div class="cell-m"><b>${c.format ? c.format(num) : fmtNum(num)}${c.suffix || ''}${sh != null ? `<small>(${sh}%)</small>` : ''}</b><div class="cell-b${c.pink ? ' is-pink' : ''}"><i style="width:${w}%"></i></div></div></td>`;
          }
          return `<td class="${c.num ? 'num' : ''}">${c.format ? c.format(v) : esc(v)}</td>`;
        }).join('')}</tr>`).join('')
      : `<tr><td colspan="${cols.length}" class="empty-cell">${esc(opts.emptyText || '暂无数据')}</td></tr>`;

    const rangeEl = box.querySelector('[data-ex-range]');
    if (rangeEl) rangeEl.textContent = sorted.length ? `第 ${start + 1}-${Math.min(start + ex.pageSize, sorted.length)} 项 / 共 ${sorted.length} 项` : '0 项';
    const prevBtn = box.querySelector('[data-ex-p]');
    const nextBtn = box.querySelector('[data-ex-n]');
    if (prevBtn) prevBtn.disabled = ex.page <= 1;
    if (nextBtn) nextBtn.disabled = ex.page >= totalPages;

    const slot = box.querySelector('[data-ex-slot]');
    if (slot) {
      slot.innerHTML = `<table class="ga-table"><thead><tr>${th}</tr></thead><tbody>${totRow}${body}</tbody></table>`;
      slot.querySelectorAll('th[data-sk]').forEach((el) => el.addEventListener('click', () => {
        const sk = el.dataset.sk;
        if (ex.sortKey === sk) ex.sortDir = ex.sortDir === 'desc' ? 'asc' : 'desc';
        else { ex.sortKey = sk; ex.sortDir = 'desc'; }
        ex.page = 1;
        paintExplorerBody(box, ex, box._exOpts);
      }));
    }
  }

  // =========================================================================
  // DATA FETCHERS (With AbortController + Monotonic Sequence Guard — Zero Race Overwrite!)
  // =========================================================================
  const reqSeq = { rt: 0, an: 0, st: 0, kw: 0, sp: 0 };
  const reqCtrl = {};
  function nextReq(key) {
    if (reqCtrl[key]) { try { reqCtrl[key].abort(); } catch (_) {} }
    const ctrl = typeof AbortController !== 'undefined' ? new AbortController() : null;
    reqCtrl[key] = ctrl;
    reqSeq[key] += 1;
    return { seq: reqSeq[key], signal: ctrl ? ctrl.signal : undefined };
  }

  async function fetchRealtime(force = false) {
    if (!state.token) return;
    const { seq, signal } = nextReq('rt');
    try {
      const res = await fetch(`/api/realtime?mode=${encodeURIComponent(state.rtMode)}&refresh=${force ? '1' : '0'}`, { headers: { 'X-Auth-Token': state.token }, signal });
      if (seq !== reqSeq.rt) return;
      if (res.status === 401) { localStorage.removeItem(TOKEN_KEY); state.token = ''; showLock('会话已失效'); return; }
      const d = await res.json();
      if (seq !== reqSeq.rt) return;
      if (d && d.ok) {
        state.rtData = d;
        showApp();
        renderRealtimeMiniHome();
        if (state.activeView === 'realtime') renderRealtimeCharts();
      }
    } catch (e) { if (e?.name !== 'AbortError') console.error('fetchRealtime:', e); }
  }

  async function fetchAnalytics(forceGa4 = false) {
    if (!state.token) return;
    const { seq, signal } = nextReq('an');
    try {
      const url = `/api/analytics?range=${encodeURIComponent(state.range)}&site=${encodeURIComponent(state.site)}&exclude_test=${state.excludeTest ? '1' : '0'}&refresh=${forceGa4 ? '1' : '0'}`;
      const res = await fetch(url, { headers: { 'X-Auth-Token': state.token }, signal });
      if (seq !== reqSeq.an) return;
      if (res.status === 401) return;
      const d = await res.json();
      if (seq !== reqSeq.an) return;
      if (d && d.ok) {
        state.anData = d; showApp();
        renderSettingsMp();
        if (state.activeView === 'home') renderHomeView();
        else if (state.activeView === 'explore') renderExploreView();
        else if (state.activeView === 'acquisition') renderAcquisitionView();
        else if (state.activeView === 'retention') renderRetentionView();
        else if (state.activeView === 'audience') renderAudienceView();
      }
    } catch (e) { if (e?.name !== 'AbortError') console.error('fetchAnalytics:', e); }
  }

  async function fetchStats() {
    if (!state.token) return;
    const { seq, signal } = nextReq('st');
    try {
      const url = `/api/stats?range=${encodeURIComponent(state.range)}&site=${encodeURIComponent(state.site)}&exclude_test=${state.excludeTest ? '1' : '0'}`;
      const res = await fetch(url, { headers: { 'X-Auth-Token': state.token }, signal });
      if (seq !== reqSeq.st) return;
      if (res.status === 401) { localStorage.removeItem(TOKEN_KEY); state.token = ''; showLock('会话已失效'); return; }
      const d = await res.json();
      if (seq !== reqSeq.st) return;
      if (d && d.ok) {
        state.statsData = d; showApp();
        if ($('updated-at')) $('updated-at').textContent = '同步于 ' + d.updatedAt.slice(11);
        const tc = d.tabCounts || {}, fn = d.funnelCounts || {};
        const recAll = d.recentEvents || [];
        const aiCnt = recAll.filter((x) => x.group === 'ai').length;
        const searchCnt = recAll.filter((x) => x.group === 'search').length;
        const socialCnt = recAll.filter((x) => x.group === 'social').length;
        if ($('nav-badge-leads')) $('nav-badge-leads').textContent = fmtNum(tc.conv || 0);
        if ($('cnt-leads')) $('cnt-leads').textContent = fmtNum(tc.conv || 0);
        if ($('cnt-visitors')) $('cnt-visitors').textContent = fmtNum(recAll.length);
        if ($('cnt-wecom')) $('cnt-wecom').textContent = fmtNum(tc.wecom || 0);
        if ($('vf-all')) $('vf-all').textContent = fmtNum(recAll.length);
        if ($('vf-ai')) $('vf-ai').textContent = fmtNum(aiCnt);
        if ($('vf-search')) $('vf-search').textContent = fmtNum(searchCnt);
        if ($('vf-social')) $('vf-social').textContent = fmtNum(socialCnt);
        if ($('vf-conv')) $('vf-conv').textContent = fmtNum(recAll.filter((x) => x.isLead).length);
        if ($('vf-classroom')) $('vf-classroom').textContent = fmtNum(recAll.filter((x) => x.channel === 'classroom_return').length);
        ['valid', 'pending', 'confirmed', 'converted', 'test'].forEach((k) => { if ($('fn-' + k)) $('fn-' + k).textContent = fmtNum(fn[k] || 0); });
        if ($('btn-clear-staging')) { const sc = Number(d.stagingCount || 0); $('btn-clear-staging').hidden = sc <= 0; $('btn-clear-staging').textContent = `清空测试站 (${sc})`; }
        if ($('btn-global-ex-test')) { $('btn-global-ex-test').classList.toggle('is-on', state.excludeTest); $('btn-global-ex-test').textContent = state.excludeTest ? `已排测试 (${fn.test || 0})` : '包含测试流量'; }
        renderHomePagesExplorer();
        if (state.activeView === 'explore') renderLeadsView();
      }
    } catch (e) { if (e?.name !== 'AbortError') console.error('fetchStats:', e); }
  }

  async function fetchKeywords(force = false) {
    if (!state.token) return;
    const { seq, signal } = nextReq('kw');
    try {
      const res = await fetch(`/api/keywords?days=28&refresh=${force ? '1' : '0'}&site=${encodeURIComponent(state.site)}&exclude_test=${state.excludeTest ? '1' : '0'}`, { headers: { 'X-Auth-Token': state.token }, signal });
      if (seq !== reqSeq.kw) return;
      if (res.status === 401) return;
      const d = await res.json();
      if (seq !== reqSeq.kw) return;
      if (d && d.ok) { state.kwData = d; if (state.activeView === 'acquisition') renderAcquisitionExplorer(); }
    } catch (_) {}
  }

  async function fetchSpiders() {
    if (!state.token) return;
    const { seq, signal } = nextReq('sp');
    try {
      const qs = new URLSearchParams({ range: state.range, site: state.site });
      const res = await fetch('/api/spiders?' + qs, { headers: { 'X-Auth-Token': state.token }, signal });
      if (seq !== reqSeq.sp) return;
      if (res.status === 401) return;
      const d = await res.json();
      if (seq !== reqSeq.sp) return;
      if (d && d.ok) {
        state.spData = d;
        const sum = d.summary || {};
        if ($('nav-badge-spiders')) $('nav-badge-spiders').textContent = fmtNum(sum.totalHits || 0);
        if (state.activeView === 'spiders') renderSpidersView();
      }
    } catch (e) { if (e?.name !== 'AbortError') console.error('fetchSpiders:', e); }
  }

  // =========================================================================
  // VIEW 1: HOME (Miku Insights + ECharts Period-Over-Period + ECharts Sankey!)
  // =========================================================================
  function syncMetricTabUI() {
    document.querySelectorAll('[data-metric-tabs] .sc-tab').forEach((b) => {
      b.classList.toggle('is-active', state.selectedMetrics.has(b.dataset.metric));
    });
    const sz = state.selectedMetrics.size;
    const isAll = sz === 5;
    const isCore = sz === 2 && state.selectedMetrics.has('activeUsers') && state.selectedMetrics.has('leads');
    const isTraffic = sz === 3 && state.selectedMetrics.has('activeUsers') && state.selectedMetrics.has('sessions') && state.selectedMetrics.has('pageViews');
    const isSingle = sz === 1 && state.selectedMetrics.has('activeUsers');
    document.querySelectorAll('[data-mpreset]').forEach((b) => {
      const p = b.dataset.mpreset;
      b.classList.toggle('is-on', (p === 'all' && isAll) || (p === 'core' && isCore) || (p === 'traffic' && isTraffic) || (p === 'single' && isSingle));
    });
  }

  function updateAllKpiHeaders() {
    const d = state.anData; if (!d) return;
    const k = d.snapshotKpis || {}, pk = d.prevKpis || {};
    document.querySelectorAll('[data-kpi="uv"]').forEach((el) => { el.textContent = fmtNum(k.activeUsers); });
    document.querySelectorAll('[data-kpi="sess"]').forEach((el) => { el.textContent = fmtNum(k.sessions); });
    document.querySelectorAll('[data-kpi="eng"]').forEach((el) => { el.textContent = k.engagementRate + '%'; });
    document.querySelectorAll('[data-kpi="pv"]').forEach((el) => { el.textContent = fmtNum(k.pageViews); });
    document.querySelectorAll('[data-kpi="leads"]').forEach((el) => { el.textContent = fmtNum(k.keyEvents); });
    if ($('home-cvr')) $('home-cvr').textContent = k.cvr + '%';

    document.querySelectorAll('[data-kpid="uv"]').forEach((el) => setDelta(el, k.activeUsers, pk.activeUsers, false, pk));
    document.querySelectorAll('[data-kpid="sess"]').forEach((el) => setDelta(el, k.sessions, pk.sessions, false, pk));
    document.querySelectorAll('[data-kpid="eng"]').forEach((el) => setDelta(el, k.engagementRate, pk.engagementRate, true, pk));
    document.querySelectorAll('[data-kpid="pv"]').forEach((el) => setDelta(el, k.pageViews, pk.pageViews, false, pk));
    document.querySelectorAll('[data-kpid="leads"]').forEach((el) => setDelta(el, k.keyEvents, pk.keyEvents, false, pk));
    syncMetricTabUI();
  }

  function renderHomeView() {
    const d = state.anData; if (!d) return;

    // Miku Auto-Insights
    const insRow = $('miku-insights-row');
    if (insRow) {
      const ins = d.mikuInsights || [];
      insRow.innerHTML = ins.length
        ? ins.map((it) => `<button type="button" class="insight-card is-${esc(it.tone)}" data-jump-view="${esc(it.view)}"><span>♪ ${esc(it.tag)}</span><strong>${esc(it.title)}</strong><small>${esc(it.desc)}</small></button>`).join('')
        : '<div class="insight-skeleton">数据持续累计中，自动诊断将实时呈现。</div>';
      insRow.querySelectorAll('[data-jump-view]').forEach((b) => b.addEventListener('click', () => switchView(b.dataset.jumpView)));
    }

    updateAllKpiHeaders();
    renderMultiMetricTrend('ec-home-trend');
    renderHomePagesExplorer();
    renderRealtimeMiniHome();
  }

  const METRIC_ORDER = ['activeUsers', 'sessions', 'engagementRate', 'pageViews', 'leads'];

  function renderMultiMetricTrend(chartId) {
    const d = state.anData, ch = getChart(chartId);
    if (!d || !ch) return;
    const cur = d.dailySeries || [], prev = d.prevDailySeries || [];
    const activeList = METRIC_ORDER.filter((m) => state.selectedMetrics.has(m));
    if (!activeList.length) activeList.push('activeUsers');

    const labels = cur.map((r) => r.label);
    const hasPct = activeList.includes('engagementRate');
    const hasCount = activeList.some((m) => m !== 'engagementRate');
    const multiCount = activeList.length;
    const showPrevDashed = state.comparePrev && state.range !== 'all' && prev.length > 0 && multiCount <= 2;

    const series = [];
    activeList.forEach((m) => {
      const cfg = METRIC_CFG[m] || METRIC_CFG.activeUsers;
      const yIdx = (hasCount && cfg.isPct) ? 1 : 0;
      const curVals = cur.map((r) => Number(r[m] || 0));
      series.push({
        name: showPrevDashed ? `本期 · ${cfg.label}` : cfg.label,
        type: 'line',
        yAxisIndex: yIdx,
        smooth: 0.32,
        symbol: 'circle',
        symbolSize: cur.length <= 10 ? 7 : 5,
        data: curVals,
        lineStyle: { width: multiCount === 1 ? 3 : 2.5, color: cfg.color },
        itemStyle: { color: cfg.color, borderColor: '#FFFFFF', borderWidth: 1.8 },
        areaStyle: multiCount === 1
          ? { color: new window.echarts.graphic.LinearGradient(0, 0, 0, 1, [{ offset: 0, color: cfg.color + '33' }, { offset: 1, color: cfg.color + '03' }]) }
          : { color: cfg.color + '0D' },
        _metricUnit: cfg.unit || '',
        _isPct: Boolean(cfg.isPct),
      });

      if (showPrevDashed) {
        const prevVals = cur.map((_, idx) => {
          const p = prev[idx];
          return (p != null && p[cfg.prevKey] != null) ? Number(p[cfg.prevKey]) : null;
        });
        if (prevVals.some((v) => v !== null)) {
          series.push({
            name: `上期 · ${cfg.label}`,
            type: 'line',
            yAxisIndex: yIdx,
            smooth: 0.32,
            symbol: 'circle',
            symbolSize: 4,
            connectNulls: false,
            data: prevVals,
            lineStyle: { width: 1.8, type: 'dashed', color: multiCount === 1 ? '#94A3B8' : (cfg.color + '88') },
            itemStyle: { color: multiCount === 1 ? '#94A3B8' : cfg.color },
            _metricUnit: cfg.unit || '',
            _isPct: Boolean(cfg.isPct),
          });
        }
      }
    });

    const yAxis = [];
    if (hasCount && hasPct) {
      yAxis.push(
        { type: 'value', name: '人数 / 次数', nameTextStyle: { color: '#839B9E', fontSize: 10.5 }, splitLine: { lineStyle: { color: '#EDF5F5', type: 'dashed' } }, axisLabel: { color: '#839B9E', fontSize: 11 } },
        { type: 'value', name: '互动率 %', max: 100, nameTextStyle: { color: '#10B981', fontSize: 10.5 }, splitLine: { show: false }, axisLabel: { color: '#10B981', fontSize: 11, formatter: '{value}%' } }
      );
    } else if (hasPct) {
      yAxis.push({ type: 'value', max: 100, splitLine: { lineStyle: { color: '#EDF5F5', type: 'dashed' } }, axisLabel: { color: '#10B981', fontSize: 11, formatter: '{value}%' } });
    } else {
      yAxis.push({ type: 'value', splitLine: { lineStyle: { color: '#EDF5F5', type: 'dashed' } }, axisLabel: { color: '#839B9E', fontSize: 11 } });
    }

    ch.setOption({
      tooltip: {
        trigger: 'axis', backgroundColor: 'rgba(255,255,255,0.97)', borderColor: '#39C5BB', textStyle: { color: '#172B2E', fontSize: 12 },
        formatter: (params) => {
          const head = `<b>${esc(params[0]?.axisValue || '')}</b>`;
          const lines = params.map((p) => {
            const sCfg = series[p.seriesIndex] || {};
            const valStr = p.value == null
              ? '<span style="color:#94A3B8">无历史数据</span>'
              : `<b>${sCfg._isPct ? p.value + '%' : fmtNum(p.value) + (sCfg._metricUnit ? ' ' + sCfg._metricUnit : '')}</b>`;
            return `${p.marker}${esc(p.seriesName)}：${valStr}`;
          });
          return [head, ...lines].join('<br/>');
        },
      },
      legend: { top: 2, left: 'center', textStyle: { color: '#526B6E', fontSize: 11.5 } },
      grid: { left: 46, right: hasCount && hasPct ? 52 : 18, top: 48, bottom: 24 },
      xAxis: { type: 'category', boundaryGap: false, data: labels, axisLine: { lineStyle: { color: '#DCEAEA' } }, axisLabel: { color: '#839B9E', fontSize: 11 } },
      yAxis,
      series,
    }, true);
  }

  function renderAllActiveTrends() {
    syncMetricTabUI();
    if (state.activeView === 'home') renderMultiMetricTrend('ec-home-trend');
    if (state.activeView === 'explore') renderMultiMetricTrend('ec-exp-trend');
  }

  function renderExploreSankeyChart() {
    const d = state.anData, ch = getChart('ec-exp-sankey');
    if (!d || !ch) return;
    const allTriplets = d.sankeyTriplets || [];
    const lock = state.sankeyLockNode || '';

    // Filter triplets cleanly when a node is locked
    const activeTrips = lock
      ? allTriplets.filter((t) => t.ch === lock || t.lp === lock || t.out === lock)
      : allTriplets;

    // Update lock banner & quick buttons
    const banner = $('sankey-lock-banner');
    if (banner) {
      if (lock) {
        const lockTot = activeTrips.reduce((a, t) => a + t.v, 0);
        const cleanNm = lock.replace(/^[^·]+·/, '');
        const dirHint = lock.startsWith('结果·') ? '反向溯源全部前端渠道与着陆页' : lock.startsWith('渠道·') ? '正向推导全部着陆页与最终结果' : '展示经过该页面的全部来源与结果';
        if ($('sankey-lock-text')) $('sankey-lock-text').textContent = `已锁定「${cleanNm}」（共 ${fmtNum(lockTot)} 人）· ${dirHint}（再次点击节点可解锁）`;
        banner.hidden = false;
      } else {
        banner.hidden = true;
      }
    }
    $('sankey-quick-lock')?.querySelectorAll('[data-sk-lock]').forEach((b) => {
      b.classList.toggle('is-active', b.dataset.skLock === lock);
    });

    if (!activeTrips.length) {
      ch.setOption({ title: { text: lock ? `本周期「${lock.replace(/^[^·]+·/, '')}」暂无访客记录` : '本周期暂无路径数据', left: 'center', top: 'middle', textStyle: { color: '#839B9E', fontSize: 13 } }, series: [] }, true);
      return;
    }

    // Aggregate exact nodes & links from activeTrips + precompute exact hover breakdown tables!
    const clMap = {}, loMap = {}, nodeSet = new Set();
    const byOutCh = {}, byOutLp = {}, byChOut = {}, byChLp = {}, byLpCh = {}, byLpOut = {};
    const addMap = (obj, k1, k2, v) => { if (!obj[k1]) obj[k1] = {}; obj[k1][k2] = (obj[k1][k2] || 0) + v; };

    activeTrips.forEach((t) => {
      nodeSet.add(t.ch); nodeSet.add(t.lp); nodeSet.add(t.out);
      const k1 = `${t.ch}|||${t.lp}`, k2 = `${t.lp}|||${t.out}`;
      clMap[k1] = (clMap[k1] || 0) + t.v;
      loMap[k2] = (loMap[k2] || 0) + t.v;
      addMap(byOutCh, t.out, t.ch, t.v);
      addMap(byOutLp, t.out, t.lp, t.v);
      addMap(byChOut, t.ch, t.out, t.v);
      addMap(byChLp, t.ch, t.lp, t.v);
      addMap(byLpCh, t.lp, t.ch, t.v);
      addMap(byLpOut, t.lp, t.out, t.v);
    });

    const links = [];
    Object.entries(clMap).sort((a, b) => b[1] - a[1]).forEach(([k, v]) => { const [s, t] = k.split('|||'); links.push({ source: s, target: t, value: v }); });
    Object.entries(loMap).sort((a, b) => b[1] - a[1]).forEach(([k, v]) => { const [s, t] = k.split('|||'); links.push({ source: s, target: t, value: v }); });

    const nodes = [...nodeSet].sort().map((nm) => {
      let color = '#39C5BB';
      if (nm.startsWith('渠道·')) color = '#39C5BB';
      else if (nm.startsWith('着陆·')) color = '#7C6CF6';
      else if (nm.includes('直达企业微信')) color = '#E4007F';
      else if (nm.includes('弹窗扫码')) color = '#F59E0B';
      else if (nm.includes('深度阅读')) color = '#10B981';
      else color = '#94A3B8';
      return { name: nm, itemStyle: { color, borderRadius: 4, borderColor: nm === lock ? '#172B2E' : undefined, borderWidth: nm === lock ? 2 : 0 } };
    });

    const fmtBreakdown = (mapObj, total, limit = 8) => {
      if (!mapObj) return '';
      return Object.entries(mapObj)
        .sort((a, b) => b[1] - a[1])
        .slice(0, limit)
        .map(([k, v]) => {
          const pct = total > 0 ? Math.round((v / total) * 100) : 0;
          return `<div style="display:flex;justify-content:space-between;gap:16px"><span>${esc(k.replace(/^[^·]+·/, ''))}</span><b>${fmtNum(v)}人 <span style="color:#839B9E;font-weight:500">(${pct}%)</span></b></div>`;
        }).join('');
    };

    ch.setOption({
      tooltip: {
        trigger: 'item',
        backgroundColor: 'rgba(255,255,255,0.98)',
        borderColor: '#39C5BB',
        borderWidth: 1.2,
        padding: [10, 14],
        textStyle: { color: '#172B2E', fontSize: 12 },
        formatter: (p) => {
          if (p.dataType === 'edge') {
            return `<b>${esc(p.data.source.replace(/^[^·]+·/, ''))}</b> → <b>${esc(p.data.target.replace(/^[^·]+·/, ''))}</b><br/>经过访客：<b style="color:#E4007F">${fmtNum(p.data.value)} 人</b>`;
          }
          const nm = p.name, tot = Number(p.value || 0), clean = nm.replace(/^[^·]+·/, '');
          if (nm.startsWith('结果·')) {
            return `<div style="min-width:210px">
              <div style="font-weight:800;font-size:13px;margin-bottom:6px;color:#E4007F">${esc(clean)} · 共 ${fmtNum(tot)} 人</div>
              <div style="font-size:11px;color:#839B9E;margin-bottom:3px">← 来自前端渠道（精准归因）：</div>
              ${fmtBreakdown(byOutCh[nm], tot, 8)}
              <div style="font-size:11px;color:#839B9E;margin:6px 0 3px">← 经过着陆页：</div>
              ${fmtBreakdown(byOutLp[nm], tot, 4)}
              <div style="font-size:10.5px;color:#159A92;margin-top:6px;border-top:1px dashed #DCEAEA;padding-top:4px">💡 点击此节点可锁定全图只看「${esc(clean)}」完整来源</div>
            </div>`;
          }
          if (nm.startsWith('渠道·')) {
            return `<div style="min-width:210px">
              <div style="font-weight:800;font-size:13px;margin-bottom:6px;color:#0D7A73">${esc(clean)} · 共 ${fmtNum(tot)} 人</div>
              <div style="font-size:11px;color:#839B9E;margin-bottom:3px">→ 最终转化去向：</div>
              ${fmtBreakdown(byChOut[nm], tot, 4)}
              <div style="font-size:11px;color:#839B9E;margin:6px 0 3px">→ 主要落地页：</div>
              ${fmtBreakdown(byChLp[nm], tot, 4)}
              <div style="font-size:10.5px;color:#159A92;margin-top:6px;border-top:1px dashed #DCEAEA;padding-top:4px">💡 点击此节点可锁定全图只看「${esc(clean)}」去向</div>
            </div>`;
          }
          return `<div style="min-width:210px">
            <div style="font-weight:800;font-size:13px;margin-bottom:6px;color:#5B4CE6">${esc(clean)} · 共 ${fmtNum(tot)} 人</div>
            <div style="font-size:11px;color:#839B9E;margin-bottom:3px">← 来自渠道：</div>
            ${fmtBreakdown(byLpCh[nm], tot, 5)}
            <div style="font-size:11px;color:#839B9E;margin:6px 0 3px">→ 最终去向：</div>
            ${fmtBreakdown(byLpOut[nm], tot, 4)}
          </div>`;
        },
      },
      series: [{
        type: 'sankey',
        left: 16, right: 152, top: 12, bottom: 12,
        nodeWidth: 16, nodeGap: 12,
        emphasis: { focus: 'trajectory' },
        data: nodes,
        links,
        lineStyle: { color: 'gradient', curveness: 0.5, opacity: lock ? 0.55 : 0.36 },
        label: { color: '#172B2E', fontWeight: 700, fontSize: 12, formatter: (p) => p.name.replace(/^[^·]+·/, '') },
      }],
    }, true);

    ch.off('click');
    ch.on('click', (p) => {
      if (p.dataType === 'node' && p.name) {
        state.sankeyLockNode = (state.sankeyLockNode === p.name) ? '' : p.name;
        renderExploreSankeyChart();
      }
    });
  }

  function renderHomePagesExplorer() {
    const pages = state.statsData?.landingPages || [];
    renderExplorer('ex-home-pages', {
      id: 'home_pages', rows: pages, defaultSort: 'uv', showTotal: true, totalLabel: '着陆页汇总', pageSize: 8,
      searchPlaceholder: '🔍 搜索着陆页名称或路径...', searchText: (r) => `${r.label} ${r.path}`,
      columns: [
        { key: 'label', label: '页面与路径', render: (r) => `<a href="https://${esc(state.site === 'all' ? 'example.com' : state.site)}${esc(r.path)}" target="_blank" class="lp-a">${esc(r.label || r.path)}</a><span class="lp-p">${esc(r.path)}</span>` },
        { key: 'topChannelLabel', label: '主力渠道', render: (r) => `<span class="pill ${pillCls(r.topChannel, channelToGroup(r.topChannel))}">${esc(r.topChannelLabel)}</span>` },
        { key: 'aiUv', label: 'AI UV', num: true, sortable: true, sum: true },
        { key: 'searchUv', label: '搜索 UV', num: true, sortable: true, sum: true },
        { key: 'uv', label: '着陆 UV', num: true, sortable: true, bar: true, sum: true, showShare: true },
        {
          key: 'leadUv', label: '转化线索', num: true, sortable: true, bar: true, pink: true, sum: true,
          totalRender: (rows, colSum) => {
            const lds = colSum.leadUv || 0, uvs = colSum.uv || 0;
            const cvr = uvs > 0 ? ((lds / uvs) * 100).toFixed(1) : '0.0';
            return `${fmtNum(lds)} <span class="sub">(${cvr}%)</span>`;
          },
        },
      ],
    });
  }

  function renderRealtimeMiniHome() {
    const d = state.rtData; if (!d) return;
    if ($('nav-badge-rt')) $('nav-badge-rt').textContent = fmtNum(d.active30m || 0);
    if ($('home-rt-30m')) $('home-rt-30m').textContent = fmtNum(d.active30m || 0);
    if ($('home-rt-5m')) $('home-rt-5m').textContent = fmtNum(d.active5m || 0);
    const ch = getChart('ec-home-rt-bars');
    if (ch) {
      const pm = d.perMinute || [];
      ch.setOption({
        tooltip: { trigger: 'axis', formatter: (p) => `${p[0].name}：<b>${p[0].value} 人活跃</b>` },
        grid: { left: 20, right: 12, top: 8, bottom: 20 },
        xAxis: { type: 'category', data: pm.map((m) => `${m.minAgo + 1}分前`), axisLine: { lineStyle: { color: '#DCEAEA' } }, axisTick: { show: false }, axisLabel: { interval: 9, color: '#839B9E', fontSize: 10 } },
        yAxis: { type: 'value', show: false, minInterval: 1 },
        series: [{ type: 'bar', data: pm.map((m) => m.users), barMaxWidth: 8, itemStyle: { color: '#39C5BB', borderRadius: [3, 3, 0, 0] } }],
      }, true);
    }
    const gBox = $('home-rt-geos');
    if (gBox) {
      const locs = (d.locations || []).filter((l) => l.label && l.label !== '未知地区').slice(0, 4);
      const mx = Math.max(1, ...(locs.map((x) => x.users || 1)));
      gBox.innerHTML = locs.length
        ? locs.map((l) => `<div class="rt-li"><div class="rt-li-top"><span class="rt-li-n">${esc(l.label)}</span><span class="rt-li-v">${l.users}</span></div><div class="rt-li-bar"><i style="width:${Math.max(10, Math.round((l.users / mx) * 100))}%"></i></div></div>`).join('')
        : '<div class="sub" style="padding:12px 0;text-align:center">等待新访客进入</div>';
    }
  }

  // =========================================================================
  // VIEW 2: REALTIME OVERVIEW (Map + Overseas + 4 Clean Cards + Visitor Table!)
  // =========================================================================
  function fmtAgo(sec) {
    const s = Math.max(1, Number(sec || 1));
    if (s < 60) return s + '秒前';
    return Math.floor(s / 60) + '分前';
  }

  async function renderRealtimeCharts() {
    const d = state.rtData; if (!d) return;
    if ($('rt-30m')) $('rt-30m').textContent = fmtNum(d.active30m || 0);
    if ($('rt-5m')) $('rt-5m').textContent = fmtNum(d.active5m || 0);
    if ($('rt-dual-line')) $('rt-dual-line').innerHTML = `自建探针 <b>${fmtNum(d.cy7Active30m || 0)}</b> 人 · GA4 实时 <b>${fmtNum(d.ga4Active30m || 0)}</b> 人`;
    if ($('rt-status-pill')) {
      const statusTxt = d.ga4Connected
        ? (d.ga4Active30m > 0 ? `自建探针 (${d.cy7Active30m}人) + GA4 (${d.ga4Active30m}人) 双源实时在线` : `自建探针 ${d.cy7Active30m} 人 · GA4 暂无新报`)
        : `自建探针探针在线 (${d.cy7Active30m} 人)`;
      $('rt-status-pill').textContent = `${statusTxt} · 更新于 ${d.updatedAt}`;
    }

    // Top-right Overseas indicator so China Map Pins + Overseas === active30m!
    const ovBox = $('rt-overseas-pill');
    if (ovBox) {
      const ovs = d.overseasLocations || [];
      if (ovs.length) {
        const txt = ovs.map((o) => `${esc(o.label)} <b>${o.users}人</b>`).join(' · ');
        ovBox.innerHTML = `🌏 境外活跃：${txt}`;
        ovBox.hidden = false;
      } else {
        ovBox.hidden = true;
      }
    }

    // Per-minute ECharts histogram
    const mb = getChart('ec-rt-minbars');
    if (mb) {
      const pm = d.perMinute || [];
      mb.setOption({
        tooltip: { trigger: 'axis', formatter: (p) => `${p[0].name}：<b>${p[0].value} 人活跃</b>` },
        grid: { left: 20, right: 12, top: 8, bottom: 20 },
        xAxis: { type: 'category', data: pm.map((m) => `${m.minAgo + 1}分前`), axisLine: { lineStyle: { color: '#DCEAEA' } }, axisTick: { show: false }, axisLabel: { interval: 9, color: '#839B9E', fontSize: 10 } },
        yAxis: { type: 'value', show: false, minInterval: 1 },
        series: [{ type: 'bar', data: pm.map((m) => m.users), barMaxWidth: 9, itemStyle: { color: '#39C5BB', borderRadius: [3, 3, 0, 0] } }],
      }, true);
    }

    // ECharts 5 Real Interactive China Map!
    await ensureChinaMap();
    const mapCh = getChart('ec-rt-map');
    if (mapCh && state.chinaLoaded) {
      const cnLocs = (d.locations || []).filter((l) => l.lon != null && l.lat != null && l.isChina);
      const scatterData = cnLocs.map((l) => ({
        name: l.label.includes('·') ? l.label.split('·')[1] : l.label,
        value: [l.lon, l.lat, l.users],
        fullLabel: l.label, views: l.views, src: l.source,
      }));
      mapCh.setOption({
        tooltip: {
          trigger: 'item', backgroundColor: 'rgba(255,255,255,0.97)', borderColor: '#39C5BB', textStyle: { color: '#172B2E', fontSize: 12 },
          formatter: (p) => p.data && p.data.fullLabel
            ? `<b>${esc(p.data.fullLabel)}</b><br/>活跃用户：<b style="color:#E4007F">${p.data.value[2]} 人</b> · 浏览：${p.data.views}<br/><span style="color:#159A92">口径：${p.data.src === 'dual' ? '双源命中' : p.data.src}</span>`
            : esc(p.name),
        },
        geo: {
          map: 'china', roam: true, zoom: 1.28, center: [108, 34],
          itemStyle: { areaColor: '#FFFFFF', borderColor: '#C2DADA', borderWidth: 1 },
          emphasis: { itemStyle: { areaColor: '#DDF6F4', borderColor: '#39C5BB' }, label: { color: '#0D7A73', fontWeight: 700 } },
        },
        series: [{
          name: '实时活跃访客', type: 'effectScatter', coordinateSystem: 'geo',
          data: scatterData,
          symbolSize: (val) => Math.min(26, 10 + Math.sqrt(val[2] || 1) * 5),
          rippleEffect: { brushType: 'stroke', scale: 3.6, period: 3 },
          itemStyle: { color: (p) => p.data.src === 'dual' ? '#E4007F' : '#39C5BB', shadowBlur: 10, shadowColor: 'rgba(57,197,187,0.5)' },
          label: { show: true, position: 'right', formatter: (p) => `${p.name} · ${p.data.value[2]}`, color: '#172B2E', backgroundColor: 'rgba(255,255,255,0.92)', borderColor: '#C2DADA', borderWidth: 1, borderRadius: 5, padding: [3, 6], fontSize: 11, fontWeight: 700 },
        }],
      }, true);
    }

    // 4 Clean Non-Redundant Cards (Zero duplicated #1 row!)
    const fillClean = (totId, listId, items, valFn, labelFn, subFn, totUnit, pinkFn = null) => {
      const box = $(listId); if (!box) return;
      const list = items || [];
      const sumVal = list.reduce((a, x) => a + Number(valFn(x) || 0), 0);
      if ($(totId)) $(totId).textContent = `${fmtNum(sumVal)} ${totUnit}`;
      if (!list.length) {
        box.innerHTML = '<div class="sub" style="padding:26px 0;text-align:center">近 30 分钟暂无记录</div>';
        return;
      }
      const mx = Math.max(1, ...list.map((x) => Number(valFn(x) || 0)));
      box.innerHTML = list.slice(0, 6).map((it) => {
        const v = Number(valFn(it) || 0);
        const isPink = pinkFn ? pinkFn(it) : false;
        const sub = subFn ? subFn(it) : '';
        return `<div class="rt-li">
          <div class="rt-li-top">
            <span class="rt-li-n" title="${esc(labelFn(it))}">${esc(labelFn(it))}</span>
            <span class="rt-li-v">${fmtNum(v)}${sub ? ` <small class="sub">${esc(sub)}</small>` : ''}</span>
          </div>
          <div class="rt-li-bar${isPink ? ' is-pink' : ''}"><i style="width:${Math.max(6, Math.round((v / mx) * 100))}%"></i></div>
        </div>`;
      }).join('');
    };

    fillClean('rt-c1-tot', 'rt-c1-l', d.bySource, (x) => x.users, (x) => x.label, null, '人');
    fillClean('rt-c2-tot', 'rt-c2-l', d.byPage, (x) => x.views, (x) => x.title, (x) => `${x.users}人`, '浏览');
    fillClean('rt-c3-tot', 'rt-c3-l', d.byEvent, (x) => x.count, (x) => evCn(x.name) ? `${evCn(x.name)} (${x.name})` : x.name, null, '次', (x) => ['generate_lead', 'consult_qr_open', 'qualify_lead', 'close_convert_lead'].includes(x.name));
    fillClean('rt-c4-tot', 'rt-c4-l', d.byUserAttr, (x) => x.users, (x) => x.label, null, '人');

    // Clean Single-Column Deduplicated Active Visitors Table (1 Visitor = 1 Row!)
    const tb = $('rt-visitors-tbody');
    if (tb) {
      const vis = d.activeVisitors || [];
      const burstCnt = vis.filter((v) => v.suspectBurst).length;
      if ($('rt-vis-sub')) {
        $('rt-vis-sub').textContent = burstCnt > 0
          ? `共 ${vis.length} 位近 30 分钟活跃访客（含 ${burstCnt} 条同地短间隔高频刷新，已用琥珀色标注）· 点击任意行查看完整轨迹`
          : `共 ${vis.length} 位近 30 分钟活跃访客，每人合并为一行按最近活跃倒序排列 · 点击任意行查看完整轨迹`;
      }
      if (!vis.length) {
        tb.innerHTML = '<tr><td colspan="6" class="empty-cell">近 30 分钟暂无访客进入</td></tr>';
      } else {
        tb.innerHTML = vis.map((v, i) => {
          const stCls = v.status === 'wecom' ? 'is-conv' : v.status === 'qr' ? 'is-modal' : 'is-live-browsing';
          const trailHtml = (v.trail || [v.currentPage]).map((lbl, ti, arr) => `<span class="trail-s${ti === arr.length - 1 ? ' is-last' : ''}">${esc(lbl)}</span>`).join('');
          return `<tr style="cursor:pointer" data-rtv-idx="${i}">
            <td><strong>${esc(v.lastTime)}</strong><div class="sub">${fmtAgo(v.agoSec)}</div></td>
            <td>
              <strong>${esc(v.region || '未知')}</strong> <code style="margin-left:4px">${esc(v.visitorCode)}</code>
              ${v.suspectBurst ? '<span class="pill is-warn" style="margin-left:4px" title="60秒内同地区同终端多条单页无Cookie请求，疑似百度预览或自动刷新">疑似高频刷新</span>' : ''}
              <div class="sub">${esc(v.osBrowser || (v.device === 'mobile' ? '手机端' : '桌面端'))}</div>
            </td>
            <td><span class="pill ${pillCls(v.channel, v.channelGroup)}">${esc(v.channelLabel)}</span></td>
            <td><div class="trail-b">${trailHtml}</div><div class="sub" style="margin-top:2px">近30分浏览 ${v.pageCount} 页</div></td>
            <td><span class="pill ${stCls}">${esc(v.statusLabel)}</span></td>
            <td class="num"><button type="button" class="btn-outline" style="height:26px;padding:0 10px" data-rtv-btn="${i}">查看轨迹</button></td>
          </tr>`;
        }).join('');
        tb.querySelectorAll('[data-rtv-idx]').forEach((row) => row.addEventListener('click', () => {
          const v = vis[Number(row.dataset.rtvIdx)];
          if (v && v.vid) openVisitorDrawer({ vid: v.vid, sid: v.sid, leadCode: v.visitorCode, site: v.site || state.site, region: v.region, channelLabel: v.channelLabel, path: v.currentPage, timeStr: v.lastTime, osBrowser: v.osBrowser, device: v.device });
        }));
      }
    }
  }

  // =========================================================================
  // VIEW 3: PURE PATH & FUNNEL EXPLORATION (Funnel + Marketing CVR + Sankey!)
  // =========================================================================
  function renderExploreView() {
    const d = state.anData; if (!d) return;
    updateAllKpiHeaders();
    renderMultiMetricTrend('ec-exp-trend');
    const fCh = getChart('ec-exp-funnel');
    if (fCh) {
      const stages = d.funnel || [];
      const maxCnt = Math.max(1, ...(stages.map((s) => Number(s.count || 0))));
      const shortNames = ['全站访客', '课程触达', '深度互动', '触发咨询意向', '直达企微', '销售认领'];
      fCh.setOption({
        tooltip: { trigger: 'item', formatter: (p) => `<b>${esc(p.data.fullName)}</b><br/>人数：<b>${fmtNum(p.data.realCount)} 人</b>（占全站 ${p.data.ofTotal}% · 较上步 ${p.data.stepRate}%）` },
        color: ['#39C5BB', '#26B5AD', '#7C6CF6', '#F59E0B', '#E4007F', '#10B981'],
        series: [{
          type: 'funnel', left: '4%', right: '42%', top: 12, bottom: 12, minSize: '4%', maxSize: '100%', sort: 'none', gap: 5,
          label: { show: true, position: 'right', formatter: (p) => p.data.realCount > 0 ? `${p.name} ${fmtNum(p.data.realCount)} (${p.data.ofTotal}%)` : `${p.name} 0 (待认领)`, color: '#172B2E', fontSize: 11.5, fontWeight: 700 },
          itemStyle: { borderColor: '#FFFFFF', borderWidth: 2, borderRadius: 4 },
          data: stages.map((s, idx) => {
            const cnt = Number(s.count || 0);
            const visualVal = cnt <= 0 ? 4 : Math.max(14, Math.round(Math.pow(cnt / maxCnt, 0.5) * 100));
            return {
              name: shortNames[idx] || s.name.split(' (')[0], fullName: s.name, value: visualVal,
              realCount: cnt, ofTotal: s.ofTotal, stepRate: s.stepRate,
              itemStyle: cnt <= 0 ? { color: '#E2EBEB', borderStyle: 'dashed', borderColor: '#9AB0B2' } : undefined,
            };
          }),
        }],
      }, true);
    }

    const cvrCh = getChart('ec-exp-cvr');
    if (cvrCh) {
      // Exclude internal checkout return ('pay_return') from marketing channel CVR ranking
      const list = [...(d.firstUserAcquisition || [])]
        .filter((c) => c.users >= 3 && c.channel !== 'pay_return' && c.channel !== 'classroom_return')
        .sort((a, b) => a.cvr - b.cvr)
        .slice(-9);
      if (!list.length) {
        cvrCh.setOption({ title: { text: '本周期渠道样本不足 3 人，暂不排行', left: 'center', top: 'middle', textStyle: { color: '#839B9E', fontSize: 13 } }, series: [] }, true);
      } else {
        cvrCh.setOption({
          tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' }, formatter: (p) => { const it = list[p[0].dataIndex]; return `<b>${esc(it.label)}</b><br/>转化率 CVR：<b style="color:#E4007F">${it.cvr}%</b><br/>去重访客 ${it.users} 人 · 线索 ${it.leads} 条 · 互动率 ${it.engagementRate}%`; } },
          grid: { left: 92, right: 54, top: 12, bottom: 24 },
          xAxis: { type: 'value', axisLabel: { formatter: '{value}%', color: '#839B9E' }, splitLine: { lineStyle: { color: '#EDF5F5', type: 'dashed' } } },
          yAxis: { type: 'category', data: list.map((c) => c.label), axisLine: { show: false }, axisTick: { show: false }, axisLabel: { color: '#172B2E', fontWeight: 700 } },
          series: [{
            type: 'bar', barMaxWidth: 20,
            data: list.map((c) => ({ value: c.cvr, itemStyle: { color: c.cvr >= 15 ? '#E4007F' : '#39C5BB', borderRadius: [0, 8, 8, 0] } })),
            label: { show: true, position: 'right', formatter: '{c}%', color: '#172B2E', fontWeight: 700, fontSize: 11.5 },
          }],
        }, true);
      }
    }

    renderLeadsView();
    renderExploreSankeyChart();
  }

  // =========================================================================
  // VIEW 4: ACQUISITION (ECharts Daily Channel Stack + Donut + Unified Explorer)
  // =========================================================================
  function renderAcquisitionView() {
    const d = state.anData; if (!d) return;
    const stCh = getChart('ec-acq-stack');
    if (stCh) {
      const rows = d.channelDailyStack || [];
      stCh.setOption({
        tooltip: { trigger: 'axis', backgroundColor: 'rgba(255,255,255,0.97)', borderColor: '#39C5BB', textStyle: { color: '#172B2E' } },
        legend: { top: 0, right: 8, textStyle: { color: '#526B6E', fontSize: 11.5 } },
        grid: { left: 40, right: 16, top: 34, bottom: 24 },
        xAxis: { type: 'category', boundaryGap: false, data: rows.map((r) => r.label), axisLine: { lineStyle: { color: '#DCEAEA' } }, axisLabel: { color: '#839B9E' } },
        yAxis: { type: 'value', splitLine: { lineStyle: { color: '#EDF5F5', type: 'dashed' } }, axisLabel: { color: '#839B9E' } },
        series: [
          { name: '搜索引擎', type: 'line', stack: 'tot', smooth: 0.3, areaStyle: { opacity: 0.35 }, itemStyle: { color: '#39C5BB' }, data: rows.map((r) => r.search) },
          { name: 'AI 大模型', type: 'line', stack: 'tot', smooth: 0.3, areaStyle: { opacity: 0.4 }, itemStyle: { color: '#7C6CF6' }, data: rows.map((r) => r.ai) },
          { name: '微信与社交', type: 'line', stack: 'tot', smooth: 0.3, areaStyle: { opacity: 0.35 }, itemStyle: { color: '#E4007F' }, data: rows.map((r) => r.social) },
          { name: '品牌直达', type: 'line', stack: 'tot', smooth: 0.3, areaStyle: { opacity: 0.25 }, itemStyle: { color: '#F59E0B' }, data: rows.map((r) => r.direct) },
          { name: '其他来源', type: 'line', stack: 'tot', smooth: 0.3, areaStyle: { opacity: 0.2 }, itemStyle: { color: '#94A3B8' }, data: rows.map((r) => r.other) },
        ],
      }, true);
    }

    const dnCh = getChart('ec-acq-donut');
    if (dnCh) {
      const list = (d.firstUserAcquisition || []).slice(0, 6);
      dnCh.setOption({
        tooltip: { trigger: 'item', formatter: '<b>{b}</b><br/>访客：{c} 人 ({d}%)' },
        legend: { bottom: 0, textStyle: { color: '#526B6E', fontSize: 11 } },
        color: PALETTE,
        series: [{
          type: 'pie', radius: ['46%', '72%'], center: ['50%', '44%'], itemStyle: { borderRadius: 6, borderColor: '#FFFFFF', borderWidth: 2 },
          label: { show: false },
          data: list.map((c) => ({ name: c.label, value: c.users })),
        }],
      }, true);
    }
    renderAcquisitionExplorer();
  }

  function renderAcquisitionExplorer() {
    const d = state.anData; if (!d) return;
    const k = d.snapshotKpis || {};
    const dim = state.acqDim;
    const renderLeadTotal = (denKey, overrideLeads, overrideCvr) => (rows, colSum, ov) => {
      if (ov && overrideLeads != null) return `${fmtNum(overrideLeads)} <span class="sub">(${overrideCvr}%)</span>`;
      const lds = colSum.leads || 0, den = colSum[denKey] || 0;
      const cvr = den > 0 ? ((lds / den) * 100).toFixed(1) : '0.0';
      return `${fmtNum(lds)} <span class="sub">(${cvr}%)</span>`;
    };
    if (dim === 'session') {
      const sessList = d.sessionAcquisition || [];
      const totConvSess = sessList.reduce((a, r) => a + Number(r.leads || 0), 0);
      const sessCvr = k.sessions ? ((totConvSess / k.sessions) * 100).toFixed(1) : '0.0';
      renderExplorer('ex-acq-main', {
        id: 'acq_sess', rows: sessList, defaultSort: 'sessions', showTotal: true, totalLabel: '全站总计', pageSize: 10,
        totalOverride: { users: `${fmtNum(k.activeUsers)} <span class="sub">去重</span>`, engagementRate: `${k.engagementRate}%`, avgDuration: fmtDur(k.avgDuration) },
        searchPlaceholder: '🔍 搜索会话来源渠道...', searchText: (r) => `${r.label} ${r.channel}`,
        columns: [
          { key: 'label', label: '会话渠道', render: (r) => `<span class="pill ${pillCls(r.channel, r.group)}">${esc(r.label)}</span>` },
          { key: 'users', label: '活跃用户', num: true, sortable: true, bar: true, sum: true, showShare: true, shareDenom: k.activeUsers },
          { key: 'sessions', label: '会话数', num: true, sortable: true, bar: true, sum: true, showShare: true },
          { key: 'engagementRate', label: '互动率', num: true, sortable: true, weightKey: 'sessions', suffix: '%', format: (v) => v + '%' },
          { key: 'avgDuration', label: '平均停留', num: true, sortable: true, weightKey: 'sessions', format: (v) => fmtDur(Math.round(v)) },
          {
            key: 'leads', label: '转化会话 (CVR)', num: true, sortable: true, bar: true, pink: true, sum: true,
            render: (r, mx) => `<div class="cell-m"><b>${fmtNum(r.leads)}<small>(${r.cvr}%)</small></b><div class="cell-b is-pink"><i style="width:${Math.max(r.leads ? 6 : 0, Math.round((r.leads / (mx.leads || 1)) * 100))}%"></i></div></div>`,
            totalRender: renderLeadTotal('sessions', totConvSess, sessCvr),
          },
        ],
      });
    } else if (dim === 'first_user') {
      renderExplorer('ex-acq-main', {
        id: 'acq_first', rows: d.firstUserAcquisition || [], defaultSort: 'users', showTotal: true, totalLabel: '全站去重总计', pageSize: 10,
        totalOverride: { users: `${fmtNum(k.activeUsers)} <span class="sub">100%</span>`, newUsers: fmtNum(k.newUsers), engagementRate: `${k.engagementRate}%` },
        searchPlaceholder: '🔍 搜索首次获客渠道...', searchText: (r) => `${r.label} ${r.channel}`,
        columns: [
          { key: 'label', label: '首次获客渠道', render: (r) => `<span class="pill ${pillCls(r.channel, r.group)}">${esc(r.label)}</span>` },
          { key: 'users', label: '去重用户', num: true, sortable: true, bar: true, sum: true, showShare: true },
          { key: 'newUsers', label: '新用户', num: true, sortable: true, sum: true },
          { key: 'engagementRate', label: '互动率', num: true, sortable: true, weightKey: 'users', suffix: '%', format: (v) => v + '%' },
          {
            key: 'leads', label: '去重线索 (CVR)', num: true, sortable: true, bar: true, pink: true, sum: true,
            render: (r, mx) => `<div class="cell-m"><b>${fmtNum(r.leads)}<small>(${r.cvr}%)</small></b><div class="cell-b is-pink"><i style="width:${Math.max(r.leads ? 6 : 0, Math.round((r.leads / (mx.leads || 1)) * 100))}%"></i></div></div>`,
            totalRender: renderLeadTotal('users', k.keyEvents, k.cvr),
          },
        ],
      });
    } else if (dim === 'gsc_nb' || dim === 'gsc_all') {
      const allQ = state.kwData?.gscQueries || [];
      const rows = dim === 'gsc_nb' ? allQ.filter((x) => !x.isBrand) : allQ;
      renderExplorer('ex-acq-main', {
        id: 'acq_' + dim, rows, defaultSort: 'clicks', showTotal: true, totalLabel: '词库汇总', pageSize: 10,
        searchPlaceholder: '🔍 搜索谷歌 28 天关键词...', searchText: (r) => `${r.query} ${r.pageLabel}`, emptyText: '正在加载 GSC 词库...',
        columns: [
          { key: 'query', label: '谷歌真实搜索词', render: (r) => `<strong>${esc(r.query)}</strong> <span class="pill ${r.isBrand ? 'is-doubao' : 'is-search'}">${r.isBrand ? '品牌词' : '拉新词'}</span>` },
          { key: 'clicks', label: '点击', num: true, sortable: true, bar: true, sum: true },
          { key: 'impressions', label: '展现', num: true, sortable: true, bar: true, sum: true },
          {
            key: 'ctr', label: 'CTR', num: true, sortable: true, format: (v) => v + '%',
            totalRender: (_, colSum) => colSum.impressions > 0 ? ((colSum.clicks / colSum.impressions) * 100).toFixed(1) + '%' : '0%',
          },
          { key: 'position', label: '平均排名', num: true, sortable: true, weightKey: 'impressions', render: (r) => `<b>#${r.position}</b>`, format: (v) => '#' + v },
          { key: 'pageLabel', label: '命中落地页', render: (r) => `<span class="sub">${esc(r.pageLabel)}</span>` },
        ],
      });
    } else if (dim === 'baidu_rt') {
      renderExplorer('ex-acq-main', {
        id: 'acq_bdrt', rows: state.kwData?.realtimeKeywords || [], defaultSort: 'count', showTotal: true, totalLabel: '实时词汇总', pageSize: 10,
        searchPlaceholder: '🔍 搜索百度实时词...', searchText: (r) => `${r.keyword} ${r.prevKeyword || ''}`, emptyText: '暂未捕获明文搜索词',
        columns: [
          { key: 'keyword', label: '百度实时词', render: (r) => `<strong>${esc(r.keyword)}</strong>` },
          { key: 'prevKeyword', label: '竞品前置词 (oq)', render: (r) => r.prevKeyword ? `<span class="pill is-social">${esc(r.prevKeyword)}</span>` : '—' },
          { key: 'count', label: '次数', num: true, sortable: true, bar: true, sum: true },
          { key: 'uv', label: 'UV', num: true, sortable: true, sum: true },
        ],
      });
    } else {
      renderExplorer('ex-acq-main', {
        id: 'acq_ga4ch', rows: d.ga4?.channels || [], defaultSort: 'users', showTotal: true, totalLabel: 'GA4 汇总', pageSize: 10,
        searchPlaceholder: '🔍 搜索 GA4 渠道...', searchText: (r) => `${r.group} ${r.sourceMedium}`,
        emptyText: 'GA4 官方标准渠道首次 24h 聚合中（切换到「会话流量获取」可立即看全量数据）',
        columns: [
          { key: 'group', label: 'GA4 渠道 / 来源媒介', render: (r) => `<strong>${esc(r.group)}</strong><span class="lp-p">${esc(r.sourceMedium)}</span>` },
          { key: 'users', label: '活跃用户', num: true, sortable: true, bar: true, sum: true },
          { key: 'sessions', label: '会话', num: true, sortable: true, sum: true },
          { key: 'engagementRate', label: '互动率', num: true, sortable: true, weightKey: 'sessions', suffix: '%', format: (v) => v + '%' },
          { key: 'avgDuration', label: '平均停留', num: true, sortable: true, weightKey: 'sessions', format: (v) => fmtDur(Math.round(v)) },
        ],
      });
    }
  }

  // =========================================================================
  // VIEW 5: RETENTION & ENGAGEMENT (ECharts Retention Curve + Rose + Cohort)
  // =========================================================================
  function renderRetentionView() {
    const d = state.anData; if (!d) return;
    const st = d.stickiness || {}, nvr = d.newVsReturning || [], ns = nvr[0] || {}, os = nvr[1] || {};
    if ($('ret-dw')) $('ret-dw').textContent = st.dauWau + '%';
    if ($('ret-dau')) $('ret-dau').textContent = fmtNum(st.dau);
    if ($('ret-wau')) $('ret-wau').textContent = fmtNum(st.wau);
    if ($('ret-wm')) $('ret-wm').textContent = st.wauMau + '%';
    if ($('ret-mau')) $('ret-mau').textContent = fmtNum(st.mau);
    if ($('ret-ncvr')) $('ret-ncvr').textContent = (ns.cvr || 0) + '%';
    if ($('ret-nuv')) $('ret-nuv').textContent = fmtNum(ns.users);
    if ($('ret-neng')) $('ret-neng').textContent = (ns.engagementRate || 0) + '%';
    if ($('ret-ocvr')) $('ret-ocvr').textContent = (os.cvr || 0) + '%';
    if ($('ret-ouv')) $('ret-ouv').textContent = fmtNum(os.users);
    if ($('ret-oeng')) $('ret-oeng').textContent = (os.engagementRate || 0) + '%';

    // Retention Curve ECharts (True User-Weighted Retention!)
    const rc = getChart('ec-ret-curve');
    if (rc) {
      const cohorts = d.cohorts || [], avgs = [];
      for (let i = 0; i < 7; i++) {
        let retSum = 0, baseSum = 0;
        cohorts.forEach((c) => {
          const cell = c.cells[i];
          if (cell !== null && c.newUsers > 0) {
            retSum += Number(cell.n ?? cell.count ?? 0);
            baseSum += Number(c.newUsers || 0);
          }
        });
        avgs.push(baseSum > 0 ? Number(((retSum / baseSum) * 100).toFixed(1)) : 0);
      }
      rc.setOption({
        tooltip: { trigger: 'axis', formatter: (p) => `第 ${p[0].dataIndex} 天平均留存：<b>${p[0].value}%</b>` },
        grid: { left: 42, right: 20, top: 20, bottom: 26 },
        xAxis: { type: 'category', data: ['D0', 'D1', 'D2', 'D3', 'D4', 'D5', 'D6'], axisLine: { lineStyle: { color: '#DCEAEA' } }, axisLabel: { color: '#526B6E', fontWeight: 700 } },
        yAxis: { type: 'value', max: 100, axisLabel: { formatter: '{value}%', color: '#839B9E' }, splitLine: { lineStyle: { color: '#EDF5F5', type: 'dashed' } } },
        series: [{
          type: 'line', smooth: 0.35, data: avgs, symbolSize: 8,
          lineStyle: { width: 3, color: '#39C5BB' }, itemStyle: { color: '#39C5BB', borderColor: '#FFFFFF', borderWidth: 2 },
          label: { show: true, position: 'top', formatter: '{c}%', color: '#0D7A73', fontWeight: 700, fontSize: 11 },
          areaStyle: { color: new window.echarts.graphic.LinearGradient(0, 0, 0, 1, [{ offset: 0, color: 'rgba(57,197,187,0.28)' }, { offset: 1, color: 'rgba(57,197,187,0.02)' }]) },
        }],
      }, true);
    }

    // Session Depth & Stay Rose Chart
    const rose = getChart('ec-ret-rose');
    if (rose) {
      rose.setOption({
        tooltip: { trigger: 'item', formatter: '<b>{b}</b><br/>会话数：{c} ({d}%)' },
        legend: { bottom: 0, textStyle: { color: '#526B6E', fontSize: 11 } },
        color: PALETTE,
        series: [{
          type: 'pie', radius: [22, 86], center: ['50%', '43%'], roseType: 'area',
          itemStyle: { borderRadius: 6, borderColor: '#FFFFFF', borderWidth: 2 },
          label: { color: '#172B2E', fontSize: 11, fontWeight: 600 },
          data: (d.stayBuckets || []).map((b) => ({ name: b.label, value: b.count })),
        }],
      }, true);
    }

    // Cohort Matrix
    const cohTb = $('ret-cohort-tbody');
    if (cohTb) {
      cohTb.innerHTML = (d.cohorts || []).map((row) => {
        const tds = row.cells.map((c, ci) => {
          if (c === null) return '<td class="cc is-empty">—</td>';
          if (ci === 0) return '<td class="cc" style="background:#39C5BB;color:#FFFFFF">100%</td>';
          const a = c.pct > 0 ? Math.min(0.9, 0.16 + (c.pct / 25) * 0.72) : 0;
          return `<td class="cc" style="background:${c.pct > 0 ? `rgba(57,197,187,${a.toFixed(2)})` : '#F7FAFA'};color:${a > 0.5 ? '#FFFFFF' : (c.pct > 0 ? '#0D7A73' : '#9AB0B2')}">${c.pct > 0 ? c.pct + '%' : '0%'}</td>`;
        }).join('');
        return `<tr><td><strong>${esc(row.day)}</strong></td><td class="num"><b>${fmtNum(row.newUsers)}</b></td>${tds}</tr>`;
      }).join('');
    }

    const kRet = d.snapshotKpis || {};
    renderExplorer('ex-ret-events', {
      id: 'ret_ev', rows: d.eventsExplorer || [], defaultSort: 'count', showTotal: true, totalLabel: '全站事件汇总', pageSize: 7,
      totalOverride: {
        users: `${fmtNum(kRet.activeUsers)} <span class="sub">去重</span>`,
      },
      searchPlaceholder: '🔍 搜索事件名称...', searchText: (r) => `${r.name} ${evCn(r.name)}`,
      columns: [
        { key: 'name', label: '事件名', render: (r) => `<span class="ev-pill ${evCls(r.name)}">${esc(r.name)}</span> <span class="sub">${esc(evCn(r.name))}</span>` },
        { key: 'count', label: '事件数', num: true, sortable: true, bar: true, sum: true, showShare: true },
        { key: 'users', label: '触发用户', num: true, sortable: true, totalRender: (_, __, ov) => (ov && ov.users) ? ov.users : '<span class="sub">跨事件不累加</span>' },
        { key: 'perUser', label: '人均', num: true, sortable: true, totalRender: (_, colSum) => kRet.activeUsers > 0 ? (colSum.count / kRet.activeUsers).toFixed(1) : '0' },
      ],
    });
  }

  // =========================================================================
  // VIEW 6: AUDIENCE (ECharts 7x24 Heatmap + ECharts China Map + Tech Bar+Line!)
  // =========================================================================
  async function renderAudienceView() {
    const d = state.anData; if (!d) return;
    renderAudienceHeatmap();

    // ECharts China Province Choropleth Map
    await ensureChinaMap();
    const mapCh = getChart('ec-aud-map');
    if (mapCh && state.chinaLoaded) {
      const provs = d.demographics?.provinces || [];
      const mx = Math.max(1, ...(provs.map((p) => p.users)));
      mapCh.setOption({
        tooltip: {
          trigger: 'item', backgroundColor: 'rgba(255,255,255,0.98)', borderColor: '#39C5BB', textStyle: { color: '#172B2E', fontSize: 12 },
          formatter: (p) => p.data && p.data.info
            ? `<b>${esc(p.name)}</b><br/>访客：<b>${fmtNum(p.data.value)} 人</b> (${p.data.info.share}%)<br/>互动率：${p.data.info.engagementRate}% · 线索：<b style="color:#E4007F">${p.data.info.leads} (CVR ${p.data.info.cvr}%)</b>`
            : `<b>${esc(p.name)}</b><br/>暂无访客`,
        },
        visualMap: { min: 0, max: mx, left: 10, bottom: 10, text: ['高', '低'], calculable: false, inRange: { color: ['#F2F9F9', '#A8EAE4', '#39C5BB', '#0D7A73'] }, textStyle: { color: '#526B6E', fontSize: 11 } },
        series: [{
          name: '省份访客', type: 'map', map: 'china', roam: true, zoom: 1.2,
          itemStyle: { borderColor: '#C2DADA', areaColor: '#F5FAFA' },
          emphasis: { itemStyle: { areaColor: '#FFE4F1', borderColor: '#E4007F' }, label: { color: '#172B2E', fontWeight: 700 } },
          data: provs.map((p) => ({ name: p.label, value: p.users, info: p })),
        }],
      }, true);
    }

    // ECharts OS Dual-Axis (Pure OS only — NO double-counting Devices + OS together!)
    const devs = d.tech?.devices || [];
    if ($('aud-dev-summary')) {
      $('aud-dev-summary').textContent = devs.length
        ? '终端占比：' + devs.map((x) => `${x.label.split(' ')[0]} ${fmtNum(x.users)}人 (${x.share}% · CVR ${x.cvr}%)`).join('  ｜  ')
        : '终端占比计算中...';
    }
    const techCh = getChart('ec-aud-tech');
    if (techCh) {
      const list = (d.tech?.os || []).slice(0, 7);
      techCh.setOption({
        tooltip: { trigger: 'axis', backgroundColor: 'rgba(255,255,255,0.97)', borderColor: '#39C5BB', textStyle: { color: '#172B2E' } },
        legend: { bottom: 2, left: 'center', textStyle: { color: '#526B6E', fontSize: 11.5 } },
        grid: { left: 42, right: 48, top: 32, bottom: 60 },
        xAxis: { type: 'category', data: list.map((x) => x.label), axisLabel: { color: '#526B6E', fontSize: 11, rotate: 16 }, axisLine: { lineStyle: { color: '#DCEAEA' } } },
        yAxis: [
          { type: 'value', name: '访客 UV', nameTextStyle: { color: '#839B9E' }, splitLine: { lineStyle: { color: '#EDF5F5', type: 'dashed' } }, axisLabel: { color: '#839B9E' } },
          { type: 'value', name: 'CVR %', nameTextStyle: { color: '#E4007F' }, splitLine: { show: false }, axisLabel: { formatter: '{value}%', color: '#E4007F' } },
        ],
        series: [
          { name: '访客 UV', type: 'bar', barMaxWidth: 28, data: list.map((x) => x.users), itemStyle: { color: '#39C5BB', borderRadius: [6, 6, 0, 0] } },
          { name: '转化率 CVR', type: 'line', yAxisIndex: 1, smooth: 0.3, symbolSize: 8, data: list.map((x) => x.cvr), lineStyle: { width: 2.6, color: '#E4007F' }, itemStyle: { color: '#E4007F' } },
        ],
      }, true);
    }
    renderAudienceExplorer();
  }

  function renderAudienceHeatmap() {
    const hm = state.anData?.heatmap, ch = getChart('ec-aud-heatmap');
    if (!hm || !ch) return;
    if ($('hm-peak-txt')) $('hm-peak-txt').textContent = (state.hmMode === 'leads' ? hm.leadPeakLabel : hm.peakLabel) || '累计中';
    const grid = state.hmMode === 'leads' ? hm.leadGrid : hm.pvGrid;
    const pts = [];
    let mx = 1;
    for (let d = 0; d < 7; d++) {
      for (let h = 0; h < 24; h++) {
        const v = grid[d][h] || 0;
        if (v > mx) mx = v;
        pts.push([h, 6 - d, v]);
      }
    }
    const yLabels = [...hm.dowLabels].reverse();
    const xLabels = Array.from({ length: 24 }, (_, i) => String(i).padStart(2, '0') + '点');
    const colors = state.hmMode === 'leads'
      ? ['#F8FBFB', '#FBCFE8', '#F472B6', '#E4007F', '#9D174D']
      : ['#F4FAFA', '#BCEEE9', '#39C5BB', '#159A92', '#0D5E59'];
    ch.setOption({
      tooltip: { position: 'top', formatter: (p) => `<b>${yLabels[p.data[1]]} ${xLabels[p.data[0]]}</b><br/>${state.hmMode === 'leads' ? '咨询转化' : '浏览量 PV'}：<b>${p.data[2]}</b>` },
      grid: { left: 46, right: 16, top: 10, bottom: 28 },
      xAxis: { type: 'category', data: xLabels, splitArea: { show: false }, axisLine: { show: false }, axisTick: { show: false }, axisLabel: { color: '#839B9E', fontSize: 10.5 } },
      yAxis: { type: 'category', data: yLabels, axisLine: { show: false }, axisTick: { show: false }, axisLabel: { color: '#526B6E', fontWeight: 700, fontSize: 11.5 } },
      visualMap: { min: 0, max: mx, show: false, inRange: { color: colors } },
      series: [{
        type: 'heatmap', data: pts,
        itemStyle: { borderRadius: 5, borderColor: '#FFFFFF', borderWidth: 2 },
        label: { show: true, formatter: (p) => (p.data[2] > 0 ? p.data[2] : ''), fontSize: 10, color: '#172B2E', fontWeight: 700 },
      }],
    }, true);
  }

  function renderAudienceExplorer() {
    const d = state.anData; if (!d) return;
    const k = d.snapshotKpis || {};
    const dim = state.audDim;
    const stdCols = (lbl) => [
      { key: 'label', label: lbl, render: (r) => `<strong>${esc(r.label)}</strong>` },
      { key: 'users', label: '去重访客 UV', num: true, sortable: true, bar: true, sum: true, showShare: true },
      { key: 'engagementRate', label: '互动率', num: true, sortable: true, weightKey: 'users', suffix: '%', format: (v) => v + '%' },
      {
        key: 'leads', label: '线索 (CVR)', num: true, sortable: true, bar: true, pink: true, sum: true,
        render: (r, mx) => `<div class="cell-m"><b>${fmtNum(r.leads)}<small>(${r.cvr}%)</small></b><div class="cell-b is-pink"><i style="width:${Math.max(r.leads ? 6 : 0, Math.round((r.leads / (mx.leads || 1)) * 100))}%"></i></div></div>`,
        totalRender: (_, colSum, ov) => {
          if (ov && ov.leads) return ov.leads;
          const lds = colSum.leads || 0, uvs = colSum.users || 0;
          const cvr = uvs > 0 ? ((lds / uvs) * 100).toFixed(1) : '0.0';
          return `${fmtNum(lds)} <span class="sub">(${cvr}%)</span>`;
        },
      },
    ];
    const audOv = { leads: `${fmtNum(k.keyEvents)} <span class="sub">(${k.cvr}%)</span>` };
    if (dim === 'cities') renderExplorer('ex-aud-main', { id: 'aud_c', rows: d.demographics?.cities || [], defaultSort: 'users', showTotal: true, totalLabel: '全站地区总计', totalOverride: audOv, pageSize: 10, searchPlaceholder: '🔍 搜索城市...', searchText: (r) => r.label, columns: stdCols('城市 / 地区') });
    else if (dim === 'os') renderExplorer('ex-aud-main', { id: 'aud_os', rows: d.tech?.os || [], defaultSort: 'users', showTotal: true, totalLabel: '全站系统总计', totalOverride: audOv, pageSize: 10, searchPlaceholder: '🔍 搜索操作系统...', searchText: (r) => r.label, columns: stdCols('操作系统') });
    else if (dim === 'browser') renderExplorer('ex-aud-main', { id: 'aud_br', rows: d.tech?.browsers || [], defaultSort: 'users', showTotal: true, totalLabel: '全站浏览器总计', totalOverride: audOv, pageSize: 10, searchPlaceholder: '🔍 搜索浏览器...', searchText: (r) => r.label, columns: stdCols('浏览器 / 内置环境') });
    else renderExplorer('ex-aud-main', { id: 'aud_res', rows: d.tech?.ga4Resolutions || [], defaultSort: 'users', showTotal: true, totalLabel: 'GA4 分辨率汇总', pageSize: 10, searchPlaceholder: '🔍 搜索分辨率...', searchText: (r) => r.resolution, emptyText: 'GA4 屏幕分辨率聚合中', columns: [{ key: 'resolution', label: '分辨率', render: (r) => `<code>${esc(r.resolution)}</code>` }, { key: 'users', label: '用户', num: true, sortable: true, bar: true, sum: true }, { key: 'sessions', label: '会话', num: true, sortable: true, sum: true }] });
  }

  // =========================================================================
  // VIEW 4: INDEPENDENT SALES LEAD CRM & FULL VISITOR EXPLORER
  // =========================================================================
  function getCrmRows() {
    const d = state.statsData; if (!d) return [];
    if (state.crmMode === 'leads') {
      const base = state.wecomOnly ? (d.wecomEvents || []) : (d.convEvents || []);
      const q = (state.leadSearch || '').trim().toLowerCase();
      return base.filter((e) => {
        if (state.statusFilter === 'valid' && e.markStatus === 'test') return false;
        if (state.statusFilter !== 'valid' && e.markStatus !== state.statusFilter) return false;
        if (q) {
          const hay = [e.leadCode, e.region, e.channelLabel, e.intentLabel, e.path, e.searchKeyword, ...(e.trail || [])].join(' ').toLowerCase();
          if (!hay.includes(q)) return false;
        }
        return true;
      });
    }
    // Mode B: Full Visitors (ALL deduplicated visitors in selected date range — ZERO 150 truncation!)
    const base = d.recentEvents || [];
    const q = (state.visSearch || '').trim().toLowerCase();
    return base.filter((e) => {
      if (state.excludeTest && e.markStatus === 'test') return false;
      if (state.visFilter === 'ai' && e.group !== 'ai') return false;
      if (state.visFilter === 'search' && e.group !== 'search') return false;
      if (state.visFilter === 'social' && e.group !== 'social') return false;
      if (state.visFilter === 'converted' && !e.isLead) return false;
      if (state.visFilter === 'classroom' && e.channel !== 'classroom_return') return false;
      if (q) {
        const vCode = e.isLead ? e.leadCode : `V-${(e.vid || '').slice(-4).toUpperCase()}`;
        const hay = [vCode, e.leadCode, e.region, e.channelLabel, e.path, e.searchKeyword, ...(e.trail || [])].join(' ').toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }

  function renderLeadsView() {
    const isLeads = state.crmMode === 'leads';
    if ($('crm-bar-leads')) $('crm-bar-leads').hidden = !isLeads;
    if ($('crm-bar-visitors')) $('crm-bar-visitors').hidden = isLeads;
    if ($('crm-view-title')) $('crm-view-title').textContent = isLeads ? '高意向销售线索对账（认领 / 成交自动回传 GA4）' : '全量去重访客轨迹明细（与顶部所选周期 100% 一致）';
    if ($('crm-view-sub')) $('crm-view-sub').textContent = isLeads ? '仅展示已触发咨询弹窗或直达企微的真实线索，支持销售认领与复制对账卡片' : '展示所选周期内全部去重访客（无截断）；纯浏览访客仅提供轨迹查看与测试标记，不混淆为销售线索';
    if ($('crm-thead')) {
      $('crm-thead').innerHTML = isLeads
        ? '<tr><th>线索号 / 时间</th><th>归属地 / 终端</th><th>引流渠道</th><th>转化动作与意向</th><th>浏览路径</th><th class="num">跟单操作</th></tr>'
        : '<tr><th>访客号 / 时间</th><th>归属地 / 终端</th><th>引流渠道</th><th>浏览深度与状态</th><th>浏览路径</th><th class="num">操作</th></tr>';
    }

    const tb = $('stream-tbody'); if (!tb) return;
    const list = getCrmRows(), ps = 15, tp = Math.max(1, Math.ceil(list.length / ps));
    if (state.streamPage > tp) state.streamPage = tp;
    if (state.streamPage < 1) state.streamPage = 1;
    const st = (state.streamPage - 1) * ps, sub = list.slice(st, st + ps);
    const infoTxt = list.length ? `${st + 1}-${Math.min(st + ps, list.length)} / ${fmtNum(list.length)}` : '0';

    if (isLeads) {
      if ($('stream-page-info')) $('stream-page-info').textContent = infoTxt;
      if ($('stream-prev')) $('stream-prev').disabled = state.streamPage <= 1;
      if ($('stream-next')) $('stream-next').disabled = state.streamPage >= tp;
    } else {
      if ($('vis-page-info')) $('vis-page-info').textContent = infoTxt;
      if ($('vis-prev')) $('vis-prev').disabled = state.streamPage <= 1;
      if ($('vis-next')) $('vis-next').disabled = state.streamPage >= tp;
    }

    if (!sub.length) {
      tb.innerHTML = '<tr><td colspan="6" class="empty-cell">当前筛选条件下暂无记录</td></tr>';
      return;
    }

    tb.innerHTML = sub.map((e, i) => {
      const idx = st + i;
      const steps = (e.trailSteps && e.trailSteps.length)
        ? e.trailSteps.slice(-4)
        : ((e.trail && e.trail.length) ? e.trail.slice(-4).map((t) => ({ label: t })) : [{ label: e.intentLabel || e.path }]);
      const trailHtml = steps.map((x, xi) => `<span class="trail-s${xi === steps.length - 1 ? ' is-last' : ''}">${esc(x.label)}</span>`).join('');
      if (isLeads) {
        return `<tr style="cursor:pointer" data-ridx="${idx}">
          <td><strong>${esc(e.leadCode)}</strong> <span class="sub">${esc(e.timeStr)}</span></td>
          <td><strong>${esc(e.region || '未知')}</strong><div class="sub">${esc(e.osBrowser || e.device)}</div></td>
          <td><span class="pill ${pillCls(e.channel, e.group)}">${esc(e.channelLabel)}</span></td>
          <td><span class="pill ${e.event === 'wecom_click' ? 'is-conv' : 'is-modal'}">${esc(actLbl(e))}</span><div class="sub">${esc((e.intentLabel || '').slice(0, 26))}</div></td>
          <td><div class="trail-b">${trailHtml}</div></td>
          <td class="num">
            <button type="button" class="btn-outline" style="height:26px;padding:0 8px" data-act="detail" data-idx="${idx}">轨迹</button>
            <button type="button" class="btn-miku-sm" style="height:26px;padding:0 8px" data-act="copy" data-idx="${idx}">复制</button>
            ${e.markStatus !== 'confirmed' && e.markStatus !== 'converted' ? `<button type="button" class="btn-pink-sm" style="height:26px;padding:0 8px" data-act="mark-confirmed" data-idx="${idx}">认领</button>` : `<span class="pill is-search">${e.markStatus === 'converted' ? '已成交' : '已认领'}</span>`}
          </td>
        </tr>`;
      }
      // Mode B: Full Visitor Row (honest V-xxxx for pure browsers, NEVER fake Claim button!)
      const isLd = Boolean(e.isLead || e.event === 'wecom_click' || e.event === 'float_open');
      const vCode = isLd ? e.leadCode : `V-${(e.vid || '').slice(-4).toUpperCase()}`;
      const statusCell = isLd
        ? `<span class="pill ${e.event === 'wecom_click' ? 'is-conv' : 'is-modal'}">${esc(actLbl(e))}</span><div class="sub">${e.pageCount || 1}页 · ${fmtDur(e.durationSec)}</div>`
        : `<span class="pill">纯浏览 · ${e.pageCount || 1}页</span><div class="sub">停留 ${fmtDur(e.durationSec)}</div>`;
      const actBtns = isLd
        ? `<button type="button" class="btn-outline" style="height:26px;padding:0 8px" data-act="detail" data-idx="${idx}">轨迹</button>
           <button type="button" class="btn-miku-sm" style="height:26px;padding:0 8px" data-act="copy" data-idx="${idx}">复制</button>
           ${e.markStatus !== 'confirmed' && e.markStatus !== 'converted' ? `<button type="button" class="btn-pink-sm" style="height:26px;padding:0 8px" data-act="mark-confirmed" data-idx="${idx}">认领</button>` : ''}`
        : `<button type="button" class="btn-outline" style="height:26px;padding:0 8px" data-act="detail" data-idx="${idx}">轨迹</button>
           <button type="button" class="btn-outline" style="height:26px;padding:0 8px" data-act="mark-test" data-idx="${idx}" title="标记为内部测试流量并排除统计">标测试</button>`;
      return `<tr style="cursor:pointer" data-ridx="${idx}">
        <td><strong>${esc(vCode)}</strong> <span class="sub">${esc(e.timeStr)}</span></td>
        <td><strong>${esc(e.region || '未知')}</strong><div class="sub">${esc(e.osBrowser || e.device)}</div></td>
        <td><span class="pill ${pillCls(e.channel, e.group)}">${esc(e.channelLabel)}</span></td>
        <td>${statusCell}</td>
        <td><div class="trail-b">${trailHtml}</div></td>
        <td class="num">${actBtns}</td>
      </tr>`;
    }).join('');
  }

  function renderSettingsMp() {
    const ga4 = state.anData?.ga4; if (!ga4) return;
    if ($('nav-badge-ga4')) $('nav-badge-ga4').textContent = ga4.ga4Connected ? '已连' : 'MP';
    if ($('set-mp-meta')) $('set-mp-meta').textContent = `Property ${ga4.propertyId} · 今日 MP 补发成功 ${fmtNum(ga4.mp?.todayOk || 0)} 条 · 周期 ${fmtNum(ga4.mp?.rangeOk || 0)} 条`;
    if ($('btn-ga4-mp-toggle')) $('btn-ga4-mp-toggle').textContent = ga4.mpEnabled ? 'MP 实时补发：已开启' : 'MP 实时补发：已暂停';
    const box = $('set-mp-logs');
    if (box) {
      const logs = (ga4.mp?.recentLogs || []).slice(0, 8);
      box.innerHTML = logs.map((l) => `<div class="mp-log-item"><span><code>${esc(l.time)}</code> <span class="ev-pill ${evCls(l.eventName)}">${esc(l.eventName)}</span> ${esc(l.region || '')}</span><b style="color:${l.ok ? '#10B981' : '#E4007F'}">HTTP ${l.status || 204}</b></div>`).join('');
    }
  }

  // =========================================================================
  // VIEW 7: SPIDER & CRAWLER MONITOR (Isolated Bot Reading Tables & Charts)
  // =========================================================================
  function spCatPillCls(cat) {
    if (cat === 'search') return 'is-search';
    if (cat === 'ai') return 'is-ai';
    if (cat === 'headless') return 'is-headless';
    return '';
  }

  function renderSpidersSummaryExplorer() {
    const d = state.spData; if (!d) return;
    if (state.spDim === 'spider') {
      renderExplorer('ex-sp-summary', {
        id: 'sp_by_spider',
        rows: d.bySpider || [],
        defaultSort: 'hits',
        pageSize: 15,
        searchPlaceholder: '搜索蜘蛛名称、分类或高频抓取页面...',
        searchText: (r) => `${r.name} ${r.categoryLabel} ${r.topPage}`,
        showTotal: true,
        totalLabel: '全部已识别蜘蛛汇总',
        columns: [
          { key: 'name', label: '蜘蛛身份', render: (r) => `<strong>${esc(r.name)}</strong>` },
          { key: 'categoryLabel', label: '蜘蛛分类', render: (r) => `<span class="pill ${spCatPillCls(r.category)}">${esc(r.categoryLabel)}</span>` },
          { key: 'hits', label: '读取次数', num: true, bar: true, render: (r) => `<b>${fmtNum(r.hits)}</b>` },
          { key: 'share', label: '占比', num: true, totalRender: () => '100%', render: (r) => `${r.share}%` },
          { key: 'uniquePages', label: '覆盖独立页数', num: true, totalRender: () => fmtNum(d.summary?.uniquePages || 0), render: (r) => `${fmtNum(r.uniquePages)} 页` },
          { key: 'topPage', label: '最常读取页面', render: (r) => `<span class="sub">${esc(r.topPage)}</span>` },
          { key: 'lastSeen', label: '最近抓取时间', num: true, totalRender: () => '—', render: (r) => `<span class="sub">${esc(r.lastSeen)}</span>` },
        ],
      });
    } else {
      renderExplorer('ex-sp-summary', {
        id: 'sp_by_page',
        rows: d.byPage || [],
        defaultSort: 'hits',
        pageSize: 15,
        searchPlaceholder: '搜索被抓取页面标题、路径或蜘蛛名...',
        searchText: (r) => `${r.label} ${r.path} ${r.spidersText}`,
        showTotal: true,
        totalLabel: '抓取页面汇总',
        columns: [
          { key: 'label', label: '被读取页面', render: (r) => `<strong>${esc(r.label)}</strong><span class="sp-path-sub">${esc(r.path)}</span>` },
          { key: 'hits', label: '被读次数', num: true, bar: true, render: (r) => `<b>${fmtNum(r.hits)}</b>` },
          { key: 'spiderCount', label: '覆盖蜘蛛种数', num: true, totalRender: () => `${d.summary?.spiderTypes || 0} 类`, render: (r) => `${r.spiderCount} 类` },
          { key: 'spidersText', label: '主要来访蜘蛛', render: (r) => `<span class="sub">${esc(r.spidersText)}</span>` },
          { key: 'lastSeen', label: '最近抓取时间', num: true, totalRender: () => '—', render: (r) => `<span class="sub">${esc(r.lastSeen)}</span>` },
        ],
      });
    }
  }

  function renderSpidersLogsTable() {
    const d = state.spData; if (!d) return;
    const all = d.logs || [];
    const q = (state.spSearch || '').trim().toLowerCase();
    const list = all.filter((r) => {
      if (state.spCat !== 'all' && r.category !== state.spCat) return false;
      if (q) {
        const hay = `${r.spiderName} ${r.categoryLabel} ${r.path} ${r.pageLabel} ${r.region} ${r.ipMasked} ${r.uaShort}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
    const per = 20, pages = Math.max(1, Math.ceil(list.length / per));
    state.spPage = Math.min(Math.max(1, state.spPage), pages);
    const s = (state.spPage - 1) * per, slice = list.slice(s, s + per);
    if ($('sp-page-info')) $('sp-page-info').textContent = list.length ? `${s + 1}-${s + slice.length} / ${list.length}` : '0 / 0';
    if ($('sp-prev')) $('sp-prev').disabled = state.spPage <= 1;
    if ($('sp-next')) $('sp-next').disabled = state.spPage >= pages;
    const tb = $('sp-logs-tbody'); if (!tb) return;
    if (!slice.length) {
      tb.innerHTML = '<tr><td colspan="5" class="empty-td">当前筛选条件下暂无蜘蛛读取记录</td></tr>';
      return;
    }
    tb.innerHTML = slice.map((r) => `<tr>
      <td><span class="sub" style="font-family:ui-monospace,Consolas,monospace;">${esc(r.time)}</span></td>
      <td><span class="pill ${spCatPillCls(r.category)}">${esc(r.categoryLabel)}</span><div style="margin-top:4px;font-weight:700;font-size:12.5px;">${esc(r.spiderName)}</div></td>
      <td><strong>${esc(r.pageLabel)}</strong><span class="sp-path-sub">${esc(r.path)}</span></td>
      <td><div>${esc(r.region)}</div><span class="sp-path-sub">${esc(r.ipMasked)} · ${r.device === 'mobile' ? '移动端' : '桌面端'}</span></td>
      <td><div class="sp-ua-cell" title="${esc(r.uaShort)}">${esc(r.uaShort)}</div></td>
    </tr>`).join('');
  }

  function renderSpidersView() {
    const d = state.spData; if (!d) return;
    const sum = d.summary || {};
    if ($('sp-total')) $('sp-total').textContent = fmtNum(sum.totalHits || 0);
    if ($('sp-pages')) $('sp-pages').textContent = fmtNum(sum.uniquePages || 0);
    if ($('sp-types')) $('sp-types').textContent = fmtNum(sum.spiderTypes || 0);
    if ($('sp-search')) $('sp-search').textContent = fmtNum(sum.searchHits || 0);
    if ($('sp-ai')) $('sp-ai').textContent = fmtNum(sum.aiHits || 0);
    if ($('sp-headless')) $('sp-headless').textContent = fmtNum(sum.headlessHits || 0);

    const logsAll = d.logs || [];
    if ($('spf-all')) $('spf-all').textContent = fmtNum(logsAll.length);
    if ($('spf-search')) $('spf-search').textContent = fmtNum(logsAll.filter((x) => x.category === 'search').length);
    if ($('spf-ai')) $('spf-ai').textContent = fmtNum(logsAll.filter((x) => x.category === 'ai').length);
    if ($('spf-headless')) $('spf-headless').textContent = fmtNum(logsAll.filter((x) => x.category === 'headless').length);
    if ($('spf-other')) $('spf-other').textContent = fmtNum(logsAll.filter((x) => x.category === 'other').length);

    const trCh = getChart('ec-sp-trend');
    const tr = d.trend || [];
    if (trCh) {
      trCh.setOption({
        tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' } },
        legend: { top: 0, right: 4, textStyle: { color: '#526B6E', fontSize: 11.5 } },
        grid: { left: 42, right: 16, top: 34, bottom: 26 },
        xAxis: { type: 'category', data: tr.map((x) => x.label), axisLine: { lineStyle: { color: '#DCEAEA' } }, axisLabel: { color: '#839B9E', fontSize: 11 } },
        yAxis: { type: 'value', splitLine: { lineStyle: { color: '#EDF5F5', type: 'dashed' } }, axisLabel: { color: '#839B9E', fontSize: 11 } },
        series: [
          { name: '搜索引擎', type: 'bar', stack: 'sp', barMaxWidth: 22, itemStyle: { color: '#39C5BB' }, data: tr.map((x) => x.search) },
          { name: 'AI 大模型', type: 'bar', stack: 'sp', barMaxWidth: 22, itemStyle: { color: '#7C6CF6' }, data: tr.map((x) => x.ai) },
          { name: '无头与伪装', type: 'bar', stack: 'sp', barMaxWidth: 22, itemStyle: { color: '#E4007F' }, data: tr.map((x) => x.headless) },
          { name: '其他爬虫', type: 'bar', stack: 'sp', barMaxWidth: 22, itemStyle: { color: '#F59E0B', borderRadius: [4, 4, 0, 0] }, data: tr.map((x) => x.other) },
        ],
      }, true);
    }

    const rkCh = getChart('ec-sp-rank');
    const topSp = [...(d.bySpider || [])].slice(0, 8).reverse();
    if (rkCh) {
      const colMap = { search: '#39C5BB', ai: '#7C6CF6', headless: '#E4007F', other: '#F59E0B' };
      rkCh.setOption({
        tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' } },
        grid: { left: 156, right: 46, top: 10, bottom: 22 },
        xAxis: { type: 'value', splitLine: { lineStyle: { color: '#EDF5F5', type: 'dashed' } }, axisLabel: { color: '#839B9E', fontSize: 11 } },
        yAxis: { type: 'category', data: topSp.map((x) => x.name.split(' (')[0]), axisLine: { show: false }, axisTick: { show: false }, axisLabel: { color: '#172B2E', fontWeight: 700, fontSize: 11.5 } },
        series: [{
          type: 'bar', barMaxWidth: 18,
          data: topSp.map((x) => ({ value: x.hits, itemStyle: { color: colMap[x.category] || '#39C5BB', borderRadius: [0, 7, 7, 0] } })),
          label: { show: true, position: 'right', formatter: '{c}', color: '#172B2E', fontWeight: 700, fontSize: 11.5 },
        }],
      }, true);
    }

    renderSpidersSummaryExplorer();
    renderSpidersLogsTable();
  }

  function runGlobalSearch(q) {
    const dd = $('gs-dropdown'); if (!dd) return;
    const kw = (q || '').trim().toLowerCase();
    if (!kw) { dd.hidden = true; return; }
    const hits = [];
    (state.anData?.firstUserAcquisition || []).forEach((c) => { if (c.label.toLowerCase().includes(kw)) hits.push({ label: `渠道 · ${c.label}`, meta: `${c.users}人 · CVR ${c.cvr}%`, view: 'acquisition' }); });
    (state.statsData?.landingPages || []).forEach((p) => { if ((p.label + p.path).toLowerCase().includes(kw)) hits.push({ label: `页面 · ${p.label}`, meta: `${p.uv} UV`, view: 'home' }); });
    (state.anData?.demographics?.cities || []).forEach((c) => { if (c.label.toLowerCase().includes(kw)) hits.push({ label: `城市 · ${c.label}`, meta: `${c.users}人 · CVR ${c.cvr}%`, view: 'audience' }); });
    (state.kwData?.gscQueries || []).forEach((k) => { if (k.query.toLowerCase().includes(kw)) hits.push({ label: `搜索词 · ${k.query}`, meta: `点击 ${k.clicks} · #${k.position}`, view: 'acquisition' }); });
    if (!hits.length) { dd.innerHTML = '<div class="empty-box" style="padding:14px">未找到匹配项，试试搜「豆包」「百度」「日语」「北京」</div>'; dd.hidden = false; return; }
    dd.innerHTML = hits.slice(0, 8).map((h) => `<button type="button" class="gs-item" data-gs-view="${h.view}"><span>${esc(h.label)}</span><small>${esc(h.meta)}</small></button>`).join('');
    dd.hidden = false;
    dd.querySelectorAll('[data-gs-view]').forEach((b) => b.addEventListener('click', () => { dd.hidden = true; $('global-search').value = ''; switchView(b.dataset.gsView); }));
  }

  async function openVisitorDrawer(item) {
    $('drawer-eyebrow').textContent = `${item.leadCode} · ${item.site}`;
    $('drawer-title').textContent = `${item.region || '访客'} · ${item.channelLabel}`;
    state.drawerCopy = buildCopyCard(item);
    $('drawer-backdrop').hidden = false;
    $('drawer-body').innerHTML = '<div class="empty-box">加载轨迹中...</div>';
    try {
      const data = await fetch(`/api/visitor?vid=${encodeURIComponent(item.vid || '')}&sid=${encodeURIComponent(item.sid || '')}`, { headers: { 'X-Auth-Token': state.token } }).then((r) => r.json());
      if (!data.ok || !data.summary) return;
      const s = data.summary, evs = data.events || [];
      state.drawerVid = s.vid || item.vid; state.drawerStatus = s.markStatus || 'pending';
      state.drawerCopy = buildCopyCard({ ...item, ...s, trail: s.trail, pageCount: s.visitorTotalPv, fullTimeStr: s.lastTime });
      const opts = [['pending', '待核对'], ['confirmed', '已认领(同步GA4)'], ['converted', '已成交(同步GA4)'], ['test', '测试']];
      $('drawer-body').innerHTML = `
        <div class="set-group"><label class="set-lbl">销售对账标记（自动回传 GA4）</label><div class="mark-pills" id="dm-pills">${opts.map(([k, l]) => `<button type="button" class="mark-pill${state.drawerStatus === k ? ' is-selected' : ''}" data-ms="${k}">${l}</button>`).join('')}</div><div style="display:flex;gap:8px;"><input type="text" id="dm-note" class="ga-search" style="flex:1" value="${esc(s.markNote || '')}" placeholder="输入备注..."><button type="button" class="btn-miku-sm" id="dm-save">保存</button></div></div>
        <div class="kv-grid"><div class="kv-box"><span>归属地</span><strong>${esc(s.region || '未知')}</strong></div><div class="kv-box"><span>IP / 终端</span><strong>${esc([s.ipMasked, s.osBrowser].filter(Boolean).join(' · '))}</strong></div><div class="kv-box"><span>引流渠道</span><strong>${esc(s.channelLabel)}</strong></div><div class="kv-box"><span>互动统计</span><strong>直达 ${s.wecomCount || 0} · 扫码 ${s.floatCount || 0}</strong></div></div>
        <div class="tl-box">${evs.map((ev) => `<div class="tl-card${ev.event !== 'pv' ? ' is-conv' : ''}"><div style="display:flex;justify-content:space-between;margin-bottom:3px"><span class="pill ${ev.event === 'wecom_click' ? 'is-conv' : ev.event === 'float_open' ? 'is-modal' : ''}">${esc(actLbl(ev))}</span><span class="sub">${esc(ev.timeStr)}</span></div><div style="font-size:12.5px;font-weight:700">${esc(ev.intentLabel)}</div></div>`).join('')}</div>`;
      $('dm-pills')?.addEventListener('click', (ev) => { const b = ev.target.closest('[data-ms]'); if (!b) return; state.drawerStatus = b.dataset.ms; $('dm-pills').querySelectorAll('.mark-pill').forEach((x) => x.classList.toggle('is-selected', x === b)); });
      $('dm-save')?.addEventListener('click', async () => {
        const r = await fetch('/api/lead-mark', { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Auth-Token': state.token }, body: JSON.stringify({ vid: state.drawerVid, status: state.drawerStatus, note: ($('dm-note')?.value || '').trim() }) }).then((x) => x.json());
        if (r.ok) { showToast('已保存并同步 GA4'); fetchStats(); fetchAnalytics(false); }
      });
    } catch (_) {}
  }

  // =========================================================================
  // EVENT BINDINGS
  // =========================================================================
  $('lock-form')?.addEventListener('submit', async (e) => {
    e.preventDefault();
    const passcode = $('lock-input').value.trim(); if (!passcode) return;
    $('lock-err').textContent = '';
    try {
      const j = await fetch('/api/auth', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ passcode }) }).then((r) => r.json());
      if (j.ok && j.token) { state.token = j.token; localStorage.setItem(TOKEN_KEY, j.token); $('lock-input').value = ''; boot(); }
      else $('lock-err').textContent = j.error || '访问口令不正确';
    } catch { $('lock-err').textContent = '网络异常'; }
  });

  $('btn-mob-menu')?.addEventListener('click', () => { $('sidebar').classList.toggle('is-open'); $('sidebar-backdrop').hidden = !$('sidebar').classList.contains('is-open'); });
  $('sidebar-backdrop')?.addEventListener('click', () => { $('sidebar').classList.remove('is-open'); $('sidebar-backdrop').hidden = true; });
  $('view-nav')?.addEventListener('click', (e) => { const b = e.target.closest('[data-view]'); if (b) switchView(b.dataset.view); });
  $('btn-home-to-rt')?.addEventListener('click', () => switchView('realtime'));
  $('btn-home-to-explore')?.addEventListener('click', () => switchView('explore'));

  $('global-search')?.addEventListener('input', (e) => runGlobalSearch(e.target.value));
  document.addEventListener('click', (e) => { if (!e.target.closest('.global-search-box') && $('gs-dropdown')) $('gs-dropdown').hidden = true; });

  $('range-group')?.addEventListener('click', (e) => {
    const b = e.target.closest('[data-range]'); if (!b) return;
    state.range = b.dataset.range;
    $('range-group').querySelectorAll('.dp-btn').forEach((x) => x.classList.toggle('is-active', x === b));
    fetchAnalytics(false); fetchStats(); fetchSpiders();
  });
  $('chk-compare')?.addEventListener('change', (e) => {
    state.comparePrev = e.target.checked;
    updateAllKpiHeaders();
    renderAllActiveTrends();
  });
  document.querySelectorAll('[data-metric-tabs]').forEach((group) => {
    group.addEventListener('click', (e) => {
      const b = e.target.closest('[data-metric]'); if (!b) return;
      const m = b.dataset.metric;
      if (state.selectedMetrics.has(m)) {
        if (state.selectedMetrics.size <= 1) { showToast('至少保留 1 项指标显示'); return; }
        state.selectedMetrics.delete(m);
      } else {
        state.selectedMetrics.add(m);
      }
      renderAllActiveTrends();
    });
  });
  document.querySelectorAll('[data-mpreset]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const p = btn.dataset.mpreset;
      if (p === 'all') state.selectedMetrics = new Set(['activeUsers', 'sessions', 'engagementRate', 'pageViews', 'leads']);
      else if (p === 'core') state.selectedMetrics = new Set(['activeUsers', 'leads']);
      else if (p === 'traffic') state.selectedMetrics = new Set(['activeUsers', 'sessions', 'pageViews']);
      else state.selectedMetrics = new Set(['activeUsers']);
      renderAllActiveTrends();
    });
  });
  $('sankey-quick-lock')?.addEventListener('click', (e) => {
    const b = e.target.closest('[data-sk-lock]'); if (!b) return;
    state.sankeyLockNode = b.dataset.skLock || '';
    renderExploreSankeyChart();
  });
  $('btn-sankey-unlock')?.addEventListener('click', () => {
    state.sankeyLockNode = '';
    renderExploreSankeyChart();
  });

  $('rt-mode-tabs')?.addEventListener('click', (e) => { const b = e.target.closest('[data-rt-mode]'); if (!b) return; state.rtMode = b.dataset.rtMode; $('rt-mode-tabs').querySelectorAll('.seg-t').forEach((x) => x.classList.toggle('is-active', x === b)); fetchRealtime(true); });
  $('acq-dim-tabs')?.addEventListener('click', (e) => { const b = e.target.closest('[data-acq-dim]'); if (!b) return; state.acqDim = b.dataset.acqDim; $('acq-dim-tabs').querySelectorAll('.seg-t').forEach((x) => x.classList.toggle('is-active', x === b)); renderAcquisitionExplorer(); });
  $('hm-mode-tabs')?.addEventListener('click', (e) => { const b = e.target.closest('[data-hm-mode]'); if (!b) return; state.hmMode = b.dataset.hmMode; $('hm-mode-tabs').querySelectorAll('.seg-t').forEach((x) => x.classList.toggle('is-active', x === b)); renderAudienceHeatmap(); });
  $('aud-dim-tabs')?.addEventListener('click', (e) => { const b = e.target.closest('[data-aud-dim]'); if (!b) return; state.audDim = b.dataset.audDim; $('aud-dim-tabs').querySelectorAll('.seg-t').forEach((x) => x.classList.toggle('is-active', x === b)); renderAudienceExplorer(); });
  $('sp-dim-tabs')?.addEventListener('click', (e) => { const b = e.target.closest('[data-sp-dim]'); if (!b) return; state.spDim = b.dataset.spDim; $('sp-dim-tabs').querySelectorAll('.seg-t').forEach((x) => x.classList.toggle('is-active', x === b)); renderSpidersSummaryExplorer(); });
  $('sp-cat-bar')?.addEventListener('click', (e) => { const b = e.target.closest('[data-sp-cat]'); if (!b) return; state.spCat = b.dataset.spCat; state.spPage = 1; $('sp-cat-bar').querySelectorAll('.fp-btn').forEach((x) => x.classList.toggle('is-active', x === b)); renderSpidersLogsTable(); });
  $('sp-search-input')?.addEventListener('input', (e) => { state.spSearch = e.target.value || ''; state.spPage = 1; renderSpidersLogsTable(); });
  $('sp-prev')?.addEventListener('click', () => { if (state.spPage > 1) { state.spPage--; renderSpidersLogsTable(); } });
  $('sp-next')?.addEventListener('click', () => { state.spPage++; renderSpidersLogsTable(); });

  // Settings & Drawers
  $('btn-open-settings')?.addEventListener('click', () => { renderSettingsMp(); $('settings-backdrop').hidden = false; });
  $('settings-close')?.addEventListener('click', () => { $('settings-backdrop').hidden = true; });
  $('settings-backdrop')?.addEventListener('click', (e) => { if (e.target === $('settings-backdrop')) $('settings-backdrop').hidden = true; });
  $('site-select')?.addEventListener('change', (e) => { state.site = e.target.value; fetchAnalytics(false); fetchStats(); fetchSpiders(); });
  $('btn-global-ex-test')?.addEventListener('click', () => { state.excludeTest = !state.excludeTest; fetchAnalytics(false); fetchStats(); });
  $('btn-copy-notrack')?.addEventListener('click', () => copyText(`https://${state.site === 'all' ? 'example.com' : state.site}/?gp_notrack=1`, '已复制免统计链接'));
  $('btn-export-leads')?.addEventListener('click', () => { if (state.token) window.open(`/api/export.csv?mode=leads&range=${encodeURIComponent(state.range)}&site=${encodeURIComponent(state.site)}&token=${encodeURIComponent(state.token)}`, '_blank'); });
  $('btn-export')?.addEventListener('click', () => { if (state.token) window.open(`/api/export.csv?mode=all&range=${encodeURIComponent(state.range)}&site=${encodeURIComponent(state.site)}&token=${encodeURIComponent(state.token)}`, '_blank'); });
  $('btn-clear-staging')?.addEventListener('click', async () => { if (!window.confirm('确认清空测试站记录？')) return; const j = await fetch('/api/clear-staging', { method: 'POST', headers: { 'X-Auth-Token': state.token } }).then((r) => r.json()); if (j.ok) { showToast(`已清空 ${j.deleted} 条`); fetchStats(); } });
  $('btn-logout')?.addEventListener('click', () => { localStorage.removeItem(TOKEN_KEY); state.token = ''; $('settings-backdrop').hidden = true; showLock(); });
  $('btn-refresh')?.addEventListener('click', () => { fetchRealtime(true); fetchAnalytics(true); fetchStats(); fetchSpiders(); showToast('正在刷新全平台数据...'); });

  $('btn-ga4-mp-toggle')?.addEventListener('click', async () => { const next = !(state.anData?.ga4?.mpEnabled); const j = await fetch('/api/ga4/config', { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Auth-Token': state.token }, body: JSON.stringify({ mp_enabled: next }) }).then((r) => r.json()); if (j.ok) { showToast(j.mpEnabled ? '已开启 MP 实时补发' : '已暂停 MP 实时补发'); fetchAnalytics(false); } });
  $('btn-ga4-mp-test')?.addEventListener('click', async () => { const j = await fetch('/api/ga4/mp-test', { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Auth-Token': state.token }, body: '{}' }).then((r) => r.json()); showToast(j.ok ? `测试成功 HTTP ${j.status}` : '测试失败'); fetchAnalytics(false); });
  $('btn-ga4-backfill')?.addEventListener('click', async () => { const j = await fetch('/api/ga4/backfill-today', { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Auth-Token': state.token }, body: JSON.stringify({ limit: 80 }) }).then((r) => r.json()); showToast(j.queued ? `已加入今日 ${j.queued} 条补发队列` : '今日数据已全部补发完毕'); setTimeout(() => fetchAnalytics(false), 1800); });
  $('btn-ga4-refresh')?.addEventListener('click', () => { fetchAnalytics(true); showToast('已强制刷新 GA4 Data API'); });

  // Independent Leads CRM & Full Visitor Explorer Bindings
  $('crm-mode-tabs')?.addEventListener('click', (e) => {
    const b = e.target.closest('[data-crm-mode]'); if (!b) return;
    state.crmMode = b.dataset.crmMode;
    state.streamPage = 1;
    $('crm-mode-tabs').querySelectorAll('.seg-t').forEach((x) => x.classList.toggle('is-active', x === b));
    renderLeadsView();
  });
  $('lead-status-bar')?.addEventListener('click', (e) => {
    const b = e.target.closest('[data-status-filter]'); if (!b) return;
    state.statusFilter = b.dataset.statusFilter; state.streamPage = 1;
    $('lead-status-bar').querySelectorAll('.fp-btn').forEach((x) => x.classList.toggle('is-active', x === b));
    renderLeadsView();
  });
  $('chk-wecom-only')?.addEventListener('change', (e) => { state.wecomOnly = e.target.checked; state.streamPage = 1; renderLeadsView(); });
  $('vis-channel-bar')?.addEventListener('click', (e) => {
    const b = e.target.closest('[data-vis-filter]'); if (!b) return;
    state.visFilter = b.dataset.visFilter; state.streamPage = 1;
    $('vis-channel-bar').querySelectorAll('.fp-btn').forEach((x) => x.classList.toggle('is-active', x === b));
    renderLeadsView();
  });
  $('crm-search')?.addEventListener('input', (e) => { state.leadSearch = e.target.value || ''; state.streamPage = 1; renderLeadsView(); });
  $('vis-search')?.addEventListener('input', (e) => { state.visSearch = e.target.value || ''; state.streamPage = 1; renderLeadsView(); });
  $('stream-prev')?.addEventListener('click', () => { if (state.streamPage > 1) { state.streamPage--; renderLeadsView(); } });
  $('stream-next')?.addEventListener('click', () => { state.streamPage++; renderLeadsView(); });
  $('vis-prev')?.addEventListener('click', () => { if (state.streamPage > 1) { state.streamPage--; renderLeadsView(); } });
  $('vis-next')?.addEventListener('click', () => { state.streamPage++; renderLeadsView(); });

  $('stream-tbody')?.addEventListener('click', (e) => {
    const list = getCrmRows(), btn = e.target.closest('[data-act]');
    if (btn) {
      e.stopPropagation();
      const it = list[Number(btn.dataset.idx)]; if (!it) return;
      if (btn.dataset.act === 'copy') copyText(buildCopyCard(it), '已复制对账文本');
      else if (btn.dataset.act === 'detail') openVisitorDrawer(it);
      else if (btn.dataset.act === 'mark-confirmed') {
        fetch('/api/lead-mark', { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Auth-Token': state.token }, body: JSON.stringify({ vid: it.vid, status: 'confirmed', note: it.markNote || '' }) })
          .then((r) => r.json()).then((j) => { if (j.ok) { showToast('已认领并同步 GA4'); fetchStats(); fetchAnalytics(false); } });
      } else if (btn.dataset.act === 'mark-test') {
        fetch('/api/lead-mark', { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Auth-Token': state.token }, body: JSON.stringify({ vid: it.vid, status: 'test', note: '手动标记测试流量' }) })
          .then((r) => r.json()).then((j) => { if (j.ok) { showToast('已标记为内部测试并排除统计'); fetchStats(); fetchAnalytics(false); } });
      }
      return;
    }
    const row = e.target.closest('tr[data-ridx]');
    if (row) { const it = list[Number(row.dataset.ridx)]; if (it) openVisitorDrawer(it); }
  });

  $('drawer-close')?.addEventListener('click', () => { $('drawer-backdrop').hidden = true; });
  $('drawer-backdrop')?.addEventListener('click', (e) => { if (e.target === $('drawer-backdrop')) $('drawer-backdrop').hidden = true; });
  $('drawer-copy-btn')?.addEventListener('click', () => { if (state.drawerCopy) copyText(state.drawerCopy, '已复制对账文本'); });

  function boot() {
    ensureChinaMap();
    switchView('home');
    fetchAnalytics(false);
    fetchRealtime(false);
    fetchStats();
    fetchKeywords(false);
    fetchSpiders();
  }
  if (state.token) boot(); else showLock();
  setInterval(() => { if (state.token && !document.hidden) fetchRealtime(false); }, 15000);
  setInterval(() => { if (state.token && !document.hidden) { fetchAnalytics(false); fetchStats(); fetchSpiders(); } }, 90000);
})();
