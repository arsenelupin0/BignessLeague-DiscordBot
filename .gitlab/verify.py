"""Use the same locked Python environment for local runner jobs on WIN01 and pkserver."""

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

UV_VERSION = "0.13.17"
RUNNERS = {"windows": ("3", "win32"), "linux": ("1", "linux")}


def executable(environment: Path, name: str) -> Path:
    if sys.platform == "win32":
        return environment / "Scripts" / f"{name}.exe"
    return environment / "bin" / name


def resolve_uv(tools: Path) -> Path:
    installed = shutil.which("uv")
    if installed:
        version = subprocess.run([installed, "--version"], check=True, timeout=10,
                                 capture_output=True, text=True).stdout.split()
        if version[:2] == ["uv", UV_VERSION]:
            return Path(installed)

    # The Windows service runs under its own account. Never change its global Python installation.
    subprocess.run([sys.executable, "-I", "-m", "venv", tools], check=True, timeout=60)
    subprocess.run([
        executable(tools, "python"), "-I", "-m", "pip", "--isolated", "--disable-pip-version-check",
        "install", "--no-deps", "--only-binary=:all:", "--timeout", "20", "--retries", "2", f"uv=={UV_VERSION}",
    ], check=True, timeout=120)
    return executable(tools, "uv")


def verify(target: str) -> None:
    if RUNNERS.get(target) != (os.environ.get("CI_RUNNER_ID"), sys.platform):
        raise RuntimeError("Unexpected runner or OS for BLbot verification.")
    if target == "linux" and os.geteuid() == 0:
        raise RuntimeError("Do not run the test suites as root.")
    if sys.version_info[:2] != (3, 14):
        raise RuntimeError("The runner service needs Python 3.14 on PATH.")
    node = shutil.which("node")
    if not node:
        raise RuntimeError("The runner service needs Node.js on PATH for Komodo tests.")

    print(f"BLbot verification on {target}, Python {sys.version.split()[0]}, uv {UV_VERSION}", flush=True)
    with tempfile.TemporaryDirectory(prefix="blbot-ci-") as directory:
        uv = resolve_uv(Path(directory) / "tools")
        environment = Path(directory) / "tests"
        # A Windows service can inherit credentials from the host. The test process needs none of them.
        env = {key: value for key, value in os.environ.items()
               if not key.upper().startswith(("CI_", "GITLAB_", "BLBOT_", "DISCORD_", "BOT_", "KOMODO_"))}
        env.update(UV_PROJECT_ENVIRONMENT=str(environment), UV_PYTHON_DOWNLOADS="never",
                   PYTHONUTF8="1", PYTHONPATH="src")
        subprocess.run([uv, "sync", "--locked", "--extra", "dev", "--no-install-project", "--python", "3.14"],
                       env=env, check=True, timeout=240)
        subprocess.run([executable(environment, "python"), "-m", "unittest", "discover", "-s", "tests"],
                       env=env, check=True, timeout=300)
        subprocess.run([executable(environment, "lint-imports")], env=env, check=True, timeout=60)
        tests = sorted(Path("aa_server/komodo/tests").glob("*.test.cjs"))
        if not tests:
            raise RuntimeError("Missing Komodo Action tests.")
        subprocess.run([node, "--test", *tests], env=env, check=True, timeout=60)


if __name__ == "__main__":
    try:
        verify(sys.argv[1] if len(sys.argv) == 2 else "")
    except (RuntimeError, subprocess.SubprocessError, OSError) as exc:
        sys.exit(str(exc))
