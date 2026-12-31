<div align="center">

# Oxygen Api

### 把 API 中转站，做成一套有控制台的操作系统

**邀请码注册 · 令牌分发 · 积分计费 · OpenAI 兼容网关 · 号池管理 · 实例沙盒**

[![FastAPI](https://img.shields.io/badge/FastAPI-async-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![SQLite](https://img.shields.io/badge/SQLite-zero--ops-003B57?logo=sqlite&logoColor=white)](https://www.sqlite.org/)
[![Go](https://img.shields.io/badge/Upstream-Go-00ADD8?logo=go&logoColor=white)](https://go.dev/)
[![UI](https://img.shields.io/badge/UI-Windows%2010%20Tiles-0078D4?logo=windows&logoColor=white)](#界面)
[![License](https://img.shields.io/badge/License-MIT-22c55e)](LICENSE)

**不是套壳，不是几张后台模板。** 从用户注册、令牌计费，到上游账号从扫码入池到出口线路分配，这一套全部长在同一个控制台里。

</div>

---

## 这是什么

Oxygen Api 是一个把「**多用户 API 中转站**」与「**上游账号池调度**」整合成一套系统的全栈项目。

- **对外**：一个 OpenAI 兼容的 `/v1` 网关。用户凭邀请码注册，自己创建 `sk-` 令牌，像用任何商业 API 一样接入 SDK、Cherry Studio、Chatbox、Cline、Claude Code。
- **对内**：一个管理员后台统管 **用户 / 令牌 / 邀请码 / 积分 / 模型 / 日志**，以及 **纳管账号 / 扫码添加 / 实时积分 / 每日签到 / 出口线路 / 实例沙盒**。
- **体验**：Windows 10 磁贴风界面、深浅色一键切换、 Live Tile 统计卡；登录页是文青语录与九十年代老照片的随机组合。
- **架构**：前端原生 JS 零构建；控制台与号池引擎都是 FastAPI + SQLite；上游调度用 Go；支持 Windows 来源级部署与 Linux + systemd + Docker 上云。

> 一句话：**别人给你一个 Key，你给用户一套完整的产品。**

---

## 为什么它不一样

| 普通中转面板 | Oxygen Api |
| --- | --- |
| 只有一个转发入口 | 注册、登录、令牌、计费、日志、后台全套用户体系 |
| 上游账号靠手工 `curl` / 脚本 | 网页扫码纳管，自动签到、保活、刷新积分 |
| 多账号共用一条出口，平台一眼关联 | 出口线路池 + 实例沙盒，自动一号一线、保留手动绑定 |
| 只管发 Key，算不清谁用了多少 | 积分 / Token / 每日 Token 多维额度，逐笔扣费、全站审计 |
| 模型列表只有 id | `supports_images`、`modalities`、上下文、推理档位全量透传 |
| 两套后台、两次登录 | **一套登录，一个 Oxygen Api 控制台管两边** |

---

## 核心能力

### 🎛️ 统一控制台

- **管理总览**：用户、令牌、积分总池、号池总积分、今日消耗，磁贴化总览
- **邀请码**：唯一注册入口，可设次数、过期时间、赠送积分 / Token / 每日额度
- **用户管理**：已用 / 上限 / 剩余积分，角色、额度、启停、改密、删除
- **模型管理**：从上游同步模型清单，支持全部 / 白名单开放
- **全部调用日志**：模型、扣费、Token、延迟、错误原因一目了然
- **系统设置**：站点名、公告、注册开关、对外地址、管理员改密

### 🧠 号池管理（整合核心）

- **扫码添加账号**：国内版 / 国际版 + 地区选择，页面本地渲染二维码，2 秒轮询，成功后自动入池；已存在账号支持重登
- **纳管账号**：积分余额、实时状态、冷却 / 需重登 / 过期 / 停用，一键刷新积分
- **实时积分**：列表带 60 秒缓存拉取实时余额，还有强制刷新按钮
- **每日签到**：支持单号签到、一键全签、自动签到计划；上游每日签到 100 积分直接入账
- **出口线路**：HTTP / HTTPS / SOCKS5 / SOCKS5H 命名线路，增删改、绑定数、同线路风控提示
- **实例沙盒**：账号独立档案，线路按「最少绑定」自动分配；手动绑定不覆盖，新号自动入盒，关闭只解绑自动分配的线路
- **连接设置**：地址、管理员凭据自动探测、测试连接、同步模型、令牌 ↔ 号池密钥映射

### 🚀 OpenAI 兼容网关

- `/v1/models`、`/v1/chat/completions` 等路径透传，SSE 流式输出、CORS 齐备
- `Authorization: Bearer` 与 `x-api-key` 双支持
- 令牌实时映射到号池引擎密钥，建 / 改 / 删 / 停用即时生效，删除即吊销
- 积分 / Token / 每日 Token 多维额度，任一用尽返回 429 `insufficient_quota`
- `/v1/models` 保留 `supports_images`、`modalities`、`context_length`、`max_output_tokens` 等能力字段，多模态客户端能正确识别可传图的模型
- 上游无账号或调度服务离线时返回语义清晰的 502，而不是把内部细节甩给用户

### 🎨 界面

- **Windows 10 磁贴风**：开始菜单式侧栏、蓝色 Live Tile 统计卡、扁平按钮、方形卡片
- **浅色 / 深色**：右上角太阳 / 月亮一键切换，`localStorage` 记住偏好
- **文青登录页**：每次打开随机一张 90 年代老照片 + 一句有出处的文青语录，不重样；页面只有登录 / 注册，没有营销噪音
- **非管理员界面零内部术语**：用户侧只看到 Oxygen Api，没有上游、反代等字样

### 🧰 实用工具（免登录）

- **视频解析下载**：登录主页与登录后的侧栏都有「实用工具」入口，**不登录也能用**
- 粘贴抖音 / 哔哩哔哩公开视频链接（含整段分享口令与短链）→ 选清晰度 → 服务器临时下载 → 一键保存到自己的设备
- 抖音走 SSR 快路径（约 1 秒）并可回退无头浏览器；B 站走原生公开 API + DASH 音视频合并
- 公开接口带来源白名单、按 IP 限流、并发上限与 6 小时自动清理，下载文件仅凭随机任务 ID 取回

### ❄️ 号池机制优化 · 冷号轮休

- 后台「号池管理 → 冷号轮休」可选每个号当班一天后连休 **0 / 1 / 2 / 3 / 5 / 7 / 10 / 14 / 30 天**（0 = 关闭），保存后自动重启上游并验证生效
- 每个自然日一个当班号（按 realm 各自独立）：当天流量集中用它，次日 00:00 起进入冷号休息，到期自动回池
- 当班号故障时自动从暖号选接班号；并发占满当班号在途名额时，暖号仅临时分流，不改变当班号也不误冷号
- 冷号只跳过对话选号；**每日签到、token 保活、活跃上报、旅行等照常**；状态持久化，重启不丢当班/解冷进度
- 账号表显示「今日当班 / 冷号中」徽章与解冷时间；全冷时后台给出提醒与最早解冷时间

---

## 架构

```text
  用户 / SDK / 客户端
          │  sk-… 令牌 + OpenAI 兼容请求
          ▼
  ┌──────────────────────────────────────────────┐
  │  Oxygen Api 控制台 / 中转网关   :8020         │
  │  FastAPI · SQLite(oxygen.db) · 原生 JS 磁贴 UI │
  │  邀请码注册 · 用户/令牌 · 积分计费 · /v1/*     │
  └──────────────────┬───────────────────────────┘
                     │  管理 API（同一套管理员会话）
                     ▼
  ┌──────────────────────────────────────────────┐
  │  号池引擎（Oxygen pool）        :7864         │
  │  FastAPI · SQLite(manager.db) · 沙盒/线路/签到 │
  └──────────────────┬───────────────────────────┘
                     │  /status · refresh-credits · 密钥同步
                     ▼
  ┌──────────────────────────────────────────────┐
  │  上游调度（Go）                 :7863         │
  │  账号轮询 · 并发控制 · 冷却熔断 · 稳定设备头    │
  └──────────────────┬───────────────────────────┘
                     ▼
               上游模型服务（仅授权账号）
```

**对外只需要暴露 `8020` 一个入口。** 号池引擎 `7864` 与上游调度 `7863` 只监听 `127.0.0.1`；生产环境由 Nginx 反代 443 + HTTPS，并关闭 `proxy_buffering` 保证 SSE 流式输出。

---

## 目录结构

```text
Oxygen Api/
├─ oxygen-api/                 ⭐ 控制台 / 中转网关（本项目主角）
│  ├─ app/
│  │  ├─ main.py                FastAPI 入口、CORS / CSRF、静态托管
│  │  ├─ config.py / db.py / security.py / bootstrap.py
│  │  ├─ manager_client.py      号池引擎管理端客户端
│  │  ├─ services.py            令牌 ↔ 密钥映射、用量同步、模型清单
│  │  └─ routers/               auth / user / admin / pool / gateway
│  ├─ static/                   零构建前端：磁贴风 CSS + JS + 登录页图片
│  ├─ scripts/                  smoke_test / manager_sandbox_test / mock
│  └─ requirements.txt / run.py / start.*
├─ server/                     号池引擎 FastAPI 后端（含 sandbox 扩展）
├─ upstream/                   上游调度 Go 源码（基于 workbuddy2api）
├─ deploy/                     Linux systemd / Nginx / Docker 部署模板
├─ windows/                    Windows 启停脚本
├─ docs/                       上游模块文档与归档
├─ DEPLOY.md                   上云与公网开放实战指南
└─ Oxygen Api.bat              Windows 统一启动器（内置 runtime 版使用）
```

> 本仓库是**清理后的源码版**：不包含运行数据库、真实账号授权、密钥、日志、内置 Python runtime 与编译产物。运行时数据目录由程序首次启动自动生成；`.gitignore` 已兜底忽略所有敏感路径。

---

## 快速开始

**完整、可照抄的部署步骤见 [DEPLOY.md](DEPLOY.md)。** 最小骨架：

```bash
# 1) 安装依赖（Python 3.11+）
python -m venv .venv
. .venv/bin/activate              # Windows: .venv\Scripts\activate
pip install -r server/requirements.txt -r oxygen-api/requirements.txt

# 2) 准备配置（示例文件均不含真实密钥）
cp .env.example .env
cp oxygen-api/.env.example oxygen-api/.env
cp upstream/config.example.json upstream/config.json   # 记得改 api_key

# 3) 启动控制台（默认 127.0.0.1:8020）；号池引擎与上游按 DEPLOY.md 启动
cd oxygen-api && python run.py
```

首次启动会生成随机管理员密码，写在 `oxygen-api/data/initial-admin-password.txt`（上线后请删除该文件或改掉密码）。调用示例：

```bash
curl http://127.0.0.1:8020/v1/chat/completions \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer sk-你的令牌" \
  -d '{"model":"模型ID","messages":[{"role":"user","content":"你好"}],"stream":true}'
```

生产部署（Ubuntu + Docker 跑上游 + systemd + Nginx + HTTPS）请直接按 [DEPLOY.md](DEPLOY.md) 的路线 A 执行；只想临时演示可用路线 B 的 Cloudflare Tunnel。

---

## 安全清单

- [ ] 上线前修改默认管理员密码，删除 `initial-admin-password.txt`
- [ ] `.env`、`oxygen-api/.env`、`upstream/config.json`、`data/` **绝不提交**（仓库已忽略）
- [ ] 只对公网开放 `80 / 443 / 8020`，`7863 / 7864` 永远只绑 `127.0.0.1`
- [ ] 正式使用务必上 HTTPS；SSH / RDP 来源 IP 收紧，不要对 `0.0.0.0/0` 裸奔
- [ ] 定期备份 `oxygen-api/data/`、`data/`、`upstream/auths/`（加密保存，不要放仓库）
- [ ] 出口线路给每个账号绑定固定、独立的出口；别让多号共用一个机房 IP 猛跑

---

## 设计取舍与已知边界

- 计费依赖号池引擎的 `used_credit`，并发时按请求完成后的快照差值归因；总量准确，单笔在高并发下可能有极小舍入偏差。
- 号池无账号或上游 `7863` 离线时，`/v1/chat/completions` 返回 502，管理后台其他功能不受影响。
- 实例沙盒是**逻辑隔离与线路自动分配**（账号档案 + `proxy` 绑定），不是虚拟机或容器；没有配置独立出口线路时，它不会魔法般改变出口 IP。
- 上游调度服务及其默认配置来自第三方开源项目，升级覆盖后请按本仓库的定制点重新打补丁（见 [oxygen-api/README.md](oxygen-api/README.md) 第七节）。

---

## 致谢与许可

Oxygen Api 站在巨人肩膀上，向以下开源项目致谢：

- [**ithtelab/workbuddy-manager**](https://github.com/ithtelab/workbuddy-manager) —— 号池引擎与管理后端底座（v2.12.12，MIT）；本仓库在其上整合了 Oxygen Api 控制台、实例沙盒、号池页面等二次开发
- [**Sliverkiss/workbuddy2api**](https://github.com/Sliverkiss/workbuddy2api) —— 上游账号池与 OpenAI 兼容代理（MIT）
- 以及所有为 API 生态做出贡献的开源开发者

本项目以 [MIT](LICENSE) 许可发布；上游组件版权归原作者所有。本文档为二次开发项目的介绍，不代表上游项目官方立场。

> **使用边界**：本项目仅用于管理本人及亲属自愿授权的账号、个人学习研究与合规自用。禁止批量注册、账号交易、盗号、绕过平台风控或其他违法违规用途；请遵守上游平台服务条款及所在地法律。因滥用、误用或违反条款造成的封号、数据丢失、服务中断或法律责任，由使用者自行承担。

<div align="center">

**Oxygen Api —— 让每一次调用，都像一封寄往远方的信。**

</div>
