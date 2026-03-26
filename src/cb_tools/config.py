"""Pydantic V2 配置解析与拦截, 确保快速失败。"""

import tomllib
from pathlib import Path

from loguru import logger
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from cb_tools.core.exceptions import ConfigLoadError


class AppConfig(BaseSettings):
    """
    应用核心配置拦截, 支持 Pydantic Settings。
    优先级: 环境变量 > .env 文件 > pyproject.toml > 默认值
    """

    model_config = SettingsConfigDict(
        env_prefix="CB_", env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    download_directory: Path = Field(default=Path("downloads"), description="下载存放目录")
    models: list[str] = Field(
        default_factory=list, min_length=1, description="至少需要监控一个主播"
    )
    min_sleep_seconds: int = Field(default=600, ge=10, description="最小休眠时间")
    max_sleep_seconds: int = Field(default=900, ge=10, description="最大休眠时间")
    disk_usage_threshold: int = Field(default=95, ge=1, le=100, description="磁盘阈值")

    CB_API_URL: str = "https://chaturbate.com/get_edge_hls_url_ajax/"


def load_config(toml_path: Path = Path("pyproject.toml")) -> AppConfig:
    """
    加载配置。
    首先尝试从 pyproject.toml 读取 tool.cb_tools 块,
    然后使用 AppConfig 实例化 (此时会叠加 .env 和环境变量)。
    """
    config_data = {}
    if toml_path.exists():
        try:
            with toml_path.open("rb") as f:
                data = tomllib.load(f)
            config_data = data.get("tool", {}).get("cb_tools", {})
        except Exception:
            # 仅记录但不中断, 因为后续还有环境变量兜底
            logger.debug("pyproject.toml解析失败, 回退至环境变量")

    try:
        # 实例化时, config_data 会作为初始值, 被环境变量和 .env 覆盖
        return AppConfig(**config_data)
    except Exception as e:
        msg = f"配置校验失败, 请检查环境变量或配置文件: {e}"
        raise ConfigLoadError(msg) from e
