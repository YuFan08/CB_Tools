"""网络与业务状态流的 Pydantic 模型。"""

from pydantic import BaseModel, Field, HttpUrl


class StreamInfo(BaseModel):
    """成功解析到的直播流信息"""

    model_name: str = Field(..., description="主播名称")
    stream_url: HttpUrl = Field(..., description="m3u8 直播流地址")


class DownloadState(BaseModel):
    """下载进程状态跟踪"""

    model_name: str = Field(..., description="主播名称")
    is_active: bool = Field(default=False, description="当前是否正在下载")
    pid: int | None = Field(default=None, description="FFmpeg 子进程 ID")
