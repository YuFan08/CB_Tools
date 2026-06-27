"""Loguru 颜值担当, 配置终端颜色与格式。"""

import sys
from pathlib import Path

from loguru import logger


def setup_logger() -> None:
    """
    初始化项目日志。
    移除默认 handler, 添加自定义带颜色和上下文的 handler,
    同时增加文件持久化日志, 兼容多进程/异步 enqueue 安全。
    """
    logger.remove()

    # 颜值控定制配色: 灰色的时间, 紧凑的日志等级, 并保留原有的青色模块函数名
    console_format = (
        "<fg #909090>[{time:YYYY-MM-DD HH:mm:ss}]</fg #909090> - "
        "<level>{level}</level> - "
        "<cyan>{name}</cyan>:<cyan>{function}</cyan>:<cyan>{line}</cyan> - "
        "<level>{message}</level>"
    )

    # 终端输出带有颜色和高亮
    logger.add(
        sys.stderr,
        format=console_format,
        level="INFO",
        enqueue=True,  # 异步安全, 防止多协程争抢输出
        diagnose=True,  # 给到完整的堆栈上下文
    )

    # 文件输出: 去除颜色标签, 自动轮转和清理
    log_dir = Path("logs")
    log_dir.mkdir(exist_ok=True)
    file_format = "[{time:YYYY-MM-DD HH:mm:ss}] - {level} - {name}:{function}:{line} - {message}"

    logger.add(
        log_dir / "cb_tools_{time:YYYY-MM-DD}.log",
        format=file_format,
        level="DEBUG",  # 文件日志记录更详细的 DEBUG 信息
        rotation="10 MB",  # 文件大小达到 10MB 时自动切分
        retention="7 days",  # 保留最近 7 天的日志
        compression="zip",  # 历史日志自动压缩
        enqueue=True,
        diagnose=True,
    )
