import io
import json
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch

from aa_scripts import prepare_standings_sanctions as prepare
from bigness_league_bot.core.settings import Settings
from bigness_league_bot.infrastructure.google.team_sheets.client import GoogleSheetsClient


class PrepareSanctionsTests(unittest.TestCase):
    def setUp(self):
        self.name = "Sanciones d'ensayo"
        settings = Settings(token="unused", google_service_account_file=Path(__file__),
                            google_sheets_spreadsheet_id="shared", google_sheets_sanctions_sheet_name=self.name)
        self.enterContext(patch.object(Settings, "from_deploy", return_value=settings))
        self.enterContext(patch("socket.setdefaulttimeout"))
        self.enterContext(patch("sys.argv", ["prepare_standings_sanctions", "--apply"]))
        self.output = self.enterContext(redirect_stdout(io.StringIO()))
        self.build_service = self.enterContext(patch.object(GoogleSheetsClient, "build_service"))
        self.sheets = Mock()
        self.build_service.return_value.spreadsheets.return_value = self.sheets
        self.properties = {"title": self.name, "sheetId": 27, "gridProperties": {"rowCount": 100, "columnCount": 26}}
        self.sheets.get.return_value.execute.return_value = {"sheets": [{"properties": self.properties}]}

    def test_preparation_reads_and_writes_only_the_configured_worksheet(self):
        get_values = self.sheets.values.return_value.get
        initialized = {"values": [[], [], [prepare.TABLE_TITLE], list(prepare.HEADERS)]}
        get_values.return_value.execute.side_effect = [{}, {}, {}, initialized, initialized]
        prepare.main()
        self.assertEqual(self.sheets.get.call_args.kwargs["ranges"], ["'Sanciones d''ensayo'"])
        self.assertEqual({call.kwargs["range"] for call in get_values.call_args_list},
                         {"'Sanciones d''ensayo'!A:Z"})
        self.sheets.batchUpdate.assert_called_once()
        requests = self.sheets.batchUpdate.call_args.kwargs["body"]["requests"]
        for request in requests:
            operation, = request.values()
            area = operation["range"] if "range" in operation else operation["start"]
            self.assertEqual(area["sheetId"], 27)
        self.assertEqual(json.loads(self.output.getvalue())["sheet"], self.name)

    def test_different_worksheet_cannot_receive_writes(self):
        self.properties["title"] = "Sanciones"
        with self.assertRaisesRegex(ValueError, "worksheet"):
            prepare.main()
        self.sheets.batchUpdate.assert_not_called()
        self.sheets.values.assert_not_called()

    def test_preview_identifies_target_without_write_access(self):
        self.sheets.values.return_value.get.return_value.execute.return_value = {}
        with patch("sys.argv", ["prepare_standings_sanctions"]):
            prepare.main()
        self.build_service.assert_called_once_with(read_only=True)
        self.assertEqual(json.loads(self.output.getvalue())["sheet"], self.name)
        self.sheets.batchUpdate.assert_not_called()
