#!/usr/bin/python3 -I
"""Select a verified GitLab revision and materialize its Docker context as bl-user."""

import argparse
import errno
import json
import os
import re
import subprocess
import sys
import tarfile
import tempfile
import time
from pathlib import Path
from typing import IO
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import unicodedata

PROJECT = 3
GITLAB = "https://gitlab.peakswinds.com"
ORIGIN = f"{GITLAB}/bigness-league/global-bot-develop/discord/blbot.git"
ROOT = Path("/home/bl-user/Bigness League/Discord Bot")
INSTALLED_DEPLOY = Path("/usr/local/libexec/blbot/deploy")
PRODUCTION_REVISION = Path("/etc/blbot/stacks/production/revision.env")
TEMPLATES = ("production.env.example", "development.env.example")
CONTEXT = ("pyproject.toml", "uv.lock", "src", "aa_resources", "aa_server/komodo/Dockerfile.git",
           "aa_server/komodo/Dockerfile.git.dockerignore", *(f"aa_server/deploy/{name}" for name in TEMPLATES))
BRANCHES = ("master", "develop")
GOOGLE_ACCOUNT = "aa_server/deploy/credentials/service-account.json"
WORKBOOK = "BOT_GOOGLE_SHEETS_SPREADSHEET_ID"
SANCTIONS = "BOT_GOOGLE_SHEETS_SANCTIONS_SHEET_NAME"
WORKSHEETS = (
    "BOT_GOOGLE_SHEETS_TEAM_SHEET_NAME",
    "BOT_GOOGLE_SHEETS_MATCH_REPLAYS_SHEET_NAME",
    "BOT_GOOGLE_SHEETS_MATCH_STANDINGS_SHEET_NAME",
)
SECRETS = ("DISCORD_TOKEN", "BOT_TICKET_AI_API_KEY", "BOT_BALLCHASING_API_TOKEN")
PROFILE_KEYS = {
    "BOT_ENV", *SECRETS, "BLBOT_APPLICATION_ID", "BLBOT_HEALTH_FILE",
    "BOT_GOOGLE_SERVICE_ACCOUNT_FILE", WORKBOOK, SANCTIONS, *WORKSHEETS,
    "BOT_BALLCHASING_GROUP_ID", "BOT_BALLCHASING_UPLOAD_VISIBILITY",
}


def commit(value):
    if not isinstance(value, str) or not re.fullmatch(r"[a-f0-9]{40}", value):
        raise ValueError("Invalid commit SHA.")
    return value


def positive_id(value):
    if not re.fullmatch(r"[1-9][0-9]{0,17}", str(value)):
        raise ValueError("Invalid pipeline ID.")
    return int(value)


def gitlab(endpoint, **filters):
    query = "?" + urlencode(filters) if filters else ""
    request = Request(f"{GITLAB}/api/v4/projects/{PROJECT}/{endpoint}{query}",
                      headers={"Accept": "application/json", "Cache-Control": "no-cache",
                               "User-Agent": "BLbot-Komodo/1.0"})
    with urlopen(request, timeout=8) as response:
        if response.url != request.full_url:
            raise ValueError("Unexpected GitLab redirect.")
        return json.load(response)


def head(branch):
    if branch not in BRANCHES:
        raise ValueError("Unknown branch.")
    data = gitlab(f"repository/branches/{branch}")
    if data["name"] != branch or data["protected"] is not True:
        raise ValueError("Release requires a protected branch.")
    return commit(data["commit"]["id"])


