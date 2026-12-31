# Oxygen Api · API 中转站（整合版）

**Oxygen Api** 是一套把「OpenAI 兼容 API 中转站」与「号池管理引擎」整合在同一个目录、同一套管理后台里的 B/S 项目：

- 对外：邀请码注册的用户体系 + `sk-…` API 令牌 + `/v1/*` OpenAI 兼容网关（流式 SSE、CORS、用量计费）
- 对内：管理员在同一后台管理**用户 / 令牌 / 邀请码 / 积分 / 日志 / 模型**，以及**纳管账号 / 扫码添加 / 积分余额 / 出口线路 / 实例沙盒**
- 一套登录、一套界面：号池引擎不再单独维护前端，只保留极简落地页并自动跳转 Oxygen Api 控制台
- 实用工具：**免登录**的「视频解析下载」栏目，支持抖音与哔哩哔哩公开视频

> 目录：`Oxygen Api/`（仓库根目录）
> 本目录同时是号池引擎（基于 workbuddy-manager v2.12.12 二次修改）的根目录；`oxygen-api/` 为控制台与中转站。Windows 一键包复用根目录 `.runtime\python`（Python 3.11）无需另装依赖；源码部署请按根目录 `DEPLOY.md` 建虚拟环境安装 `requirements.txt`。

---

## 一、一键启动

双击桌面 **Oxygen Api** 快捷方式，或运行根目录 `Oxygen Api.bat`，它依次启动：

| 组件 | 地址 | 说明 |
| --- | --- | --- |
| Oxygen Api 控制台 / 中转站 / 管理后端 | <http://127.0.0.1:8020> | FastAPI + SQLite；`oxygen-api/` |
| 号池引擎（账号 / 密钥 / 调度核心） | `http://127.0.0.1:7864` | 仅内部 API；访问根路径会跳到 8020 控制台 |
| 上游调度服务（workbuddy2api） | `http://127.0.0.1:7863` | 由 `upstream/start-workbuddy2api.cmd` 拉起，号池无账号时不启动也不影响后台 |

链接就绪后浏览器会自动打开 <http://127.0.0.1:8020>。

- 管理员账号：`admin`
- 初始密码：`oxygen-api/data/initial-admin-password.txt`
- 号池引擎管理员：`admin`，初始密码 `data/initial-admin-password.txt`（通常由 Oxygen Api 自动探测并保存，无需单独登录）

也可单独启动某一端：`oxygen-api\start.bat`（仅控制台）、`windows\start.cmd`（仅号池引擎）。源码仓库不含 `.runtime`、`*.exe` 与任何运行数据，首次使用请按 `DEPLOY.md` 安装依赖并初始化配置；`data/`、`oxygen-api/data/`、`.env`、`upstream/config.json` 均由部署时生成，不随仓库分发。

---

## 二、管理后台（全部在 Oxygen Api 内完成）

登录 8020 后，左侧「管理后台」包含：

| 页面 | 作用 |
| --- | --- |
| 管理总览 | 用户 / 令牌 / 积分总池 / 上游号池总积分 / 今日消耗，磁贴式统计 |
| 邀请码 | 唯一注册入口；可设使用次数、过期时间、赠送积分 / Token / 每日额度 |
| 用户管理 | 每个用户的已用 / 上限 / 剩余积分；改角色、额度、启停、改密、删除 |
| 模型管理 | 从上游同步模型清单，控制对用户开放的模型范围（全部 / 白名单） |
| **号池管理** | **本次整合核心**：纳管账号列表（昵称、积分、线路、状态、重登、删除）、扫码添加 / 重登（本地生成二维码轮询）、号池总积分、出口线路增删、实例沙盒开关与同步、连接设置与模型同步、令牌 ↔ 号池密钥映射 |
| 全部调用日志 | 全站调用与扣费记录、错误原因、Token 与积分 |
| 系统设置 | 站点名称、公告、注册开关、对外地址、管理员改密 |

### 号池管理（#/admin/pool）

