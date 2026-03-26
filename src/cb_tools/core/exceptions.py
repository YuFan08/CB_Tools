"""业务异常定义。严禁使用裸捕获 (except Exception:)。"""


class CBToolsError(Exception):
    """项目全局基础异常"""


class ConfigLoadError(CBToolsError):
    """配置加载与校验异常"""


class NetworkFetchError(CBToolsError):
    """网络请求异常 (如超时、连接断开)"""


class StreamNotFoundError(CBToolsError):
    """无法从网页流中解析出 m3u8 地址"""


class FFmpegDependencyError(CBToolsError):
    """FFmpeg 环境依赖缺失或异常"""


class DiskSpaceFullError(CBToolsError):
    """磁盘空间达到阈值异常处理"""
