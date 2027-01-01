from __future__ import annotations

import re
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
APP_JS = ROOT / "app" / "static" / "app.js"
WORKER_PY = ROOT / "app" / "worker.py"
STYLES_CSS = ROOT / "app" / "static" / "styles.css"
I18N_JS = ROOT / "app" / "static" / "i18n.js"
INDEX_HTML = ROOT / "app" / "static" / "index.html"


class TestQAAudit1322Fixes(unittest.TestCase):
    """验证 v1.3.22 全流程质检发现的 P0/P1/P2 问题已彻底修复。"""

    def test_job_display_dir_is_top_level_in_iife(self) -> None:
        js = APP_JS.read_text(encoding="utf-8")
        self.assertRegex(js, r"(?m)^  function jobDisplayDir\(job\) \{")
        self.assertNotRegex(js, r"(?m)^    function jobDisplayDir\(job\) \{")

    def test_worker_organizes_flat_deliverables_in_compare_and_mutmap(self) -> None:
        py = WORKER_PY.read_text(encoding="utf-8")
        calls = re.findall(r"organize_flat_deliverables\(job_dir,\s*out_dir,\s*cfg\)", py)
        self.assertGreaterEqual(len(calls), 2, "compare、mutmap 及 transgene 分支都应调用 organize_flat_deliverables")

    def test_history_drawer_and_modal_zindex_above_header_and_checklist(self) -> None:
        css = STYLES_CSS.read_text(encoding="utf-8")
        m_back = re.search(r"\.drawer-backdrop\s*\{[^}]*z-index:\s*(\d+)", css, re.S)
        m_draw = re.search(r"\.history-drawer\s*\{[^}]*z-index:\s*(\d+)", css, re.S)
        m_modal = re.search(r"\.genome-modal\s*\{[^}]*z-index:\s*(\d+)", css, re.S)
        self.assertIsNotNone(m_back)
        self.assertIsNotNone(m_draw)
        self.assertIsNotNone(m_modal)
        self.assertGreaterEqual(int(m_back.group(1)), 900)
        self.assertGreaterEqual(int(m_draw.group(1)), 910)
        self.assertGreaterEqual(int(m_modal.group(1)), 950)

    def test_i18n_covers_en_leftovers_and_cache_busters_updated(self) -> None:
        i18n = I18N_JS.read_text(encoding="utf-8")
        self.assertIn("水稻 93-11 (RiceRC)", i18n)
        self.assertIn("点击图片可高清放大预览，或一键导出 300 DPI / PDF / SVG 投稿级原图", i18n)
        self.assertIn(r"(\d+(?:\.\d+)?)\s*秒", i18n)

        html = INDEX_HTML.read_text(encoding="utf-8")
        self.assertRegex(html, r"/static/styles\.css\?v=\d+\.\d+\.\d+(?:\.\d+)?")
        self.assertRegex(html, r"/static/i18n\.js\?v=\d+\.\d+\.\d+(?:\.\d+)?")
        self.assertRegex(html, r"/static/app\.js\?v=\d+\.\d+\.\d+(?:\.\d+)?")


if __name__ == "__main__":
    unittest.main()
