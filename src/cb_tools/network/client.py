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

    def __init__(self, api_url: str, timeout_sec: int = 15, proxy_url: str | None = None) -> None:
        self._api_url = api_url
        self._timeout = timeout_sec
        self._proxy_url = proxy_url
        self._headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/126.0.0.0 Safari/537.36"
            ),
            "Accept": "application/json, text/javascript, */*; q=0.01",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
            "Cache-Control": "no-cache",
            "Pragma": "no-cache",
            "X-Requested-With": "XMLHttpRequest",
        }
        self._client: httpx.AsyncClient | None = None
        self.errors: set[str] = set()

    async def __aenter__(self) -> Self:
        self._client = httpx.AsyncClient(
            headers=self._headers,
            timeout=self._timeout,
            http2=True,
            follow_redirects=True,
            proxy=self._proxy_url,
            trust_env=False,
            limits=httpx.Limits(max_connections=100, max_keepalive_connections=20),
        )
        return self

    async def __aexit__(self, *_: object) -> None:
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
                retry=retry_if_exception_type(httpx.RequestError),
                reraise=True,
            ):
                with attempt:
                    resp = await self._client.request(method, url, **kwargs)
                    resp.raise_for_status()
                    return resp
        except httpx.HTTPStatusError as e:
            if e.response.status_code == httpx.codes.NOT_FOUND.value:
                return None
            logger.warning(f"请求 {url} 失败: {e.response.status_code}")
        except Exception as e:
            logger.warning(f"请求 {url} 发生错误: {e}")
        return None

    async def fetch_api_stream_info(self, model_name: str) -> dict[str, Any] | None:
        """通过 AJAX API 获取主播的流信息。"""
        self.errors.discard(model_name)
        data = {"room_slug": model_name, "bandwidth": "high"}
        headers = {
            "Accept": "application/json, text/javascript, */*; q=0.01",
            "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
            "Origin": "https://chaturbate.com",
            "Referer": f"https://chaturbate.com/{model_name}/",
            "Sec-Fetch-Dest": "empty",
            "Sec-Fetch-Mode": "cors",
            "Sec-Fetch-Site": "same-origin",
        }
        resp = await self.request("POST", self._api_url, data=data, headers=headers)
        if resp:
            try:
                return resp.json()  # type: ignore
            except Exception as exc:
                self.errors.add(model_name)
                logger.error(f"解析 {model_name} 的 API 响应失败: {exc}")
                return None
        self.errors.add(model_name)
        return None

    async def fetch_all_api(self, model_names: set[str]) -> dict[str, dict[str, Any]]:
        """并发获取所有主播的 API 信息。"""
        if not model_names:
            return {}
        names = tuple(model_names)
        tasks = [self.fetch_api_stream_info(name) for name in names]
        results = await asyncio.gather(*tasks)
        return {name: data for name, data in zip(names, results, strict=True) if data}
