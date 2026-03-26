"""基于 asyncio.subprocess 实现的高效、非阻塞的 FFmpeg 管理器。"""

import asyncio
import os
import signal
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

from loguru import logger

from cb_tools.core.models import StreamInfo


class AsyncDownloader:
    """管理 FFmpeg 下载进程的生命周期, 绝不阻塞主事件循环。"""

    def __init__(self, download_dir: Path) -> None:
        self.download_dir = download_dir
        # 维护 主播名 -> 异步子进程 对象映射
        self.active_processes: dict[str, asyncio.subprocess.Process] = {}
        # 维护已完成下载任务的队列
        self.finished_queue: asyncio.Queue[str] = asyncio.Queue()
        # 维护后台任务引用的强引用集合, 防止被垃圾回收
        self._background_tasks: set[asyncio.Task] = set()

    async def start(self, stream_info: StreamInfo) -> bool:
        """非阻塞地启动 FFmpeg 下载进程。"""
        name = stream_info.model_name
        if name in self.active_processes:
            return False

        # 根据本地时区信息生成带有时间戳的文件名
        timestamp = datetime.now(UTC).astimezone().strftime("%Y%m%d_%H%M%S")
        filename = f"{name.title()}_{timestamp}.mp4"
        output_file = self.download_dir / filename

        # 核心: 使用 -loglevel error 和 -y 避免交互卡死
        cmd = [
            "ffmpeg",
            "-i",
            str(stream_info.stream_url),
            "-c",
            "copy",
            "-y",
            "-loglevel",
            "error",
            str(output_file),
        ]

        logger.opt(colors=True).info(f"开始为 '<green>{name.title()}</green>' <blue>下载...</blue>")

        # 设置跨平台子进程参数以支持后续的信号发送
        kwargs = {}
        if sys.platform == "win32":
            kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
        else:
            # Unix 下, 使用 preexec_fn=os.setsid 会使得信号发送至整个进程组
            kwargs["start_new_session"] = True

        try:
            # 采用 pure asyncio 的子进程调用, 防止死锁
            process = await asyncio.create_subprocess_exec(
                *cmd,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
                **kwargs,
            )

            self.active_processes[name] = process
            # 挂靠后台任务追踪生命周期, 确保强引用
            task = asyncio.create_task(self._download_task(name, process))
            self._background_tasks.add(task)
            task.add_done_callback(self._background_tasks.discard)
            return True

        except Exception:
            logger.critical("'ffmpeg' 命令未找到。请确保它已安装并在系统的PATH中。")
            return False

    async def _download_task(self, name: str, proc: asyncio.subprocess.Process) -> None:
        """后台等待子进程结束, 确保资源回收并通知主循环"""
        await proc.wait()
        logger.opt(colors=True).info(f"下载 '<green>{name.title()}</green>' 已完成。")
        # 从活动字典中剥离并放入完成队列
        if name in self.active_processes:
            del self.active_processes[name]
        self.finished_queue.put_nowait(name)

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
        """优雅且异步地终止所有活动的 FFmpeg 进程, 主要解决跨平台强杀问题。"""
        if not self.active_processes:
            return

        for name, proc in list(self.active_processes.items()):
            if proc.returncode is not None:
                continue

            logger.opt(colors=True).info(
                f"正在终止 '<green>{name.title()}</green>' <blue>的下载...</blue>"
            )
            try:
                # 方案 1: 尝试向 FFmpeg 进程组发送优雅退出信号
                if sys.platform == "win32":
                    os.kill(proc.pid, signal.CTRL_BREAK_EVENT)
                else:
                    os.kill(proc.pid, signal.SIGINT)

                # 给 FFmpeg 一点时间处理和保存 MP4 Atom
                try:
                    await asyncio.wait_for(proc.wait(), timeout=5.0)
                    logger.opt(colors=True).info(
                        f"'<green>{name.title()}</green>' <blue>已成功终止。</blue>"
                    )
                except TimeoutError:
                    # 方案 2: 信号未生效或超时, 降级为通过 stdin 输入 'q'
                    if proc.stdin:
                        proc.stdin.write(b"q")
                        await proc.stdin.drain()
                        proc.stdin.close()

                    try:
                        await asyncio.wait_for(proc.wait(), timeout=5.0)
                    except TimeoutError:
                        # 方案 3: 依然超时, 执行强杀
                        logger.opt(colors=True).warning(
                            f"'<green>{name.title()}</green>' "
                            "<red>未能优雅地终止, 将强制终止。</red>"
                        )
                        proc.kill()
                        await proc.wait()

            except Exception as e:
                logger.error(f"终止 '{name}' 时发生异常: {e}")
            finally:
                if name in self.active_processes:
                    del self.active_processes[name]
