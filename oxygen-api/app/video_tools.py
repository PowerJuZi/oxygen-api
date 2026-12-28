# -*- coding: utf-8 -*-
"""Oxygen Api 实用工具 · 视频解析下载（公开、免登录）。

把桌面版 VideoFetcher（yt-dlp + 抖音无头浏览器通道）移植成服务端模块。服务端是
多用户公网场景，所以额外做了下面的加固：

* 只接受抖音 / 哔哩哔哩的公开视频链接，避免被当成任意 URL 抓取器（SSRF）；
* 解析结果只保存在服务端内存，前端拿到的是随机 ``probe_id``；下载时只能选这次
  解析结果里的 ``format_id``，不能拿任意地址或任意格式来下载；
* 每 IP 限流、全局并发上限、任务/文件定时清理；
* 下载文件落在 ``DATA_DIR/tools/video/downloads/<task_id>/``，只能凭不可预测的
  ``task_id`` 取回，接口永远不返回服务器的绝对路径。
"""
from __future__ import annotations

import base64
import json
import logging
import os
import re
import secrets
import shutil
import socket
import ssl
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path

from . import config

logger = logging.getLogger("oxygen.video_tools")

# ------------------------------------------------------------------ 常量 / 路径

TOOLS_ROOT = config.DATA_DIR / "tools" / "video"
DOWNLOADS_DIR = TOOLS_ROOT / "downloads"
PROFILE_DIR = TOOLS_ROOT / "edge_profile"

PROBE_TTL = 30 * 60          # 解析结果 30 分钟有效
FILE_TTL = 6 * 3600          # 已完成任务的文件保留 6 小时
STALE_TTL = 2 * 3600         # 卡住的/失败的任务记录 2 小时后回收
MAX_TASKS = 200              # 内存任务记录上限
MAX_ACTIVE_DOWNLOADS = 2     # 全局同时下载上限

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

VIDEO_EXTS = (".mp4", ".mkv", ".flv", ".webm", ".mov", ".m4v", ".avi", ".mp3", ".m4a", ".wav")

# 允许公开解析的站点（子域名同样允许）
ALLOWED_DOMAINS = (
    "douyin.com", "iesdouyin.com",
    "bilibili.com", "b23.tv", "bili2233.cn",
)

_LOCK = threading.RLock()
_DOUYIN_LOCK = threading.Lock()
_PROBES: dict[str, dict] = {}
_TASKS: dict[str, dict] = {}


class VideoToolError(Exception):
    """可直接展示给用户的错误。"""


class VideoToolBusy(VideoToolError):
    """并发/限流类错误。"""


# ------------------------------------------------------------------ 小工具

def _ensure_dirs() -> None:
    DOWNLOADS_DIR.mkdir(parents=True, exist_ok=True)
    PROFILE_DIR.mkdir(parents=True, exist_ok=True)


def extract_url(text: str) -> str:
    m = re.search(r"https?://[^\s\u4e00-\u9fff\"'<>（）【】《》，。；：！？、]+", text or "")
    return m.group(0).rstrip(".,;:!?/\\，。；：！？、）】》」』\"'") if m else ""


def platform_of(url: str) -> str:
    host = (urllib.parse.urlparse(url).hostname or "").lower()
    if "douyin" in host or "iesdouyin" in host:
        return "抖音"
    if "bilibili" in host or "b23.tv" in host or "bili2233" in host:
        return "哔哩哔哩"
    return "其他站点"


def url_allowed(url: str) -> bool:
    """只放行 http/https 且域名在白名单内的链接。"""
    try:
        p = urllib.parse.urlparse(url)
    except Exception:  # noqa: BLE001
        return False
    if p.scheme not in ("http", "https"):
        return False
    if p.username or p.password:
        return False
    host = (p.hostname or "").lower().rstrip(".")
    if not host:
        return False
    for d in ALLOWED_DOMAINS:
        if host == d or host.endswith("." + d):
            return True
    return False


def human_size(n) -> str:
    try:
        n = float(n or 0)
    except (TypeError, ValueError):
        return ""
    if n <= 0:
        return ""
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


def find_browser() -> str | None:
    candidates = [
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        shutil.which("msedge") or "",
        shutil.which("chromium") or "",
        shutil.which("google-chrome") or "",
        shutil.which("chromium-browser") or "",
    ]
    for p in candidates:
        if p and os.path.isfile(p):
            return p
    return None


def find_ffmpeg() -> str | None:
    local = TOOLS_ROOT / "ffmpeg.exe"
    if local.is_file():
        return str(local)
    found = shutil.which("ffmpeg")
    if found:
        return found
    try:
        import imageio_ffmpeg  # type: ignore

        exe = imageio_ffmpeg.get_ffmpeg_exe()
        if exe and os.path.isfile(exe):
            return exe
    except Exception:  # noqa: BLE001
        pass
    return None


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _strip_ansi(s: str) -> str:
    return re.sub(r"\x1b\[[0-9;]*m", "", s or "")


def _load_yt_dlp():
    try:
        import yt_dlp  # type: ignore
    except Exception as exc:  # noqa: BLE001
        raise VideoToolError("服务器尚未安装 yt-dlp 依赖，请联系管理员。") from exc
    return yt_dlp


def _load_websocket():
    try:
        import websocket  # type: ignore
    except Exception as exc:  # noqa: BLE001
        raise VideoToolError("服务器缺少 websocket-client 依赖，暂时无法解析抖音链接。") from exc
    return websocket


# ------------------------------------------------------------------ 抖音：免登录浏览器通道

def _parse_douyin_detail(body: str):
    try:
        d = json.loads(body)
    except Exception:  # noqa: BLE001
        return None
    if not isinstance(d, dict) or d.get("status_code") not in (0, None):
        return None
    a = d.get("aweme_detail")
    if not isinstance(a, dict) or not a.get("aweme_id"):
        return None
    return a


def _douyin_formats(a: dict) -> list[dict]:
    v = a.get("video") or {}
    raw = []
    pa = v.get("play_addr") or {}
    if pa.get("url_list"):
        raw.append(pa)
    for br in v.get("bit_rate") or []:
        p = br.get("play_addr") or {}
        if p.get("url_list"):
            raw.append(p)

    grouped: dict[int, tuple] = {}
    for p in raw:
        urls = [u for u in (p.get("url_list") or []) if isinstance(u, str) and u.startswith("http")]
        if not urls:
            continue
        res = int(p.get("res_enum") or p.get("height") or 0)
        key = min(res, 1080) if res else 0
        size = int(p.get("data_size") or 0)
        if key not in grouped or size > grouped[key][0]:
            grouped[key] = (size, res, urls)

    items = []
    for key, (size, res, urls) in sorted(grouped.items(), reverse=True):
        fid = f"dy:{a['aweme_id']}:{key}"
        items.append({
            "format_id": fid,
            "label": f"{res}p" if res else "默认画质",
            "detail": "MP4 · 含声音 · 免登录直连",
            "height": res,
            "has_audio": True,
            "size": human_size(size),
            "fps": None,
            # 以下两个字段只在服务端内部使用，不会返回给前端
            "_urls": urls,
            "_data_size": size,
        })
    return items


