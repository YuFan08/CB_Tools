import asyncio
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Self
from unittest.mock import AsyncMock, patch

from cb_tools.config import AppConfig
from cb_tools.core.models import DownloadRecord
from cb_tools.services.downloader import AsyncDownloader
from cb_tools.services.orchestrator import StreamOrchestrator

TEST_WEB_PASSWORD = "test_password_123"  # noqa: S105


def ensure(condition: bool) -> None:
    if not condition:
        raise AssertionError


class StreamOrchestratorTest(unittest.IsolatedAsyncioTestCase):
    def make_orchestrator(self) -> StreamOrchestrator:
        return StreamOrchestrator(AppConfig(models=["alpha"], web_password=TEST_WEB_PASSWORD))

    async def test_add_model_normalizes_and_persists(self) -> None:
        orchestrator = self.make_orchestrator()
        orchestrator._wake_event.clear()

        with patch("cb_tools.services.orchestrator.save_runtime_config") as save_config:
            added = await orchestrator.add_model("Beta")

        ensure(added)
        ensure("beta" in orchestrator.model_states)
        ensure("beta" in orchestrator.models_to_check)
        ensure(not hasattr(orchestrator, "next_check_at_per_model"))
        ensure(not orchestrator._wake_event.is_set())
        ensure(orchestrator.config.models == ["alpha", "beta"])
        save_config.assert_called_once()

    async def test_pause_model_stops_download_and_removes_from_global_cycle(self) -> None:
        orchestrator = self.make_orchestrator()
        orchestrator.downloader.stop = AsyncMock(return_value=True)  # type: ignore[method-assign]

        paused = await orchestrator.pause_model("alpha")

        ensure(paused)
        orchestrator.downloader.stop.assert_awaited_once_with("alpha")
        ensure(orchestrator.model_states["alpha"] == "paused")
        ensure("alpha" in orchestrator.disabled_models)
        ensure("alpha" not in orchestrator.models_to_check)

    async def test_resume_model_waits_for_next_global_cycle(self) -> None:
        orchestrator = self.make_orchestrator()
        await orchestrator.pause_model("alpha")
        orchestrator._wake_event.clear()

        resumed = orchestrator.resume_model("alpha")

        ensure(resumed)
        ensure(orchestrator.model_states["alpha"] == "waiting")
        ensure("alpha" in orchestrator.models_to_check)
        ensure(not orchestrator._wake_event.is_set())

    async def test_finished_download_becomes_offline_without_changing_global_deadline(self) -> None:
        orchestrator = self.make_orchestrator()
        expected = datetime.now(UTC) + timedelta(minutes=10)
        orchestrator.next_check_at = expected
        orchestrator._wake_event.clear()
        orchestrator.downloader.finished_queue.put_nowait("alpha")

        await orchestrator._handle_finished_downloads()

        ensure(orchestrator.model_states["alpha"] == "offline")
        ensure("alpha" in orchestrator.models_to_check)
        ensure(orchestrator.next_check_at == expected)
        ensure(not orchestrator._wake_event.is_set())

    async def test_finished_download_does_not_revive_paused_model(self) -> None:
        orchestrator = self.make_orchestrator()
        await orchestrator.pause_model("alpha")
        orchestrator.downloader.finished_queue.put_nowait("alpha")

        await orchestrator._handle_finished_downloads()

        ensure(orchestrator.model_states["alpha"] == "paused")
        ensure("alpha" not in orchestrator.models_to_check)

    async def test_snapshot_consumes_finished_download_before_reporting_status(self) -> None:
        orchestrator = self.make_orchestrator()
        orchestrator.model_states["alpha"] = "recording"
        orchestrator.downloader.records["alpha"] = DownloadRecord(
            model_name="alpha",
            status="completed",
            started_at=datetime.now(UTC) - timedelta(minutes=1),
            ended_at=datetime.now(UTC),
            output_file="downloads/alpha.mp4",
            stream_url="https://example.test/live.m3u8",
            return_code=0,
        )
        orchestrator.downloader.finished_queue.put_nowait("alpha")

        snapshot = orchestrator.snapshot()

        ensure(snapshot["models"][0]["status"] == "offline")

    async def test_snapshot_only_reports_global_cycle_schedule(self) -> None:
        orchestrator = self.make_orchestrator()
        expected = datetime.now(UTC) + timedelta(minutes=10)
        orchestrator.next_check_at = expected

        snapshot = orchestrator.snapshot()

        ensure(snapshot["next_check_at"] == expected.isoformat())

    async def test_manual_model_check_triggers_one_global_cycle(self) -> None:
        orchestrator = self.make_orchestrator()
        orchestrator.next_check_at = datetime.now(UTC) + timedelta(minutes=10)
        orchestrator._wake_event.clear()

        orchestrator.trigger_check("alpha")

        ensure(orchestrator.next_check_at is not None)
        ensure(orchestrator.next_check_at <= datetime.now(UTC))
        ensure(orchestrator._wake_event.is_set())

    async def test_global_cycle_checks_all_enabled_models_together(self) -> None:
        orchestrator = StreamOrchestrator(
            AppConfig(models=["alpha", "beta"], web_password=TEST_WEB_PASSWORD)
        )
        checked: list[set[str]] = []

        class FakeClient:
            def __init__(self, **_kwargs: object) -> None:
                self.errors: set[str] = set()

            async def __aenter__(self) -> Self:
                return self

            async def __aexit__(self, *_args: object) -> None:
                return None

            async def fetch_all_api(self, names: set[str]) -> dict[str, dict[str, object]]:
                checked.append(names)
                return {}

        with patch("cb_tools.services.orchestrator.StreamMonitorClient", FakeClient):
            await orchestrator._execute_check_cycle()

        ensure(checked == [{"alpha", "beta"}])
        ensure(orchestrator.model_states["alpha"] == "offline")
        ensure(orchestrator.model_states["beta"] == "offline")

    async def test_global_cycle_interval_uses_configured_range(self) -> None:
        orchestrator = self.make_orchestrator()
        expected_interval = 750
        before = datetime.now(UTC) + timedelta(seconds=expected_interval)

        with patch(
            "cb_tools.services.orchestrator.random.randint", return_value=expected_interval
        ):
            interval = orchestrator._schedule_next_cycle()

        ensure(interval == expected_interval)
        ensure(orchestrator.next_check_at is not None)
        ensure(orchestrator.next_check_at >= before)
        ensure(orchestrator.downloader.on_finished is None)


class AsyncDownloaderShutdownTest(unittest.IsolatedAsyncioTestCase):
    async def test_shutdown_stops_all_active_processes(self) -> None:
        class RecordingDownloader(AsyncDownloader):
            def __init__(self) -> None:
                super().__init__(download_dir=Path("downloads"))
                self.stopped: list[str] = []

            async def stop(self, name: str) -> bool:
                await asyncio.sleep(0)
                self.stopped.append(name)
                self.active_processes.pop(name, None)
                return True

        downloader = RecordingDownloader()
        downloader.active_processes = {"alpha": object(), "beta": object()}  # type: ignore[dict-item]

        await downloader.shutdown()

        ensure(sorted(downloader.stopped) == ["alpha", "beta"])
        ensure(downloader.active_processes == {})


if __name__ == "__main__":
    unittest.main()
