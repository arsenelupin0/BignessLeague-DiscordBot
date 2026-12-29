import tempfile
import tomllib
import unittest
from pathlib import Path
from zipfile import ZipFile

from aa_server.komodo.package_komodo import package


class KomodoPackageTests(unittest.TestCase):
    def test_build_uses_the_selected_public_template_and_mounts_its_private_overrides(self):
        root = Path(__file__).resolve().parents[1] / "aa_server/komodo"
        dockerfile = (root / "Dockerfile.git").read_text(encoding="utf-8")
        self.assertIn("aa_server/deploy/${BOT_ENV}.env.example /app/aa_server/deploy/${BOT_ENV}.env.example",
                      dockerfile)
        self.assertNotIn("COPY aa_server/ ", dockerfile)
        exclusions = (root / "Dockerfile.git.dockerignore").read_text(encoding="utf-8").splitlines()
        self.assertIn("**/*.env", exclusions)
        for profile in ("production", "development"):
            compose = (root / f"compose.{profile}.yaml").read_text(encoding="utf-8")
            self.assertIn(f"args:\n        BOT_ENV: {profile}", compose)
            self.assertIn(f"target: /app/aa_server/deploy/{profile}.env\n        read_only: true", compose)
            self.assertNotIn(".env.example", compose)
            self.assertGreater(exclusions.index(f"!aa_server/deploy/{profile}.env.example"),
                               exclusions.index("**/*.env.example"))
            self.assertNotIn(f"!aa_server/deploy/{profile}.env", exclusions)

    def test_only_reviewed_scripts_and_configuration_are_packaged(self):
        with tempfile.TemporaryDirectory() as work:
            target = Path(work) / "kit.zip"
            package(target)
            with ZipFile(target) as bundle:
                self.assertEqual(set(bundle.namelist()), {
                    "README.md", "install-host.sh", "install-bridge.sh", "prepare_release.py",
                    "notify_production.py", "stack.toml", "compose.release.yaml",
                    "compose.production.yaml", "compose.development.yaml", "release-master.js",
                    "release-develop.js",
                    "deploy/development.env.example", "deploy/production.env.example", "deploy/example.env",
                    "scripts/prepare_profile.py",
                })
                for name in bundle.namelist():
                    self.assertNotIn(b"\r", bundle.read(name))
                for branch in ("master", "develop"):
                    js = bundle.read(f"release-{branch}.js").decode()
                    self.assertIn(f'const branch = "{branch}";', js)
                stacks = tomllib.loads(bundle.read("stack.toml").decode())["stack"]
                self.assertEqual(len(stacks), 2)
                for stack, profile in zip(stacks, ("production", "development"), strict=True):
                    config = stack["config"]
                    self.assertEqual(config["project_name"], stack["name"])
                    self.assertEqual(config["run_directory"], f"/etc/blbot/stacks/{profile}")
                    self.assertEqual(config["file_paths"], ["compose.release.yaml", f"compose.{profile}.yaml"])
                    self.assertTrue(config["files_on_host"])
                    self.assertTrue(config["run_build"])
                    for key in ("auto_pull", "auto_update", "poll_for_updates", "webhook_enabled",
                                "force_recreate", "destroy_before_deploy"):
                        self.assertFalse(config[key])
