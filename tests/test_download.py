"""离线验证 HLS 转发、下载结果与清理。"""

# 本文件使用标准库 unittest, 不依赖 pytest。
# ruff: noqa: PT009, PT027

import asyncio
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock, Mock, patch

import httpx
from loguru import logger
from pydantic import HttpUrl

from cb_tools.core.models import StreamInfo
from cb_tools.network.hls import HLSRelay, _rewrite_playlist
from cb_tools.services.downloader import AsyncDownloader

SOURCE = "https://edge.live.mmcdn.com/stream/llhls.m3u8?token=private"
MASTER = """#EXTM3U
#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="a",URI="/stream/a.m3u8?session=1"
#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="b",URI="/stream/b.m3u8?session=1"
#EXT-X-STREAM-INF:BANDWIDTH=5000,AUDIO="a"
/stream/high.m3u8?session=1
#EXT-X-STREAM-INF:BANDWIDTH=800,AUDIO="b"
low.m3u8?session=1
"""


class RelayTests(unittest.IsolatedAsyncioTestCase):
    async def test_playlist_and_segment(self) -> None:
        relay = HLSRelay(SOURCE)
        self.addAsyncCleanup(relay.close)
        self.assertNotIn("private", relay.url)
        with patch("cb_tools.network.hls.requests.Session.get") as upstream:
            upstream.side_effect = [
                httpx.Response(200, text=MASTER),
                httpx.Response(206, content=b"abc", headers={"Content-Range": "bytes 0-2/4"}),
                httpx.Response(403),
            ]
            async with httpx.AsyncClient(trust_env=False) as client:
                resp = await client.get(relay.url)
                self.assertIn(f"{relay.prefix}high.m3u8?session=1", resp.text)
                self.assertIn(f'URI="{relay.prefix}a.m3u8?session=1"', resp.text)
                self.assertNotIn("low.m3u8", resp.text)
                self.assertNotIn("b.m3u8", resp.text)
                upstream.assert_called_once_with(SOURCE, headers={})
                segment = resp.url.join("seg.m4s?session=1")
                headers = {"Range": "bytes=0-2"}
                result = await client.get(segment, headers=headers)
                self.assertEqual(result.content, b"abc")
                self.assertEqual(result.headers["Content-Range"], "bytes 0-2/4")
                upstream.assert_called_with(relay.directory + "seg.m4s?session=1", headers=headers)
                self.assertEqual((await client.get(segment)).status_code, 403)
                self.assertEqual((await client.get(resp.url.join("/seg.m4s"))).status_code, 404)

    def test_init_and_media_paths(self) -> None:
        text = '#EXTM3U\n#EXT-X-MAP:URI="init.m4s"\n/stream/seg.m4s?session=2\n'
        self.assertEqual(
            _rewrite_playlist(text, SOURCE, "/local/"),
            '#EXTM3U\n#EXT-X-MAP:URI="/local/init.m4s"\n/local/seg.m4s?session=2\n',
        )
        with self.assertRaises(ValueError):
            _rewrite_playlist("#EXTM3U\nhttps://other.invalid/seg.ts", SOURCE, "/local/")


class DownloaderTests(unittest.IsolatedAsyncioTestCase):
    async def test_failure_is_not_success(self) -> None:
        for code in (1, 0):
            with self.subTest(code=code), TemporaryDirectory() as tmp:
                downloader = AsyncDownloader(Path(tmp))
                stderr = asyncio.StreamReader()
                if code:
                    stderr.feed_data(f"HTTP 403 Forbidden: {SOURCE}\n".encode())
                stderr.feed_eof()
                proc = Mock(stderr=stderr, wait=AsyncMock(return_value=code))
                messages: list[str] = []
                sink = logger.add(messages.append, format="{level} {message}")
                try:
                    await downloader._download_task("demo", proc, Path(tmp) / "missing.mp4", None)
                finally:
                    logger.remove(sink)
                self.assertIn("ERROR", messages[0])
                self.assertNotIn("private", messages[0])
                self.assertIn("403" if code else "未生成有效文件", messages[0])
                self.assertEqual(downloader.get_finished(), ["demo"])

    async def test_spawn_error_closes_relay(self) -> None:
        stream = StreamInfo(model_name="demo", stream_url=HttpUrl(SOURCE))
        downloader = AsyncDownloader(Path.cwd())
        with (
            patch("cb_tools.services.downloader.HLSRelay", autospec=True) as relay,
            patch("asyncio.create_subprocess_exec", side_effect=FileNotFoundError),
        ):
            relay.return_value.url = "http://127.0.0.1:10000/master.m3u8"
            self.assertFalse(await downloader.start(stream))
            relay.return_value.close.assert_awaited_once()
            self.assertFalse(downloader.active_processes)
