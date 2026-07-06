"""Application configuration with a small runtime overlay for WebUI edits."""

import json
import tomllib
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from loguru import logger
from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from cb_tools.core.exceptions import ConfigLoadError

APP_WORKING_DIR = Path.cwd().resolve()
RUNTIME_CONFIG_PATH = APP_WORKING_DIR / "conf" / "cb_tools.runtime.json"
LEGACY_RUNTIME_CONFIG_PATH = APP_WORKING_DIR / "cb_tools.runtime.json"
AVATAR_DIR = APP_WORKING_DIR / "avatars"
DEFAULT_WEB_PASSWORD = "__change_this_password_before_use__"  # noqa: S105


class AppConfig(BaseSettings):
    """Validated configuration. Environment variables keep the highest priority."""

    model_config = SettingsConfigDict(
        env_prefix="CB_", env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    download_directory: Path = Field(default=Path("downloads"), description="Download folder")
    models: list[str] = Field(default_factory=list, description="Broadcasters to monitor")
    min_sleep_seconds: int = Field(default=600, ge=10)
    max_sleep_seconds: int = Field(default=900, ge=10)
    disk_usage_threshold: int = Field(default=95, ge=1, le=100)
    web_host: str = Field(default="127.0.0.1")
    web_port: int = Field(default=7000, ge=1, le=65535)
    web_username: str = Field(default="admin", min_length=1, max_length=80)
    web_password: str = Field(default=DEFAULT_WEB_PASSWORD, min_length=8, max_length=200)
    proxy_enabled: bool = Field(default=False)
    proxy_url: str = Field(default="http://127.0.0.1:7890", max_length=500)
    CB_API_URL: str = "https://chaturbate.com/get_edge_hls_url_ajax/"

    @field_validator("models", mode="before")
    @classmethod
    def normalize_models(cls, value: Any) -> list[str]:
        if isinstance(value, str):
            value = [item.strip() for item in value.split(",") if item.strip()]
        if not isinstance(value, list):
            return value
        return list(dict.fromkeys(str(item).strip().lower() for item in value if str(item).strip()))

    @model_validator(mode="after")
    def validate_proxy_config(self) -> "AppConfig":
        if self.proxy_enabled:
            if not self.proxy_url.strip():
                msg = "Proxy URL is required when proxy is enabled"
                raise ValueError(msg)
            parsed = urlsplit(self.proxy_url)
            if parsed.scheme not in {"http", "https"} or not parsed.hostname:
                msg = "Proxy URL must use http:// or https:// and include a host"
                raise ValueError(msg)
        if self.proxy_url:
            self.proxy_url = self.proxy_url.rstrip("/")
        return self

    @model_validator(mode="after")
    def normalize_download_directory(self) -> "AppConfig":
        self.download_directory = self.download_directory.expanduser().resolve()
        return self

    @model_validator(mode="after")
    def validate_sleep_range(self) -> "AppConfig":
        if self.min_sleep_seconds > self.max_sleep_seconds:
            msg = "Minimum check interval cannot exceed maximum check interval"
            raise ValueError(msg)
        return self


def load_config(
    toml_path: Path = Path("pyproject.toml"),
    runtime_path: Path = RUNTIME_CONFIG_PATH,
) -> AppConfig:
    """Load defaults from pyproject.toml and overlay WebUI runtime settings."""
    config_data: dict[str, Any] = {}
    if toml_path.exists():
        try:
            with toml_path.open("rb") as file:
                data = tomllib.load(file)
            config_data = data.get("tool", {}).get("cb_tools", {})
        except Exception:
            logger.debug("Failed to parse pyproject.toml; using environment defaults")

    overlay_path = runtime_path
    if not overlay_path.exists() and LEGACY_RUNTIME_CONFIG_PATH.exists():
        overlay_path = LEGACY_RUNTIME_CONFIG_PATH

    if overlay_path.exists():
        try:
            runtime_data = json.loads(overlay_path.read_text(encoding="utf-8"))
            if isinstance(runtime_data, dict):
                config_data.update(runtime_data)
        except Exception:
            logger.warning("Runtime config is invalid; using pyproject.toml values")

    import os

    env_keys_upper = {k.upper() for k in os.environ}
    clean_config = config_data.copy()
    for field_name in AppConfig.model_fields:
        env_key = f"CB_{field_name.upper()}"
        if env_key in env_keys_upper:
            clean_config.pop(field_name, None)

    try:
        return AppConfig(**clean_config)
    except Exception as exc:
        msg = f"Configuration validation failed: {exc}"
        raise ConfigLoadError(msg) from exc


def save_runtime_config(config: AppConfig, runtime_path: Path = RUNTIME_CONFIG_PATH) -> None:
    """Atomically persist only settings that the WebUI is allowed to edit."""
    fields = {
        "download_directory",
        "models",
        "min_sleep_seconds",
        "max_sleep_seconds",
        "disk_usage_threshold",
        "CB_API_URL",
        "proxy_enabled",
        "proxy_url",
        "web_username",
        "web_password",
    }
    payload = config.model_dump(mode="json", include=fields)
    runtime_path.parent.mkdir(parents=True, exist_ok=True)
    temporary = runtime_path.with_suffix(".tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(runtime_path)
