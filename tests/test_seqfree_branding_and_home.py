from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import app
import app.main as main_mod
from app.result_organizer import resolve_runs_dir

ROOT = Path(__file__).resolve().parents[1]


class SeqFreeBrandingAndHomeTests(unittest.TestCase):
    def test_version_and_fastapi_title(self) -> None:
        self.assertEqual(app.__version__, "3.2.0")
        self.assertEqual(main_mod.app.title, "SeqFree")

    def test_homepage_four_cards_and_edit_module_stripped(self) -> None:
        html = (ROOT / "app" / "static" / "index.html").read_text(encoding="utf-8")
        self.assertIn("SeqFree", html)
        self.assertIn("?v=3.2.0", html)
        for intent in ("mutmap", "transgene", "compare", "two_genomes"):
            self.assertIn(f'data-express-intent="{intent}"', html)
        for token in (
            'data-express-intent="edit_check"',
            'id="express-edit-preview-box"',
            'id="btn-express-demo-edit"',
            'id="edit-targets-text"',
            'id="edit-samples-list"',
            'id="subtab-editmatrix"',
            'id="edit-batch-matrix-wrap"',
        ):
            self.assertNotIn(token, html)

        app_js = (ROOT / "app" / "static" / "app.js").read_text(encoding="utf-8")
        for fn in (
            "renderEditCheckResults",
            "submitEditCheckJob",
            "runEditCheckDemo",
            "/api/edit/jobs",
            "/api/edit/demo",
            "editCheckStages",
        ):
            self.assertNotIn(fn, app_js)
        self.assertFalse((ROOT / "app" / "edit_analyzer.py").exists())
        self.assertTrue((ROOT / "app" / "transgene_elements.py").is_file())
        self.assertTrue((ROOT / "app" / "transgene_analyzer.py").is_file())

    def test_guide_eight_steps_and_dialog_filters(self) -> None:
        from app import win_dialog
        from app.models import FileDialogRequest

        guide_js = (ROOT / "app" / "static" / "guide.js").read_text(encoding="utf-8")
        self.assertIn("const count = 8;", guide_js)
        self.assertNotIn("edit_check", guide_js)
        self.assertIn("two_genomes", guide_js)
        self.assertIn("data-jump-step", guide_js)

        self.assertEqual(FileDialogRequest(kind="vcf").kind, "vcf")
        self.assertNotIn("edit_sample", win_dialog._FILTERS)
        self.assertIn("vector", win_dialog._FILTERS)

        h = main_mod.api_health()
        self.assertEqual(h["studio_version"], "3.2.0")
        self.assertNotIn("edit_check_stages", h)
        self.assertIn("transgene_stages", h)

    def test_i18n_contains_seqfree_and_four_cards(self) -> None:
        i18n_js = (ROOT / "app" / "static" / "i18n.js").read_text(encoding="utf-8")
        self.assertIn("SeqFree · Code-Free Desktop Workbench for Routine Plant Resequencing", i18n_js)
        self.assertIn("Gene Cloning (MutMap / BSA)", i18n_js)
        self.assertIn("Transgene & T-DNA Screening", i18n_js)
        self.assertNotIn("Multiplex Editing & T-DNA Audit", i18n_js)
        self.assertIn("Gene Editing & Line Variant Diff", i18n_js)
        self.assertIn("Two-Genome Assembly Comparison", i18n_js)

    def test_runs_dir_env_precedence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            seq_dir = os.path.join(tmp, "seqfree_runs")
            pheno_dir = os.path.join(tmp, "phenobsa_runs")
            with patch.dict(os.environ, {"SEQFREE_RUNS_DIR": seq_dir, "PHENOBSA_RUNS_DIR": pheno_dir}, clear=False):
                res = resolve_runs_dir(tmp)
                self.assertEqual(os.path.abspath(res["effective_dir"]), os.path.abspath(seq_dir))
            with patch.dict(os.environ, {"SEQFREE_RUNS_DIR": "", "PHENOBSA_RUNS_DIR": pheno_dir}, clear=False):
                res2 = resolve_runs_dir(tmp)
                self.assertEqual(os.path.abspath(res2["effective_dir"]), os.path.abspath(pheno_dir))

    def test_launchers_exist_and_reference_seqfree(self) -> None:
        if (ROOT / "SeqFree.exe").is_file():
            debug_bat = (ROOT / "Launch_SeqFree_Debug.bat").read_text(encoding="utf-8")
            self.assertIn("SeqFree", debug_bat)
            start_en = (ROOT / "Start_in_English.cmd").read_text(encoding="utf-8")
            self.assertIn("SeqFree.exe", start_en)
            self.assertIn("SeqFree", start_en)
        else:
            start_zh_p = ROOT / "启动_SeqFree.command" if (ROOT / "启动_SeqFree.command").is_file() else ROOT / "packaging" / "macos" / "launch_seqfree.command"
            start_en_p = ROOT / "Start_SeqFree_EN.command" if (ROOT / "Start_SeqFree_EN.command").is_file() else ROOT / "packaging" / "macos" / "launch_seqfree_en.command"
            start_zh = start_zh_p.read_text(encoding="utf-8")
            self.assertIn(f"SeqFree v{app.__version__}", start_zh)
            start_en = start_en_p.read_text(encoding="utf-8")
            self.assertIn("SeqFree", start_en)


if __name__ == "__main__":
    unittest.main()
