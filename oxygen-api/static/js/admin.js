/* 管理端页面：总览 / 邀请码 / 用户 / 模型 / 日志 / 联动 / 设置 */
(function () {
  'use strict';
  var AdminViews = {};
  var LH = window.LogHelpers;

  function badge(text, cls) { return '<span class="badge ' + cls + '">' + esc(text) + '</span>'; }
  function errText(e) { return (e && e.message) ? e.message : String(e); }

  // ================================================================ 管理总览
  AdminViews.overview = async function (el) {
    el.innerHTML = loadingHtml('加载管理总览…');
    var ov, pool = null, poolErr = '';
    try { ov = await api('GET', '/api/admin/overview'); } catch (e) { renderError(el, e); return; }
    try { pool = await api('GET', '/api/admin/manager-accounts'); } catch (e) { poolErr = errText(e); }

    var cr = ov.credits || {};
    var connected = ov.manager.connected;
    var managerBadge = connected ? badge('已连接', 'ok') : badge('未连接', 'err');
    var poolTotalTxt = pool ? fmtNum(pool.total_credits) : '—';
    var poolSub = pool
      ? ('已同步 ' + pool.synced + ' / ' + pool.count + ' 个账号积分')
      : ('无法读取上游号池：' + esc(poolErr || '未连接'));

    var poolRows = '';
    if (pool && pool.accounts && pool.accounts.length) {
      poolRows = pool.accounts.map(function (a) {
        var st = '';
        if (a.needs_relogin) st += badge('需重登', 'err');
        if (a.is_expired) st += ' ' + badge('已过期', 'warn');
        if (a.disabled) st += ' ' + badge('已停用', 'muted');
        if (a.cooling) st += ' ' + badge('冷却中', 'warn');
        if (!st) st = badge('正常', 'ok');
        return '<tr>' +
          '<td><b>' + esc(a.nickname) + '</b><div class="small muted mono">' + esc(a.uid_masked) + '</div></td>' +
          '<td class="nowrap small muted">' + esc(a.realm || 'cn') + '</td>' +
          '<td class="right nowrap"><b style="font-size:14px">' + (a.credits == null ? '—' : fmtNum(a.credits)) + '</b></td>' +
          '<td class="nowrap">' + st + '</td>' +
        '</tr>';
      }).join('');
    } else if (pool) {
      poolRows = '<tr><td colspan="4"><div class="table-empty">号池里还没有账号（请到「号池管理」扫码添加账号）</div></td></tr>';
    }

    var html =
      '<div class="stat-grid">' +
        '<div class="stat"><div class="s-top"><span class="s-label">注册用户</span><span class="s-icon">' + icon('users', 16) + '</span></div>' +
          '<div class="s-value">' + fmtNum(ov.users.total) + '<small>人</small></div>' +
          '<div class="s-sub">启用中 ' + fmtNum(ov.users.active) + ' 人 · 今日调用 ' + fmtNum(ov.today.requests) + ' 次</div></div>' +
        '<div class="stat"><div class="s-top"><span class="s-label">站内积分总池（用户额度合计）</span><span class="s-icon">' + icon('wallet', 16) + '</span></div>' +
          '<div class="s-value">' + fmtCredit(cr.quota_total) + '</div>' +
          '<div class="s-sub">已用 <b>' + fmtCredit(cr.used_total) + '</b> · 剩余 <b>' + fmtCredit(cr.remaining_total) + '</b>' +
            (cr.unlimited_users ? ' · 不限额度 ' + fmtNum(cr.unlimited_users) + ' 人' : '') + '</div></div>' +
        '<div class="stat"><div class="s-top"><span class="s-label">上游号池总积分</span><span class="s-icon">' + icon('server', 16) + '</span></div>' +
          '<div class="s-value">' + esc(poolTotalTxt) + '<small>积分</small></div>' +
          '<div class="s-sub">' + poolSub + '</div></div>' +
        '<div class="stat"><div class="s-top"><span class="s-label">今日消耗</span><span class="s-icon">' + icon('zap', 16) + '</span></div>' +
          '<div class="s-value">' + fmtCredit(ov.today.credit) + '<small>积分</small></div>' +
          '<div class="s-sub">Token ' + fmtNum(ov.today.tokens) + ' · 累计积分 ' + fmtCredit(ov.total.credit) + '</div></div>' +
        '<div class="stat"><div class="s-top"><span class="s-label">令牌</span><span class="s-icon">' + icon('key', 16) + '</span></div>' +
          '<div class="s-value">' + fmtNum(ov.tokens.total) + '<small>把 · 启用 ' + fmtNum(ov.tokens.active) + '</small></div>' +
          '<div class="s-sub">邀请码 ' + fmtNum(ov.invites.total) + ' 个 · 上游 ' + managerBadge + '</div></div>' +
      '</div>' +

      '<div class="grid-2">' +
        '<div class="stack">' +
          '<div class="card flush">' +
            '<div class="card-head"><div><h3 class="card-title">' + icon('server', 17) + '上游号池 · 每个账号积分</h3>' +
              '<div class="card-sub">实时读取自号池引擎账号列表' + (pool && pool.total_credits != null ? ' · 全部账号积分合计 ' + fmtNum(pool.total_credits) : '') + '</div></div>' +
              '<button type="button" class="btn btn-sm btn-ghost" data-go="#/admin/pool">号池管理 ' + icon('chevR', 13) + '</button></div>' +
            '<div class="table-wrap" style="margin-top:12px">' +
              (pool
                ? '<table class="tbl"><thead><tr><th>账号</th><th>版本</th><th class="right">积分余额</th><th>状态</th></tr></thead><tbody>' + poolRows + '</tbody></table>'
                : '<div class="table-empty">' + esc(poolErr || '未连接 Oxygen 号池') + '</div>') +
            '</div>' +
          '</div>' +
        '</div>' +
        '<div class="stack">' +
          '<div class="card">' +
            '<div class="card-head"><h3 class="card-title">' + icon('plug', 17) + 'Oxygen 号池 联动</h3>' + managerBadge + '</div>' +
            '<div class="kv">' +
              '<dt>上游地址</dt><dd class="mono small">' + esc(ov.manager.url) + '</dd>' +
              '<dt>状态</dt><dd>' + esc(ov.manager.detail) + '</dd>' +
            '</div>' +
            '<div class="row wrap mt-16"><button type="button" class="btn btn-sm" data-go="#/admin/integration">' + icon('sliders', 14) + '进入联动设置</button>' +
            '<button type="button" class="btn btn-sm" data-go="#/admin/invites">' + icon('ticket', 14) + '发放邀请码</button></div>' +
          '</div>' +
          '<div class="card">' +
            '<div class="card-head"><h3 class="card-title">' + icon('activity', 17) + '最近调用</h3>' +
              '<button type="button" class="btn btn-sm btn-ghost" data-go="#/admin/logs">全部日志 ' + icon('chevR', 13) + '</button></div>' +
            '<div id="ov-logs">' + loadingHtml('加载中…') + '</div>' +
          '</div>' +
        '</div>' +
      '</div>';

    el.innerHTML = html;
    $$('[data-go]', el).forEach(function (b) { b.addEventListener('click', function () { navigate(b.getAttribute('data-go')); }); });

    try {
      var logs = await api('GET', '/api/admin/logs?page=1&page_size=6');
      var box = el.querySelector('#ov-logs');
      if (box) {
        box.innerHTML = (logs.items && logs.items.length)
          ? '<div class="table-wrap"><table class="tbl"><thead>' + LH.logHeadHtml(true) + '</thead><tbody>' + LH.logRowsHtml(logs.items, true) + '</tbody></table></div>'
          : '<div class="table-empty">暂无调用记录</div>';
      }
    } catch (e) {
      var box2 = el.querySelector('#ov-logs');
      if (box2) box2.innerHTML = '<div class="table-empty">' + esc(errText(e)) + '</div>';
    }
  };

  // ================================================================ 邀请码
  function inviteStatusBadge(st) {
    return { active: badge('可用', 'ok'), disabled: badge('已停用', 'muted'), expired: badge('已过期', 'warn'), used_up: badge('已用完', 'info') }[st] || badge(st || '未知', 'muted');
  }

  AdminViews.invites = async function (el) {
    var items = [];
    el.innerHTML = '<div class="card flush"><div id="inv-body">' + loadingHtml('加载邀请码…') + '</div></div>';

    function paint() {
      var body = el.querySelector('#inv-body');
      body.innerHTML =
        '<div class="card-head" style="padding:18px 20px 0">' +
          '<div><h3 class="card-title">' + icon('ticket', 17) + '邀请码</h3><div class="card-sub">只有持有效邀请码的人才能注册；每个邀请码可设使用次数、过期时间与注册赠送额度（0 = 不限）</div></div>' +
          '<button type="button" class="btn btn-primary" id="new-invite">' + icon('plus', 16) + '生成邀请码</button>' +
        '</div>' +
        '<div class="table-wrap" style="margin-top:14px">' +
          (items.length
            ? '<table class="tbl"><thead><tr><th>邀请码</th><th>状态</th><th>已用 / 上限</th><th>注册赠送</th><th>过期时间</th><th>备注</th><th class="right">操作</th></tr></thead><tbody>' +
              items.map(function (v) {
                return '<tr>' +
                  '<td><span class="token-cell">' + esc(v.code) + copyButtonHtml(v.code, '邀请码已复制') + '</span></td>' +
                  '<td>' + inviteStatusBadge(v.status) + '</td>' +
                  '<td class="nowrap">' + fmtNum(v.used_count) + ' / ' + (Number(v.max_uses) > 0 ? fmtNum(v.max_uses) : '不限') + '</td>' +
                  '<td class="small">积分 ' + esc(fmtLimit(v.grant_credit)) + ' · Token ' + esc(fmtLimit(v.grant_tokens)) + ' · 每日 ' + esc(fmtLimit(v.daily_quota)) + '</td>' +
                  '<td class="nowrap small muted">' + esc(v.expires_at ? fmtTime(v.expires_at) : '永不') + '</td>' +
                  '<td class="small muted" style="max-width:180px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap" title="' + esc(v.note) + '">' + esc(v.note || '—') + '</td>' +
                  '<td class="actions">' +
                    '<button type="button" class="btn btn-xs" data-inv-toggle="' + v.id + '">' + (v.enabled ? '停用' : '启用') + '</button>' +
                    '<button type="button" class="btn btn-xs btn-danger" data-inv-del="' + v.id + '">删除</button>' +
                  '</td>' +
                '</tr>';
              }).join('') +
              '</tbody></table>'
            : LH.emptyBlock('ticket', '还没有邀请码', '点击「生成邀请码」发放给要注册的人')) +
        '</div>';

      var nb = body.querySelector('#new-invite');
      if (nb) nb.addEventListener('click', openCreateModal);

      body.querySelectorAll('[data-inv-toggle]').forEach(function (b) {
        b.addEventListener('click', async function () {
          var v = items.filter(function (x) { return String(x.id) === b.getAttribute('data-inv-toggle'); })[0];
          if (!v) return;
          b.disabled = true;
          try { await api('PATCH', '/api/admin/invites/' + v.id, { enabled: !v.enabled }); toast(v.enabled ? '邀请码已停用' : '邀请码已启用', 'success'); load(); }
          catch (e) { toast(errText(e), 'error'); b.disabled = false; }
        });
      });
      body.querySelectorAll('[data-inv-del]').forEach(function (b) {
        b.addEventListener('click', async function () {
          var v = items.filter(function (x) { return String(x.id) === b.getAttribute('data-inv-del'); })[0];
          if (!v) return;
          var ok = await confirmDialog('删除邀请码', '确定删除邀请码 ' + v.code + ' 吗？已用它注册的用户不受影响。', { okText: '删除' });
          if (!ok) return;
          try { await api('DELETE', '/api/admin/invites/' + v.id); toast('邀请码已删除', 'success'); load(); }
          catch (e) { toast(errText(e), 'error'); }
        });
      });
    }

    function openCreateModal() {
      openModal({
        title: '生成邀请码', width: 560,
        body:
          '<form id="inv-form" class="form-grid" autocomplete="off">' +
            '<div class="field"><label>可使用次数</label><input class="input" id="iv-uses" type="number" min="1" step="1" value="1" required><span class="hint">用完即失效，至少 1 次</span></div>' +
            '<div class="field"><label>过期时间（可选）</label><input class="input" id="iv-exp" type="datetime-local"><span class="hint">留空 = 永不过期</span></div>' +
            '<div class="field"><label>注册赠送积分额度</label><input class="input" id="iv-credit" type="number" min="0" step="0.01" value="0"><span class="hint">0 = 不限</span></div>' +
            '<div class="field"><label>注册赠送 Token 额度</label><input class="input" id="iv-tokens" type="number" min="0" step="1" value="0"><span class="hint">0 = 不限</span></div>' +
            '<div class="field"><label>每日 Token 上限</label><input class="input" id="iv-daily" type="number" min="0" step="1" value="0"><span class="hint">0 = 不限</span></div>' +
            '<div class="field"><label>备注</label><input class="input" id="iv-note" maxlength="120" placeholder="例如：给 XXX / 渠道 A"></div>' +
          '</form>',
        footer: '<button type="button" class="btn" data-close>取消</button><button type="button" class="btn btn-primary" id="iv-submit">生成</button>',
        onMount: function (modalEl, close) {
          modalEl.querySelector('#iv-submit').addEventListener('click', async function () {
            var form = modalEl.querySelector('#inv-form');
            var maxUses = Math.floor(toNum(form.querySelector('#iv-uses').value, 0));
            if (maxUses < 1) { toast('使用次数至少为 1', 'error'); return; }
            var payload = {
              max_uses: maxUses,
              expires_at: localInputToTs(form.querySelector('#iv-exp').value),
              grant_credit: toNum(form.querySelector('#iv-credit').value, 0),
              grant_tokens: Math.floor(toNum(form.querySelector('#iv-tokens').value, 0)),
              daily_quota: Math.floor(toNum(form.querySelector('#iv-daily').value, 0)),
              note: form.querySelector('#iv-note').value.trim()
            };
            var btn = modalEl.querySelector('#iv-submit');
            btn.disabled = true; btn.textContent = '生成中…';
            try {
              var res = await api('POST', '/api/admin/invites', payload);
              close();
              openModal({
                title: '邀请码已生成', width: 460,
                body: '<p class="confirm-text mb-12">把下面的邀请码发给对方即可注册：</p>' +
                  '<div class="reveal-box"><code>' + esc(res.item.code) + '</code>' + copyButtonHtml(res.item.code, '邀请码已复制') + '</div>' +
                  '<div class="info-box mt-12">可使用 ' + fmtNum(res.item.max_uses) + ' 次 · 赠送积分 ' + esc(fmtLimit(res.item.grant_credit)) + ' · Token ' + esc(fmtLimit(res.item.grant_tokens)) + ' · 每日 ' + esc(fmtLimit(res.item.daily_quota)) + '</div>',
                footer: '<button type="button" class="btn btn-primary" data-close>完成</button>'
              });
              load();
            } catch (e) { toast(errText(e), 'error'); btn.disabled = false; btn.textContent = '生成'; }
          });
        }
      });
    }

    async function load() {
      try {
        var d = await api('GET', '/api/admin/invites');
        items = d.items || [];
        paint();
      } catch (e) { el.innerHTML = '<div class="card"><div class="table-empty">' + esc(errText(e)) + '</div></div>'; }
    }
    load();
  };

  // ================================================================ 用户管理
  AdminViews.users = async function (el) {
    var items = [];
    var q = '';
    el.innerHTML = '<div class="card flush"><div id="usr-body">' + loadingHtml('加载用户…') + '</div></div>';

    function userRow(u) {
      var self = App.state.me && App.state.me.id === u.id;
      var creditCell, tokenCell;
      if (u.quota_credit > 0) {
        creditCell = '<div class="small">已用 <b>' + fmtCredit(u.used_credit) + '</b> / 上限 ' + fmtCredit(u.quota_credit) + '</div>' +
          '<div class="small muted">剩余 ' + (u.remaining_credit == null ? '0' : fmtCredit(u.remaining_credit)) + '</div>' +
          '<div class="progress ' + quotaClass(u.used_credit, u.quota_credit) + '" style="margin-top:5px;max-width:150px"><i style="width:' + pct(u.used_credit, u.quota_credit).toFixed(1) + '%"></i></div>';
      } else {
        creditCell = '<div class="small">已用 <b>' + fmtCredit(u.used_credit) + '</b> · <span class="muted">额度不限</span></div>';
      }
      if (u.quota_tokens > 0) {
        tokenCell = '<div class="small">' + fmtNum(u.used_tokens) + ' / ' + fmtNum(u.quota_tokens) + '</div><div class="small muted">剩余 ' + (u.remaining_tokens == null ? '0' : fmtNum(u.remaining_tokens)) + '</div>';
      } else {
        tokenCell = '<div class="small">' + fmtNum(u.used_tokens) + ' · <span class="muted">不限</span></div>';
      }
      return '<tr>' +
        '<td><div class="row" style="gap:8px"><span class="avatar" style="width:28px;height:28px;font-size:12px;border-radius:8px">' + esc(String(u.username).slice(0, 1).toUpperCase()) + '</span>' +
          '<div><b>' + esc(u.username) + '</b>' + (u.role === 'admin' ? '<span class="role-tag">管理员</span>' : '') +
          '<div class="small muted">' + (u.enabled ? '正常' : '已停用') + (u.note ? ' · ' + esc(u.note) : '') + '</div></div></div></td>' +
        '<td>' + creditCell + '</td>' +
        '<td>' + tokenCell + '</td>' +
        '<td class="nowrap small">' + fmtNum(u.token_count) + ' 把 <span class="muted">（启用 ' + fmtNum(u.active_token_count) + '）</span></td>' +
        '<td class="nowrap small">' + fmtNum(u.today_requests) + ' 次<div class="muted">今日 ' + fmtNum(u.today_tokens) + ' Token</div></td>' +
        '<td class="nowrap small muted">' + esc(fmtDate(u.created_at)) + '</td>' +
        '<td class="actions">' +
          '<button type="button" class="btn btn-xs" data-usr-edit="' + u.id + '">' + icon('edit', 13) + '编辑</button>' +
          '<button type="button" class="btn btn-xs" data-usr-pwd="' + u.id + '">改密</button>' +
          (self ? '' : '<button type="button" class="btn btn-xs btn-danger" data-usr-del="' + u.id + '">删除</button>') +
        '</td>' +
      '</tr>';
    }

    function paint() {
      var body = el.querySelector('#usr-body');
      body.innerHTML =
        '<div class="card-head" style="padding:18px 20px 0">' +
          '<div><h3 class="card-title">' + icon('users', 17) + '用户管理</h3><div class="card-sub">查看每个账号的积分额度与用量，调整角色、额度、启停状态与密码</div></div>' +
          '<div class="row"><input class="input" id="usr-q" placeholder="搜索用户名" style="height:34px;width:180px" value="' + esc(q) + '"><button type="button" class="btn btn-sm" id="usr-search" style="height:34px">' + icon('search', 14) + '搜索</button></div>' +
        '</div>' +
        '<div class="table-wrap" style="margin-top:14px">' +
          (items.length
            ? '<table class="tbl"><thead><tr><th>用户</th><th>积分额度（已用 / 上限 · 剩余）</th><th>Token（已用 / 上限）</th><th>令牌</th><th>今日调用</th><th>注册时间</th><th class="right">操作</th></tr></thead><tbody>' + items.map(userRow).join('') + '</tbody></table>'
            : LH.emptyBlock('users', '没有找到用户', q ? '换个关键词试试' : '还没有用户注册')) +
        '</div>';

      var doSearch = function () { q = body.querySelector('#usr-q').value.trim(); load(); };
      body.querySelector('#usr-search').addEventListener('click', doSearch);
      body.querySelector('#usr-q').addEventListener('keydown', function (e) { if (e.key === 'Enter') doSearch(); });

      body.querySelectorAll('[data-usr-edit]').forEach(function (b) {
        b.addEventListener('click', function () {
          var u = items.filter(function (x) { return String(x.id) === b.getAttribute('data-usr-edit'); })[0];
          if (u) openEditUser(u);
        });
      });
      body.querySelectorAll('[data-usr-pwd]').forEach(function (b) {
        b.addEventListener('click', function () {
          var u = items.filter(function (x) { return String(x.id) === b.getAttribute('data-usr-pwd'); })[0];
          if (u) openPwdUser(u);
        });
      });
      body.querySelectorAll('[data-usr-del]').forEach(function (b) {
        b.addEventListener('click', async function () {
          var u = items.filter(function (x) { return String(x.id) === b.getAttribute('data-usr-del'); })[0];
          if (!u) return;
          var ok = await confirmDialog('删除用户', '确定删除用户「' + u.username + '」吗？\nTA 的所有令牌会同时失效，Oxygen 号池 中对应的上游密钥也会被吊销，此操作不可恢复。', { okText: '删除' });
          if (!ok) return;
          try { await api('DELETE', '/api/admin/users/' + u.id); toast('用户已删除', 'success'); load(); }
          catch (e) { toast(errText(e), 'error'); }
        });
      });
    }

    function openEditUser(u) {
      var isSelf = App.state.me && App.state.me.id === u.id;
      openModal({
        title: '编辑用户 · ' + u.username, width: 560,
        body:
          '<form id="usr-form" class="form-grid" autocomplete="off">' +
            '<div class="field"><label>角色</label><select class="select" id="ue-role" ' + (isSelf ? 'disabled' : '') + '><option value="user"' + (u.role === 'user' ? ' selected' : '') + '>普通用户</option><option value="admin"' + (u.role === 'admin' ? ' selected' : '') + '>管理员</option></select></div>' +
            '<div class="field"><label>状态</label><label class="check" style="height:40px;display:inline-flex"><input type="checkbox" id="ue-enabled" ' + (u.enabled ? 'checked' : '') + (isSelf ? ' disabled' : '') + '> 账号启用（停用后无法登录与调用）</label></div>' +
            '<div class="field"><label>积分额度（0 = 不限）</label><input class="input" id="ue-credit" type="number" min="0" step="0.01" value="' + esc(u.quota_credit) + '"><span class="hint">已用 ' + fmtCredit(u.used_credit) + '</span></div>' +
            '<div class="field"><label>Token 额度（0 = 不限）</label><input class="input" id="ue-tokens" type="number" min="0" step="1" value="' + esc(u.quota_tokens) + '"><span class="hint">已用 ' + fmtNum(u.used_tokens) + '</span></div>' +
            '<div class="field"><label>每日 Token 上限（0 = 不限）</label><input class="input" id="ue-daily" type="number" min="0" step="1" value="' + esc(u.daily_quota) + '"></div>' +
            '<div class="field"><label>备注</label><input class="input" id="ue-note" maxlength="120" value="' + esc(u.note || '') + '"></div>' +
          '</form>',
        footer: '<button type="button" class="btn" data-close>取消</button><button type="button" class="btn btn-primary" id="ue-submit">保存</button>',
        onMount: function (modalEl, close) {
          modalEl.querySelector('#ue-submit').addEventListener('click', async function () {
            var form = modalEl.querySelector('#usr-form');
            var payload = {
              quota_credit: toNum(form.querySelector('#ue-credit').value, 0),
              quota_tokens: Math.floor(toNum(form.querySelector('#ue-tokens').value, 0)),
              daily_quota: Math.floor(toNum(form.querySelector('#ue-daily').value, 0)),
              note: form.querySelector('#ue-note').value.trim()
            };
            if (!isSelf) {
              payload.role = form.querySelector('#ue-role').value;
              payload.enabled = form.querySelector('#ue-enabled').checked;
            }
            var btn = modalEl.querySelector('#ue-submit');
            btn.disabled = true; btn.textContent = '保存中…';
            try {
              await api('PATCH', '/api/admin/users/' + u.id, payload);
              close(); toast('用户信息已更新', 'success');
              if (isSelf) App.refreshMe();
              load();
            } catch (e) { toast(errText(e), 'error'); btn.disabled = false; btn.textContent = '保存'; }
          });
        }
      });
    }

    function openPwdUser(u) {
      openModal({
        title: '重置密码 · ' + u.username, width: 440,
        body: '<div class="field"><label>新密码</label><input class="input" id="up-pwd" type="password" placeholder="6–128 位" autocomplete="new-password"><span class="hint">保存后该用户所有已登录会话会立即失效，需用新密码重新登录</span></div>',
        footer: '<button type="button" class="btn" data-close>取消</button><button type="button" class="btn btn-primary" id="up-submit">重置密码</button>',
        onMount: function (modalEl, close) {
          modalEl.querySelector('#up-submit').addEventListener('click', async function () {
            var pwd = modalEl.querySelector('#up-pwd').value;
            if (pwd.length < 6) { toast('新密码至少 6 位', 'error'); return; }
            var btn = modalEl.querySelector('#up-submit');
            btn.disabled = true;
            try { await api('POST', '/api/admin/users/' + u.id + '/password', { new_password: pwd }); close(); toast('密码已重置', 'success'); }
            catch (e) { toast(errText(e), 'error'); btn.disabled = false; }
          });
        }
      });
    }

    async function load() {
      try {
        var d = await api('GET', '/api/admin/users' + (q ? '?q=' + encodeURIComponent(q) : ''));
        items = d.items || [];
        paint();
      } catch (e) { el.innerHTML = '<div class="card"><div class="table-empty">' + esc(errText(e)) + '</div></div>'; }
    }
    load();
  };

  // ================================================================ 模型管理
  AdminViews.adminModels = async function (el) {
    var state = { mode: 'all', whitelist: [], cache: [], cache_at: 0 };

    function render() {
      var ids = state.cache.map(function (m) { return m.id; });
      var chips = ids.length
        ? ids.map(function (id) {
            var on = state.whitelist.indexOf(id) !== -1;
            return '<button type="button" class="chip ' + (on ? 'on' : '') + '" data-mchip="' + esc(id) + '">' + esc(id) + '</button>';
          }).join('')
        : '<span class="small muted">暂无已同步模型：先点上方「从 Oxygen 号池 同步模型」，或在右侧手动输入模型 ID</span>';
      el.innerHTML =
        '<div class="stack">' +
          '<div class="card">' +
            '<div class="card-head"><div><h3 class="card-title">' + icon('cube', 17) + '模型清单</h3>' +
              '<div class="card-sub">已同步 ' + state.cache.length + ' 个模型' + (state.cache_at ? ' · 同步于 ' + esc(fmtTime(state.cache_at)) : ' · 尚未同步') + '</div></div>' +
              '<button type="button" class="btn btn-primary btn-sm" id="am-sync">' + icon('refresh', 14) + '从 Oxygen 号池 同步模型</button></div>' +
            '<div class="info-box">同步会通过上游网关 <span class="mono">/v1/models</span>（没有令牌时退回面板模型中心）拉取清单，仅更新缓存，不会改动 Oxygen 号池 配置。</div>' +
          '</div>' +
          '<div class="card">' +
            '<div class="card-head"><h3 class="card-title">' + icon('shield', 17) + '开放范围</h3></div>' +
            '<div class="field mb-16"><label>模式</label>' +
              '<div class="row wrap" style="gap:18px">' +
                '<label class="check"><input type="radio" name="am-mode" value="all" ' + (state.mode === 'all' ? 'checked' : '') + '> 全部模型（不限制，放行任意模型名）</label>' +
                '<label class="check"><input type="radio" name="am-mode" value="whitelist" ' + (state.mode === 'whitelist' ? 'checked' : '') + '> 白名单模式（只允许下列模型）</label>' +
              '</div></div>' +
            '<div class="form-grid">' +
              '<div class="field"><label>点击切换白名单模型</label><div class="chips" id="am-chips">' + chips + '</div></div>' +
              '<div class="field"><label>白名单模型 ID（每行一个）</label><textarea class="textarea mono" id="am-textarea" placeholder="每行一个模型 ID">' + esc(state.whitelist.join('\n')) + '</textarea><span class="hint">切到白名单模式时至少填一个；可手动补充清单里没有的模型 ID</span></div>' +
            '</div>' +
            '<div class="row mt-16"><button type="button" class="btn btn-primary" id="am-save">' + icon('check', 15) + '保存设置</button></div>' +
          '</div>' +
        '</div>';

      var ta = el.querySelector('#am-textarea');
      var chipsEl = el.querySelector('#am-chips');

      function readWhitelist() {
        return ta.value.split(/[\n,]/).map(function (s) { return s.trim(); }).filter(function (s, i, arr) { return s && arr.indexOf(s) === i; });
      }
      function syncChips() {
        var cur = readWhitelist();
        chipsEl.querySelectorAll('[data-mchip]').forEach(function (c) {
          c.classList.toggle('on', cur.indexOf(c.getAttribute('data-mchip')) !== -1);
        });
      }
      ta.addEventListener('input', syncChips);
      chipsEl.addEventListener('click', function (e) {
        var c = e.target.closest('[data-mchip]');
        if (!c) return;
        var id = c.getAttribute('data-mchip');
        var cur = readWhitelist();
        var idx = cur.indexOf(id);
        if (idx === -1) cur.push(id); else cur.splice(idx, 1);
        ta.value = cur.join('\n');
        syncChips();
      });

      el.querySelector('#am-sync').addEventListener('click', async function () {
        var b = el.querySelector('#am-sync');
        b.disabled = true; b.innerHTML = '<span class="spinner" style="width:13px;height:13px"></span>同步中…';
        try {
          var r = await api('POST', '/api/admin/integration/sync-models');
          toast('已同步 ' + r.count + ' 个模型（来源：' + (r.source === 'gateway' ? '上游网关' : '模型中心') + '）', 'success');
          await load();
        } catch (e) {
          toast(errText(e), 'error', 5000);
          b.disabled = false; b.innerHTML = icon('refresh', 14) + '从 Oxygen 号池 同步模型';
        }
      });

      el.querySelector('#am-save').addEventListener('click', async function () {
        var mode = el.querySelector('input[name="am-mode"]:checked').value;
        var wl = readWhitelist();
        if (mode === 'whitelist' && !wl.length) { toast('白名单模式至少需要填写一个模型 ID', 'error'); return; }
        var b = el.querySelector('#am-save');
        b.disabled = true; b.textContent = '保存中…';
        try {
          await api('PUT', '/api/admin/models', { mode: mode, whitelist: wl });
          toast('模型开放设置已保存', 'success');
          state.mode = mode; state.whitelist = wl;
          render();
        } catch (e) { toast(errText(e), 'error'); b.disabled = false; b.innerHTML = icon('check', 15) + '保存设置'; }
      });
    }

    async function load() {
      try {
        var d = await api('GET', '/api/admin/models');
        state = { mode: d.mode || 'all', whitelist: d.whitelist || [], cache: d.cache || [], cache_at: d.cache_at || 0 };
        render();
      } catch (e) { renderError(el, e); }
    }
    el.innerHTML = loadingHtml('加载模型设置…');
    load();
  };

  // ================================================================ 全部日志
  AdminViews.adminLogs = async function (el) {
    var state = { page: 1, pageSize: 25, username: '', token_id: '', model: '', status: '' };
    el.innerHTML =
      '<div class="card flush">' +
        '<div class="filters">' +
          '<div class="field"><label>用户名</label><input class="input" id="af-user" placeholder="用户名关键词"></div>' +
          '<div class="field"><label>模型</label><input class="input" id="af-model" placeholder="模型 ID 关键词"></div>' +
          '<div class="field"><label>状态</label><select class="select" id="af-status"><option value="">全部</option><option value="ok">成功（2xx/3xx）</option><option value="error">失败（4xx/5xx）</option></select></div>' +
          '<div class="field"><label>&nbsp;</label><div class="row"><button type="button" class="btn btn-primary btn-sm" id="af-go" style="height:34px">' + icon('search', 14) + '查询</button><button type="button" class="btn btn-sm" id="af-reset" style="height:34px">重置</button></div></div>' +
        '</div>' +
        '<div id="alog-body">' + loadingHtml('加载日志…') + '</div>' +
      '</div>';

    var bodyEl = el.querySelector('#alog-body');
    async function load() {
      bodyEl.innerHTML = loadingHtml('加载日志…');
      var qs = new URLSearchParams();
      qs.set('page', state.page); qs.set('page_size', state.pageSize);
      if (state.username) qs.set('username', state.username);
      if (state.model) qs.set('model', state.model);
      if (state.status) qs.set('status', state.status);
      var d;
      try { d = await api('GET', '/api/admin/logs?' + qs.toString()); }
      catch (e) { bodyEl.innerHTML = '<div class="table-empty">' + esc(errText(e)) + '</div>'; return; }
      var items = d.items || [];
      bodyEl.innerHTML =
        (items.length
          ? '<div class="table-wrap"><table class="tbl"><thead>' + LH.logHeadHtml(true) + '</thead><tbody>' + LH.logRowsHtml(items, true) + '</tbody></table></div>'
          : '<div class="table-empty">暂无符合条件的调用记录</div>') +
        LH.paginationHtml(d.page, d.page_size, d.total);
      LH.bindPagination(bodyEl, state, load);
    }
    function readFilters() {
      state.username = el.querySelector('#af-user').value.trim();
      state.model = el.querySelector('#af-model').value.trim();
      state.status = el.querySelector('#af-status').value;
      state.page = 1;
    }
    el.querySelector('#af-go').addEventListener('click', function () { readFilters(); load(); });
    el.querySelector('#af-reset').addEventListener('click', function () {
      el.querySelector('#af-user').value = ''; el.querySelector('#af-model').value = ''; el.querySelector('#af-status').value = '';
      state.username = ''; state.model = ''; state.status = ''; state.page = 1; load();
    });
    el.querySelector('#af-model').addEventListener('keydown', function (e) { if (e.key === 'Enter') { readFilters(); load(); } });
    load();
  };

  // ================================================================ 联动设置
  AdminViews.integration = async function (el) {
    el.innerHTML = loadingHtml('读取联动状态…');

    async function load() {
      var st, pool = null, poolErr = '';
      try { st = await api('GET', '/api/admin/integration'); } catch (e) { renderError(el, e); return; }
      try { pool = await api('GET', '/api/admin/manager-accounts'); } catch (e) { poolErr = errText(e); }

      var connBadge = st.connected ? badge('已连接', 'ok') : badge('未连接', st.health && st.health.ok ? 'warn' : 'err');
      var linkedRows = (st.linked || []).map(function (l) {
        return '<tr>' +
          '<td class="nowrap">#' + l.token_id + ' <b>' + esc(l.name) + '</b>' + (l.enabled ? '' : ' ' + badge('已停用', 'muted')) + '</td>' +
          '<td class="nowrap">' + esc(l.username || '—') + '</td>' +
          '<td class="nowrap mono small">#' + esc(l.manager_key_id) + '</td>' +
          '<td class="mono small">' + esc(l.manager_key_name) + '</td>' +
          '<td>' + (l.has_plain ? badge('正常', 'ok') : badge('缺少明文', 'warn')) + '</td>' +
        '</tr>';
      }).join('');

      var poolHtml;
      if (pool) {
        var rows = (pool.accounts || []).map(function (a) {
          var stt = '';
          if (a.needs_relogin) stt += badge('需重登', 'err');
          if (a.is_expired) stt += ' ' + badge('已过期', 'warn');
          if (a.disabled) stt += ' ' + badge('已停用', 'muted');
          if (a.cooling) stt += ' ' + badge('冷却中', 'warn');
          if (!stt) stt = badge('正常', 'ok');
          return '<tr><td><b>' + esc(a.nickname) + '</b><div class="small muted mono">' + esc(a.uid_masked) + '</div></td>' +
            '<td class="small muted">' + esc(a.realm || 'cn') + '</td>' +
            '<td class="right"><b>' + (a.credits == null ? '—' : fmtNum(a.credits)) + '</b></td><td>' + stt + '</td></tr>';
        }).join('');
        poolHtml =
          '<div class="row between wrap mb-12"><div><div class="label">上游号池总积分</div><div style="font-size:26px;font-weight:700">' + fmtNum(pool.total_credits) + '</div>' +
          '<div class="small muted">' + pool.count + ' 个账号 · 已同步到积分 ' + pool.synced + ' 个</div></div>' +
          '<button type="button" class="btn btn-sm" id="in-refresh-pool">' + icon('refresh', 14) + '刷新号池积分</button></div>' +
          (rows ? '<div class="table-wrap"><table class="tbl"><thead><tr><th>账号</th><th>版本</th><th class="right">积分余额</th><th>状态</th></tr></thead><tbody>' + rows + '</tbody></table></div>'
                : '<div class="table-empty">号池里还没有账号</div>');
      } else {
        poolHtml = '<div class="info-box warn">读取上游号池失败：' + esc(poolErr) + '</div>';
      }

      el.innerHTML =
        '<div class="stack">' +
          '<div class="card">' +
            '<div class="card-head"><div><h3 class="card-title">' + icon('plug', 17) + 'Oxygen 号池 联动状态</h3>' +
              '<div class="card-sub">' + esc(st.detail) + '</div></div>' + connBadge + '</div>' +
            '<div class="kv">' +
              '<dt>上游地址</dt><dd class="mono">' + esc(st.manager_base_url) + '</dd>' +
              '<dt>管理员账号</dt><dd>' + esc(st.manager_admin_username) + (st.has_password ? '　' + badge('密码已保存', 'ok') : '　' + badge('未配置密码', 'err')) + '</dd>' +
              '<dt>已联动密钥</dt><dd>' + (st.linked || []).length + ' 把（与中转站令牌一一对应）</dd>' +
              '<dt>模型缓存</dt><dd>' + fmtNum(st.models_count) + ' 个' + (st.models_cache_at ? ' · 同步于 ' + esc(fmtTime(st.models_cache_at)) : ' · 尚未同步') + '</dd>' +
            '</div>' +
            '<div class="row wrap mt-16">' +
              '<button type="button" class="btn btn-sm" id="in-auto">' + icon('zap', 14) + '自动检测本机</button>' +
              '<button type="button" class="btn btn-sm" id="in-test">' + icon('check', 14) + '测试连接</button>' +
              '<button type="button" class="btn btn-sm" id="in-sync">' + icon('refresh', 14) + '同步模型</button>' +
            '</div>' +
          '</div>' +

          '<div class="grid-2">' +
            '<div class="card">' +
              '<div class="card-head"><h3 class="card-title">' + icon('sliders', 17) + '连接配置</h3></div>' +
              '<form id="in-form" class="col" style="gap:14px" autocomplete="off">' +
                '<div class="field"><label>Oxygen 号池 地址</label><input class="input mono" id="in-url" placeholder="http://127.0.0.1:7864" value="' + esc(st.manager_base_url) + '"></div>' +
                '<div class="form-grid">' +
                  '<div class="field"><label>管理员用户名</label><input class="input" id="in-user" value="' + esc(st.manager_admin_username) + '"></div>' +
                  '<div class="field"><label>管理员密码</label><input class="input" id="in-pwd" type="password" placeholder="' + (st.has_password ? '已保存 · 留空表示不修改' : '请输入 Oxygen 号池管理员密码') + '" autocomplete="new-password"></div>' +
                '</div>' +
                '<div class="row"><button type="button" class="btn btn-primary" id="in-save">' + icon('link', 15) + '保存并连接</button>' +
                '<span class="small muted">保存前会先验证能否用该管理员登录，失败不会写入</span></div>' +
              '</form>' +
            '</div>' +
            '<div class="card">' +
              '<div class="card-head"><h3 class="card-title">' + icon('info', 17) + '联动做了什么</h3></div>' +
              '<div class="steps">' +
                '<div class="step"><span class="num"></span><div><b>令牌 ↔ 上游密钥</b><span>用户每建一把令牌，后台用管理员身份在 Oxygen 号池 创建同名网关密钥（oxygen#编号-用户-令牌名），并回填映射。</span></div></div>' +
                '<div class="step"><span class="num"></span><div><b>额度同步</b><span>令牌的积分 / Token / 每日额度与启停、过期时间会同步到上游密钥；上游密钥的 used_credit 用量会同步回中转站。</span></div></div>' +
                '<div class="step"><span class="num"></span><div><b>请求转发</b><span>调用方带中转站令牌访问本服务的 /v1/*，由本服务换成上游密钥后转发到 Oxygen 号池网关。</span></div></div>' +
                '<div class="step"><span class="num"></span><div><b>吊销</b><span>删除令牌会同时删除上游密钥，删除用户会吊销其全部上游密钥。</span></div></div>' +
              '</div>' +
              '<div class="info-box mt-16">本机自动检测会尝试：环境变量 RELAY_MANAGER_ADMIN_PASSWORD、同目录 .env 的 WB_ADMIN_PASSWORD、data/initial-admin-password.txt。若你改过 Oxygen 号池管理员密码，请手动填写。</div>' +
            '</div>' +
          '</div>' +

          '<div class="card">' +
            '<div class="card-head"><h3 class="card-title">' + icon('server', 17) + '上游号池 · 每个账号积分</h3></div>' +
            '<div id="in-pool">' + poolHtml + '</div>' +
          '</div>' +

          '<div class="card flush">' +
            '<div class="card-head"><h3 class="card-title">' + icon('key', 17) + '已联动的令牌 ↔ 上游密钥</h3></div>' +
            '<div class="table-wrap" style="margin-top:12px">' +
              ((st.linked || []).length
                ? '<table class="tbl"><thead><tr><th>令牌</th><th>所属用户</th><th>上游密钥 ID</th><th>上游密钥名称</th><th>状态</th></tr></thead><tbody>' + linkedRows + '</tbody></table>'
                : '<div class="table-empty">还没有任何联动记录：用户创建第一把令牌时会自动建立</div>') +
            '</div>' +
          '</div>' +
        '</div>';

      // 绑定事件
      var flash = async function (btn, fn) {
        btn.disabled = true; var old = btn.innerHTML;
        btn.innerHTML = '<span class="spinner" style="width:13px;height:13px"></span>处理中…';
        try { await fn(); } finally { if (document.body.contains(btn)) { btn.disabled = false; btn.innerHTML = old; } }
      };
      el.querySelector('#in-auto').addEventListener('click', function (e) {
        flash(e.currentTarget, async function () {
          try { var r = await api('POST', '/api/admin/integration/auto'); toast(r.message || (r.ok ? '连接成功' : '自动检测未成功'), r.ok ? 'success' : 'error', 5000); }
          catch (err) { toast(errText(err), 'error', 5000); }
          await load();
        });
      });
      el.querySelector('#in-test').addEventListener('click', function (e) {
        flash(e.currentTarget, async function () {
          try { var r = await api('POST', '/api/admin/integration/test'); toast(r.message || (r.ok ? '连接正常' : '连接失败'), r.ok ? 'success' : 'error', 5000); }
          catch (err) { toast(errText(err), 'error', 5000); }
        });
      });
      el.querySelector('#in-sync').addEventListener('click', function (e) {
        flash(e.currentTarget, async function () {
          try { var r = await api('POST', '/api/admin/integration/sync-models'); toast('已同步 ' + r.count + ' 个模型', 'success'); }
          catch (err) { toast(errText(err), 'error', 5000); }
          await load();
        });
      });
      var poolBtn = el.querySelector('#in-refresh-pool');
      if (poolBtn) poolBtn.addEventListener('click', function () { load(); });
      el.querySelector('#in-save').addEventListener('click', async function (e) {
        var btn = e.currentTarget;
        var url = el.querySelector('#in-url').value.trim();
        var user = el.querySelector('#in-user').value.trim();
        var pwd = el.querySelector('#in-pwd').value;
        btn.disabled = true; btn.innerHTML = '<span class="spinner" style="width:13px;height:13px"></span>验证中…';
        try {
          var payload = { manager_base_url: url, manager_admin_username: user };
          if (pwd) payload.manager_admin_password = pwd;
          var r = await api('PUT', '/api/admin/integration', payload);
          toast(r.message || '连接成功', 'success');
          await load();
        } catch (err) {
          toast(errText(err), 'error', 5000);
          btn.disabled = false; btn.innerHTML = icon('link', 15) + '保存并连接';
        }
      });
    }
    await load();
  };

  // ================================================================ 系统设置
  AdminViews.settings = async function (el) {
    el.innerHTML = loadingHtml('加载设置…');
    var s;
    try { s = await api('GET', '/api/admin/settings'); } catch (e) { renderError(el, e); return; }
    el.innerHTML =
      '<div class="stack">' +
        '<div class="card">' +
          '<div class="card-head"><h3 class="card-title">' + icon('sliders', 17) + '站点设置</h3></div>' +
          '<form id="set-form" class="col" style="gap:14px" autocomplete="off">' +
            '<div class="form-grid">' +
              '<div class="field"><label>站点名称</label><input class="input" id="st-name" maxlength="40" value="' + esc(s.site_name) + '"></div>' +
              '<div class="field"><label>对外访问地址（可选）</label><input class="input mono" id="st-url" placeholder="例如 https://api.example.com" value="' + esc(s.relay_public_url) + '"><span class="hint">用于页面展示 Base URL 与 curl 示例；留空则取当前浏览器地址</span></div>' +
            '</div>' +
            '<div class="field"><label>公告（登录页与页头展示）</label><textarea class="textarea" id="st-ann" maxlength="500" placeholder="例如：本周额度调整通知…">' + esc(s.announcement) + '</textarea></div>' +
            '<label class="check"><input type="checkbox" id="st-reg" ' + (s.registration_open ? 'checked' : '') + '> 开放注册（仍必须持有有效邀请码）</label>' +
            '<div class="row"><button type="button" class="btn btn-primary" id="st-save">' + icon('check', 15) + '保存设置</button></div>' +
          '</form>' +
        '</div>' +
        '<div class="card">' +
          '<div class="card-head"><h3 class="card-title">' + icon('shield', 17) + '修改我的密码</h3></div>' +
          '<form id="pwd-form" class="form-grid" autocomplete="off">' +
            '<div class="field full"><label>当前密码</label><input class="input" id="pw-old" type="password" autocomplete="current-password"></div>' +
            '<div class="field"><label>新密码</label><input class="input" id="pw-new" type="password" placeholder="6–128 位" autocomplete="new-password"></div>' +
            '<div class="field"><label>确认新密码</label><input class="input" id="pw-new2" type="password" autocomplete="new-password"></div>' +
            '<div class="field full"><div class="row"><button type="button" class="btn" id="pw-save">修改密码</button><span class="small muted">修改后其他设备上的登录会话会失效</span></div></div>' +
          '</form>' +
        '</div>' +
      '</div>';

    el.querySelector('#st-save').addEventListener('click', async function (e) {
      var btn = e.currentTarget;
      var payload = {
        site_name: el.querySelector('#st-name').value.trim(),
        announcement: el.querySelector('#st-ann').value.trim(),
        registration_open: el.querySelector('#st-reg').checked,
        relay_public_url: el.querySelector('#st-url').value.trim()
      };
      if (!payload.site_name) { toast('站点名称不能为空', 'error'); return; }
      btn.disabled = true; btn.textContent = '保存中…';
      try {
        await api('PUT', '/api/admin/settings', payload);
        toast('设置已保存', 'success');
        try { App.state.meta = await api('GET', '/api/meta'); } catch (e2) {}
        if (typeof window.applyBrand === 'function') window.applyBrand();
      } catch (err) { toast(errText(err), 'error'); }
      btn.disabled = false; btn.innerHTML = icon('check', 15) + '保存设置';
    });

    el.querySelector('#pw-save').addEventListener('click', async function (e) {
      var btn = e.currentTarget;
      var oldP = el.querySelector('#pw-old').value, n1 = el.querySelector('#pw-new').value, n2 = el.querySelector('#pw-new2').value;
      if (!oldP) { toast('请输入当前密码', 'error'); return; }
      if (n1.length < 6) { toast('新密码至少 6 位', 'error'); return; }
      if (n1 !== n2) { toast('两次输入的新密码不一致', 'error'); return; }
      btn.disabled = true;
      try {
        await api('POST', '/api/auth/password', { old_password: oldP, new_password: n1 });
        toast('密码已修改', 'success');
        el.querySelector('#pw-old').value = ''; el.querySelector('#pw-new').value = ''; el.querySelector('#pw-new2').value = '';
      } catch (err) { toast(errText(err), 'error'); }
      btn.disabled = false;
    });
  };

  window.AdminViews = AdminViews;
})();
