from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path

from dotenv.parser import parse_stream

_SHEET_LISTS = (
    "BOT_GOOGLE_SHEETS_TEAM_SHEET_NAME",
    "BOT_GOOGLE_SHEETS_MATCH_REPLAYS_SHEET_NAME",
    "BOT_GOOGLE_SHEETS_MATCH_STANDINGS_SHEET_NAME",
)
_SECRET_KEYS = ("DISCORD_TOKEN", "BOT_TICKET_AI_API_KEY", "BOT_BALLCHASING_API_TOKEN")


class Environment:
    """Read an isolated profile, or an explicitly supplied process environment for legacy callers."""

    def __init__(self, values: Mapping[str, str], project_root: Path, *, deployed: bool = False):
        self._values = values
        self._root = project_root
        self._deployed = deployed

    def optional_text(self, name: str) -> str | None:
        value = self._values.get(name)
        if self._deployed and value is None:
            raise ValueError(f"Falta {name} en la configuración del entorno.")
        return (value or "").strip() or None

    def text(self, name: str, default: str) -> str:
        value = self.optional_text(name)
        if self._deployed and not value:
            raise ValueError(f"{name} no puede estar vacío en la configuración del entorno.")
        return value or default

    def boolean(self, name: str, default: bool) -> bool:
        raw = self.optional_text(name)
        if raw is None and not self._deployed:
            return default
        normalized = (raw or "").lower()
        if normalized in {"1", "true", "yes", "on"}:
            return True
        if normalized in {"0", "false", "no", "off"}:
            return False
        raise ValueError(f"{name} debe ser un booleano válido.")

    def optional_int(self, name: str) -> int | None:
        raw = self.optional_text(name)
        if raw is None:
            return None
        try:
            return int(raw)
        except ValueError:
            raise ValueError(f"{name} debe ser un entero válido.") from None

    def integer(self, name: str, default: int) -> int:
        value = self.optional_int(name)
        if value is None:
            if self._deployed:
                raise ValueError(f"{name} debe ser un entero válido.")
            return default
        return value

    def number(self, name: str, default: float) -> float:
        raw = self.optional_text(name)
        if raw is None and not self._deployed:
            return default
        try:
            return float(raw or "")
        except ValueError:
            raise ValueError(f"{name} debe ser un número válido.") from None

    def csv(self, name: str, default: tuple[str, ...], *, allow_empty: bool = False) -> tuple[str, ...]:
        raw = self.optional_text(name)
        items = tuple(item.strip() for item in (raw or "").split(",") if item.strip())
        if items or allow_empty:
            return items
        if self._deployed:
            raise ValueError(f"{name} debe contener una lista de valores separados por comas.")
        return default

    def integer_csv(self, name: str) -> tuple[int, ...]:
        items = self.csv(name, (), allow_empty=True)
        try:
            return tuple(int(item) for item in items)
        except ValueError:
            raise ValueError(f"{name} debe contener IDs enteros separados por comas.") from None

    def optional_path(self, name: str) -> Path | None:
        value = self.optional_text(name)
        return self._resolve(value) if value else None

    def path(self, name: str, default: str) -> Path:
        return self._resolve(self.text(name, default))

    def _resolve(self, value: str) -> Path:
        path = Path(value)
        if path.is_absolute():
            return path
        project_path = self._root / path
        package_path = Path(__file__).resolve().parents[1] / path
        if project_path.exists() or not package_path.exists():
            return project_path
        return package_path


def _read_profile(profile: Path, environment: str) -> dict[str, str]:
    if not profile.is_file():
        raise ValueError(f"Falta el archivo de configuración {profile}.")
    values: dict[str, str] = {}
    # Parsear línea a línea permite rechazar duplicados y omitir la interpolación del proceso.
    with profile.open(encoding="utf-8-sig") as stream:
        for entry in parse_stream(stream):
            key, value = entry.key, entry.value
            if key is None and not entry.error:
                continue
            if entry.error or key is None or value is None:
                raise ValueError(f"Asignación no válida en {profile.name}, línea {entry.original.line}.")
            if key in values:
                raise ValueError(f"{key} está repetida en {profile.name}.")
            if "${" in value:
                raise ValueError(f"Escribe un valor literal para {key} en {profile.name}.")
            values[key] = value
    if values.get("BOT_ENV", environment) != environment:
        raise ValueError(f"BOT_ENV debe coincidir con el entorno de {profile.name}.")
    if "BLBOT_HEALTH_FILE" in values:
        raise ValueError("BLBOT_HEALTH_FILE solo puede configurarse en el contenedor.")
    return values


def _validate_sheets(values: dict[str, str]) -> None:
    for key in _SHEET_LISTS:
        if any(not name.strip() for name in values.get(key, "").split(",")):
            raise ValueError(f"Revisa las pestañas de {key} para este entorno.")
    if not values.get("BOT_GOOGLE_SHEETS_SANCTIONS_SHEET_NAME", "").strip():
        raise ValueError("Indica la pestaña BOT_GOOGLE_SHEETS_SANCTIONS_SHEET_NAME.")
    if values.get("BOT_GOOGLE_SERVICE_ACCOUNT_FILE") != "aa_server/deploy/credentials/service-account.json":
        raise ValueError("BOT_GOOGLE_SERVICE_ACCOUNT_FILE debe apuntar a la cuenta común de Google.")


def load_environment(project_root: Path) -> Environment:
    """Apply private overrides to the selected base profile without changing files or process state."""
    selector = os.getenv("BOT_ENV", "").strip().lower()
    health = os.getenv("BLBOT_HEALTH_FILE", "").strip()
    if health and not selector:
        raise ValueError("El contenedor debe indicar BOT_ENV.")
    environment = selector or "development"
    if environment not in {"development", "production"}:
        raise ValueError("BOT_ENV debe ser development o production.")
    deploy = project_root / "aa_server" / "deploy"
    template = deploy / f"{environment}.env.example"
    base = _read_profile(template, environment)
    for key in _SECRET_KEYS:
        if base.get(key, "").strip():
            raise ValueError(f"{key} debe quedar vacío en {template.name}.")

    profile = deploy / f"{environment}.env"
    private = _read_profile(profile, environment)
    if not private.get("DISCORD_TOKEN", "").strip():
        raise ValueError(f"Falta DISCORD_TOKEN en {profile.name}.")
    # La presencia de la clave en el privado basta para sustituir la base, incluso si su valor está vacío.
    values = base | private
    values["BOT_ENV"] = environment
    values["BLBOT_HEALTH_FILE"] = health
    values.setdefault("BLBOT_APPLICATION_ID", "")
    _validate_sheets(values)
    config = Environment(values, project_root, deployed=True)
    if environment == "development" and values.get("BOT_BALLCHASING_API_TOKEN", "").strip():
        if config.text("BOT_BALLCHASING_UPLOAD_VISIBILITY", "") != "private":
            raise ValueError("Las pruebas de Ballchasing requieren BOT_BALLCHASING_UPLOAD_VISIBILITY=private.")
        if health or config.boolean("BOT_BALLCHASING_AUTO_GROUPS_ENABLED", False):
            if not config.optional_text("BOT_BALLCHASING_GROUP_ID"):
                raise ValueError("Configura un BOT_BALLCHASING_GROUP_ID exclusivo de pruebas.")
    return config
