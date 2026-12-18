from __future__ import annotations

import hashlib
import json
import os
from importlib.metadata import version
from pathlib import Path

from google.oauth2 import service_account

from bigness_league_bot.core.settings import Settings
from bigness_league_bot.infrastructure.discord.match_schedule_store import MatchScheduleStore
from bigness_league_bot.infrastructure.discord.pending_team_signing_assignments import PendingTeamSigningAssignmentStore
from bigness_league_bot.infrastructure.discord.tickets import TicketStateStore
from bigness_league_bot.infrastructure.replays.rrrocket import RrrocketNameReader
from bigness_league_bot.infrastructure.ticket_ai.control import TicketAiControl


def files_in(root: Path) -> dict[Path, str]:
    checksums = {}
    for path in root.rglob("*"):
        if path.is_file() and "__pycache__" not in path.parts and path.suffix not in {".pyc", ".pyo"}:
            with path.open("rb") as source:
                checksums[path.relative_to(root)] = hashlib.file_digest(source, "sha256").hexdigest()
    return checksums


def state_count(path: Path, key: str, loaded: int) -> int:
    with path.open(encoding="utf-8") as source:
        count = len(json.load(source)[key])
    if count != loaded:
        raise ValueError(f"El almacén {key} cargó {loaded} registros de {count}.")
    return count


source = Path("/app/src/bigness_league_bot")
native_source = Path("/native-src/bigness_league_bot")
if files_in(source) != files_in(native_source):
    raise SystemExit("El código de la imagen difiere del despliegue actual de systemd.")

settings = Settings.from_env()
if settings.environment != "production" or not settings.token:
    raise SystemExit("No se pudo cargar el perfil de producción.")
service_account.Credentials.from_service_account_file(str(settings.google_service_account_file))

state_dir = Path("/app/aa_var")
for path in (
        settings.ticket_state_file,
        settings.match_schedule_state_file,
        settings.pending_team_signing_assignments_file,
        settings.log_dir / "bigness_league.log",
):
    if not path.is_relative_to(state_dir) or not os.access(path.parent, os.W_OK | os.X_OK):
        raise SystemExit(f"El usuario del contenedor no puede escribir en {path.parent}.")

tickets = TicketStateStore(settings.ticket_state_file)
schedules = MatchScheduleStore(settings.match_schedule_state_file)
signings = PendingTeamSigningAssignmentStore(settings.pending_team_signing_assignments_file)
ticket_count = state_count(settings.ticket_state_file, "tickets", len(tickets._records))
schedule_count = state_count(settings.match_schedule_state_file, "schedules", len(schedules._entries))
signing_count = state_count(settings.pending_team_signing_assignments_file, "assignments", len(signings._assignments))
replays = sorted(path for path in (state_dir / "match_replays/uploads").glob("*.replay") if path.is_file())
if not replays:
    raise SystemExit("No se encontraron replays locales para la comprobación.")
RrrocketNameReader(settings.replay_name_parser_path).read_names(replays[0].read_bytes())

print(f"Código igual al de systemd y dependencias disponibles. Pillow {version('pillow')}.")
print(f"Tickets {ticket_count} ({len(tickets.active_records())} abiertos), siguiente {tickets.next_ticket_number()}.")
print(f"Horarios {schedule_count}, fichajes {signing_count}, replays {len(replays)}. Parser de replays comprobado.")
print(f"IA de tickets {'activa' if TicketAiControl(settings).enabled else 'desactivada'}.")
print("Comprobación de Komodo completada sin conectar a Discord.")
