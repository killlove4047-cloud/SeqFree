"""Regression checks for the installation-local tour. No real files or jobs are changed."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from fastapi import HTTPException

from app import main


class TourPreferenceTests(TestCase):
    def test_new_tour_is_offered_once_per_installation(self):
        with TemporaryDirectory() as folder, patch.object(main, "RUNS_DIR", folder):
            root = Path(folder)
            (root / ".guide-v1-done").touch()
            self.assertTrue(main.api_health()["guide_pending"])
            self.assertEqual(main.api_guide_seen(), {"saved": True})
            self.assertFalse(main.api_health()["guide_pending"])
            self.assertEqual(main.api_guide_seen(), {"saved": True})
            self.assertTrue((root / ".guide-v1-done").is_file())
            self.assertTrue((root / ".guide-v2-done").is_file())
            with TemporaryDirectory() as other, patch.object(main, "RUNS_DIR", other):
                self.assertTrue(main.api_health()["guide_pending"])

    def test_guide_does_not_modify_language_or_results(self):
        with TemporaryDirectory() as folder, patch.object(main, "RUNS_DIR", folder):
            root = Path(folder)
            keep = {".ui-language": "en", "jobs.json": "[]"}
            for key, value in keep.items():
                (root / key).write_text(value, encoding="utf-8")
            main.api_guide_seen()
            for key, value in keep.items():
                self.assertEqual((root / key).read_text(encoding="utf-8"), value)

    def test_unwritable_setting_reports_failure(self):
        with patch("builtins.open", side_effect=PermissionError()):
            with self.assertRaises(HTTPException) as raised:
                main.api_guide_seen()
        self.assertEqual(raised.exception.status_code, 503)

