/* Oxygen Api · 核心工具（无依赖） */
(function () {
  'use strict';

  // ------------------------------------------------------------ DOM / 转义
  window.$ = function (sel, root) { return (root || document).querySelector(sel); };
  window.$$ = function (sel, root) { return Array.prototype.slice.call((root || document).querySelectorAll(sel)); };
  window.esc = function (v) {
    return String(v == null ? '' : v).replace(/[&<>"']/g, function (ch) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch];
    });
  };

  // ------------------------------------------------------------ 应用状态
  var App = window.App = {
    state: { me: null, meta: null },
    routes: {},
    onUnauthorized: null
  };
  window.route = function (path, def) { App.routes[path] = def; };

  // ------------------------------------------------------------ API
  class ApiError extends Error {
    constructor(message, status) { super(message); this.name = 'ApiError'; this.status = status; }
  }
  window.ApiError = ApiError;

  window.api = async function (method, path, body) {
    var opt = { method: method, credentials: 'same-origin', headers: { 'Accept': 'application/json' } };
    if (body !== undefined && body !== null) {
      opt.headers['Content-Type'] = 'application/json';
      opt.body = JSON.stringify(body);
    }
    var resp;
    try { resp = await fetch(path, opt); }
    catch (e) { throw new ApiError('无法连接服务器，请确认后端服务正在运行', 0); }
    var ct = resp.headers.get('content-type') || '';
    var data = null;
    if (ct.indexOf('application/json') !== -1) {
      try { data = await resp.json(); } catch (e) { data = null; }
    } else {
      try { data = await resp.text(); } catch (e) { data = ''; }
    }
    if (!resp.ok) {
      var msg = '请求失败（HTTP ' + resp.status + '）';
      if (data && typeof data === 'object' && data.detail != null) {
        if (typeof data.detail === 'string') msg = data.detail;
        else if (Array.isArray(data.detail)) {
          msg = data.detail.map(function (d) { return (d && (d.msg || d.message)) || JSON.stringify(d); }).join('；');
        } else msg = JSON.stringify(data.detail);
      } else if (typeof data === 'string' && data.trim()) {
        msg = data.trim().slice(0, 300);
      }
      if (resp.status === 401 && path.indexOf('/api/auth/login') !== 0 && path.indexOf('/api/auth/register') !== 0
          && path !== '/api/auth/me' && path !== '/api/auth/password' && App.onUnauthorized) {
        App.onUnauthorized();
      }
      throw new ApiError(msg, resp.status);
    }
    return data;
  };

  App.refreshMe = async function () {
    try {
      var r = await api('GET', '/api/auth/me');
      App.state.me = r.user;
    } catch (e) {
      App.state.me = null;
    }
    return App.state.me;
  };

  // ------------------------------------------------------------ 格式化
  function pad(n) { return n < 10 ? '0' + n : '' + n; }
  window.fmtNum = function (n) { return Number(n || 0).toLocaleString('en-US'); };
  window.fmtCredit = function (n) {
    n = Number(n || 0);
    if (!n) return '0';
    return String(Math.round(n * 10000) / 10000);
  };
  window.fmtTime = function (ts) {
    if (!ts) return '—';
    var d = new Date(Number(ts) * 1000);
    return d.getFullYear() + '-' + pad(d.getMonth() + 1) + '-' + pad(d.getDate()) + ' ' + pad(d.getHours()) + ':' + pad(d.getMinutes());
  };
  window.fmtTimeFull = function (ts) {
    if (!ts) return '—';
    var d = new Date(Number(ts) * 1000);
    return d.getFullYear() + '-' + pad(d.getMonth() + 1) + '-' + pad(d.getDate()) + ' ' + pad(d.getHours()) + ':' + pad(d.getMinutes()) + ':' + pad(d.getSeconds());
  };
  window.fmtDate = function (ts) {
    if (!ts) return '—';
    var d = new Date(Number(ts) * 1000);
    return d.getFullYear() + '-' + pad(d.getMonth() + 1) + '-' + pad(d.getDate());
  };
  window.fmtLimit = function (v, suffix) {
    return Number(v) > 0 ? fmtNum(v) + (suffix || '') : '不限';
  };
  window.fmtMs = function (ms) {
    if (ms == null || ms === '') return '—';
    ms = Number(ms);
    if (ms >= 1000) return (ms / 1000).toFixed(2) + 's';
    return ms + 'ms';
  };
  window.pct = function (used, limit) {
    if (!(Number(limit) > 0)) return 0;
    return Math.max(0, Math.min(100, (Number(used || 0) / Number(limit)) * 100));
  };
  window.quotaClass = function (used, limit) {
    var p = pct(used, limit);
    if (p >= 100) return 'danger';
    if (p >= 80) return 'warn';
    return '';
  };
  window.localInputToTs = function (val) {
    if (!val) return null;
    var t = new Date(val).getTime();
    if (isNaN(t) || t <= 0) return null;
    return Math.floor(t / 1000);
  };
  window.tsToLocalInput = function (ts) {
    if (!ts) return '';
    var d = new Date(Number(ts) * 1000);
    return d.getFullYear() + '-' + pad(d.getMonth() + 1) + '-' + pad(d.getDate()) + 'T' + pad(d.getHours()) + ':' + pad(d.getMinutes());
  };
  window.toNum = function (v, fallback) {
    var n = Number(v);
    return isNaN(n) || v === '' || v == null ? (fallback == null ? 0 : fallback) : n;
  };

  // ------------------------------------------------------------ 图标
  var ICONS = {
    dashboard: '<rect x="3" y="3" width="7.5" height="7.5" rx="1.8"/><rect x="13.5" y="3" width="7.5" height="7.5" rx="1.8"/><rect x="3" y="13.5" width="7.5" height="7.5" rx="1.8"/><rect x="13.5" y="13.5" width="7.5" height="7.5" rx="1.8"/>',
    key: '<circle cx="8" cy="15" r="4"/><path d="M10.8 12.2 20 3M16.5 6.5l3 3M13.5 9.5l2.5 2.5"/>',
    cube: '<path d="M12 2.5 3.5 7v10L12 21.5 20.5 17V7z"/><path d="M3.5 7 12 11.5 20.5 7M12 11.5v10"/>',
    list: '<path d="M8 6h13M8 12h13M8 18h13"/><circle cx="3.6" cy="6" r="1.1" fill="currentColor" stroke="none"/><circle cx="3.6" cy="12" r="1.1" fill="currentColor" stroke="none"/><circle cx="3.6" cy="18" r="1.1" fill="currentColor" stroke="none"/>',
    book: '<path d="M4 5.5A2.5 2.5 0 0 1 6.5 3H20v15H6.5A2.5 2.5 0 0 0 4 20.5z"/><path d="M4 20.5A2.5 2.5 0 0 1 6.5 18H20v3H6.5A2.5 2.5 0 0 1 4 20.5z"/>',
    ticket: '<path d="M3 8.5A2.5 2.5 0 0 1 5.5 6h13A2.5 2.5 0 0 1 21 8.5v1.6a2 2 0 0 0 0 3.8v1.6a2.5 2.5 0 0 1-2.5 2.5h-13A2.5 2.5 0 0 1 3 15.5v-1.6a2 2 0 0 0 0-3.8z"/><path d="M14 6v12" stroke-dasharray="2.5 3"/>',
    users: '<path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M22 21v-2a4 4 0 0 0-3-3.87M16 3.13a4 4 0 0 1 0 7.75"/>',
    plug: '<path d="M9 2v6M15 2v6M6.5 8h11v3.5a5.5 5.5 0 0 1-11 0zM12 17v5"/>',
    sliders: '<path d="M4 6h9M17 6h3M4 12h3M11 12h9M4 18h9M17 18h3"/><circle cx="15" cy="6" r="2"/><circle cx="9" cy="12" r="2"/><circle cx="15" cy="18" r="2"/>',
    activity: '<path d="M2 12h4l3-8 4.5 16 3-8H22"/>',
    logout: '<path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4M16 17l5-5-5-5M21 12H9"/>',
    plus: '<path d="M12 5v14M5 12h14"/>',
    copy: '<rect x="9" y="9" width="12" height="12" rx="2.5"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/>',
    trash: '<path d="M3 6h18M8 6V4a1 1 0 0 1 1-1h6a1 1 0 0 1 1 1v2M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6M10 11v6M14 11v6"/>',
    edit: '<path d="M12 20h9"/><path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L8 18l-4 1 1-4z"/>',
    refresh: '<path d="M21 12a9 9 0 0 1-15.5 6.3L3 16M3 12a9 9 0 0 1 15.5-6.3L21 8"/><path d="M21 3v5h-5M3 21v-5h5"/>',
    eye: '<path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>',
    shield: '<path d="M12 22s8-3.5 8-10V5l-8-3-8 3v7c0 6.5 8 10 8 10z"/><path d="M9 12l2 2 4-4"/>',
    search: '<circle cx="11" cy="11" r="7"/><path d="M21 21l-4.3-4.3"/>',
    check: '<path d="M20 6 9 17l-5-5"/>',
    alert: '<path d="M12 9v4M12 17h.01"/><path d="M10.3 3.9 1.8 18.5A2 2 0 0 0 3.5 21.5h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z"/>',
    info: '<circle cx="12" cy="12" r="10"/><path d="M12 16v-4M12 8h.01"/>',
    menu: '<path d="M3 6h18M3 12h18M3 18h18"/>',
    chevL: '<path d="M15 18l-6-6 6-6"/>',
    chevR: '<path d="M9 18l6-6-6-6"/>',
    server: '<rect x="2" y="3" width="20" height="7" rx="2"/><rect x="2" y="14" width="20" height="7" rx="2"/><path d="M6 6.5h.01M6 17.5h.01"/>',
    gift: '<rect x="3" y="8" width="18" height="4" rx="1"/><path d="M5 12v9h14v-9M12 8v13"/><path d="M12 8S10.5 3 8 3a2.5 2.5 0 0 0 0 5M12 8s1.5-5 4-5a2.5 2.5 0 0 1 0 5"/>',
    zap: '<path d="M13 2 3 14h8l-1 8 11-13h-8z"/>',
    clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3.5 2"/>',
    wallet: '<path d="M20 7H5a2 2 0 0 1 0-4h13v4"/><path d="M3 5v14a2 2 0 0 0 2 2h15V7H5"/><circle cx="16.5" cy="14" r="1.2" fill="currentColor" stroke="none"/>',
    link: '<path d="M10 13a5 5 0 0 0 7.5.5l2.5-2.5a5 5 0 0 0-7-7L11.5 5.5"/><path d="M14 11a5 5 0 0 0-7.5-.5L4 13a5 5 0 0 0 7 7l1.5-1.5"/>',
    x: '<path d="M18 6 6 18M6 6l12 12"/>',
    chat: '<path d="M21 12a8.5 8.5 0 0 1-12.4 7.6L3 21l1.4-5.6A8.5 8.5 0 1 1 21 12z"/>',
    power: '<path d="M18.4 6.6a9 9 0 1 1-12.8 0M12 2v9"/>',
    sun: '<circle cx="12" cy="12" r="4.2"/><path d="M12 2v2.2M12 19.8V22M4.2 4.2l1.6 1.6M18.2 18.2l1.6 1.6M2 12h2.2M19.8 12H22M4.2 19.8l1.6-1.6M18.2 5.8l1.6-1.6"/>',
    moon: '<path d="M20.5 14.2A8.6 8.6 0 0 1 9.8 3.5a8.6 8.6 0 1 0 10.7 10.7z"/>',
    globe: '<circle cx="12" cy="12" r="9.2"/><path d="M2.8 12h18.4M12 2.8c2.6 2.5 4 5.7 4 9.2s-1.4 6.7-4 9.2c-2.6-2.5-4-5.7-4-9.2s1.4-6.7 4-9.2z"/>',
    layers: '<path d="M12 2.6 2.6 7.3 12 12l9.4-4.7z"/><path d="M2.6 12 12 16.7 21.4 12M2.6 16.7 12 21.4l9.4-4.7"/>',
    terminal: '<path d="M4 17l6-5-6-5M12 19h8"/>',
    code: '<path d="M8 6 2.8 12 8 18M16 6l5.2 6L16 18M13.6 4.5l-3.2 15"/>',
    lock: '<rect x="4" y="10.5" width="16" height="11" rx="1.6"/><path d="M8 10.5V7.4a4 4 0 0 1 8 0v3.1"/>',
    gauge: '<path d="M4.2 18a9 9 0 1 1 15.6 0"/><path d="M12 14.2l4.2-5.2"/><circle cx="12" cy="15" r="1.6"/>',
    sparkles: '<path d="M11 3l1.9 5.1L18 10l-5.1 1.9L11 17l-1.9-5.1L4 10l5.1-1.9z"/><path d="M19 14l.9 2.3 2.3.9-2.3.9L19 20.4l-.9-2.3-2.3-.9 2.3-.9z"/>',
    droplet: '<path d="M12 2.8s6.6 7 6.6 11.4a6.6 6.6 0 0 1-13.2 0C5.4 9.8 12 2.8 12 2.8z"/>',
    grid: '<rect x="3" y="3" width="8" height="8"/><rect x="13" y="3" width="8" height="8"/><rect x="3" y="13" width="8" height="8"/><rect x="13" y="13" width="8" height="8"/>',
    video: '<rect x="2.5" y="5" width="13.5" height="14" rx="2"/><path d="M16 10.2 21.5 7v10l-5.5-3.2z"/>',
    download: '<path d="M12 3v12M7 10l5 5 5-5M4 21h16"/>',
    cold: '<path d="M12 2v20M4.2 6.6l15.6 10.8M19.8 6.6 4.2 17.4M9 4.3l3 2 3-2M9 19.7l3-2 3 2"/>'
  };
  window.icon = function (name, size) {
    var s = size || 18;
    return '<svg class="ic" width="' + s + '" height="' + s + '" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' + (ICONS[name] || '') + '</svg>';
  };

  // ------------------------------------------------------------ Toast
  window.toast = function (msg, type, ms) {
    type = type || 'info';
    var wrap = document.getElementById('toasts');
    if (!wrap) return;
    var el = document.createElement('div');
    el.className = 'toast ' + type;
    var ic = type === 'success' ? 'check' : (type === 'error' ? 'alert' : 'info');
    el.innerHTML = icon(ic, 17) + '<div class="grow"></div>';
    el.querySelector('.grow').textContent = String(msg == null ? '' : msg);
    wrap.appendChild(el);
    setTimeout(function () {
      el.style.transition = 'opacity .2s, transform .2s';
      el.style.opacity = '0';
      el.style.transform = 'translateX(16px)';
      setTimeout(function () { if (el.parentNode) el.parentNode.removeChild(el); }, 220);
    }, ms || 3200);
  };

  // ------------------------------------------------------------ 弹窗
  var activeModal = null;
  window.openModal = function (opts) {
    opts = opts || {};
    var title = opts.title || '';
    var body = opts.body || '';
    var footer = opts.footer || '';
    var width = Number(opts.width) || 520;
    if (activeModal) { var prevClose = activeModal.close; activeModal.close = function () {}; try { prevClose(); } catch (e) {} activeModal = null; }
    var root = document.getElementById('modal-root');
    root.innerHTML =
      '<div class="modal-mask" data-mask>' +
        '<div class="modal" role="dialog" aria-modal="true" style="max-width:' + width + 'px">' +
          '<div class="modal-head"><h3>' + esc(title) + '</h3><button type="button" class="modal-x" data-close aria-label="关闭">✕</button></div>' +
          '<div class="modal-body">' + body + '</div>' +
          (footer ? '<div class="modal-foot">' + footer + '</div>' : '') +
        '</div>' +
      '</div>';
    var mask = root.querySelector('[data-mask]');
    var modalEl = root.querySelector('.modal');
    var closed = false;
    var handle = {};
    function onKey(e) { if (e.key === 'Escape') handle.close(); }
    handle.close = function () {
      if (closed) return;
      closed = true;
      document.removeEventListener('keydown', onKey);
      root.innerHTML = '';
      if (activeModal === handle) activeModal = null;
      if (typeof opts.onClose === 'function') { try { opts.onClose(); } catch (e) { console.error(e); } }
    };
    document.addEventListener('keydown', onKey);
    mask.addEventListener('mousedown', function (e) { if (e.target === mask) handle.close(); });
    root.querySelectorAll('[data-close]').forEach(function (b) { b.addEventListener('click', function () { handle.close(); }); });
    activeModal = handle;
    handle.el = modalEl;
    handle.bodyEl = modalEl.querySelector('.modal-body');
    if (typeof opts.onMount === 'function') opts.onMount(modalEl, handle.close);
    var first = modalEl.querySelector('.modal-body input:not([type=hidden]):not([type=checkbox]), .modal-body select, .modal-body textarea');
    if (first) setTimeout(function () { try { first.focus(); } catch (e) {} }, 40);
    return handle;
  };

  window.confirmDialog = function (title, text, opts) {
    opts = opts || {};
    return new Promise(function (resolve) {
      var done = false;
      var m = openModal({
        title: title,
        width: 430,
        body: '<p class="confirm-text">' + esc(text) + '</p>',
        footer: '<button type="button" class="btn" data-cancel>取消</button>' +
                '<button type="button" class="btn ' + (opts.danger === false ? 'btn-primary' : 'btn-danger') + '" data-ok>' + esc(opts.okText || '确定') + '</button>',
        onClose: function () { if (!done) { done = true; resolve(false); } }
      });
      m.el.querySelector('[data-cancel]').addEventListener('click', function () { done = true; m.close(); resolve(false); });
      m.el.querySelector('[data-ok]').addEventListener('click', function () { done = true; m.close(); resolve(true); });
    });
  };

  // ------------------------------------------------------------ 复制
  window.copyText = async function (text, label) {
    text = String(text == null ? '' : text);
    try {
      if (navigator.clipboard && window.isSecureContext) {
        await navigator.clipboard.writeText(text);
        toast(label || '已复制到剪贴板', 'success');
        return true;
      }
      throw new Error('no clipboard api');
    } catch (e) {
      try {
        var ta = document.createElement('textarea');
        ta.value = text;
        ta.setAttribute('readonly', '');
        ta.style.position = 'fixed';
        ta.style.left = '-9999px';
        ta.style.top = '0';
        document.body.appendChild(ta);
        ta.select();
        ta.setSelectionRange(0, ta.value.length);
        var ok = document.execCommand('copy');
        document.body.removeChild(ta);
        if (ok) { toast(label || '已复制到剪贴板', 'success'); return true; }
      } catch (e2) { /* ignore */ }
      toast('复制失败，请手动选择文本复制', 'error');
      return false;
    }
  };
  window.copyButtonHtml = function (text, label) {
    return '<button type="button" class="copy-btn" title="复制" data-copy="' + esc(text) + '" data-copy-label="' + esc(label || '已复制') + '">' + icon('copy', 14) + '</button>';
  };
  // 全局委托：任何带 data-copy 的元素点击即复制
  document.addEventListener('click', function (e) {
    var btn = e.target.closest ? e.target.closest('[data-copy]') : null;
    if (btn) { e.preventDefault(); copyText(btn.getAttribute('data-copy'), btn.getAttribute('data-copy-label')); }
  });

  // ------------------------------------------------------------ 导航
  window.navigate = function (hash) {
    if (location.hash === hash) {
      if (typeof window.renderRoute === 'function') window.renderRoute();
    } else {
      location.hash = hash;
    }
  };
  window.parseHash = function () {
    var h = (location.hash || '').replace(/^#\/?/, '');
    var qs = '';
    var qi = h.indexOf('?');
    if (qi !== -1) { qs = h.slice(qi + 1); h = h.slice(0, qi); }
    var parts = h.split('/').filter(Boolean);
    return { path: '/' + parts.join('/'), parts: parts, query: new URLSearchParams(qs) };
  };

  // ------------------------------------------------------------ 图表（7 天柱状）
  window.barChart = function (series) {
    series = series || [];
    var W = 640, H = 210, padL = 6, padR = 6, padT = 16, padB = 26;
    var n = Math.max(1, series.length);
    var useTokens = series.some(function (d) { return Number(d.tokens) > 0; });
    var vals = series.map(function (d) { return useTokens ? Number(d.tokens || 0) : Number(d.requests || 0); });
    var max = Math.max.apply(null, [1].concat(vals));
    var slot = (W - padL - padR) / n;
    var bw = Math.min(32, slot * 0.46);
    var innerH = H - padT - padB;
    var grid = '';
    for (var g = 0; g <= 3; g++) {
      var gy = padT + (innerH * g) / 3;
      grid += '<line x1="' + padL + '" y1="' + gy.toFixed(1) + '" x2="' + (W - padR) + '" y2="' + gy.toFixed(1) + '" style="stroke:var(--border)" stroke-width="1"/>';
    }
    var bars = '', labels = '';
    series.forEach(function (d, i) {
      var v = vals[i];
      var h = v > 0 ? Math.max(5, innerH * (v / max)) : 2;
      var x = padL + slot * i + (slot - bw) / 2;
      var y = H - padB - h;
      var tip = d.date + '　请求 ' + d.requests + ' 次　Token ' + fmtNum(d.tokens) + '　积分 ' + fmtCredit(d.credit);
      bars += '<rect class="bar" x="' + x.toFixed(1) + '" y="' + y.toFixed(1) + '" width="' + bw.toFixed(1) + '" height="' + h.toFixed(1) + '" rx="1" fill="url(#relayBarGrad)" opacity="' + (v > 0 ? '1' : '.28') + '"><title>' + esc(tip) + '</title></rect>';
      labels += '<text x="' + (x + bw / 2).toFixed(1) + '" y="' + (H - 7) + '" text-anchor="middle" font-size="11.5" style="fill:var(--muted)">' + esc(String(d.date || '').slice(5)) + '</text>';
    });
    return '<svg viewBox="0 0 ' + W + ' ' + H + '" preserveAspectRatio="xMidYMid meet" role="img" aria-label="近 7 天用量">' +
      '<defs><linearGradient id="relayBarGrad" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#2f9bf0"/><stop offset="1" stop-color="#00b7c3" stop-opacity=".7"/></linearGradient></defs>' +
      grid + bars + labels + '</svg>';
  };

  // ------------------------------------------------------------ 错误占位
  window.renderError = function (el, err) {
    el.innerHTML = '<div class="card"><div class="empty"><div class="e-ic">' + icon('alert', 22) + '</div><b>加载失败</b><span>' + esc(err && err.message ? err.message : String(err)) + '</span></div></div>';
  };
  window.loadingHtml = function (text) {
    return '<div class="loading-block"><span class="spinner"></span>' + esc(text || '加载中…') + '</div>';
  };

  // ------------------------------------------------------------ 站点 / 接入地址
  window.siteBase = function () {
    var m = App.state.meta || {};
    return String(m.public_base_url || location.origin || '').replace(/\/+$/, '');
  };
  window.apiBase = function () { return siteBase() + '/v1'; };

  // ------------------------------------------------------------ 主题（浅色 / 深色）
  window.applyTheme = function (theme, persist) {
    theme = theme === 'dark' ? 'dark' : 'light';
    document.documentElement.setAttribute('data-theme', theme);
    if (persist !== false) { try { localStorage.setItem('oxygen_theme', theme); } catch (e) {} }
    var title = theme === 'dark' ? '切换到浅色模式' : '切换到深色模式';
    document.querySelectorAll('.theme-toggle').forEach(function (b) {
      b.innerHTML = icon(theme === 'dark' ? 'sun' : 'moon', 17);
      b.title = title; b.setAttribute('aria-label', title);
    });
    var meta = document.querySelector('meta[name="theme-color"]');
    if (meta) meta.setAttribute('content', theme === 'dark' ? '#181818' : '#0078d4');
  };
  window.toggleTheme = function () {
    var cur = document.documentElement.getAttribute('data-theme') === 'dark' ? 'dark' : 'light';
    applyTheme(cur === 'dark' ? 'light' : 'dark');
  };
  window.themeToggleHtml = function () {
    var t = document.documentElement.getAttribute('data-theme') === 'dark' ? 'dark' : 'light';
    var title = t === 'dark' ? '切换到浅色模式' : '切换到深色模式';
    return '<button type="button" class="theme-toggle" title="' + title + '" aria-label="' + title + '">' + icon(t === 'dark' ? 'sun' : 'moon', 17) + '</button>';
  };
  document.addEventListener('click', function (e) {
    var b = e.target.closest ? e.target.closest('.theme-toggle') : null;
    if (b) { e.preventDefault(); toggleTheme(); }
  });
  applyTheme(document.documentElement.getAttribute('data-theme') || 'light', false);
})();