# 分享页 SSR 通道用的安卓 UA：该 UA 才能拿到带 _ROUTER_DATA 的完整服务端渲染结果
_DOUYIN_ANDROID_UA = (
    "Mozilla/5.0 (Linux; Android 13; Pixel 7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36"
)


def _douyin_with_ratio(url: str, ratio: str) -> str:
    if re.search(r"ratio=[^&]+", url):
        return re.sub(r"ratio=[^&]+", "ratio=" + ratio, url)
    return url + ("&" if "?" in url else "?") + "ratio=" + ratio


def _douyin_ssr_detail(video_id: str) -> dict:
    """快路径：直接读 iesdouyin 分享页的服务端渲染数据（无需启动浏览器）。

    分享页的 video.play_addr 是 playwm 直链，可以按 ratio 参数拿到不同档位的
    视频；把 /playwm/ 换成 /play/ 通常是无水印版本，原地址保留作备用。
    """
    share_url = f"https://www.iesdouyin.com/share/video/{video_id}/"
    req = urllib.request.Request(share_url, headers={
        "User-Agent": _DOUYIN_ANDROID_UA,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "zh-CN,zh;q=0.9",
        "Referer": "https://www.douyin.com/",
    })
    try:
        with _urlopen(req, timeout=15) as resp:
            html = resp.read(3_000_000).decode("utf-8", "ignore")
    except Exception as exc:  # noqa: BLE001
        raise VideoToolError("抖音分享页访问失败，请稍后再试。") from exc
    m = re.search(r"window\._ROUTER_DATA\s*=\s*(\{.*?\})\s*</script>", html, re.S)
    if not m:
        raise VideoToolError("抖音分享页没有返回视频数据。")
    try:
        data = json.loads(m.group(1))
    except Exception as exc:  # noqa: BLE001
        raise VideoToolError("抖音分享页数据解析失败。") from exc
    loader = data.get("loaderData") or {}
    item = None
    for val in loader.values():
        if not isinstance(val, dict):
            continue
        res = val.get("videoInfoRes")
        if isinstance(res, dict):
            lst = res.get("item_list") or []
            if isinstance(lst, list) and lst and isinstance(lst[0], dict):
                item = lst[0]
                break
    if not item:
        raise VideoToolError("抖音分享页没有可用的视频信息（可能触发了验证或作品已删除）。")
    v = item.get("video") or {}
    urls = [u for u in ((v.get("play_addr") or {}).get("url_list") or []) if isinstance(u, str) and u.startswith("http")]
    if not urls:
        raise VideoToolError("该作品没有可下载的公开视频流（可能是图文或受限内容）。")
    base = urls[0]
    try:
        src_h = int(v.get("height") or 0)
    except (TypeError, ValueError):
        src_h = 0
    # 实测 1080p / 720p / 540p 三档能拿到不同码率；480p/360p 会回退到更大文件，
    # 所以只提供可靠的三档（源视频高度不够的档位不提供）。
    ratios = [r for r in (1080, 720, 540) if not src_h or src_h >= r]
    if not ratios:
        ratios = [540]
    formats = []
    for r in ratios:
        orig = _douyin_with_ratio(base, f"{r}p")
        plain = orig.replace("/playwm/", "/play/")
        candidates = [plain] if plain == orig else [plain, orig]
        formats.append({
            "format_id": f"dy:{video_id}:q{r}",
            "label": f"{r}p",
            "detail": "MP4 · 含声音 · 直连",
            "height": r,
            "has_audio": True,
            "size": "",
            "fps": None,
            "_urls": candidates,
            "_data_size": 0,
        })
    duration_ms = int(v.get("duration") or 0)
    duration = duration_ms // 1000
    cover = ""
    for key in ("cover", "origin_cover", "cover_original_scale"):
        c = v.get(key) or {}
        if c.get("url_list"):
            cover = c["url_list"][0]
            break
    if not cover:
        bt = v.get("big_thumbs") or []
        if bt and isinstance(bt[0], dict) and bt[0].get("url_list"):
            cover = bt[0]["url_list"][0]
    return {
        "platform": "抖音",
        "title": item.get("desc") or f"抖音视频 {video_id}",
        "uploader": (item.get("author") or {}).get("nickname") or "未知作者",
        "duration": f"{duration // 60:02d}:{duration % 60:02d}" if duration else "--:--",
        "cover": cover,
        "formats": formats,
    }


def _douyin_fetch_detail(url: str) -> dict:
    """抖音解析：先走分享页 SSR 快路径（不启浏览器、通常 1 秒内），
    失败时再退回无头浏览器网络拦截通道（可拿到更多码率，但耗时 ~20 秒）。"""
    url = _canonical_douyin_url(url)
    m = re.search(r"/video/(\d{15,25})", url)
    if m:
        try:
            return _douyin_ssr_detail(m.group(1))
        except Exception as exc:  # noqa: BLE001
            logger.info("douyin ssr channel failed, fallback to browser: %s", str(exc)[:160])
    if not _DOUYIN_LOCK.acquire(timeout=45):
        raise VideoToolBusy("抖音解析通道正忙，请稍后再试。")
    try:
        return _douyin_fetch_detail_locked(url)
    finally:
        _DOUYIN_LOCK.release()


_DOUYIN_ID_RE = re.compile(r"(?:/video/|/share/video/|modal_id=|aweme_id=|/note/)(\d{15,25})")


def _canonical_douyin_url(url: str) -> str:
    """把 v.douyin.com 分享短链 / iesdouyin 分享页都换成可被浏览器通道解析的
    https://www.douyin.com/video/<id> 页面（详情接口在该页面才稳定触发）。"""
    raw = url
    host = (urllib.parse.urlparse(url).hostname or "").lower()
    if host == "v.douyin.com" or host.endswith(".v.douyin.com"):
        try:
            req = urllib.request.Request(raw, headers={
                "User-Agent": USER_AGENT, "Accept": "text/html,application/xhtml+xml,*/*",
            })
            with _urlopen(req, timeout=18) as resp:
                final = resp.geturl()
                try:
                    resp.read(4096)
                except Exception:  # noqa: BLE001
                    pass
            if final:
                url = final
        except Exception as exc:  # noqa: BLE001
            logger.info("douyin short link resolve failed: %s", exc)
    m = _DOUYIN_ID_RE.search(url) or _DOUYIN_ID_RE.search(raw)
    return f"https://www.douyin.com/video/{m.group(1)}" if m else raw


