import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from aa_server.komodo import prepare_release as release


class ProfileCheckTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.enterContext(patch.object(release, "ROOT", self.root))
        self.enterContext(patch.object(release, "INSTALLED_DEPLOY", self.root / "installed/deploy"))
        self.enterContext(patch.object(release, "PRODUCTION_REVISION", self.root / "revision.env"))
        self.google = self.root / "aa_server/deploy/credentials/service-account.json"
        self.google.parent.mkdir(parents=True)
        self.google.write_text("{}", encoding="utf-8")
        self.dev = self.root / "aa_server/deploy/development.env"
        self.prod = self.root / "aa_server/deploy/production.env"
        self.dev_example = self.dev.with_suffix(".env.example")
        self.prod_example = self.prod.with_suffix(".env.example")
        for env, profile, app_id in ((self.prod, "production", 123), (self.dev, "development", 456)):
            (self.root / "aa_var" / profile).mkdir(parents=True)
            suffix = " TEST" if profile == "development" else ""
            env.write_text(
                f"DISCORD_TOKEN='{profile}.fake'\n"
                f'BLBOT_APPLICATION_ID="{app_id}" # Application\n', encoding="utf-8",
            )
            env.with_suffix(".env.example").write_text(
                f"BOT_ENV={profile}\nDISCORD_TOKEN=\nBLBOT_APPLICATION_ID=\n"
                "BOT_TICKET_AI_API_KEY=\nBOT_BALLCHASING_API_TOKEN=\n"
                f"BOT_GOOGLE_SERVICE_ACCOUNT_FILE={release.GOOGLE_ACCOUNT}\n"
                "BOT_GOOGLE_SHEETS_SPREADSHEET_ID=shared-book\n"
                f'BOT_GOOGLE_SHEETS_TEAM_SHEET_NAME="Gold{suffix}, Silver{suffix}"\n'
                f'BOT_GOOGLE_SHEETS_MATCH_REPLAYS_SHEET_NAME="Replay Stats{suffix}"\n'
                f'BOT_GOOGLE_SHEETS_MATCH_STANDINGS_SHEET_NAME="Clasificación{suffix}" # S4\n'
                "BOT_GOOGLE_SHEETS_SANCTIONS_SHEET_NAME=Sanciones\n"
                "BOT_BALLCHASING_GROUP_ID=official\n",
                encoding="utf-8",
            )

    def test_only_discord_credentials_are_needed_in_private_file(self):
        release.check_profile("master")
        release.check_profile("develop")

    def test_selectors_are_optional_but_must_match_if_present(self):
        base = self.dev_example.read_text(encoding="utf-8")
        self.dev_example.write_text(base.replace("BOT_ENV=development\n", ""), encoding="utf-8")
        release.check_profile("develop")
        self.dev_example.write_text(base.replace("BOT_ENV=development", "BOT_ENV=production"), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "BOT_ENV"):
            release.check_profile("develop")

    def test_templates_support_one_account_and_distinct_tabs_with_minimal_private_profiles(self):
        examples = Path(__file__).resolve().parents[1] / "aa_server/deploy"
        for template in (self.dev_example, self.prod_example):
            template.write_bytes((examples / template.name).read_bytes())
        for branch in release.BRANCHES:
            release.check_profile(branch)

    def test_private_overrides_apply_even_when_empty(self):
        private = self.dev.read_text(encoding="utf-8")
        self.dev.write_text(private + "BOT_ENV=development\nBOT_BALLCHASING_GROUP_ID=\n", encoding="utf-8")
        self.assertEqual(release.profile_values("development")["BOT_BALLCHASING_GROUP_ID"], "")
        for key in ("BOT_ENV", release.WORKBOOK, *release.WORKSHEETS):
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, key):
                self.dev.write_text(private + f"{key}=\n", encoding="utf-8")
                release.check_profile("develop")

    def test_template_secrets_rejected_before_private_overrides(self):
        base = self.prod_example.read_text(encoding="utf-8")
        for key in release.SECRETS:
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, key) as caught:
                self.prod_example.write_text(base.replace(f"{key}=", f"export '{key}'='private-value'"),
                                             encoding="utf-8")
                release.check_profile("master")
            self.assertNotIn("private-value", str(caught.exception))

    def test_historical_checkout_can_use_installed_templates_but_local_template_takes_precedence(self):
        release.INSTALLED_DEPLOY.mkdir(parents=True)
        for template in (self.dev_example, self.prod_example):
            template.rename(release.INSTALLED_DEPLOY / template.name)
        release.check_profile("master")
        release.check_profile("develop")
        self.dev_example.write_text("BOT_ENV=production\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "BOT_ENV"):
            release.check_profile("develop")

    def test_development_must_not_guess_a_missing_production_revision(self):
        for revision in ("a" * 40, "../outside", "invalid", "a" * 40 + "\nOTHER=1"):
            with self.subTest(revision=revision), self.assertRaises(ValueError):
                release.PRODUCTION_REVISION.write_text(f"BLBOT_REVISION={revision}\n", encoding="utf-8")
                release.check_profile("develop")

    def test_wrong_profile_duplicate_values_and_shared_identity_stop_development(self):
        original = self.dev.read_text(encoding="utf-8")
        for value in (original.replace("456", "123"), original.replace("development.fake", "production.fake"),
                      original.replace("456", "0"), original + "BOT_ENV=production\n",
                      original + "DISCORD_TOKEN=extra\n", original + "BLBOT_HEALTH_FILE=other\n",
                      original.replace("456", "${APP_ID}")):
            with self.subTest(), self.assertRaises(ValueError) as caught:
                self.dev.write_text(value, encoding="utf-8")
                release.check_profile("develop")
            self.assertNotIn(".fake", str(caught.exception))

    def test_different_tabs_required_across_all_three_lists_of_the_same_workbook(self):
        original = self.dev_example.read_text(encoding="utf-8")
        for old, new in (("Silver TEST", " Silver "), ("Gold TEST", "REPLAY STATS"),
                         ("Clasificación TEST", "clasificacio\u0301n"), ("Replay Stats TEST", "gold")):
            with self.subTest(old=old):
                overlap = original.replace(old, new)
                self.dev_example.write_text(overlap, encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "separate Google Sheets tabs"):
                    release.check_profile("develop")
                self.dev_example.write_text(overlap.replace("shared-book", "other-book"), encoding="utf-8")
                release.check_profile("develop")

    def test_missing_google_settings_are_rejected_before_start(self):
        original = self.dev_example.read_text(encoding="utf-8")
        for value in (release.GOOGLE_ACCOUNT, "shared-book", "Gold TEST", "Replay Stats TEST", "Clasificación TEST",
                      "Sanciones"):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "BOT_GOOGLE"):
                self.dev_example.write_text(original.replace(value, ""), encoding="utf-8")
                release.check_profile("develop")

    def test_sanctions_can_be_shared_or_configured_independently(self):
        release.check_profile("develop")
        self.dev.write_text(self.dev.read_text(encoding="utf-8") + f"{release.SANCTIONS}=Sanciones alternas\n",
                            encoding="utf-8")
        release.check_profile("develop")

    def test_development_requires_an_isolated_private_ballchasing_group_when_enabled(self):
        active = self.dev.read_text(encoding="utf-8") + (
            "BOT_BALLCHASING_API_TOKEN=test\nBOT_BALLCHASING_GROUP_ID=official\n"
        )
        for group, visibility in (("official", "private"), ("", "private"), ("testing", "public")):
            with self.subTest(group=group, visibility=visibility), self.assertRaisesRegex(ValueError, "Ballchasing"):
                config = active.replace("official", group) + f"BOT_BALLCHASING_UPLOAD_VISIBILITY={visibility}\n"
                self.dev.write_text(config, encoding="utf-8")
                release.check_profile("develop")
        self.dev.write_text(active.replace("official", "testing") + "BOT_BALLCHASING_UPLOAD_VISIBILITY=private\n",
                            encoding="utf-8")
        release.check_profile("develop")

    def test_missing_data_stops_only_that_profile(self):
        (self.root / "aa_var/development").rmdir()
        with self.assertRaisesRegex(ValueError, "persistent"):
            release.check_profile("develop")
        release.check_profile("master")

    def test_one_shared_google_file_is_required_for_both_profiles(self):
        self.google.unlink()
        for branch in release.BRANCHES:
            with self.subTest(branch=branch), self.assertRaisesRegex(ValueError, "Google"):
                release.check_profile(branch)

    def test_production_does_not_depend_on_any_development_file(self):
        self.dev.unlink()
        (self.root / "aa_var/development").rmdir()
        release.check_profile("master")

    def test_missing_production_token_stops_before_deployment(self):
        self.prod.write_text("BOT_ENV=production\nBLBOT_APPLICATION_ID=123\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "DISCORD_TOKEN"):
            release.check_profile("master")
