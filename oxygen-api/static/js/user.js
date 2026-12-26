/* 用户侧页面：概览 / 令牌 / 模型 / 日志 / 文档 */
(function () {
  'use strict';
  var UserViews = {};

  // ------------------------------------------------------------ 小工具
  function statusBadge(code) {
    var ok = Number(code) >= 200 && Number(code) < 400;
    return '<span class="badge ' + (ok ? 'ok' : 'err') + '">' + esc(code) + '</span>';
  }
  function quotaRow(label, used, limit, unit, usedFmt) {
    var hasLimit = Number(limit) > 0;
    var p = hasLimit ? pct(used, limit) : 0;
    var usedTxt = usedFmt ? usedFmt(used) : fmtNum(used);
    var limitTxt = hasLimit ? (usedFmt ? usedFmt(limit) : fmtNum(limit)) : '不限';
    return '<div class="quota-row">' +
      '<div class="q-top"><span>' + esc(label) + '</span><span><b>' + usedTxt + '</b> / ' + limitTxt + (unit ? ' ' + esc(unit) : '') + '</span></div>' +
      (hasLimit ? '<div class="progress ' + quotaClass(used, limit) + '"><i style="width:' + p.toFixed(1) + '%"></i></div>' : '') +
      '</div>';
  }
  function logRowsHtml(items, showUser) {
    return items.map(function (l) {
      var ok = Number(l.status) >= 200 && Number(l.status) < 400;
      return '<tr>' +
        '<td class="nowrap small muted">' + esc(fmtTime(l.ts)) + '</td>' +
        (showUser ? '<td class="nowrap">' + esc(l.username || '—') + '</td>' : '') +
        '<td class="nowrap">' + esc(l.token_name || ('#' + (l.token_id || '—'))) + '</td>' +
        '<td><div class="mono" style="font-size:12.5px">' + esc(l.model || '—') + '</div>' +
          (l.error && !ok ? '<div class="small muted" title="' + esc(l.error) + '" style="max-width:260px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">' + esc(l.error) + '</div>' : '') +
          '<div class="small muted mono" style="opacity:.55">' + esc(l.endpoint || '') + '</div></td>' +
        '<td class="nowrap">' + statusBadge(l.status) + '</td>' +
        '<td class="nowrap small">' + esc(fmtMs(l.first_token_ms || l.latency_ms)) + '</td>' +
        '<td class="nowrap small">' + (Number(l.prompt_tokens) || Number(l.completion_tokens) ? (fmtNum(l.prompt_tokens) + ' / ' + fmtNum(l.completion_tokens)) : '<span class="muted">—</span>') + '<div class="muted" style="opacity:.7">合计 ' + fmtNum(l.total_tokens) + '</div></td>' +
        '<td class="nowrap small">' + esc(fmtCredit(l.credit)) + '</td>' +
        '<td class="nowrap small muted mono">' + esc(l.ip || '—') + '</td>' +
      '</tr>';
    }).join('');
  }
  function logHeadHtml(showUser) {
    return '<tr>' +
      '<th>时间</th>' + (showUser ? '<th>用户</th>' : '') +
      '<th>令牌</th><th>模型 / 接口</th><th>状态</th><th>耗时</th><th>Token（入 / 出）</th><th>积分</th><th>来源 IP</th>' +
    '</tr>';
  }
  function paginationHtml(page, pageSize, total) {
    var pages = Math.max(1, Math.ceil(total / pageSize));
    return '<div class="pagination">' +
      '<span>共 ' + fmtNum(total) + ' 条 · 第 ' + page + ' / ' + pages + ' 页</span>' +
      '<div class="pages">' +
        '<button type="button" class="btn btn-sm" data-page="prev" ' + (page <= 1 ? 'disabled' : '') + '>' + icon('chevL', 14) + ' 上一页</button>' +
        '<button type="button" class="btn btn-sm" data-page="next" ' + (page >= pages ? 'disabled' : '') + '>下一页 ' + icon('chevR', 14) + '</button>' +
      '</div></div>';
  }
  function bindPagination(root, state, reload) {
    var prev = root.querySelector('[data-page=prev]'), next = root.querySelector('[data-page=next]');
    if (prev) prev.addEventListener('click', function () { if (state.page > 1) { state.page--; reload(); } });
    if (next) next.addEventListener('click', function () { state.page++; reload(); });
  }
  function emptyBlock(iconName, title, desc) {
    return '<div class="empty"><div class="e-ic">' + icon(iconName, 22) + '</div><b>' + esc(title) + '</b><span>' + esc(desc || '') + '</span></div>';
  }

  // ================================================================ 概览
  UserViews.dashboard = async function (el) {
    el.innerHTML = loadingHtml('加载概览…');
    var d;
    try { d = await api('GET', '/api/dashboard'); } catch (e) { renderError(el, e); return; }
    var p = d.profile;
    var creditLimitTxt = p.quota_credit > 0 ? fmtCredit(p.quota_credit) : '不限';
    var remainCredit = p.quota_credit > 0 ? fmtCredit(Math.max(0, p.quota_credit - p.used_credit)) : '不限';
    var tokenLimitTxt = p.quota_tokens > 0 ? fmtNum(p.quota_tokens) : '不限';
    var remainTokens = p.quota_tokens > 0 ? fmtNum(Math.max(0, p.quota_tokens - p.used_tokens)) : '不限';
    var base = d.base_url ? (String(d.base_url).replace(/\/+$/, '') + '/v1') : apiBase();

    function stat(ic, label, value, small, sub, progressHtml) {
      return '<div class="stat">' +
        '<div class="s-top"><span class="s-label">' + esc(label) + '</span><span class="s-icon">' + icon(ic, 16) + '</span></div>' +
        '<div class="s-value">' + value + (small ? '<small>' + small + '</small>' : '') + '</div>' +
        (sub ? '<div class="s-sub">' + sub + '</div>' : '') +
        (progressHtml || '') +
      '</div>';
    }

    var html =
      '<div class="stat-grid">' +
        stat('wallet', '已用积分', esc(fmtCredit(p.used_credit)), '<small>/ ' + esc(creditLimitTxt) + '</small>',
          '剩余积分：<b>' + esc(remainCredit) + '</b>',
          p.quota_credit > 0 ? '<div class="progress ' + quotaClass(p.used_credit, p.quota_credit) + '"><i style="width:' + pct(p.used_credit, p.quota_credit).toFixed(1) + '%"></i></div>' : '') +
        stat('activity', '已用 Token', esc(fmtNum(p.used_tokens)), '<small>/ ' + esc(tokenLimitTxt) + '</small>',
          '剩余 Token：<b>' + esc(remainTokens) + '</b>',
          p.quota_tokens > 0 ? '<div class="progress ' + quotaClass(p.used_tokens, p.quota_tokens) + '"><i style="width:' + pct(p.used_tokens, p.quota_tokens).toFixed(1) + '%"></i></div>' : '') +
        stat('zap', '今日调用', esc(fmtNum(p.today_requests)), '<small>次</small>',
          '今日消耗 Token ' + fmtNum(p.today_tokens) + ' · 积分 ' + fmtCredit(p.today_credit)) +
        stat('key', '我的令牌', esc(fmtNum(p.active_token_count)), '<small>/ ' + fmtNum(p.token_count) + ' 启用</small>',
          '当前可用模型 <b>' + fmtNum(d.models_count) + '</b> 个') +
      '</div>' +

      '<div class="grid-2">' +
        '<div class="stack">' +
          '<div class="card">' +
            '<div class="card-head"><div><h3 class="card-title">' + icon('activity', 17) + '近 7 天用量</h3>' +
              '<div class="card-sub">按天统计的 Token 消耗（鼠标悬停查看请求数与积分）</div></div>' +
              '<div class="chart-legend"><span><i style="background:linear-gradient(#6ea0ff,#37d3f5)"></i>Token 用量</span></div></div>' +
            '<div class="chart">' + barChart(d.series) + '</div>' +
          '</div>' +
          '<div class="card flush">' +
            '<div class="card-head"><h3 class="card-title">' + icon('list', 17) + '最近调用</h3>' +
              '<button type="button" class="btn btn-sm btn-ghost" data-go="#/logs">查看全部 ' + icon('chevR', 13) + '</button></div>' +
            '<div class="table-wrap" style="margin-top:12px">' +
              (d.recent_logs.length
                ? '<table class="tbl"><thead>' + logHeadHtml(false) + '</thead><tbody>' + logRowsHtml(d.recent_logs, false) + '</tbody></table>'
                : emptyBlock('activity', '还没有调用记录', '创建令牌后，用任意 OpenAI 兼容客户端调用一次就会出现在这里')) +
            '</div>' +
          '</div>' +
        '</div>' +

        '<div class="stack">' +
          '<div class="card">' +
            '<div class="card-head"><h3 class="card-title">' + icon('shield', 17) + '账户额度</h3></div>' +
            '<div class="col" style="gap:14px">' +
              quotaRow('积分额度', p.used_credit, p.quota_credit, '', fmtCredit) +
              quotaRow('Token 额度', p.used_tokens, p.quota_tokens) +
              quotaRow('每日 Token 额度（今日）', p.today_tokens, p.daily_quota) +
            '</div>' +
            '<div class="info-box mt-16">额度为 0 或显示「不限」表示该维度不限额，仅受其他维度约束。积分消耗每笔调用完成后实时入账，每日额度按自然日 0 点重置。</div>' +
          '</div>' +
          '<div class="card">' +
            '<div class="card-head"><h3 class="card-title">' + icon('plug', 17) + '快速接入</h3>' +
              '<button type="button" class="btn btn-sm" data-go="#/docs">接入文档</button></div>' +
            '<div class="label mb-12">Base URL</div>' +
            '<div class="token-cell" style="width:100%;justify-content:space-between">' + esc(base) + copyButtonHtml(base, 'Base URL 已复制') + '</div>' +
            '<pre class="code sm mt-12">curl ' + esc(base) + '/chat/completions \\\n  -H "Authorization: Bearer 你的令牌" \\\n  -H "Content-Type: application/json" \\\n  -d \'{"model":"模型ID","messages":[{"role":"user","content":"你好"}]}\'</pre>' +
          '</div>' +
        '</div>' +
      '</div>';

    el.innerHTML = html;
    $$('[data-go]', el).forEach(function (b) {
      b.addEventListener('click', function () { navigate(b.getAttribute('data-go')); });
    });
  };

  // ================================================================ 令牌
  function tokenCardHtml(t) {
    var expired = t.expires_at && Number(t.expires_at) * 1000 <= Date.now();
    var stateBadge = !t.enabled ? '<span class="badge muted">已停用</span>'
      : (expired ? '<span class="badge warn">已过期</span>' : '<span class="badge ok">启用中</span>');
    var modelsTxt = t.models && t.models.length ? (t.models.length + ' 个限定模型') : '不限模型';
    return '<div class="token-card ' + (t.enabled && !expired ? '' : 'disabled') + '">' +
      '<div class="tok-head">' +
        '<div class="tok-name">' + icon('key', 16) + '<span>' + esc(t.name) + '</span>' + stateBadge + '</div>' +
        '<div class="small muted nowrap">#' + t.id + '</div>' +
      '</div>' +
      '<div class="row wrap" style="gap:8px">' +
        '<span class="token-cell">' + esc(t.masked) + '<button type="button" class="copy-btn" data-reveal="' + t.id + '" title="复制完整令牌">' + icon('copy', 14) + '</button></span>' +
      '</div>' +
      '<div class="col" style="gap:10px">' +
        quotaRow('积分额度', t.used_credit, t.quota_credit, '', fmtCredit) +
        quotaRow('Token 额度', t.used_tokens, t.quota_tokens) +
        (Number(t.daily_quota) > 0 ? quotaRow('今日 Token 额度', t.today_tokens, t.daily_quota) : '') +
      '</div>' +
      '<div class="tok-meta">' +
        '<span>' + icon('chat', 13) + ' 模型：' + esc(modelsTxt) + '</span>' +
        '<span>' + icon('clock', 13) + ' 过期：' + esc(t.expires_at ? fmtDate(t.expires_at) : '永不过期') + '</span>' +
        '<span>' + icon('activity', 13) + ' 调用 ' + fmtNum(t.request_count) + ' 次</span>' +
        '<span>最近使用：' + esc(t.last_used_at ? fmtTime(t.last_used_at) : '从未') + '</span>' +
        '<span>创建：' + esc(fmtDate(t.created_at)) + '</span>' +
      '</div>' +
      '<div class="tok-actions">' +
        '<button type="button" class="btn btn-sm" data-edit="' + t.id + '">' + icon('edit', 14) + '编辑</button>' +
        '<button type="button" class="btn btn-sm" data-toggle="' + t.id + '">' + icon('power', 14) + (t.enabled ? '停用' : '启用') + '</button>' +
        '<button type="button" class="btn btn-sm btn-danger" data-del="' + t.id + '">' + icon('trash', 14) + '删除</button>' +
      '</div>' +
    '</div>';
  }

  function showTokenResult(token, name) {
    var base = apiBase();
    openModal({
      title: '令牌创建成功',
      width: 580,
      body:
        '<p class="confirm-text" style="margin-bottom:12px">请妥善保存令牌「<b>' + esc(name) + '</b>」。之后仍可在令牌卡片上点复制图标再次查看。</p>' +
        '<div class="reveal-box"><code>' + esc(token) + '</code>' + copyButtonHtml(token, '令牌已复制') + '</div>' +
        '<pre class="code sm mt-12">curl ' + esc(base) + '/chat/completions \\\n  -H "Authorization: Bearer ' + esc(token) + '" \\\n  -H "Content-Type: application/json" \\\n  -d \'{"model":"模型ID","messages":[{"role":"user","content":"你好"}]}\'</pre>' +
        '<div class="info-box mt-12">令牌已创建并立即生效。之后可在令牌卡片上随时编辑额度、限制模型、停用或删除；删除后使用该令牌的客户端会立即失效。</div>',
      footer: '<button type="button" class="btn btn-primary" data-close>我已保存</button>'
    });
  }

  function openTokenModal(existing, models, onSaved) {
    var isEdit = !!existing;
    var selected = (existing && existing.models ? existing.models.slice() : []);
    var allModels = models || [];
    var modelChips = allModels.map(function (m) {
      return '<button type="button" class="chip ' + (selected.indexOf(m.id) !== -1 ? 'on' : '') + '" data-chip="' + esc(m.id) + '">' + esc(m.id) + '</button>';
    }).join('');
    var body =
      '<form id="token-form" class="col" style="gap:14px" autocomplete="off">' +
        '<div class="field"><label>令牌名称</label><input class="input" id="tk-name" maxlength="32" placeholder="例如：我的电脑 / 测试用" value="' + esc(isEdit ? existing.name : '') + '" required></div>' +
        '<div class="form-grid">' +
          '<div class="field"><label>积分额度</label><input class="input" id="tk-credit" type="number" min="0" step="0.0001" value="' + esc(isEdit ? existing.quota_credit : 0) + '"><span class="hint">消耗上限，0 = 不限</span></div>' +
          '<div class="field"><label>Token 额度</label><input class="input" id="tk-tokens" type="number" min="0" step="1" value="' + esc(isEdit ? existing.quota_tokens : 0) + '"><span class="hint">累计 Token 上限，0 = 不限</span></div>' +
          '<div class="field"><label>每日 Token 上限</label><input class="input" id="tk-daily" type="number" min="0" step="1" value="' + esc(isEdit ? existing.daily_quota : 0) + '"><span class="hint">每天 0 点重置，0 = 不限</span></div>' +
          '<div class="field"><label>过期时间（可选）</label><input class="input" id="tk-exp" type="datetime-local" value="' + esc(isEdit ? tsToLocalInput(existing.expires_at) : '') + '"><span class="hint">留空 = 永不过期</span></div>' +
        '</div>' +
        '<div class="field"><label>限制模型（不选 = 使用全部可用模型）</label>' +
          (allModels.length
            ? '<div class="chips selectable" id="tk-models">' + modelChips + '</div>'
            : '<div class="info-box">当前站点还没有开放模型清单。不选模型时默认放行所有已开放模型。</div><div class="chips selectable hidden" id="tk-models"></div>') +
        '</div>' +
      '</form>';
    var footer =
      '<button type="button" class="btn" data-close>取消</button>' +
      '<button type="button" class="btn btn-primary" id="tk-submit">' + (isEdit ? '保存修改' : '创建令牌') + '</button>';

    var m = openModal({
      title: isEdit ? '编辑令牌' : '新建令牌',
      width: 600,
      body: body,
      footer: footer,
      onMount: function (modalEl, close) {
        var chipsEl = modalEl.querySelector('#tk-models');
        if (chipsEl) {
          chipsEl.addEventListener('click', function (e) {
            var c = e.target.closest('[data-chip]');
            if (!c) return;
            c.classList.toggle('on');
          });
        }
        modalEl.querySelector('#tk-submit').addEventListener('click', async function () {
          var form = modalEl.querySelector('#token-form');
          var name = form.querySelector('#tk-name').value.trim();
          if (!name) { toast('请填写令牌名称', 'error'); return; }
          var picked = [];
          modalEl.querySelectorAll('#tk-models .chip.on').forEach(function (c) { picked.push(c.getAttribute('data-chip')); });
          var payload = {
            name: name,
            quota_credit: toNum(form.querySelector('#tk-credit').value, 0),
            quota_tokens: Math.floor(toNum(form.querySelector('#tk-tokens').value, 0)),
            daily_quota: Math.floor(toNum(form.querySelector('#tk-daily').value, 0)),
            expires_at: localInputToTs(form.querySelector('#tk-exp').value),
            models: picked
          };
          var btn = modalEl.querySelector('#tk-submit');
          btn.disabled = true; btn.textContent = isEdit ? '保存中…' : '创建中…';
          try {
            if (isEdit) {
              var res = await api('PATCH', '/api/tokens/' + existing.id, payload);
              close();
              if (res.warning) toast(res.warning, 'error', 5000);
              else toast('令牌已更新', 'success');
            } else {
              var created = await api('POST', '/api/tokens', payload);
              close();
              showTokenResult(created.token, created.item.name);
            }
            onSaved();
          } catch (err) {
            toast(err.message || '操作失败', 'error', 5000);
            btn.disabled = false; btn.textContent = isEdit ? '保存修改' : '创建令牌';
          }
        });
      }
    });
    return m;
  }

  UserViews.tokens = async function (el) {
    el.innerHTML = loadingHtml('加载令牌…');
    var data, modelsRes;
    try {
      var results = await Promise.all([api('GET', '/api/tokens'), api('GET', '/api/models')]);
      data = results[0]; modelsRes = results[1];
    } catch (e) { renderError(el, e); return; }
    var items = data.items || [];
    var models = modelsRes.items || [];
    var base = apiBase();

    function paint() {
      el.innerHTML =
        '<div class="row between wrap mb-16" style="gap:12px">' +
          '<div class="info-box grow"><b>接入地址：</b><span class="mono">' + esc(base) + '</span>　请求头：<span class="mono">Authorization: Bearer 你的令牌</span></div>' +
          '<button type="button" class="btn btn-primary" id="new-token">' + icon('plus', 16) + '新建令牌</button>' +
        '</div>' +
        (items.length
          ? '<div class="grid-3">' + items.map(tokenCardHtml).join('') + '</div>'
          : '<div class="card">' + emptyBlock('key', '还没有令牌', '点击右上角「新建令牌」，创建后即可用 sk- 令牌调用 OpenAI 兼容接口') + '</div>');

      var nb = el.querySelector('#new-token');
      if (nb) nb.addEventListener('click', function () { openTokenModal(null, models, load); });

      el.querySelectorAll('[data-reveal]').forEach(function (b) {
        b.addEventListener('click', async function () {
          try {
            var r = await api('POST', '/api/tokens/' + b.getAttribute('data-reveal') + '/reveal');
            await copyText(r.token, '完整令牌已复制');
          } catch (e) { toast(e.message || '获取令牌失败', 'error'); }
        });
      });
      el.querySelectorAll('[data-edit]').forEach(function (b) {
        b.addEventListener('click', function () {
          var t = items.filter(function (x) { return String(x.id) === b.getAttribute('data-edit'); })[0];
          if (t) openTokenModal(t, models, load);
        });
      });
      el.querySelectorAll('[data-toggle]').forEach(function (b) {
        b.addEventListener('click', async function () {
          var t = items.filter(function (x) { return String(x.id) === b.getAttribute('data-toggle'); })[0];
          if (!t) return;
          b.disabled = true;
          try {
            var r = await api('PATCH', '/api/tokens/' + t.id, { enabled: !t.enabled });
            if (r.warning) toast(r.warning, 'error', 5000); else toast(t.enabled ? '令牌已停用' : '令牌已启用', 'success');
            load();
          } catch (e) { toast(e.message || '操作失败', 'error'); b.disabled = false; }
        });
      });
      el.querySelectorAll('[data-del]').forEach(function (b) {
        b.addEventListener('click', async function () {
          var t = items.filter(function (x) { return String(x.id) === b.getAttribute('data-del'); })[0];
          if (!t) return;
          var ok = await confirmDialog('删除令牌', '确定删除令牌「' + t.name + '」吗？\n删除后使用该令牌的客户端会立即失效，此操作不可恢复。', { okText: '删除' });
          if (!ok) return;
          try {
            await api('DELETE', '/api/tokens/' + t.id);
            toast('令牌已删除', 'success');
            load();
          } catch (e) { toast(e.message || '删除失败', 'error'); }
        });
      });
    }

    async function load() {
      try {
        var results = await Promise.all([api('GET', '/api/tokens'), api('GET', '/api/models')]);
        items = results[0].items || [];
        models = results[1].items || [];
        paint();
      } catch (e) { renderError(el, e); }
    }
    paint();
  };

  // ================================================================ 模型列表
  UserViews.models = async function (el) {
    el.innerHTML = loadingHtml('加载模型…');
    var d;
    try { d = await api('GET', '/api/models'); } catch (e) { renderError(el, e); return; }
    var items = d.items || [];
    var base = apiBase();
    var html =
      '<div class="info-box mb-16"><b>接入地址：</b><span class="mono">' + esc(base) + '</span>　' +
        (d.mode === 'whitelist' ? '当前站点使用<b>白名单模式</b>：仅下列模型可用。' : '当前站点开放<b>全部</b>上游模型。') +
        (d.cache_at ? '　清单更新于 ' + esc(fmtTime(d.cache_at)) : '　清单尚未更新') + '</div>' +
      '<div class="card flush">' +
        (items.length
          ? '<div class="table-wrap"><table class="tbl"><thead><tr><th>模型 ID</th><th>归属</th><th>状态</th><th>说明</th></tr></thead><tbody>' +
            items.map(function (m) {
              return '<tr><td><span class="mono" style="color:#b9c8ea">' + esc(m.id) + '</span> ' + copyButtonHtml(m.id, '模型 ID 已复制') + '</td>' +
                '<td class="small muted">' + esc(m.owned_by || 'oxygen') + '</td>' +
                '<td><span class="badge ok">可用</span></td>' +
                '<td class="small muted">请求时把 <span class="mono">model</span> 填成这个 ID' + (m.whitelisted ? ' · 白名单' : '') + '</td></tr>';
            }).join('') +
            '</tbody></table></div>'
          : emptyBlock('cube', '暂无模型清单', d.mode === 'whitelist' ? '白名单模式下管理员还没有配置任何模型，请联系管理员。' : '站点尚未公布模型清单；你仍可以尝试直接使用已知的模型 ID。')) +
      '</div>';
    el.innerHTML = html;
  };

  // ================================================================ 调用日志
  UserViews.logs = async function (el) {
    el.innerHTML = loadingHtml('加载日志…');
    var tokens = [];
    try { tokens = (await api('GET', '/api/tokens')).items || []; } catch (e) { tokens = []; }
    var state = { page: 1, pageSize: 20, token_id: '', model: '', status: '' };
    var tokenOptions = '<option value="">全部令牌</option>' + tokens.map(function (t) {
      return '<option value="' + t.id + '">' + esc(t.name) + ' (#' + t.id + ')</option>';
    }).join('');

    el.innerHTML =
      '<div class="card flush">' +
        '<div class="filters">' +
          '<div class="field"><label>令牌</label><select class="select" id="lf-token">' + tokenOptions + '</select></div>' +
          '<div class="field"><label>模型</label><input class="input" id="lf-model" placeholder="模型 ID 关键词"></div>' +
          '<div class="field"><label>状态</label><select class="select" id="lf-status"><option value="">全部</option><option value="ok">成功（2xx / 3xx）</option><option value="error">失败（4xx / 5xx）</option></select></div>' +
          '<div class="field"><label>&nbsp;</label><div class="row"><button type="button" class="btn btn-primary btn-sm" id="lf-go" style="height:34px">' + icon('search', 14) + '查询</button><button type="button" class="btn btn-sm" id="lf-reset" style="height:34px">重置</button></div></div>' +
        '</div>' +
        '<div id="log-body">' + loadingHtml('加载日志…') + '</div>' +
      '</div>';

    var bodyEl = el.querySelector('#log-body');

    async function load() {
      bodyEl.innerHTML = loadingHtml('加载日志…');
      var qs = new URLSearchParams();
      qs.set('page', state.page); qs.set('page_size', state.pageSize);
      if (state.token_id) qs.set('token_id', state.token_id);
      if (state.model) qs.set('model', state.model);
      if (state.status) qs.set('status', state.status);
      var d;
      try { d = await api('GET', '/api/logs?' + qs.toString()); } catch (e) { bodyEl.innerHTML = '<div class="table-empty">' + esc(e.message || '加载失败') + '</div>'; return; }
      var items = d.items || [];
      bodyEl.innerHTML =
        (items.length
          ? '<div class="table-wrap"><table class="tbl"><thead>' + logHeadHtml(false) + '</thead><tbody>' + logRowsHtml(items, false) + '</tbody></table></div>'
          : '<div class="table-empty">暂无符合条件的调用记录</div>') +
        paginationHtml(d.page, d.page_size, d.total);
      bindPagination(bodyEl, state, load);
    }

    function readFilters() {
      state.token_id = el.querySelector('#lf-token').value;
      state.model = el.querySelector('#lf-model').value.trim();
      state.status = el.querySelector('#lf-status').value;
      state.page = 1;
    }
    el.querySelector('#lf-go').addEventListener('click', function () { readFilters(); load(); });
    el.querySelector('#lf-reset').addEventListener('click', function () {
      el.querySelector('#lf-token').value = ''; el.querySelector('#lf-model').value = ''; el.querySelector('#lf-status').value = '';
      state.token_id = ''; state.model = ''; state.status = ''; state.page = 1; load();
    });
    el.querySelector('#lf-model').addEventListener('keydown', function (e) { if (e.key === 'Enter') { readFilters(); load(); } });
    load();
  };

  // ================================================================ 接入文档
  UserViews.docs = async function (el) {
    var base = apiBase();
    var modelId = '你的模型ID';
    try {
      var mr = await api('GET', '/api/models');
      if (mr.items && mr.items.length) modelId = mr.items[0].id;
    } catch (e) { /* ignore */ }

    var curl = 'curl ' + base + '/chat/completions \\\n' +
      '  -H "Content-Type: application/json" \\\n' +
      '  -H "Authorization: Bearer sk-你的令牌" \\\n' +
      '  -d \'{\n' +
      '    "model": "' + modelId + '",\n' +
      '    "messages": [{"role": "user", "content": "你好，介绍一下你自己"}],\n' +
      '    "stream": true\n' +
      '  }\'';
    var py = 'from openai import OpenAI\n\n' +
      'client = OpenAI(\n' +
      '    base_url="' + base + '",\n' +
      '    api_key="sk-你的令牌",\n' +
      ')\n\n' +
      'resp = client.chat.completions.create(\n' +
      '    model="' + modelId + '",\n' +
      '    messages=[{"role": "user", "content": "你好"}],\n' +
      ')\n' +
      'print(resp.choices[0].message.content)';
    var js = 'const resp = await fetch("' + base + '/chat/completions", {\n' +
      '  method: "POST",\n' +
      '  headers: {\n' +
      '    "Content-Type": "application/json",\n' +
      '    "Authorization": "Bearer sk-你的令牌",\n' +
      '  },\n' +
      '  body: JSON.stringify({\n' +
      '    model: "' + modelId + '",\n' +
      '    messages: [{ role: "user", content: "你好" }],\n' +
      '  }),\n' +
      '});\n' +
      'const data = await resp.json();\n' +
      'console.log(data.choices[0].message.content);';

    el.innerHTML =
      '<div class="stack">' +
        '<div class="card">' +
          '<div class="card-head"><h3 class="card-title">' + icon('link', 17) + '接入信息</h3></div>' +
          '<div class="kv">' +
            '<dt>Base URL</dt><dd><span class="token-cell">' + esc(base) + copyButtonHtml(base, 'Base URL 已复制') + '</span>　（OpenAI SDK 的 <span class="mono">base_url</span> 填这个地址）</dd>' +
            '<dt>鉴权方式</dt><dd><span class="mono">Authorization: Bearer sk-你的令牌</span>（也支持 <span class="mono">x-api-key</span> 请求头）</dd>' +
            '<dt>兼容接口</dt><dd><span class="mono">/v1/chat/completions</span>、<span class="mono">/v1/models</span> 等 OpenAI 风格路径，流式 / 非流式均支持</dd>' +
            '<dt>令牌获取</dt><dd>登录后在「<a href="#/tokens">API 令牌</a>」中创建，令牌形如 <span class="mono">sk-...</span></dd>' +
          '</div>' +
        '</div>' +

        '<div class="card">' +
          '<div class="card-head"><h3 class="card-title">' + icon('zap', 17) + '快速开始 · cURL</h3><button type="button" class="btn btn-sm" data-copy-code="curl">' + icon('copy', 14) + '复制</button></div>' +
          '<pre class="code" id="code-curl">' + esc(curl) + '</pre>' +
        '</div>' +

        '<div class="grid-2 even">' +
          '<div class="card">' +
            '<div class="card-head"><h3 class="card-title">' + icon('chat', 17) + 'Python（openai SDK）</h3><button type="button" class="btn btn-sm" data-copy-code="py">' + icon('copy', 14) + '复制</button></div>' +
            '<pre class="code" id="code-py">' + esc(py) + '</pre>' +
          '</div>' +
          '<div class="card">' +
            '<div class="card-head"><h3 class="card-title">' + icon('cube', 17) + 'JavaScript（fetch）</h3><button type="button" class="btn btn-sm" data-copy-code="js">' + icon('copy', 14) + '复制</button></div>' +
            '<pre class="code" id="code-js">' + esc(js) + '</pre>' +
          '</div>' +
        '</div>' +

        '<div class="grid-2 even">' +
          '<div class="card">' +
            '<div class="card-head"><h3 class="card-title">' + icon('alert', 17) + '常见错误码</h3></div>' +
            '<div class="table-wrap"><table class="tbl"><thead><tr><th>HTTP</th><th>code</th><th>含义与处理</th></tr></thead><tbody>' +
              '<tr><td>401</td><td class="mono small">invalid_api_key / token_expired</td><td class="small muted">令牌错误或已过期，检查令牌或重新创建</td></tr>' +
              '<tr><td>403</td><td class="mono small">token_disabled / account_disabled</td><td class="small muted">令牌被停用或账号被停用，联系管理员</td></tr>' +
              '<tr><td>404</td><td class="mono small">model_not_found</td><td class="small muted">模型未开放或不在令牌的模型限制内</td></tr>' +
              '<tr><td>429</td><td class="mono small">insufficient_quota</td><td class="small muted">积分 / Token / 每日额度已用尽，联系管理员加额度</td></tr>' +
              '<tr><td>502</td><td class="mono small">upstream_unavailable</td><td class="small muted">上游服务暂时不可用，稍后重试</td></tr>' +
              '<tr><td>503</td><td class="mono small">upstream_key_unavailable</td><td class="small muted">服务暂时不可用，请联系管理员</td></tr>' +
            '</tbody></table></div>' +
          '</div>' +
          '<div class="card">' +
            '<div class="card-head"><h3 class="card-title">' + icon('shield', 17) + '额度与计费说明</h3></div>' +
            '<div class="steps">' +
              '<div class="step"><span class="num"></span><div><b>积分额度</b><span>按每次调用的实际消耗统计，每笔请求完成后入账；额度为 0 表示不限。</span></div></div>' +
              '<div class="step"><span class="num"></span><div><b>Token 额度</b><span>按响应里的 usage 统计（入 + 出），流式请求在最后一帧带 usage 时同样计入。</span></div></div>' +
              '<div class="step"><span class="num"></span><div><b>每日 Token 上限</b><span>按自然日统计，每天 0 点自动归零。</span></div></div>' +
              '<div class="step"><span class="num"></span><div><b>账号级额度</b><span>管理员还可以给整个账号设置上限，令牌额度与账号额度同时生效，任一用尽都会拒绝。</span></div></div>' +
            '</div>' +
          '</div>' +
        '</div>' +
      '</div>';

    var codeMap = { curl: curl, py: py, js: js };
    $$('[data-copy-code]', el).forEach(function (b) {
      b.addEventListener('click', function () { copyText(codeMap[b.getAttribute('data-copy-code')], '示例已复制'); });
    });
  };

  window.UserViews = UserViews;
  window.LogHelpers = { logRowsHtml: logRowsHtml, logHeadHtml: logHeadHtml, paginationHtml: paginationHtml, bindPagination: bindPagination, emptyBlock: emptyBlock, statusBadge: statusBadge };
})();
