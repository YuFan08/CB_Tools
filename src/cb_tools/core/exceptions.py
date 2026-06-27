"""Domain exceptions."""


class ConfigLoadError(Exception):
    """配置加载与校验异常"""


class FFmpegDependencyError(Exception):
    """FFmpeg 环境依赖缺失或异常"""


class DiskSpaceFullError(Exception):
    """磁盘空间达到阈值异常处理"""
