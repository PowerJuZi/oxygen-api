/* Oxygen Api · 文青登录页（简单、安静；每次打开随机放一张 90 年代老照片） */
(function () {
  'use strict';
  var Auth = {};
  var mode = 'login';

  // 图片库：20 张老照片，每次打开随机抽一张（避免与上次重复），配对应小字介绍
  var PHOTOS = [
    { src: '/static/img/street90.png', alt: "九十年代的城市街角，人们骑着自行车经过", title: "一九九几 · 街角", lines: ["自行车铃铛响过梧桐树影，蓝白相间的面包车慢慢开过。", "那时候没有「实时」，一封信要在路上走很久。"] },
    { src: '/static/img/wait90.jpg', alt: "站台上等公交的人们推着自行车", title: "等车的人", lines: ["公交还没来，人们推着自行车站在路边，谁也不着急。", "日子不快，但每个人都在往自己的方向赶。"] },
    { src: '/static/img/train90.jpg', alt: "停在小站站台旁的绿皮火车", title: "绿皮火车", lines: ["绿皮火车停在小站，汽笛一响，就是远方。", "慢一点也没关系，重要的是它总会到。"] },
    { src: '/static/img/shenzhen90.jpg', alt: "深圳国贸大厦建设工地，工人们在脚手架上施工", title: "深圳 · 国贸大厦工地", lines: ["「三天一层楼」的深圳速度，脚手架外还是成片的田野与水塘。", "很多后来习以为常的事，都是从这样的工地开始的。"] },
    { src: '/static/img/shenzhen1996.jpg', alt: "一九九六年的深圳街头，道路宽阔，车辆稀少", title: "深圳 · 一九九六", lines: ["深南大道旁的新楼刚刚落成，路上车还不多。", "一座城市正年轻，时代刚刚展开它的清晨。"] },
    { src: '/static/img/shanghai90.jpg', alt: "上海街头，穿蓝布工装的人们骑着自行车", title: "上海 · 街心", lines: ["蓝布工装的人流里，自行车铃是那条街最响的声音。", "城市还没有那么高，天空还占着很大的地方。"] },
    { src: '/static/img/beijingbike90.jpg', alt: "年轻人们推着自行车，衣着鲜亮", title: "骑车的人", lines: ["白衬衫、红裙子、墨镜，还有车筐里的菜。", "那时候的时髦，是认真打扮好再出门上班。"] },
    { src: '/static/img/changan90.jpg', alt: "长安街上浩浩荡荡的自行车车流", title: "长安街 · 自行车大军", lines: ["清晨的长安街，车流是自行车的河。", "没有导航，也不怎么堵车——大家只是往前骑。"] },
    { src: '/static/img/guangzhou90.png', alt: "广州骑楼老街，街坊在廊下骑着自行车经过", title: "广州 · 骑楼老街", lines: ["骑楼底下晾着衣裳，街坊在廊下遮阳、避雨、说家常。", "南方的城市，总是这样热气腾腾地过日子。"] },
    { src: '/static/img/uni90.jpg', alt: "大学图书馆里伏案读书的年轻人", title: "大学图书馆", lines: ["日光灯、木长桌、翻旧了的课本，和低头写字的年轻人。", "许多人的远方，就是从这里的一张书桌开始的。"] },
    { src: '/static/img/market90.jpg', alt: "赶集时卖水果的小贩，手提一杆秤", title: "赶集 · 一杆秤", lines: ["一杆秤、几个箩筐、一车橘子，就是一家人的生计。", "集市上人来人往，日子称得清清楚楚。"] },
    { src: '/static/img/chunyun90.png', alt: "春运站台上挤满背着编织袋的旅客与绿皮火车", title: "春运 · 站台", lines: ["扁担、编织袋、蛇皮袋，和挤在车窗边的一张张脸。", "一年到头，只为赶上一趟回家的车。"] },
    { src: '/static/img/dept90.jpg', alt: "小城老街上写着「百货大楼」的旧商铺", title: "小城的百货大楼", lines: ["「百货大楼」四个字，是小时候心里最气派的地方。", "玻璃柜台里有搪瓷盆、暖水瓶，和过年才舍得买的糖。"] },
    { src: '/static/img/pudong90.jpg', alt: "建设中的浦东陆家嘴，东方明珠矗立在塔吊与货轮之间", title: "浦东 · 建设中的陆家嘴", lines: ["东方明珠还立在塔吊与货轮之间，对岸是没长高的上海。", "大片荒地即将变成陆家嘴，当时没人知道它会这么快。"] },
    { src: '/static/img/builder90.jpg', alt: "一名建设者坐在浦东工地的钢梁上休息", title: "建设者 · 浦东工地", lines: ["他坐在钢梁上歇一口气，身后是刚刚开始的天际线。", "所谓奇迹，不过是一个个普通人把一天过完。"] },
    { src: '/static/img/garment90.jpg', alt: "制衣厂流水线上低头忙碌的女工", title: "制衣厂 · 流水线", lines: ["缝纫机声一阵接一阵，青春被一针一线缝进衣服里。", "南下的列车上，许多人第一次知道了「加班」两个字。"] },
    { src: '/static/img/computer90.png', alt: "微机教室里穿着鞋套操作老式电脑的学生", title: "微机课 · 鞋套", lines: ["进机房要先套上鞋套，一台 386 比什么都金贵。", "那时候的「上网」，是一件需要郑重其事的事。"] },
    { src: '/static/img/longtang90.jpg', alt: "上海弄堂里老人探出窗用晾衣竿晾衣服", title: "弄堂 · 晾衣竿", lines: ["老虎窗推开，晾衣竿伸出去，整条弄堂都是邻居的日常。", "石库门里的夏天很长，晚饭的香味是混在一起飘的。"] },
    { src: '/static/img/bookstore90.jpg', alt: "旧书店书架前挤满翻书看书的年轻人", title: "书店 · 翻书的人", lines: ["柜台不高，书要一本本请营业员拿，大家却看得格外认真。", "得到一本书的欢喜，能记很多年。"] },
    { src: '/static/img/guomao90.png', alt: "黑白老照片里在国贸大厦工地作业的建设者", title: "国贸大厦 · 建设者", lines: ["仰头望不见顶的时候，脚下的楼还只是一层层脚手架。", "后来它成了「深圳速度」四个字的起点。"] },
  ];

  // 文青语录库：20 则，均标注作者与出处，每次随机抽一则（避免与上次重复）
  var QUOTES = [
    { lines: ["从前的日色变得慢，", "车、马、邮件都慢，", "一生只够爱一个人。"], from: "木心《从前慢》" },
    { lines: ["草在结它的种子，", "风在摇它的叶子。", "我们站着，不说话，就十分美好。"], from: "顾城《门前》" },
    { lines: ["那时我们有梦，", "关于文学，关于爱情，", "关于穿越世界的旅行。"], from: "北岛《波兰来客》" },
    { lines: ["你来人间一趟，你要看看太阳，", "和你的心上人，", "一起走在街上。"], from: "海子《夏天的太阳》" },
    { lines: ["有的事情一下子过去了，", "有的事情很久也过不去。"], from: "王小波《似水流年》" },
    { lines: ["岁月不饶人，", "我亦未曾饶过岁月。"], from: "木心《云雀叫了一整天》" },
    { lines: ["黑夜给了我黑色的眼睛，", "我却用它寻找光明。"], from: "顾城《一代人》" },
    { lines: ["你一会看我，", "一会看云。", "我觉得，你看我时很远，你看云时很近。"], from: "顾城《远和近》" },
    { lines: ["给每一条河每一座山取一个温暖的名字，", "陌生人，我也为你祝福，", "愿你有一个灿烂的前程。"], from: "海子《面朝大海，春暖花开》" },
    { lines: ["如果有来生，要做一棵树，", "站成永恒，", "没有悲欢的姿势。"], from: "三毛《说给自己听》" },
    { lines: ["含着泪，我一读再读，", "却不得不承认，", "青春是一本太仓促的书。"], from: "席慕蓉《青春》" },
    { lines: ["我不去想是否能够成功，", "既然选择了远方，", "便只顾风雨兼程。"], from: "汪国真《热爱生命》" },
    { lines: ["你站在桥上看风景，", "看风景人在楼上看你。", "明月装饰了你的窗子，你装饰了别人的梦。"], from: "卞之琳《断章》" },
    { lines: ["悄悄是别离的笙箫，", "夏虫也为我沉默，", "沉默是今晚的康桥。"], from: "徐志摩《再别康桥》" },
    { lines: ["世间所有的相遇，", "都是久别重逢。"], from: "白落梅《世间所有相遇都是久别重逢》" },
    { lines: ["不乱于心，不困于情。", "不畏将来，不念过往。", "如此，安好。"], from: "丰子恺《不宠无惊过一生》" },
    { lines: ["以清净心看世界，", "以欢喜心过生活，", "以平常心生情味。"], from: "林清玄《人生最美是清欢》" },
    { lines: ["从今往后，咱们只有死别，", "再无生离。"], from: "杨绛《我们仨》" },
    { lines: ["没有比脚更长的路，", "没有比人更高的山。"], from: "汪国真《山高路远》" },
    { lines: ["我行过许多地方的桥，", "看过许多次数的云，", "喝过许多种类的酒，却只爱过一个正当最好年龄的人。"], from: "沈从文《湘行散记》" },
  ];

  function pickIndex(n, avoid) {
    if (n <= 1) return 0;
    var i = Math.floor(Math.random() * (n - 1));
    if (avoid != null && avoid >= 0 && i >= avoid) i += 1;
    return i;
  }

  function pickPair() {
    var last = { p: -1, q: -1 };
    try {
      var raw = JSON.parse(localStorage.getItem('oxygen_last_pair') || 'null');
      if (raw && typeof raw === 'object') { last = { p: Number(raw.p), q: Number(raw.q) }; }
    } catch (e) { /* ignore */ }
    var p = pickIndex(PHOTOS.length, isNaN(last.p) ? -1 : last.p);
    var q = pickIndex(QUOTES.length, isNaN(last.q) ? -1 : last.q);
    try { localStorage.setItem('oxygen_last_pair', JSON.stringify({ p: p, q: q })); } catch (e) { /* ignore */ }
    return { photo: PHOTOS[p], quote: QUOTES[q] };
  }

  function quoteHtml(q) {
    var lines = q.lines.map(function (l, i) {
      return i === q.lines.length - 1 && q.lines.length > 1 ? '<em>' + esc(l) + '</em>' : esc(l);
    });
    return '<h1 class="quote-title">「' + lines.join('<br>') + '」</h1>' +
      '<div class="quote-from">—— ' + esc(q.from) + '</div>';
  }

  Auth.render = function (root) {
    var meta = App.state.meta || {};
    var site = meta.site_name || 'Oxygen Api';
    var announcement = meta.announcement || '';
    var pair = pickPair();
    var photo = pair.photo;
    var quote = pair.quote;
    document.title = site + ' · 登录';

    root.innerHTML =
      '<div class="login-wrap">' +
        '<header class="login-top">' +
          '<a class="l-brand" href="#/" data-home>' +
            '<span class="brand-tile">O₂</span>' +
            '<span><span class="l-name">' + esc(site) + '</span><span class="l-tag">Unified API Gateway</span></span>' +
          '</a>' +
          '<div class="login-top-actions">' +
            '<a class="login-tool-link" href="#/tools" title="免登录实用工具">' + icon('video', 15) + '<span>实用工具</span></a>' +
            themeToggleHtml() +
          '</div>' +
        '</header>' +

        '<main class="login-main">' +
          '<section class="login-story">' +
            '<span class="quote-mark">“</span>' +
            quoteHtml(quote) +
            '<figure class="photo-feature">' +
              '<div class="polaroid feature">' +
                '<img src="' + esc(photo.src) + '" alt="' + esc(photo.alt) + '">' +
                '<figcaption class="cap">' +
                  '<b>' + esc(photo.title) + '</b>' +
                  '<span>' + photo.lines.map(function (l) { return esc(l); }).join('<br>') + '</span>' +
                '</figcaption>' +
              '</div>' +
            '</figure>' +
          '</section>' +

          '<section class="login-card" id="auth">' +
            (announcement ? '<div class="info-box mb-12">' + esc(announcement) + '</div>' : '') +
            '<div class="auth-tabs">' +
              '<button type="button" class="auth-tab ' + (mode === 'login' ? 'active' : '') + '" data-tab="login">登录</button>' +
              '<button type="button" class="auth-tab ' + (mode === 'register' ? 'active' : '') + '" data-tab="register">注册</button>' +
            '</div>' +
            '<div id="auth-pane"></div>' +
            '<div class="auth-secure">' + icon('lock', 12) + ' 仅限持邀请码的开发者</div>' +
            '<a class="login-tools-entry" href="#/tools">' +
              '<span class="lte-ic">' + icon('video', 18) + '</span>' +
              '<span class="lte-main"><b>实用工具 · 视频解析下载</b><small>免登录可用 · 支持抖音 / 哔哩哔哩公开视频</small></span>' +
              '<span class="lte-arrow">' + icon('chevR', 16) + '</span>' +
            '</a>' +
          '</section>' +
        '</main>' +

        '<footer class="login-foot">' +
          '<span>© ' + new Date().getFullYear() + ' ' + esc(site) + '</span>' +
        '</footer>' +
      '</div>';

    renderPane(root);
    syncTabs(root);

    root.onclick = function (e) {
      var t = e.target;
      var tab = t.closest ? t.closest('[data-tab]') : null;
      if (tab) { mode = tab.getAttribute('data-tab'); syncTabs(root); renderPane(root); return; }
      var sw = t.closest ? t.closest('[data-switch-mode]') : null;
      if (sw) { mode = sw.getAttribute('data-switch-mode'); syncTabs(root); renderPane(root); return; }
      var home = t.closest ? t.closest('[data-home]') : null;
      if (home) { e.preventDefault(); }
    };
  };

  function syncTabs(root) {
    $$('.auth-tab', root).forEach(function (t) {
      t.classList.toggle('active', t.getAttribute('data-tab') === mode);
    });
  }

  function renderPane(root) {
    var pane = $('#auth-pane', root);
    if (!pane) return;
    var meta = App.state.meta || {};
    var open = meta.registration_open !== false;

    if (mode === 'login') {
      pane.innerHTML =
        '<h2>欢迎回来</h2><p class="sub">登录后管理你的令牌、额度与调用记录</p>' +
        '<form class="auth-form" id="login-form" autocomplete="on">' +
          '<div class="field"><label for="lg-user">用户名</label><input id="lg-user" class="input" name="username" autocomplete="username" placeholder="请输入用户名" required></div>' +
          '<div class="field"><label for="lg-pwd">密码</label><input id="lg-pwd" class="input" type="password" name="password" autocomplete="current-password" placeholder="请输入密码" required></div>' +
          '<button class="btn btn-primary btn-lg btn-block" type="submit">登 录</button>' +
        '</form>' +
        '<div class="auth-note">还没有账号？<button type="button" class="link-btn" data-switch-mode="register">使用邀请码注册</button></div>';
      var f = $('#login-form', pane);
      f.addEventListener('submit', async function (e) {
        e.preventDefault();
        var btn = f.querySelector('button[type=submit]');
        var username = f.username.value.trim();
        var password = f.password.value;
        if (!username || !password) { toast('请填写用户名和密码', 'error'); return; }
        btn.disabled = true; btn.textContent = '登录中…';
        try {
          var res = await api('POST', '/api/auth/login', { username: username, password: password });
          App.state.me = res.user;
          toast('登录成功，欢迎回来 ' + res.user.username, 'success');
          location.hash = '#/dashboard';
        } catch (err) {
          toast(err.message || '登录失败', 'error');
          btn.disabled = false; btn.textContent = '登 录';
        }
      });
      setTimeout(function () { var el = $('#lg-user', pane); if (el) { try { el.focus({ preventScroll: true }); } catch (e) { el.focus(); } } }, 30);
    } else {
      if (!open) {
        pane.innerHTML =
          '<h2>注册</h2><p class="sub">当前站点暂时关闭了新用户注册</p>' +
          '<div class="info-box warn">当前已关闭注册，请联系管理员开启，或稍后再来。</div>';
        return;
      }
      pane.innerHTML =
        '<h2>创建账号</h2><p class="sub">凭管理员发放的邀请码注册，无需邮箱验证</p>' +
        '<form class="auth-form" id="register-form" autocomplete="off">' +
          '<div class="field"><label for="rg-code">邀请码</label><input id="rg-code" class="input mono" name="invite_code" placeholder="请输入邀请码（必填）" required></div>' +
          '<div class="field"><label for="rg-user">用户名</label><input id="rg-user" class="input" name="username" placeholder="3–24 位字母、数字、下划线或连字符" required maxlength="24"></div>' +
          '<div class="field"><label for="rg-pwd">密码</label><input id="rg-pwd" class="input" type="password" name="password" placeholder="至少 6 位" required minlength="6"></div>' +
          '<div class="field"><label for="rg-pwd2">确认密码</label><input id="rg-pwd2" class="input" type="password" name="confirm" placeholder="再输入一遍密码" required></div>' +
          '<button class="btn btn-primary btn-lg btn-block" type="submit">注册并登录</button>' +
        '</form>' +
        '<div class="auth-note">已有账号？<button type="button" class="link-btn" data-switch-mode="login">直接登录</button></div>';
      var rf = $('#register-form', pane);
      rf.addEventListener('submit', async function (e) {
        e.preventDefault();
        var btn = rf.querySelector('button[type=submit]');
        var code = rf.invite_code.value.trim().toUpperCase();
        var username = rf.username.value.trim().toLowerCase();
        var password = rf.password.value;
        var confirm = rf.confirm.value;
        if (!code) { toast('请填写邀请码', 'error'); return; }
        if (!/^[a-z0-9_-]{3,24}$/.test(username)) { toast('用户名需为 3–24 位字母、数字、下划线或连字符', 'error'); return; }
        if (password.length < 6) { toast('密码至少 6 位', 'error'); return; }
        if (password !== confirm) { toast('两次输入的密码不一致', 'error'); return; }
        btn.disabled = true; btn.textContent = '注册中…';
        try {
          var res = await api('POST', '/api/auth/register', { username: username, password: password, invite_code: code });
          App.state.me = res.user;
          toast('注册成功，已自动登录', 'success');
          location.hash = '#/dashboard';
        } catch (err) {
          toast(err.message || '注册失败', 'error');
          btn.disabled = false; btn.textContent = '注册并登录';
        }
      });
      setTimeout(function () { var el = $('#rg-code', pane); if (el) { try { el.focus({ preventScroll: true }); } catch (e) { el.focus(); } } }, 30);
    }
  }

  window.Auth = Auth;
})();