def _douyin_fetch_detail_locked(url: str) -> dict:
    websocket = _load_websocket()
    browser = find_browser()
    if not browser:
        raise VideoToolError("服务器上没有找到 Edge / Chrome，暂时无法解析抖音链接。")

    _ensure_dirs()
    profile = str(PROFILE_DIR)
    port = _free_port()
    creationflags = 0x08000000 if os.name == "nt" else 0  # CREATE_NO_WINDOW，不弹黑框
    try:
        proc = subprocess.Popen(
            [
                browser, "--headless=new", "--disable-gpu", "--no-first-run",
                "--no-default-browser-check", "--disable-extensions",
                f"--remote-debugging-port={port}", f"--user-data-dir={profile}",
                "--window-size=1280,720", "about:blank",
            ],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=creationflags,
        )
    except OSError as exc:
        raise VideoToolError("无头浏览器启动失败，请稍后再试。") from exc

    ws = None
    try:
        target = None
        for _ in range(50):
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/json", timeout=1) as r:
                    tabs = json.load(r)
                target = next((t for t in tabs if t.get("type") == "page"), None)
                if target:
                    break
            except Exception:  # noqa: BLE001
                pass
            time.sleep(0.25)
        if not target:
            raise VideoToolError("无头浏览器启动超时，请稍后重试。")

        ws = websocket.create_connection(target["webSocketDebuggerUrl"], timeout=20)
        mid = 0
        pending = []
        detail_ids = []

        def send(method, params=None):
            nonlocal mid
            mid += 1
            ws.send(json.dumps({"id": mid, "method": method, "params": params or {}}))
            return mid

        def pump(timeout=0.6):
            ws.settimeout(timeout)
            stop = time.time() + timeout
            while time.time() < stop:
                try:
                    m = json.loads(ws.recv())
                except websocket.WebSocketTimeoutException:
                    break
                except Exception:  # noqa: BLE001
                    break
                if m.get("method") == "Network.responseReceived":
                    resp = m["params"]["response"]
                    if "aweme/detail" in resp.get("url", ""):
                        detail_ids.append((m["params"]["requestId"], resp["url"]))
                elif "id" in m:
                    pending.append(m)

        send("Network.enable")
        send("Page.enable")
        send("Network.setUserAgentOverride", {"userAgent": USER_AGENT, "acceptLanguage": "zh-CN,zh;q=0.9"})
        send("Page.navigate", {"url": url})
        pump(1.0)

        detail = None
        deadline = time.time() + 16
        while time.time() < deadline:
            pump(0.5)
            if detail_ids:
                for rid, _u in reversed(detail_ids):
                    req_id = send("Network.getResponseBody", {"requestId": rid})
                    pump(0.5)
                    for r in list(pending):
                        if r.get("id") != req_id:
                            continue
                        pending.remove(r)
                        res = r.get("result") or {}
                        body = res.get("body")
                        if body:
                            if res.get("base64Encoded"):
                                body = base64.b64decode(body).decode("utf-8", "ignore")
                            a = _parse_douyin_detail(body)
                            if a:
                                detail = a
                                break
                    if detail:
                        break
            if detail:
                break
        if not detail:
            raise VideoToolError("抖音页面没有返回有效视频详情：可能触发了人机验证、链接失效，或该作品不是公开视频。")

        items = _douyin_formats(detail)
        if not items:
            raise VideoToolError("该作品没有可下载的公开视频流（可能是图文或受限内容）。")

        vid = str(detail["aweme_id"])
        cover = ""
        for key in ("cover_original_scale", "cover", "origin_cover"):
            c = (detail.get("video") or {}).get(key) or {}
            if c.get("url_list"):
                cover = c["url_list"][0]
                break
        duration_ms = int((detail.get("video") or {}).get("duration") or 0)
        duration = duration_ms // 1000
        return {
            "platform": "抖音",
            "title": detail.get("desc") or f"抖音视频 {vid}",
            "uploader": (detail.get("author") or {}).get("nickname") or "未知作者",
            "duration": f"{duration // 60:02d}:{duration % 60:02d}" if duration else "--:--",
            "cover": cover,
            "formats": items,
        }
    except VideoToolError:
        raise
    except Exception as exc:  # noqa: BLE001
        logger.warning("douyin cdp failed: %s", exc)
        raise VideoToolError("抖音解析失败，请稍后重试（可能触发了人机验证，或链接已失效）。") from exc
    finally:
        if ws is not None:
            try:
                ws.close()
            except Exception:  # noqa: BLE001
                pass
        try:
            proc.terminate()
            proc.wait(timeout=4)
        except Exception:  # noqa: BLE001
            try:
                proc.kill()
            except Exception:  # noqa: BLE001
                pass


def _safe_douyin_name(title: str, vid: str) -> str:
    name = re.sub(r'[\\/:*?"<>|\r\n\t]', "_", title or "").strip()[:60] or f"douyin_{vid}"
    return f"{name}_[{vid}].mp4"


def _download_douyin_format(fmt: dict, dest_dir: Path, hook) -> None:
    fmt_id = str(fmt.get("format_id") or "")
    parts = fmt_id.split(":")
    if len(parts) != 3 or parts[0] != "dy":
        raise VideoToolError("无效的抖音清晰度")
    vid = parts[1]
    urls = fmt.get("_urls") or []
    if not urls:
        raise VideoToolError("解析结果已过期，请重新解析。")
    target = dest_dir / _safe_douyin_name(fmt.get("_title") or "", vid)
    tmp = target.with_suffix(".mp4.part")
    total = int(fmt.get("_data_size") or 0)
    last_tick = [0.0, 0]

    last_err: Exception | None = None
    for url in urls:
        try:
            req = urllib.request.Request(url, headers={
                "User-Agent": USER_AGENT, "Referer": "https://www.douyin.com/", "Accept": "*/*",
            })
            with _urlopen(req, timeout=30) as r, open(tmp, "wb") as f:
                total = int(r.headers.get("Content-Length") or total)
                while True:
                    chunk = r.read(256 * 1024)
                    if not chunk:
                        break
                    f.write(chunk)
                    now = time.time()
                    if now - last_tick[0] >= 0.4:
                        done = f.tell()
                        pct = f"{done * 100 / total:.1f}%" if total else "下载中"
                        spd = (done - last_tick[1]) / (now - last_tick[0])
                        hook({
                            "status": "downloading",
                            "percent": pct,
                            "speed": f"{human_size(spd)}/s",
                        })
                        last_tick = [now, done]
            os.replace(tmp, target)
            return
        except Exception as exc:  # noqa: BLE001
            last_err = exc
            try:
                if tmp.exists():
                    tmp.unlink()
            except OSError:
                pass
    raise VideoToolError(f"视频文件下载失败，请稍后重试。{str(last_err or '')[:120]}")


