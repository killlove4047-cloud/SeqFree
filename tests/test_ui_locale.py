"""Offline language regression tests. Windows dialogs are mocked on all hosts."""
import json
from pathlib import Path
import re
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace

from app import win_dialog
from app.models import FileDialogRequest, MultiFileDialogRequest
from app.ui_locale import LanguagePreference, read_language, write_language
from app.wsl_installer import build_elevated_enable_wsl_script

STATIC = Path(__file__).resolve().parents[1] / "app" / "static"


class TestLocale(unittest.TestCase):
    def test_setting_round_trip(self):
        with tempfile.TemporaryDirectory() as work:
            self.assertEqual(read_language(work), "")
            for language in ("en", "zh", "en"):
                write_language(work, LanguagePreference(language=language))
                self.assertEqual(read_language(work), language)
            (Path(work) / ".ui-language").write_text("other")
            self.assertEqual(read_language(work), "")
            with self.assertRaises(ValueError):
                LanguagePreference(language="other")

    def test_dialog_defaults(self):
        self.assertEqual(FileDialogRequest().language, "zh")
        self.assertEqual(MultiFileDialogRequest(language="en").language, "en")
        with self.assertRaises(ValueError):
            FileDialogRequest(language="unknown")

    def test_native_picker(self):
        reply = SimpleNamespace(stdout="D:\\材料\\R1.fq.gz\nD:\\材料\\R2.fq.gz\n")
        with patch.object(win_dialog, "sys", SimpleNamespace(platform="win32")), \
             patch.object(win_dialog, "_win32_open_dialog", return_value=None), \
             patch.object(win_dialog.subprocess, "run", return_value=reply) as call:
            for kind in ("vcf", "fastq", "fasta", "gff", "csv", "bam", "folder"):
                win_dialog.open_native_file_dialog(kind=kind, language="en")
                script = call.call_args.args[0][-1]
                self.assertIn("Select", script)
                self.assertNotRegex(script, r"[\u4e00-\u9fff]")
                if kind != "folder":
                    before = win_dialog._FILTERS[kind].split("|")[1::2]
                    after = win_dialog._local_filter(win_dialog._FILTERS[kind], "en").split("|")[1::2]
                    self.assertEqual(before, after)
            paths=win_dialog.open_native_multi_file_dialog(language="en")
            self.assertEqual(paths, reply.stdout.splitlines())
            self.assertNotRegex(call.call_args.args[0][-1], r"[\u4e00-\u9fff]")
            win_dialog.open_native_multi_file_dialog(language="zh")
            self.assertIn("所有文件", call.call_args.args[0][-1])

    def test_setup_copy_only(self):
        args = ("C:\\Example\\post_reboot_setup_wsl.ps1", "C:\\Example\\PhenoBSA.exe")
        outputs = []
        for lang in ["zh", "en"]:
            s = build_elevated_enable_wsl_script(*args, language=lang)
            lines = [line for line in s.splitlines() if line.startswith("Write-Host")]
            self.assertEqual(len(lines), 3)
            self.assertEqual(bool(re.search(r"[\u4e00-\u9fff]", "".join(lines))), lang == "zh")
            outputs.append([line for line in s.splitlines() if line not in lines])
        self.assertEqual(*outputs)

    def test_catalog_fields(self):
        cat = (STATIC / "catalog.js").read_text(encoding="utf-8")
        data = json.loads(cat.split("window.PhenoCatalog = ", 1)[1].strip().removesuffix(";"))
        for original, translation in data["templates"]:
            self.assertEqual(sorted(map(int,re.findall(r"@(\d+)", translation))),
                             list(range(original.count("⁂"))), original)
        for label in data["labels"].values():
            self.assertNotRegex(label, r"[\u4e00-\u9fff]")
        html = (STATIC / "index.html").read_text(encoding="utf-8")
        self.assertLess(html.index("catalog.js"),html.index("i18n.js"))
        self.assertLess(html.index("i18n.js"),html.index("app.js"))

