"""Small HTTP endpoints used by the studio UI (asset upload)."""

from __future__ import annotations

import logging
import os
import uuid

from aiohttp import web

import folder_paths

LOG = logging.getLogger("XingQi.H3")
UPLOAD_SUBDIR = "xingqi_h3"
ALLOWED_EXT = {
    ".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif",
    ".mp4", ".mov", ".webm", ".mkv", ".avi", ".m4v",
    ".mp3", ".wav", ".flac", ".ogg", ".m4a", ".aac", ".opus",
}


def _upload_dir() -> str:
    d = os.path.join(folder_paths.get_input_directory(), UPLOAD_SUBDIR)
    os.makedirs(d, exist_ok=True)
    return d


async def _upload(request):
    try:
        post = await request.post()
        file = post.get("file")
        if file is None:
            return web.json_response({"ok": False, "error": "没有收到文件字段 file"}, status=400)
        raw_name = getattr(file, "filename", "") or "asset.bin"
        ext = os.path.splitext(raw_name)[1].lower()
        if ext not in ALLOWED_EXT:
            return web.json_response({"ok": False, "error": f"不支持的文件类型：{ext or '无扩展名'}"}, status=400)
        data = file.file.read()
        if not data:
            return web.json_response({"ok": False, "error": "文件为空"}, status=400)
        name = uuid.uuid4().hex[:16] + ext
        directory = _upload_dir()
        with open(os.path.join(directory, name), "wb") as fh:
            fh.write(data)
        rel = f"{UPLOAD_SUBDIR}/{name}"
        return web.json_response({
            "ok": True,
            "name": rel,
            "url": f"/view?filename={name}&type=input&subfolder={UPLOAD_SUBDIR}",
            "size": len(data),
        })
    except Exception as exc:  # pragma: no cover - defensive
        LOG.warning("upload failed: %s", exc)
        return web.json_response({"ok": False, "error": str(exc)}, status=500)


def register_routes() -> bool:
    try:
        from server import PromptServer
        if PromptServer.instance is None:
            return False
        routes = PromptServer.instance.routes
        routes.post("/xingqi_h3/upload")(_upload)
        return True
    except Exception as exc:
        LOG.warning("XingQi routes not registered: %s", exc)
        return False