def verified(branch: str, sha: str, number: int) -> bool | None:
    pipeline = gitlab(f"pipelines/{number}")
    sources = {"push"} if branch == "master" else {"push", "web"}
    if (pipeline["id"] != number or pipeline["project_id"] != PROJECT or pipeline["tag"] is not False
            or pipeline["source"] not in sources or pipeline["ref"] != branch or pipeline["sha"] != sha):
        return False
    if pipeline["status"] in {"running", "pending"}:
        return None  # The SSH notification job can still be finishing.
    if pipeline["status"] != "success":
        return False
    required = {"verify_blbot"}
    if branch == "master":
        required.add("request_production_deploy")
    jobs = gitlab(f"pipelines/{number}/jobs", per_page=100)
    for job in jobs:
        if (job["status"] == "success" and job["commit"]["id"] == sha
                and job["pipeline"]["id"] == number and job["pipeline"]["project_id"] == PROJECT):
            required.discard(job["name"])
    return not required


def candidate(branch, expected=None, pipeline=None, *, wait=False):
    """Automatic releases must match the specific push. Manual runs never select older commits."""
    deadline = time.monotonic() + 75
    sha = head(branch)
    if expected is not None and sha != commit(expected):
        return None
    if pipeline is None:
        pipelines = gitlab("pipelines", ref=branch, sha=sha, status="success", per_page=20)
        for item in pipelines:
            if verified(branch, sha, positive_id(item["id"])):
                return sha if head(branch) == sha else None
        return None
    if not expected or branch != "master":
        raise ValueError("Only master accepts deployment notifications.")
    while True:
        result = verified(branch, sha, positive_id(pipeline))
        if result is not None:
            return sha if result and head(branch) == sha else None
        if not wait:
            return None
        if time.monotonic() >= deadline:
            raise TimeoutError("The notifying pipeline is still running.")
        time.sleep(3)
        if head(branch) != sha:
            return None


def git(*args: str, output: int | IO[bytes] = subprocess.PIPE):
    env = {"HOME": str(ROOT.parent.parent), "PATH": "/usr/bin:/bin", "GIT_TERMINAL_PROMPT": "0",
           "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1", "LC_ALL": "C"}
    return subprocess.run(["git", "-c", "core.hooksPath=/dev/null", *args], cwd=ROOT, env=env, stdout=output,
                          timeout=90, check=True).stdout


def unpack(archive, dest):
    with tarfile.open(fileobj=archive, mode="r:") as bundle:
        for member in bundle:
            if not (member.isfile() or member.isdir()):
                raise ValueError("Links and special files are not allowed in a release.")
            bundle.extract(member, dest, filter="data")
    validate_context(dest)


def validate_context(dest: Path) -> None:
    for item in CONTEXT:
        path = dest / item
        if path.is_symlink() or not (path.is_dir() if item in {"src", "aa_resources"} else path.is_file()):
            raise ValueError(f"Incomplete release context: {item}")
    deploy = dest / "aa_server/deploy"
    if ((dest / "aa_server").is_symlink() or deploy.is_symlink()
            or {item.name for item in deploy.iterdir()} != set(TEMPLATES)
            or (dest / "aa_resources/google/service-account.json").exists()):
        raise ValueError("Private files and credentials must not be in the build context.")
    for name in TEMPLATES:
        # Both templates travel in the archive, including the one not selected for this run.
        read_base(deploy / name, name.removesuffix(".env.example"))


def ready(target, sha):
    if not target.exists() and not target.is_symlink():
        return False
    marker = target / ".revision"
    if (target.is_symlink() or not target.is_dir() or marker.is_symlink() or not marker.is_file()
            or marker.read_text(encoding="ascii") != sha + "\n"):
        raise ValueError("Invalid existing release directory or revision.")
    validate_context(target)
    return True


def read_fields(path):
    """Parse literal deployment fields with the host's standard library. Never source or export them."""
    values = {}
    seen = set()
    with path.open(encoding="utf-8-sig") as stream:
        for number, line in enumerate(stream, start=1):
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            match = re.match(r"^\s*(?:export\s+)?('?)([A-Za-z_]\w*)\1\s*=", line)
            if not match:
                raise ValueError(f"Check line {number} in {path}.")
            name = match[2]
            if name in seen or name == "BLBOT_HEALTH_FILE":
                raise ValueError(f"Check {name} in {path}.")
            seen.add(name)
            if name not in PROFILE_KEYS:
                continue
            literal = re.fullmatch(r'''(?:"([^"]*)"|'([^']*)'|((?!["']).*?))(?:\s+#.*)?''', line[match.end():].strip())
            if not literal:
                raise ValueError(f"Check {name} in {path}.")
            value = next(group for group in literal.groups() if group is not None).strip()
            if "${" in value or "\\" in value:
                raise ValueError(f"Use a literal value for {name} in {path}.")
            values[name] = value
    return values


