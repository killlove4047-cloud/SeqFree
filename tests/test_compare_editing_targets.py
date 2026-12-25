from __future__ import annotations

import json
import os
import random
import tempfile
import unittest
from pathlib import Path

from app.compare_analyzer import run_compare_pipeline, verify_gene_editing_targets
from app.models import JobCreateRequest, UpstreamConfigRequest
from app.result_organizer import organize_flat_deliverables

ROOT = Path(__file__).resolve().parent.parent
INDEX_HTML = ROOT / "app" / "static" / "index.html"


def _revcomp(s: str) -> str:
    return s.translate(str.maketrans("ACGT", "TGCA"))[::-1]


class CompareEditingTargetsTests(unittest.TestCase):
    def test_verify_gene_editing_targets_multiplex_scenarios(self) -> None:
        rng = random.Random(20261221)
        chr1_buf = list("".join(rng.choice("ACGT") for _ in range(1500)))
        chr2_buf = list("".join(rng.choice("ACGT") for _ in range(1500)))

        # Target 1 (+ strand SpCas9 20bp + NGG) at Chr1:200..222
        sg1 = "GCTAGCTAGCTAGCTAGCTA"
        pam1 = "AGG"
        chr1_buf[199 : 199 + 23] = list(sg1 + pam1)

        # Target 2 (- strand SpCas9 20bp + NGG) at Chr1:700..722
        sg2 = "ATCGATCGATCGATCGATCG"
        pam2 = "TGG"
        chr1_buf[699 : 699 + 23] = list(_revcomp(sg2 + pam2))

        # Target 3 (5prime Cas12a TTTV + 20bp) at Chr2:300..323
        pam3 = "TTTC"
        sg3 = "AAACCCGGGTTTAAACCCGG"
        chr2_buf[299 : 299 + 24] = list(pam3 + sg3)

        with tempfile.TemporaryDirectory() as tmp:
            ref_fa = os.path.join(tmp, "ref.fa")
            Path(ref_fa).write_text(
                f">Chr1\n{''.join(chr1_buf)}\n>Chr2\n{''.join(chr2_buf)}\n",
                encoding="utf-8",
            )

            clean_variants = [
                {
                    "chrom": "Chr1",
                    "pos": 216,
                    "ref": "TA",
                    "alt": "T",
                    "zygosity": "hom",
                    "target_af": 0.96,
                    "impact": "HIGH",
                    "effect": "frameshift_variant",
                },
                {
                    "chrom": "Chr1",
                    "pos": 706,
                    "ref": "C",
                    "alt": "T",
                    "zygosity": "het",
                    "target_af": 0.48,
                    "impact": "MODERATE",
                    "effect": "missense_variant",
                },
                {
                    "chrom": "Chr2",
                    "pos": 510,
                    "ref": "G",
                    "alt": "A",
                    "zygosity": "hom",
                    "target_af": 1.0,
                    "impact": "HIGH",
                    "effect": "stop_gained",
                },
            ]

            targets = [
                {"name": "OsDEP1_sg1", "sgrna": sg1, "pam": "NGG", "pam_side": "3prime", "window_bp": 20},
                {"name": "OsGS3_sg2", "sgrna": sg2, "pam": "NGG", "pam_side": "3prime", "window_bp": 20},
                {"name": "OsWx_Cas12a", "sgrna": sg3, "pam": "TTTV", "pam_side": "5prime", "window_bp": 20},
                {"name": "Explicit_Locus", "sgrna": "", "pam": "", "locus": "Chr2:500-523", "window_bp": 15},
                {"name": "Missing_Target", "sgrna": "GGGGGGGGGGGGTTTTTTTT", "pam": "NGG", "pam_side": "3prime", "window_bp": 20},
            ]

            res = verify_gene_editing_targets(targets, clean_variants, ref_path=ref_fa)
            self.assertTrue(res["enabled"])
            self.assertEqual(res["n_targets"], 5)
            self.assertEqual(res["n_edited_hom"], 2)
            self.assertEqual(res["n_edited_het"], 1)
            self.assertEqual(res["n_unedited"], 1)
            self.assertEqual(res["n_not_found"], 1)

            by_name = {t["name"]: t for t in res["targets"]}
            self.assertEqual(by_name["OsDEP1_sg1"]["status"], "EDITED_HOM")
            self.assertTrue(by_name["OsDEP1_sg1"]["has_lof_or_frameshift"])
            self.assertEqual(by_name["OsDEP1_sg1"]["strand"], "+")
            self.assertEqual(by_name["OsGS3_sg2"]["status"], "EDITED_HET")
            self.assertEqual(by_name["OsGS3_sg2"]["strand"], "-")
            self.assertEqual(by_name["OsWx_Cas12a"]["status"], "UNEDITED")
            self.assertEqual(by_name["Explicit_Locus"]["status"], "EDITED_HOM")
            self.assertEqual(by_name["Missing_Target"]["status"], "TARGET_NOT_FOUND")

    def test_compare_pipeline_writes_editing_csv_and_flat_deliverable(self) -> None:
        rng = random.Random(99)
        chr1_buf = list("".join(rng.choice("ACGT") for _ in range(800)))
        sg = "GCTAGCTAGCTAGCTAGCTA"
        chr1_buf[99:122] = list(sg + "AGG")
        chr1_seq = "".join(chr1_buf)

        with tempfile.TemporaryDirectory() as tmp:
            ref_fa = os.path.join(tmp, "ref.fa")
            vcf_p = os.path.join(tmp, "edit.vcf")
            job_dir = os.path.join(tmp, "job")
            out_dir = os.path.join(job_dir, "out")
            os.makedirs(out_dir, exist_ok=True)
            Path(ref_fa).write_text(f">Chr1\n{chr1_seq}\n", encoding="utf-8")

            vcf_lines = [
                "##fileformat=VCFv4.2",
                "##contig=<ID=Chr1,length=800>",
                '##FORMAT=<ID=GT,Number=1,Type=String,Description="Genotype">',
                '##FORMAT=<ID=DP,Number=1,Type=Integer,Description="Depth">',
                '##FORMAT=<ID=AD,Number=R,Type=Integer,Description="Allelic depths">',
                "#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\tFORMAT\tWT\tEditedLine",
                f"Chr1\t116\t.\t{chr1_seq[115:117]}\t{chr1_seq[115]}\t99\tPASS\t.\tGT:DP:AD\t0/0:30:30,0\t1/1:30:0,30",
            ]
            Path(vcf_p).write_text("\n".join(vcf_lines) + "\n", encoding="utf-8")

            cfg = {
                "mode": "compare",
                "compare_input_mode": "joint_vcf",
                "vcf_path": vcf_p,
                "ref_path": ref_fa,
                "sample1_index": 0,
                "sample2_index": 1,
                "sample1_name": "WT",
                "sample2_name": "EditedLine",
                "compare_min_depth": 5,
                "compare_min_qual": 20.0,
                "compare_min_alt_af": 0.2,
                "include_indel": True,
                "editing_targets": [
                    {"name": "Target_A", "sgrna": sg, "pam": "NGG", "pam_side": "3prime", "window_bp": 20}
                ],
                "out_format": "png",
                "dpi": 120,
            }
            payload = run_compare_pipeline(cfg, out_dir=out_dir)
            self.assertIsNotNone(payload.get("editing_verification"))
            self.assertEqual(payload["editing_verification"]["n_edited_hom"], 1)
            self.assertTrue(os.path.isfile(os.path.join(out_dir, "compare", "editing_targets_summary.csv")))
            self.assertTrue(os.path.isfile(os.path.join(out_dir, "compare", "editing_targets_summary.tsv")))

            with open(os.path.join(out_dir, "compare", "compare_summary.json"), encoding="utf-8") as fh:
                saved = json.load(fh)
            self.assertEqual(saved["editing_verification"]["targets"][0]["status"], "EDITED_HOM")

            flat = organize_flat_deliverables(job_dir, out_dir, cfg)
            self.assertIn("12b_基因编辑靶点验证表.csv", flat["files"])
            self.assertTrue(os.path.isfile(os.path.join(job_dir, "00_核心结果直达", "12b_基因编辑靶点验证表.csv")))

    def test_models_and_html_support_compare_editing_targets(self) -> None:
        html = INDEX_HTML.read_text(encoding="utf-8")
        self.assertIn('id="step-card-compare-targets"', html)
        self.assertIn('id="btn-cmp-add-target"', html)
        self.assertIn('id="cmp-editing-panel"', html)
        self.assertLess(html.index('id="cmp-editing-panel"'), html.index('class="kpi-grid kpi-compact"'))

        from app.summary_report import build_cloning_summary_report_html

        with tempfile.TemporaryDirectory() as rep_tmp:
            rep_html = build_cloning_summary_report_html(
                {
                    "job": {"id": "cmp_ed_1", "name": "EditCheck", "mode": "compare"},
                    "compare": {
                        "kpi": {"n_variants": 12, "n_snps": 10, "n_indels": 2, "n_mutated_genes": 3, "n_coding_genes": 2, "n_high_variants": 1, "n_high_genes": 1, "n_moderate_variants": 1, "n_hom": 8, "n_het": 4},
                        "editing_verification": {
                            "enabled": True,
                            "n_targets": 2,
                            "n_edited": 1,
                            "n_edited_hom": 1,
                            "n_edited_het": 0,
                            "n_unedited": 1,
                            "n_not_found": 0,
                            "targets": [
                                {"name": "OsDEP1_sg1", "sgrna": "GCTAGCTAGCTAGCTAGCTA", "pam": "NGG", "status": "EDITED_HOM", "status_label": "纯合/双等位编辑成功", "chrom": "Chr1", "start": 200, "end": 222, "strand": "+", "n_variants": 1, "variants_summary": "Chr1:216 TA>T"},
                            ],
                        },
                    },
                    "plots": [],
                },
                rep_tmp,
                lang="zh",
            )
            self.assertIn('id="sec-editing-targets"', rep_html)
            self.assertIn("基因编辑靶点验证完成", rep_html)
            self.assertLess(rep_html.index('id="sec-editing-targets"'), rep_html.index('id="sec-genes"'))

        req_job = JobCreateRequest(
            mode="compare",
            vcf_path="a.vcf",
            editing_targets=[{"name": "sg1", "sgrna": "GCTAGCTAGCTAGCTAGCTA", "pam": "NGG"}],
        )
        self.assertEqual(len(req_job.editing_targets), 1)

        req_up = UpstreamConfigRequest(
            mode="compare",
            ref_path="ref.fa",
            sample2_r1="r1.fq.gz",
            sample2_r2="r2.fq.gz",
            editing_targets=[{"name": "sg1", "sgrna": "GCTAGCTAGCTAGCTAGCTA", "pam": "NGG"}],
        )
        self.assertEqual(len(req_up.editing_targets), 1)


if __name__ == "__main__":
    unittest.main()
