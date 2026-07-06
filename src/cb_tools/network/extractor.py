"""Chaturbate stream URL extraction."""

from typing import Any

from loguru import logger
from pydantic import ValidationError

from cb_tools.core.models import StreamInfo


def parse_ajax_response(model_name: str, res_json: dict[str, Any]) -> StreamInfo | None:
    """Parse the AJAX response into validated stream information."""
    try:
        if res_json.get("room_status") != "public" or not res_json.get("url"):
            return None

        return StreamInfo.model_validate(
            {"model_name": model_name, "stream_url": res_json["url"]}
        )
    except ValidationError as exc:
        logger.error(f"提取到非法 URL (模型: {model_name}), 已拦截: {exc}")
    except Exception as exc:
        logger.exception(f"解析 {model_name} 的 AJAX 响应时出错: {exc}")
    return None
