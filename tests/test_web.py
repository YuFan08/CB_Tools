import base64
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import httpx

from cb_tools.config import DEFAULT_WEB_PASSWORD, AppConfig
from cb_tools.services import web
from cb_tools.services.orchestrator import StreamOrchestrator
from cb_tools.services.web import _decode_avatar, create_web_app

TEST_WEB_PASSWORD = "test_password_123"  # noqa: S105
HTTP_OK = 200
HTTP_UNAUTHORIZED = 401
HTTP_UNPROCESSABLE_ENTITY = 422
HTTP_SERVICE_UNAVAILABLE = 503


def ensure(condition: bool) -> None:
    if not condition:
        raise AssertionError


class WebAppTest(unittest.IsolatedAsyncioTestCase):
    def make_client(self, config: AppConfig, avatar_dir: Path) -> httpx.AsyncClient:
        orchestrator = StreamOrchestrator(config)
        avatar_dir.mkdir(parents=True, exist_ok=True)
        app = create_web_app(orchestrator)
        transport = httpx.ASGITransport(app=app)
        return httpx.AsyncClient(transport=transport, base_url="http://testserver")

    async def login(self, client: httpx.AsyncClient, password: str = TEST_WEB_PASSWORD) -> None:
        response = await client.post(
            "/api/auth/login",
            json={"username": "admin", "password": password},
        )
        ensure(response.status_code == HTTP_OK)

    async def test_api_requires_login(self) -> None:
        with TemporaryDirectory() as directory, patch.object(
            web,
            "AVATAR_DIR",
            Path(directory) / "avatars",
        ):
            async with self.make_client(
                AppConfig(web_password=TEST_WEB_PASSWORD), Path(directory) / "avatars"
            ) as client:
                response = await client.get("/api/overview")

        ensure(response.status_code == HTTP_UNAUTHORIZED)

    async def test_default_password_cannot_login(self) -> None:
        with TemporaryDirectory() as directory, patch.object(
            web,
            "AVATAR_DIR",
            Path(directory) / "avatars",
        ):
            async with self.make_client(AppConfig(), Path(directory) / "avatars") as client:
                response = await client.post(
                    "/api/auth/login",
                    json={"username": "admin", "password": DEFAULT_WEB_PASSWORD},
                )

        ensure(response.status_code == HTTP_SERVICE_UNAVAILABLE)

    async def test_logout_invalidates_session(self) -> None:
        with TemporaryDirectory() as directory, patch.object(
            web,
            "AVATAR_DIR",
            Path(directory) / "avatars",
        ):
            async with self.make_client(
                AppConfig(web_password=TEST_WEB_PASSWORD), Path(directory) / "avatars"
            ) as client:
                await self.login(client)
                settings_before_logout = await client.get("/api/settings")
                ensure(settings_before_logout.status_code == HTTP_OK)

                logout_response = await client.post("/api/auth/logout")
                settings_response = await client.get("/api/settings")

        ensure(logout_response.status_code == HTTP_OK)
        ensure(settings_response.status_code == HTTP_UNAUTHORIZED)

    async def test_settings_allow_empty_proxy_only_when_disabled(self) -> None:
        with TemporaryDirectory() as directory, patch.object(
            web,
            "AVATAR_DIR",
            Path(directory) / "avatars",
        ):
            runtime_path = Path(directory) / "conf" / "runtime.json"
            async with self.make_client(
                AppConfig(web_password=TEST_WEB_PASSWORD), Path(directory) / "avatars"
            ) as client:
                await self.login(client)
                payload = {
                    "download_directory": str(Path(directory) / "downloads"),
                    "min_sleep_seconds": 10,
                    "max_sleep_seconds": 20,
                    "disk_usage_threshold": 90,
                    "api_url": "https://example.test/api",
                    "proxy_enabled": False,
                    "proxy_url": "",
                    "web_username": "admin",
                    "web_password": "",
                }
                with patch("cb_tools.services.orchestrator.save_runtime_config") as save_config:
                    save_config.side_effect = lambda _config: None
                    disabled_response = await client.put("/api/settings", json=payload)
                    enabled_response = await client.put(
                        "/api/settings",
                        json={**payload, "proxy_enabled": True},
                    )

        ensure(not runtime_path.exists())
        ensure(disabled_response.status_code == HTTP_OK)
        ensure(enabled_response.status_code == HTTP_UNPROCESSABLE_ENTITY)

    def test_decode_avatar_rejects_mismatched_signature(self) -> None:
        encoded = base64.b64encode(b"not a png").decode("ascii")

        try:
            _decode_avatar(f"data:image/png;base64,{encoded}")
        except ValueError:
            pass
        else:
            raise AssertionError

    def test_decode_avatar_accepts_png_signature(self) -> None:
        encoded = base64.b64encode(b"\x89PNG\r\n\x1a\npayload").decode("ascii")

        content, extension = _decode_avatar(f"data:image/png;base64,{encoded}")

        ensure(extension == "png")
        ensure(content.startswith(b"\x89PNG\r\n\x1a\n"))


if __name__ == "__main__":
    unittest.main()
