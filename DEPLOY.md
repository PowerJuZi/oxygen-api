# Oxygen Api 上云 / 对外网开放指南

目标：让登录页、文档、`/v1/*` 网关等 **Oxygen Api 的 HTML 与 API 能从公网访问**；号池引擎（7864）、上游调度（7863）仍只留在服务器内部。

> 整个项目由 3 个进程组成，**对外只需要开 Oxygen Api 控制台（8020）一个口**：
> - `oxygen-api`（控制台 + 中转网关，公网入口，8020）
> - 号池引擎（`server/`，内部 127.0.0.1:7864）
> - 上游调度 `workbuddy2api`（内部 127.0.0.1:7863，Linux 上推荐 Docker 跑）

下面给两条路线：**A. 正式上云（腾讯云轻量 / CVM）** 和 **B. 本机隧道立刻对外（不改服务器，最快）**。纯静态 HTML 托管平台（Vercel / GitHub Pages / 对象存储）跑不了这个项目，因为登录、令牌、/v1 网关、SQLite 都需要后端进程。

---

## 路线 A：部署到腾讯云服务器（Linux，推荐正式使用）

### 0. 先选服务器与网络

- 机型：轻量应用服务器 / CVM，**Ubuntu 22.04 或 24.04**，2 核 2G 起（构建 Go 上游建议 2 核 4G）。
- 地域与备案：
  - **中国大陆地域**：用域名走 80/443 必须完成 **ICP 备案**（腾讯云控制台提交，约 1–2 周）；没备案时可临时用 `http://公网IP:8020` 访问（无需域名，但不是 HTTPS，只适合测试）。
  - **中国香港 / 境外地域**：免备案，域名 + HTTPS 立刻可用，代价是延迟略高。
- 防火墙 / 安全组：入站只放 **22、80、443**（或临时 8020）。**绝对不要放行 7864、7863**。
- 装好基础环境（Ubuntu）：

```bash
sudo apt update
sudo apt install -y python3 python3-venv python3-pip nginx git curl
# Docker（用于跑上游 workbuddy2api）
curl -fsSL https://get.docker.com | sudo sh
sudo systemctl enable --now docker
```

### 1. 上传项目（不要带 Windows 的 `.runtime`）

本机打包时**排除** `.runtime`、`.venv`、`node_modules`、`data/sandboxes` 里不需要的杂物、日志、`__pycache__`：

```powershell
# 在本机 PowerShell / Git Bash 执行（把下面的路径换成你的项目所在目录）
cd "$env:USERPROFILE\Desktop"
# 用 tar 打包（Git Bash 自带），上传后用同一命令解开
tar --exclude='Oxygen Api/.runtime' --exclude='Oxygen Api/.venv' --exclude='*/__pycache__' \
    --exclude='Oxygen Api/data/sandboxes' --exclude='*.log' \
    -czf oxygen-api-src.tar.gz "Oxygen Api"
scp oxygen-api-src.tar.gz root@服务器公网IP:/opt/
```

```bash
# 服务器上
cd /opt && tar -xzf oxygen-api-src.tar.gz && mv "Oxygen Api" oxygen-api && cd /opt/oxygen-api
```

> 迁移数据（保留现有管理员密码、邀请码、用户、令牌、设置）时，把本机的这些文件一并带上：
> `oxygen-api/data/oxygen.db`、`oxygen-api/data/secret.key`、`data/manager.db`、`data/users.json`、`data/account-notes.json`、`upstream/config.json`（若有 `data/sandboxes/` 也一起）。
> 这些在 `tar` 里已经包含，**只要别在服务器上重新生成覆盖**即可。
> 若想要全新空站：不要带 `oxygen.db` 与 `manager.db` / `users.json`，按第 3 步的环境变量初始化新管理员密码。

### 2. 建 Python 虚拟环境并装依赖

```bash
cd /opt/oxygen-api
python3 -m venv .venv
.venv/bin/pip install -U pip
.venv/bin/pip install -r server/requirements.txt -r oxygen-api/requirements.txt
```

### 3. 写两份生产环境配置（用模板改）

模板在 `deploy/linux/`：

```bash
cd /opt/oxygen-api
cp deploy/linux/pool.env.example .env
cp deploy/linux/oxygen-api.env.example oxygen-api/.env
nano .env                    # 一般不用改；全新部署才填 WB_ADMIN_PASSWORD
nano oxygen-api/.env         # 必改：RELAY_PUBLIC_BASE_URL=https://你的域名
                             #       RELAY_MANAGER_ADMIN_PASSWORD=你的号池管理员密码
```

要点：
- 控制台 `.env`：`RELAY_HOST=127.0.0.1`、`RELAY_TRUST_PROXY=1`、`RELAY_SECURE_COOKIE=auto`，对外由 Nginx 接 80/443。
- 号池引擎 `.env`：`WB2API_MODE=docker`（Linux 用 Docker 跑上游），不要抄本机 Windows 的 `WB2API_MODE=native` 和 `C:/...` 路径。
- 管理员密码：如果迁移了 `oxygen.db` 和 `data/users.json`，沿用你本机已改好的密码；若全新部署，用 `.env` 里的 `WB_ADMIN_PASSWORD` 初始化号池管理员，用 `oxygen-api/.env` 的 `RELAY_ADMIN_PASSWORD`（或随机生成文件）初始化控制台管理员。**上线后删掉 `data/initial-admin-password.txt`、`oxygen-api/data/initial-admin-password.txt`**，避免明文留在磁盘上。

### 4. 启动上游调度服务（Docker，只绑 127.0.0.1:7863）

