/* Oxygen Api · 实用工具 · 视频解析下载（不登录也能用） */
(function () {
  'use strict';

  var Tools = {};
  var RECENT_KEY = 'oxygen_video_tasks_v1';
  var timers = [];
  var activeTaskId = '';

  function stopPolling() {
    timers.forEach(function (t) { clearInterval(t); });
    timers = [];
  }

  function readRecent() {
    try {
      var raw = JSON.parse(localStorage.getItem(RECENT_KEY) || '[]');
      if (!Array.isArray(raw)) return [];
      return raw.filter(function (x) { return x && typeof x === 'object' && /^[0-9a-f]{24,64}$/.test(String(x.id || '')); }).slice(0, 8);
    } catch (e) { return []; }
  }

  function saveRecent(list) {
    try { localStorage.setItem(RECENT_KEY, JSON.stringify(list.slice(0, 8))); } catch (e) { /* ignore */ }
  }

  function remember(task) {
    var list = readRecent().filter(function (x) { return x.id !== task.id; });
    list.unshift(task);
    saveRecent(list);
  }

  function setMsg(el, text, cls) {
    var m = $('#vt-msg', el);
    if (!m) return;
    m.className = 'vt-msg' + (cls ? ' ' + cls : '');
    m.textContent = text || '';
  }

  function renderRecent(el) {
    var box = $('#vt-recent', el);
    if (!box) return;
    var list = readRecent();
    if (!list.length) {
      box.innerHTML = '<div class="vt-empty">' + icon('clock', 17) + '<span>还没有下载记录，解析一个视频试试吧。</span></div>';
      return;
    }
    box.innerHTML = list.map(function (t) {
      var title = esc(t.title || '未命名视频');
      var meta = [t.platform || '', t.size || '', t.created ? fmtTime(t.created) : ''].filter(function (s) { return !!s; }).map(esc).join(' · ');
      return '<div class="vt-recent-item">' +
        '<span class="vt-recent-ic">' + icon('video', 18) + '</span>' +
        '<div class="vt-recent-main"><div class="vt-recent-title">' + title + '</div><div class="vt-recent-sub">' + meta + '</div></div>' +
        '<a class="btn btn-sm" href="/api/tools/video/file/' + esc(t.id) + '" download>' + icon('download', 14) + ' 保存文件</a>' +
      '</div>';
    }).join('');
  }

  function renderFormats(el, preview, state) {
    var wrap = $('#vt-fmts', el);
    wrap.innerHTML = '';
    preview.formats.forEach(function (f, i) {
      var btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'vt-fmt' + (i === state.selected ? ' active' : '');
      btn.setAttribute('role', 'radio');
      btn.setAttribute('aria-checked', i === state.selected ? 'true' : 'false');
      btn.innerHTML =
        '<span class="vt-fmt-radio" aria-hidden="true"></span>' +
        '<span class="vt-fmt-main"><b>' + esc(f.label || '默认画质') + '</b>' +
        '<small>' + esc(f.detail || '') + (f.size ? ' · ' + esc(f.size) : '') + '</small></span>';
      btn.addEventListener('click', function () {
        state.selected = i;
        $$('.vt-fmt', wrap).forEach(function (b, j) {
          b.classList.toggle('active', j === i);
          b.setAttribute('aria-checked', j === i ? 'true' : 'false');
        });
      });
      wrap.appendChild(btn);
    });
  }

  function showPreview(el, preview, state) {
    $('#vt-result', el).classList.remove('vt-hide');
    var title = $('#vt-title', el); if (title) title.textContent = preview.title || '未命名视频';
    var platform = $('#vt-platform', el); if (platform) platform.textContent = preview.platform || '视频';
    var uploader = $('#vt-uploader', el); if (uploader) uploader.textContent = preview.uploader ? '@' + preview.uploader : '';
    var duration = $('#vt-duration', el); if (duration) duration.textContent = preview.duration || '--:--';
    var img = $('#vt-cover', el), cap = $('#vt-cover-wrap', el);
    if (img && cap) {
      var cover = String(preview.cover || '');
      if (/^https?:\/\//i.test(cover)) {
        img.onerror = function () { cap.classList.add('vt-hide'); };
        img.src = cover;
        cap.classList.remove('vt-hide');
      } else {
        img.removeAttribute('src');
        cap.classList.add('vt-hide');
      }
    }
    renderFormats(el, preview, state);
    $('#vt-progress', el).classList.add('vt-hide');
    $('#vt-done', el).classList.add('vt-hide');
    var bar = $('#vt-bar', el); if (bar) bar.style.width = '0%';
    var pct = $('#vt-percent', el); if (pct) pct.textContent = '';
    var pmsg = $('#vt-progress-msg', el); if (pmsg) pmsg.textContent = '';
  }

  function setProgress(el, pct, msg, cls) {
    var bar = $('#vt-bar', el);
    var pctEl = $('#vt-percent', el);
    var msgEl = $('#vt-progress-msg', el);
    var v = Math.max(0, Math.min(100, isNaN(pct) ? 0 : pct));
    if (bar) bar.style.width = Math.max(v, 3) + '%';
    if (pctEl) pctEl.textContent = v > 0 ? v.toFixed(1) + '%' : '';
    if (msgEl) { msgEl.textContent = msg || ''; msgEl.className = 'vt-progress-msg' + (cls ? ' ' + cls : ''); }
    var box = $('#vt-progress', el);
    if (box) box.classList.remove('vt-hide');
  }

  async function pollOnce(el, state) {
    var tid = state.taskId;
    if (!tid || tid !== activeTaskId) return;
    var t;
    try {
      t = await api('GET', '/api/tools/video/progress?id=' + encodeURIComponent(tid));
    } catch (err) {
      if (tid !== activeTaskId) return;
      stopPolling();
      setProgress(el, 0, err.message || '查询下载进度失败', 'err');
      var dlBtn = $('#vt-download', el); if (dlBtn) dlBtn.disabled = false;
      return;
    }
    if (tid !== activeTaskId) return;
    var done = $('#vt-done', el);
    if (t.status === 'missing') {
      stopPolling();
      setProgress(el, 0, '任务已过期或服务已重启，请重新点击「开始下载」。', 'err');
      var b0 = $('#vt-download', el); if (b0) b0.disabled = false;
      return;
    }
    if (t.status === 'starting') {
      setProgress(el, parseFloat(t.percent) || 2, '正在创建下载任务…');
    } else if (t.status === 'downloading') {
      var pct = parseFloat(t.percent) || 0;
      setProgress(el, pct, '正在下载 ' + (t.percent || '') + (t.speed ? '  ·  ' + t.speed : ''));
    } else if (t.status === 'processing') {
      setProgress(el, 100, '正在合并音视频…');
    } else if (t.status === 'finished') {
      stopPolling();
      setProgress(el, 100, '下载完成，服务器已暂存文件。', 'ok');
      var save = $('#vt-save', el);
      if (save) {
        save.href = '/api/tools/video/file/' + encodeURIComponent(tid);
        save.setAttribute('download', '');
      }
      var dt = $('#vt-done-text', el);
      if (dt) dt.textContent = (t.title ? '《' + t.title + '》 ' : '') + (t.size ? t.size + ' · ' : '') + '已就绪，请点击右侧按钮保存到你的设备。';
      if (done) done.classList.remove('vt-hide');
      var b1 = $('#vt-download', el); if (b1) b1.disabled = false;
      remember({ id: tid, title: t.title || '', platform: t.platform || '', size: t.size || '', created: Date.now() / 1000 });
      renderRecent(el);
    } else if (t.status === 'error') {
      stopPolling();
      setProgress(el, 0, '下载失败：' + (t.error || '未知错误'), 'err');
      var b2 = $('#vt-download', el); if (b2) b2.disabled = false;
    }
  }

  function beginPolling(el, state) {
    stopPolling();
    activeTaskId = state.taskId;
    pollOnce(el, state);
    timers.push(setInterval(function () { pollOnce(el, state); }, 800));
  }

  Tools.render = function (container) {
    stopPolling();
    activeTaskId = '';
    var meta = App.state.meta || {};
    var site = meta.site_name || 'Oxygen Api';
    document.title = site + ' · 实用工具';
    var state = { probe: null, selected: 0, taskId: '' };

    container.innerHTML =
      '<div class="vt-wrap">' +
        '<section class="vt-hero">' +
          '<div class="vt-hero-main">' +
            '<div class="vt-eyebrow">' + icon('video', 15) + ' OXYGEN API · 实用工具</div>' +
            '<h2>视频解析下载</h2>' +
            '<p>粘贴抖音或哔哩哔哩的公开视频链接，解析后选择清晰度，直接保存到你的设备。</p>' +
          '</div>' +
          '<div class="vt-hero-chips">' +
            '<span class="vt-chip">抖音</span><span class="vt-chip">哔哩哔哩</span><span class="vt-chip vt-chip-ok">免登录可用</span>' +
          '</div>' +
        '</section>' +

        '<div class="card vt-card">' +
          '<div class="card-head">' +
            '<div><h3 class="card-title">' + icon('link', 17) + ' 粘贴视频链接</h3>' +
            '<div class="card-sub">支持直接粘贴整段分享口令，会自动识别其中的链接</div></div>' +
          '</div>' +
          '<div class="vt-input-row">' +
            '<input class="input vt-url" id="vt-url" type="text" inputmode="url" autocomplete="off" spellcheck="false" maxlength="2000" placeholder="例如 https://www.bilibili.com/video/BV… 或 https://v.douyin.com/…" aria-label="视频链接">' +
            '<button class="btn" id="vt-paste" type="button">粘贴</button>' +
            '<button class="btn btn-primary vt-probe-btn" id="vt-probe" type="button">' + icon('search', 15) + ' 解析</button>' +
          '</div>' +
          '<div class="vt-msg" id="vt-msg" role="status" aria-live="polite">解析通常需要几秒钟，请稍候。</div>' +
        '</div>' +

        '<div class="card vt-card vt-hide" id="vt-result">' +
          '<div class="vt-video-info">' +
            '<div class="vt-cover-wrap vt-hide" id="vt-cover-wrap"><img id="vt-cover" alt="视频封面" referrerpolicy="no-referrer"></div>' +
            '<div class="vt-info-body">' +
              '<div class="vt-info-meta"><span class="badge info" id="vt-platform"></span><span class="muted" id="vt-uploader"></span><span class="vt-dot">·</span><span class="muted" id="vt-duration"></span></div>' +
              '<h3 class="vt-title" id="vt-title"></h3>' +
            '</div>' +
          '</div>' +
          '<div class="vt-sec-label">选择清晰度</div>' +
          '<div class="vt-fmts" id="vt-fmts" role="radiogroup" aria-label="选择清晰度"></div>' +
          '<div class="vt-actions">' +
            '<button class="btn btn-primary btn-lg" id="vt-download" type="button">' + icon('download', 16) + ' 开始下载</button>' +
            '<span class="vt-actions-hint muted">下载到服务器暂存后，再保存到你的设备</span>' +
          '</div>' +
          '<div class="vt-progress vt-hide" id="vt-progress">' +
            '<div class="vt-bar" aria-hidden="true"><i id="vt-bar"></i></div>' +
            '<div class="vt-progress-row"><span class="vt-progress-msg" id="vt-progress-msg" role="status" aria-live="polite"></span><b id="vt-percent"></b></div>' +
          '</div>' +
          '<div class="vt-done vt-hide" id="vt-done">' +
            '<span class="badge ok">' + icon('check', 12) + ' 已就绪</span>' +
            '<span class="vt-done-text" id="vt-done-text"></span>' +
            '<a class="btn btn-primary" id="vt-save" href="#" download>' + icon('download', 15) + ' 保存到我的设备</a>' +
          '</div>' +
        '</div>' +

        '<div class="card vt-card">' +
          '<div class="card-head">' +
            '<div><h3 class="card-title">' + icon('clock', 17) + ' 我的最近下载</h3>' +
            '<div class="card-sub">只保存在当前浏览器；文件在服务器暂存 6 小时，过期请重新解析下载</div></div>' +
          '</div>' +
          '<div id="vt-recent"></div>' +
        '</div>' +

        '<div class="vt-note">' + icon('info', 15) + '<span>仅支持抖音、哔哩哔哩的公开视频，付费、会员或需要登录的内容无法解析；清晰度以平台实际开放的为准（B 站未登录通常最高 480P）。请尊重版权与平台规则，仅用于个人学习与收藏。</span></div>' +
      '</div>';

    renderRecent(container);

    var input = $('#vt-url', container);
    var probeBtn = $('#vt-probe', container);
    var pasteBtn = $('#vt-paste', container);

    pasteBtn.addEventListener('click', async function () {
      try {
        var txt = await navigator.clipboard.readText();
        input.value = txt || '';
        input.focus();
        setMsg(container, txt ? '已粘贴剪贴板内容，点击「解析」开始。' : '剪贴板是空的，请先复制视频链接。', txt ? '' : 'err');
      } catch (e) {
        setMsg(container, '浏览器未授权读取剪贴板，请直接在输入框按 Ctrl+V 粘贴。', 'err');
      }
    });

    input.addEventListener('keydown', function (e) {
      if (e.key === 'Enter') { e.preventDefault(); probeBtn.click(); }
    });

    probeBtn.addEventListener('click', async function () {
      var text = (input.value || '').trim();
      if (!text) { setMsg(container, '先粘贴一个视频链接或整段分享口令。', 'err'); input.focus(); return; }
      probeBtn.disabled = true;
      var oldHtml = probeBtn.innerHTML;
      probeBtn.innerHTML = '<span class="spinner"></span> 解析中…';
      setMsg(container, '正在解析视频信息，请稍候…', 'loading');
      try {
        var d = await api('POST', '/api/tools/video/probe', { url: text });
        if (!d || !Array.isArray(d.formats) || !d.formats.length) throw new Error('没有解析到可下载的清晰度');
        state.probe = d;
        state.selected = 0;
        state.taskId = '';
        stopPolling();
        activeTaskId = '';
        showPreview(container, d, state);
        setMsg(container, '解析成功，共找到 ' + d.formats.length + ' 个清晰度可选。', 'ok');
      } catch (err) {
        setMsg(container, err && err.message ? err.message : '解析失败，请稍后重试。', 'err');
      } finally {
        probeBtn.disabled = false;
        probeBtn.innerHTML = oldHtml;
      }
    });

    $('#vt-download', container).addEventListener('click', async function () {
      var btn = this;
      if (!state.probe) return;
      var f = state.probe.formats[state.selected];
      if (!f) { setMsg(container, '请选择清晰度。', 'err'); return; }
      btn.disabled = true;
      $('#vt-done', container).classList.add('vt-hide');
      setProgress(container, 2, '正在创建下载任务…');
      try {
        var r = await api('POST', '/api/tools/video/download', { probe_id: state.probe.probe_id, format_id: f.format_id });
        state.taskId = r.task_id || r.id;
        if (!state.taskId) throw new Error('下载任务创建失败');
        setMsg(container, '已开始下载，完成后点击「保存到我的设备」。', '');
        beginPolling(container, state);
      } catch (err) {
        btn.disabled = false;
        setProgress(container, 0, (err && err.message) ? err.message : '下载任务创建失败，请稍后重试。', 'err');
      }
    });
  };

  Tools.renderPublic = function (root) {
    stopPolling();
    activeTaskId = '';
    var meta = App.state.meta || {};
    var site = meta.site_name || 'Oxygen Api';
    document.title = site + ' · 实用工具';
    root.onclick = null;
    root.innerHTML =
      '<div class="tools-pub">' +
        '<header class="tools-pub-top">' +
          '<a class="l-brand" href="#/" aria-label="返回登录页">' +
            '<span class="brand-tile">O₂</span>' +
            '<span><span class="l-name">' + esc(site) + '</span><span class="l-tag">Utility Tools</span></span>' +
          '</a>' +
          '<div class="tools-pub-actions">' +
            themeToggleHtml() +
            '<a class="btn btn-sm" href="#/">' + icon('lock', 14) + ' 登录 / 注册</a>' +
          '</div>' +
        '</header>' +
        '<main class="tools-pub-main"><div id="tools-view"></div></main>' +
        '<footer class="tools-pub-foot"><span>© ' + new Date().getFullYear() + ' ' + esc(site) + ' · 实用工具</span><span>免登录可用，登录后同样在侧栏「实用工具」里</span></footer>' +
      '</div>';
    Tools.render($('#tools-view', root));
  };

  window.ToolsView = Tools;
})();
