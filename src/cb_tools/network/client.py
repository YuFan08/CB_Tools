"""基于 httpx 和 Tenacity 的防弹网络并发层。"""

import asyncio
from typing import Any, Self

import httpx
from loguru import logger
from tenacity import (
    AsyncRetrying,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)


class StreamMonitorClient:
    """管理并发网络请求, 内置重试与连接池复用。"""

    def __init__(self, api_url: str, timeout_sec: int = 15) -> None:
        self._api_url = api_url
        self._timeout = timeout_sec
        self._headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/124.0.0.0 Safari/537.36"
            ),
            "X-Requested-With": "XMLHttpRequest",
        }
        self._client: httpx.AsyncClient | None = None

    async def __aenter__(self) -> Self:
        self._client = httpx.AsyncClient(
            headers=self._headers,
            timeout=self._timeout,
            http2=True,
            follow_redirects=True,
            limits=httpx.Limits(max_connections=100, max_keepalive_connections=20),
        )
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb) -> None:  # type: ignore
        if self._client:
            await self._client.aclose()
            self._client = None

    async def request(self, method: str, url: str, **kwargs: Any) -> httpx.Response | None:
        if not self._client:
            msg = "必须在异步上下文 `async with` 中使用 StreamMonitorClient。"
            raise RuntimeError(msg)

        try:
            async for attempt in AsyncRetrying(
                stop=stop_after_attempt(3),
                wait=wait_exponential(multiplier=1, min=2, max=10),
                retry=retry_if_exception_type((httpx.RequestError, httpx.TimeoutException)),
                reraise=True,
            ):
                with attempt:
                    resp = await self._client.request(method, url, **kwargs)
                    resp.raise_for_status()
                    return resp
        except httpx.HTTPStatusError as e:
            if e.response.status_code == httpx.codes.NOT_FOUND:
                return None
            logger.warning(f"请求 {url} 失败: {e.response.status_code}")
        except Exception as e:
            logger.warning(f"请求 {url} 发生错误: {e}")
        return None

    async def fetch_api_stream_info(self, model_name: str) -> dict[str, Any] | None:
        """通过 AJAX API 获取主播的流信息。"""
        data = {"room_slug": model_name, "bandwidth": "high"}
        resp = await self.request("POST", self._api_url, data=data)
        if resp:
            try:
                return resp.json()  # type: ignore
            except Exception as e:
                logger.error(f"解析 {model_name} 的 API 响应失败: {e}")
        return None

    async def fetch_all_api(self, model_names: set[str]) -> list[tuple[str, dict[str, Any]]]:
        """并发获取所有主播的 API 信息。"""
        if not model_names:
            return []
        tasks = [self.fetch_api_stream_info(name) for name in model_names]
        results = await asyncio.gather(*tasks)
        return [(n, d) for n, d in zip(model_names, results, strict=True) if d]
