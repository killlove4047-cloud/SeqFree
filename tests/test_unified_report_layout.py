from __future__ import annotations

import pathlib
import tempfile
import unittest

from app.summary_report import (
    CLONING_REPORT_MARKER,
    REPORT_LAYOUT_MARKER,
    build_cloning_summary_report_html,
)

ROOT = pathlib.Path(__file__).resolve().parents[1]


class UnifiedReportLayoutTests(unittest.TestCase):
    def test_mutmap_report_uses_unified_results_center_layout(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            res = {
                "job": {
                    "id": "mm_1",
                    "name": "Rice_MutMap_Demo",
                    "mode": "mutmap",
                    "created_at": "2026-12-20T09:00:00",
                    "duration_sec": 95,
                },
                "summary": {"n_variants_kept": 1200, "n_windows": 450},
                "filter_summary": {"kept_variants": 1200, "kept_snps": 1000, "kept_indels": 200, "total_vcf_records": 5000},
                "candidate_regions": [],
                "candidate_variants": [],
            }
            html_zh = build_cloning_summary_report_html(res, td, lang="zh")
            self.assertIn(CLONING_REPORT_MARKER, html_zh)
            self.assertIn(REPORT_LAYOUT_MARKER, html_zh)
            for cls in (
                'class="results-header"',
                'class="output-dir-banner"',
                'class="kpi-grid"',
                'class="verdict-banner"',
                'class="mode-pill teal"',
                'id="btn-copy-dir"',
            ):
                self.assertIn(cls, html_zh)
            self.assertIn("标准 MutMap", html_zh)

    def test_two_genomes_report_alignment_strip_and_purple_badge(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            res = {
                "job": {
                    "id": "tg_1",
                    "name": "R498_vs_NIP",
                    "mode": "compare",
                    "config": {"compare_input_mode": "two_genomes"},
                    "created_at": "2026-12-20T09:30:00",
                },
                "compare": {
                    "input_mode": "two_genomes",
                    "wt_sample_name": "NIP",
                    "target_sample_name": "R498",
                    "kpi": {
                        "n_variants": 24000,
                        "n_snps": 21000,
                        "n_indels": 3000,
                        "n_mutated_genes": 320,
                        "n_coding_genes": 88,
                        "n_high_variants": 12,
                        "n_high_genes": 9,
                        "n_moderate_variants": 140,
                        "n_hom": 24000,
                        "n_het": 0,
                    },
                    "genome_alignment": {
                        "engine": "minimap2_wsl",
                        "preset": "asm5",
                        "coverage_pct": 94.6,
                        "identity_pct": 99.1,
                        "n_blocks": 1280,
                        "n_svs": 42,
                    },
                },
            }
            html_zh = build_cloning_summary_report_html(res, td, lang="zh")
            self.assertIn("双基因组序列对比", html_zh)
            self.assertIn('class="mode-pill purple"', html_zh)
            self.assertIn('class="two-genome-strip"', html_zh)
            self.assertIn("94.6%", html_zh)
            self.assertIn("99.1%", html_zh)
            self.assertIn("SV 42", html_zh)

            html_en = build_cloning_summary_report_html(res, td, lang="en")
            self.assertIn("Two-Genome Comparison", html_en)
            self.assertIn("Two-genome synteny diff (NIP vs R498)", html_en)

    def test_results_center_preview_report_link_present(self) -> None:
        html = (ROOT / "app" / "static" / "index.html").read_text(encoding="utf-8")
        app_js = (ROOT / "app" / "static" / "app.js").read_text(encoding="utf-8")
        self.assertIn('id="btn-preview-report"', html)
        self.assertIn('btn-preview-report', app_js)
        self.assertIn('summary_report_url', app_js)


if __name__ == "__main__":
    unittest.main()
