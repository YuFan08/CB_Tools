"""FastAPI control surface for the stream downloader."""

import asyncio
import base64
import binascii
import hmac
import re
import secrets
import time
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, HttpUrl, field_validator

from cb_tools.config import AVATAR_DIR, DEFAULT_WEB_PASSWORD
from cb_tools.services.orchestrator import StreamOrchestrator

STATIC_DIR = Path(__file__).with_name("web_static")
MODEL_PATTERN = re.compile(r"^[a-zA-Z0-9_]{1,80}$")
AVATAR_PATTERN = re.compile(
    r"^data:image/(png|jpeg|webp|gif);base64,(.+)$",
    re.DOTALL,
)
AVATAR_EXTENSIONS = ("png", "jpg", "webp", "gif")
MAX_AVATAR_BYTES = 2 * 1024 * 1024
SESSION_COOKIE = "cb_tools_session"
SESSION_MAX_AGE = 24 * 60 * 60
LOGIN_WINDOW_SECONDS = 5 * 60
MAX_LOGIN_ATTEMPTS = 10
MIN_WEB_PASSWORD_LENGTH = 8


class LoginCredentials(BaseModel):
    username: str = Field(min_length=1, max_length=80)
    password: str = Field(min_length=1, max_length=200)


class ModelCreate(BaseModel):
    name: str

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        value = value.strip().lower()
        if not MODEL_PATTERN.fullmatch(value):
            msg = "主播名只能包含字母、数字和下划线"
            raise ValueError(msg)
        return value


class AvatarUpdate(BaseModel):
    data_url: str = Field(min_length=20, max_length=3_000_000)


class SettingsUpdate(BaseModel):
    download_directory: str = Field(min_length=1, max_length=500)
    min_sleep_seconds: int = Field(ge=10, le=86400)
    max_sleep_seconds: int = Field(ge=10, le=86400)
    disk_usage_threshold: int = Field(ge=1, le=100)
    api_url: HttpUrl
    proxy_enabled: bool = False
    proxy_url: str = Field(default="", max_length=500)
    web_username: str = Field(min_length=1, max_length=80)
    web_password: str = Field(default="", max_length=200)

    @field_validator("web_password")
    @classmethod
    def validate_web_password(cls, value: str) -> str:
        if value and len(value) < MIN_WEB_PASSWORD_LENGTH:
            msg = "WebUI 新密码至少需要 8 位"
            raise ValueError(msg)
        return value


def _avatar_path(name: str) -> Path | None:
    for extension in AVATAR_EXTENSIONS:
        path = AVATAR_DIR / f"{name}.{extension}"
        if path.exists():
            return path
    return None


def _avatar_url(name: str) -> str | None:
    path = _avatar_path(name)
    if not path:
        return None
    return f"/avatars/{path.name}?v={path.stat().st_mtime_ns}"


def _decode_avatar(data_url: str) -> tuple[bytes, str]:
    match = AVATAR_PATTERN.fullmatch(data_url)
    if not match:
        message = "仅支持 PNG、JPG、WebP 或 GIF 图片"
        raise ValueError(message)

    image_type, encoded = match.groups()
    try:
        content = base64.b64decode(encoded, validate=True)
    except (ValueError, binascii.Error) as exc:
        message = "头像数据无效"
        raise ValueError(message) from exc
    if not content or len(content) > MAX_AVATAR_BYTES:
        message = "头像大小必须小于 2 MB"
        raise ValueError(message)

    signatures = {
        "png": content.startswith(b"\x89PNG\r\n\x1a\n"),
        "jpeg": content.startswith(b"\xff\xd8\xff"),
        "webp": content.startswith(b"RIFF") and content[8:12] == b"WEBP",
        "gif": content.startswith((b"GIF87a", b"GIF89a")),
    }
    if not signatures[image_type]:
        message = "图片内容与格式不匹配"
        raise ValueError(message)
    extension = "jpg" if image_type == "jpeg" else image_type
    return content, extension


