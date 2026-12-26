from __future__ import annotations

import unittest
from pathlib import Path

from app import __version__
from app.summary_report import _build_transgene_summary_html

ROOT = Path(__file__).resolve().parents[1]


class VersionDisplayConsistencyTests(unittest.TestCase):
    def test_app_js_uses_studio_version_only(self) -> None:
        app_js = (ROOT / "app" / "static" / "app.js").read_text(encoding="utf-8")
        self.assertIn('$("env-badge").textContent = `v${h.studio_version}`;', app_js)
        self.assertNotIn("MutMap v${h.mutmap_version}", app_js)
        self.assertIn('$("home-stat-version").textContent = `v${health.studio_version}`;', app_js)
        self.assertNotIn('$("home-stat-version").textContent = `v${health.mutmap_version}`;', app_js)
        self.assertNotIn("v3.0 智能自动调参预设", app_js)

    def test_index_html_and_guide_js_remove_stale_v30_labels(self) -> None:
        html = (ROOT / "app" / "static" / "index.html").read_text(encoding="utf-8")
        self.assertIn('<span id="env-badge" class="brand-sub" data-i18n-skip="1">v3.1.1</span>', html)
        self.assertNotIn('<span class="mip-new-badge" data-i18n-skip="1">v3.0</span>', html)
        self.assertNotIn("v3.0 自动调参", html)
        self.assertNotIn("启用 v3.0 智能自动调参", html)
        self.assertIn("<span>软件版本</span>", html)

        guide_js = (ROOT / "app" / "static" / "guide.js").read_text(encoding="utf-8")
        self.assertNotIn("SeqFree 3.0", guide_js)

    def test_transgene_report_footer_uses_dynamic_studio_version(self) -> None:
        res = {"job": {"id": "tg-ver", "name": "Demo"}, "transgene": {}}
        zh_html = _build_transgene_summary_html(res, "", "zh")
        en_html = _build_transgene_summary_html(res, "", "en")
        self.assertIn(f"SeqFree v{__version__}", zh_html)
        self.assertIn(f"SeqFree v{__version__}", en_html)
        self.assertNotIn("SeqFree 3.0.0", zh_html)
        self.assertNotIn("SeqFree 3.0.0", en_html)

    def test_docs_do_not_reference_old_300_packages(self) -> None:
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertNotIn("SeqFree-Windows-Portable-3.0.0.zip", readme)
        self.assertNotIn("SeqFree-macOS-3.0.0.zip", readme)
        self.assertNotIn(r"F:\SeqFree-3.0.0", readme)

        zh_path = ROOT / "使用说明.txt" if (ROOT / "使用说明.txt").is_file() else ROOT / "docs" / "zh-CN" / "USER_GUIDE_WINDOWS.txt"
        zh_guide = zh_path.read_text(encoding="utf-8")
        self.assertNotIn("3.0.0 核心升级", zh_guide)


if __name__ == "__main__":
    unittest.main()
