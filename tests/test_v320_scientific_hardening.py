# -*- coding: utf-8 -*-
"""SeqFree v3.2.0 科学严谨性全面加固回归测试（SW-2 / SW-3 / SW-4 / SW-5）。"""

from __future__ import annotations

import os
import random
import tempfile
import unittest

import numpy as np

from app.compare_analyzer import run_compare_pipeline, verify_gene_editing_targets
from app.genome_compare import _align_genomes_python_native, _left_normalize_indel
from app.transgene_analyzer import analyze_tdna_status, compute_panel_sequence_overlaps


def _write_fa(path: str, seqs: dict[str, str]) -> None:
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        for cid, s in seqs.items():
            fh.write(f">{cid}\n{s}\n")


def _write_vcf(path: str, lines: list[str], samples: tuple[str, ...] = ("WT", "MUT")) -> None:
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("##fileformat=VCFv4.2\n")
        fh.write("##FORMAT=<ID=GT,Number=1,Type=String,Description=\"Genotype\">\n")
        fh.write("##FORMAT=<ID=DP,Number=1,Type=Integer,Description=\"Depth\">\n")
        fh.write("##FORMAT=<ID=AD,Number=R,Type=Integer,Description=\"Allelic Depth\">\n")
        fh.write("#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\tFORMAT\t" + "\t".join(samples) + "\n")
        for ln in lines:
            fh.write(ln + "\n")


