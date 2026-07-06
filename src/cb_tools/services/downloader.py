"""Non-blocking FFmpeg process lifecycle management."""

import asyncio
import os
import signal
import subprocess
import sys
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from loguru import logger

from cb_tools.core.models import DownloadRecord, StreamInfo


class AsyncDownloader:
    def __init__(
        self,
        download_dir: Path,
        proxy_url: str | None = None,
        on_finished: Callable[[], None] | None = None,
    ) -> None:
        self.download_dir = download_dir
        self.proxy_url = proxy_url
        self.on_finished = on_finished
        self.active_processes: dict[str, asyncio.subprocess.Process] = {}
        self.records: dict[str, DownloadRecord] = {}
        self.finished_queue: asyncio.Queue[str] = asyncio.Queue()
        self._background_tasks: set[asyncio.Task[None]] = set()

    async def start(self, stream_info: StreamInfo) -> bool:
        name = stream_info.model_name
        if name in self.active_processes:
            return False
        self.download_dir.mkdir(parents=True, exist_ok=True)
        timestamp = datetime.now(UTC).astimezone().strftime("%Y%m%d_%H%M%S")
        output_file = self.download_dir / f"{name.title()}_{timestamp}.mp4"
        cmd = ["ffmpeg"]
        if self.proxy_url:
            cmd.extend(["-http_proxy", self.proxy_url])
        cmd.extend(
            [
                "-i",
                str(stream_info.stream_url),
                "-c",
                "copy",
                "-y",
                "-loglevel",
                "error",
                str(output_file),
            ]
        )

        child_env = os.environ.copy()
        for key in (
            "HTTP_PROXY",
            "HTTPS_PROXY",
            "ALL_PROXY",
            "http_proxy",
            "https_proxy",
            "all_proxy",
        ):
            child_env.pop(key, None)
        if self.proxy_url:
            child_env["http_proxy"] = self.proxy_url
            child_env["https_proxy"] = self.proxy_url

        kwargs: dict[str, Any] = {"env": child_env}
        if sys.platform == "win32":
            kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
        else:
            kwargs["start_new_session"] = True
        try:
            process = await asyncio.create_subprocess_exec(
                *cmd,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
                **kwargs,
            )
        except Exception as exc:
            logger.error(f"Unable to start FFmpeg for {name}: {exc}")
            return False

        self.active_processes[name] = process
        self.records[name] = DownloadRecord(
            model_name=name,
            started_at=datetime.now(UTC),
            output_file=str(output_file),
            stream_url=str(stream_info.stream_url),
            pid=process.pid,
        )
        logger.info(f"Started recording '{name}' to {output_file}")
        task = asyncio.create_task(self._download_task(name, process))
        self._background_tasks.add(task)
        task.add_done_callback(self._background_tasks.discard)
        return True

    async def _download_task(self, name: str, process: asyncio.subprocess.Process) -> None:
        await process.wait()
        self.active_processes.pop(name, None)
        record = self.records.get(name)
        if record and record.status == "recording":
            record.status = "completed" if process.returncode == 0 else "failed"
            record.ended_at = datetime.now(UTC)
            record.return_code = process.returncode
        self.finished_queue.put_nowait(name)
        logger.info(f"Recording '{name}' ended with code {process.returncode}")
        if self.on_finished:
            self.on_finished()

    def get_finished(self) -> list[str]:
        finished: list[str] = []
        while not self.finished_queue.empty():
            finished.append(self.finished_queue.get_nowait())
        return finished

    async def stop(self, name: str) -> bool:
        process = self.active_processes.get(name)
        if not process or process.returncode is not None:
            return False
        logger.info(f"Stopping recording '{name}'")
        try:
            if sys.platform == "win32":
                os.kill(process.pid, signal.CTRL_BREAK_EVENT)
            else:
                os.killpg(process.pid, signal.SIGINT)
            try:
                await asyncio.wait_for(process.wait(), timeout=5.0)
            except TimeoutError:
                if process.stdin:
                    process.stdin.write(b"q")
                    await process.stdin.drain()
                try:
                    await asyncio.wait_for(process.wait(), timeout=5.0)
                except TimeoutError:
                    process.kill()
                    await process.wait()
        except (ProcessLookupError, PermissionError, OSError) as exc:
            logger.warning(f"Graceful stop failed for '{name}': {exc}")
            if process.returncode is None:
                process.kill()
                await process.wait()
        finally:
            self.active_processes.pop(name, None)
            record = self.records.get(name)
            if record:
                record.status = "stopped"
                record.ended_at = datetime.now(UTC)
                record.return_code = process.returncode
        return True

    async def shutdown(self) -> None:
        if self.active_processes:
            await asyncio.gather(*(self.stop(name) for name in list(self.active_processes)))
