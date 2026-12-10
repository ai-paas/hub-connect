import math
import os

from fastapi import HTTPException

from app.core.config import settings


def format_size(size_bytes):
    if size_bytes is None or size_bytes == 0:
        return "Unknown"

    size_name = ("B", "KB", "MB", "GB", "TB", "PB", "EB", "ZB", "YB")
    i = int(math.floor(math.log(size_bytes, 1024)))
    p = math.pow(1024, i)
    s = round(size_bytes / p, 2)

    return f"{s} {size_name[i]}"


def resolve_download_dir(download_dir: str) -> str:
    """Map the client's download_dir onto DOWNLOAD_BASE_DIR and create it.

    Only a relative path that stays under DOWNLOAD_BASE_DIR (after resolving
    symlinks and "..") is accepted. Without DOWNLOAD_BASE_DIR the feature is off.
    """
    if not settings.DOWNLOAD_BASE_DIR:
        raise HTTPException(status_code=400, detail="download_dir is disabled on this server")
    # ":" also blocks Windows drive paths (C:/x, C:x) when the server runs on Linux
    if os.path.isabs(download_dir) or download_dir.startswith("~") or ":" in download_dir:
        raise HTTPException(status_code=400, detail="download_dir must be a relative path")
    base = os.path.realpath(settings.DOWNLOAD_BASE_DIR)
    target = os.path.realpath(os.path.join(base, download_dir))
    if os.path.commonpath([base, target]) != base:
        raise HTTPException(status_code=400, detail="Invalid download_dir")
    os.makedirs(target, exist_ok=True)
    return target