- **扫码添加账号**：`扫码添加账号` → 选国内版 / 国际版（国际版需选地区）与可选线路 → 页面直接显示二维码（本地 `qrcode.js` 渲染，无外网依赖）→ 手机端 App 扫码确认 → 自动刷新账号列表。支持对已有账号「重登」。
- **纳管账号**：每个账号的积分余额、出口线路、正常 / 冷却中 / 需重登 / 已过期 / 已停用状态一目了然。
- **出口线路**：填写名称与代理地址（`http://user:pass@host:port`、`socks5://…` 等），支持增删；用于账号隔离与实例沙盒分配。
- **实例沙盒**：一个开关。开启后每个纳管账号获得 `data/sandboxes/<uid>/profile.json` 独立目录、按「最少绑定」自动分配的独立出口线路（写入账号文件 `proxy` 字段）、按 uid 稳定派生的 `X-Machine-ID` / `X-Session-ID`。号池选号与换号重试逻辑保持不变（额度用尽 / 冷却自动换下一个账号），不会出现单号孤岛；关闭只解绑沙盒分配的线路，手动绑定保留；新纳管账号在列表刷新时自动入盒。
- **连接设置**：号池引擎地址（默认 `http://127.0.0.1:7864`）、管理员账号密码，支持「自动检测本机」「测试连接」「同步模型」。本机首次启动会自动读取 `data/initial-admin-password.txt` 完成连接。

---

## 三、额度与网关

- 用户令牌 `sk-…` 在后台一一映射到号池引擎网关密钥（名称形如 `oxygen#<令牌id>-<用户>-<令牌名>`）；建/改/删令牌、停用用户、改额度都会实时同步到号池引擎，删除即吊销。
- 额度维度：令牌级与账号级的 **积分 / Token / 每日 Token**；积分按每笔调用完成后的实际用量入账；任一维度用尽返回 429（`insufficient_quota`），后台重置用量或自然日 0 点后恢复。
- 网关：`/v1/models`、`/v1/chat/completions` 等 OpenAI 兼容路径全量透传；支持 `Authorization: Bearer` 或 `x-api-key`；CORS 全开。
- 非管理员界面（登录页、概览、令牌、文档、报错）不出现任何内部引擎名称，统一呈现为 Oxygen Api。

```bash
curl http://127.0.0.1:8020/v1/chat/completions \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer sk-你的令牌" \
  -d '{"model":"模型ID","messages":[{"role":"user","content":"你好"}],"stream":true}'
```

---

## 四、目录结构

```
Oxygen Api/                        ← 桌面文件夹（原 WorkBuddyManager）
├─ Oxygen Api.bat                  统一启动器（号池引擎 + Oxygen Api 控制台 + 打开浏览器）
├─ Oxygen Api.lnk（桌面）          指向 Oxygen Api.bat
├─ .env                            号池引擎配置（已更新为新路径）
├─ data/                           号池引擎数据、manager.db、users.json、initial-admin-password.txt
├─ server/                         号池引擎 FastAPI 后端（含 sandbox.py / routers/sandbox.py 沙盒功能）
├─ upstream/                       workbuddy2api（Go）调度服务与配置
├─ web/out/                        精简后的号池落地页（Oxygen Api 品牌，自动跳转 8020 控制台）
├─ windows/                        号池引擎启停脚本（start.cmd / stop.cmd / start.ps1）
├─ .runtime/                       内置 Python 3.11（两端共用）
└─ oxygen-api/                     ★ Oxygen Api 控制台 / 中转站
   ├─ run.py / start.bat / start.sh
   ├─ app/
   │  ├─ main.py                   FastAPI 入口、CORS/CSRF、静态托管
   │  ├─ config.py / db.py / security.py / bootstrap.py
   │  ├─ manager_client.py         号池引擎管理端客户端（密钥 + 号池管理全部接口）
   │  ├─ services.py               令牌↔密钥映射、用量同步、模型清单
   │  └─ routers/
   │     ├─ auth.py  user.py       /api/auth/*、/api/dashboard /tokens /models /logs
   │     ├─ admin.py               /api/admin/*（用户/邀请码/模型/日志/联动/设置）
   │     ├─ pool.py                /api/admin/pool/*（账号/扫码/线路/沙盒/状态）★ 本次新增
   │     └─ gateway.py             /v1/* 中转网关
   ├─ static/                      磁贴风前端：index.html + css + js（core/auth/user/admin/pool/app + qrcode.js）
   ├─ static/img/                  登录页 20 张 90 年代老照片（每次随机配一句文青语录）
   ├─ scripts/                     smoke_test.py（中转站冒烟）、manager_sandbox_test.py（沙盒联调）、dev_mock_manager.py
   └─ data/oxygen.db               中转站数据库（用户、令牌、邀请码、日志、设置）
```

