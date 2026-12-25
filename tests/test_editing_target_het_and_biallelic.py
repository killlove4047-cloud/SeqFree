# -*- coding: utf-8 -*-
"""基因编辑靶点检测中杂合、双等位复合杂合（1/2）与低频嵌合救回回归测试。"""

from __future__ import annotations

import os
import tempfile
import unittest

from app.compare_analyzer import _classify_pair_all, run_compare_pipeline
from app.upstream_pipeline import generate_upstream_bundle


def _write_fa(path: str, chrom: str, seq: str) -> None:
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(f">{chrom}\n{seq}\n")


def _write_vcf(path: str, lines: list[str], samples: tuple[str, ...] = ("WT", "MUT")) -> None:
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("##fileformat=VCFv4.2\n")
        fh.write("##FORMAT=<ID=GT,Number=1,Type=String,Description=\"Genotype\">\n")
        fh.write("##FORMAT=<ID=DP,Number=1,Type=Integer,Description=\"Depth\">\n")
        fh.write("##FORMAT=<ID=AD,Number=R,Type=Integer,Description=\"Allelic Depth\">\n")
        fh.write("#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\tFORMAT\t" + "\t".join(samples) + "\n")
        for ln in lines:
            fh.write(ln + "\n")


class TestEditingTargetHetAndBiallelic(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name
        # 500 bp 模拟参考序列，在第 101-123 bp 放置靶点（20bp sgRNA + TGG PAM）
        self.sgrna = "ACGTACGTACGTACGTACGT"
        self.pam = "TGG"
        self.seq = ("A" * 100) + self.sgrna + self.pam + ("C" * 377)
        self.fa = os.path.join(self.dir, "ref.fa")
        _write_fa(self.fa, "Chr1", self.seq)
        self.target = {
            "name": "T1",
            "sgrna": self.sgrna,
            "pam": "NGG",
            "pam_side": "3prime",
            "window_bp": 20,
        }

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _run_case(self, vcf_lines: list[str], **extra_cfg):
        vcf = os.path.join(self.dir, "in.vcf")
        _write_vcf(vcf, vcf_lines)
        out = os.path.join(self.dir, "out_" + str(abs(hash(tuple(vcf_lines))) % 100000))
        cfg = {
            "compare_input_mode": "joint_vcf",
            "vcf_path": vcf,
            "ref_path": self.fa,
            "sample1_index": 0,
            "sample2_index": 1,
            "editing_targets": [self.target],
            "compare_min_depth": 5,
            "compare_min_qual": 20.0,
            "compare_min_alt_af": 0.2,
            "compare_wt_max_alt_af": 0.1,
            "compare_zygosity": "all",
            "include_indel": True,
        }
        cfg.update(extra_cfg)
        return run_compare_pipeline(cfg, out)

    def test_classify_pair_all_splits_biallelic_het(self) -> None:
        res = _classify_pair_all([0, 0], [1, 2], ["A", "ATT"])
        self.assertEqual(len(res), 2)
        self.assertEqual([r[0] for r in res], ["biallelic_het", "biallelic_het"])
        self.assertEqual([r[2] for r in res], ["A", "ATT"])
        self.assertEqual([r[3] for r in res], ["het", "het"])

    def test_simple_het_edit_detected_as_edited_het(self) -> None:
        sm = self._run_case([
            "Chr1\t118\t.\tC\tT\t60\tPASS\t.\tGT:DP:AD\t0/0:20:20,0\t0/1:20:10,10",
        ])
        ev = sm["editing_verification"]
        self.assertEqual(ev["n_edited"], 1)
        self.assertEqual(ev["n_edited_het"], 1)
        self.assertEqual(ev["targets"][0]["status"], "EDITED_HET")

    def test_biallelic_compound_het_1_2_detected_as_edited_hom(self) -> None:
        sm = self._run_case([
            "Chr1\t118\t.\tCG\tC,CGG\t90\tPASS\t.\tGT:DP:AD\t0/0:20:20,0,0\t1/2:20:0,10,10",
        ])
        ev = sm["editing_verification"]
        self.assertEqual(ev["n_edited"], 1)
        self.assertEqual(ev["n_edited_hom"], 1)
        t0 = ev["targets"][0]
        self.assertEqual(t0["status"], "EDITED_HOM")
        self.assertEqual(t0["n_variants"], 2)
        self.assertIn("CG>C", t0["variants_summary"])
        self.assertIn("CG>CGG", t0["variants_summary"])

    def test_hom_only_filter_still_rescues_target_het_without_polluting_global(self) -> None:
        sm = self._run_case(
            [
                # 靶点外杂合：应被 hom_only 滤除
                "Chr1\t300\t.\tC\tT\t60\tPASS\t.\tGT:DP:AD\t0/0:20:20,0\t0/1:20:10,10",
                # 靶点内杂合：全基因组不计入，但靶点验证独立通道救回
                "Chr1\t118\t.\tC\tT\t60\tPASS\t.\tGT:DP:AD\t0/0:20:20,0\t0/1:20:10,10",
            ],
            compare_zygosity="hom_only",
        )
        self.assertEqual(sm["kpi"]["n_variants"], 0)
        ev = sm["editing_verification"]
        self.assertEqual(ev["n_edited_het"], 1)
        self.assertEqual(ev["n_rescued_variants"], 1)
        self.assertEqual(ev["targets"][0]["status"], "EDITED_HET")
        self.assertIn("低频/杂合救回", ev["targets"][0]["variants_summary"])

    def test_low_af_chimeric_and_low_depth_het_rescued(self) -> None:
        # 低频嵌合：AF=3/25=0.12, QUAL=15
        sm1 = self._run_case([
            "Chr1\t118\t.\tC\tT\t15\tPASS\t.\tGT:DP:AD\t0/0:25:25,0\t0/1:25:22,3",
        ])
        self.assertEqual(sm1["kpi"]["n_variants"], 0)
        self.assertEqual(sm1["editing_verification"]["targets"][0]["status"], "EDITED_HET")
        self.assertEqual(sm1["editing_verification"]["n_rescued_variants"], 1)

        # 低深度杂合：DP=3, AD=1,2, QUAL=14
        sm2 = self._run_case([
            "Chr1\t118\t.\tC\tT\t14\tPASS\t.\tGT:DP:AD\t0/0:10:10,0\t0/1:3:1,2",
        ])
        self.assertEqual(sm2["kpi"]["n_variants"], 0)
        self.assertEqual(sm2["editing_verification"]["targets"][0]["status"], "EDITED_HET")

    def test_single_read_noise_remains_unedited(self) -> None:
        sm = self._run_case([
            "Chr1\t118\t.\tC\tT\t12\tPASS\t.\tGT:DP:AD\t0/0:20:20,0\t0/1:20:19,1",
        ])
        self.assertEqual(sm["editing_verification"]["targets"][0]["status"], "UNEDITED")

    def test_upstream_bundle_multiallelic_flag(self) -> None:
        r1 = os.path.join(self.dir, "s1_1.fq.gz")
        r2 = os.path.join(self.dir, "s1_2.fq.gz")
        s2_r1 = os.path.join(self.dir, "s2_1.fq.gz")
        s2_r2 = os.path.join(self.dir, "s2_2.fq.gz")
        for p in (r1, r2, s2_r1, s2_r2):
            with open(p, "wb") as fh:
                fh.write(b"")

        base_cfg = {
            "ref_path": self.fa,
            "sample1_r1": r1,
            "sample1_r2": r2,
            "sample2_r1": s2_r1,
            "sample2_r2": s2_r2,
            "data_type": "clean",
            "run_fastp": False,
        }
        cmp_bundle = generate_upstream_bundle(
            os.path.join(self.dir, "sc_cmp"),
            {**base_cfg, "mode": "compare"},
        )
        self.assertIn('ALLOW_MULTIALLELIC="true"', cmp_bundle["script_content"])
        self.assertIn('alt_expr="N_ALT>=1"', cmp_bundle["script_content"])
        self.assertIn("MPILEUP_MAX_DEPTH ALLOW_MULTIALLELIC N_CHUNKS", cmp_bundle["script_content"])
        self.assertIn('${ALLOW_MULTIALLELIC:-false}', cmp_bundle["script_content"])

        mm_bundle = generate_upstream_bundle(
            os.path.join(self.dir, "sc_mm"),
            {**base_cfg, "mode": "mutmap"},
        )
        self.assertIn('ALLOW_MULTIALLELIC="false"', mm_bundle["script_content"])
        self.assertIn('alt_expr="N_ALT==1"', mm_bundle["script_content"])


if __name__ == "__main__":
    unittest.main()