# ------------------------------------------------------------------ 哔哩哔哩：原生公开 API（服务器直连）
#
# 阿里云机房 IP 直接抓 www.bilibili.com 网页会被 412；而公开 API 在带上
# /x/frontend/finger/spi 发放的 buvid3/buvid4 后可以正常返回视频信息与 DASH 流。
# 所以 B 站走原生 API：view（标题/封面/CID）→ playurl（DASH 音视频流）→ 下载合并。
# 未登录时通常只开放到 480P；需要更高清晰度可把浏览器导出的 cookies.txt 放到
# data/tools/video/cookies.txt（会作为额外 Cookie 发送，仅管理员应接触该文件）。

_BILI_QN_LABEL = {
    127: "8K", 126: "杜比视界", 125: "HDR", 120: "4K", 116: "1080P60",
    112: "1080P+", 80: "1080P", 74: "720P60", 64: "720P", 32: "480P", 16: "360P",
}
_BILI_COOKIE = {"ts": 0.0, "value": ""}
_BILI_LOCK = threading.Lock()


class _BiliForbidden(Exception):
    """bilibili 返回 412。"""


def _ssl_context():
    try:
        import certifi  # type: ignore

        return ssl.create_default_context(cafile=certifi.where())
    except Exception:  # noqa: BLE001
        try:
            return ssl.create_default_context()
        except Exception:  # noqa: BLE001
            return None


def _urlopen(req, timeout: float = 20):
    """统一入口：https 请求使用 certifi CA（Windows 服务器系统根证书不一定完整）。"""
    target = req.full_url if hasattr(req, "full_url") else str(req)
    if target.lower().startswith("https://"):
        ctx = _ssl_context()
        if ctx is not None:
            return urllib.request.urlopen(req, timeout=timeout, context=ctx)
    return urllib.request.urlopen(req, timeout=timeout)


def _bilibili_extra_cookies() -> str:
    """可选：data/tools/video/cookies.txt（Netscape 格式或 key=value 行）。"""
    path = TOOLS_ROOT / "cookies.txt"
    if not path.is_file():
        return ""
    try:
        text = path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return ""
    pairs = []
    for line in text.splitlines():
        s = line.strip()
        if not s or s.startswith("#") and "\t" not in s:
            continue
        parts = line.split("\t")
        if len(parts) >= 7:
            if "bilibili" in parts[0].lower() and parts[5].strip() and parts[6].strip():
                pairs.append(f"{parts[5].strip()}={parts[6].strip()}")
        elif "=" in s and ";" not in s:
            pairs.append(s)
    return "; ".join(pairs)


def _bilibili_cookies(force: bool = False) -> str:
    with _BILI_LOCK:
        if not force and _BILI_COOKIE["value"] and time.time() - _BILI_COOKIE["ts"] < 3600:
            base = _BILI_COOKIE["value"]
        else:
            try:
                req = urllib.request.Request(
                    "https://api.bilibili.com/x/frontend/finger/spi",
                    headers={"User-Agent": USER_AGENT, "Referer": "https://www.bilibili.com/",
                             "Accept": "application/json, text/plain, */*"},
                )
                with _urlopen(req, timeout=15) as resp:
                    j = json.loads(resp.read().decode("utf-8", "ignore"))
                d = j.get("data") or {}
                b3, b4 = str(d.get("b_3") or ""), str(d.get("b_4") or "")
                if not b3:
                    raise VideoToolError("哔哩哔哩会话初始化失败，请稍后再试。")
                base = f"buvid3={b3}" + (f"; buvid4={b4}" if b4 else "")
                _BILI_COOKIE.update(ts=time.time(), value=base)
            except VideoToolError:
                raise
            except Exception as exc:  # noqa: BLE001
                logger.warning("bilibili cookie init failed: %s", exc)
                raise VideoToolError("无法连接哔哩哔哩接口，请稍后再试。") from exc
    extra = _bilibili_extra_cookies()
    return base + ("; " + extra if extra else "")


def _bili_get_json(url: str, cookie: str) -> dict:
    headers = {
        "User-Agent": USER_AGENT,
        "Referer": "https://www.bilibili.com/",
        "Origin": "https://www.bilibili.com",
        "Accept": "application/json, text/plain, */*",
        "Cookie": cookie,
    }
    req = urllib.request.Request(url, headers=headers)
    try:
        with _urlopen(req, timeout=18) as resp:
            raw = resp.read(3_000_000)
    except urllib.error.HTTPError as exc:
        if exc.code == 412:
            raise _BiliForbidden() from exc
        if exc.code == 404:
            raise VideoToolError("视频不存在或已被删除。") from exc
        raise VideoToolError(f"哔哩哔哩接口返回 HTTP {exc.code}，请稍后重试。") from exc
    try:
        return json.loads(raw.decode("utf-8", "ignore"))
    except Exception as exc:  # noqa: BLE001
        raise VideoToolError("哔哩哔哩接口返回了无法识别的内容，请稍后重试。") from exc


def _bili_api_retry(url: str) -> dict:
    """带 Cookie 请求 API；遇到 412 时刷新一次 buvid Cookie 再试。"""
    cookie = _bilibili_cookies()
    for attempt in range(2):
        try:
            return _bili_get_json(url, cookie)
        except _BiliForbidden:
            if attempt == 0:
                cookie = _bilibili_cookies(force=True)
                continue
            raise VideoToolError("哔哩哔哩接口暂时拒绝了请求（机房 IP 可能被风控），请稍后再试。") from None
    raise VideoToolError("哔哩哔哩接口暂时拒绝了请求，请稍后再试。")


def _dash_urls(item: dict) -> list[str]:
    urls: list[str] = []
    for key in ("baseUrl", "base_url"):
        u = item.get(key)
        if isinstance(u, str) and u.startswith("http") and u not in urls:
            urls.append(u)
    for key in ("backupUrl", "backup_url"):
        for u in item.get(key) or []:
            if isinstance(u, str) and u.startswith("http") and u not in urls:
                urls.append(u)
    return urls


def _resolve_bilibili_url(url: str) -> str:
    """展开 b23.tv 等短链；普通 bilibili.com 链接原样返回。"""
    host = (urllib.parse.urlparse(url).hostname or "").lower()
    if host in ("b23.tv", "bili2233.cn") or host.endswith(".b23.tv") or host.endswith(".bili2233.cn"):
        req = urllib.request.Request(url, headers={
            "User-Agent": USER_AGENT, "Referer": "https://www.bilibili.com/", "Accept": "text/html,application/xhtml+xml,*/*",
        })
        try:
            with _urlopen(req, timeout=18) as resp:
                final = resp.geturl()
                try:
                    resp.read(4096)
                except Exception:  # noqa: BLE001
                    pass
            return final or url
        except Exception as exc:  # noqa: BLE001
            logger.info("bilibili short link resolve failed: %s", exc)
            raise VideoToolError("短链接展开失败，请稍后重试，或直接粘贴完整的 bilibili.com 视频链接。") from exc
    return url