---

## 五、界面

- **主题**：Windows 10 磁贴风（开始菜单式侧栏 + 彩色统计磁贴 + 扁平卡片），右上角太阳 / 月亮一键切换浅色 / 深色（`localStorage.oxygen_theme`）。
- **登录页**：文青风格，每次打开随机一张 90 年代老照片（街角、绿皮火车、深圳国贸、上海弄堂、微机课等 20 张）与一句文青语录（木心、顾城、北岛、海子、王小波等 20 则，带出处）；不含任何 API 营销文案。
- **号池引擎 UI 已精简**：`web/out` 只剩 Oxygen Api 落地页，访问 `http://127.0.0.1:7864/` 会显示品牌页并在 1 秒内跳转到 `http://127.0.0.1:8020/#/admin/pool`。

---

## 六、配置（环境变量，均可选）

复制 `oxygen-api/.env.example` 为 `oxygen-api/.env` 后修改；不改也能跑。

| 变量 | 默认 | 说明 |
| --- | --- | --- |
| `RELAY_HOST` / `RELAY_PORT` | `127.0.0.1` / `8020` | 控制台监听地址；公网部署改 `0.0.0.0` 并配反代 |
| `RELAY_MANAGER_URL` | `http://127.0.0.1:7864` | 号池引擎地址 |
| `RELAY_MANAGER_ADMIN_USER` / `RELAY_MANAGER_ADMIN_PASSWORD` | `admin` / 自动探测 | 连接号池引擎的管理员凭据 |
| `RELAY_DATA_DIR` | `oxygen-api/data` | 数据目录 |
| `RELAY_PUBLIC_BASE_URL` | 空 | 对外访问地址（文档示例用） |
| `RELAY_TRUST_PROXY` / `RELAY_SECURE_COOKIE` | `0` / `auto` | 反代后置 `1` / 强制 Secure Cookie |

号池引擎自身的变量在根目录 `.env`（`WB_MANAGER_HOST`、`WB_MANAGER_PORT`、`WB_ADMIN_PASSWORD` 等），本机运行无需修改。

---

## 七、部署与维护提示

- **Linux / 云服务器**：把整个目录上传（或只部署 `oxygen-api/` + Python 3.11 环境），`pip install -r oxygen-api/requirements.txt` 后 `python run.py`；同时运行号池引擎（`server.serve --host 127.0.0.1 --port 7864`）并用 `RELAY_MANAGER_URL` 指向它。Nginx 反代 `/v1/` 时关闭缓冲（`proxy_buffering off`）以保证流式输出；`RELAY_HOST=0.0.0.0`、`RELAY_TRUST_PROXY=1`，站点配置里填 `RELAY_PUBLIC_BASE_URL`。
- **备份**：`oxygen-api/data/oxygen.db`、根目录 `data/`（`manager.db`、`users.json`、`account-notes.json`、`sandboxes/`、`initial-admin-password.txt`）、根目录 `.env`、`upstream/config.json`。
- **号池引擎升级注意**：本项目对号池引擎做了源码级改动（`server/services/sandbox.py`、`server/routers/sandbox.py`、`server/routers/accounts.py` 自动入盒钩子、`server/main.py` 注册路由与静态挂载保护、`web/out` 精简页、健康检查 `oxygen-api-pool` 命名、`windows/start.ps1`）。官方更新覆盖这些文件后，需按原补丁恢复；`web/out` 为自维护极简页，不依赖 Next.js 构建。
- **安全**：默认只监听 `127.0.0.1`。登录后请尽快在 Oxygen Api「系统设置」修改管理员密码；初始密码文件可删除。
- **已知边界**：计费口径依赖号池引擎密钥的 `used_credit`；并发请求时单次积分增量按完成后快照差值归因，总量准确。号池无账号或上游 7863 未启动时，`/v1/chat/completions` 返回 502 上游不可用（后台其他功能不受影响）。


