from __future__ import annotations

import asyncio

import discord

from bigness_league_bot.application.services.channel_archive_order import (
    ordered_match_channel_indices,
)
from bigness_league_bot.core.localization import localize
from bigness_league_bot.infrastructure.discord.channel_access_management import ChannelManagementError
from bigness_league_bot.infrastructure.i18n.keys import I18N

_ARCHIVE_LOCKS: dict[int, asyncio.Lock] = {}


async def move_to_ordered_archive(
        channel: discord.TextChannel,
        *,
        category: discord.CategoryChannel,
        separator: discord.TextChannel,
        place_before_separator: bool,
        reason: str,
) -> None:
    """Insert and sort the destination division in one Discord position update."""
    lock = _ARCHIVE_LOCKS.setdefault(channel.guild.id, asyncio.Lock())
    async with lock:
        # REST avoids stale gateway positions when several archives run in a row.
        snapshot = await channel.guild.fetch_channels()
        channels = sorted(
            (item for item in snapshot
             if item._sorting_bucket == channel._sorting_bucket
             and item.category_id == category.id and item.id != channel.id),
            key=lambda item: (item.position, item.id),
        )
        separator_index = next(
            (index for index, item in enumerate(channels) if item.id == separator.id),
            None,
        )
        if separator_index is None:
            # The configured separator may have been moved since validation.
            raise ChannelManagementError(localize(
                I18N.errors.channel_management.archive_separator_not_in_category,
                channel_id=separator.id,
                category_id=category.id,
            ))

        insertion_index = separator_index if place_before_separator else separator_index + 1
        channels.insert(insertion_index, channel)
        separator_index = next(i for i, item in enumerate(channels) if item.id == separator.id)
        start, end = (0, separator_index) if place_before_separator else (separator_index + 1, len(channels))
        division = channels[start:end]
        indices = ordered_match_channel_indices([
            item.name if isinstance(item, discord.TextChannel) else "" for item in division
        ])
        channels[start:end] = [division[index] for index in indices]

        # discord.py's GuildChannel.move uses this same bulk endpoint. Include
        # parent/permission fields only for the archived channel, preserving ACLs.
        payload = []
        for position, item in enumerate(channels):
            update = {"id": item.id, "position": position}
            if item.id == channel.id:
                update.update(parent_id=category.id, lock_permissions=False)
            payload.append(update)
        await channel._state.http.bulk_channel_update(channel.guild.id, payload, reason=reason)