def _normalize_cover(url: str) -> str:
    u = str(url or "").strip()
    if u.startswith("//"):
        return "https:" + u
    if u.startswith("http://"):
        return "https://" + u[len("http://"):]
    return u if u.startswith("https://") else ""


def _bilibili_probe(url: str) -> dict:
    resolved = _resolve_bilibili_url(url)
    m = re.search(r"BV[0-9A-Za-z]{10}", resolved, re.I)
    bvid = m.group(0) if m else ""
    if not bvid:
        m = re.search(r"/video/av(\d+)", resolved, re.I) or re.search(r"[?&]aid=(\d+)", resolved)
        aid = m.group(1) if m else ""
    else:
        aid = ""
    if not bvid and not aid:
        raise VideoToolError("没有在链接里找到 BV 号，请复制完整的哔哩哔哩视频页面链接（番剧、直播等暂不支持）。")
    id_query = f"bvid={bvid}" if bvid else f"aid={aid}"
    tag = bvid or f"av{aid}"

    view = _bili_api_retry(f"https://api.bilibili.com/x/web-interface/view?{id_query}")
    code = view.get("code")
    if code != 0:
        if code == -404:
            raise VideoToolError("这个视频不存在或已被删除。")
        if code in (-403, 62002):
            raise VideoToolError("这个视频当前不可访问（可能需要登录、会员，或已被下架）。")
        raise VideoToolError(f"哔哩哔哩返回错误（{code}）：{view.get('message') or ''}")
    vd = view.get("data") or {}
    if vd.get("is_upower_exclusive") or vd.get("is_upower_preview") or vd.get("is_chargeable_season"):
        raise VideoToolError("这是充电专属 / 付费内容，暂不支持下载。")

    pages = vd.get("pages") or []
    pno = 1
    mp = re.search(r"[?&]p=(\d+)", url)
    if mp:
        try:
            pno = max(1, int(mp.group(1)))
        except ValueError:
            pno = 1
    page = pages[pno - 1] if 1 <= pno <= len(pages) else (pages[0] if pages else {})
    cid = page.get("cid") or vd.get("cid")
    if not cid:
        raise VideoToolError("没有拿到视频的 CID，无法解析播放地址。")
    title = str(vd.get("title") or "未命名视频")
    if len(pages) > 1 and page.get("part"):
        title = f"{title} P{pno} {page.get('part')}"
    duration = int(page.get("duration") or vd.get("duration") or 0)

    play_url = (
        f"https://api.bilibili.com/x/player/playurl?{id_query}&cid={cid}"
        "&qn=116&fnval=4048&fnver=0&fourk=1"
    )
    play = _bili_api_retry(play_url)
    pcode = play.get("code")
    if pcode != 0:
        if pcode in (-404, -403, 62002):
            raise VideoToolError("这个视频没有可用的公开播放地址（可能需要登录、会员或受地区限制）。")
        raise VideoToolError(f"哔哩哔哩播放地址接口返回错误（{pcode}）：{play.get('message') or ''}")
    pd = play.get("data") or {}
    dash = pd.get("dash") or {}
    raw_audios = [a for a in (dash.get("audio") or []) if isinstance(a, dict) and _dash_urls(a)]
    best_audio = None
    best_audio_score = None
    for a in raw_audios:
        is_aac = 1 if ("mp4a" in str(a.get("codecs") or "") or "mp4a" in str(a.get("mimeType") or "")) else 0
        score = (is_aac, int(a.get("bandwidth") or 0))
        if best_audio_score is None or score > best_audio_score:
            best_audio_score = score
            best_audio = a
    audio_urls = _dash_urls(best_audio) if best_audio else []
    audio_bw = int(best_audio.get("bandwidth") or 0) if best_audio else 0

    best_by_qn: dict[int, tuple] = {}
    for v in (dash.get("video") or []):
        if not isinstance(v, dict):
            continue
        urls = _dash_urls(v)
        if not urls:
            continue
        try:
            qn = int(v.get("id") or 0)
        except (TypeError, ValueError):
            qn = 0
        codecid = int(v.get("codecid") or 0)
        # 优先 H.264/AVC（兼容性最好），同编码里取码率最高的流
        score = (1 if codecid == 7 else 0, int(v.get("bandwidth") or 0))
        if qn not in best_by_qn or score > best_by_qn[qn][0]:
            best_by_qn[qn] = (score, v, urls)

    formats: list[dict] = []
    for qn, (_score, v, urls) in sorted(best_by_qn.items(), key=lambda kv: (int(kv[1][1].get("height") or 0), kv[0]), reverse=True):
        height = int(v.get("height") or 0)
        width = int(v.get("width") or 0)
        codecid = int(v.get("codecid") or 0)
        codec_name = {7: "H.264/AVC", 12: "H.265/HEVC", 13: "AV1"}.get(codecid, "视频")
        label = _BILI_QN_LABEL.get(qn) or (f"{height}P" if height else "默认画质")
        bw = int(v.get("bandwidth") or 0)
        est = int((bw + audio_bw) * duration / 8) if duration else 0
        try:
            fps = int(float(v.get("frameRate") or v.get("frame_rate") or 0)) or None
        except (TypeError, ValueError):
            fps = None
        formats.append({
            "format_id": f"bili:{tag}:{cid}:{qn}",
            "label": label,
            "detail": f"MP4 · 需合并音频 · {codec_name}" + (f" · {width}×{height}" if width and height else ""),
            "height": height,
            "has_audio": False,
            "size": ("约 " + human_size(est)) if est else "",
            "fps": fps,
            "_kind": "bili_dash",
            "_video_urls": urls,
            "_audio_urls": audio_urls,
            "_audio_bw": audio_bw,
            "_bandwidth": bw,
            "_duration": duration,
            "_tag": tag,
        })

    if not formats:
        durls: list[str] = []
        for seg in (pd.get("durl") or []):
            if not isinstance(seg, dict):
                continue
            for u in [seg.get("url")] + list(seg.get("backup_url") or seg.get("backupUrl") or []):
                if isinstance(u, str) and u.startswith("http") and u not in durls:
                    durls.append(u)
        if durls:
            ext = str(pd.get("format") or "mp4").lower()
            formats.append({
                "format_id": f"bili:{tag}:{cid}:durl",
                "label": "默认画质",
                "detail": f"{ext.upper()} · 含声音 · 直连",
                "height": 0,
                "has_audio": True,
                "size": human_size(pd.get("size") or 0),
                "fps": None,
                "_kind": "bili_durl",
                "_video_urls": durls,
                "_audio_urls": [],
                "_ext": ext if ext in ("mp4", "flv") else "mp4",
                "_tag": tag,
            })
    if not formats:
        raise VideoToolError("没有找到可下载的视频流（可能是番剧、付费、直播或受限内容）。")

    return {
        "platform": "哔哩哔哩",
        "title": title,
        "uploader": (vd.get("owner") or {}).get("name") or "未知作者",
        "duration": f"{duration // 60:02d}:{duration % 60:02d}" if duration else "--:--",
        "cover": _normalize_cover(vd.get("pic") or ""),
        "formats": formats,
    }


