"""Application configuration with a small runtime overlay for WebUI edits."""

import json
import re
import tomllib
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from loguru import logger
from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from cb_tools.core.exceptions import ConfigLoadError

RUNTIME_CONFIG_PATH = Path("conf") / "cb_tools.runtime.json"
LEGACY_RUNTIME_CONFIG_PATH = Path("cb_tools.runtime.json")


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
    web_host: str = Field(default="0.0.0.0")  # noqa: S104
    web_port: int = Field(default=7000, ge=1, le=65535)
    web_username: str = Field(default="admin", min_length=1, max_length=80)
    web_password: str = Field(default="change-me-now", min_length=8, max_length=200)
    proxy_enabled: bool = Field(default=False)
    proxy_url: str = Field(default="http://127.0.0.1:7890", min_length=1, max_length=500)
    CB_API_URL: str = "https://chaturbate.com/get_edge_hls_url_ajax/"

    @field_validator("models", mode="before")
    @classmethod
    def normalize_models(cls, value: Any) -> list[str]:
        if not isinstance(value, list):
            return value
        return list(dict.fromkeys(str(item).strip().lower() for item in value if str(item).strip()))

    @field_validator("proxy_url")
    @classmethod
    def validate_proxy_url(cls, value: str) -> str:
        parsed = urlsplit(value)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            msg = "Proxy URL must use http:// or https:// and include a host"
            raise ValueError(msg)
        return value.rstrip("/")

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

    try:
        return AppConfig(**config_data)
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


def save_models_to_project_config(
    models: list[str], toml_path: Path = Path("pyproject.toml")
) -> None:
    """Write the managed broadcaster list back to the project's TOML config."""
    if not toml_path.exists():
        return

    text = toml_path.read_text(encoding="utf-8")
    section_match = re.search(
        r"(?ms)^\[tool\.cb_tools\]\s*$.*?(?=^\[|\Z)",
        text,
    )
    if not section_match:
        msg = "pyproject.toml 中缺少 [tool.cb_tools] 配置段"
        raise ConfigLoadError(msg)

    model_lines = "\n".join(f'    "{name}",' for name in models)
    model_block = f"models = [\n{model_lines}\n]"
    section = section_match.group(0)
    updated_section, count = re.subn(
        r"(?ms)^models\s*=\s*\[.*?\]",
        model_block,
        section,
        count=1,
    )
    if count == 0:
        header_end = updated_section.find("\n") + 1
        updated_section = (
            updated_section[:header_end] + model_block + "\n" + updated_section[header_end:]
        )

    updated_text = text[: section_match.start()] + updated_section + text[section_match.end() :]
    temporary = toml_path.with_suffix(".tmp")
    temporary.write_text(updated_text, encoding="utf-8")
    temporary.replace(toml_path)