def _install_authentication(app: FastAPI, orchestrator: StreamOrchestrator) -> None:
    active_sessions: set[str] = set()
    failed_attempts: dict[str, list[float]] = {}

    def is_authenticated(request: Request) -> bool:
        cookie = request.cookies.get(SESSION_COOKIE, "")
        if not cookie:
            return False
        return any(hmac.compare_digest(cookie, token) for token in active_sessions)

    @app.middleware("http")
    async def require_login(request: Request, call_next) -> Response:  # type: ignore[no-untyped-def]
        path = request.url.path
        is_public = path in {"/login", "/api/auth/login"} or path.startswith("/static/")
        if is_public or is_authenticated(request):
            return await call_next(request)
        if path.startswith("/api/"):
            return JSONResponse({"detail": "登录已过期, 请重新登录"}, status_code=401)
        return RedirectResponse("/login", status_code=303)

    @app.get("/login", include_in_schema=False)
    async def login_page(request: Request) -> Response:
        if is_authenticated(request):
            return RedirectResponse("/", status_code=303)
        return FileResponse(STATIC_DIR / "login.html")

    @app.post("/api/auth/login", include_in_schema=False)
    async def login(payload: LoginCredentials, request: Request) -> Response:
        client_key = request.client.host if request.client else "unknown"
        now = time.monotonic()
        recent_attempts = [
            attempt
            for attempt in failed_attempts.get(client_key, [])
            if now - attempt < LOGIN_WINDOW_SECONDS
        ]
        failed_attempts[client_key] = recent_attempts
        if len(recent_attempts) >= MAX_LOGIN_ATTEMPTS:
            return JSONResponse(
                {"detail": "尝试次数过多, 请 5 分钟后再试"},
                status_code=429,
            )

        config = orchestrator.config
        if config.web_password == DEFAULT_WEB_PASSWORD:
            return JSONResponse(
                {"detail": "WebUI 默认密码不可用于登录, 请先修改密码"},
                status_code=503,
            )
        username_matches = hmac.compare_digest(payload.username, config.web_username)
        password_matches = hmac.compare_digest(payload.password, config.web_password)
        if not (username_matches and password_matches):
            recent_attempts.append(now)
            await asyncio.sleep(0.35)
            return JSONResponse({"detail": "用户名或密码错误"}, status_code=401)

        failed_attempts.pop(client_key, None)
        user_token = secrets.token_urlsafe(32)
        active_sessions.add(user_token)
        response = JSONResponse({"ok": True})
        response.set_cookie(
            SESSION_COOKIE,
            user_token,
            max_age=SESSION_MAX_AGE,
            httponly=True,
            samesite="strict",
            secure=request.url.scheme == "https",
            path="/",
        )
        return response

    @app.post("/api/auth/logout", include_in_schema=False)
    async def logout(request: Request) -> Response:
        cookie = request.cookies.get(SESSION_COOKIE, "")
        if cookie:
            active_sessions.discard(cookie)
        response = JSONResponse({"ok": True})
        response.delete_cookie(SESSION_COOKIE, path="/")
        return response


