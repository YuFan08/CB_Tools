"""无状态工具集: 磁盘监控与系统依赖检查。"""

import shutil
from pathlib import Path

import psutil
from loguru import logger

from cb_tools.core.exceptions import DiskSpaceFullError, FFmpegDependencyError


def verify_ffmpeg_installation() -> None:
    """
    检查系统中是否存在 ffmpeg 命令。
    解决 Ubuntu/Windows 差异, 依赖系统的 PATH 环境变量进行查找。
    """
    if not shutil.which("ffmpeg"):
        msg = "未能在系统 PATH 中找到 'ffmpeg' 命令。请先安装 FFmpeg。"
        raise FFmpegDependencyError(msg)

    logger.debug("FFmpeg 依赖检查通过。")


def verify_disk_space(download_dir: Path, threshold_percent: int) -> None:
    """
    检查下载目录所在磁盘的使用率是否超过配置的阈值。
    """
    # 确保目标路径存在, 否则在部分系统下 psutil 可能会抛出异常
    download_dir.mkdir(parents=True, exist_ok=True)

    # 通过提取目录所在的锚点 (Windows: C:\\ , Linux: / ) 获取整体磁盘使用率
    target_path = str(download_dir.resolve().anchor)
    usage = psutil.disk_usage(target_path)

    if usage.percent >= threshold_percent:
        msg = (
            f"磁盘空间不足! 当前使用率 {usage.percent}% "
            f"达到/超过设定的安全阈值 {threshold_percent}%"
        )
        raise DiskSpaceFullError(msg)