def read_base(path, profile):
    base = read_fields(path)
    if base.setdefault("BOT_ENV", profile) != profile:
        raise ValueError(f"Check BOT_ENV in {path}.")
    for name in SECRETS:
        if base.get(name):
            raise ValueError(f"{name} must be empty in {path}.")
    return base


def profile_values(profile, context=None):
    """A candidate always uses its own archived defaults. A standalone check can use the installed copy."""
    deploy = ROOT / "aa_server/deploy"
    template = f"{profile}.env.example"
    if context is not None:
        base = context / "aa_server/deploy" / template
    elif (deploy / template).exists():
        base = deploy / template
    else:
        base = INSTALLED_DEPLOY / template
    values = read_base(base, profile) | read_fields(deploy / f"{profile}.env")
    if values.get("BOT_ENV") != profile:
        raise ValueError(f"Check BOT_ENV for {profile}.")
    if not re.fullmatch(r"[A-Za-z0-9._-]+", values.get("DISCORD_TOKEN", "")):
        raise ValueError(f"Check DISCORD_TOKEN for {profile}.")
    if not re.fullmatch(r"[1-9][0-9]*", values.get("BLBOT_APPLICATION_ID", "")):
        raise ValueError(f"Check BLBOT_APPLICATION_ID for {profile}.")
    if values.get("BOT_GOOGLE_SERVICE_ACCOUNT_FILE") != GOOGLE_ACCOUNT:
        raise ValueError(f"Check BOT_GOOGLE_SERVICE_ACCOUNT_FILE for {profile}.")
    if not re.fullmatch(r"[A-Za-z0-9_-]+", values.get(WORKBOOK, "")):
        raise ValueError(f"Check {WORKBOOK} for {profile}.")
    if not values.get(SANCTIONS):
        raise ValueError(f"Check {SANCTIONS} for {profile}.")
    for key in WORKSHEETS:
        names = [unicodedata.normalize("NFC", item.strip()).casefold() for item in values.get(key, "").split(",")]
        if not all(names):
            raise ValueError(f"Check {key} for {profile}.")
        values[key] = set(names)
    return values


def check_development(development, production):
    if any(development[key] == production[key] for key in ("DISCORD_TOKEN", "BLBOT_APPLICATION_ID")):
        raise ValueError("Development requires a separate Discord application and token.")
    if development[WORKBOOK] == production[WORKBOOK]:
        official = set().union(*(production[key] for key in WORKSHEETS))
        if any(development[key] & official for key in WORKSHEETS):
            raise ValueError("Development and production must use separate Google Sheets tabs.")
    if development.get("BOT_BALLCHASING_API_TOKEN"):
        group = development.get("BOT_BALLCHASING_GROUP_ID")
        if (not group or group == production.get("BOT_BALLCHASING_GROUP_ID")
                or development.get("BOT_BALLCHASING_UPLOAD_VISIBILITY") != "private"):
            raise ValueError("Development requires a separate Ballchasing group and private uploads.")


def production_context():
    """Use Komodo's configured production revision, never the incoming development SHA or a remote HEAD."""
    try:
        revision = PRODUCTION_REVISION.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        return None  # First deployment, before Komodo has written revision.env.
    lines = [line.strip() for line in revision.splitlines() if line.strip() and not line.lstrip().startswith("#")]
    if not lines:
        return None
    if len(lines) != 1 or not lines[0].startswith("BLBOT_REVISION="):
        raise ValueError("Check the Komodo production revision.")
    sha = commit(lines[0].removeprefix("BLBOT_REVISION="))
    target = ROOT / "aa_server/releases" / sha
    if not ready(target, sha):
        raise ValueError("The configured production release is missing.")
    return target