def _safe_video_name(title: str, tag: str, ext: str = "mp4") -> str:
    name = re.sub(r'[\\/:*?"<>|\r\n\t]', "_", title or "").strip().strip(". ")[:60] or "video"
    tag = re.sub(r"[^0-9A-Za-z_.-]", "", tag or "")[:40]
    return f"{name} [{tag}].{ext}" if tag else f"{name}.{ext}"


def _download_bilibili_dash(fmt: dict, dest_dir: Path, hook) -> None:
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        raise VideoToolError("服务器没有配置 ffmpeg，无法合并音视频。")
    video_urls = fmt.get("_video_urls") or []
    audio_urls = fmt.get("_audio_urls") or []
    if not video_urls:
        raise VideoToolError("播放地址已过期，请重新解析。")
    duration = int(fmt.get("_duration") or 0)
    est = int((int(fmt.get("_bandwidth") or 0) + int(fmt.get("_audio_bw") or 0)) * duration / 8)
    total_guess = max(est, 1)
    headers = {
        "User-Agent": USER_AGENT, "Referer": "https://www.bilibili.com/",
        "Origin": "https://www.bilibili.com", "Accept": "*/*",
    }
    state = {"done": 0, "last_t": 0.0, "last_bytes": 0}

    def stream(urls: list[str], dest: Path) -> None:
        last_err: Exception | None = None
        for u in urls:
            try:
                req = urllib.request.Request(u, headers=headers)
                with _urlopen(req, timeout=30) as resp, open(dest, "wb") as f:
                    cl = resp.headers.get("Content-Length")
                    if cl and cl.isdigit():
                        # 用实际返回的文件长度修正总进度估计
                        state.setdefault("known", 0)
                        state["known"] += int(cl)
                        if state["known"] > state.get("total", 0):
                            state["total"] = state["known"]
                    while True:
                        chunk = resp.read(256 * 1024)
                        if not chunk:
                            break
                        f.write(chunk)
                        state["done"] += len(chunk)
                        now = time.time()
                        if now - state["last_t"] >= 0.4:
                            total = max(total_guess, state.get("total", 0), state["done"])
                            pct = min(99.0, state["done"] * 100.0 / total)
                            spd = (state["done"] - state["last_bytes"]) / max(now - state["last_t"], 0.001)
                            hook({"status": "downloading", "percent": f"{pct:.1f}%", "speed": f"{human_size(spd)}/s"})
                            state["last_t"] = now
                            state["last_bytes"] = state["done"]
                return
            except Exception as exc:  # noqa: BLE001
                last_err = exc
        raise VideoToolError("视频流下载失败，请稍后重试。" + (f"（{str(last_err)[:80]}）" if last_err else ""))

    v_tmp = dest_dir / "_video.m4s"
    a_tmp = dest_dir / "_audio.m4s"
    out = dest_dir / _safe_video_name(fmt.get("_title") or "bilibili", str(fmt.get("_tag") or "bilibili"))
    try:
        stream(video_urls, v_tmp)
        has_audio = False
        if audio_urls:
            stream(audio_urls, a_tmp)
            has_audio = True
        hook({"status": "processing", "percent": "100%", "speed": ""})
        cmd = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-i", str(v_tmp)]
        if has_audio:
            cmd += ["-i", str(a_tmp), "-map", "0:v:0", "-map", "1:a:0", "-c", "copy", "-movflags", "+faststart", str(out)]
        else:
            cmd += ["-c", "copy", "-movflags", "+faststart", str(out)]
        cflags = 0x08000000 if os.name == "nt" else 0
        try:
            proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=600, creationflags=cflags)
        except subprocess.TimeoutExpired as exc:
            raise VideoToolError("合并音视频超时，请稍后重试。") from exc
        if proc.returncode != 0 or not out.is_file() or out.stat().st_size <= 0:
            logger.warning("bilibili ffmpeg merge failed: %s", (proc.stderr or b"")[-500:])
            raise VideoToolError("音视频合并失败，请稍后重试。")
    finally:
        for p in (v_tmp, a_tmp):
            try:
                if p.exists():
                    p.unlink()
            except OSError:
                pass


def _download_bilibili_durl(fmt: dict, dest_dir: Path, hook) -> None:
    urls = fmt.get("_video_urls") or []
    if not urls:
        raise VideoToolError("播放地址已过期，请重新解析。")
    ext = str(fmt.get("_ext") or "mp4")
    out = dest_dir / _safe_video_name(fmt.get("_title") or "bilibili", str(fmt.get("_tag") or "bilibili"), ext)
    headers = {
        "User-Agent": USER_AGENT, "Referer": "https://www.bilibili.com/",
        "Origin": "https://www.bilibili.com", "Accept": "*/*",
    }
    last_err: Exception | None = None
    for u in urls:
        try:
            req = urllib.request.Request(u, headers=headers)
            with _urlopen(req, timeout=30) as resp, open(out, "wb") as f:
                total = int(resp.headers.get("Content-Length") or 0)
                done = 0
                last_t = 0.0
                while True:
                    chunk = resp.read(256 * 1024)
                    if not chunk:
                        break
                    f.write(chunk)
                    done += len(chunk)
                    now = time.time()
                    if now - last_t >= 0.4:
                        pct = f"{done * 100 / total:.1f}%" if total else "下载中"
                        hook({"status": "downloading", "percent": pct, "speed": ""})
                        last_t = now
            return
        except Exception as exc:  # noqa: BLE001
            last_err = exc
            try:
                if out.exists():
                    out.unlink()
            except OSError:
                pass
    raise VideoToolError("视频下载失败，请稍后重试。" + (f"（{str(last_err)[:80]}）" if last_err else ""))


# ------------------------------------------------------------------ 解析（probe）

def _base_opts() -> dict:
    opts = {
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "noplaylist": True,
        "socket_timeout": 20,
        "retries": 2,
        "nocheckcertificate": False,
    }
    ff = find_ffmpeg()
    if ff:
        opts["ffmpeg_location"] = ff
    cookie = TOOLS_ROOT / "cookies.txt"
    if cookie.is_file():
        opts["cookiefile"] = str(cookie)
    return opts


