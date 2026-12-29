import io
import json
import os
import stat
import unittest
from contextlib import redirect_stderr, redirect_stdout
from http.client import HTTPException
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from aa_server.komodo import notify_production as notify

SHA = "a" * 40
ACTION = "b" * 24
TOKEN = "fixture-test-only"
COMMAND = f"deploy 123 {SHA}"


class ProductionNotificationTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.action = root / "action-id"
        self.token = root / "webhook-token"
        self.action.write_bytes(ACTION.encode() + b"\n")
        self.token.write_bytes(TOKEN.encode() + b"\n")
        self.enterContext(patch.object(notify, "ACTION_FILE", self.action))
        self.enterContext(patch.object(notify, "TOKEN_FILE", self.token))
        self.enterContext(patch.object(notify, "deploy_group_id", return_value=321))
        if os.name == "nt":
            self.enterContext(patch.object(notify, "open_config", os.open))
        self.metadata = self.enterContext(patch.object(os, "fstat", return_value=self.file_info()))
        self.http = self.enterContext(patch("aa_server.komodo.notify_production.HTTPConnection"))
        self.connection = self.http.return_value
        self.connection.getresponse.return_value.status = 200

    @staticmethod
    def file_info(mode=0o640, uid=0, gid=321, kind=stat.S_IFREG):
        return SimpleNamespace(st_mode=kind | mode, st_uid=uid, st_gid=gid)

    def invoke(self, command=COMMAND):
        output = io.StringIO()
        with patch.dict(os.environ, {"SSH_ORIGINAL_COMMAND": command}), redirect_stdout(output), redirect_stderr(
                output):
            code = notify.main()
        self.assertNotIn(TOKEN, output.getvalue())
        return code

    def test_exact_project_branch_pipeline_and_commit_are_posted_to_loopback(self):
        self.metadata.side_effect = [self.file_info(0o644, gid=0), self.file_info()]
        self.assertEqual(self.invoke(), 0)
        self.http.assert_called_once_with("127.0.0.1", 9120, timeout=5)
        self.connection.request.assert_called_once()
        args, kwargs = self.connection.request.call_args
        self.assertEqual(args, ("POST", f"/listener/gitlab/action/{ACTION}/master"))
        self.assertEqual(kwargs["headers"], {"Content-Type": "application/json", "X-Gitlab-Token": TOKEN})
        self.assertEqual(json.loads(kwargs["body"]), {
            "ref": "refs/heads/master", "kind": "ci_deploy", "project_id": "3", "pipeline_id": "123", "sha": SHA,
        })
        self.connection.close.assert_called_once()

    def test_rejects_other_commands_before_accessing_config(self):
        for command in ("", "develop", f"deploy 0 {SHA}", f"deploy 01 {SHA}", f"deploy {'8' * 19} {SHA}",
                        COMMAND.upper(), COMMAND[:-1], COMMAND + "a", COMMAND + "\n", COMMAND + " && whoami",
                        f"deploy 1 {SHA.upper()}", f"deploy 1  {SHA}", f"deploy 1 {SHA} develop"):
            with self.subTest(command=command):
                self.assertEqual(self.invoke(command), 2)
        self.metadata.assert_not_called()
        self.http.assert_not_called()

    def test_rejects_invalid_action_and_token_content(self):
        for path, invalid in ((self.action, [b"", b"x" * 24, b"a" * 25, b"a" * 23 + b"/"]),
                              (self.token, [b"", b" ", b"t\n\n", b"a\r\nb", b"t" * 4097, b"\xff"])):
            original = path.read_bytes()
            for value in invalid:
                with self.subTest(setting=path.name, size=len(value)):
                    path.write_bytes(value)
                    self.assertEqual(self.invoke(), 1)
            path.write_bytes(original)
        self.http.assert_not_called()

    def test_rejects_untrusted_config(self):
        for invalid in (self.file_info(uid=1), self.file_info(0o664), self.file_info(0o642),
                        self.file_info(kind=stat.S_IFIFO)):
            self.metadata.side_effect = [invalid]
            self.assertEqual(self.invoke(), 1)
        for invalid in (self.file_info(uid=1), self.file_info(gid=1), self.file_info(0o644), self.file_info(0o600)):
            self.metadata.side_effect = [self.file_info(), invalid]
            self.assertEqual(self.invoke(), 1)
        self.http.assert_not_called()

    def test_connection_errors_and_rejected_requests_fail_without_leaking_headers(self):
        for status in (301, 401, 500):
            self.connection.getresponse.return_value.status = status
            self.assertEqual(self.invoke(), 1)
        for error in (TimeoutError(TOKEN), HTTPException(TOKEN)):
            self.connection.getresponse.side_effect = error
            self.assertEqual(self.invoke(), 1)
        self.assertEqual(self.connection.close.call_count, 5)