def check_profile(branch: str, context: Path | None = None) -> None:
    if branch not in BRANCHES:
        raise ValueError("Unknown branch.")
    profile = "production" if branch == "master" else "development"
    values = profile_values(profile, context)
    if branch == "develop":
        check_development(values, profile_values("production", production_context()))
    google = ROOT / GOOGLE_ACCOUNT
    if not google.is_file() or not os.access(google, os.R_OK) or google.stat().st_size == 0:
        raise ValueError(f"Check the Google service account for {profile}.")
    data = ROOT / "aa_var" / profile
    if data.is_symlink() or not data.is_dir() or not os.access(data, os.R_OK | os.W_OK | os.X_OK):
        raise ValueError(f"Check the persistent directory for {profile}.")


def prepare(branch, sha):
    """Never switch the server checkout, reset its files, or include local secrets in the build."""
    if branch not in BRANCHES or git("remote", "get-url", "origin").decode().strip() != ORIGIN:
        raise ValueError("Check the bot checkout and its GitLab HTTPS origin.")
    commit(sha)
    ref = f"refs/remotes/origin/{branch}"
    git("fetch", "--quiet", "--no-write-fetch-head", "--no-tags", "--no-recurse-submodules",
        "origin", f"refs/heads/{branch}:{ref}")
    if git("rev-parse", "--verify", ref).decode().strip() != sha:
        raise ValueError("Branch moved during fetch.")
    releases = ROOT / "aa_server/releases"
    releases.mkdir(parents=True, exist_ok=True, mode=0o700)
    target = releases / sha
    if ready(target, sha):
        check_profile(branch, target)
        return
    with tempfile.TemporaryDirectory(dir=releases) as work, tempfile.TemporaryFile(dir=releases) as archive:
        git("archive", "--format=tar", sha, "--", *CONTEXT, output=archive)
        archive.seek(0)
        dest = Path(work) / "context"
        dest.mkdir(mode=0o700)
        unpack(archive, dest)
        check_profile(branch, dest)
        (dest / ".revision").write_text(sha + "\n", encoding="ascii")
        try:
            dest.rename(target)
        except OSError as rename_error:
            # master and develop can publish the same revision concurrently.
            if rename_error.errno not in {errno.EEXIST, errno.ENOTEMPTY} or not ready(target, sha):
                raise
            check_profile(branch, target)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("verb", choices=["check", "candidate", "wait", "prepare"])
    parser.add_argument("branch", choices=BRANCHES)
    parser.add_argument("sha", nargs="?", type=commit)
    parser.add_argument("pipeline", nargs="?", type=positive_id)
    args = parser.parse_args()
    if (os.getuid(), os.getgid()) != (1005, 1005) or ROOT.resolve() != ROOT or ROOT.stat().st_uid != 1005:
        raise ValueError("Expected bl-user and its bot checkout.")
    os.umask(0o077)
    if args.verb == "check":
        check_profile(args.branch)
        print(f"BLbot profile ready: {args.branch}")
        return
    if args.verb == "wait" and (not args.pipeline or not args.sha or args.branch != "master"):
        parser.error("Expected a master notification with a pipeline and a SHA.")
    if args.verb == "prepare" and not args.sha:
        parser.error("Expected a verified SHA.")
    sha = candidate(args.branch, args.sha, args.pipeline, wait=args.verb == "wait")
    if args.verb == "prepare" and sha:
        prepare(args.branch, sha)
    print(f"BLBOT_CANDIDATE={sha or 'none'}", flush=True)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, OSError, subprocess.SubprocessError, tarfile.TarError) as error:
        sys.exit(f"BLbot release failed: {error}")
