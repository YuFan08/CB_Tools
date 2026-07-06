import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from cb_tools.config import (
    DEFAULT_WEB_PASSWORD,
    AppConfig,
    load_config,
    save_runtime_config,
)

MIN_PASSWORD_LENGTH = 8
RUNTIME_MIN_SLEEP_SECONDS = 30
PYPROJECT_MAX_SLEEP_SECONDS = 900


def ensure(condition: bool) -> None:
    if not condition:
        raise AssertionError


class AppConfigTest(unittest.TestCase):
    def test_default_password_uses_non_login_placeholder(self) -> None:
        config = AppConfig()

        ensure(config.web_password == DEFAULT_WEB_PASSWORD)
        ensure(len(config.web_password) >= MIN_PASSWORD_LENGTH)

    def test_normalize_models_list(self) -> None:
        config = AppConfig(
            models=["ModelA", "modelB", "  modelC  ", "ModelA"],
            web_password="test_password_123",  # noqa: S106
        )
        if config.models != ["modela", "modelb", "modelc"]:
            raise AssertionError

    def test_normalize_models_comma_string(self) -> None:
        config = AppConfig(
            models="ModelA, modelB ,  modelC  ,ModelA",
            web_password="test_password_123",  # noqa: S106
        )
        if config.models != ["modela", "modelb", "modelc"]:
            raise AssertionError

    def test_proxy_disabled_empty_url_is_allowed(self) -> None:
        config = AppConfig(
            proxy_enabled=False,
            proxy_url="",
            web_password="test_password_123",  # noqa: S106
        )
        if config.proxy_url != "":
            raise AssertionError

    def test_proxy_enabled_requires_valid_url(self) -> None:
        try:
            AppConfig(
                proxy_enabled=True,
                proxy_url="",
                web_password="test_password_123",  # noqa: S106
            )
        except ValueError:
            pass
        else:
            raise AssertionError

        try:
            AppConfig(
                proxy_enabled=True,
                proxy_url="not-a-url",
                web_password="test_password_123",  # noqa: S106
            )
        except ValueError:
            pass
        else:
            raise AssertionError

        config = AppConfig(
            proxy_enabled=True,
            proxy_url="http://127.0.0.1:8888/",
            web_password="test_password_123",  # noqa: S106
        )
        if config.proxy_url != "http://127.0.0.1:8888":
            raise AssertionError

    def test_invalid_sleep_range_is_rejected(self) -> None:
        try:
            AppConfig(
                min_sleep_seconds=60,
                max_sleep_seconds=10,
                web_password="test_password_123",  # noqa: S106
            )
        except ValueError:
            pass
        else:
            raise AssertionError

    def test_load_config_overlays_runtime_values(self) -> None:
        with TemporaryDirectory() as directory:
            root = Path(directory)
            toml_path = root / "pyproject.toml"
            runtime_path = root / "conf" / "cb_tools.runtime.json"
            toml_path.write_text(
                """
[tool.cb_tools]
download_directory = "downloads"
models = ["alpha"]
min_sleep_seconds = 600
max_sleep_seconds = 900
web_password = "test_password_123"
""",
                encoding="utf-8",
            )
            runtime_path.parent.mkdir()
            runtime_path.write_text(
                '{"models": ["beta"], "min_sleep_seconds": 30}',
                encoding="utf-8",
            )

            config = load_config(toml_path=toml_path, runtime_path=runtime_path)

        ensure(config.models == ["beta"])
        ensure(config.min_sleep_seconds == RUNTIME_MIN_SLEEP_SECONDS)
        ensure(config.max_sleep_seconds == PYPROJECT_MAX_SLEEP_SECONDS)

    def test_save_runtime_config_writes_only_webui_fields(self) -> None:
        with TemporaryDirectory() as directory:
            runtime_path = Path(directory) / "conf" / "cb_tools.runtime.json"
            config = AppConfig(
                models=["alpha"],
                web_host="127.0.0.1",
                web_port=9000,
                web_password="test_password_123",  # noqa: S106
            )

            save_runtime_config(config, runtime_path=runtime_path)

            content = runtime_path.read_text(encoding="utf-8")
        ensure('"models"' in content)
        ensure('"web_password"' in content)
        ensure('"web_host"' not in content)
        ensure('"web_port"' not in content)


if __name__ == "__main__":
    unittest.main()
