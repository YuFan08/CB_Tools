import asyncio
import contextlib
import os
import signal
import sys

if sys.platform == "win32":
    import msvcrt
else:
    import select
    import termios
    import tty

from loguru import logger

from cb_tools.config import load_config
from cb_tools.core.logger import setup_logger
from cb_tools.services.orchestrator import StreamOrchestrator
from cb_tools.utils.system import verify_ffmpeg_installation

# 维护后台任务引用的强引用集合,防止被垃圾回收
_background_tasks = set()


async def _check_for_quit_char_win(orchestrator: StreamOrchestrator) -> None:
    """Windows 专属的键盘 'q' 键监听循环。"""
    while orchestrator._is_running:
        if msvcrt.kbhit():
            # 获取按下的字符并转小写
            char = msvcrt.getch().decode("utf-8", "ignore").lower()
            if char == "q":
                # 兼容原版交互文本
                sys.stdout.write("\n")
                logger.warning("正在准备安全退出...")
                orchestrator._is_running = False
                break
        await asyncio.sleep(0.5)


async def _check_for_quit_char_unix(orchestrator: StreamOrchestrator) -> None:
    """Unix (Linux/macOS) 专属的键盘 'q' 键监听循环。"""
    if not sys.stdin.isatty():
        return

    fd = sys.stdin.fileno()
    try:
        old_settings = termios.tcgetattr(fd)
    except Exception:
        return

    try:
        # 设为 cbreak 模式, 使得输入无需按回车即可立即响应
        tty.setcbreak(fd)
        while orchestrator._is_running:
            # 采用 0 超时的非阻塞检查
            dr, _, _ = select.select([fd], [], [], 0.0)
            if dr:
                # 使用 os.read 防止 Python 内部缓冲导致阻塞
                char = os.read(fd, 1).decode("utf-8", "ignore").lower()
                if char == "q":
                    sys.stdout.write("\n")
                    logger.warning("正在准备安全退出...")
                    orchestrator._is_running = False
                    break
            await asyncio.sleep(0.5)
    except Exception as e:
        logger.debug(f"Unix 按键监听异常: {e}")
    finally:
        # 恢复终端原来的设置, 防止在退出时控制台输入错乱
        termios.tcsetattr(fd, termios.TCSADRAIN, old_settings)


async def _main_async() -> None:
    """真正的异步入口点。"""
    setup_logger()

    try:
        # 1. 前置验证
        app_config = load_config()
        verify_ffmpeg_installation()

        # 2. 实例化协调器
        orchestrator = StreamOrchestrator(app_config)

        # 3. 注册跨平台的优雅退出信号处理 (捕捉 Ctrl+C / SIGTERM)
        loop = asyncio.get_running_loop()

        # 主任务
        main_task = asyncio.create_task(orchestrator.run())

        # Windows/Unix 差异化信号处理
        if sys.platform != "win32":
            # 处理强杀信号
            def _handle_exit_signal(_sig: str) -> None:
                logger.warning("\n正在准备安全退出...")
                orchestrator._is_running = False

            for sig in (signal.SIGINT, signal.SIGTERM):
                loop.add_signal_handler(sig, lambda s=sig: _handle_exit_signal(s.name))

            # 补充 Unix 下的 "按 q 退出" 的轮询任务
            task = asyncio.create_task(_check_for_quit_char_unix(orchestrator))
            _background_tasks.add(task)
            task.add_done_callback(_background_tasks.discard)
        else:
            # 补充原版 "按 q 退出" 的轮询任务
            task = asyncio.create_task(_check_for_quit_char_win(orchestrator))
            _background_tasks.add(task)
            task.add_done_callback(_background_tasks.discard)

        # 4. 挂起主事件循环直到死循环任务被中止
        with contextlib.suppress(asyncio.CancelledError):
            await main_task

    except Exception:
        logger.exception("发生不可恢复的致命异常")
        sys.exit(1)


def main() -> None:
    """包装同步启动点。"""
    try:
        # 使用 asyncio.run() 保证 Event Loop 在退出时干净利落被关闭
        asyncio.run(_main_async())
    except KeyboardInterrupt:
        # 捕获由于 Windows 不支持 add_signal_handler 导致的强退
        # 此时已经直接跳出了主循环,无法触发原本 orchestrator 的正常回收逻辑。
        # 这里仅作回退声明,因为如果通过按 'q' 退出是不经过这里的。
        logger.warning("\n捕获到终端强制中止 (Ctrl+C)。资源已交由进程回收。")


if __name__ == "__main__":
    main()
