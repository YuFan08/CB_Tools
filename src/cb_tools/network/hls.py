"""将公开 LL-HLS 流的播放列表和分片转发给本机 FFmpeg。"""

import asyncio
import re
import secrets
import threading
from contextlib import suppress
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urljoin, urlsplit

from curl_cffi import requests
from loguru import logger

_URI = re.compile(r'URI="([^"]+)"')
_VARIANT = re.compile(r"^#EXT-X-STREAM-INF:([^\n]+)\n([^#\n]+)$", re.MULTILINE)


def _best_variant(text: str) -> str:
    """避免 FFmpeg 同时拉取所有清晰度的分片。"""
    variants = list(_VARIANT.finditer(text))
    if not variants:
        return text

    def bandwidth(match: re.Match[str]) -> int:
        rate = re.search(r"(?:^|,)BANDWIDTH=(\d+)", match[1])
        return int(rate[1]) if rate else 0

    best = max(variants, key=bandwidth)
    audio = re.search(r'(?:^|,)AUDIO="([^"]+)"', best[1])
    lines = [
        line
        for line in _VARIANT.sub("", text).splitlines()
        if not line.startswith("#EXT-X-MEDIA:") or (audio and f'GROUP-ID="{audio[1]}"' in line)
    ]
    return "\n".join([*lines, best[0]])


def _rewrite_playlist(text: str, source: str, prefix: str) -> str:
    """只转发当前流目录下的资源, 包括独立音轨、初始化段及相对路径。"""
    directory = urljoin(source, "./")

    def local(uri: str) -> str:
        absolute = urljoin(source, uri)
        if not absolute.startswith(directory):
            msg = "播放列表引用了流目录外的资源"
            raise ValueError(msg)
        return prefix + absolute.removeprefix(directory)

    lines = []
    for line in _best_variant(text.replace("\r\n", "\n")).splitlines():
        if line.startswith("#"):
            lines.append(_URI.sub(lambda m: f'URI="{local(m[1])}"', line))
        elif line.strip():
            lines.append(local(line.strip()))
    return "\n".join(lines) + "\n"


class HLSRelay(ThreadingHTTPServer):
    """每个录制使用独立的随机回环端口, 避免向 FFmpeg 暴露主列表令牌。"""

    def __init__(self, source: str) -> None:
        self.source = source
        self.directory = urljoin(source, "./")
        self.prefix = f"/{secrets.token_urlsafe(24)}/"
        super().__init__(("127.0.0.1", 0), _Handler)
        self.url = f"http://127.0.0.1:{self.server_port}{self.prefix}master.m3u8"
        threading.Thread(target=self.serve_forever, args=(0.1,), daemon=True).start()

    def resolve(self, path: str) -> str | None:
        if not path.startswith(self.prefix):
            return None
        resource = path.removeprefix(self.prefix)
        if resource == "master.m3u8":
            return self.source
        if not re.fullmatch(r"[\w.-]+\.(?:m3u8|m4s|mp4|ts|aac)(?:\?[^#]*)?", resource):
            return None
        return self.directory + resource

    async def close(self) -> None:
        await asyncio.to_thread(self.shutdown)
        self.server_close()


class _Handler(BaseHTTPRequestHandler):
    server: HLSRelay
    protocol_version = "HTTP/1.1"
    timeout = 30

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        # 默认访问日志会输出带 session 的地址。
        pass

    def handle(self) -> None:
        # FFmpeg 退出时会直接断开持久连接。
        with (
            requests.Session(
                impersonate="chrome",
                headers={"Origin": "https://chaturbate.com", "Referer": "https://chaturbate.com/"},
                timeout=15,
                allow_redirects=False,
            ) as self.client,
            suppress(ConnectionError),
        ):
            super().handle()

    def do_GET(self) -> None:
        url = self.server.resolve(self.path)
        if not url:
            self.send_error(404)
            return
        headers = {"Range": self.headers["Range"]} if "Range" in self.headers else {}
        try:
            response = self.client.get(url, headers=headers)
            if response.status_code not in (HTTPStatus.OK, HTTPStatus.PARTIAL_CONTENT):
                self.send_error(response.status_code)
                return
            body = response.content
            if urlsplit(url).path.endswith(".m3u8"):
                if not body.startswith(b"#EXTM3U"):
                    msg = "无效的播放列表"
                    raise ValueError(msg)
                body = _rewrite_playlist(response.text, url, self.server.prefix).encode()
            self.send_response(response.status_code)
            for key in ("Content-Type", "Content-Range", "Accept-Ranges"):
                if key in response.headers:
                    self.send_header(key, response.headers[key])
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except (requests.RequestsError, ValueError) as exc:
            logger.warning("读取 HLS 资源失败 ({})", type(exc).__name__)
            self.send_error(502)