```bash
cd /opt/oxygen-api/upstream
cp ../deploy/linux/upstream-compose.override.yml docker-compose.override.yml
sudo chown -R 10001:10001 auths data
docker compose up -d --build
docker compose ps
curl -s http://127.0.0.1:7863/healthz || true    # 上游无 /healthz 也不影响，看容器状态即可
```

上游容器只在 `127.0.0.1:7863` 监听（override 文件限制了端口绑定），公网访问不到。

### 5. 用 systemd 托管号池引擎与控制台

```bash
sudo cp /opt/oxygen-api/deploy/linux/oxygen-pool.service /etc/systemd/system/
sudo cp /opt/oxygen-api/deploy/linux/oxygen-api.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now oxygen-pool oxygen-api
sudo systemctl status oxygen-pool oxygen-api --no-pager
```

自检：

```bash
curl -s http://127.0.0.1:7864/api/healthz       # {"ok":true,"service":"oxygen-api-pool"}
curl -s http://127.0.0.1:8020/api/healthz       # {"ok":true,"service":"oxygen-api",...}
```

### 6. Nginx 反代 + HTTPS（让 HTML 对外网开放）

```bash
# 1) 复制并修改 server_name / 证书路径
sudo cp /opt/oxygen-api/deploy/linux/nginx-oxygen-api.conf /etc/nginx/conf.d/oxygen-api.conf
sudo nano /etc/nginx/conf.d/oxygen-api.conf      # 把 api.example.com 换成你的域名
# 2) 用证书（certbot 一键申请 Let's Encrypt，或先上传腾讯云证书）
sudo apt install -y certbot python3-certbot-nginx
sudo certbot --nginx -d api.example.com
sudo nginx -t && sudo systemctl reload nginx
```

- 你的域名解析 A 记录指向服务器公网 IP。
- 配置里已包含：`proxy_buffering off`（流式 SSE 必须）、`proxy_read_timeout 600s`、`client_max_body_size 20m`。
- 腾讯云防火墙 / 安全组确认已放行 80、443。
- 打开 `https://api.example.com` 应看到 Oxygen Api 登录页（20 张老照片随机那张），登录 → 管理后台 →「号池管理」，应显示号池引擎已连接、调度服务状态正常（账号为 0 时未启动上游属正常，扫码加号后自动拉起）。
- 在后台「系统设置」把「对外地址」也填成 `https://api.example.com`。

### 7. 上线检查清单

- [ ] `curl -I http://127.0.0.1:7864` 外部不可达；`http://服务器IP:7864`、`:7863` 访问超时（安全组只开 22/80/443）
- [ ] 控制台登录用新密码，旧密码无效
- [ ] 号池管理页：号池引擎已连接；扫码能出二维码（手机 App 可扫）
- [ ] 创建一个测试邀请码 → 注册测试用户 → 建令牌 → `curl https://域名/v1/models` 返回 200，流式调用逐字输出
- [ ] `sudo systemctl enable` 已完成，服务器重启后两个服务自动拉起
- [ ] 备份脚本/计划：定期备份 `oxygen-api/data/oxygen.db`、`data/`、`upstream/config.json`、两份 `.env`

---

## 路线 B：先不买服务器，本机隧道立刻给外网看（最快 5 分钟）

适合演示或临时使用；**需要你电脑一直开机联网**，电脑一关外网就断。

1. **先在本机把两个服务跑起来**：双击桌面 `Oxygen Api` 快捷方式（或 `Oxygen Api.bat`）。
2. **改本机配置**（让控制台信任代理并知道对外地址）：
   - 编辑 `Oxygen Api\oxygen-api\.env`（项目根目录下）：
     ```env
     RELAY_TRUST_PROXY=1
     RELAY_PUBLIC_BASE_URL=https://你的隧道地址
     ```
   - 改完重启 `oxygen-api\start.bat`。
3. **装 cloudflared 并建隧道**（Cloudflare 免费，自动给你 HTTPS；也可换 frp / 花生壳）：
   ```powershell
   winget install Cloudflare.cloudflared
   # 临时随机域名（重启即变）：
   cloudflared tunnel --url http://127.0.0.1:8020
   ```
   输出里的 `https://xxxx.trycloudflare.com` 就是公网地址，发给别人能直接打开登录页。
   要固定域名就用 `cloudflared tunnel login` → `create` → 绑定自己的域名，再 `cloudflared tunnel run`。
4. **安全与注意**：
   - 隧道只映射 8020，不要映射 7864 / 7863。
   - 只靠邀请码注册；关闭不需要的注册入口可在「系统设置 → 注册开关」控制。
   - 流式调用若经过自己的 Nginx，请务必加 `proxy_buffering off`；cloudflared 默认透传 SSE。
   - 电脑休眠 / 断网 / 关机 → 地址立即失效。

---

## 一处容易踩的坑：为什么不能只把 HTML 传到静态托管

登录、邀请码注册、令牌管理、`/v1/*` 转发、SQLite、号池调度都在 Python 后端里，静态托管（Vercel / GitHub Pages / OSS 静态网站）只能放 HTML，无法执行后端；所以必须部署整个 Oxygen Api 控制台进程（路线 A）或把本机 8020 通过隧道暴露出去（路线 B）。

## 需要我直接帮你部署吗？

把下面这些信息给我就能继续（敏感信息可只贴非密码部分，密码你可以自己在服务器上填）：
1. 服务器公网 IP、登录方式（SSH 密钥或临时密码）或腾讯云地域/系统；
2. 是否已有域名、是否已备案；
3. 选择路线 A（正式上云）还是路线 B（临时隧道）。

或者你也可以只给我一句「按模板在服务器上跑」，我把第 1–6 步的命令整理成一份可直接粘贴执行的脚本清单。
