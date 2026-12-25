from __future__ import annotations

import os
import tempfile
import unittest
from unittest import mock

import app.main as main_mod
from app.result_organizer import (
    build_analysis_report_filename,
    derive_analysis_type_token,
    organize_flat_deliverables,
)
from app.runner import JobManager


class AnalysisTypeNamingTests(unittest.TestCase):
    def test_derive_analysis_type_token_all_modes_and_out_dir_fallback(self) -> None:
        self.assertEqual(derive_analysis_type_token({"mode": "mutmap"}), "GeneCloning_MutMap")
        self.assertEqual(derive_analysis_type_token({"mode": "mutmap_plus"}), "GeneCloning_MutMapPlus")
        self.assertEqual(derive_analysis_type_token({"mode": "transgene"}), "Transgene_TDNA")
        self.assertEqual(derive_analysis_type_token({"mode": "compare"}), "VariantCompare")
        self.assertEqual(
            derive_analysis_type_token({"mode": "compare", "compare_input_mode": "two_genomes"}),
            "GenomeCompare",
        )

        with tempfile.TemporaryDirectory() as tmp:
            tg_dir = os.path.join(tmp, "tg_out")
            os.makedirs(os.path.join(tg_dir, "transgene"), exist_ok=True)
            with open(os.path.join(tg_dir, "transgene", "transgene_summary.json"), "w", encoding="utf-8") as fh:
                fh.write("{}")
            self.assertEqual(derive_analysis_type_token({}, out_dir=tg_dir), "Transgene_TDNA")

            gc_dir = os.path.join(tmp, "gc_out")
            os.makedirs(os.path.join(gc_dir, "compare"), exist_ok=True)
            with open(os.path.join(gc_dir, "compare", "genome_alignment_stats.json"), "w", encoding="utf-8") as fh:
                fh.write("{}")
            self.assertEqual(derive_analysis_type_token({}, out_dir=gc_dir), "GenomeCompare")

            vc_dir = os.path.join(tmp, "vc_out")
            os.makedirs(os.path.join(vc_dir, "compare"), exist_ok=True)
            with open(os.path.join(vc_dir, "compare", "compare_summary.json"), "w", encoding="utf-8") as fh:
                fh.write("{}")
            self.assertEqual(derive_analysis_type_token({}, out_dir=vc_dir), "VariantCompare")

    def test_job_folder_names_include_english_analysis_type(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            jm = JobManager(project_root=tmp, runs_dir=tmp)
            with mock.patch.object(jm, "_run_worker_thread", return_value=None):
                j_mut = jm.create_and_start_job({
                    "mode": "mutmap",
                    "sample2_r1": r"E:\data\CRR1224654_1.fq.gz",
                    "ref_path": r"D:\genome\Arabidopsis_TAIR10.fa",
                })
                j_plus = jm.create_and_start_job({
                    "mode": "mutmap_plus",
                    "sample2_r1": r"E:\data\SC247_1.fq.gz",
                    "ref_path": r"D:\genome\NIP_MSU7.fa",
                })
                j_vc = jm.create_and_start_job({
                    "mode": "compare",
                    "sample2_r1": r"E:\data\SRR34298248_1.fq.gz",
                    "ref_path": r"D:\genome\ZH11.fa",
                })
                j_gc = jm.create_and_start_job({
                    "mode": "compare",
                    "compare_input_mode": "two_genomes",
                    "ref_genome_path": r"D:\genome\NIP_MSU7.fa",
                    "query_genome_path": r"D:\genome\MH63RS3.fa",
                })
                j_tg = jm.create_and_start_job({
                    "mode": "transgene",
                    "ref_path": r"D:\genome\ZH11.fa",
                    "samples": [{"name": "SRR34298248_10M", "fastq_r1": r"E:\data\SRR34298248_10M_1.fq.gz", "fastq_r2": r"E:\data\SRR34298248_10M_2.fq.gz"}],
                })

            self.assertIn("_GeneCloning_MutMap_", j_mut["id"])
            self.assertIn("_GeneCloning_MutMapPlus_", j_plus["id"])
            self.assertIn("_VariantCompare_", j_vc["id"])
            self.assertIn("_GenomeCompare_", j_gc["id"])
            self.assertIn("_Transgene_TDNA_", j_tg["id"])
            self.assertTrue(j_tg["id"].startswith("Rice_SRR34298248_10M_Transgene_TDNA_"))

    def test_organize_flat_deliverables_and_report_download_headers(self) -> None:
        cases = [
            ("mutmap", None, "01_GeneCloning_MutMap_Report.html", "GeneCloning_MutMap_Report.html"),
            ("mutmap_plus", None, "01_GeneCloning_MutMapPlus_Report.html", "GeneCloning_MutMapPlus_Report.html"),
            ("transgene", None, "01_Transgene_TDNA_Report.html", "Transgene_TDNA_Report.html"),
            ("compare", None, "01_VariantCompare_Report.html", "VariantCompare_Report.html"),
            ("compare", "two_genomes", "01_GenomeCompare_Report.html", "GenomeCompare_Report.html"),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            for idx, (mode, cmp_mode, flat_name, dl_suffix) in enumerate(cases):
                job_dir = os.path.join(tmp, f"job_{idx}")
                out_dir = os.path.join(job_dir, "out")
                os.makedirs(out_dir, exist_ok=True)
                rep = os.path.join(out_dir, "report.html")
                with open(rep, "w", encoding="utf-8") as fh:
                    fh.write("<html><!-- PHENOBSA_CLONING_SUMMARY_REPORT --><!-- SEQFREE_REPORT_LAYOUT_V2 --><body>ok</body></html>")

                meta = {"mode": mode}
                if cmp_mode:
                    meta["compare_input_mode"] = cmp_mode

                res = organize_flat_deliverables(job_dir, out_dir, meta)
                self.assertIn(flat_name, res["files"])
                self.assertTrue(os.path.isfile(os.path.join(job_dir, "00_核心结果直达", flat_name)))

                job_obj = {"id": f"j_{idx}", "name": f"Rice_Sample_{idx}", "mode": mode, "out_dir": out_dir, "config": meta}
                self.assertTrue(build_analysis_report_filename(job_obj, f"j_{idx}").endswith(dl_suffix))

                orig_get_job = main_mod.job_manager.get_job
                orig_get_res = main_mod.job_manager.get_job_results
                main_mod.job_manager.get_job = lambda jid, obj=job_obj: obj
                main_mod.job_manager.get_job_results = lambda jid, obj=job_obj: {"job": obj, "summary": {}, "plots": []}
                try:
                    resp = main_mod.api_job_summary_report(f"j_{idx}", download=True, lang="zh")
                    cd = resp.headers.get("content-disposition", "")
                    self.assertIn(dl_suffix, cd)
                finally:
                    main_mod.job_manager.get_job = orig_get_job
                    main_mod.job_manager.get_job_results = orig_get_res


if __name__ == "__main__":
    unittest.main()
