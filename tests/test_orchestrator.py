import asyncio
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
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

        with patch("cb_tools.services.orchestrator.save_runtime_config") as save_config:
            added = await orchestrator.add_model("Beta")

        ensure(added)
        ensure("beta" in orchestrator.model_states)
        ensure("beta" in orchestrator.models_to_check)
        ensure("beta" in orchestrator.next_check_at_per_model)
        ensure(orchestrator.config.models == ["alpha", "beta"])
        save_config.assert_called_once()

    async def test_pause_model_stops_download_and_removes_schedule(self) -> None:
        orchestrator = self.make_orchestrator()
        orchestrator.downloader.stop = AsyncMock(return_value=True)  # type: ignore[method-assign]

        paused = await orchestrator.pause_model("alpha")

        ensure(paused)
        orchestrator.downloader.stop.assert_awaited_once_with("alpha")
        ensure(orchestrator.model_states["alpha"] == "paused")
        ensure("alpha" in orchestrator.disabled_models)
        ensure("alpha" not in orchestrator.models_to_check)
        ensure("alpha" not in orchestrator.next_check_at_per_model)

    async def test_resume_model_readds_schedule_and_wakes_loop(self) -> None:
        orchestrator = self.make_orchestrator()
        await orchestrator.pause_model("alpha")
        orchestrator._wake_event.clear()

        resumed = orchestrator.resume_model("alpha")

        ensure(resumed)
        ensure(orchestrator.model_states["alpha"] == "waiting")
        ensure("alpha" in orchestrator.models_to_check)
        ensure("alpha" in orchestrator.next_check_at_per_model)
        ensure(orchestrator._wake_event.is_set())

    async def test_finished_download_becomes_offline_and_uses_normal_interval(self) -> None:
        orchestrator = self.make_orchestrator()
        orchestrator.config = orchestrator.config.model_copy(
            update={"min_sleep_seconds": 600, "max_sleep_seconds": 900}
        )
        orchestrator.downloader.finished_queue.put_nowait("alpha")
        before = datetime.now(UTC) + timedelta(seconds=600)

        await orchestrator._handle_finished_downloads()

        scheduled = orchestrator.next_check_at_per_model["alpha"]
        ensure(orchestrator.model_states["alpha"] == "offline")
        ensure("alpha" in orchestrator.models_to_check)
        ensure(scheduled >= before)
        ensure(scheduled <= datetime.now(UTC) + timedelta(seconds=900))

    async def test_finished_download_does_not_revive_paused_model(self) -> None:
        orchestrator = self.make_orchestrator()
        await orchestrator.pause_model("alpha")
        orchestrator.downloader.finished_queue.put_nowait("alpha")

        await orchestrator._handle_finished_downloads()

        ensure(orchestrator.model_states["alpha"] == "paused")
        ensure("alpha" not in orchestrator.models_to_check)
        ensure("alpha" not in orchestrator.next_check_at_per_model)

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

    async def test_next_check_at_prefers_global_cycle_schedule(self) -> None:
        orchestrator = self.make_orchestrator()
        expected = datetime.now(UTC) + timedelta(minutes=10)
        orchestrator.next_check_at = expected
        orchestrator.next_check_at_per_model["alpha"] = datetime.now(UTC) + timedelta(seconds=5)

        snapshot = orchestrator.snapshot()

        ensure(snapshot["next_check_at"] == expected.isoformat())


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
