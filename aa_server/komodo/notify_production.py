#!/usr/bin/python3 -I
"""Comando SSH forzado que avisa exclusivamente a la Action de producción."""

import json
import os
import re
import stat
import sys
from contextlib import closing
from http import HTTPStatus
from http.client import HTTPConnection, HTTPException
from pathlib import Path

ACTION_FILE = Path("/etc/blbot/action-id")
TOKEN_FILE = Path("/etc/blbot/webhook-token")
COMMAND = re.compile(r"deploy ([1-9][0-9]{0,17}) ([0-9a-f]{40})")


def deploy_group_id() -> int:
    import grp  # El comando se instala en Debian.

    return grp.getgrnam("blbot-deploy").gr_gid


def open_config(path: str, flags: int) -> int:
    return os.open(path, flags | os.O_NOFOLLOW | os.O_NONBLOCK)


def read_setting(path: Path, pattern: bytes, limit: int, *, secret: bool = False) -> str:
    with open(path, "rb", opener=open_config) as stream:
        metadata = os.fstat(stream.fileno())
        mode = stat.S_IMODE(metadata.st_mode)
        if not stat.S_ISREG(metadata.st_mode) or metadata.st_uid != 0 or mode & 0o022:
            raise ValueError("Configuración de Komodo no protegida.")
        if secret and (mode != 0o640 or metadata.st_gid != deploy_group_id()):
            raise ValueError("Permisos del token incorrectos.")
        value = stream.read(limit + 2).removesuffix(b"\n")
    if not re.fullmatch(pattern, value):
        raise ValueError("Configuración de Komodo no válida.")
    return value.decode("ascii")


def main() -> int:
    command = COMMAND.fullmatch(os.environ.get("SSH_ORIGINAL_COMMAND", ""))
    if command is None:
        print("Solicitud de despliegue no válida.", file=sys.stderr)
        return 2
    pipeline_id, sha = command.groups()

    try:
        action = read_setting(ACTION_FILE, rb"[a-f0-9]{24}", 24)
        token = read_setting(TOKEN_FILE, rb"[!-~]{1,4096}", 4096, secret=True)
    except (OSError, KeyError, ValueError):
        print("No se pudo cargar la configuración de Komodo.", file=sys.stderr)
        return 1

    payload = json.dumps({
        "ref": "refs/heads/master",
        "kind": "ci_deploy",
        "project_id": "3",
        "pipeline_id": pipeline_id,
        "sha": sha,
    }).encode("utf-8")
    try:
        with closing(HTTPConnection("127.0.0.1", 9120, timeout=5)) as connection:
            connection.request("POST", f"/listener/gitlab/action/{action}/master", body=payload, headers={
                "Content-Type": "application/json",
                "X-Gitlab-Token": token,
            })
            status = connection.getresponse().status
    except (OSError, HTTPException):
        print("No se pudo avisar a Komodo en el servidor.", file=sys.stderr)
        return 1

    if status != HTTPStatus.OK:
        print(f"Komodo rechazó el aviso de producción (HTTP {status}).", file=sys.stderr)
        return 1

    print("Komodo aceptó la solicitud de despliegue de producción.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
