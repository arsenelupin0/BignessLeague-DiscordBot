"""Build the support bundle locally. Never include a checkout, .env, private state or API credentials."""

from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

SOURCE = Path(__file__).resolve().parent
BUNDLE = SOURCE.parents[1] / "build" / "blbot-komodo.zip"
FILES = (
    "README.md", "stack.toml", "install-host.sh", "install-bridge.sh", "notify_production.py", "prepare_release.py",
    "compose.release.yaml", "compose.production.yaml", "compose.development.yaml",
)


def package(target=BUNDLE):
    target.parent.mkdir(parents=True, exist_ok=True)
    source = (SOURCE / "release.js").read_text(encoding="utf-8")
    selector = 'const branch = "develop";'
    if source.count(selector) != 1:
        raise ValueError("Check the Komodo release branch selector.")
    with ZipFile(target, "w", compression=ZIP_DEFLATED) as archive:
        for name in FILES:
            archive.writestr(name, (SOURCE / name).read_text(encoding="utf-8"))
        for name in ("deploy/development.env.example", "deploy/production.env.example", "deploy/example.env",
                     "scripts/prepare_profile.py"):
            archive.writestr(name, (SOURCE.parent / name).read_text(encoding="utf-8"))
        for branch in ("master", "develop"):
            archive.writestr(f"release-{branch}.js", source.replace(selector, f'const branch = "{branch}";'))


if __name__ == "__main__":
    package()
    print(BUNDLE)
