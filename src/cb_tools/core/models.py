"""Network, download, and WebUI state models."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, HttpUrl


class StreamInfo(BaseModel):
    model_name: str = Field(..., description="Broadcaster name")
    stream_url: HttpUrl = Field(..., description="HLS stream URL")


class DownloadRecord(BaseModel):
    """One broadcaster's latest download lifecycle."""

    model_name: str
    status: Literal["recording", "completed", "stopped", "failed"] = "recording"
    started_at: datetime
    ended_at: datetime | None = None
    output_file: str
    stream_url: str
    pid: int | None = None
    return_code: int | None = None