## 八、号池账号每日签到（v2.2）

- 号池管理页新增「每日签到（号池账号）」卡片：显示今日已签/总账号数、面板自动签到计划、上游调度自动签到状态、最近签到记录；「一键签到全部账号」会经号池引擎为全部账号执行一次签到（每个账号每日签到由上游发放 100 积分并计入积分余额，账号之间按 5–15 秒随机间隔串行执行）。
- 纳管账号表新增「今日签到」列（已签/未签/不支持/不参与）和「签到」按钮（单账号签到，已签账号禁用）。
- 每日自动签到：可开关并设置整点（0–23 点），保存到号池引擎的 `daily_tasks_plan.checkin`，由号池引擎自带定时巡检执行；上游调度器（config.json 的 `schedule.checkin_enabled`，默认每日 9 点、21 点）本来就已自动签到，重复签到腾讯只回「今日已签到」，不会重复发积分。
- 接口：`GET /api/admin/pool/checkin`、`PUT /api/admin/pool/checkin/plan`（`{enabled, hour}`）、`POST /api/admin/pool/checkin/run`（全部账号）、`POST /api/admin/pool/accounts/{file}/checkin`（单账号）。
- 账号列表接口额外返回 `checkin_today` / `checkin_at` / `checkin_supported` / `skip_tasks`，顶层带 `checked_today`。

## 九、号池积分实时同步

- 「号池管理 → 纳管账号」列表：读取账号时顺带调用号池引擎 `/api/accounts/refresh-credits?force=false`（命中 60s 缓存），用实时余额覆盖上游 `/status` 旧快照，卡片显示「号池总积分」。
- 新增 `POST /api/admin/pool/accounts/refresh-credits` 与页面上「刷新积分」按钮：强制绕过缓存直查上游（`force=true`），返回每个账号最新积分。

## 十、实用工具 · 视频解析下载（2026-12-28）

- **入口**：登录主页右上角「实用工具」、登录卡片里的「实用工具 · 视频解析下载」，以及登录后的侧栏「实用工具 → 视频解析下载」；路由 `#/tools`，**不登录也能用**。
- **用法**：粘贴抖音或哔哩哔哩公开视频链接（支持整段分享口令、`v.douyin.com` / `b23.tv` 短链）→ 解析标题、作者、时长、封面 → 选清晰度 → 服务器临时下载并显示进度 → 点「保存到我的设备」把成片保存到本机。下载记录只存在当前浏览器 localStorage。
- **抖音**：优先读取 `iesdouyin` 分享页的 SSR 数据（约 1 秒，直接得到 1080p / 720p / 540p 直链）；失败时回退到无头 Edge/Chrome 的 CDP 详情拦截通道。
- **哔哩哔哩**：原生公开 API（`finger/spi` 取 buvid Cookie → `view` → `playurl` DASH），视频优先 H.264，下载后用 ffmpeg 合并音视频。机房 IP 直接抓 B 站网页会被 412，所以这里不靠 yt-dlp 抓网页；未登录通常最高 480P。可选：把 Netscape 格式的 `cookies.txt` 放到 `oxygen-api/data/tools/video/cookies.txt` 以解锁更高清晰度。
- **接口（公开，无需登录）**：`POST /api/tools/video/probe`、`POST /api/tools/video/download`、`GET /api/tools/video/progress?id=…`、`GET /api/tools/video/file/{task_id}`。代码在 `app/video_tools.py`、`app/routers/tools.py`、`static/js/tools.js`。
- **安全与限制**：只允许抖音 / 哔哩哔哩白名单域名（防 SSRF）；下载只能选本次解析结果内的 `format_id`；文件名由服务端生成；任务 ID 为随机 128-bit；按 IP 限流（解析 20 次 / 5 分钟，下载 8 次 / 10 分钟）；全局同时最多 2 个下载；解析结果 30 分钟过期，已下载文件 6 小时后清理。文件存放在 `oxygen-api/data/tools/video/downloads/<task_id>/`，不进仓库。
- **依赖**：`websocket-client`（抖音浏览器兜底通道）、`imageio-ffmpeg`（ffmpeg 兜底）、`yt-dlp`（预留的其他站点通用通道）；Windows 服务器已在 `data/tools/video/ffmpeg.exe` 放置专用 ffmpeg。

