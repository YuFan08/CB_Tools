"""基于 asyncio.subprocess 实现的高效、非阻塞的 FFmpeg 管理器。"""

import asyncio
import os
import re
import signal
import subprocess
import sys
from contextlib import suppress
from datetime import UTC, datetime
from pathlib import Path

from loguru import logger

from cb_tools.core.models import StreamInfo
from cb_tools.network.hls import HLSRelay

_ERROR_BUFFER = 8192


async def _read_errors(stderr: asyncio.StreamReader | None) -> str:
    """持续排空管道, 只保留末尾的错误信息, 避免日志中出现签名地址。"""
    tail = b""
    if stderr is not None:
        while chunk := await stderr.read(_ERROR_BUFFER):
            tail = (tail + chunk)[-_ERROR_BUFFER:]
    # 缓冲区开头可能是被截断的 URL, 丢弃不完整的首行。
    if len(tail) == _ERROR_BUFFER:
        tail = tail.partition(b"\n")[2]
    message = re.sub(r"https?://\S+|\?\S+", "[URL]", tail.decode(errors="replace"))
    return " ".join(message.split())[-1000:]


def _has_output(output: Path) -> bool:
    try:
        return output.stat().st_size > 0
    except OSError:
        return False


class AsyncDownloader:
    """管理 FFmpeg 下载进程的生命周期, 绝不阻塞主事件循环。"""

    def __init__(self, download_dir: Path) -> None:
        self.download_dir = download_dir
        # 维护 主播名 -> 异步子进程 对象映射
        self.active_processes: dict[str, asyncio.subprocess.Process] = {}
        # 维护已完成下载任务的队列
        self.finished_queue: asyncio.Queue[str] = asyncio.Queue()
        # 维护后台任务引用的强引用集合, 防止被垃圾回收
        self._background_tasks: set[asyncio.Task[None]] = set()
        self._stopping: set[str] = set()

    async def start(self, stream_info: StreamInfo) -> bool:
        """非阻塞地启动 FFmpeg 下载进程。"""
        name = stream_info.model_name
        if name in self.active_processes:
            return False

        # 根据本地时区信息生成带有时间戳的文件名
        timestamp = datetime.now(UTC).astimezone().strftime("%Y%m%d_%H%M%S")
        filename = f"{name.title()}_{timestamp}.mp4"
        output_file = self.download_dir / filename

        # 设置跨平台子进程参数以支持后续的信号发送
        kwargs = {}
        if sys.platform == "win32":
            kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
        else:
            # Unix 下, 使用 preexec_fn=os.setsid 会使得信号发送至整个进程组
            kwargs["start_new_session"] = True

        url = stream_info.stream_url
        relay = None
        process = None
        try:
            # 新版 LL-HLS 的主列表、音视频子列表和分片都需要兼容的 HTTP 客户端。
            if (url.host or "").endswith(".live.mmcdn.com") and (url.path or "").endswith(
                ("llhls.m3u8", "llhls_avc.m3u8", "llhls_hevc.m3u8")
            ):
                relay = HLSRelay(str(url))
                kwargs["env"] = {**os.environ, "no_proxy": "127.0.0.1"}

            process = await asyncio.create_subprocess_exec(
                "ffmpeg",
                "-hide_banner",
                "-loglevel",
                "error",
                "-n",
                "-i",
                relay.url if relay else str(url),
                "-c",
                "copy",
                "-abort_on",
                "empty_output",
                str(output_file),
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.PIPE,
                **kwargs,
            )
        except OSError as exc:
            logger.error("无法启动 '{}' 的下载: {}", name, exc)
            return False
        finally:
            if relay and process is None:
                await relay.close()

        self.active_processes[name] = process
        task = asyncio.create_task(self._download_task(name, process, output_file, relay))
        self._background_tasks.add(task)
        task.add_done_callback(self._background_tasks.discard)
        logger.info("开始为 '{}' 下载...", name.title())
        return True

    async def _download_task(
        self, name: str, proc: asyncio.subprocess.Process, output: Path, relay: HLSRelay | None
    ) -> None:
        """后台等待子进程结束, 确保资源回收并通知主循环。"""
        try:
            errors = await _read_errors(proc.stderr)
            code = await proc.wait()
            if name in self._stopping:
                logger.info("已停止 '{}' 的下载。", name.title())
            elif code or not await asyncio.to_thread(_has_output, output):
                logger.error(
                    "下载 '{}' 失败 (FFmpeg 退出码 {}): {}",
                    name.title(),
                    code,
                    errors or "未生成有效文件",
                )
            else:
                logger.info("下载 '{}' 已完成。", name.title())
        finally:
            self.active_processes.pop(name, None)
            self._stopping.discard(name)
            self.finished_queue.put_nowait(name)
            if relay:
                await relay.close()

    def get_finished(self) -> list[str]:
        """
        获取已经完成的下载任务名称。
        采用队列非阻塞读取, 取代主动轮询进程状态。
        """
        finished = []
        while not self.finished_queue.empty():
            finished.append(self.finished_queue.get_nowait())
        return finished

    async def shutdown(self) -> None:
        """先通过 stdin 请求 FFmpeg 写完 MP4, 超时后再发送信号。"""
        for name, proc in list(self.active_processes.items()):
            if proc.returncode is not None:
                continue

            self._stopping.add(name)
            logger.info("正在终止 '{}' 的下载...", name.title())
            if proc.stdin:
                with suppress(ConnectionError):
                    proc.stdin.write(b"q")
                    await proc.stdin.drain()
                    proc.stdin.close()
            try:
                await asyncio.wait_for(proc.wait(), timeout=5.0)
            except TimeoutError:
                with suppress(OSError):
                    if sys.platform == "win32":
                        os.kill(proc.pid, signal.CTRL_BREAK_EVENT)
                    else:
                        proc.send_signal(signal.SIGINT)
                try:
                    await asyncio.wait_for(proc.wait(), timeout=5.0)
                except TimeoutError:
                    logger.warning("'{}' 未能优雅退出, 将强制终止。", name.title())
                    proc.kill()
                    await proc.wait()

        if self._background_tasks:
            await asyncio.gather(*self._background_tasks)
