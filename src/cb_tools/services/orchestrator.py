"""核心监控总线: 统筹网络爬取、解析、副作用调度与休眠循环。"""

import asyncio
import random

from loguru import logger

from cb_tools.config import AppConfig
from cb_tools.core.exceptions import DiskSpaceFullError
from cb_tools.network.client import StreamMonitorClient
from cb_tools.network.extractor import parse_ajax_response
from cb_tools.services.downloader import AsyncDownloader
from cb_tools.services.ui import UIProvider
from cb_tools.utils.system import verify_disk_space


class StreamOrchestrator:
    """管理整体运行周期的架构师级组件。"""

    def __init__(self, app_config: AppConfig) -> None:
        self.config = app_config
        self.downloader = AsyncDownloader(self.config.download_directory)
        self.ui = UIProvider()
        self.models_to_check: set[str] = set(self.config.models)
        self._is_running = False

    async def _handle_finished_downloads(self) -> None:
        """从调度器中同步已完成的任务, 并把主播重新加入待检池。"""
        finished = self.downloader.get_finished()
        for name in finished:
            self.models_to_check.add(name)

    async def _execute_check_cycle(self, client: StreamMonitorClient) -> None:
        """执行单一周期的抓取与解析逻辑。"""
        if not self.models_to_check:
            return

        self.ui.log_model_list(
            self.models_to_check, f"开始新一轮检查, 目标数: {len(self.models_to_check)}"
        )

        results = await client.fetch_all_api(self.models_to_check)
        for name, data in results:
            stream_info = parse_ajax_response(name, data)
            if not stream_info:
                continue

            logger.opt(colors=True).info(
                f"<red>检测到</red><green>'{name.title()}'</green> <red>在线!</red>"
            )

            started = await self.downloader.start(stream_info)
            if started:
                self.models_to_check.remove(name)

    async def run(self) -> None:
        """主业务死循环入口。"""
        self._is_running = True
        logger.info("正在初始化流媒体监视器...")
        logger.opt(colors=True).info(
            f"下载目录设置为: <green>{self.config.download_directory}</green>"
        )

        async with StreamMonitorClient(api_url=self.config.CB_API_URL) as client:
            while self._is_running:
                try:
                    verify_disk_space(
                        self.config.download_directory, self.config.disk_usage_threshold
                    )
                    await self._handle_finished_downloads()
                    await self._execute_check_cycle(client)

                    active_count = len(self.downloader.active_processes)
                    logger.opt(colors=True).info(
                        f"本轮检查结束。当前有 <green>{active_count}</green> "
                        "<blue>个主播正在下载。</blue>"
                    )
                    if active_count > 0:
                        self.ui.log_model_list(
                            self.downloader.active_processes.keys(),
                            "当前正在下载的主播",
                            color="cyan",
                            is_checking=False,
                        )

                    if not self.models_to_check:
                        await self.ui.sleep_with_countdown(60, lambda: self._is_running)
                        continue

                    sleep_time = random.randint(  # noqa: S311
                        self.config.min_sleep_seconds, self.config.max_sleep_seconds
                    )
                    await self.ui.sleep_with_countdown(sleep_time, lambda: self._is_running)

                except DiskSpaceFullError as e:
                    logger.critical(f"脚本因磁盘已满而退出。({e})")
                    self._is_running = False
                    break
                except asyncio.CancelledError:
                    self._is_running = False
                    break
                except Exception as e:
                    logger.exception(f"主循环捕获到未处理异常, 自动从错误中恢复: {e}")
                    await asyncio.sleep(10)

        if self.downloader.active_processes:
            logger.warning("正在清理所有活动的下载进程...")
            await self.downloader.shutdown()
            logger.info("所有下载任务清理完成。")
