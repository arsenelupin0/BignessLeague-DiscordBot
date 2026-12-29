import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from dotenv import dotenv_values

from aa_server.scripts.prepare_profile import PROFILES, TEMPLATES, prepare
from bigness_league_bot.core.settings import Settings


class DeployProfileTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.deploy = self.root / "aa_server/deploy"

    def test_examples_are_complete_documented_and_free_of_secrets(self):
        guide = TEMPLATES / "example.env"
        keys = list(dotenv_values(guide, interpolate=False))
        lines = guide.read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(keys), 77)
        for index, line in enumerate(lines):
            if re.match(r"^[A-Z_]+=", line):
                self.assertTrue(lines[index - 1].startswith("# "), line.split("=")[0])
        for filename in ("example.env", *(f"{name}.env.example" for name in PROFILES)):
            with self.subTest(filename=filename):
                profile = dotenv_values(TEMPLATES / filename, interpolate=False)
                self.assertEqual(list(profile), keys)
                for key in ("DISCORD_TOKEN", "BOT_BALLCHASING_API_TOKEN", "BOT_TICKET_AI_API_KEY"):
                    self.assertFalse(profile[key], key)
                self.assertNotIn("BLBOT_HEALTH_FILE", profile)

    def test_shared_account_same_book_and_separate_competition_tabs(self):
        dev, prod = (dotenv_values(TEMPLATES / f"{name}.env.example") for name in PROFILES)
        account = "aa_server/deploy/credentials/service-account.json"
        for profile in (dev, prod):
            self.assertEqual(profile["BOT_GOOGLE_SERVICE_ACCOUNT_FILE"], account)
        self.assertTrue(dev["BOT_GOOGLE_SHEETS_SPREADSHEET_ID"])
        self.assertEqual(dev["BOT_GOOGLE_SHEETS_SPREADSHEET_ID"], prod["BOT_GOOGLE_SHEETS_SPREADSHEET_ID"])
        self.assertNotEqual(dev["DISCORD_GUILD_ID"], prod["DISCORD_GUILD_ID"])
        for key in ("TEAM", "MATCH_REPLAYS", "MATCH_STANDINGS"):
            field = f"BOT_GOOGLE_SHEETS_{key}_SHEET_NAME"
            official = [name.strip() for name in prod[field].split(",")]
            self.assertEqual([name.strip() for name in dev[field].split(",")],
                             [name + " TEST" for name in official])

    def test_new_private_files_contain_only_the_discord_fields(self):
        for profile in PROFILES:
            path = prepare(profile, self.deploy)
            self.assertEqual(dotenv_values(path), {"DISCORD_TOKEN": "", "BLBOT_APPLICATION_ID": ""})

    def test_migration_removes_copied_defaults_and_keeps_custom_values_including_empty(self):
        template = (TEMPLATES / "development.env.example").read_text(encoding="utf-8")
        previous = template.replace("DISCORD_TOKEN=\n", "DISCORD_TOKEN=test.credential\n")
        previous = previous.replace("BOT_LOG_LEVEL=INFO", "BOT_LOG_LEVEL=DEBUG")
        previous = re.sub(r"(?m)^BOT_TEAM_PROFILE_FONT_PATH=.*$", "BOT_TEAM_PROFILE_FONT_PATH=", previous)
        previous = previous.replace("BOT_GOOGLE_SHEETS_SANCTIONS_SHEET_NAME=Sanciones",
                                    'BOT_GOOGLE_SHEETS_SANCTIONS_SHEET_NAME="Mi hoja"')
        source = self.root / "previous.env"
        source.write_text(previous, encoding="utf-8")
        target = prepare("development", self.deploy, source)
        self.assertEqual(dotenv_values(target, interpolate=False), {
            "DISCORD_TOKEN": "test.credential", "BOT_LOG_LEVEL": "DEBUG", "BOT_TEAM_PROFILE_FONT_PATH": "",
            "BOT_GOOGLE_SHEETS_SANCTIONS_SHEET_NAME": "Mi hoja",
        })

    def test_migration_preserves_private_values_and_loads_only_the_selected_file(self):
        source = self.root / ".env"
        identity = ("BOT_ENV=development\nDISCORD_TOKEN='dev.only'\n"
                    "BOT_TICKET_AI_API_KEY=local\nBOT_BALLCHASING_API_TOKEN=demo\n")
        source.write_text(identity, encoding="utf-8")
        target = prepare("development", self.deploy, source)
        self.assertEqual(set(dotenv_values(target)), {"DISCORD_TOKEN", "BOT_TICKET_AI_API_KEY",
                                                      "BOT_BALLCHASING_API_TOKEN"})
        (self.deploy / "development.env.example").write_bytes((TEMPLATES / "development.env.example").read_bytes())
        self.assertEqual(source.read_text(encoding="utf-8"), identity)
        original = target.read_bytes()
        with self.assertRaises(FileExistsError):
            prepare("development", self.deploy)
        self.assertEqual(target.read_bytes(), original)
        self.assertFalse((self.deploy / "production.env").exists())
        with patch("bigness_league_bot.core.settings.PROJECT_ROOT", self.root), \
                patch.dict("os.environ", {"BOT_ENV": "development", "DISCORD_TOKEN": "other"}, clear=True):
            settings = Settings.from_deploy()
        self.assertEqual(settings.token, "dev.only")
        self.assertEqual(settings.ticket_ai_api_key, "local")
        self.assertEqual(settings.ballchasing_api_token, "demo")
        self.assertEqual(settings.ballchasing_upload_visibility, "private")
        self.assertFalse(settings.ballchasing_group_id)
        self.assertFalse(settings.ballchasing_auto_groups_enabled)

    def test_migration_rejects_mixed_duplicate_or_unsupported_settings_without_exposing_values(self):
        source = self.root / ".env"
        for change in ("BOT_ENV=development", "BOT_ENV=production\nOTHER=1", "BOT_ENV=production\nDISCORD_TOKEN=b",
                       "BOT_ENV=production\nBLBOT_APPLICATION_ID=${ID}", ""):
            with self.subTest(change=change):
                source.write_text(f"DISCORD_TOKEN=fixture-secret\n{change}\n", encoding="utf-8")
                with self.assertRaises(ValueError) as error:
                    prepare("production", self.deploy, source)
                self.assertNotIn("fixture-secret", str(error.exception))
                self.assertFalse((self.deploy / "production.env").exists())