def _extract_formats(info: dict) -> list[dict]:
    seen = set()
    items = []
    for f in info.get("formats") or []:
        if f.get("vcodec") == "none":
            continue
        height = int(f.get("height") or 0)
        ext = f.get("ext") or "mp4"
        has_audio = f.get("acodec") not in (None, "none")
        key = (height, ext, has_audio)
        if key in seen:
            continue
        seen.add(key)
        size = f.get("filesize") or f.get("filesize_approx") or 0
        note = f.get("format_note") or ""
        tag = "含声音" if has_audio else "需合并音频"
        label = f"{height}p" if height else "默认画质"
        items.append({
            "format_id": str(f.get("format_id")),
            "label": label,
            "detail": f"{ext.upper()} · {tag}" + (f" · {note}" if note else ""),
            "height": height,
            "has_audio": has_audio,
            "size": human_size(size),
            "fps": f.get("fps"),
        })
    items.sort(key=lambda x: (-x["height"], x["has_audio"], x["size"]))
    return items[:12]


def _friendly_error(exc: Exception) -> str:
    msg = str(exc)
    low = msg.lower()
    if "unsupported url" in low:
        return "暂时不支持这个链接，目前支持抖音、哔哩哔哩的公开视频页面或分享链接。"
    if "fresh cookies" in low or "403" in low or "forbidden" in low:
        return "平台暂时拒绝了请求（可能触发了人机验证）。请稍后重试，或换一个视频链接。"
    if "410" in low or "gone" in low or "deleted" in low or "not found" in low or "unavailable" in low:
        return "这个视频不存在、已删除或暂时无法访问。"
    if "private" in low or "login" in low or "sign in" in low or "cookies" in low:
        return "该内容需要登录、会员或受版权限制，暂不支持下载。"
    if "timed out" in low or "timeout" in low:
        return "解析超时，请稍后重试。"
    clean = re.sub(r"\s+", " ", msg).strip()
    return ("解析失败：" + clean[:160]) if clean else "解析失败，请稍后重试。"


def _ytdlp_probe(url: str) -> dict:
    yt_dlp = _load_yt_dlp()
    opts = _base_opts()
    opts["skip_download"] = True
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=False)
    except Exception as exc:  # noqa: BLE001
        logger.info("yt-dlp probe failed: %s", exc)
        raise VideoToolError(_friendly_error(exc)) from exc
    if not isinstance(info, dict):
        raise VideoToolError("解析失败：没有拿到视频信息。")
    if info.get("_type") == "playlist":
        entries = info.get("entries") or []
        first = next((e for e in entries if e), None)
        if not first:
            raise VideoToolError("这是一个空列表或需要登录的合集，暂不支持。")
        info = first
    duration = int(info.get("duration") or 0)
    formats = _extract_formats(info)
    if not formats:
        raise VideoToolError("没有找到可下载的视频格式（可能是直播、图文或受限内容）。")
    return {
        "platform": platform_of(url),
        "title": info.get("title") or "未命名视频",
        "uploader": info.get("uploader") or info.get("channel") or "未知作者",
        "duration": f"{duration // 60:02d}:{duration % 60:02d}" if duration else "--:--",
        "cover": info.get("thumbnail") or "",
        "formats": formats,
    }


def _public_format(f: dict) -> dict:
    return {
        "format_id": f.get("format_id"),
        "label": f.get("label"),
        "detail": f.get("detail"),
        "height": f.get("height"),
        "has_audio": bool(f.get("has_audio")),
        "size": f.get("size") or "",
        "fps": f.get("fps"),
    }


def _rm_task_dir(tid: str) -> None:
    if not re.fullmatch(r"[0-9a-f]{24,64}", tid or ""):
        return
    p = DOWNLOADS_DIR / tid
    try:
        if p.is_dir():
            shutil.rmtree(p, ignore_errors=True)
    except OSError:
        pass


def _sweep_locked() -> None:
    """清理过期的解析结果、任务记录与下载文件（调用方需持有 _LOCK）。"""
    now = time.time()
    for pid in [k for k, v in _PROBES.items() if now - v["ts"] > PROBE_TTL]:
        _PROBES.pop(pid, None)
    expired = []
    for tid, t in list(_TASKS.items()):
        age = now - float(t.get("created") or 0)
        if t.get("status") in ("starting", "downloading", "processing"):
            if age > STALE_TTL:
                t.update(status="error", error="任务超时，已中止")
                expired.append(tid)
        elif age > (FILE_TTL if t.get("status") == "finished" else STALE_TTL):
            expired.append(tid)
    # 超过上限时，按创建时间从旧到新淘汰已结束的任务
    finished = sorted(
        (tid for tid, t in _TASKS.items() if tid not in expired and t.get("status") not in ("starting", "downloading", "processing")),
        key=lambda x: float(_TASKS[x].get("created") or 0),
    )
    while len(_TASKS) - len(expired) > MAX_TASKS and finished:
        expired.append(finished.pop(0))
    for tid in expired:
        _TASKS.pop(tid, None)
        _rm_task_dir(tid)


def probe(text: str) -> dict:
    """解析一段文本里的视频链接，返回公开信息和 probe_id。"""
    url = extract_url(text)
    if not url:
        raise VideoToolError("没找到 http/https 链接，请粘贴完整地址或整段分享口令。")
    if len(url) > 800:
        raise VideoToolError("链接过长，请确认粘贴的是视频分享链接。")
    if not url_allowed(url):
        raise VideoToolError("目前只支持抖音、哔哩哔哩的公开视频链接。")

    _ensure_dirs()
    platform = platform_of(url)
    try:
        if platform == "抖音":
            data = _douyin_fetch_detail(url)
        elif platform == "哔哩哔哩":
            data = _bilibili_probe(url)
        else:
            data = _ytdlp_probe(url)
    except VideoToolError:
        raise
    except Exception as exc:  # noqa: BLE001
        logger.warning("video probe error: %s", exc)
        raise VideoToolError(_friendly_error(exc)) from exc

    formats = data.get("formats") or []
    if not formats:
        raise VideoToolError("没有找到可下载的格式。")
    probe_id = secrets.token_urlsafe(18)
    with _LOCK:
        _sweep_locked()
        if len(_PROBES) > 300:
            for k in sorted(_PROBES, key=lambda x: _PROBES[x]["ts"])[:100]:
                _PROBES.pop(k, None)
        _PROBES[probe_id] = {
            "ts": time.time(),
            "url": url,
            "platform": data.get("platform") or platform,
            "title": data.get("title") or "未命名视频",
            "formats": formats,
        }
    return {
        "probe_id": probe_id,
        "platform": data.get("platform") or platform,
        "title": data.get("title") or "未命名视频",
        "uploader": data.get("uploader") or "未知作者",
        "duration": data.get("duration") or "--:--",
        "cover": data.get("cover") or "",
        "formats": [_public_format(f) for f in formats],
    }


