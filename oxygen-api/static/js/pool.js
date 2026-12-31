/* 号池管理：纳管账号 / 扫码添加 / 积分 / 出口线路 / 实例沙盒 / 连接设置
 * 所有操作都经由 Oxygen Api 管理端接口转发到号池引擎，管理员只面对一套后台。 */
(function () {
  'use strict';
  var V = window.AdminViews = window.AdminViews || {};

  var REGIONS = [
    ['HK', '香港'], ['MO', '澳门'], ['SG', '新加坡'], ['TH', '泰国'],
    ['PH', '菲律宾'], ['MY', '马来西亚'], ['ID', '印度尼西亚']
  ];

  function badge(text, cls) { return '<span class="badge ' + (cls || 'muted') + '">' + esc(text) + '</span>'; }
  function errText(e) { return (e && e.message) ? e.message : String(e); }
  function actBtn(id, cls, ic, label) {
    return '<button type="button" class="btn btn-sm ' + (cls || '') + '" id="' + id + '"' +
      (ic ? '>' + icon(ic, 14) : '>') + esc(label) + '</button>';
  }

  function statusBadges(a) {
    var out = '';
    if (a.needs_relogin) out += badge('需重登', 'err');
    else if (a.is_expired) out += badge('已过期', 'warn');
    if (a.disabled) out += (out ? ' ' : '') + badge('已停用', 'muted');
    else if (a.cold) out += (out ? ' ' : '') + badge('冷号中', 'warn');
    else if (a.cooling) out += (out ? ' ' : '') + badge('冷却中', 'warn');
    if (a.duty_today && !a.disabled && !a.cold) out += (out ? ' ' : '') + badge('今日当班', 'ok');
    if (!out) out = badge('正常', 'ok');
    return out;
  }

  function parseServerTimeMs(value) {
    if (!value) return null;
    var ms = Date.parse(value);
    return isNaN(ms) ? null : ms;
  }

  function coldStatusLine(a) {
    if (a.cold) {
      var ms = parseServerTimeMs(a.cold_until);
      return ms == null ? '冷号轮休中，签到照常' : ('冷号休息至 ' + fmtTime(ms / 1000) + '，签到照常');
    }
    if (a.duty_today && !a.disabled) return '今日当班，今天继续可用；明天起进入冷号休息';
    return '';
  }

  function maskMachine(v) {
    v = String(v || '');
    if (!v) return '—';
    return v.length > 14 ? v.slice(0, 8) + '…' + v.slice(-4) : v;
  }

  function qrSvg(text) {
    try {
      if (typeof qrcode !== 'function') return '<div class="small muted">二维码组件未加载</div>';
      if (qrcode.stringToBytesFuncs && qrcode.stringToBytesFuncs['UTF-8']) {
        qrcode.stringToBytes = qrcode.stringToBytesFuncs['UTF-8'];
      }
      var qr = qrcode(0, 'M');
      qr.addData(text);
      qr.make();
      return qr.createSvgTag(5, 2);
    } catch (e) {
      return '<div class="small muted">二维码生成失败，请点击链接在手机端打开</div>';
    }
  }

  // ================================================================ 扫码弹窗
  function openQR(opts) {
    opts = opts || {};
    var isRelogin = !!opts.uid;
    var body =
      '<div class="qr-grid">' +
        '<div class="qr-side">' +
          '<div class="qr-box" id="qr-box"><span class="spinner"></span></div>' +
          '<div class="qr-status small" id="qr-status">正在获取二维码…</div>' +
          '<a class="qr-link small" id="qr-link" target="_blank" rel="noopener" style="display:none">在手机端打开授权页</a>' +
        '</div>' +
        '<div class="qr-side">' +
          (isRelogin
            ? '<div class="info-box">正在为账号 <b>' + esc(opts.nickname || '') + '</b> 重新获取凭证，请用该账号本人扫码。</div>'
            : '<div class="field"><label>账号版本</label><select class="select" id="qr-realm">' +
                '<option value="cn"' + (opts.realm === 'global' ? '' : ' selected') + '>国内版</option>' +
                '<option value="global"' + (opts.realm === 'global' ? ' selected' : '') + '>国际版</option>' +
              '</select></div>' +
              '<div class="field hidden" id="qr-region-field" style="margin-top:12px"><label>地区（国际版新号必选）</label>' +
                '<select class="select" id="qr-region"><option value="">请选择地区…</option>' +
                REGIONS.map(function (r) { return '<option value="' + r[0] + '">' + esc(r[1]) + '（' + r[0] + '）</option>'; }).join('') +
                '</select></div>') +
          (!isRelogin && opts.routes && opts.routes.length
            ? '<div class="field" style="margin-top:12px"><label>出口线路（扫码用）</label><select class="select" id="qr-proxy">' +
                '<option value="">跟随默认线路</option>' +
                opts.routes.map(function (r) { return '<option value="' + esc(r) + '">' + esc(r) + '</option>'; }).join('') +
              '</select></div>'
            : '') +
          '<ol class="qr-steps small muted">' +
            '<li>打开手机端 App，进入「扫一扫」</li>' +
            '<li>扫描左侧二维码，在手机上确认登录</li>' +
            '<li>确认后页面会自动提示成功，二维码约 5 分钟内有效</li>' +
          '</ol>' +
        '</div>' +
      '</div>';

    var timer = null, closed = false, state = '', curRealm = opts.realm === 'global' ? 'global' : 'cn', curRegion = '';
    var m = openModal({
      title: opts.title || '扫码添加账号',
      width: 620,
      body: body,
      footer: '<button type="button" class="btn btn-sm" id="qr-restart">' + icon('refresh', 14) + '重新获取二维码</button>' +
              '<button type="button" class="btn" data-close>关闭</button>',
      onClose: function () { closed = true; stop(); },
    });
    var root = m.el;
    var box = root.querySelector('#qr-box');
    var statusEl = root.querySelector('#qr-status');
    var linkEl = root.querySelector('#qr-link');
    var restartBtn = root.querySelector('#qr-restart');
    var realmEl = root.querySelector('#qr-realm');
    var regionField = root.querySelector('#qr-region-field');
    var regionEl = root.querySelector('#qr-region');
    var proxyEl = root.querySelector('#qr-proxy');

    function stop() { if (timer) { clearInterval(timer); timer = null; } }
    function setStatus(text, cls) {
      statusEl.className = 'qr-status small ' + (cls || '');
      statusEl.textContent = text;
    }
    function syncRegionField() {
      if (!realmEl || !regionField) return;
      if (realmEl.value === 'global') regionField.classList.remove('hidden');
      else regionField.classList.add('hidden');
    }
    if (realmEl) {
      realmEl.addEventListener('change', function () { syncRegionField(); });
      syncRegionField();
    }

    async function pollOnce() {
      if (closed || !state) return;
      try {
        var q = 'state=' + encodeURIComponent(state) + '&realm=' + encodeURIComponent(curRealm) +
                (curRegion ? '&region=' + encodeURIComponent(curRegion) : '');
        var res = await api('GET', '/api/admin/pool/accounts/auth/poll?' + q);
        if (closed) return;
        var st = res && res.status;
        if (st === 'success') {
          stop();
          var name = res.nickname || res.uid || '';
          setStatus(res.updated ? '登录成功：' + name + '（凭证已更新）' : '登录成功：' + name, 'ok');
          toast(res.updated ? '已更新「' + name + '」的登录凭证' : '账号「' + name + '」已加入号池', 'success', 4000);
          if (typeof opts.onDone === 'function') opts.onDone(res);
          setTimeout(function () { if (!closed) m.close(); }, 1400);
        } else if (st === 'expired') {
          stop(); setStatus('二维码已过期（约 5 分钟），请点击「重新获取二维码」', 'err');
        } else if (st === 'invalid') {
          stop(); setStatus('二维码已失效（号池引擎可能刚重启过），请重新获取', 'err');
        } else if (st === 'realm_mismatch') {
          stop(); setStatus('扫到的账号版本与所选版本不一致，请切换版本后重试', 'err');
        } else if (st === 'account_mismatch') {
          stop();
          setStatus('扫到的账号是「' + (res.nickname || res.uid || '?') + '」，不是要重登的「' +
            (res.expected_name || res.expected_uid || opts.nickname || '?') + '」', 'err');
        }
        // waiting：继续轮询
      } catch (e) {
        if (closed) return;
        setStatus('检查扫码状态失败：' + errText(e), 'err');
      }
    }

    async function start() {
      stop();
      state = '';
      linkEl.style.display = 'none';
      box.innerHTML = '<span class="spinner"></span>';
      setStatus('正在获取二维码…', '');
      restartBtn.disabled = true;
      if (proxyEl) {
        // 线路下拉在开始后锁定
        proxyEl.disabled = true;
      }
      if (realmEl) realmEl.disabled = true;
      if (regionEl) regionEl.disabled = true;
      curRealm = isRelogin ? (opts.realm === 'global' ? 'global' : 'cn')
        : (realmEl && realmEl.value === 'global' ? 'global' : 'cn');
      curRegion = isRelogin ? '' : ((curRealm === 'global' && regionEl) ? regionEl.value : '');
      var payload = { realm: curRealm };
      if (curRegion) payload.region = curRegion;
      if (!isRelogin && proxyEl && proxyEl.value) payload.proxy = proxyEl.value;
      if (isRelogin) payload.uid = opts.uid;
      try {
        var d = await api('POST', '/api/admin/pool/accounts/auth/start', payload);
        if (closed) return;
        state = d.state || '';
        if (!state || !d.authUrl) {
          setStatus('未获取到有效的授权链接，请重试', 'err');
          restartBtn.disabled = false;
          return;
        }
        box.innerHTML = qrSvg(d.authUrl);
        linkEl.href = d.authUrl;
        linkEl.style.display = 'inline-block';
        setStatus('等待扫码…', '');
        restartBtn.disabled = false;
        timer = setInterval(pollOnce, 2000);
        pollOnce();
      } catch (e) {
        if (closed) return;
        box.innerHTML = '<div class="small muted">获取失败</div>';
        setStatus(errText(e), 'err');
        restartBtn.disabled = false;
      }
    }

    if (realmEl) realmEl.disabled = false;
    if (regionEl) regionEl.disabled = false;
    if (proxyEl) proxyEl.disabled = false;
    restartBtn.addEventListener('click', start);
    start();
  }

  // ================================================================ 页面
  V.pool = async function (el) {
    el.innerHTML = loadingHtml('读取号池状态…');
    var st = { accounts: null, routes: null, sandbox: null, status: null, integration: null, checkin: null, errors: {} };
    var flash = null;

    async function load() {
      var jobs = [
        ['accounts', '/api/admin/pool/accounts'],
        ['routes', '/api/admin/pool/routes'],
        ['sandbox', '/api/admin/pool/sandbox'],
        ['status', '/api/admin/pool/status'],
        ['integration', '/api/admin/integration'],
        ['checkin', '/api/admin/pool/checkin'],
      ];
      await Promise.all(jobs.map(function (j) {
        return api('GET', j[1]).then(function (d) { st[j[0]] = d; delete st.errors[j[0]]; },
          function (e) { st[j[0]] = null; st.errors[j[0]] = errText(e); });
      }));
      render();
    }

    function buildTiles() {
      var iv = st.integration, acc = st.accounts, rt = st.routes, sb = st.sandbox, up = st.status;
      var connOk = iv && iv.connected;
      var connSub = !iv ? ('无法读取连接状态：' + esc(st.errors.integration || '')) : (iv.connected ? '管理会话正常' : esc(iv.detail || '未连接'));
      var accCount = acc ? acc.count : '—';
      var accSub = acc ? ('积分已同步 ' + acc.synced + ' / ' + acc.count + ' 个') : ('读取失败：' + esc(st.errors.accounts || ''));
      var creditTxt = acc ? fmtNum(acc.total_credits) : '—';
      var routeCount = rt ? rt.routes.length : '—';
      var routeSub = rt ? ('已绑定 ' + rt.bound_total + ' 个账号') : ('读取失败：' + esc(st.errors.routes || ''));
      var upOk = up && up.connected;
      return '<div class="stat-grid">' +
        '<div class="stat"><div class="s-top"><span class="s-label">号池引擎</span><span class="s-icon">' + icon('server', 16) + '</span></div>' +
          '<div class="s-value" style="font-size:22px">' + (iv ? (connOk ? '已连接' : '未连接') : '—') + '</div>' +
          '<div class="s-sub">' + connSub + '</div></div>' +
        '<div class="stat"><div class="s-top"><span class="s-label">调度服务</span><span class="s-icon">' + icon('activity', 16) + '</span></div>' +
          '<div class="s-value" style="font-size:22px">' + (up ? (upOk ? '运行中' : '未连接') : '—') + '</div>' +
          '<div class="s-sub">' + (up ? (upOk ? '上游调度在线' : esc(String(up.error || '调度服务未启动'))) : esc(st.errors.status || '—')) + '</div></div>' +
        '<div class="stat"><div class="s-top"><span class="s-label">纳管账号</span><span class="s-icon">' + icon('users', 16) + '</span></div>' +
          '<div class="s-value">' + fmtNum(accCount) + '<small>个</small></div>' +
          '<div class="s-sub">' + accSub + '</div></div>' +
        '<div class="stat"><div class="s-top"><span class="s-label">号池总积分</span><span class="s-icon">' + icon('wallet', 16) + '</span></div>' +
          '<div class="s-value">' + esc(creditTxt) + '<small>积分</small></div>' +
          '<div class="s-sub">' + (acc ? ('已同步 ' + acc.synced + ' 个账号余额') : '—') + '</div></div>' +
        '<div class="stat"><div class="s-top"><span class="s-label">出口线路</span><span class="s-icon">' + icon('globe', 16) + '</span></div>' +
          '<div class="s-value">' + fmtNum(routeCount) + '<small>条</small></div>' +
          '<div class="s-sub">' + routeSub + '</div></div>' +
      '</div>';
    }

    function buildAccountsCard() {
      var acc = st.accounts;
      var body;
      if (!acc) {
        body = '<div class="table-empty">读取账号列表失败：' + esc(st.errors.accounts || '未知错误') + '</div>';
      } else if (!acc.accounts.length) {
        body = '<div class="table-empty">还没有纳管账号。点击右上角「扫码添加账号」，用手机端 App 扫码授权后即可加入号池。</div>';
      } else {
        var rows = acc.accounts.map(function (a) {
          var stHtml = statusBadges(a);
          var reason = a.invalid_reason ? '<div class="small muted" title="' + esc(a.invalid_reason) + '">' + esc(a.invalid_reason) + '</div>' : '';
          var coldNote = coldStatusLine(a);
          if (coldNote) reason += '<div class="small ' + (a.cold ? 'pool-cold-note' : 'muted') + '">' + icon('cold', 12) + ' ' + esc(coldNote) + '</div>';
          var ciBadge = a.checkin_today
            ? badge('已签', 'ok')
            : (a.checkin_supported === false ? badge('不支持', 'muted') : (a.skip_tasks ? badge('不参与', 'muted') : badge('未签', 'warn')));
          var ciDisabled = a.checkin_today || a.checkin_supported === false || a.skip_tasks;
          return '<tr>' +
            '<td><b>' + esc(a.nickname) + '</b>' + (a.note ? ' <span class="small muted">' + esc(a.note) + '</span>' : '') +
              '<div class="small muted mono">' + esc(a.realm === 'global' ? '国际版' : '国内版') + ' · ' + esc(a.uid_masked) + '</div></td>' +
            '<td class="right nowrap"><b>' + (a.credits == null ? '—' : fmtNum(a.credits)) + '</b></td>' +
            '<td>' + ciBadge + '</td>' +
            '<td class="small">' + (a.proxy ? '<span class="chip">' + esc(a.proxy) + '</span>' : '<span class="muted">默认</span>') + '</td>' +
            '<td>' + stHtml + reason + '</td>' +
            '<td class="actions">' +
              '<button type="button" class="btn btn-xs" data-checkin="' + esc(a.file) + '" data-name="' + esc(a.nickname) + '"' + (ciDisabled ? ' disabled' : '') + '>签到</button>' +
              '<button type="button" class="btn btn-xs" data-relogin="' + esc(a.file) + '" data-uid="' + esc(a.uid) + '" data-realm="' + esc(a.realm || 'cn') + '" data-name="' + esc(a.nickname) + '">重登</button>' +
              '<button type="button" class="btn btn-xs btn-danger" data-del-account="' + esc(a.file) + '" data-name="' + esc(a.nickname) + '">删除</button>' +
            '</td>' +
          '</tr>';
        }).join('');
        body = '<div class="table-wrap"><table class="tbl"><thead><tr>' +
          '<th>账号</th><th class="right">积分余额</th><th>今日签到</th><th>出口线路</th><th>状态</th><th class="right">操作</th>' +
          '</tr></thead><tbody>' + rows + '</tbody></table></div>';
      }
      return '<div class="card flush">' +
        '<div class="card-head" style="padding-bottom:14px">' +
          '<div><h3 class="card-title">' + icon('users', 17) + '纳管账号</h3>' +
          '<div class="card-sub">号池里的每一个账号及其实时积分余额、出口线路与运行状态' +
            (acc ? ' · 共 ' + acc.count + ' 个' : '') + '</div></div>' +
          '<div class="row">' +
            '<button type="button" class="btn btn-sm" id="pool-refresh-credits">' + icon('wallet', 14) + '刷新积分</button>' +
            '<button type="button" class="btn btn-sm" id="pool-refresh">' + icon('refresh', 14) + '刷新</button>' +
            '<button type="button" class="btn btn-sm btn-primary" id="pool-add-account"' + (acc && !acc.manageable ? ' disabled' : '') + '>' + icon('plus', 14) + '扫码添加账号</button>' +
          '</div>' +
      '</div>' + body + '</div>';
    }

    function buildColdCard() {
      var acc = st.accounts, up = st.status || {};
      var days = 0;
      if (acc && acc.cold_days != null) days = Number(acc.cold_days) || 0;
      else if (up && up.cold_days != null) days = Number(up.cold_days) || 0;
      var enabled = days > 0;
      var accounts = (acc && acc.accounts) ? acc.accounts : [];
      var total = accounts.length;
      var coldOnes = accounts.filter(function (a) { return !!a.cold; });
      var duty = accounts.filter(function (a) { return !!a.duty_today && !a.cold && !a.disabled; });
      var nextMs = null;
      coldOnes.forEach(function (a) {
        var ms = parseServerTimeMs(a.cold_until);
        if (ms != null && (nextMs == null || ms < nextMs)) nextMs = ms;
      });
      var opts = [0, 1, 2, 3, 5, 7, 10, 14, 30];
      if (opts.indexOf(days) < 0) opts.push(days);
      opts.sort(function (x, y) { return x - y; });
      var optHtml = opts.map(function (n) {
        return '<option value="' + n + '"' + (n === days ? ' selected' : '') + '>' + (n === 0 ? '0 天（关闭）' : n + ' 天') + '</option>';
      }).join('');
      var dutyNames = duty.length ? duty.map(function (a) { return a.nickname; }).join('、') : '—';
      var standby = Math.max(0, total - coldOnes.length - duty.length);
      var warn = '';
      if (enabled && total > 0 && duty.length === 0) {
        if (coldOnes.length >= total) {
          warn = '<div class="info-box warn mt-12">当前全部账号都在冷号休息或不可用，对话请求暂时没有可用账号；请等待解冷、增加账号，或缩短休息天数 / 关闭冷号轮休。</div>';
        } else {
          warn = '<div class="info-box mt-12">今天还没有当班号：下一次成功调用会自动从暖号中选一个当班，从明天 00:00 起进入冷号休息 ' + days + ' 天。</div>';
        }
      }
      var guide = enabled
        ? '<div class="small muted mt-12">轮休规则：当班号当天继续承接对话；次日 00:00 起连休 ' + days + ' 天，期间跳过选号，但签到、保活等任务照常。建议休息天数 ≤ 可用账号数 − 2（至少留一个待命号应对临时故障）；例如 3 个可用号建议休 1 天。</div>'
        : '<div class="small muted mt-12">关闭时保持原来的多号加权选号。开启后每个自然日只让一个当班号承接对话，用过的号休息 N 天再回池。</div>';
      return '<div class="card" id="pool-cold-card">' +
        '<div class="card-head"><div><h3 class="card-title">' + icon('cold', 17) + '冷号轮休</h3>' +
          '<div class="card-sub">一个号当班用过一天后，自动进入冷号休息若干天；冷号只跳过对话选号，每日签到照常。</div></div>' +
          '<div class="row">' + (enabled ? badge('已开启 · 连休 ' + days + ' 天', 'ok') : badge('未开启', 'muted')) + '</div></div>' +
        '<div class="pool-ci-stats pool-cold-stats">' +
          '<div class="pool-ci-stat"><b>' + esc(dutyNames) + '</b><span>今日当班</span></div>' +
          '<div class="pool-ci-stat"><b>' + fmtNum(coldOnes.length) + '<small> / ' + fmtNum(total) + '</small></b><span>冷号休息中' + (nextMs != null ? ' · 最早 ' + esc(fmtTime(nextMs / 1000)) + ' 解冷' : '') + '</span></div>' +
          '<div class="pool-ci-stat"><b>' + fmtNum(standby) + '<small> 个</small></b><span>暖号待命 / 其他</span></div>' +
        '</div>' +
        '<div class="pool-ci-form">' +
          '<label class="small muted">每个用过的号休息</label><select class="input" id="cold-days">' + optHtml + '</select>' +
          '<button type="button" class="btn btn-primary btn-sm" id="cold-save">' + icon('check', 14) + '保存冷号设置</button>' +
          '<span class="small muted">选 0 = 关闭。保存后上游调度会重启以生效（约数秒，期间请求可能短暂重连）。</span>' +
        '</div>' + warn + guide +
      '</div>';
    }

    function buildCheckinCard() {
      var ck = st.checkin, acc = st.accounts;
      if (!ck) {
        return '<div class="card"><div class="card-head"><h3 class="card-title">' + icon('gift', 17) + '每日签到</h3></div>' +
          '<div class="table-empty">读取签到状态失败：' + esc(st.errors.checkin || '未知错误') + '</div></div>';
      }
      var plan = ck.plan || null;
      var up = ck.upstream || {};
      var enabled = !!(plan && plan.enabled);
      var hour = plan ? Number(plan.hour) : 9;
      var done = acc ? acc.checked_today : null;
      var total = acc ? acc.count : null;
      var autoBadge = up.checkin ? badge('上游自动签到已开启', 'ok')
        : (enabled ? badge('面板自动签到已开启', 'ok') : badge('自动签到未开启', 'muted'));
      var errs = [];
      if (ck.errors && ck.errors.scheduler) errs.push(ck.errors.scheduler);
      if (ck.errors && ck.errors.plan) errs.push(ck.errors.plan);
      if (ck.errors && ck.errors.logs) errs.push(ck.errors.logs);
      var opts = '';
      for (var h = 0; h < 24; h++) opts += '<option value="' + h + '"' + (h === hour ? ' selected' : '') + '>' + (h < 10 ? '0' + h : h) + ':00</option>';
      var logs = ck.logs || [];
      var logsHtml = logs.length
        ? '<div class="table-wrap mt-12"><table class="tbl"><thead><tr><th>时间</th><th>账号</th><th>来源</th><th>结果</th><th>说明</th></tr></thead><tbody>' +
          logs.slice(0, 6).map(function (l) {
            var src = l.auto ? '上游自动' : (l.source === 'add' ? '添加账号' : (l.source === 'manual' ? '单个签到' : (l.source === 'manual-batch' ? '批量签到' : (l.source || '—'))));
            return '<tr>' +
              '<td class="small muted nowrap">' + esc(fmtTime(l.ts)) + '</td>' +
              '<td>' + esc(l.nickname || '—') + '</td>' +
              '<td class="small">' + esc(src) + '</td>' +
              '<td>' + (l.success ? badge('成功', 'ok') : badge('失败', 'err')) + '</td>' +
              '<td class="small muted">' + esc(l.message || '') + '</td>' +
            '</tr>';
          }).join('') + '</tbody></table></div>'
        : '<div class="small muted mt-12">暂无签到记录。</div>';
      return '<div class="card" id="pool-checkin-card">' +
        '<div class="card-head"><div><h3 class="card-title">' + icon('gift', 17) + '每日签到（号池账号）</h3>' +
          '<div class="card-sub">每个号池账号每天签到可领取 100 积分（由上游发放并计入账号余额）；可立即一键签到，或设置每天整点自动签</div></div>' +
          '<div class="row">' + autoBadge + '</div></div>' +
        '<div class="pool-ci-top">' +
          '<div class="pool-ci-stats">' +
            '<div class="pool-ci-stat"><b>' + (done == null ? '—' : fmtNum(done)) + '<small> / ' + (total == null ? '—' : fmtNum(total)) + '</small></b><span>今日已签账号</span></div>' +
            '<div class="pool-ci-stat"><b>' + (plan ? (enabled ? ((hour < 10 ? '0' + hour : hour) + ':00') : '未开启') : '—') + '</b><span>面板每日自动签到</span></div>' +
            '<div class="pool-ci-stat"><b>' + (up.checkin ? '已开启' : '未开启') + '</b><span>上游调度自动签到</span></div>' +
          '</div>' +
          '<button type="button" class="btn btn-primary btn-sm" id="ci-run">' + icon('gift', 14) + '一键签到全部账号</button>' +
        '</div>' +
        '<div class="pool-ci-form">' +
          '<label class="check"><input type="checkbox" id="ci-auto"' + (enabled ? ' checked' : '') + '> 每日自动签到</label>' +
          '<label class="small muted">每天</label><select class="input" id="ci-hour">' + opts + '</select>' +
          '<button type="button" class="btn btn-sm" id="ci-save">' + icon('check', 14) + '保存计划</button>' +
          '<span class="small muted">号池引擎按账号间隔依次签到（每号约 5–15 秒），请耐心等待。</span>' +
        '</div>' +
        (up.checkin
          ? '<div class="info-box mt-12">上游调度器当前已开启自动签到（默认每日 9 点、21 点），由上游 config.json 的 schedule 控制；重复签到腾讯只会记为「今日已签到」，不会重复发积分。面板计划仅作为额外兜底。</div>'
          : '') +
        (errs.length ? '<div class="info-box warn mt-12">部分状态读取失败：' + esc(errs.join('；')) + '</div>' : '') +
        logsHtml +
      '</div>';
    }

    function buildRoutesCard() {
      var rt = st.routes;
      var listHtml;
      if (!rt) {
        listHtml = '<div class="table-empty">读取线路失败：' + esc(st.errors.routes || '未知错误') + '</div>';
      } else if (!rt.routes.length) {
        listHtml = '<div class="table-empty">还没有出口线路。添加一条代理线路后，开启实例沙盒会自动为每个账号分配独立线路。</div>';
      } else {
        listHtml = '<div class="table-wrap"><table class="tbl"><thead><tr>' +
          '<th>线路名称</th><th>代理地址（脱敏）</th><th class="right">绑定账号</th><th>状态</th><th class="right">操作</th>' +
          '</tr></thead><tbody>' +
          rt.routes.map(function (r) {
            return '<tr>' +
              '<td><b>' + esc(r.name) + '</b>' + (rt.default === r.name ? ' ' + badge('默认', 'info') : '') +
                (r.local ? ' ' + badge('本机', 'muted') : '') + '</td>' +
              '<td class="mono small">' + esc(r.masked || (r.scheme + '://' + r.host + (r.port ? ':' + r.port : ''))) + '</td>' +
              '<td class="right"><b>' + fmtNum(r.bound) + '</b>' + (r.bound >= 3 ? ' ' + badge('偏多', 'warn') : '') + '</td>' +
              '<td>' + (r.enabled ? badge('启用', 'ok') : badge('停用', 'muted')) + '</td>' +
              '<td class="actions"><button type="button" class="btn btn-xs btn-danger" data-del-route="' + esc(r.name) + '">删除</button></td>' +
            '</tr>';
          }).join('') + '</tbody></table></div>';
      }
      return '<div class="card">' +
        '<div class="card-head"><div><h3 class="card-title">' + icon('globe', 17) + '出口线路</h3>' +
          '<div class="card-sub">支持 http / https / socks5；开启实例沙盒后按「最少绑定」自动分配给新账号</div></div></div>' +
        '<form id="route-form" class="route-form" autocomplete="off">' +
          '<input class="input" id="route-name" placeholder="线路名称，例如 line-hk-01" maxlength="48">' +
          '<input class="input mono" id="route-url" placeholder="http://用户:密码@主机:端口 或 socks5://主机:端口">' +
          '<button type="button" class="btn btn-primary btn-sm" id="route-add">' + icon('plus', 14) + '添加线路</button>' +
        '</form>' +
        listHtml +
        '<div class="small muted mt-12">同一条线路挂 3 个以上账号容易被按出口 IP 聚类风控；不同账号尽量分散到不同线路。</div>' +
      '</div>';
    }

    function buildSandboxCard() {
      var sb = st.sandbox, rt = st.routes;
      var enabled = !!(sb && sb.enabled);
      var routeCount = rt ? rt.routes.length : 0;
      var listHtml = '';
      if (sb && sb.accounts && sb.accounts.length) {
        listHtml = '<div class="table-wrap mt-12"><table class="tbl"><thead><tr>' +
          '<th>账号</th><th>出口线路</th><th>设备标识（X-Machine-ID）</th><th>沙盒目录</th>' +
          '</tr></thead><tbody>' +
          sb.accounts.map(function (a) {
            var source = a.route_source === 'manual' ? ' ' + badge('手动', 'info') : (a.route_source === 'auto' ? ' ' + badge('自动', 'ok') : '');
            return '<tr>' +
              '<td><b>' + esc(a.nickname || '未命名') + '</b><div class="small muted mono">' + esc(a.uid_short || '') + '</div></td>' +
              '<td>' + (a.route ? '<span class="chip">' + esc(a.route) + '</span>' + source : '<span class="muted small">未分配</span>') + '</td>' +
              '<td class="mono small" title="' + esc(a.machine_id || '') + '">' + esc(maskMachine(a.machine_id)) + '</td>' +
              '<td class="mono small">' + esc(a.sandbox_dir_display || '—') + '</td>' +
            '</tr>';
          }).join('') + '</tbody></table></div>';
      } else if (sb) {
        listHtml = '<div class="table-empty">还没有账号进入沙盒。' + (enabled ? '' : '开启沙盒后会为现有账号自动补齐。') + '</div>';
      }
      var warn = enabled && routeCount === 0
        ? '<div class="info-box warn mt-12">还没有配置出口线路：目前沙盒只隔离独立目录与设备标识。在「出口线路」添加线路后点「立即同步」，系统会自动为每个账号分配一条独立线路。</div>'
        : '';
      return '<div class="card">' +
        '<div class="card-head"><div><h3 class="card-title">' + icon('layers', 17) + '实例沙盒</h3>' +
          '<div class="card-sub">每个纳管账号独立目录 / 独立出口线路 / 按账号派生的设备与会话标识；号池选号与换号重试保持不变</div></div>' +
          '<div class="row">' +
            '<span>' + (enabled ? badge('已开启', 'ok') : badge('已关闭', 'muted')) + '</span>' +
            '<button type="button" class="btn btn-sm ' + (enabled ? 'btn-danger' : 'btn-primary') + '" id="sb-toggle">' + (enabled ? '关闭沙盒' : '开启沙盒') + '</button>' +
            '<button type="button" class="btn btn-sm" id="sb-sync"' + (sb ? '' : ' disabled') + '>' + icon('refresh', 14) + '立即同步</button>' +
          '</div>' +
        '</div>' +
        (sb ? '' : '<div class="table-empty">读取沙盒状态失败：' + esc(st.errors.sandbox || '未知错误') + '</div>') +
        warn +
        listHtml +
        (sb && sb.accounts && sb.accounts.length
          ? '<div class="small muted mt-12">开启状态下，新纳管账号会在读取账号列表时自动入盒；关闭沙盒只解绑由沙盒分配的线路，手动绑定的线路保留。</div>'
          : '') +
      '</div>';
    }

    function buildSettingsCard() {
      var iv = st.integration;
      var linkedRows = ((iv && iv.linked) || []).map(function (l) {
        return '<tr>' +
          '<td class="nowrap">#' + l.token_id + ' <b>' + esc(l.name) + '</b>' + (l.enabled ? '' : ' ' + badge('已停用', 'muted')) + '</td>' +
          '<td class="nowrap">' + esc(l.username || '—') + '</td>' +
          '<td class="nowrap mono small">#' + esc(l.manager_key_id) + '</td>' +
          '<td class="mono small">' + esc(l.manager_key_name) + '</td>' +
          '<td>' + (l.has_plain ? badge('正常', 'ok') : badge('缺少明文', 'warn')) + '</td>' +
        '</tr>';
      }).join('');
      var connBadge = iv && iv.connected ? badge('已连接', 'ok') : badge('未连接', (iv && iv.health && iv.health.ok) ? 'warn' : 'err');
      return '<div class="card" id="pool-settings-card">' +
        '<div class="card-head"><div><h3 class="card-title">' + icon('plug', 17) + '号池引擎连接设置</h3>' +
          '<div class="card-sub">' + esc(iv ? (iv.detail || '') : (st.errors.integration || '')) + '</div></div>' + connBadge + '</div>' +
        '<div class="grid-2">' +
          '<form id="in-form" class="col" style="gap:12px" autocomplete="off">' +
            '<div class="field"><label>号池引擎地址</label><input class="input mono" id="in-url" placeholder="http://127.0.0.1:7864" value="' + esc(iv ? iv.manager_base_url : 'http://127.0.0.1:7864') + '"></div>' +
            '<div class="form-grid">' +
              '<div class="field"><label>管理员用户名</label><input class="input" id="in-user" value="' + esc(iv ? iv.manager_admin_username : 'admin') + '"></div>' +
              '<div class="field"><label>管理员密码</label><input class="input" id="in-pwd" type="password" placeholder="' + ((iv && iv.has_password) ? '已保存 · 留空表示不修改' : '请输入号池引擎管理员密码') + '" autocomplete="new-password"></div>' +
            '</div>' +
            '<div class="row wrap">' +
              '<button type="button" class="btn btn-primary btn-sm" id="in-save">' + icon('link', 14) + '保存并连接</button>' +
              '<button type="button" class="btn btn-sm" id="in-auto">' + icon('zap', 14) + '自动检测本机</button>' +
              '<button type="button" class="btn btn-sm" id="in-test">' + icon('check', 14) + '测试连接</button>' +
              '<button type="button" class="btn btn-sm" id="in-sync">' + icon('refresh', 14) + '同步模型</button>' +
            '</div>' +
          '</form>' +
          '<div class="kv kv-compact">' +
            '<dt>已联动密钥</dt><dd>' + ((iv && iv.linked) ? iv.linked.length : 0) + ' 把（与中转站令牌一一对应）</dd>' +
            '<dt>模型缓存</dt><dd>' + (iv ? fmtNum(iv.models_count) : '—') + ' 个' + (iv && iv.models_cache_at ? ' · 同步于 ' + esc(fmtTime(iv.models_cache_at)) : ' · 尚未同步') + '</dd>' +
            '<dt>会话状态</dt><dd>' + (iv && iv.health && iv.health.ok ? '服务在线' : '服务不可达') + ' · ' + esc(iv && iv.health ? (iv.health.message || '') : '—') + '</dd>' +
            '<dt>模型清单</dt><dd>同步后可在「模型管理」中控制对用户开放的模型范围</dd>' +
          '</div>' +
        '</div>' +
        (linkedRows
          ? '<div class="hr"></div><div class="label mb-12">令牌 ↔ 号池密钥映射</div>' +
            '<div class="table-wrap"><table class="tbl"><thead><tr><th>令牌</th><th>所属用户</th><th>号池密钥 ID</th><th>号池密钥名称</th><th>状态</th></tr></thead><tbody>' + linkedRows + '</tbody></table></div>'
          : '') +
      '</div>';
    }

    function render() {
      el.innerHTML = '<div class="stack">' +
        buildTiles() +
        buildAccountsCard() +
        buildColdCard() +
        buildCheckinCard() +
        '<div class="grid-2">' + buildRoutesCard() + buildSandboxCard() + '</div>' +
        buildSettingsCard() +
      '</div>';
      bind();
    }

    function withBtn(btn, fn) {
      if (!btn) return;
      btn.disabled = true;
      var old = btn.innerHTML;
      btn.innerHTML = '<span class="spinner" style="width:13px;height:13px"></span>处理中…';
      Promise.resolve().then(fn).catch(function (e) { toast(errText(e), 'error', 5000); })
        .then(function () { if (document.body.contains(btn)) { btn.disabled = false; btn.innerHTML = old; } });
    }

    function bind() {
      var q = function (sel) { return el.querySelector(sel); };

      // 刷新 / 刷新积分 / 扫码添加
      q('#pool-refresh').addEventListener('click', function () { load(); });
      var coldSave = q('#cold-save');
      if (coldSave) coldSave.addEventListener('click', function () {
        var sel = q('#cold-days');
        var days = parseInt(sel ? sel.value : '0', 10);
        if (isNaN(days) || days < 0 || days > 30) { toast('冷号休息天数需在 0-30 天之间', 'error'); return; }
        withBtn(coldSave, async function () {
          var r = await api('PUT', '/api/admin/pool/cold', { cold_days: days });
          toast('冷号轮休已' + (days > 0 ? ('开启：每个号当班一天后连休 ' + days + ' 天') : '关闭') + ' · ' + (r.message || '上游已重启生效'), 'success', 5000);
          await load();
        });
      });
      var ciRun = q('#ci-run');
      if (ciRun) ciRun.addEventListener('click', function (e) {
        var b = e.currentTarget;
        if (b.disabled) return;
        b.disabled = true;
        var old = b.innerHTML;
        b.innerHTML = '<span class="spinner" style="width:13px;height:13px"></span>签到中（按账号间隔，请稍候）…';
        api('POST', '/api/admin/pool/checkin/run')
          .then(function (r) {
            toast((r.ok ? '签到完成：' : '部分账号签到失败：') + (r.message || ''), r.ok ? 'success' : 'error', 7000);
            return load();
          })
          .catch(function (err) {
            toast(errText(err), 'error', 5000);
            if (document.body.contains(b)) { b.disabled = false; b.innerHTML = old; }
          });
      });
      var ciSave = q('#ci-save');
      if (ciSave) ciSave.addEventListener('click', function (e) {
        var enabled = q('#ci-auto').checked;
        var hour = parseInt(q('#ci-hour').value, 10);
        if (isNaN(hour) || hour < 0 || hour > 23) { toast('请选择 0-23 之间的整点', 'error'); return; }
        withBtn(e.currentTarget, function () {
          return api('PUT', '/api/admin/pool/checkin/plan', { enabled: enabled, hour: hour })
            .then(function () { toast('每日签到计划已保存', 'success'); return load(); });
        });
      });
      $$('[data-checkin]', el).forEach(function (b) {
        b.addEventListener('click', function () {
          if (b.disabled) return;
          var name = b.getAttribute('data-name');
          b.disabled = true;
          var old = b.innerHTML;
          b.innerHTML = '<span class="spinner" style="width:12px;height:12px"></span>';
          api('POST', '/api/admin/pool/accounts/' + encodeURIComponent(b.getAttribute('data-checkin')) + '/checkin')
            .then(function (r) {
              toast('「' + name + '」' + (r.ok ? (r.message || '签到成功') : ('签到失败：' + (r.message || ''))), r.ok ? 'success' : 'error', 6000);
              return load();
            })
            .catch(function (err) {
              toast(errText(err), 'error', 5000);
              if (document.body.contains(b)) { b.disabled = false; b.innerHTML = old; }
            });
        });
      });
      q('#pool-refresh-credits').addEventListener('click', function (e) {
        var b = e.currentTarget;
        if (b.disabled) return;
        b.disabled = true;
        b.innerHTML = '<span class="spinner" style="width:13px;height:13px"></span>同步中…';
        api('POST', '/api/admin/pool/accounts/refresh-credits')
          .then(function (r) {
            var bad = (r.failed || []).length;
            toast('已刷新 ' + r.succeeded + ' / ' + r.total + ' 个账号积分' + (bad ? '（' + bad + ' 个失败）' : ''), bad ? 'info' : 'success');
            return load();
          })
          .catch(function (err) {
            toast(errText(err), 'error', 5000);
            if (document.body.contains(b)) { b.disabled = false; b.innerHTML = icon('wallet', 14) + '刷新积分'; }
          });
      });
      q('#pool-add-account').addEventListener('click', function () {
        openQR({
          title: '扫码添加账号',
          routes: st.routes ? st.routes.routes.map(function (r) { return r.name; }) : [],
          onDone: function () { load(); },
        });
      });

      // 账号行操作
      $$('[data-del-account]', el).forEach(function (b) {
        b.addEventListener('click', async function () {
          var file = b.getAttribute('data-del-account');
          var name = b.getAttribute('data-name');
          var ok = await confirmDialog('删除账号', '确定从号池删除「' + name + '」吗？将移除该账号的凭证文件，使用它的请求会自动切换到其他账号；此操作不可恢复。', { okText: '删除账号' });
          if (!ok) return;
          b.disabled = true;
          try {
            await api('DELETE', '/api/admin/pool/accounts/' + encodeURIComponent(file));
            toast('已删除账号「' + name + '」', 'success');
            await load();
          } catch (e) { toast(errText(e), 'error', 5000); b.disabled = false; }
        });
      });
      $$('[data-relogin]', el).forEach(function (b) {
        b.addEventListener('click', function () {
          openQR({
            title: '重新登录 · ' + b.getAttribute('data-name'),
            uid: b.getAttribute('data-uid'),
            realm: b.getAttribute('data-realm'),
            nickname: b.getAttribute('data-name'),
            onDone: function () { load(); },
          });
        });
      });

      // 线路
      q('#route-add').addEventListener('click', function () {
        var btn = q('#route-add');
        var name = q('#route-name').value.trim();
        var url = q('#route-url').value.trim();
        if (!name || !url) { toast('请填写线路名称和代理地址', 'error'); return; }
        withBtn(btn, async function () {
          await api('POST', '/api/admin/pool/routes', { name: name, url: url });
          toast('线路「' + name + '」已添加', 'success');
          await load();
        });
      });
      q('#route-form').addEventListener('submit', function (e) { e.preventDefault(); q('#route-add').click(); });
      $$('[data-del-route]', el).forEach(function (b) {
        b.addEventListener('click', async function () {
          var name = b.getAttribute('data-del-route');
          var ok = await confirmDialog('删除线路', '确定删除线路「' + name + '」吗？绑定在这条线路上的账号会被解绑，后续请求改走其他线路或默认网络。', { okText: '删除线路' });
          if (!ok) return;
          b.disabled = true;
          try {
            await api('DELETE', '/api/admin/pool/routes/' + encodeURIComponent(name));
            toast('已删除线路「' + name + '」', 'success');
            await load();
          } catch (e) { toast(errText(e), 'error', 5000); b.disabled = false; }
        });
      });

      // 沙盒
      q('#sb-toggle').addEventListener('click', function () {
        var btn = q('#sb-toggle');
        var cur = !!(st.sandbox && st.sandbox.enabled);
        withBtn(btn, async function () {
          var r = await api('PUT', '/api/admin/pool/sandbox', { enabled: !cur });
          var n = (r.accounts || []).length;
          toast((cur ? '已关闭实例沙盒' : '已开启实例沙盒') + ' · ' + n + ' 个账号', 'success', 4000);
          await load();
        });
      });
      q('#sb-sync').addEventListener('click', function () {
        var btn = q('#sb-sync');
        withBtn(btn, async function () {
          var r = await api('POST', '/api/admin/pool/sandbox/sync');
          toast('沙盒已同步 · ' + ((r.accounts || []).length) + ' 个账号', 'success');
          await load();
        });
      });

      // 连接设置
      q('#in-save').addEventListener('click', function () {
        var btn = q('#in-save');
        withBtn(btn, async function () {
          var payload = {
            manager_base_url: q('#in-url').value.trim(),
            manager_admin_username: q('#in-user').value.trim(),
          };
          var pwd = q('#in-pwd').value;
          if (pwd) payload.manager_admin_password = pwd;
          var r = await api('PUT', '/api/admin/integration', payload);
          toast(r.message || '连接成功', 'success');
          await load();
        });
      });
      q('#in-auto').addEventListener('click', function () {
        var btn = q('#in-auto');
        withBtn(btn, async function () {
          try {
            var r = await api('POST', '/api/admin/integration/auto');
            toast(r.message || (r.ok ? '连接成功' : '自动检测未成功'), r.ok ? 'success' : 'error', 5000);
          } catch (e) { toast(errText(e), 'error', 5000); }
          await load();
        });
      });
      q('#in-test').addEventListener('click', function () {
        var btn = q('#in-test');
        withBtn(btn, async function () {
          try {
            var r = await api('POST', '/api/admin/integration/test');
            toast(r.message || (r.ok ? '连接正常' : '连接失败'), r.ok ? 'success' : 'error', 5000);
          } catch (e) { toast(errText(e), 'error', 5000); }
        });
      });
      q('#in-sync').addEventListener('click', function () {
        var btn = q('#in-sync');
        withBtn(btn, async function () {
          try {
            var r = await api('POST', '/api/admin/integration/sync-models');
            toast('已同步 ' + r.count + ' 个模型', 'success');
          } catch (e) { toast(errText(e), 'error', 5000); }
          await load();
        });
      });
      q('#in-form').addEventListener('submit', function (e) { e.preventDefault(); q('#in-save').click(); });
    }

    await load();
  };

  // 旧地址 #/admin/integration 统一进新版号池管理页
  V.integration = function (el) { return V.pool(el); };
})();
