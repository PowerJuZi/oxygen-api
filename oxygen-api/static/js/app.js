/* 应用外壳、路由与启动 */
(function () {
  'use strict';

  var ROUTES = {
    '/': { title: '登录', render: function (el) { Auth.render(el); } },
    '/dashboard': { role: 'user', title: '概览', sub: function (me) { return '欢迎回来，' + me.username + ' · 这里是你账户的额度与用量'; }, render: function (el) { UserViews.dashboard(el); } },
    '/tokens': { role: 'user', title: 'API 令牌', sub: '创建与管理 API 令牌（sk-…），复制后即可接入你的应用', render: function (el) { UserViews.tokens(el); } },
    '/models': { role: 'user', title: '模型列表', sub: '当前中转站开放的模型', render: function (el) { UserViews.models(el); } },
    '/logs': { role: 'user', title: '调用日志', sub: '每一笔经过中转站的调用记录', render: function (el) { UserViews.logs(el); } },
    '/docs': { role: 'user', title: '接入文档', sub: '用中转站令牌接入 OpenAI 兼容客户端', render: function (el) { UserViews.docs(el); } },
    '/tools': { title: '实用工具', sub: '视频解析下载 · 粘贴公开视频链接，选清晰度，保存到你的设备', public: true, render: function (el) { ToolsView.render(el); } },
    '/admin/overview': { role: 'admin', title: '管理总览', sub: '站点运行情况、积分总览与上游号池', render: function (el) { AdminViews.overview(el); } },
    '/admin/invites': { role: 'admin', title: '邀请码', sub: '邀请码是唯一的注册入口，可为每个邀请码设置使用次数与赠送额度', render: function (el) { AdminViews.invites(el); } },
    '/admin/users': { role: 'admin', title: '用户管理', sub: '查看每个账号的积分与用量，调整角色、额度与状态', render: function (el) { AdminViews.users(el); } },
    '/admin/models': { role: 'admin', title: '模型管理', sub: '同步上游模型清单，控制对中转站用户开放的模型范围', render: function (el) { AdminViews.adminModels(el); } },
    '/admin/logs': { role: 'admin', title: '全部调用日志', sub: '全站所有用户的调用与扣费记录', render: function (el) { AdminViews.adminLogs(el); } },
    '/admin/pool': { role: 'admin', title: '号池管理', sub: '纳管账号、扫码添加、积分余额、出口线路与实例沙盒，统一在这里管理', render: function (el) { AdminViews.pool(el); } },
    '/admin/integration': { role: 'admin', title: '号池管理', sub: '纳管账号、扫码添加、积分余额、出口线路与实例沙盒，统一在这里管理', render: function (el) { AdminViews.pool(el); } },
    '/admin/settings': { role: 'admin', title: '系统设置', sub: '站点名称、公告、注册开关与密码', render: function (el) { AdminViews.settings(el); } }
  };

  function navItem(href, ic, label) {
    return '<a class="nav-item" href="' + href + '" data-href="' + href + '">' + icon(ic, 17) + '<span>' + esc(label) + '</span></a>';
  }

  function applyBrand() {
    var meta = App.state.meta || {};
    var site = meta.site_name || 'Oxygen Api';
    var el = document.getElementById('side-brand');
    if (el) el.textContent = site;
    document.title = site + ' · API 中转站';
  }

  function buildShell(path, route) {
    var me = App.state.me;
    var meta = App.state.meta || {};
    var site = meta.site_name || 'Oxygen Api';
    var isAdmin = me.role === 'admin';
    var app = document.getElementById('app');

    var adminNav = isAdmin
      ? '<div class="nav-section">管理后台</div>' +
        navItem('#/admin/overview', 'dashboard', '管理总览') +
        navItem('#/admin/invites', 'ticket', '邀请码') +
        navItem('#/admin/users', 'users', '用户管理') +
        navItem('#/admin/models', 'cube', '模型管理') +
        navItem('#/admin/logs', 'list', '全部调用日志') +
        navItem('#/admin/pool', 'server', '号池管理') +
        navItem('#/admin/settings', 'sliders', '系统设置')
      : '';

    var sub = typeof route.sub === 'function' ? route.sub(me) : (route.sub || '');

    app.innerHTML =
      '<div class="shell">' +
        '<div class="side-backdrop" id="side-backdrop"></div>' +
        '<aside class="sidebar" id="sidebar">' +
          '<div class="brand"><span class="brand-tile">O₂</span>' +
            '<div><div class="name" id="side-brand">' + esc(site) + '</div><div class="sub">API 中转站</div></div></div>' +
          '<nav class="nav">' +
            '<div class="nav-section">工作台</div>' +
            navItem('#/dashboard', 'dashboard', '概览') +
            navItem('#/tokens', 'key', 'API 令牌') +
            navItem('#/models', 'cube', '模型列表') +
            navItem('#/logs', 'activity', '调用日志') +
            navItem('#/docs', 'book', '接入文档') +
            '<div class="nav-section">实用工具</div>' +
            navItem('#/tools', 'video', '视频解析下载') +
            adminNav +
          '</nav>' +
          '<div class="side-foot">' +
            '<div class="me-box"><span class="avatar">' + esc(String(me.username).slice(0, 1).toUpperCase()) + '</span>' +
              '<div class="grow" style="min-width:0"><div class="me-name">' + esc(me.username) + '</div>' +
              '<div class="me-role">' + (isAdmin ? '管理员' : '普通用户') + '</div></div></div>' +
            '<button type="button" class="btn btn-block btn-sm btn-ghost" id="logout-btn">' + icon('logout', 15) + '退出登录</button>' +
          '</div>' +
        '</aside>' +
        '<main class="main">' +
          '<div class="topbar">' +
            '<div class="row" style="gap:10px;min-width:0">' +
              '<button type="button" class="btn btn-icon menu-btn" id="menu-btn" aria-label="打开菜单">' + icon('menu', 18) + '</button>' +
              '<div style="min-width:0"><h1>' + esc(route.title || '') + '</h1><div class="sub">' + esc(sub) + '</div></div>' +
            '</div>' +
            '<div class="top-actions">' + themeToggleHtml() + '<span class="badge ok">' + esc(site) + '</span></div>' +
          '</div>' +
          (meta.announcement ? '<div class="announce">' + icon('info', 16) + '<div>' + esc(meta.announcement) + '</div></div>' : '') +
          '<div id="view" class="view"></div>' +
        '</main>' +
      '</div>';

    // 侧栏高亮
    $$('.nav-item', app).forEach(function (a) {
      if (a.getAttribute('data-href') === '#' + path) a.classList.add('active');
    });

    // 菜单与退出
    var sidebar = document.getElementById('sidebar');
    var backdrop = document.getElementById('side-backdrop');
    var menuBtn = document.getElementById('menu-btn');
    function closeSide() { sidebar.classList.remove('open'); backdrop.classList.remove('show'); }
    menuBtn.addEventListener('click', function () { sidebar.classList.toggle('open'); backdrop.classList.toggle('show'); });
    backdrop.addEventListener('click', closeSide);
    $$('.nav-item', app).forEach(function (a) { a.addEventListener('click', closeSide); });

    var logoutBtn = document.getElementById('logout-btn');
    logoutBtn.addEventListener('click', async function () {
      logoutBtn.disabled = true;
      try { await api('POST', '/api/auth/logout'); } catch (e) { /* ignore */ }
      App.state.me = null;
      toast('已退出登录', 'success');
      if (location.hash === '#/' || location.hash === '') { renderRoute(); } else { location.hash = '#/'; }
    });
  }

  function renderRoute() {
    var parsed = parseHash();
    var path = parsed.path;
    var me = App.state.me;

    if (!ROUTES[path]) {
      // 未知路径
      if (me) { location.hash = '#/dashboard'; return; }
      Auth.render(document.getElementById('app'));
      return;
    }
    if (path === '/') {
      if (me) { location.hash = '#/dashboard'; return; }
      Auth.render(document.getElementById('app'));
      return;
    }
    var route = ROUTES[path];
    if (route.public && !me) {
      ToolsView.renderPublic(document.getElementById('app'));
      return;
    }
    if (!me) {
      if (location.hash === '#/' || location.hash === '') { renderRoute(); } else { location.hash = '#/'; }
      return;
    }
    if (route.role === 'admin' && me.role !== 'admin') {
      toast('需要管理员权限', 'error');
      location.hash = '#/dashboard';
      return;
    }

    buildShell(path, route);
    var view = document.getElementById('view');
    if (!view) return;
    try {
      route.render(view);
    } catch (e) {
      console.error(e);
      renderError(view, e);
    }
  }

  async function boot() {
    try {
      App.state.meta = await api('GET', '/api/meta');
    } catch (e) {
      App.state.meta = { site_name: 'Oxygen Api', registration_open: true, announcement: '', public_base_url: '', version: '' };
    }
    try {
      var r = await api('GET', '/api/auth/me');
      App.state.me = r.user;
    } catch (e) {
      App.state.me = null;
    }

    App.onUnauthorized = function () {
      if (!App.state.me) return;
      App.state.me = null;
      toast('登录状态已失效，请重新登录', 'error');
      if (location.hash === '#/' || location.hash === '') renderRoute(); else location.hash = '#/';
    };

    window.addEventListener('hashchange', renderRoute);
    renderRoute();
  }

  window.renderRoute = renderRoute;
  window.applyBrand = applyBrand;

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
  else boot();
})();
