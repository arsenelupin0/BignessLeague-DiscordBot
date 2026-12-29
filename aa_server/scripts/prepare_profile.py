"""Crea un archivo privado mínimo sin sobrescribir perfiles existentes."""

import argparse
import os
import re
import sys
from pathlib import Path

TEMPLATES = Path(__file__).resolve().parents[1] / "deploy"
PROFILES = ("development", "production")
SECRETS = ("DISCORD_TOKEN", "BOT_TICKET_AI_API_KEY", "BOT_BALLCHASING_API_TOKEN")


def read_literals(source: Path) -> dict[str, str]:
    """Conserva las comillas de cada valor. Funciona en el host sin instalar dependencias."""
    values = {}
    for number, line in enumerate(source.read_text(encoding="utf-8-sig").splitlines(), 1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        field = re.fullmatch(r"\s*(?:export\s+)?([A-Z_][A-Z_0-9]*)\s*=(.*)", line)
        if not field or field[1] in values:
            raise ValueError(f"Revisa la línea {number} de {source.name}.")
        value = re.fullmatch(r"""\s*("[^"]*"|'[^']*'|[^'"\r\n]*?)(?:\s+#.*)?\s*""", field[2])
        if not value or "${" in value[1]:
            raise ValueError(f"Revisa el formato de la línea {number} de {source.name}.")
        values[field[1]] = value[1]
    return values


def private_lines(profile: str, source: Path | None) -> list[str]:
    base = read_literals(TEMPLATES / f"{profile}.env.example")
    if base.get("BOT_ENV") != profile or any(base.get(key) != "" for key in SECRETS):
        raise ValueError("Comprueba el entorno y los campos de credenciales de la plantilla.")
    if source is None:
        return ["DISCORD_TOKEN=", "BLBOT_APPLICATION_ID="]

    previous = read_literals(source)
    if previous.pop("BOT_ENV", "").strip("\"'") != profile:
        raise ValueError("El archivo anterior debe indicar el mismo BOT_ENV que el destino.")
    if previous.keys() - base.keys():
        raise ValueError("Hay ajustes desconocidos en el archivo anterior. Revísalos antes de migrar.")
    # Las diferencias, incluidos valores vacíos intencionales, son las únicas excepciones a la base.
    lines = [f"{key}={previous[key]}" for key in base if key in previous and previous[key] != base[key]]
    if not previous.get("DISCORD_TOKEN"):
        lines.insert(0, "DISCORD_TOKEN=")
    if profile == "production" and not previous.get("BLBOT_APPLICATION_ID"):
        lines.append("BLBOT_APPLICATION_ID=")
    return lines


def prepare(profile: str, directory: Path, source: Path | None = None) -> Path:
    if profile not in PROFILES:
        raise ValueError("Entorno desconocido.")
    lines = private_lines(profile, source)
    if directory.is_symlink():
        raise ValueError("El directorio de destino no debe ser un enlace simbólico.")
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    target = directory / f"{profile}.env"
    # O_EXCL impide seguir enlaces y conserva incluso un fichero que acabe de crear otro proceso.
    fd = os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as output:
        output.write("\n".join(lines) + "\n")
    return target


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile", choices=PROFILES)
    parser.add_argument("--from-env", type=Path, help="Archivo privado anterior con BOT_ENV explícito.")
    parser.add_argument("--directory", type=Path, default=TEMPLATES, help="Directorio aa_server/deploy de destino.")
    args = parser.parse_args()
    try:
        path = prepare(args.profile, args.directory, args.from_env)
    except FileExistsError:
        sys.exit("El archivo ya existe. Se ha conservado sin cambios.")
    except (OSError, ValueError) as error:
        sys.exit(f"No se pudo preparar el perfil. {error}")
    print(f"Perfil creado en {path}. Comprueba sus valores antes de iniciar el bot.")


if __name__ == "__main__":
    main()
