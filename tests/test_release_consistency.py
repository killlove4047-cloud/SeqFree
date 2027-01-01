from __future__ import annotations

import re
import unittest
from pathlib import Path

from app import __version__
from app.genome_hub import GENOME_CATALOG
from app.primer_designer import RESTRICTION_ENZYMES

ROOT = Path(__file__).resolve().parents[1]


class ReleaseConsistencyTests(unittest.TestCase):
    def test_version_matches_metadata_and_assets(self) -> None:
        self.assertEqual(__version__, "3.2.0")

        pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
        self.assertRegex(pyproject, r'version\s*=\s*"3\.2\.0"')

        citation = (ROOT / "CITATION.cff").read_text(encoding="utf-8")
        self.assertRegex(citation, r'version:\s*"3\.2\.0"')

        html = (ROOT / "app" / "static" / "index.html").read_text(encoding="utf-8")
        self.assertIn("styles.css?v=3.2.0", html)
        self.assertIn("guide.css?v=3.2.0", html)
        self.assertIn("app.js?v=3.2.0", html)
        self.assertIn("monitor.js?v=3.2.0", html)
        self.assertNotIn("?v=1.3.7", html)
        self.assertNotRegex(html, r"\?v=1\.3\.2(?!\d)")
        self.assertNotIn("?v=1.3.3", html)
        self.assertNotIn("?v=1.3.4", html)
        self.assertNotIn("?v=1.3.5", html)
        self.assertNotIn("?v=1.3.6", html)

        app_js = (ROOT / "app" / "static" / "app.js").read_text(encoding="utf-8")
        self.assertIn("SeqFree v3.2.0", app_js)
        self.assertNotRegex(app_js, r"PhenoBSA v1\.3\.2(?!\d)")
        self.assertNotIn("PhenoBSA v1.3.4", app_js)
        self.assertNotIn("PhenoBSA v1.3.5", app_js)
        self.assertNotIn("PhenoBSA v1.3.6", app_js)

    def test_readme_and_docs_accuracy(self) -> None:
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("3.2.0", readme)
        self.assertIn("32", readme)
        self.assertNotIn(">100 enzymes", readme)
        self.assertNotIn("Wet-Lab Marker Output", readme)
        self.assertNotIn("44.0 GB", readme)
        self.assertNotIn("44 GB", readme)
        self.assertNotIn("7.53 h", readme)
        self.assertNotIn("3.2–3.8×", readme)

        qs_path = (
            ROOT / "README_QuickStart.txt"
            if (ROOT / "README_QuickStart.txt").is_file()
            else ROOT / "docs" / "guides" / "QUICKSTART_WINDOWS.txt"
        )
        zh_path = (
            ROOT / "使用说明.txt"
            if (ROOT / "使用说明.txt").is_file()
            else ROOT / "docs" / "zh-CN" / "USER_GUIDE_WINDOWS.txt"
        )
        mac_guide = ROOT / "使用说明_macOS.txt"

        if qs_path.is_file() and zh_path.is_file():
            quickstart = qs_path.read_text(encoding="utf-8")
            self.assertIn("3.2.0", quickstart)
            self.assertNotRegex(quickstart, r"1\.3\.2(?!\d)")
            self.assertNotIn("1.3.4", quickstart)
            self.assertNotIn("1.3.5", quickstart)
            self.assertNotIn("1.3.6", quickstart)

            zh_guide = zh_path.read_text(encoding="utf-8")
            self.assertIn("3.2.0", zh_guide)
            self.assertNotRegex(zh_guide, r"1\.3\.2(?!\d)")
            self.assertNotIn("1.3.4", zh_guide)
            self.assertNotIn("1.3.5", zh_guide)
            self.assertNotIn("1.3.6", zh_guide)

            has_runtime = (ROOT / "runtime" / "python.exe").is_file()
            if not has_runtime and (ROOT / "README_QuickStart.txt").is_file():
                self.assertNotIn("Windows Portable", quickstart)
                self.assertNotIn("Windows Portable", zh_guide)
                self.assertNotIn("无需另装 Python", zh_guide)
        elif mac_guide.is_file():
            mac_text = mac_guide.read_text(encoding="utf-8")
            self.assertIn("3.2.0", mac_text)
            self.assertNotIn("Windows Portable", mac_text)
            self.assertFalse((ROOT / "README_QuickStart.txt").is_file())
            self.assertFalse((ROOT / "使用说明.txt").is_file())
        else:
            self.fail("Expected either Windows quickstart guides or macOS user guide.")

    def test_launcher_and_catalog_bounds(self) -> None:
        dbg_path = (
            ROOT / "Launch_SeqFree_Debug.bat"
            if (ROOT / "Launch_SeqFree_Debug.bat").is_file()
            else ROOT / "packaging" / "windows" / "Launch_SeqFree_Debug.bat"
        )
        if dbg_path.is_file():
            debug_bat = dbg_path.read_text(encoding="utf-8")
            self.assertIn(r"runtime\python.exe", debug_bat)
            self.assertIn(r".venv\Scripts\python.exe", debug_bat)
            self.assertIn(r"scripts\bootstrap.ps1", debug_bat)
            self.assertTrue((ROOT / "scripts" / "bootstrap.ps1").is_file())
        else:
            self.assertTrue((ROOT / "启动_SeqFree.command").is_file())
            self.assertTrue((ROOT / "Start_SeqFree_EN.command").is_file())

        self.assertEqual(len(RESTRICTION_ENZYMES), 32)
        self.assertEqual(len(GENOME_CATALOG), 23)


if __name__ == "__main__":
    unittest.main()
