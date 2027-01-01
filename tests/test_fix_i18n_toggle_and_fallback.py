from __future__ import annotations

import re
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
APP_JS = ROOT / "app" / "static" / "app.js"
GUIDE_JS = ROOT / "app" / "static" / "guide.js"
I18N_JS = ROOT / "app" / "static" / "i18n.js"
INDEX_HTML = ROOT / "app" / "static" / "index.html"
MAIN_PY = ROOT / "app" / "main.py"


class TestI18nToggleAndFallbackFixes(unittest.TestCase):
    """Verify i18n hardening, Chinese-consistent fallback, and static cache headers."""

    def test_i18n_guards_catalog_and_readystate(self) -> None:
        i18n = I18N_JS.read_text(encoding="utf-8")
        self.assertIn("window.PhenoCatalog && typeof window.PhenoCatalog === \"object\"", i18n)
        self.assertIn("Array.isArray(catalog.templates)", i18n)
        self.assertIn("Array.isArray(catalog.script)", i18n)
        self.assertIn("document.readyState === \"loading\"", i18n)
        self.assertIn("未关联 GFF3（可选 · 挂载后自动注释编码区蛋白变异与表型）", i18n)

    def test_app_fallback_defaults_to_zh_with_required_methods(self) -> None:
        app_js = APP_JS.read_text(encoding="utf-8")
        head = "\n".join(app_js.splitlines()[:45])
        self.assertIn("isEn: () => false", head)
        self.assertIn("t: (zh, _en) => zh", head)
        self.assertIn("getLang: () => \"zh\"", head)
        self.assertIn("message: (s) => s", head)
        self.assertIn("translateStringToEn: (s) => s", head)

    def test_guide_uses_optional_chaining_for_i18n(self) -> None:
        guide_js = GUIDE_JS.read_text(encoding="utf-8")
        self.assertIn("window.PhenoI18n?.isEn?.()", guide_js)
        self.assertIn("window.PhenoI18n?.toggleLang?.()", guide_js)

    def test_index_html_cache_busters_bumped(self) -> None:
        html = INDEX_HTML.read_text(encoding="utf-8")
        for asset in ("catalog.js", "i18n.js", "guide.js", "monitor.js", "app.js"):
            self.assertRegex(html, rf"/static/{re.escape(asset)}\?v=\d+\.\d+\.\d+(?:\.\d+)?")

    def test_main_py_avoids_24h_static_cache(self) -> None:
        py = MAIN_PY.read_text(encoding="utf-8")
        self.assertNotIn("max-age=86400", py)
        self.assertIn("response.status_code == 200", py)
        self.assertIn('response.headers["Cache-Control"] = "no-cache"', py)


if __name__ == "__main__":
    unittest.main()
