from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Optional

from async_yt_dlp import (
    AsyncYTDLP,
    YTDLPOptions,
    FormatSelector,
    OutputTemplate,
    VideoContainer,
)
from nonebot.log import logger

# 下载目录：相对于当前文件的绝对路径
DOWNLOAD_DIR = Path(__file__).resolve().parent / "bilidownload"
DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)


class TaskStatus(str, Enum):
    PENDING = "pending"          # 等待用户确认
    DOWNLOADING = "downloading"  # 正在下载
    CANCELLED = "cancelled"      # 用户主动取消
    COMPLETED = "completed"      # 下载完成
    FAILED = "failed"            # 下载失败


@dataclass
class DownloadTask:
    user_id: int
    url: str
    status: TaskStatus = TaskStatus.PENDING
    title: str = ""
    duration: Optional[float] = None
    uploader: str = ""
    asyncio_task: Optional[asyncio.Task] = field(default=None, repr=False)
    filepath: Optional[Path] = None
    error: Optional[str] = None


class DownloadManager:
    """每个用户同一时间最多持有一个下载任务。"""

    def __init__(self) -> None:
        self._tasks: dict[int, DownloadTask] = {}
        self._lock = asyncio.Lock()

    def get(self, user_id: int) -> Optional[DownloadTask]:
        return self._tasks.get(user_id)

    def exists_active(self, user_id: int) -> bool:
        task = self._tasks.get(user_id)
        return task is not None and task.status in (
            TaskStatus.PENDING,
            TaskStatus.DOWNLOADING,
        )

    async def register(self, task: DownloadTask) -> bool:
        """注册新任务；若用户已有活跃任务则返回 False。"""
        async with self._lock:
            if self.exists_active(task.user_id):
                return False
            self._tasks[task.user_id] = task
            return True

    async def remove(self, user_id: int) -> Optional[DownloadTask]:
        async with self._lock:
            return self._tasks.pop(user_id, None)

    def list_all(self) -> list[DownloadTask]:
        return list(self._tasks.values())

    async def cancel(self, user_id: int) -> bool:
        """取消指定用户的下载任务。"""
        task = self._tasks.get(user_id)
        if task is None or task.status != TaskStatus.DOWNLOADING:
            return False
        if task.asyncio_task and not task.asyncio_task.done():
            task.asyncio_task.cancel()
        task.status = TaskStatus.CANCELLED
        return True


manager = DownloadManager()


async def fetch_info(url: str) -> Optional[dict]:
    """仅提取元数据，不下载。返回 dict 供调用方使用。"""
    try:
        async with AsyncYTDLP() as ytdlp:
            info = await ytdlp.extract_info(url)
            return {
                "title": info.title,
                "duration": info.duration_seconds,
                "uploader": info.uploader,
            }
    except Exception as e:
        logger.warning(f"提取 B 站视频信息失败: {e}")
        return None


async def perform_download(task: DownloadTask) -> None:
    """在独立 asyncio.Task 中执行，不阻塞事件循环。"""
    task.status = TaskStatus.DOWNLOADING

    options = YTDLPOptions(
        format=FormatSelector.preset_max_quality(),  # B站 DASH，yt-dlp 会自动调 ffmpeg 合并
        container=VideoContainer.MP4,
        output_path=DOWNLOAD_DIR,
        output_template=OutputTemplate.title_only(),
    )

    try:
        async with AsyncYTDLP(default_options=options) as ytdlp:
            result = await ytdlp.download(task.url)
            task.filepath = Path(result.filepath)
            task.status = TaskStatus.COMPLETED
            logger.info(f"B站视频下载完成: {task.filepath}")

    except asyncio.CancelledError:
        task.status = TaskStatus.CANCELLED
        logger.info(f"用户 {task.user_id} 的下载任务已取消")
        # 清理可能残留的 .part 或 .ytdl 文件
        for pattern in ("*.part", "*.ytdl"):
            for f in DOWNLOAD_DIR.glob(pattern):
                try:
                    f.unlink(missing_ok=True)
                except OSError:
                    pass

    except Exception as e:
        task.status = TaskStatus.FAILED
        task.error = str(e)
        logger.exception(f"B站视频下载失败: {e}")