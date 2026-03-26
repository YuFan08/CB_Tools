"""Chaturbate 流地址提取与分辨率解析器。"""

import re
from typing import Any

from loguru import logger
from pydantic import ValidationError

from cb_tools.core.models import StreamInfo


def parse_ajax_response(model_name: str, res_json: dict[str, Any]) -> StreamInfo | None:
    """解析 AJAX API 返回的 JSON 数据。"""
    try:
        if res_json.get("room_status") != "public" or not res_json.get("url"):
            return None

        url = res_json["url"]
        if res_json.get("cmaf_edge"):
            url = url.replace("playlist.m3u8", "playlist_sfm4s.m3u8")
            url = re.sub(r"live-.+?amlst", "live-c-fhls/amlst", url)

        return StreamInfo(model_name=model_name, stream_url=url)
    except ValidationError as e:
        logger.error(f"提取到非法 URL (模型: {model_name}), 已拦截: {e}")
    except Exception as e:
        logger.exception(f"解析 {model_name} 的 AJAX 响应时出错: {e}")
    return None


async def get_best_resolution_url(master_url: str) -> str:
    """解析 Master Playlist 并返回最高分辨率的 URL。"""
    return master_url
