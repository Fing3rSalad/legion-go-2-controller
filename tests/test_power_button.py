import unittest
from unittest.mock import AsyncMock, Mock, patch

from backend import power_button


class PowerButtonRecoveryTests(unittest.IsolatedAsyncioTestCase):
    async def recover(self, samples, offset=10):
        service = AsyncMock(return_value=(0, b"", b""))
        with patch.object(power_button, "measure", side_effect=samples), patch.object(
            power_button.asyncio, "sleep", new_callable=AsyncMock,
        ):
            await power_button.recover(service, lambda: offset, 10, 0.05, Mock())
        return service

    async def test_restarts_only_after_two_busy_samples(self):
        service = await self.recover([("7", 0, 0), ("7", 3, 3), ("7", 6, 6)])
        service.assert_awaited_once_with("try-restart", power_button.UNIT)

    async def test_does_not_restart_when_load_drops_or_pid_changes(self):
        for last in [("7", 3, 6), ("8", 6, 6), None]:
            with self.subTest(last=last):
                service = await self.recover([("7", 0, 0), ("7", 3, 3), last])
                service.assert_not_awaited()

    async def test_disregards_sample_across_another_suspend(self):
        service = await self.recover([("7", 0, 0), ("7", 3, 3)], offset=11)
        service.assert_not_awaited()
