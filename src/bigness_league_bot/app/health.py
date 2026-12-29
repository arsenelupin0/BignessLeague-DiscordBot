"""Docker health check. Do not load bot settings or private credentials here."""

import os
from pathlib import Path

from bigness_league_bot.infrastructure.discord.readiness import is_ready


def main() -> int:
    path = os.getenv("BLBOT_HEALTH_FILE")
    return 0 if path and is_ready(Path(path)) else 1


if __name__ == "__main__":
    raise SystemExit(main())
