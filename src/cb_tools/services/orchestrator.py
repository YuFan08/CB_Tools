"""Live stream monitor with runtime controls for the WebUI."""

import asyncio
import contextlib
import random
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import psutil
from loguru import logger

from cb_tools.config import (
    AppConfig,
    save_runtime_config,
)
from cb_tools.core.exceptions import DiskSpaceFullError
from cb_tools.network.client import StreamMonitorClient
from cb_tools.network.extractor import parse_ajax_response
from cb_tools.services.downloader import AsyncDownloader
from cb_tools.utils.system import verify_disk_space


class StreamOrchestrator:
    def __init__(self, app_config: AppConfig) -> None:
        self.config = app_config
        self._wake_event = asyncio.Event()
        active_proxy = app_config.proxy_url if app_config.proxy_enabled else None
        self.downloader = AsyncDownloader(
            app_config.download_directory, active_proxy, on_finished=self._wake_event.set
        )
        self.models_to_check: set[str] = set(app_config.models)
        self.disabled_models: set[str] = set()
        self.next_check_at_per_model: dict[str, datetime] = {
            name: datetime.now(UTC) for name in app_config.models
        }
        self.model_states = dict.fromkeys(app_config.models, "waiting")
        self._is_running = False
        self.monitoring_paused = False
        self.next_check_at: datetime | None = None
        self.last_cycle_at: datetime | None = None
        self.last_error: str | None = None

    def _persist_models(self) -> None:
        self.config = self.config.model_copy(update={"models": sorted(self.model_states)})
        save_runtime_config(self.config)

    async def add_model(self, name: str) -> bool:
        name = name.strip().lower()
        if not name or name in self.model_states:
            return False
        self.model_states[name] = "waiting"
        self.models_to_check.add(name)
        self.next_check_at_per_model[name] = datetime.now(UTC)
        self._persist_models()
        self.trigger_check()
        return True

    async def remove_model(self, name: str) -> bool:
        name = name.lower()
        if name not in self.model_states:
            return False
        await self.downloader.stop(name)
        self.models_to_check.discard(name)
        self.disabled_models.discard(name)
        self.next_check_at_per_model.pop(name, None)
        self.model_states.pop(name, None)
        self.downloader.records.pop(name, None)
        self._persist_models()
        self._wake_event.set()
        return True

    async def pause_model(self, name: str) -> bool:
        if name not in self.model_states:
            return False
        self.disabled_models.add(name)
        self.models_to_check.discard(name)
        self.next_check_at_per_model.pop(name, None)
        await self.downloader.stop(name)
        self.model_states[name] = "paused"
        self._wake_event.set()
        return True

    def resume_model(self, name: str) -> bool:
        if name not in self.model_states:
            return False
        self.disabled_models.discard(name)
        self.models_to_check.add(name)
        self.model_states[name] = "waiting"
        self.next_check_at_per_model[name] = datetime.now(UTC)
        self.trigger_check()
        return True

    def trigger_check(self, name: str | None = None) -> None:
        if name:
            self.next_check_at_per_model[name] = datetime.now(UTC)
        else:
            for model_name in self.models_to_check:
                self.next_check_at_per_model[model_name] = datetime.now(UTC)
        if (
            name
            and name in self.model_states
            and name not in self.disabled_models
            and name not in self.downloader.active_processes
        ):
            self.models_to_check.add(name)
            self.model_states[name] = "waiting"
        self.next_check_at = datetime.now(UTC)
        self._wake_event.set()

    def pause_monitoring(self) -> None:
        self.monitoring_paused = True
        self.next_check_at = None
        self._wake_event.set()

    def resume_monitoring(self) -> None:
        self.monitoring_paused = False
        self.trigger_check()

    async def stop_all_downloads(self) -> None:
        if self.downloader.active_processes:
            await asyncio.gather(
                *(self.pause_model(name) for name in list(self.downloader.active_processes))
            )

    def update_settings(
        self,
        download_directory: str,
        min_sleep_seconds: int,
        max_sleep_seconds: int,
        disk_usage_threshold: int,
        api_url: str,
        proxy_enabled: bool,
        proxy_url: str,
        web_username: str,
        web_password: str | None = None,
    ) -> AppConfig:
        values = self.config.model_dump()
        values.update(
            download_directory=Path(download_directory).expanduser(),
            min_sleep_seconds=min_sleep_seconds,
            max_sleep_seconds=max_sleep_seconds,
            disk_usage_threshold=disk_usage_threshold,
            CB_API_URL=api_url,
            proxy_enabled=proxy_enabled,
            proxy_url=proxy_url,
            web_username=web_username,
        )
        if web_password:
            values["web_password"] = web_password
        new_config = AppConfig(**values)
        new_config.download_directory.mkdir(parents=True, exist_ok=True)
        self.config = new_config
        self.downloader.download_dir = new_config.download_directory
        self.downloader.proxy_url = new_config.proxy_url if new_config.proxy_enabled else None
        save_runtime_config(new_config)
        self.trigger_check()
        return new_config

    def _consume_finished_downloads(self) -> None:
        for name in self.downloader.get_finished():
            if name not in self.model_states or name in self.disabled_models:
                continue
            self.model_states[name] = "online"
            self.models_to_check.add(name)
            self.next_check_at_per_model[name] = datetime.now(UTC) + timedelta(seconds=60)

    async def _handle_finished_downloads(self) -> None:
        self._consume_finished_downloads()

    async def _execute_check_cycle(self) -> None:
        now = datetime.now(UTC)
        targets = {
            name
            for name in self.models_to_check
            if (
                name in self.model_states
                and name not in self.disabled_models
                and self.next_check_at_per_model.get(name, now) <= now
            )
        }
        if not targets:
            return
        checked_at = datetime.now(UTC)
        for name in targets:
            self.model_states[name] = "checking"

        active_proxy = self.config.proxy_url if self.config.proxy_enabled else None
        async with StreamMonitorClient(
            api_url=self.config.CB_API_URL,
            proxy_url=active_proxy,
        ) as client:
            result_map = await client.fetch_all_api(targets)
        for name in targets:
            if name not in self.model_states or name in self.disabled_models:
                continue
            data = result_map.get(name)
            if name in client.errors:
                self.model_states[name] = "error"
                self.next_check_at_per_model[name] = datetime.now(UTC) + timedelta(seconds=60)
                continue
            stream_info = parse_ajax_response(name, data) if data else None
            if not stream_info:
                self.model_states[name] = "offline"
                self.next_check_at_per_model[name] = datetime.now(UTC) + timedelta(
                    seconds=random.randint(  # noqa: S311
                        self.config.min_sleep_seconds,
                        self.config.max_sleep_seconds,
                    )
                )
                continue
            self.model_states[name] = "online"
            if name not in self.model_states or name in self.disabled_models:
                continue
            started = await self.downloader.start(stream_info)
            if name not in self.model_states or name in self.disabled_models:
                await self.downloader.stop(name)
                if name not in self.model_states:
                    self.downloader.records.pop(name, None)
                continue
            if started or name in self.downloader.active_processes:
                self.models_to_check.discard(name)
                self.model_states[name] = "recording"
                self.next_check_at_per_model.pop(name, None)
            else:
                self.model_states[name] = "online"
                self.next_check_at_per_model[name] = datetime.now(UTC) + timedelta(seconds=60)
        self.last_cycle_at = checked_at

    def snapshot(self) -> dict[str, Any]:
        self._consume_finished_downloads()
        models: list[dict[str, Any]] = []
        for name, status in sorted(self.model_states.items()):
            record = self.downloader.records.get(name)
            item: dict[str, Any] = {
                "name": name,
                "status": "recording"
                if name in self.downloader.active_processes and record
                else status,
            }
            if record:
                item["download"] = record.model_dump(mode="json")
            models.append(item)

        disk: dict[str, Any] = {"path": str(self.config.download_directory)}
        try:
            self.config.download_directory.mkdir(parents=True, exist_ok=True)
            usage = psutil.disk_usage(str(self.config.download_directory.resolve()))
            disk.update(
                percent=usage.percent,
                free=usage.free,
                total=usage.total,
                threshold=self.config.disk_usage_threshold,
            )
        except Exception as exc:
            disk["error"] = str(exc)

        next_check_at = (
            min(self.next_check_at_per_model.values())
            if self.next_check_at_per_model and not self.monitoring_paused
            else self.next_check_at
        )

        return {
            "monitoring_paused": self.monitoring_paused,
            "next_check_at": next_check_at.isoformat() if next_check_at else None,
            "last_cycle_at": self.last_cycle_at.isoformat() if self.last_cycle_at else None,
            "last_error": self.last_error,
            "active_downloads": len(self.downloader.active_processes),
            "total_models": len(models),
            "models": models,
            "disk": disk,
        }

    async def run(self) -> None:
        self._is_running = True
        logger.info("Stream monitor and WebUI orchestration started")
        try:
            while self._is_running:
                await self._handle_finished_downloads()
                if self.monitoring_paused:
                    self.next_check_at = None
                    await self._wait(5)
                    continue
                try:
                    verify_disk_space(
                        self.config.download_directory,
                        self.config.disk_usage_threshold,
                    )
                    await self._execute_check_cycle()
                    self.last_error = None
                except DiskSpaceFullError as exc:
                    self.last_error = str(exc)
                    self.monitoring_paused = True
                    logger.critical(str(exc))
                    await self.downloader.shutdown()
                    continue
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    self.last_error = str(exc)
                    logger.exception(f"Monitor cycle failed: {exc}")

                if self.next_check_at_per_model:
                    nearest = min(self.next_check_at_per_model.values())
                    interval = max(1, int((nearest - datetime.now(UTC)).total_seconds()))
                else:
                    interval = random.randint(  # noqa: S311
                        self.config.min_sleep_seconds,
                        self.config.max_sleep_seconds,
                    )
                self.next_check_at = datetime.now(UTC) + timedelta(seconds=interval)
                await self._wait(interval)
        finally:
            self._is_running = False
            self.next_check_at = None
            await self.downloader.shutdown()

    async def _wait(self, seconds: int) -> None:
        if self._wake_event.is_set():
            self._wake_event.clear()
            return
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(self._wake_event.wait(), timeout=seconds)
        self._wake_event.clear()

    async def shutdown(self) -> None:
        self._is_running = False
        self._wake_event.set()
