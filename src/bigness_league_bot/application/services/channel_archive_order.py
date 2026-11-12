from __future__ import annotations

from collections.abc import Sequence

from bigness_league_bot.application.services.match_replay_groups import (
    parse_match_channel_reference,
)


def ordered_match_channel_indices(channel_names: Sequence[str]) -> list[int]:
    """Order regular matches numerically, keeping other channels in their slots."""
    matches: list[tuple[int, int, int]] = []
    for index, name in enumerate(channel_names):
        reference = parse_match_channel_reference(name)
        if reference is not None:
            matches.append((reference.matchday, reference.match_number, index))

    indices = list(range(len(channel_names)))
    for slot, (_, _, source) in zip(
            (item[2] for item in matches), sorted(matches), strict=True,
    ):
        indices[slot] = source
    return indices
