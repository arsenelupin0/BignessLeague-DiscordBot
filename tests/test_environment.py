from __future__ import annotations

import os
import shutil
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from dotenv import dotenv_values

from bigness_league_bot.core import settings
from bigness_league_bot.core.settings import Settings

TEMPLATES = Path(__file__).resolve().parents[1] / "aa_server/deploy"
SHEET_KEYS = (
    "BOT_GOOGLE_SHEETS_TEAM_SHEET_NAME",
    "BOT_GOOGLE_SHEETS_MATCH_REPLAYS_SHEET_NAME",
    "BOT_GOOGLE_SHEETS_MATCH_STANDINGS_SHEET_NAME",
)


class EnvironmentTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.deploy = self.root / "aa_server/deploy"
        self.deploy.mkdir(parents=True)
        for name in ("development.env.example", "production.env.example"):
            shutil.copyfile(TEMPLATES / name, self.deploy / name)
        self.enterContext(patch.object(settings, "PROJECT_ROOT", self.root))
        self.enterContext(patch.dict(os.environ, {}, clear=True))

    def profile(self, name="development", **overrides: str | None) -> Path:
        values = {"DISCORD_TOKEN": f"{name}-token", **overrides}
        target = self.deploy / f"{name}.env"
        target.write_text(
            "".join(f"{key}={value}\n" for key, value in values.items() if value is not None),
            encoding="utf-8-sig",
        )
        return target

    def base(self, **overrides: str | None) -> Path:
        target = self.deploy / "development.env.example"
        lines = (TEMPLATES / target.name).read_text(encoding="utf-8").splitlines()
        retained = [line for line in lines if line.partition("=")[0] not in overrides]
        retained.extend(f"{key}={value}" for key, value in overrides.items() if value is not None)
        target.write_text("\n".join(retained) + "\n", encoding="utf-8")
        return target

    def test_partial_overrides_preserve_empty_values_and_follow_base_changes_without_copy(self):
        private = self.profile(BOT_PREFIX="?", BOT_TEAM_PROFILE_FONT_PATH="")
        original = private.read_bytes()
        for limit in (1400, 1550):
            template = self.base(BOT_MMR_MEDIA_LIMIT=str(limit), BOT_PREFIX="!", BOT_TEAM_PROFILE_FONT_PATH="font.ttf")
            before = template.read_bytes()
            config = Settings.from_deploy()
            self.assertEqual(config.mmr_media_limit, limit)
            self.assertEqual(config.command_prefix, "?")
            self.assertIsNone(config.team_profile_font_path)
            self.assertEqual(template.read_bytes(), before)
            self.assertEqual(private.read_bytes(), original)

    def test_selected_template_is_required_even_with_a_private_file(self):
        self.profile()
        (self.deploy / "development.env.example").unlink()
        with self.assertRaisesRegex(ValueError, "development.env.example"):
            Settings.from_deploy()

    def test_guide_root_and_unselected_profile_are_not_read(self):
        self.profile()
        for path in (self.root / ".env", self.root / ".env.development", self.deploy / "example.env",
                     self.deploy / "production.env", self.deploy / "production.env.example"):
            path.write_text("BOT_ENV=production\nDISCORD_TOKEN=foreign\n", encoding="utf-8")
        self.assertEqual(Settings.from_deploy().token, "development-token")

    def test_base_cannot_hide_secrets_or_invalid_selector_behind_private_overrides(self):
        self.profile(BOT_ENV="development", BOT_TICKET_AI_API_KEY="test", BOT_BALLCHASING_API_TOKEN="")
        for key in ("DISCORD_TOKEN", "BOT_TICKET_AI_API_KEY", "BOT_BALLCHASING_API_TOKEN",
                    "BOT_ENV", "BLBOT_HEALTH_FILE"):
            self.base(**{key: "invalid-value"})
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, key) as error:
                Settings.from_deploy()
            self.assertNotIn("invalid-value", str(error.exception))

    def test_profile_selection_never_changes_process_or_imports_inherited_values(self):
        self.profile(BLBOT_APPLICATION_ID=None)
        self.profile("production", BLBOT_APPLICATION_ID="456")
        os.environ.update(DISCORD_TOKEN="unrelated", BLBOT_APPLICATION_ID="123", BOT_PLAYER_ROLE_ID="1",
                          BOT_BALLCHASING_API_TOKEN="foreign", BOT_TICKET_AI_API_KEY="foreign")
        original = dict(os.environ)
        development = Settings.from_deploy()
        self.assertEqual(os.environ, original)
        self.assertEqual(development.environment, "development")
        self.assertEqual(development.token, "development-token")
        self.assertIsNone(development.expected_application_id)
        self.assertNotEqual(development.player_role_id, 1)
        self.assertFalse(development.ballchasing_api_token)
        self.assertNotEqual(development.ticket_ai_api_key, "foreign")

        os.environ["BOT_ENV"] = " Production "
        production = Settings.from_deploy()
        self.assertEqual(production.environment, "production")
        self.assertEqual(production.token, "production-token")
        self.assertEqual(production.expected_application_id, 456)
        self.assertNotEqual(production.guild_id, development.guild_id)
        self.assertEqual(os.environ["DISCORD_TOKEN"], "unrelated")

    def test_missing_private_file_never_falls_back_to_root_process_or_another_profile(self):
        self.profile("production")
        os.environ["DISCORD_TOKEN"] = "foreign"
        for path in (self.root / ".env", self.root / ".env.development", self.deploy / "example.env"):
            path.write_text("BOT_ENV=production\nDISCORD_TOKEN=foreign\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "development.env"):
            Settings.from_deploy()

    def test_private_selector_and_process_must_agree(self):
        self.profile(BOT_ENV="production")
        with self.assertRaisesRegex(ValueError, "BOT_ENV"):
            Settings.from_deploy()
        os.environ["BOT_ENV"] = "../production"
        with self.assertRaisesRegex(ValueError, "BOT_ENV"):
            Settings.from_deploy()

    def test_no_inheritance_of_hardcoded_production_identifiers_or_sheet_names(self):
        self.profile()
        for key in ("BOT_STAFF_CAPTAIN_ROLE_ID", "BOT_GOLD_DIVISION_CATEGORY_ID",
                    "BOT_MATCH_CHANNEL_RULES_URL", "BOT_GOOGLE_SHEETS_SPREADSHEET_ID",
                    "BOT_GOOGLE_SHEETS_SANCTIONS_SHEET_NAME", *SHEET_KEYS):
            for value in (None, ""):
                with self.subTest(key=key, value=value), self.assertRaisesRegex(ValueError, key):
                    self.base(**{key: value})
                    Settings.from_deploy()

    def test_sheet_lists_require_concrete_names_without_requiring_specific_suffixes(self):
        for key in SHEET_KEYS:
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, key):
                self.profile(**{key: " , "})
                Settings.from_deploy()
        self.profile(BOT_GOOGLE_SHEETS_TEAM_SHEET_NAME="Equipos alternativos")
        self.assertEqual(Settings.from_deploy().google_sheets_team_sheet_name, "Equipos alternativos")

    def test_profiles_share_one_google_credential_and_book_with_distinct_operational_tabs(self):
        self.profile()
        self.profile("production")
        development = Settings.from_deploy()
        os.environ["BOT_ENV"] = "production"
        production = Settings.from_deploy()
        self.assertEqual(development.google_service_account_file, self.deploy / "credentials/service-account.json")
        self.assertEqual(production.google_service_account_file, development.google_service_account_file)
        self.assertEqual(production.google_sheets_spreadsheet_id, development.google_sheets_spreadsheet_id)
        self.assertEqual(production.google_sheets_sanctions_sheet_name, "Sanciones")
        self.assertEqual(development.google_sheets_sanctions_sheet_name, "Sanciones")

        def operational_tabs(config: Settings):
            return {name.strip().casefold()
                    for value in (config.google_sheets_team_sheet_name, config.google_sheets_match_replays_sheet_name,
                                  config.google_sheets_match_standings_sheet_name)
                    for name in value.split(",")}

        self.assertTrue(operational_tabs(production).isdisjoint(operational_tabs(development)))

    def test_private_values_are_literal_and_duplicates_are_rejected(self):
        for content in ("DISCORD_TOKEN=other\n", "OTHER=${DISCORD_TOKEN}\n", "malformed value\n"):
            target = self.profile()
            with target.open("a", encoding="utf-8") as stream:
                stream.write(content)
            with self.subTest(content=content), self.assertRaises(ValueError) as err:
                Settings.from_deploy()
            self.assertNotIn("development-token", str(err.exception))

    def test_development_local_ballchasing_token_requires_private_uploads(self):
        self.profile(BOT_BALLCHASING_API_TOKEN="test", BOT_BALLCHASING_UPLOAD_VISIBILITY="public")
        with self.assertRaisesRegex(ValueError, "BOT_BALLCHASING_UPLOAD_VISIBILITY"):
            Settings.from_deploy()
        self.profile(BOT_BALLCHASING_API_TOKEN="test")
        self.assertEqual(Settings.from_deploy().ballchasing_upload_visibility, "private")

    def test_examples_are_synchronized_and_have_no_credentials(self):
        reference = dotenv_values(TEMPLATES / "example.env", interpolate=False)
        self.assertNotIn("BLBOT_HEALTH_FILE", reference)
        for name in ("development.env.example", "production.env.example", "example.env"):
            with self.subTest(name=name):
                values = dotenv_values(TEMPLATES / name, interpolate=False)
                self.assertEqual(set(values), set(reference))
                for key in ("DISCORD_TOKEN", "BOT_BALLCHASING_API_TOKEN", "BOT_TICKET_AI_API_KEY"):
                    self.assertTrue(values[key] == "", msg=f"{name} debe dejar {key} vacío.")
