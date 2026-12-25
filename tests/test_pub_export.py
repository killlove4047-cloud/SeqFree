from __future__ import annotations

import io
import json
import os
import tempfile
import unittest
import zipfile

from app.pub_export import build_sci_submission_bundle, sanitize_csv_cell


class PubExportTests(unittest.TestCase):
    def test_sanitize_csv_cell_prevents_formula_injection(self) -> None:
        self.assertEqual(sanitize_csv_cell("=CMD()"), "'=CMD()")
        self.assertEqual(sanitize_csv_cell("+SUM(1,2)"), "'+SUM(1,2)")
        self.assertEqual(sanitize_csv_cell("@malicious"), "'@malicious")
        self.assertEqual(sanitize_csv_cell("-cmd"), "'-cmd")
        # 负数数值应原样保留
        self.assertEqual(sanitize_csv_cell("-0.425"), "-0.425")
        self.assertEqual(sanitize_csv_cell("LOC_Os03g57940"), "LOC_Os03g57940")

    def test_bundle_generation_caching_and_api(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = os.path.join(tmp, "out")
            os.makedirs(os.path.join(out_dir, "tables"), exist_ok=True)
            os.makedirs(os.path.join(out_dir, "candidates"), exist_ok=True)
            os.makedirs(os.path.join(out_dir, "phenotype"), exist_ok=True)
            os.makedirs(os.path.join(out_dir, "multi_method"), exist_ok=True)

            with open(os.path.join(out_dir, "summary.json"), "w", encoding="utf-8") as fh:
                json.dump(
                    {
                        "parameters": {"window": 2000, "step": 100, "min_depth": 8},
                        "n_variants_kept": 120,
                        "candidate_regions": [{"chrom": "Chr3", "start": 1000, "end": 5000}],
                    },
                    fh,
                )
            with open(os.path.join(out_dir, "candidates", "candidate_regions.tsv"), "w", encoding="utf-8") as fh:
                fh.write("chrom\tstart\tend\tmax_snp_index\nChr3\t1000\t5000\t0.92\n")
            with open(os.path.join(out_dir, "candidates", "candidate_variants.tsv"), "w", encoding="utf-8") as fh:
                fh.write(
                    "chrom\tpos\tgene_id\tgene_name\timpact\teffect\thgvs_p\tsnp_index\n"
                    "Chr3\t2500\tLOC_Os03g57940\t=Hd16\tHIGH\tmissense_variant\tp.Ala331Val\t0.95\n"
                )
            with open(os.path.join(out_dir, "tables", "chrom_snp_index_summary.csv"), "w", encoding="utf-8") as fh:
                fh.write("CHROM,N_VARIANTS\nChr3,120\n")
            with open(os.path.join(out_dir, "multi_method", "consensus_regions.tsv"), "w", encoding="utf-8") as fh:
                fh.write("CHROM\tSTART\tEND\tN_METHODS\nChr3\t1000\t5000\t3\n")
            with open(os.path.join(out_dir, "phenotype", "phenotype_summary.json"), "w", encoding="utf-8") as fh:
                json.dump(
                    {
                        "trait_overview": [{"category": "heading", "label": "Heading", "label_en": "Heading & Flowering", "n_genes": 1, "n_sa_genes": 1}],
                        "cloned_gene_summary": [
                            {
                                "gene_id": "LOC_Os03g57940",
                                "symbol": "Hd16",
                                "species": "rice",
                                "best_tier": "S",
                                "best_score": 95,
                                "max_impact": "HIGH",
                                "trait_category": "Heading",
                                "phenotype_summary": "Early heading",
                            }
                        ],
                    },
                    fh,
                )

            job = {"id": "job_sci_test", "name": "Hd16_Test", "mode": "mutmap", "out_dir": out_dir, "config": {"window": 2000}}
            b1 = build_sci_submission_bundle(job, out_dir, formats=("png", "pdf", "svg"), dpi=300)
            self.assertGreater(len(b1), 1000)

            with zipfile.ZipFile(io.BytesIO(b1), "r") as zf:
                names = set(zf.namelist())
                self.assertIn("Methods_and_Legends_Template.md", names)
                self.assertIn("tables/Table_S1_Candidate_Regions.csv", names)
                self.assertIn("tables/Table_S2_Candidate_Genes.csv", names)
                self.assertIn("tables/Table_S3_Candidate_Variants.csv", names)
                self.assertIn("tables/Table_S4_Chrom_SNPindex_Summary.csv", names)
                self.assertIn("tables/Table_S5_MultiMethod_Consensus.csv", names)
                self.assertIn("tables/Table_S6_Phenotype_Correlations.csv", names)
                self.assertIn("figures/Fig4_Genotype_Phenotype_Overview.png", names)
                self.assertIn("figures/Fig4_Genotype_Phenotype_Overview.pdf", names)
                self.assertIn("figures/Fig4_Genotype_Phenotype_Overview.svg", names)

                t2_txt = zf.read("tables/Table_S2_Candidate_Genes.csv").decode("utf-8")
                self.assertIn("'=Hd16", t2_txt)
                tpl_txt = zf.read("Methods_and_Legends_Template.md").decode("utf-8")
                from app import __version__ as _ver
                self.assertIn(f"SeqFree `v{_ver}`", tpl_txt)
                self.assertIn("Hd16_Test", tpl_txt)

            # 缓存命中测试
            b2 = build_sci_submission_bundle(job, out_dir, formats=("png", "pdf", "svg"), dpi=300)
            self.assertEqual(b1, b2)

            # 直接调用 FastAPI 路由函数验证响应头与 ZIP 载荷
            import app.main as main_mod
            orig_get_job = main_mod.job_manager.get_job
            try:
                main_mod.job_manager.get_job = lambda jid: job if jid == "job_sci_test" else None
                resp = main_mod.api_export_sci_bundle("job_sci_test", formats="png,pdf", dpi=300)
                self.assertEqual(resp.status_code, 200)
                self.assertEqual(resp.media_type, "application/zip")
                self.assertIn("attachment;", resp.headers.get("content-disposition", ""))
                with zipfile.ZipFile(io.BytesIO(resp.body), "r") as zf2:
                    self.assertIn("Methods_and_Legends_Template.md", zf2.namelist())
            finally:
                main_mod.job_manager.get_job = orig_get_job

    def test_sci_bundle_passes_exact_bsa_threshold_keys(self) -> None:
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as tmp:
            out_dir = os.path.join(tmp, "out")
            os.makedirs(os.path.join(out_dir, "multi_method"), exist_ok=True)
            with open(os.path.join(out_dir, "multi_method", "multi_method_summary.json"), "w", encoding="utf-8") as fh:
                json.dump(
                    {
                        "mutmap_plus": False,
                        "thresholds": {
                            "g_prime_fdr05": 39.2639,
                            "g_prime_fdr01": 46.5182,
                            "ed4_cutoff": 0.8837,
                            "g_prime_bonferroni_fallback": True,
                        },
                        "consensus_regions": [],
                    },
                    fh,
                )
            with open(os.path.join(out_dir, "multi_method", "multi_method_windows.tsv"), "w", encoding="utf-8") as fh:
                fh.write("CHROM\tPOSI\tmean_SNPindex\tmean_p95\tmean_p99\tG_prime\tED4\nChr1\t1000000\t0.5\t0.75\t0.85\t5.0\t0.1\n")

            captured = {}

            def fake_render(out_path, win_df, cons, g05, g01, ed4, mp, dpi=300, g_thresh_is_bonferroni=False):
                captured["args"] = (g05, g01, ed4, g_thresh_is_bonferroni)
                with open(out_path, "wb") as f:
                    f.write(b"PNG_OK")

            job = {"id": "job_mm_thresh", "name": "MMThresh", "mode": "mutmap", "out_dir": out_dir, "config": {}}
            with patch("app.bsa_algorithms._render_multi_method_plot", side_effect=fake_render):
                b = build_sci_submission_bundle(job, out_dir, formats=("png",), dpi=300)
            self.assertGreater(len(b), 100)
            self.assertEqual(captured["args"], (39.2639, 46.5182, 0.8837, True))


if __name__ == "__main__":
    unittest.main()