# ------------------------------------------------------------------ 下载（task）

def _public_task(t: dict) -> dict:
    out = {
        "id": t.get("id"),
        "status": t.get("status"),
        "percent": t.get("percent") or "0%",
        "speed": t.get("speed") or "",
        "title": t.get("title") or "",
        "platform": t.get("platform") or "",
        "size": human_size(t.get("size") or 0),
        "error": t.get("error") or "",
    }
    if t.get("status") == "finished":
        out["available"] = True
    return out


def start_download(probe_id: str, format_id: str) -> dict:
    _ensure_dirs()
    with _LOCK:
        _sweep_locked()
        pe = _PROBES.get(str(probe_id or ""))
        if not pe or time.time() - pe["ts"] > PROBE_TTL:
            raise VideoToolError("解析结果已过期，请重新解析。")
        fmt = next((f for f in pe["formats"] if str(f.get("format_id")) == str(format_id)), None)
        if not fmt:
            raise VideoToolError("所选清晰度不存在，请重新解析。")
        active = [t for t in _TASKS.values() if t.get("status") in ("starting", "downloading", "processing")]
        if len(active) >= MAX_ACTIVE_DOWNLOADS:
            raise VideoToolBusy("当前下载任务较多，请稍后再试。")
        if len(_TASKS) >= MAX_TASKS:
            _sweep_locked()
            if len(_TASKS) >= MAX_TASKS:
                raise VideoToolBusy("下载任务已满，请稍后再试。")
        tid = secrets.token_hex(16)
        task_dir = DOWNLOADS_DIR / tid
        task_dir.mkdir(parents=True, exist_ok=True)
        task = {
            "id": tid,
            "status": "starting",
            "percent": "0%",
            "speed": "",
            "title": pe["title"],
            "platform": pe["platform"],
            "format_id": str(format_id),
            "format_label": fmt.get("label") or "",
            "has_audio": bool(fmt.get("has_audio")),
            "created": time.time(),
            "started": time.time(),
            "size": 0,
            "error": "",
            "_url": pe["url"],
            "_format": fmt,
        }
        _TASKS[tid] = task
    th = threading.Thread(target=_run_download, args=(tid,), daemon=True, name=f"video-dl-{tid[:6]}")
    th.start()
    return _public_task(task)


def _task_dir(tid: str) -> Path:
    return DOWNLOADS_DIR / tid


def _run_download(tid: str) -> None:
    task_dir = _task_dir(tid)
    try:
        with _LOCK:
            task = _TASKS.get(tid)
            if not task:
                return
            url = task["_url"]
            fmt = dict(task["_format"])
            fmt["_title"] = task.get("title") or ""

        def hook(d):
            st = d.get("status")
            with _LOCK:
                t = _TASKS.get(tid)
                if not t:
                    return
                if st == "downloading":
                    pct = _strip_ansi(d.get("_percent_str") or d.get("percent") or "0%").strip()
                    t.update(status="downloading", percent=pct or t.get("percent") or "0%")
                    speed = d.get("_speed_str") or d.get("speed")
                    if speed:
                        t["speed"] = _strip_ansi(speed).strip()
                elif st == "processing":
                    t.update(status="processing", percent="100%", speed="")
                elif st == "finished":
                    # 单文件下完并不代表结束：yt-dlp 可能还要用 ffmpeg 合并音视频
                    t.update(status="processing", percent="100%", speed="")

        kind = str(fmt.get("_kind") or "")
        if str(fmt.get("format_id", "")).startswith("dy:"):
            _download_douyin_format(fmt, task_dir, hook)
        elif kind == "bili_dash":
            _download_bilibili_dash(fmt, task_dir, hook)
        elif kind == "bili_durl":
            _download_bilibili_durl(fmt, task_dir, hook)
        else:
            yt_dlp = _load_yt_dlp()
            opts = _base_opts()
            opts.update({
                "format": str(fmt["format_id"]) if fmt.get("has_audio") else f"{fmt['format_id']}+bestaudio/best",
                "merge_output_format": "mp4",
                "outtmpl": str(task_dir / "%(title).40s_[%(id)s].%(ext)s"),
                "progress_hooks": [hook],
                "windowsfilenames": True,
                "overwrites": True,
            })
            with yt_dlp.YoutubeDL(opts) as ydl:
                ydl.extract_info(url, download=True)

        files = [p for p in task_dir.iterdir() if p.is_file() and p.suffix.lower() in VIDEO_EXTS and p.stat().st_size > 0]
        if not files:
            raise VideoToolError("下载完成但未找到输出文件，请重试。")
        out = max(files, key=lambda p: p.stat().st_size)
        with _LOCK:
            t = _TASKS.get(tid)
            if not t:
                return
            t.update(status="finished", percent="100%", speed="", size=out.stat().st_size,
                     _filename=out.name, finished=time.time())
            t.pop("error", None)
            logger.info("video task %s finished: %s (%s bytes)", tid[:8], out.name, out.stat().st_size)
    except VideoToolError as exc:
        _fail_task(tid, str(exc))
    except Exception as exc:  # noqa: BLE001
        logger.warning("video task %s failed: %s", tid[:8], exc)
        _fail_task(tid, _friendly_error(exc))
    finally:
        with _LOCK:
            t = _TASKS.get(tid)
            if t:
                t.pop("_url", None)
                t.pop("_format", None)


def _fail_task(tid: str, message: str) -> None:
    with _LOCK:
        t = _TASKS.get(tid)
        if t:
            t.update(status="error", error=(message or "下载失败")[:300], speed="")


def get_task(task_id: str) -> dict:
    with _LOCK:
        t = _TASKS.get(str(task_id or ""))
        if not t:
            return {"status": "missing"}
        return _public_task(t)


def task_file(task_id: str) -> Path:
    with _LOCK:
        t = _TASKS.get(str(task_id or ""))
        if not t:
            raise KeyError("missing")
        if t.get("status") != "finished":
            raise KeyError("not ready")
        name = t.get("_filename")
        if not name:
            raise KeyError("missing")
        p = _task_dir(str(t["id"])) / name
        if not p.is_file():
            raise KeyError("missing")
        return p


# ------------------------------------------------------------------ 模块热身 / 清理

def warmup() -> None:
    """进程启动时调用：创建目录并顺带清理上次运行遗留的下载文件。"""
    try:
        _ensure_dirs()
        now = time.time()
        for d in DOWNLOADS_DIR.iterdir():
            try:
                if d.is_dir() and now - d.stat().st_mtime > FILE_TTL:
                    shutil.rmtree(d, ignore_errors=True)
            except OSError:
                continue
    except Exception as exc:  # noqa: BLE001
        logger.warning("video tools warmup skipped: %s", exc)
