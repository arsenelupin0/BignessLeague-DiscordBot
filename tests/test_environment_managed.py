from __future__ import annotations

import os
import shutil
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from bigness_league_bot.core import settings
from bigness_league_bot.core.settings import Settings


class ManagedEnvironmentTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.deploy = self.root / "aa_server/deploy"
        self.deploy.mkdir(parents=True)
        self.health = self.root / "ready"
        self.enterContext(patch.object(settings, "PROJECT_ROOT", self.root))
        self.enterContext(patch.dict(os.environ, {
            "BOT_ENV": "development", "BLBOT_HEALTH_FILE": str(self.health),
        }, clear=True))

    def profile(self, name="development", **overrides: str | None):
        template = Path(__file__).resolve().parents[1] / f"aa_server/deploy/{name}.env.example"
        shutil.copyfile(template, self.deploy / template.name)
        values = {"DISCORD_TOKEN": "fixture", "BLBOT_APPLICATION_ID": "456", **overrides}
        (self.deploy / f"{name}.env").write_text(
            "".join(f"{key}={value}\n" for key, value in values.items() if value is not None), encoding="utf-8",
        )

    def test_komodo_ticket_action_loads_selected_base_and_private_credentials(self):
        self.profile("production")
        os.environ.update(BOT_ENV="production", DISCORD_TOKEN="unrelated")
        config = Settings.from_env()
        self.assertEqual(config.token, "fixture")
        self.assertEqual(config.environment, "production")
        self.assertEqual(config.health_file, self.health)
        self.assertEqual(config.expected_application_id, 456)
        self.assertEqual(config, Settings.from_deploy())

    def test_container_requires_matching_file_and_process_selector(self):
        self.profile("production")
        with self.assertRaisesRegex(ValueError, "development.env"):
            Settings.from_deploy()
        del os.environ["BOT_ENV"]
        with self.assertRaisesRegex(ValueError, "BOT_ENV"):
            Settings.from_deploy()

    def test_profile_cannot_set_health_path(self):
        self.profile(BLBOT_HEALTH_FILE="/tmp/wrong")
        with self.assertRaisesRegex(ValueError, "BLBOT_HEALTH_FILE"):
            Settings.from_deploy()

    def test_credentials_cannot_be_inherited_and_application_id_must_be_positive(self):
        for key in ("BLBOT_APPLICATION_ID", "DISCORD_TOKEN"):
            values = (None, "", "0", "-1", "abc") if key == "BLBOT_APPLICATION_ID" else (None, "")
            for value in values:
                with self.subTest(key=key, value=value), patch.dict(os.environ, {key: "999"}):
                    self.profile(**{key: value})
                    with self.assertRaisesRegex(ValueError, key):
                        Settings.from_deploy()

    def test_development_ballchasing_needs_explicit_group_and_private_uploads(self):
        for group, visibility in (("", "private"), ("sandbox", "public")):
            self.profile(BOT_BALLCHASING_API_TOKEN="test", BOT_BALLCHASING_GROUP_ID=group,
                         BOT_BALLCHASING_UPLOAD_VISIBILITY=visibility)
            with self.assertRaisesRegex(ValueError, "BOT_BALLCHASING_"):
                Settings.from_deploy()
        self.profile(BOT_BALLCHASING_API_TOKEN="test", BOT_BALLCHASING_GROUP_ID="sandbox",
                     BOT_BALLCHASING_UPLOAD_VISIBILITY="private")
        self.assertEqual(Settings.from_deploy().ballchasing_group_id, "sandbox")
