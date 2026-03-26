"""终端 UI 渲染引擎:负责所有 Rich 表格与倒计时的视觉呈现。"""

import asyncio
import shutil
import sys
from collections.abc import Iterable

from rich import box
from rich.console import Console
from rich.table import Table

console = Console()


class UIProvider:
    """封装所有终端交互与视觉反馈逻辑。"""

    @staticmethod
    def log_model_list(
        models: Iterable[str],
        title: str,
        color: str = "green",
        is_checking: bool = True,
    ) -> None:
        """使用 Rich 库生成美观的网格化终端表格。"""
        model_list = sorted(models)
        if not model_list:
            return

        table = Table(
            title=f"[bold {color}]{title}[/]",
            title_justify="left",
            box=box.ROUNDED,
            border_style="dim",
            show_header=False,
            show_lines=True,
            padding=(0, 1),
            expand=True,
        )

        # 4组数据(每组 Name 和 Status),最大化利用宽度
        for _ in range(4):
            table.add_column("Name", justify="left", ratio=1, no_wrap=True, overflow="ellipsis")
            table.add_column("Status", justify="right", no_wrap=True)

        items = []
        for i, name in enumerate(model_list, 1):
            status = "⏳ 监控中" if is_checking else "⬇️ 录制中"
            items.append((f"[cyan]{i}.[/] [bold {color}]{name.title()}[/]", f"[dim]{status}[/]"))

        for i in range(0, len(items), 4):
            row_data = []
            for j in range(4):
                if i + j < len(items):
                    row_data.extend(items[i + j])
                else:
                    row_data.extend(["", ""])
            table.add_row(*row_data)

        console.print(table)

    @staticmethod
    async def sleep_with_countdown(seconds: int, should_continue_fn: callable) -> None:  # type: ignore
        """提供不刷屏的单行倒计时,支持外部中断检查。"""
        try:
            for remaining in range(seconds, 0, -1):
                if not should_continue_fn():
                    break

                mins, secs = divmod(remaining, 60)
                text = f"\033[90m下轮检查倒计时: {mins} 分 {secs:02d} 秒...  \033[0m"
                terminal_width = shutil.get_terminal_size().columns
                sys.stdout.write(text.ljust(terminal_width - 1) + "\r")
                sys.stdout.flush()

                await asyncio.sleep(1)
        finally:
            terminal_width = shutil.get_terminal_size().columns
            sys.stdout.write(" " * (terminal_width - 1) + "\r")
            sys.stdout.flush()
