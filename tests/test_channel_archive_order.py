from __future__ import annotations

import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

import discord

from bigness_league_bot.application.services.channel_archive_order import ordered_match_channel_indices
from bigness_league_bot.application.services.channel_closure import (
    MATCH_CHANNEL_STATUS_ICONS,
    format_final_four_final_channel_name,
    format_match_channel_name,
    with_match_channel_status,
)
from bigness_league_bot.infrastructure.discord.channel_access_management import ChannelManagementError
from bigness_league_bot.infrastructure.discord.channel_management import archive_text_channel


class ArchiveOrderTests(unittest.TestCase):
    def test_numeric_order_with_both_name_formats_and_statuses(self):
        for status in MATCH_CHANNEL_STATUS_ICONS:
            with self.subTest(status=status):
                names = ["j10-partido-1", format_match_channel_name(5, 10),
                         with_match_channel_status(format_match_channel_name(5, 2), status),
                         "j1-partido-1", "j5-partido-1"]
                self.assertEqual(ordered_match_channel_indices(names), [3, 4, 2, 1, 0])

    def test_special_and_unrelated_channels_keep_their_slots(self):
        names = ["j5-partido-2", "informacion", "j5-partido-1",
                 format_final_four_final_channel_name()]
        self.assertEqual(ordered_match_channel_indices(names), [2, 1, 0, 3])

    def test_duplicate_references_keep_their_relative_order(self):
        self.assertEqual(ordered_match_channel_indices([
            "j5-partido-1", "j1-partido-1", format_match_channel_name(5, 1),
        ]), [1, 0, 2])


class _GuildStub:
    id = 123

    def __init__(self, names):
        self._state = SimpleNamespace(http=SimpleNamespace(
            bulk_channel_update=AsyncMock(side_effect=self._update),
        ))
        self.category = discord.CategoryChannel(
            state=self._state, guild=self, data={"id": "100", "name": "archivo", "position": 0},
        )
        self.rows = [dict(id=str(i + 10), name=name, type=0, position=i, parent_id="100")
                     for i, name in enumerate(names)]
        # Cached objects deliberately never change, as with delayed gateway events.
        self.cached = self._snapshot()
        self.separator = next(item for item in self.cached if item.name == "separador")
        self.fetch_channels = AsyncMock(side_effect=self._fetch)
        self.settings = SimpleNamespace(
            gold_division_category_id=200, silver_division_category_id=300,
            archived_match_channel_category_id=100,
            archived_match_channel_separator_id=self.separator.id,
        )

    def _snapshot(self):
        factories = {0: discord.TextChannel, 2: discord.VoiceChannel, 15: discord.ForumChannel}
        return [factories[row["type"]](state=self._state, guild=self, data=dict(row)) for row in self.rows]

    async def _fetch(self):
        return self._snapshot()

    def get_channel(self, channel_id):
        return self.category if channel_id == self.category.id else self.separator

    def incoming(self, name, *, gold=False, channel_id=900):
        row = dict(id=str(channel_id), name=name, type=0, position=0,
                   parent_id="200" if gold else "300")
        self.rows.append(row)
        return discord.TextChannel(state=self._state, guild=self, data=dict(row))

    async def _update(self, guild_id, payload, *, reason):
        self.assert_payload = payload
        for update in payload:
            row = next(row for row in self.rows if int(row["id"]) == update["id"])
            row["position"] = update["position"]
            if "parent_id" in update:
                row["parent_id"] = str(update["parent_id"])

    def archive_names(self):
        return [row["name"] for row in sorted(self.rows, key=lambda row: row["position"])
                if row["parent_id"] == "100"]