## 十一、号池机制优化 · 冷号轮休（2026-12-31）

- **配置**：`upstream/config.json` → `pool.cold_days`（整数，`0` 关闭，`1–30` = 当班用一天后从次日 00:00 起连休 N 个自然日）。管理后台「号池管理 → 冷号轮休」可直接选择并保存（0 / 1 / 2 / 3 / 5 / 7 / 10 / 14 / 30 天）；保存后由号池引擎自动重启上游调度使其生效，并等待 `/status` 验证 `cold_days` 已生效。接口：`GET/PUT /api/pool/cold`（号池引擎）、`PUT /api/admin/pool/cold`（Oxygen Api）。
- **轮休规则（自然日）**：
  - 每个 realm 每天第一个被选中的暖号成为「今日当班号」（选中即登记，避免首批并发把多个号同时用掉）。当天剩余时间的对话/媒体/搜索流量都优先走它；旧的会话粘性绑定不能绕过当班号限制。
  - 当班号当天仍可用；**次日 00:00** 起进入冷号期，连休 `cold_days` 个自然日（`cold_until = 当班日 00:00 + (1+cold_days) 天`），到期自动回池为暖号待命。
  - 当班号不可用（冷却/熔断/失败被 tried 排除）时，从暖号待命席按原三因子加权选出接班号并登记为新的当班号；旧当班号立刻进入冷号期。
  - **并发溢出保护**：当班号仍健康、只是达到 `max_in_flight` 时，允许暖号临时分流，但**不登记为当班号、也不会让当班号冷号**；名额释放后流量回到当班号，避免瞬时突发把多个号同时打入冷号。
  - 冷号只跳过对话选号（含粘性/模型选号/全冷却兜底）；上游定时签到、token 保活、活跃上报、猫猫旅行等仍遍历 `Pool.List()`，**签到照常**。管理端批量签到也不拦截 `cooling`（含冷号）。
  - 全部号都在冷号/不可用时，对话请求按现有语义返回无可用账号，不会偷偷用冷号兜底；后台冷号卡片会显示当班号、冷号数量、最早解冷时间并给出提醒。
- **状态字段**：上游 `/status` 顶层新增 `cold`（当前冷号数）、`cold_days`；每账号新增 `cold`、`cold_until`、`cold_remaining_sec`、`duty_today`。`state.json` 持久化 `cold_until` 与 `cold_duty_day`，重启上游后轮休进度不丢；关闭冷号（`cold_days=0`）会清理冷号状态。
- **建议**：休息天数 ≤ 可用账号数 − 2（至少留一个待命号应对当班号故障）。例如 3 个号建议休 1 天；若休 2 天，一旦当天换过当班号，次日可能出现无暖号可用的空窗。
- **线上设置（2026-12-31）**：当前已开启 `cold_days=1`；后台「号池管理」新增「冷号轮休」卡片，账号表新增「冷号中 / 今日当班」徽章与 `冷号休息至 …` 说明。
