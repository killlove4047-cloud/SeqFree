from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import app.main as main_mod
import app.transgene_analyzer as tg_mod
from app.summary_report import CLONING_REPORT_MARKER, REPORT_LAYOUT_MARKER, build_cloning_summary_report_html
from app.transgene_elements import get_builtin_transgene_elements


class TransgeneModuleV3Tests(unittest.TestCase):
    def test_builtin_panel_has_46_annotated_elements(self) -> None:
        items = get_builtin_transgene_elements(include_sequence=True)
        self.assertEqual(len(items), 46)
        ids = set()
        for item in items:
            self.assertTrue(item.get("id"))
            self.assertTrue(item.get("name_zh"))
            self.assertTrue(item.get("annotation_zh"))
            seq = item.get("sequence") or ""
            self.assertTrue(seq)
            self.assertEqual(item.get("length_bp"), len(seq))
            self.assertTrue(set(seq) <= {"A", "C", "G", "T"})
            ids.add(item["id"])
        self.assertEqual(len(ids), 46)
        for added_id in (
            "SpCas9_MaizeOpt_zCas9",
            "CmYLCV_Promoter",
            "inTGR_gRNA_HDV_Ribozyme",
            "RUBY_Reporter",
            "AtHSP18.2_Terminator",
            "BARNASE_Suicide",
            "CMS2_ORF79_Suicide",
            "ZmAA1_Suicide",
            "ZmPG47_Promoter",
            "HvLTP2_Promoter",
            "AtAdh_Terminator",
            "OsREG2_Promoter",
            "OsNFYB1_Promoter",
            "mGFP5_His6_PlantOpt",
            "eYFP_Reporter",
            "mCherry_RFP",
            "Firefly_LUC",
            "Renilla_RLUC",
            "GUSPlus_Reporter",
            "FLAG_3xTag",
            "HA_3xTag",
            "Myc_4xTag",
            "His6_Thrombin_Tag",
            "GST_Tag",
        ):
            self.assertIn(added_id, ids)

    def test_demo_dataset_and_full_pipeline_with_insertions_and_gff3(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            demo_dir = os.path.join(tmp, "demo_tg")
            out_dir = os.path.join(tmp, "out_tg")
            cfg = tg_mod.ensure_transgene_demo_dataset(demo_dir)
            self.assertEqual(cfg["mode"], "transgene")
            self.assertEqual(len(cfg["samples"]), 4)

            summary = tg_mod.run_transgene_pipeline(cfg, out_dir=out_dir)
            self.assertEqual(summary["mode"], "transgene")
            self.assertEqual(summary["n_samples"], 4)
            self.assertGreaterEqual(summary["n_transgene_free"], 1)
            self.assertGreaterEqual(summary["n_transgene_present"], 1)
            self.assertGreaterEqual(summary["n_detected_elements"], 1)
            self.assertGreaterEqual(summary["n_insertion_loci"], 1)

            # Verify insertion locus has GFF3 gene annotation
            annotated = [ins for ins in summary["insertion_loci"] if ins.get("gene") and ins["gene"] != "-"]
            self.assertTrue(annotated, "Expected at least one insertion locus annotated with a GFF3 host gene")

            # Verify CSV/TSV/JSON/PNG outputs exist
            tg_dir = os.path.join(out_dir, "transgene")
            for fname in (
                "transgene_summary.csv",
                "transgene_summary.tsv",
                "transgene_elements_detail.csv",
                "transgene_insertions.csv",
                "transgene_summary.json",
            ):
                self.assertTrue(os.path.isfile(os.path.join(tg_dir, fname)), f"Missing {fname}")
            self.assertTrue(summary["plots"], "Expected generated PNG plots")
            for plot_name in summary["plots"]:
                self.assertTrue(os.path.isfile(os.path.join(out_dir, "plots", plot_name)))

            # Verify standalone HTML summary report
            res_payload = {
                "job": {
                    "id": "tg_demo_1",
                    "name": cfg["name"],
                    "mode": "transgene",
                    "created_at": "2026-12-20T12:00:00",
                    "duration_sec": 3.2,
                },
                "transgene": summary,
                "plots": [{"filename": p, "title": p} for p in summary["plots"]],
            }
            html_zh = build_cloning_summary_report_html(res_payload, out_dir, lang="zh")
            self.assertIn(CLONING_REPORT_MARKER, html_zh)
            self.assertIn(REPORT_LAYOUT_MARKER, html_zh)
            self.assertIn("转基因与 T-DNA 检测", html_zh)
            self.assertIn(summary["tdna_screening"][0]["sample"], html_zh)

    def test_wt_subtraction_masks_endogenous_homolog_false_positive(self) -> None:
        builtin_seqs = {"NOS_term": "A" * 200}
        vec_seqs = {"pTestVec": "G" * 500}
        host_chroms = {"Chr01"}
        # Sample and WT both have identical reads mapping to NOS_term (endogenous homolog)
        same_records = [
            {
                "qname": f"r{i}",
                "flag": 99,
                "rname": "NOS_term",
                "pos": 1 + (i % 100),
                "end": 1 + (i % 100) + 99,
                "mapq": 60,
                "cigar": "100M",
                "seq": "A" * 100,
                "rnext": "=",
                "pnext": 1,
                "tlen": 200,
                "sa": "",
            }
            for i in range(40)
        ]
        res_without_wt = tg_mod.analyze_tdna_status(
            records=same_records,
            vec_seqs=vec_seqs,
            host_chroms=host_chroms,
            builtin_seqs=builtin_seqs,
            wt_records=None,
        )
        self.assertGreater(len(res_without_wt["detected_elements"]), 0)

        res_with_wt = tg_mod.analyze_tdna_status(
            records=same_records,
            vec_seqs=vec_seqs,
            host_chroms=host_chroms,
            builtin_seqs=builtin_seqs,
            wt_records=same_records,
        )
        self.assertEqual(res_with_wt["verdict"], "PASS")
        self.assertEqual(len(res_with_wt["detected_elements"]), 0)

    def test_wsl_conda_path_preamble_and_alignment_script_resume(self) -> None:
        preamble = "\n".join(tg_mod._wsl_conda_path_preamble("mutmap"))
        self.assertIn("CONDA_ENV=mutmap", preamble)
        self.assertIn("envs/$CONDA_ENV/bin", preamble)
        self.assertIn("export PATH=", preamble)

        with tempfile.TemporaryDirectory() as tmp:
            combined_fa = os.path.join(tmp, "combined.fa")
            Path(combined_fa).write_text(">Chr01\nACGT\n", encoding="utf-8")
            tasks = [
                {
                    "key": "S001",
                    "name": "Line_01",
                    "r1_wsl": os.path.join(tmp, "Line_01_R1.fq.gz"),
                    "r2_wsl": os.path.join(tmp, "Line_01_R2.fq.gz"),
                    "out_bam_wsl": os.path.join(tmp, "Line_01.sorted.bam"),
                }
            ]
            script = tg_mod.build_transgene_alignment_script(
                combined_ref_wsl=combined_fa,
                work_dir_wsl=tmp,
                sample_jobs=tasks,
                data_type="clean",
                conda_env="mutmap",
                threads=4,
            )
            self.assertIn("CONDA_ENV=mutmap", script)
            self.assertIn("envs/$CONDA_ENV/bin", script)
            self.assertIn("minibwa", script)

    def test_fastapi_transgene_routes_and_pairing(self) -> None:
        health = main_mod.api_health()
        self.assertEqual(health["studio_version"], "3.1.0")
        self.assertIn("transgene_stages", health)

        elems = main_mod.api_transgene_elements()
        self.assertEqual(elems["count"], 46)

        fasta_resp = main_mod.api_transgene_elements_fasta()
        self.assertIn(">", fasta_resp.body.decode("utf-8"))

        paired = main_mod.api_transgene_pair_files(
            main_mod.TransgenePairFilesRequest(
                paths=[
                    "/data/RiceLineA_R1.fq.gz",
                    "/data/RiceLineA_R2.fq.gz",
                    "/data/RiceLineB.sorted.bam",
                ]
            )
        )
        self.assertEqual(len(paired["samples"]), 2)
        names = {s["name"] for s in paired["samples"]}
        self.assertIn("RiceLineA", names)
        self.assertIn("RiceLineB", names)


if __name__ == "__main__":
    unittest.main()
