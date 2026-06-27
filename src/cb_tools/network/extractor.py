"""Chaturbate stream URL extraction and HLS resolution selection."""

import re
from typing import Any
from urllib.parse import urljoin

import httpx
from loguru import logger
from pydantic import ValidationError

from cb_tools.core.models import StreamInfo


def parse_ajax_response(model_name: str, res_json: dict[str, Any]) -> StreamInfo | None:
    """Parse the AJAX response into validated stream information."""
    try:
        if res_json.get("room_status") != "public" or not res_json.get("url"):
            return None

        url = res_json["url"]
        if res_json.get("cmaf_edge"):
            url = url.replace("playlist.m3u8", "playlist_sfm4s.m3u8")
            url = re.sub(r"live-.+?amlst", "live-c-fhls/amlst", url)

        return StreamInfo.model_validate({"model_name": model_name, "stream_url": url})
    except ValidationError as exc:
        logger.error(f"提取到非法 URL (模型: {model_name}), 已拦截: {exc}")
    except Exception as exc:
        logger.exception(f"解析 {model_name} 的 AJAX 响应时出错: {exc}")
    return None


def _variant_score(stream_inf: str) -> tuple[int, int]:
    resolution = re.search(r"RESOLUTION=(\d+)x(\d+)", stream_inf)
    bandwidth = re.search(r"(?:AVERAGE-)?BANDWIDTH=(\d+)", stream_inf)
    pixels = int(resolution.group(1)) * int(resolution.group(2)) if resolution else 0
    bitrate = int(bandwidth.group(1)) if bandwidth else 0
    return pixels, bitrate


async def get_best_resolution_url(
    master_url: str,
    proxy_url: str | None = None,
    timeout_sec: int = 15,
) -> str:
    """Fetch an HLS master playlist and return its highest-quality variant."""
    try:
        async with httpx.AsyncClient(
            proxy=proxy_url,
            trust_env=False,
            follow_redirects=True,
            timeout=timeout_sec,
            headers={
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
                )
            },
        ) as client:
            response = await client.get(master_url)
            response.raise_for_status()
    except Exception as exc:
        logger.warning(f"获取分辨率列表失败, 将使用原始流地址: {exc}")
        return master_url

    lines = [line.strip() for line in response.text.splitlines() if line.strip()]
    variants: list[tuple[tuple[int, int], str]] = []
    for index, line in enumerate(lines):
        if not line.startswith("#EXT-X-STREAM-INF"):
            continue
        for candidate in lines[index + 1 :]:
            if candidate.startswith("#"):
                continue
            variants.append((_variant_score(line), urljoin(master_url, candidate)))
            break

    if not variants:
        return master_url
    return max(variants, key=lambda item: item[0])[1]
