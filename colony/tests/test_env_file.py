"""
The .env loader. `.env.example` tells people to copy it to `.env`; this makes that true.

The rule that matters is precedence: a real environment variable must win, so a deployment under
systemd, Docker or an instance role is unaffected by a stray file on disk.
"""

from __future__ import annotations

import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from django.test import SimpleTestCase

from config.settings import _load_env_file


class EnvFileTests(SimpleTestCase):
    def load(self, body: str) -> None:
        with TemporaryDirectory() as folder:
            path = Path(folder) / ".env"
            path.write_text(body, encoding="utf-8")
            _load_env_file(path)

    def test_a_setting_in_the_file_is_read(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("SYN_TEST_VALUE", None)
            self.load("SYN_TEST_VALUE=from-the-file\n")
            self.assertEqual(os.environ["SYN_TEST_VALUE"], "from-the-file")

    def test_a_real_environment_variable_wins(self):
        """A file on disk must never override how a deployment was actually started."""
        with mock.patch.dict(os.environ, {"SYN_TEST_VALUE": "from-the-environment"}):
            self.load("SYN_TEST_VALUE=from-the-file\n")
            self.assertEqual(os.environ["SYN_TEST_VALUE"], "from-the-environment")

    def test_comments_blank_lines_quotes_and_export_are_handled(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            for key in ("SYN_A", "SYN_B", "SYN_C"):
                os.environ.pop(key, None)
            self.load('# a comment\n\nSYN_A="quoted value"\n'
                      "export SYN_B=exported\nSYN_C=has=equals\nnot a setting\n")
            self.assertEqual(os.environ["SYN_A"], "quoted value")
            self.assertEqual(os.environ["SYN_B"], "exported")
            self.assertEqual(os.environ["SYN_C"], "has=equals")

    def test_no_file_is_not_an_error(self):
        _load_env_file(Path("/nonexistent/syn/.env"))      # must not raise
