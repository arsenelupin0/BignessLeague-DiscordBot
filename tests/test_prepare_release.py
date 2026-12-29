import errno
import io
import shutil
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from aa_server.komodo import prepare_release as release

SHA = "a" * 40
OTHER = "b" * 40
DEPLOY = Path(__file__).resolve().parents[1] / "aa_server/deploy"


def pipeline(**changes):
    return {"id": 5, "project_id": 3, "ref": "master", "source": "push", "tag": False, "sha": SHA,
            "status": "success", **changes}


def jobs():
    return [{"name": name, "commit": {"id": SHA}, "status": "success", "pipeline": pipeline()}
            for name in ("verify_blbot", "request_production_deploy")]


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        requests = patch.object(release, "gitlab")
        self.request = requests.start()
        self.addCleanup(requests.stop)
        self.head = {"name": "master", "protected": True, "commit": {"id": SHA}}
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(release, "ROOT", self.root))
        self.enterContext(patch.object(release, "PRODUCTION_REVISION", self.root / "revision.env"))
        self.enterContext(patch.object(release, "INSTALLED_DEPLOY", self.root / "installed/deploy"))
        self.templates = {name: (DEPLOY / name).read_bytes() for name in release.TEMPLATES}

    def create_profiles(self, root):
        account = root / release.GOOGLE_ACCOUNT
        account.parent.mkdir(parents=True)
        account.write_text("{}", encoding="ascii")
        for profile, app in (("production", 123), ("development", 456)):
            (root / "aa_var" / profile).mkdir(parents=True)
            private = root / "aa_server/deploy" / f"{profile}.env"
            private.write_text(f"DISCORD_TOKEN=fake.{app}\nBLBOT_APPLICATION_ID={app}\n", encoding="ascii")
            template = private.with_suffix(".env.example")
            template.write_bytes(self.templates[template.name])

    def test_exact_push_and_required_jobs(self):
        self.request.side_effect = [self.head, pipeline(), jobs(), self.head]
        self.assertEqual(release.candidate("master", SHA, 5), SHA)

    def test_rejects_mismatched_event_and_unsuccessful_pipeline(self):
        for changed in ({"tag": True}, {"sha": OTHER}, {"project_id": 1}, {"id": 6}, {"source": "web"},
                        {"ref": "develop"}, {"status": "failed"}, {"status": "canceled"}):
            with self.subTest(changed=changed):
                self.request.side_effect = [self.head, pipeline(**changed)]
                self.assertIsNone(release.candidate("master", SHA, 5))

    def test_missing_failed_or_wrong_job(self):
        for key, value in [("commit", {"id": OTHER}), ("pipeline", pipeline(id=8)), ("status", "skipped"),
                           ("name", "unrelated_job")]:
            entries = jobs()
            entries[0][key] = value
            self.request.side_effect = [self.head, pipeline(), entries]
            self.assertIsNone(release.candidate("master", SHA, 5))
        self.request.side_effect = [self.head, pipeline(), jobs()[:1]]
        self.assertIsNone(release.candidate("master", SHA, 5))

    def test_develop_manual_pipeline_needs_no_deploy_job(self):
        branch = {**self.head, "name": "develop"}
        manual = pipeline(ref="develop", source="web")
        self.request.side_effect = [branch, [manual], manual, jobs()[:1], branch]
        self.assertEqual(release.candidate("develop"), SHA)
        self.request.side_effect = [branch]
        with self.assertRaises(ValueError):
            release.candidate("develop", SHA, 5)

    def test_only_protected_current_head(self):
        self.request.side_effect = [{**self.head, "protected": False}]
        with self.assertRaises(ValueError):
            release.candidate("master", SHA, 5)
        self.request.side_effect = [self.head, pipeline(), jobs(), {**self.head, "commit": {"id": OTHER}}]
        self.assertIsNone(release.candidate("master", SHA, 5))
        self.request.side_effect = [self.head]
        self.assertIsNone(release.candidate("master", OTHER, 5))

    @patch.object(release.time, "sleep")
    def test_wait_for_notifying_job(self, sleep):
        self.request.side_effect = [self.head, pipeline(status="running"), self.head, pipeline(), jobs(), self.head]
        self.assertEqual(release.candidate("master", SHA, 5, wait=True), SHA)
        sleep.assert_called_once()

    def test_input_validation(self):
        for value in ("0", "-1", "2\n", "a", "1" * 19):
            with self.assertRaises(ValueError):
                release.positive_id(value)
        for value in ("a" * 7, "0" * 41, "z" * 40, "../", SHA + " "):
            with self.assertRaises(ValueError):
                release.commit(value)

    def archive(self, output, link=False):
        with tarfile.open(fileobj=output, mode="w") as archive:
            for path in release.CONTEXT:
                member = tarfile.TarInfo(path if "." in path else path + "/file")
                data = self.templates.get(Path(path).name, b"")
                member.size = len(data)
                archive.addfile(member, io.BytesIO(data))
            if link:
                member = tarfile.TarInfo("src/link")
                member.type = b"2"  # POSIX symbolic link (tarfile.SYMTYPE).
                member.linkname = "/etc"
                archive.addfile(member)

    def fake_git(self, *args, output=None):
        if args[0] == "archive":
            self.archive(output)
            return None
        return {"remote": release.ORIGIN.encode(), "rev-parse": SHA.encode(), "fetch": None}[args[0]]

    def test_export_includes_only_templates_and_does_not_change_the_private_checkout(self):
        self.create_profiles(self.root)
        private = self.root / "aa_server/deploy/production.env"
        original = private.read_bytes()
        with patch.object(release, "git", side_effect=self.fake_git) as git:
            release.prepare("master", SHA)
            release.prepare("develop", SHA)
            with self.assertRaises(ValueError):
                release.prepare("master", OTHER)
        self.assertEqual(sum(call.args[0] == "archive" for call in git.call_args_list), 1)
        target = self.root / "aa_server/releases" / SHA
        self.assertEqual({p.name for p in (target / "aa_server/deploy").iterdir()},
                         {"production.env.example", "development.env.example"})
        self.assertFalse(any(name in release.CONTEXT for name in ("aa_server", "aa_server/deploy")))
        self.assertEqual((target / ".revision").read_text().strip(), SHA)
        self.assertEqual(private.read_bytes(), original)

    def test_fresh_and_cached_preparation_use_the_archived_template_and_current_overrides(self):
        self.create_profiles(self.root)
        target = self.root / "aa_server/releases" / SHA
        template = self.root / "aa_server/deploy/production.env.example"
        private = self.root / "aa_server/deploy/production.env"
        name = template.name
        valid = self.templates[name]
        self.templates[name] = valid.replace(b"BOT_GOOGLE_SHEETS_TEAM_SHEET_NAME=", b"OLD_NAME=")
        with patch.object(release, "git", side_effect=self.fake_git):
            with self.assertRaisesRegex(ValueError, "TEAM_SHEET_NAME"):
                release.prepare("master", SHA)
            self.assertFalse(target.exists())
            self.templates[name] = valid
            template.write_text("BOT_ENV=wrong\n", encoding="ascii")
            release.prepare("master", SHA)
            release.prepare("master", SHA)
            private.write_text(private.read_text() + "BOT_GOOGLE_SHEETS_TEAM_SHEET_NAME=\n", encoding="ascii")
            with self.assertRaisesRegex(ValueError, "TEAM_SHEET_NAME"):
                release.prepare("master", SHA)

    def test_development_compares_its_own_template_with_the_configured_production_sha(self):
        self.create_profiles(self.root)
        target = self.root / "aa_server/releases" / OTHER
        target.mkdir(parents=True)
        shared = b"BOT_GOOGLE_SHEETS_TEAM_SHEET_NAME=Overlap"
        for name in release.TEMPLATES:
            self.templates[name] = b"\n".join(shared if line.startswith(b"BOT_GOOGLE_SHEETS_TEAM_SHEET_NAME=")
                                              else line for line in self.templates[name].splitlines())
        with io.BytesIO() as data:
            self.archive(data)
            data.seek(0)
            release.unpack(data, target)
        (target / ".revision").write_text(OTHER + "\n", encoding="ascii")
        release.PRODUCTION_REVISION.write_text(f"BLBOT_REVISION={OTHER}\n", encoding="ascii")
        self.templates["production.env.example"] = (DEPLOY / "production.env.example").read_bytes()
        with patch.object(release, "git", side_effect=self.fake_git):
            with self.assertRaisesRegex(ValueError, "separate Google Sheets tabs"):
                release.prepare("develop", SHA)
            release.PRODUCTION_REVISION.unlink()
            release.prepare("develop", SHA)
            release.PRODUCTION_REVISION.write_text(f"BLBOT_REVISION={OTHER}\n", encoding="ascii")
            with self.assertRaisesRegex(ValueError, "separate Google Sheets tabs"):
                release.prepare("develop", SHA)

    def test_production_build_rejects_secret_in_inactive_template(self):
        self.create_profiles(self.root)
        name = "development.env.example"
        self.templates[name] = self.templates[name].replace(b"DISCORD_TOKEN=", b"DISCORD_TOKEN=private")
        with patch.object(release, "git", side_effect=self.fake_git), \
                self.assertRaisesRegex(ValueError, "DISCORD_TOKEN"):
            release.prepare("master", SHA)

    def test_concurrent_export_only_reuses_a_complete_matching_revision(self):
        for error, revision, complete, expected in (
                (errno.EEXIST, SHA, True, None),
                (errno.ENOTEMPTY, SHA, True, None),
                (errno.ENOTEMPTY, OTHER, True, ValueError),
                (errno.EEXIST, SHA, False, ValueError),
                (errno.EACCES, SHA, True, PermissionError),
        ):
            with self.subTest(error=error, revision=revision, complete=complete), tempfile.TemporaryDirectory() as work:
                root = Path(work)
                self.create_profiles(root)

                def concurrent_publish(source, target):
                    shutil.copytree(source, target)
                    (target / ".revision").write_text(revision + "\n", encoding="ascii")
                    if not complete:
                        (target / "uv.lock").unlink()
                    raise OSError(error, "Simulated rename failure")

                with patch.object(release, "ROOT", root), patch.object(release, "git", side_effect=self.fake_git), \
                        patch.object(Path, "rename", concurrent_publish):
                    if expected:
                        with self.assertRaises(expected):
                            release.prepare("develop", SHA)
                    else:
                        release.prepare("develop", SHA)
                releases = root / "aa_server/releases"
                self.assertEqual(list(releases.iterdir()), [releases / SHA])
                self.assertEqual((releases / SHA / ".revision").read_text(), revision + "\n")

    def test_rejects_symlink_from_archive(self):
        with tempfile.TemporaryDirectory() as work, io.BytesIO() as data:
            self.archive(data, link=True)
            data.seek(0)
            with self.assertRaises(ValueError):
                release.unpack(data, Path(work))

    def test_refuses_private_files_in_an_existing_context(self):
        for secret in (release.GOOGLE_ACCOUNT, "aa_server/deploy/development.env", "aa_server/deploy/example.env",
                       "aa_resources/google/service-account.json"):
            with self.subTest(secret=secret), tempfile.TemporaryDirectory() as work, io.BytesIO() as data:
                context = Path(work)
                self.archive(data)
                data.seek(0)
                release.unpack(data, context)
                path = context / secret
                path.parent.mkdir(parents=True, exist_ok=True)
                path.touch()
                with self.assertRaisesRegex(ValueError, "credentials"):
                    release.validate_context(context)
