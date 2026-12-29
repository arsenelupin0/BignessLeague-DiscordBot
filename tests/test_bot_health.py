from __future__ import annotations

import os
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock, Mock, PropertyMock, patch

from discord import Client, ClientUser
from discord.gateway import DiscordWebSocket

from bigness_league_bot.app.health import main as healthcheck
from bigness_league_bot.core.settings import Settings
from bigness_league_bot.infrastructure.discord.bot import BignessLeagueBot
from bigness_league_bot.infrastructure.discord.readiness import DiscordReadiness
from bigness_league_bot.infrastructure.discord.sync import SyncReport

ROOT = Path(__file__).resolve().parents[1]


class BotHealthTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        root = Path(self.enterContext(TemporaryDirectory()))
        self.marker = root / "ready"
        self.enterContext(patch.dict(os.environ, {"BLBOT_HEALTH_FILE": str(self.marker)}))
        self.marker.write_text("ready", encoding="ascii")
        self.bot = BignessLeagueBot(Settings(
            token="test",
            expected_application_id=123,
            health_file=self.marker,
            locales_dir=ROOT / "aa_resources/locales",
            ticket_state_file=root / "tickets.json",
            sync_scope="global",
        ))
        self.addCleanup(self.bot.readiness.offline)

    async def test_unexpected_identity_stops_before_extensions_or_sync(self) -> None:
        with (
            patch.object(Client, "application_id", new_callable=PropertyMock, return_value=456),
            patch.object(self.bot.tree, "set_translator") as translator,
            patch("bigness_league_bot.infrastructure.discord.bot.load_extensions") as extensions,
            patch("bigness_league_bot.infrastructure.discord.bot.sync_command_tree") as sync,
        ):
            with self.assertRaisesRegex(RuntimeError, "BLBOT_APPLICATION_ID"):
                await self.bot.setup_hook()
        translator.assert_not_awaited()
        extensions.assert_not_awaited()
        sync.assert_not_awaited()
        self.assertEqual(healthcheck(), 1)

    async def test_authenticated_bot_is_not_ready_until_gateway_event(self) -> None:
        with (
            patch.object(Client, "application_id", new_callable=PropertyMock, return_value=123),
            patch.object(self.bot.tree, "set_translator"),
            patch("bigness_league_bot.infrastructure.discord.bot.load_extensions"),
            patch("bigness_league_bot.infrastructure.discord.bot.sync_command_tree",
                  return_value=SyncReport(scope="global", command_names=())) as sync,
        ):
            await self.bot.setup_hook()
        sync.assert_awaited_once()
        self.assertEqual(healthcheck(), 1)

    async def test_ready_disconnect_resume_and_shutdown(self) -> None:
        self.assertFalse(self.marker.exists())
        self.assertEqual(healthcheck(), 1)
        client: Client = self.bot
        user = Mock(spec_set=ClientUser, id=123)
        websocket = Mock(spec_set=DiscordWebSocket, open=True)
        with (
            patch.object(Client, "user", new_callable=PropertyMock, return_value=user),
            patch.object(client, "ws", websocket),
            patch.object(client, "is_ready", return_value=True),
            patch.object(Client, "close", new_callable=AsyncMock) as close,
        ):
            await self.bot.on_ready()
            await self.bot.on_ready()
            self.assertEqual(healthcheck(), 0)
            await self.bot.on_disconnect()
            self.assertFalse(self.marker.exists())
            self.assertEqual(healthcheck(), 1)
            await self.bot.on_resumed()
            self.assertEqual(healthcheck(), 0)
            await self.bot.close()
            close.assert_awaited_once()
        self.assertFalse(self.marker.exists())

    async def test_failed_first_refresh_clears_the_marker_and_allows_retry(self) -> None:
        with patch("os.utime", side_effect=OSError("cannot refresh")):
            with self.assertRaisesRegex(OSError, "cannot refresh"):
                self.bot.readiness.ready()
        self.assertFalse(self.marker.exists())
        self.assertEqual(healthcheck(), 1)
        self.bot.readiness.ready()
        self.assertEqual(healthcheck(), 0)

    async def test_hung_event_loop_expires_without_a_disconnect(self) -> None:
        self.bot.readiness.ready()
        stale = time.time() - 60
        os.utime(self.marker, (stale, stale))
        self.assertEqual(healthcheck(), 1)

    async def test_misconfigured_path_does_not_remove_existing_data(self) -> None:
        self.marker.write_text("saved state", encoding="ascii")
        with self.assertRaisesRegex(ValueError, "BLBOT_HEALTH_FILE"):
            DiscordReadiness(self.marker)
        self.assertEqual(self.marker.read_text(), "saved state")

    @unittest.skipUnless(os.name == "posix", "El contenedor de Linux usa flock")
    async def test_abrupt_exit_leaves_an_unlocked_marker_that_is_not_healthy(self) -> None:
        self.marker.write_text("ready", encoding="ascii")
        self.assertEqual(healthcheck(), 1)

    async def test_unmanaged_bot_needs_no_marker_or_healthcheck(self) -> None:
        del os.environ["BLBOT_HEALTH_FILE"]
        readiness = DiscordReadiness(None)
        readiness.ready()
        readiness.offline()
        self.assertFalse(self.marker.exists())
        self.assertEqual(healthcheck(), 1)
