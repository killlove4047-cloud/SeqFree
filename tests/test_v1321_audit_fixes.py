"""1.3.21 深度审查优化项回归测试套件。"""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from app.bsa_algorithms import run_multi_method_cross_validation
from app.chrom_stats import query_candidate_genes, stream_candidate_genes_csv
from app.compare_analyzer import _generate_compare_plots, _parse_existing_ann
from app.main import _attachment_headers, app
from app.primer_designer import _design_kasp_set, _scan_caps_enzymes, calc_tm_nn
from app.protein_annotator import lookup_protein_kb
from app.reference_qc import validate_reference
from app.runner import JobManager
from mutmap.plotting import _effective_dpi, filter_and_select_contigs

ROOT = Path(__file__).resolve().parents[1]


class AuditFixesRegressionTests(unittest.TestCase):
    def test_protein_kb_tomato_soybean_and_species_guard(self) -> None:
        t = lookup_protein_kb("Solyc04g011850.1")
        self.assertIsNotNone(t)
        self.assertEqual(t.get("sp"), "tomato")

        g = lookup_protein_kb("Glyma.01G141900.1")
        self.assertIsNotNone(g)
        self.assertEqual(g.get("sp"), "soybean")

        # 番茄未知基因不可通过符号表跨物种错配到拟南芥 PHYB
        mismatch = lookup_protein_kb("Solyc00g000000", {"symbol": "PHYB"})
        self.assertIsNone(mismatch)

    def test_kasp_indel_and_caps_full_amplicon_digest(self) -> None:
        up = "ACGTACGTACGTACGTACGTACGTACGTACGTACGT"
        # 纯缺失 AT -> A，紧邻下游首碱基为 T，裁剪后两端 3' 均为 T，无法区分，应返回 None
        dn_same = "T" + "GCATGCATGC" * 8
        self.assertIsNone(_design_kasp_set(up, dn_same, "AT", "A", 1, 100))

        # 若紧邻下游首碱基为 C，则 REF 有效 3' 为 T、ALT 为 C，可区分
        dn_diff = "CTAGAGCATTCGGATCCTAGCTAGCAATTCCGGAATTGACGTACGTAGCATCGATCGATCGATCGATCGATCGATCGATCGATCGA"
        kasp_ok = _design_kasp_set(up, dn_diff, "AT", "A", 1, 100)
        self.assertIsNotNone(kasp_ok)
        self.assertNotEqual(kasp_ok["allele1_ref"]["core_seq"][-1], kasp_ok["allele2_alt"]["core_seq"][-1])

        # CAPS 全长酶切：产物内含额外 EcoRI 位点时应输出真实 3 条片段及 extra_cut_sites=1
        amp_u = ("ACGTGCAT" * 10)[:40] + "GAATTC" + ("ACGTGCAT" * 10)[:40]
        amp_d = ("TGCATGCA" * 15)[:100]
        pair = {"product_size": len(amp_u) + 1 + len(amp_d), "var_offset_in_product": len(amp_u)}
        # 在突变位点处再放一个 EcoRI (G->A 破坏)
        amp_u2 = amp_u[:-1] + "G"  # GAATTC 在边界不触发，改构造完整 GAATTC 在突变点
        u_with_extra = ("ACGTGCAT" * 5)[:40] + "GAATTC" + ("ACGTGCAT" * 5)[:40] + "G"
        d_with_extra = "AATTC" + ("TGCATGCA" * 15)[:95]
        # 突变位点本身 REF=A (GAATTC) -> ALT=G (GGATTC)
        u_site = u_with_extra
        d_site = "TTC" + ("TGCATGCA" * 15)[:97]
        # 让 u_site 末尾为 G，REF=A，d_site 开头为 ATTC -> 形成 GAATTC
        u_site = ("ACGTGCAT" * 5)[:40] + "GAATTC" + ("ACGTGCAT" * 5)[:40] + "G"
        d_site = "ATTC" + ("TGCATGCA" * 15)[:96]
        pair2 = {"product_size": len(u_site) + 1 + len(d_site), "var_offset_in_product": len(u_site)}
        hits = _scan_caps_enzymes(u_site, d_site, "A", "G", top_sanger_pair=pair2)
        eco = next((h for h in hits if h["enzyme"] == "EcoRI"), None)
        self.assertIsNotNone(eco)
        self.assertEqual(eco["extra_cut_sites"], 1)
        self.assertEqual(len(eco["digested_fragments_bp"]), 3)
        self.assertEqual(sum(eco["digested_fragments_bp"]), pair2["product_size"])

        tm = calc_tm_nn("GCTAGCTAGCATCGATCGAT")
        self.assertTrue(50.0 < tm < 70.0)

    def test_vector_dpi_and_natural_chrom_sorting(self) -> None:
        fig, _ = plt.subplots(figsize=(6, 4))
        try:
            self.assertEqual(_effective_dpi(fig, 150, is_vector=True), 300)
            self.assertEqual(_effective_dpi(fig, 450, is_vector=True), 450)
        finally:
            plt.close(fig)

        snp_df = pd.DataFrame({"CHROM": ["Chr10", "Chr2", "Chr1"], "POSI": [0.1, 0.1, 0.1]})
        win_df = pd.DataFrame({"CHROM": ["Chr10", "Chr2", "Chr1"], "POSI": [0.1, 0.1, 0.1]})
        present, _, _ = filter_and_select_contigs(snp_df, win_df, "", chroms=None, max_contigs=50)
        self.assertEqual(present, ["Chr1", "Chr2", "Chr10"])

    def test_ed4_no_forced_p95_false_positives_on_flat_background(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            p = Path(td)
            vcf = p / "flat.vcf"
            lines = [
                "##fileformat=VCFv4.2",
                "##contig=<ID=Chr1,length=50000>",
                "#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\tFORMAT\tWT\tBULK",
            ]
            # 构造完全均匀无信号的位点（BULK alt 比例全相等），ED4 应为常数且不报显著区间
            for pos in range(1000, 45000, 1000):
                lines.append(f"Chr1\t{pos}\t.\tA\tG\t99\tPASS\t.\tGT:AD\t0/0:20,0\t0/1:10,10")
            vcf.write_text("\n".join(lines) + "\n", encoding="utf-8")
            snp_rows = [
                {"CHROM": "Chr1", "POSI": pos / 1e6, "SNPindex": 0.5, "p95": 0.75, "p99": 0.85}
                for pos in range(1000, 45000, 1000)
            ]
            win_rows = [
                {"CHROM": "Chr1", "POSI": pos / 1e6, "mean_SNPindex": 0.5, "mean_p95": 0.75, "mean_p99": 0.85, "N_VARIANTS": 5}
                for pos in range(5000, 41000, 2000)
            ]
            tbl = p / "out" / "tables"
            tbl.mkdir(parents=True)
            pd.DataFrame(snp_rows).to_csv(tbl / "snp_index.tsv", sep="\t", index=False)
            pd.DataFrame(win_rows).to_csv(tbl / "sliding_window.tsv", sep="\t", index=False)
            mm = run_multi_method_cross_validation(
                str(vcf), str(p / "out"), {"parameters": {"window": 10, "step": 2}}, out_format="png", dpi=100
            )
            self.assertEqual(mm["method_counts"]["ed4_regions"], 0)
            self.assertIn("methods_independence_note", mm)

    def test_compare_ann_allele_match_and_plot_rc_isolation(self) -> None:
        info = "ANN=G|missense_variant|MODERATE|GENE1|G1||t1||c.1A>G|p.Lys1Arg,T|stop_gained|HIGH|GENE1|G1||t1||c.1A>T|p.Lys1*"
        picked = _parse_existing_ann(info, chosen_alt="G")
        self.assertIsNotNone(picked)
        self.assertEqual(picked["impact"], "MODERATE")
        self.assertTrue(picked["allele_matched"])

        from collections import Counter
        before_grid = plt.rcParams["axes.grid"]
        with tempfile.TemporaryDirectory() as td:
            _generate_compare_plots(
                td,
                [{"chrom": "Chr1", "n_high": 1, "n_moderate": 2, "n_low": 0, "n_modifier": 0, "n_mutated_genes": 2, "n_coding_genes": 2}],
                [],
                {"C>T / G>A": 3},
                Counter({"missense_variant": 2}),
                ti_tv=2.0,
                ems_pct=100.0,
            )
        self.assertEqual(plt.rcParams["axes.grid"], before_grid)

    def test_reference_qc_unobserved_header_contig_nonfatal(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            p = Path(td)
            fa = p / "ref.fa"
            vcf = p / "v.vcf"
            fa.write_text(">Chr1\nACGTACGT\n", encoding="utf-8")
            vcf.write_text(
                "##fileformat=VCFv4.2\n"
                "##contig=<ID=Chr1,length=8>\n"
                "##contig=<ID=ChrUn_missing,length=999>\n"
                "#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\tFORMAT\tS1\n"
                "Chr1\t2\t.\tC\tT\t99\tPASS\t.\tGT\t1/1\n",
                encoding="utf-8",
            )
            res = validate_reference([str(vcf)], str(fa))
            self.assertEqual(len(res["unobserved_declared_mismatches"]), 1)

    def test_portable_rehome_backup_recovery_and_candidate_genes(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            runs = Path(td) / "runs"
            jdir = runs / "job1" / "out" / "candidates"
            jdir.mkdir(parents=True)
            # 构造 2500 个位点，其中第 2400 个属于 Chr5 的目标基因，验证突破 2000 截断
            rows = ["CHROM\tPOSI\tREF\tALT\tIMPACT\tEFFECT\tGENE\tHGVS_P\tSNPINDEX\tSIGNIFICANCE"]
            for i in range(1, 2400):
                rows.append(f"Chr1\t{i*100}\tA\tG\tMODIFIER\tintergenic_region\t.\t\t0.5\t")
            rows.append("Chr5\t50000\tC\tT\tHIGH\tstop_gained\tOsTargetGene\tp.Gln10*\t0.98\tp99")
            (jdir / "candidate_variants.tsv").write_text("\n".join(rows) + "\n", encoding="utf-8")
            (jdir / "candidate_regions.tsv").write_text("CHROM\tSTART\tEND\nChr5\t1\t100000\n", encoding="utf-8")

            g_res = query_candidate_genes(str(runs / "job1" / "out"), chrom="Chr5", start=1, end=100000)
            self.assertEqual(g_res["total_genes"], 1)
            self.assertEqual(g_res["items"][0]["gene_symbol"], "OsTargetGene")

            fname, chunks = stream_candidate_genes_csv(str(runs / "job1" / "out"), chrom="Chr5", start=1, end=100000)
            self.assertTrue(fname.endswith(".csv"))
            self.assertIn("OsTargetGene", b"".join(chunks).decode("utf-8"))

            # 测试便携路径自愈 + 损坏 jobs.json 从 .bak 恢复
            jobs_file = runs / "jobs.json"
            bak_file = runs / "jobs.json.bak"
            payload = {"job1": {"id": "job1", "status": "completed", "out_dir": r"D:\OldInstall\runs\job1\out"}}
            bak_file.write_text(json.dumps(payload), encoding="utf-8")
            jobs_file.write_text("{corrupt json", encoding="utf-8")
            mgr = JobManager(str(ROOT), str(runs))
            self.assertEqual(
                os.path.abspath(mgr.get_job("job1")["out_dir"]),
                os.path.abspath(str(runs / "job1" / "out")),
            )

    def test_security_headers_and_rfc5987_disposition(self) -> None:
        hdrs = _attachment_headers("测试_Chr1号.csv")
        self.assertIn("filename*=", hdrs["Content-Disposition"])
        hdrs["Content-Disposition"].encode("latin-1")

        import asyncio
        from starlette.requests import Request
        from starlette.responses import Response
        from app.main import security_and_cache_middleware

        scope = {
            "type": "http",
            "method": "POST",
            "path": "/api/upstream/cache/clean",
            "scheme": "http",
            "server": ("127.0.0.1", 18765),
            "headers": [(b"host", b"127.0.0.1:18765"), (b"sec-fetch-site", b"cross-site")],
        }
        req = Request(scope)

        async def _noop(_r):
            return Response("ok")

        resp = asyncio.run(security_and_cache_middleware(req, _noop))
        self.assertEqual(resp.status_code, 403)

    def test_nan_windows_consensus_and_upload_csrf_and_nearby_snps(self) -> None:
        from app.bsa_algorithms import _compute_consensus_regions
        from app.main import _collect_nearby_snp_positions

        win = pd.DataFrame({
            "CHROM": ["1", "1"],
            "POSI": [1000, 1400],
            "mean_SNPindex": [0.95, 0.96],
            "G_prime": [np.nan, np.nan],
            "G_FDR": [np.nan, np.nan],
            "ED4": [np.nan, np.nan],
        })
        snp_m = np.array([True, True])
        zero_m = np.array([False, False])
        cons = _compute_consensus_regions(win, snp_m, zero_m, zero_m, 1000, {"1": 5000})
        self.assertEqual(len(cons), 1)
        self.assertEqual(cons[0]["PEAK_G_PRIME"], 0.0)
        self.assertEqual(cons[0]["PEAK_ED4"], 0.0)

        app_js = (ROOT / "app" / "static" / "app.js").read_text(encoding="utf-8")
        idx = app_js.index("function uploadSingleAttachment")
        self.assertIn("X-PhenoBSA-Token", app_js[idx : idx + 600])

        with tempfile.TemporaryDirectory() as td:
            tbl = Path(td) / "tables"
            tbl.mkdir()
            (tbl / "snp_index_sites_by_chrom.csv").write_text(
                "CHROM,POS\nChr1,1050\nChr1,1200\nChr2,1050\n",
                encoding="utf-8",
            )
            snps = _collect_nearby_snp_positions(td, "Chr1", 1000, radius=100)
            self.assertEqual(snps, {1050})

        # 验证 compare/differential_variants.json 的侧翼 SNP 收集
        with tempfile.TemporaryDirectory() as td:
            cmp_dir = Path(td) / "compare"
            cmp_dir.mkdir()
            (cmp_dir / "differential_variants.json").write_text(
                json.dumps([
                    {"chrom": "Chr1", "pos": 980},
                    {"chrom": "Chr1", "pos": 1300},
                    {"chrom": "Chr2", "pos": 990},
                ]),
                encoding="utf-8",
            )
            snps_cmp = _collect_nearby_snp_positions(td, "Chr1", 1000, radius=100)
            self.assertEqual(snps_cmp, {980})

    def test_owczarzy_exact_tm_and_kasp_suffix_coords_and_ref_path_rehome(self) -> None:
        # 1. Owczarzy 2008 Eq. 22 精确值校验（50 mM Na, 1.5 mM Mg, 0.6 mM dNTP, 50 nM primer）
        self.assertAlmostEqual(calc_tm_nn("GCTAGCTAGCATCGATCGAT"), 56.42, delta=0.05)
        self.assertAlmostEqual(calc_tm_nn("AAAAAAAAAAAAAAAAAAAA"), 38.57, delta=0.05)
        self.assertAlmostEqual(calc_tm_nn("GCGCGCGCGCGCGCGCGCGC"), 83.46, delta=0.05)

        # 2. KASP 公共后缀裁剪后 common_reverse 坐标扣除 suffix_len
        up = "ACGTACGTACGTACGTACGTACGTACGTACGTACGT"
        dn = "CTAGAGCATTCGGATCCTAGCTAGCAATTCCGGAATTGACGTACGTAGCATCGATCGATCGATCGATCGATCGATCGATCGATCGA"
        k_plain = _design_kasp_set(up, "C" + dn, "AT", "A", 1000, 35)
        k_suffix = _design_kasp_set(up, dn, "ATC", "AC", 1000, 36)
        self.assertIsNotNone(k_plain)
        self.assertIsNotNone(k_suffix)
        self.assertEqual(k_plain["common_reverse"]["genomic_start"], k_suffix["common_reverse"]["genomic_start"])

        # 3. 便携路径重定位包含 config.ref_path
        with tempfile.TemporaryDirectory() as td:
            runs = Path(td) / "runs"
            ref_local = runs / "ref_copy" / "genome.fa"
            ref_local.parent.mkdir(parents=True)
            ref_local.write_text(">1\nACGT\n", encoding="utf-8")
            (runs / "jobs.json").write_text(
                json.dumps({
                    "j1": {
                        "id": "j1",
                        "status": "completed",
                        "out_dir": str(runs / "j1" / "out"),
                        "config": {"ref_path": r"D:\OldDir\runs\ref_copy\genome.fa"},
                    }
                }),
                encoding="utf-8",
            )
            mgr = JobManager(str(ROOT), str(runs))
            self.assertEqual(
                os.path.abspath(mgr.get_job("j1")["config"]["ref_path"]),
                os.path.abspath(str(ref_local)),
            )


if __name__ == "__main__":
    unittest.main()