def create_web_app(orchestrator: StreamOrchestrator) -> FastAPI:  # noqa: PLR0915
    AVATAR_DIR.mkdir(parents=True, exist_ok=True)
    app = FastAPI(
        title="CB Tools Control Center",
        docs_url="/api/docs",
        redoc_url=None,
    )
    _install_authentication(app, orchestrator)
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
    app.mount("/avatars", StaticFiles(directory=AVATAR_DIR), name="avatars")

    @app.get("/", include_in_schema=False)
    async def index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    @app.get("/api/overview")
    async def overview() -> dict:
        data = orchestrator.snapshot()
        for model in data["models"]:
            model["avatar_url"] = _avatar_url(model["name"])
        return data

    @app.get("/api/settings")
    async def get_settings() -> dict:
        config = orchestrator.config
        return {
            "download_directory": str(config.download_directory),
            "min_sleep_seconds": config.min_sleep_seconds,
            "max_sleep_seconds": config.max_sleep_seconds,
            "disk_usage_threshold": config.disk_usage_threshold,
            "api_url": config.CB_API_URL,
            "proxy_enabled": config.proxy_enabled,
            "proxy_url": config.proxy_url,
            "web_username": config.web_username,
            "web_password": "",
        }

    @app.put("/api/settings")
    async def update_settings(payload: SettingsUpdate) -> dict:
        try:
            config = orchestrator.update_settings(
                download_directory=payload.download_directory,
                min_sleep_seconds=payload.min_sleep_seconds,
                max_sleep_seconds=payload.max_sleep_seconds,
                disk_usage_threshold=payload.disk_usage_threshold,
                api_url=str(payload.api_url),
                proxy_enabled=payload.proxy_enabled,
                proxy_url=payload.proxy_url.rstrip("/"),
                web_username=payload.web_username,
                web_password=payload.web_password or None,
            )
        except Exception as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return {"ok": True, "download_directory": str(config.download_directory)}

    @app.post("/api/models", status_code=201)
    async def add_model(payload: ModelCreate) -> dict:
        if not await orchestrator.add_model(payload.name):
            raise HTTPException(status_code=409, detail="该主播已在名单中")
        return {"ok": True, "name": payload.name}

    @app.delete("/api/models/{name}")
    async def remove_model(name: str) -> dict:
        name = name.lower()
        if not await orchestrator.remove_model(name):
            raise HTTPException(status_code=404, detail="未找到该主播")
        avatar = _avatar_path(name)
        if avatar:
            avatar.unlink(missing_ok=True)
        return {"ok": True}

    @app.post("/api/models/{name}/avatar")
    async def update_avatar(name: str, payload: AvatarUpdate) -> dict:
        name = name.lower()
        if name not in orchestrator.model_states:
            raise HTTPException(status_code=404, detail="未找到该主播")
        try:
            content, extension = _decode_avatar(payload.data_url)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

        for old_extension in AVATAR_EXTENSIONS:
            (AVATAR_DIR / f"{name}.{old_extension}").unlink(missing_ok=True)
        target = AVATAR_DIR / f"{name}.{extension}"
        temporary = AVATAR_DIR / f".{name}.{extension}.tmp"
        temporary.write_bytes(content)
        temporary.replace(target)
        return {"ok": True, "avatar_url": _avatar_url(name)}

    @app.post("/api/models/{name}/pause")
    async def pause_model(name: str) -> dict:
        if not await orchestrator.pause_model(name.lower()):
            raise HTTPException(status_code=404, detail="未找到该主播")
        return {"ok": True}

    @app.post("/api/models/{name}/resume")
    async def resume_model(name: str) -> dict:
        if not orchestrator.resume_model(name.lower()):
            raise HTTPException(status_code=404, detail="未找到该主播")
        return {"ok": True}

    @app.post("/api/models/{name}/check")
    async def check_model(name: str) -> dict:
        name = name.lower()
        if name not in orchestrator.model_states:
            raise HTTPException(status_code=404, detail="未找到该主播")
        orchestrator.trigger_check(name)
        return {"ok": True}

    @app.post("/api/monitor/pause")
    async def pause_monitor() -> dict:
        orchestrator.pause_monitoring()
        return {"ok": True}

    @app.post("/api/monitor/resume")
    async def resume_monitor() -> dict:
        orchestrator.resume_monitoring()
        return {"ok": True}

    @app.post("/api/monitor/check")
    async def check_all() -> dict:
        orchestrator.trigger_check()
        return {"ok": True}

    @app.post("/api/downloads/stop")
    async def stop_all_downloads() -> dict:
        await orchestrator.stop_all_downloads()
        return {"ok": True}

    return app