class TestV320ScientificHardening(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name
        self.sgrna = "ACGTACGTACGTACGTACGT"
        self.pam = "TGG"
        # sgRNA+PAM 位于 Chr1:101-123 (+), cut_pos = 118
        self.seq = ("A" * 100) + self.sgrna + self.pam + ("C" * 377)
        self.fa = os.path.join(self.dir, "ref.fa")
        _write_fa(self.fa, {"Chr1": self.seq})
        self.target = {
            "name": "T1",
            "sgrna": self.sgrna,
            "pam": "NGG",
            "pam_side": "3prime",
            "window_bp": 20,
        }

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _run_w3(self, vcf_lines: list[str], **extra_cfg):
        vcf = os.path.join(self.dir, f"w3_{abs(hash((tuple(vcf_lines), tuple(sorted(extra_cfg.keys()))))) % 100000}.vcf")
        _write_vcf(vcf, vcf_lines)
        out = vcf + "_out"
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

    # ---------- SW-2: 封堵全部 5 个 W3 审稿合成反例 ----------

    def test_sw2_single_alt_read_never_rescued(self) -> None:
        # DP=4, AD=3,1 (AF=0.25, ALT_AD=1) 不得被救回
        sm = self._run_w3([
            "Chr1\t118\t.\tC\tT\t30\tPASS\t.\tGT:DP:AD\t0/0:20:20,0\t0/1:4:3,1",
        ])
        ev = sm["editing_verification"]
        self.assertEqual(ev["n_rescued_variants"], 0)
        self.assertEqual(ev["targets"][0]["status"], "UNEDITED")

    def test_sw2_missing_qual_dp_ad_never_rescued(self) -> None:
        # GT=0/1 但 QUAL/DP/AD 全缺失不得穿透救回通道
        sm = self._run_w3([
            "Chr1\t118\t.\tC\tT\t.\tPASS\t.\tGT:DP:AD\t0/0:20:20,0\t0/1:.:.",
        ])
        ev = sm["editing_verification"]
        self.assertEqual(ev["n_rescued_variants"], 0)
        self.assertEqual(ev["targets"][0]["status"], "UNEDITED")

    def test_sw2_two_unphased_hets_not_called_edited_hom(self) -> None:
        # 两个不同坐标的未定相 0/1 杂合位点（各 AF=0.50，求和=1.00）不得错判为 EDITED_HOM
        sm = self._run_w3([
            "Chr1\t115\t.\tG\tA\t60\tPASS\t.\tGT:DP:AD\t0/0:20:20,0\t0/1:20:10,10",
            "Chr1\t118\t.\tC\tT\t60\tPASS\t.\tGT:DP:AD\t0/0:20:20,0\t0/1:20:10,10",
        ])
        t0 = sm["editing_verification"]["targets"][0]
        self.assertEqual(t0["status"], "EDITED_HET")
        self.assertTrue(t0["unphased_multi_hit"])
        self.assertIn("unphased", t0["phasing_note"].lower())

    def test_sw2_flanking_snp_only_not_called_edited(self) -> None:
        # 落在 ±20 bp 扩展窗内但位于核心 sgRNA (101-123) 之外的普通 SNP（pos=138）判为 FLANKING_SNP_ONLY
        sm = self._run_w3([
            "Chr1\t138\t.\tC\tT\t60\tPASS\t.\tGT:DP:AD\t0/0:20:20,0\t0/1:20:10,10",
        ])
        ev = sm["editing_verification"]
        self.assertEqual(ev["n_edited"], 0)
        self.assertEqual(ev["n_flanking_only"], 1)
        self.assertEqual(ev["targets"][0]["status"], "FLANKING_SNP_ONLY")

    def test_sw2_zero_coverage_distinguished_from_unedited(self) -> None:
        # 放 1 条位于靶区外 (pos=300) 的正常记录使 VCF 非空，核验靶区 (101-123) 深度判定
        outside = ["Chr1\t300\t.\tC\tT\t60\tPASS\t.\tGT:DP:AD\t0/0:20:20,0\t0/1:20:10,10"]
        sm_zero = self._run_w3(outside, target_depths={"T1": 0.0})
        self.assertEqual(sm_zero["editing_verification"]["targets"][0]["status"], "NO_COVERAGE")
        self.assertTrue(sm_zero["editing_verification"]["targets"][0]["coverage_verified"])

        sm_low = self._run_w3(outside, target_depths={"T1": 2.0})
        self.assertEqual(sm_low["editing_verification"]["targets"][0]["status"], "LOW_COVERAGE")

        sm_vcf_only = self._run_w3(outside)
        self.assertEqual(sm_vcf_only["editing_verification"]["targets"][0]["status"], "UNEDITED")
        self.assertFalse(sm_vcf_only["editing_verification"]["targets"][0]["coverage_verified"])

    # ---------- SW-3: W2 透明保留低于阈值覆盖、重叠条目分析与内部宿主同源断点降级 ----------

    def test_sw3_subthreshold_coverage_and_internal_junction_downgrade(self) -> None:
        bseqs = {
            "ElemA": "A" * 800,
            "ElemB": "C" * 500,
        }
        # 两条部分重叠读段覆盖 250 bp (31.25% at 1x, 50 bp at 2x), mean_depth = 300/800 = 0.375 < 0.5 -> ABSENT
        recs = [
            {"rname": "ElemA", "pos": 101, "end": 250, "flag": 99, "mapq": 60, "rnext": "=", "pnext": 0, "sa": "", "ops": [(150, "M")], "seq": "A" * 150},
            {"rname": "ElemA", "pos": 201, "end": 350, "flag": 147, "mapq": 60, "rnext": "=", "pnext": 0, "sa": "", "ops": [(150, "M")], "seq": "A" * 150},
        ]
        res = analyze_tdna_status(
            records=recs,
            vec_seqs={},
            host_chroms={"Chr1", "Chr2"},
            genome_mean_depth=8.0,
            builtin_seqs=bseqs,
        )
        self.assertEqual(res["verdict"], "PASS")
        self.assertEqual(len(res["detected_elements"]), 0)
        self.assertEqual(len(res["subthreshold_elements"]), 1)
        st = res["subthreshold_elements"][0]
        self.assertEqual(st["element_id"], "ElemA")
        self.assertEqual(st["covered_bp_1x"], 250)
        self.assertAlmostEqual(st["coverage_pct_1x"], 31.25, places=2)
        self.assertEqual(st["max_contiguous_bp"], 50)
        self.assertEqual(st["max_contiguous_min_depth"], 2.0)

        # 测试宿主同源区间断点降级
        junc_recs = [
            {"rname": "ElemB", "pos": 1, "end": 100, "flag": 99, "mapq": 60, "rnext": "Chr2", "pnext": 5000, "sa": "Chr2,5000,+,60S40M,60,0;", "ops": [(60, "M"), (40, "S")], "seq": "C" * 60 + "G" * 40}
            for _ in range(4)
        ]
        res_j = analyze_tdna_status(
            records=junc_recs,
            vec_seqs={},
            host_chroms={"Chr2"},
            builtin_seqs=bseqs,
            host_homolog_regions=[{"contig": "OsNFYB1_Promoter", "host_chrom": "Chr2", "host_start": 4500, "host_end": 6500}],
        )
        self.assertEqual(len(res_j["insertion_loci"]), 1)
        loc = res_j["insertion_loci"][0]
        self.assertEqual(loc["junction_class"], "INTERNAL_HOST_HOMOLOG")
        self.assertEqual(loc["confidence"], "LOW_INTERNAL")
        self.assertEqual(loc["raw_confidence"], "HIGH")
        self.assertEqual(res_j["high_confidence_loci"], 0)
        self.assertEqual(res_j["internal_junction_loci"], 1)

    def test_sw3_panel_overlap_detection(self) -> None:
        shared = "ACGT" * 20  # 80 bp
        pairs, ivs = compute_panel_sequence_overlaps({"E1": shared, "E2": "TTTT" + shared + "GGGG"}, min_shared_bp=30)
        self.assertEqual(len(pairs), 1)
        self.assertEqual(pairs[0]["shared_bp"], 80)
        self.assertIn("E1", ivs)
        self.assertIn("E2", ivs)

    # ---------- SW-5: W4 局部倒位识别、真实碱基覆盖率与左对齐 InDel ----------

    def test_sw5_left_normalize_indel(self) -> None:
        # homopolymer AAAAA: 在右侧删除 A 应左对齐到最左端
        ref = "CGAAAAATG"
        p, r, a = _left_normalize_indel(ref, 6, "AA", "A")
        self.assertEqual((p, r, a), (2, "GA", "G"))

    def test_sw5_local_inversion_detected_and_not_labeled_small_sv(self) -> None:
        rng = random.Random(42)
        seq = "".join(rng.choice("ACGT") for _ in range(120_000))
        inv_s, inv_e = 40_000, 70_000  # 30 kb 局部倒位
        trans = str.maketrans("ACGT", "TGCA")
        inv_seg = seq[inv_s:inv_e].translate(trans)[::-1]
        qry = seq[:inv_s] + inv_seg + seq[inv_e:]

        ref_fa = os.path.join(self.dir, "inv_ref.fa")
        qry_fa = os.path.join(self.dir, "inv_qry.fa")
        _write_fa(ref_fa, {"Chr1": seq})
        _write_fa(qry_fa, {"Chr1": qry})

        vars_out, svs_out, stats = _align_genomes_python_native(ref_fa, qry_fa, preset="asm5", max_indel_len=1000)
        inv_svs = [s for s in svs_out if s["sv_type"] == "SV_INV"]
        self.assertEqual(len(inv_svs), 1)
        self.assertAlmostEqual(inv_svs[0]["ref_span_bp"], 30_000, delta=200)
        self.assertEqual(stats["n_sv_inversions"], 1)
        self.assertEqual(stats["n_unresolved_complex"], 0)
        self.assertGreater(stats["coverage_pct"], 95.0)

    def test_sw5_non_homologous_gap_labeled_unresolved_complex_and_lowers_coverage(self) -> None:
        rng = random.Random(99)
        seq = "".join(rng.choice("ACGT") for _ in range(100_000))
        # 中间 20 kb 完全替换为无关随机序列（等长，net_len_diff = 0）
        rep = "".join(rng.choice("ACGT") for _ in range(20_000))
        qry = seq[:40_000] + rep + seq[60_000:]

        ref_fa = os.path.join(self.dir, "gap_ref.fa")
        qry_fa = os.path.join(self.dir, "gap_qry.fa")
        _write_fa(ref_fa, {"Chr1": seq})
        _write_fa(qry_fa, {"Chr1": qry})

        _, svs_out, stats = _align_genomes_python_native(ref_fa, qry_fa, preset="asm5", max_indel_len=1000)
        unres = [s for s in svs_out if s["sv_type"] == "UNRESOLVED_COMPLEX"]
        self.assertEqual(len(unres), 1)
        self.assertEqual(unres[0]["net_len_diff"], 0)
        self.assertGreaterEqual(unres[0]["ref_span_bp"], 19_500)
        # 真实碱基覆盖率应反映约 80%，而不是虚高的 100%
        self.assertLess(stats["coverage_pct"], 85.0)
        self.assertGreater(stats["outer_span_coverage_pct"], 98.0)
        self.assertEqual(stats["n_svs_gt1kb"], 0)


if __name__ == "__main__":
    unittest.main()
