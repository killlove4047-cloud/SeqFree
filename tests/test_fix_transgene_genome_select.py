from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INDEX_HTML = ROOT / "app" / "static" / "index.html"
APP_JS = ROOT / "app" / "static" / "app.js"


class TransgeneGenomeSelectTests(unittest.TestCase):
    def test_index_html_has_transgene_hub_button_and_full_width_pills(self) -> None:
        html = INDEX_HTML.read_text(encoding="utf-8")
        self.assertIn('id="btn-tg-open-hub"', html)
        self.assertIn('id="tg-ref-hub-pills"', html)
        # Ensure #tg-ref-hub-pills sits inside .tg-ref-hub-bar rather than cramped inside .tg-form-grid
        self.assertRegex(
            html,
            r'id="tg-ref-section"[\s\S]*?</div>\s*<div class="tg-ref-hub-bar">[\s\S]*?id="tg-ref-hub-pills"',
        )

    def test_render_tg_ref_hub_pills_uses_is_ready_and_shows_all(self) -> None:
        js = APP_JS.read_text(encoding="utf-8")
        m = re.search(
            r"function renderTgRefHubPills\(\)\s*\{[\s\S]*?\n  \}",
            js,
        )
        self.assertIsNotNone(m, "renderTgRefHubPills() not found in app.js")
        body = m.group(0)
        self.assertIn("g.is_ready", body)
        self.assertNotIn("g.installed", body)
        self.assertNotIn(".slice(0, 6)", body)
        self.assertIn("genome-quick-chip", body)
        self.assertIn('openGenomeModal("express_transgene")', body)

    def test_genome_hub_target_wiring_for_transgene(self) -> None:
        js = APP_JS.read_text(encoding="utf-8") + "\n" + (ROOT / "app" / "static" / "modules" / "genome_hub_ui.js").read_text(encoding="utf-8")
        self.assertRegex(
            js,
            r'function renderGenomeHubUI\(\)[\s\S]*?renderTgRefHubPills\(\);',
        )
        self.assertRegex(
            js,
            r'function resolveActiveGenomeTarget\(\)[\s\S]*?state\.express\.intent === "transgene"[\s\S]*?return "express_transgene";',
        )
        self.assertIn('express_transgene:', js)
        self.assertRegex(
            js,
            r'function applyGenomeToTarget\([\s\S]*?if \(target === "express_transgene"\)',
        )
        self.assertIn('$("btn-tg-open-hub")', js)


if __name__ == "__main__":
    unittest.main()
