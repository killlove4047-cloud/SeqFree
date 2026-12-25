from __future__ import annotations

import base64
import os
import pathlib
import tempfile
import unittest

from app.summary_report import _collect_plots, build_cloning_summary_report_html

ROOT = pathlib.Path(__file__).resolve().parents[1]

# Minimal valid 1x1 transparent PNG
_ONE_PX_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII="
)


class NonMutMapResultsIsolationTests(unittest.TestCase):
    def test_app_js_clears_mutmap_dom_synchronously_before_first_await(self) -> None:
        import re as _re
        app_js = (ROOT / "app" / "static" / "app.js").read_text(encoding="utf-8")
        start = app_js.index("async function renderBriefTab(res, opts = {})")
        next_fn = app_js.index("const briefProteinAnnotations", start)
        body = app_js[start:next_fn]

        # 全量分页重构后 renderBriefTab 优先同步清理旧视图再调异步分页函数（跳过注释行中的 await 字样）
        m_await = _re.search(r"(?m)^(?!\s*//).*\bawait\s+", body)
        sync_head = body[: m_await.start()] if m_await else body

        for token in (
            "syncResultModeLabels(res)",
            "isMutMapPlot",
            "brief-plot-mode-tabs",
            "brief-plot-export-dropdown",
            "brief-plot-title",
            "brief-regions-card",
            "brief-verdict-title",
            "brief-genes-title",
        ):
            self.assertIn(token, sync_head, f"Expected {token} synchronously before first await in renderBriefTab")

    def test_app_js_mode_labels_and_stale_tab_clearing(self) -> None:
        app_js = (ROOT / "app" / "static" / "app.js").read_text(encoding="utf-8")
        mod_dir = ROOT / "app" / "static" / "modules"
        all_js = app_js + "\n" + "\n".join(p.read_text(encoding="utf-8") for p in sorted(mod_dir.glob("*.js")))
        self.assertIn("function syncResultModeLabels(res)", all_js)
        self.assertIn("双基因组对比总览", all_js)
        self.assertIn("差异对比总览", all_js)
        self.assertIn("jobCfg.ref_path || jobCfg.genome_a_path", all_js)
        self.assertIn('$("primer-chrom").value = "";', all_js)
        self.assertIn("正在加载突变基因列表…", all_js)
        self.assertIn("正在加载变异-表型关联记录…", all_js)

    def test_summary_report_excludes_stray_mutmap_plots_in_compare_mode(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            plots_dir = os.path.join(td, "plots")
            os.makedirs(plots_dir, exist_ok=True)
            for fn in ("snp_index_manhattan.png", "multi_method_comparison.png", "compare_chrom_distribution.png"):
                with open(os.path.join(plots_dir, fn), "wb") as fh:
                    fh.write(_ONE_PX_PNG)

            res = {
                "job": {
                    "id": "cmp_2g",
                    "name": "Rice_R498_vs_NIP",
                    "mode": "compare",
                    "created_at": "2026-12-20T08:22:00",
                    "duration_sec": 300,
                    "config": {
                        "compare_input_mode": "two_genomes",
                        "genome_a_name": "NIP",
                        "genome_b_name": "R498",
                    },
                },
                "compare": {
                    "input_mode": "two_genomes",
                    "wt_sample_name": "NIP",
                    "target_sample_name": "R498",
                    "kpi": {
                        "n_variants": 2666654,
                        "n_snps": 2294253,
                        "n_indels": 372401,
                        "n_mutated_genes": 45874,
                        "n_coding_genes": 32282,
                        "n_high_variants": 23560,
                        "n_high_genes": 11736,
                        "n_moderate_variants": 206584,
                        "n_hom": 2666654,
                        "n_het": 0,
                    },
                    "genome_alignment": {
                        "engine": "minimap2",
                        "preset": "asm5",
                        "coverage_pct": 92.5,
                        "identity_pct": 98.4,
                        "n_blocks": 1200,
                        "n_svs": 42,
                    },
                },
                "plots": [
                    {"filename": "snp_index_manhattan.png", "title": "全基因组曼哈顿图"},
                    {"filename": "compare_chrom_distribution.png", "title": "全染色体差异分布图"},
                ],
            }

            collected = _collect_plots(res, td, is_cmp=True, lang="zh")
            self.assertEqual([p["filename"] for p in collected], ["compare_chrom_distribution.png"])

            html_zh = build_cloning_summary_report_html(res, td, lang="zh")
            self.assertIn("SeqFree Comparison Report", html_zh)
            self.assertIn("compare_chrom_distribution.png", html_zh)
            self.assertNotIn("snp_index_manhattan.png", html_zh)
            self.assertNotIn("multi_method_comparison.png", html_zh)
            self.assertNotIn('id="sec-intervals"', html_zh)
            self.assertIn("变异统计", html_zh)

    def test_summary_report_omits_sec_plot_when_compare_has_only_stray_mutmap_plots(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            plots_dir = os.path.join(td, "plots")
            os.makedirs(plots_dir, exist_ok=True)
            with open(os.path.join(plots_dir, "snp_index.png"), "wb") as fh:
                fh.write(_ONE_PX_PNG)

            res = {
                "job": {
                    "id": "cmp_no_plot",
                    "name": "Compare_Only_Stray_Plot",
                    "mode": "compare",
                    "created_at": "2026-12-20T09:00:00",
                    "duration_sec": 60,
                },
                "compare": {
                    "input_mode": "two_vcf",
                    "wt_sample_name": "WT",
                    "target_sample_name": "Mut",
                    "kpi": {
                        "n_variants": 100,
                        "n_snps": 80,
                        "n_indels": 20,
                        "n_mutated_genes": 10,
                        "n_coding_genes": 5,
                        "n_high_variants": 2,
                        "n_high_genes": 2,
                        "n_moderate_variants": 3,
                        "n_hom": 90,
                        "n_het": 10,
                    },
                },
                "plots": [{"filename": "snp_index.png", "title": "分染色体 SNP-index 分布图"}],
            }

            html_zh = build_cloning_summary_report_html(res, td, lang="zh")
            self.assertNotIn('id="sec-plot"', html_zh)
            self.assertNotIn("SNP-index 定位图", html_zh)
