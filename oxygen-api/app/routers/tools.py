# -*- coding: utf-8 -*-
"""实用工具 · 公开接口（无需登录）。

只暴露视频解析下载需要的四个接口：
    POST /api/tools/video/probe      解析链接，拿到视频信息 + 清晰度列表
    POST /api/tools/video/download   按解析结果开始下载任务
    GET  /api/tools/video/progress   查询任务进度
    GET  /api/tools/video/file/{id}  下载已完成文件到本机

公开接口有按 IP 的限流，防止被当成免费下载机；底层实现见 ``app/video_tools.py``。
"""
from __future__ import annotations

import logging
import re
import threading
import time

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from .. import video_tools as vt

logger = logging.getLogger("oxygen.tools")

router = APIRouter(prefix="/api/tools", tags=["tools"])

# ------------------------------------------------------------------ 按 IP 限流（进程内滑动窗口）

_RL_LOCK = threading.Lock()
_RL_HITS: dict[tuple[str, str], list[float]] = {}

# probe 每次都要起浏览器/调 yt-dlp，比较重；download 占带宽与磁盘
_LIMITS = {
    "probe": (20, 300),      # 每 IP 5 分钟最多 20 次解析
    "download": (8, 600),    # 每 IP 10 分钟最多 8 次下载
}


def _client_key(request: Request) -> str:
    """取真实客户端 IP：经本机 Caddy 反代时信任其写入的 X-Forwarded-For。"""
    host = (request.client.host if request.client else "") or ""
    if host in ("127.0.0.1", "::1", "testclient"):
        xff = request.headers.get("x-forwarded-for", "")
        if xff:
            return xff.split(",")[0].strip() or host
    return host or "unknown"


def _rate_ok(request: Request, bucket: str) -> bool:
    limit, window = _LIMITS[bucket]
    key = (_client_key(request), bucket)
    now = time.time()
    with _RL_LOCK:
        arr = [t for t in _RL_HITS.get(key, []) if now - t < window]
        if len(arr) >= limit:
            _RL_HITS[key] = arr
            return False
        arr.append(now)
        _RL_HITS[key] = arr
        if len(_RL_HITS) > 4000:
            for k in list(_RL_HITS):
                _RL_HITS[k] = [t for t in _RL_HITS[k] if now - t < 600]
                if not _RL_HITS[k]:
                    _RL_HITS.pop(k, None)
    return True


# ------------------------------------------------------------------ 请求模型

class ProbeIn(BaseModel):
    url: str = Field(default="", max_length=2000)


class DownloadIn(BaseModel):
    probe_id: str = Field(default="", max_length=120)
    format_id: str = Field(default="", max_length=160)


# ------------------------------------------------------------------ 接口

@router.post("/video/probe")
def video_probe(body: ProbeIn, request: Request) -> dict:
    """解析链接（支持整段分享口令，自动提取其中第一条链接）。"""
    if not _rate_ok(request, "probe"):
        raise HTTPException(status_code=429, detail="解析太频繁了，请稍等几分钟再试。")
    try:
        return vt.probe(body.url)
    except vt.VideoToolBusy as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from None
    except vt.VideoToolError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    except Exception:  # noqa: BLE001
        logger.exception("video probe crashed")
        raise HTTPException(status_code=500, detail="解析服务暂时不可用，请稍后再试。") from None


@router.post("/video/download")
def video_download(body: DownloadIn, request: Request) -> dict:
    """按解析结果创建一个下载任务（后台线程执行）。"""
    if not _rate_ok(request, "download"):
        raise HTTPException(status_code=429, detail="下载太频繁了，请稍等一会儿再试。")
    try:
        task = vt.start_download(body.probe_id, body.format_id)
    except vt.VideoToolBusy as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from None
    except vt.VideoToolError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    except Exception:  # noqa: BLE001
        logger.exception("video download start crashed")
        raise HTTPException(status_code=500, detail="下载服务暂时不可用，请稍后再试。") from None
    return {**task, "task_id": task["id"]}


@router.get("/video/progress")
def video_progress(id: str = Query(default="", max_length=80)) -> dict:
    """查询下载任务状态：starting / downloading / processing / finished / error / missing。"""
    if not re.fullmatch(r"[A-Za-z0-9_-]{0,80}", id or ""):
        return {"status": "missing"}
    return vt.get_task(id)


@router.get("/video/file/{task_id}")
def video_file(task_id: str):
    """把已完成的任务文件作为附件发回浏览器（保存到用户自己的设备）。"""
    if not re.fullmatch(r"[0-9a-f]{24,64}", task_id or ""):
        raise HTTPException(status_code=404, detail="文件不存在或已过期。")
    try:
        path = vt.task_file(task_id)
    except KeyError:
        raise HTTPException(status_code=404, detail="文件不存在或已过期，请重新解析下载。") from None
    filename = path.name
    return FileResponse(
        path,
        media_type="video/mp4",
        filename=filename,
        headers={"Cache-Control": "private, no-store"},
    )