class ArchiveWorkflowTests(unittest.IsolatedAsyncioTestCase):
    actor = SimpleNamespace(id=42, display_name="Staff", name="Staff", discriminator="0")

    async def test_silver_j5_p2_goes_after_p1_and_repairs_existing_order(self):
        guild = _GuildStub(["j1-partido-1", "separador", "j5-partido-1", "j2-partido-1"])
        result = await archive_text_channel(guild.incoming("j5-partido-2"), self.actor, guild.settings)
        self.assertEqual(guild.archive_names(), ["j1-partido-1", "separador",
                                                 "j2-partido-1", "j5-partido-1", "j5-partido-2"])
        self.assertEqual(result.summary.key, "actions.channel_management.archive_below_separator_summary")
        guild._state.http.bulk_channel_update.assert_awaited_once()
        moved = next(item for item in guild.assert_payload if item["id"] == 900)
        self.assertEqual(moved["parent_id"], 100)
        self.assertIs(moved["lock_permissions"], False)
        self.assertTrue(all(set(item) == {"id", "position"} for item in guild.assert_payload if item["id"] != 900))

    async def test_gold_is_sorted_above_separator_without_sorting_silver(self):
        guild = _GuildStub(["j10-partido-1", "j1-partido-1", "separador", "j5-partido-2", "j5-partido-1"])
        await archive_text_channel(guild.incoming("j5-partido-1", gold=True), self.actor, guild.settings)
        self.assertEqual(guild.archive_names(), ["j1-partido-1", "j5-partido-1", "j10-partido-1",
                                                 "separador", "j5-partido-2", "j5-partido-1"])

    async def test_empty_divisions(self):
        for gold in (False, True):
            with self.subTest(gold=gold):
                guild = _GuildStub(["separador"])
                await archive_text_channel(guild.incoming("j1-partido-1", gold=gold), self.actor, guild.settings)
                self.assertEqual(guild.archive_names(), ["j1-partido-1", "separador"] if gold
                else ["separador", "j1-partido-1"])

    async def test_concurrent_archives_use_fresh_positions(self):
        guild = _GuildStub(["separador", "j5-partido-1"])
        first = guild.incoming("j5-partido-3")
        second = guild.incoming("j5-partido-2", channel_id=901)
        await asyncio.gather(archive_text_channel(first, self.actor, guild.settings),
                             archive_text_channel(second, self.actor, guild.settings))
        self.assertEqual(guild.archive_names(), ["separador", "j5-partido-1", "j5-partido-2", "j5-partido-3"])
        self.assertEqual(guild.fetch_channels.await_count, 2)

    async def test_missing_separator_in_fresh_snapshot_aborts_without_mutation(self):
        guild = _GuildStub(["separador"])
        channel = guild.incoming("j1-partido-1")
        guild.rows[0]["parent_id"] = "400"
        with self.assertRaises(ChannelManagementError):
            await archive_text_channel(channel, self.actor, guild.settings)
        guild._state.http.bulk_channel_update.assert_not_awaited()

    async def test_forums_keep_their_slot_and_voice_and_other_categories_are_excluded(self):
        guild = _GuildStub(["separador", "j5-partido-2", "foro", "j5-partido-1"])
        guild.rows[2]["type"] = 15
        guild.rows.extend([
            dict(id="500", name="voz", type=2, position=5, parent_id="100", bitrate=64000, user_limit=0),
            dict(id="501", name="otro", type=0, position=1, parent_id="400"),
        ])
        await archive_text_channel(guild.incoming("j5-partido-3"), self.actor, guild.settings)
        payload_ids = [item["id"] for item in guild.assert_payload]
        self.assertNotIn(500, payload_ids)
        self.assertNotIn(501, payload_ids)
        self.assertEqual(payload_ids, [10, 13, 11, 12, 900])

    async def test_discord_failure_is_propagated(self):
        guild = _GuildStub(["separador"])
        guild._state.http.bulk_channel_update.side_effect = RuntimeError("Discord unavailable")
        with self.assertRaisesRegex(RuntimeError, "Discord unavailable"):
            await archive_text_channel(guild.incoming("j1-partido-1"), self.actor, guild.settings)


if __name__ == "__main__":
    unittest.main()
