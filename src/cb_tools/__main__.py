"""Run the downloader monitor and its WebUI together."""

import asyncio
import contextlib
import sys

import uvicorn
from loguru import logger

from cb_tools.config import DEFAULT_WEB_PASSWORD, load_config
from cb_tools.core.logger import setup_logger
from cb_tools.services.orchestrator import StreamOrchestrator
from cb_tools.services.web import create_web_app
from cb_tools.utils.system import verify_ffmpeg_installation


async def _main_async() -> None:
    setup_logger()
    config = load_config()
    if config.web_password == DEFAULT_WEB_PASSWORD:
        logger.critical(
            "WebUI 正在使用默认占位密码, 登录已被禁用。请设置 CB_WEB_PASSWORD "
            "或在运行时配置中修改 web_password 后重启。"
        )
    orchestrator = StreamOrchestrator(config)

    try:
        verify_ffmpeg_installation()
    except Exception as exc:
        logger.warning(f"{exc} WebUI 将继续运行, 但录制任务无法启动。")

    app = create_web_app(orchestrator)
    server = uvicorn.Server(
        uvicorn.Config(
            app,
            host=config.web_host,
            port=config.web_port,
            log_config=None,
            access_log=False,
        )
    )
    monitor_task = asyncio.create_task(orchestrator.run())
    logger.info(f"WebUI 正在启动: http://127.0.0.1:{config.web_port}")

    try:
        await server.serve()
    finally:
        await orchestrator.shutdown()
        monitor_task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await monitor_task


def main() -> None:
    try:
        asyncio.run(_main_async())
    except KeyboardInterrupt:
        logger.info("服务已安全停止")
    except Exception:
        logger.exception("发生不可恢复的异常")
        sys.exit(1)


if __name__ == "__main__":
    main()
