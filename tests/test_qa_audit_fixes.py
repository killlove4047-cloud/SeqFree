"""QA 质检 12 项缺陷修复专项回归测试（P0 + P1 + P2）。"""

from __future__ import annotations

import gzip
import json
import os
import re
import tempfile
import unittest
from collections import Counter
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent


class TestQAAuditFixes(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        from app.phenotype_linker import PhenotypeKnowledgeBase

        cls.kb = PhenotypeKnowledgeBase(str(PROJECT_ROOT), str(PROJECT_ROOT / "runs"))

    def test_p0_1_mutmap_trait_and_symbol_search_works(self) -> None:
        """P0-1: MutMap 候选基因表型聚焦与基因符号搜索必须真实生效（不再误调 lookup_batch）。"""
        from app.chrom_stats import query_candidate_genes, stream_candidate_genes_csv

        with tempfile.TemporaryDirectory() as td:
            cand_dir = Path(td) / "candidates"
            cand_dir.mkdir(parents=True)
            # AT3G02260 = BIG (nutrient_hormone), LOC_Os01g66100 = SD1 (plant_arch), OsZH11G0304653200.01 -> LOC_Os03g22600 (BTBN6)
            (cand_dir / "candidate_variants.tsv").write_text(
                "CHROM\tPOSI\tREF\tALT\tIMPACT\tEFFECT\tGENE\tGENE_ID\tHGVS_P\tSNPINDEX\tSIGNIFICANCE\n"
                "Chr1\t38382382\tG\tA\tHIGH\tstop_gained\tLOC_Os01g66100\tLOC_Os01g66100\tp.Trp100*\t0.95\tp99\n"
                "Chr3\t13012697\tC\tT\tHIGH\tstop_gained\tOsZH11G0304653200.01\tOsZH11G0304653200.01\tp.Trp31*\t0.91\tp95\n"
                "Chr6\t13434386\tG\tGGC\tHIGH\tframeshift_variant\tOsZH11G0612908300.01\tOsZH11G0612908300.01\tp.Ala100fs\t0.88\tp95\n"
                "Chr4B\t30861268\tG\tA\tMODERATE\tmissense_variant\tTraesCS4B02G043100\tTraesCS4B02G043100\tp.Gly42Glu\t0.92\tp99\n",
                encoding="utf-8",
            )
            # 1) 按表型大类筛选 plant_arch 必须命中 SD1 和小麦 SLR1 跨物种同源
            res_arch = query_candidate_genes(td, phenotype_kb=self.kb, page=1, page_size=25, trait="plant_arch")
            syms_arch = {x["gene_symbol"] for x in res_arch["items"]}
            self.assertIn("LOC_Os01g66100", syms_arch)
            self.assertIn("TraesCS4B02G043100", syms_arch)
            wheat_item = next(x for x in res_arch["items"] if x["gene_symbol"] == "TraesCS4B02G043100")
            self.assertTrue(wheat_item.get("pheno_hit", {}).get("via_ortholog"))

            # 2) 按基因符号搜 SD1 / SLR1 必须命中
            res_sd1 = query_candidate_genes(td, phenotype_kb=self.kb, page=1, page_size=25, search="SD1")
            self.assertEqual([x["gene_symbol"] for x in res_sd1["items"]], ["LOC_Os01g66100"])

            res_slr1 = query_candidate_genes(td, phenotype_kb=self.kb, page=1, page_size=25, search="SLR1")
            self.assertIn("TraesCS4B02G043100", [x["gene_symbol"] for x in res_slr1["items"]])

            # 3) P1-1: MutMap domain_hit 必须能筛出 ZH11 水稻主栽品种（通过同源桥接）
            res_dom = query_candidate_genes(td, phenotype_kb=self.kb, page=1, page_size=25, trait="domain_hit")
            dom_syms = {x["gene_symbol"] for x in res_dom["items"]}
            self.assertIn("OsZH11G0612908300.01", dom_syms)
            self.assertEqual(res_dom["domain_scan_limit"], 600)
            self.assertFalse(res_dom["domain_scan_capped"])

            # 4) P1-3: MutMap 导出 CSV 支持 phenotype_kb + search + trait（不再导出空表）
            _, chunks = stream_candidate_genes_csv(td, search="SD1", trait="plant_arch", phenotype_kb=self.kb)
            csv_txt = b"".join(chunks).decode("utf-8-sig")
            lines = [ln for ln in csv_txt.splitlines() if ln.strip()]
            self.assertEqual(len(lines), 2)
            self.assertIn("LOC_Os01g66100", lines[1])

    def test_p0_2_html_no_duplicate_ids_and_i18n_complete(self) -> None:
        """P0-2 & P2-1: index.html 全文无重复 id，且新增分页/搜索/转基因筛选文案均已录入 i18n.js。"""
        html = (PROJECT_ROOT / "app" / "static" / "index.html").read_text(encoding="utf-8")
        ids = re.findall(r'\bid="([^"]+)"', html)
        dups = {k: v for k, v in Counter(ids).items() if v > 1}
        self.assertEqual(dups, {}, f"Found duplicate HTML IDs: {dups}")
        self.assertIn('id="tg-filter-search"', html)
        self.assertIn('id="tg-verdict-pills"', html)

        i18n = (PROJECT_ROOT / "app" / "static" / "i18n.js").read_text(encoding="utf-8")
        for key in (
            "« 首页",
            "末页 »",
            "每页",
            "25 条",
            "50 条",
            "100 条",
            "全部状态",
            "输入目标基因 ID、符号或表型关键词（支持全量搜索，如 SE5 / LOC_Os / dwarf）…",
            "筛选株系名、宿主基因、染色体或外源元件…",
        ):
            self.assertIn(key, i18n, f"Missing i18n key: {key}")

    def test_p1_2_biallelic_vcf_no_duplicate_lines(self) -> None:
        """P1-2: 1/2 双等位复合杂合在 differential_annotated.vcf.gz 中合并为单行 VCF 且保留双等位 ANN。"""
        from app.compare_analyzer import run_compare_pipeline

        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            ref_fa = td_p / "ref.fa"
            # 60 bp CDS starting with ATG
            seq = "ATG" + "GCT" * 18 + "TAA"
            ref_fa.write_text(f">Chr1\n{seq}\n", encoding="utf-8")

            gff = td_p / "ref.gff3"
            gff.write_text(
                "##gff-version 3\n"
                "Chr1\tsrc\tgene\t1\t60\t.\t+\t.\tID=GENE1;Name=GENE1;Note=test gene\n"
                "Chr1\tsrc\tmRNA\t1\t60\t.\t+\t.\tID=TX1;Parent=GENE1\n"
                "Chr1\tsrc\tCDS\t1\t60\t.\t+\t0\tID=CDS1;Parent=TX1\n",
                encoding="utf-8",
            )

            vcf = td_p / "joint.vcf"
            vcf.write_text(
                "##fileformat=VCFv4.2\n"
                "##FORMAT=<ID=GT,Number=1,Type=String,Description=\"GT\">\n"
                "##FORMAT=<ID=DP,Number=1,Type=Integer,Description=\"DP\">\n"
                "##FORMAT=<ID=AD,Number=R,Type=Integer,Description=\"AD\">\n"
                "#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\tFORMAT\tWT\tMUT\n"
                "Chr1\t10\t.\tGCT\tG,GCTG\t120\tPASS\t.\tGT:DP:AD\t0/0:30:30,0,0\t1/2:30:0,15,15\n",
                encoding="utf-8",
            )
            out_dir = td_p / "out"
            run_compare_pipeline(
                cfg={
                    "compare_input_mode": "joint_vcf",
                    "vcf_path": str(vcf),
                    "ref_path": str(ref_fa),
                    "gff_path": str(gff),
                    "sample1_index": 0,
                    "sample2_index": 1,
                    "compare_min_qual": 20.0,
                    "compare_min_depth": 5,
                    "compare_min_alt_af": 0.15,
                },
                out_dir=str(out_dir),
            )
            ann_vcf = out_dir / "compare" / "differential_annotated.vcf.gz"
            self.assertTrue(ann_vcf.is_file())
            with gzip.open(ann_vcf, "rt", encoding="utf-8") as fh:
                data_lines = [ln.strip() for ln in fh if ln.strip() and not ln.startswith("#")]
            self.assertEqual(len(data_lines), 1, f"Expected 1 merged VCF line for 1/2 biallelic site, got {len(data_lines)}")
            cols = data_lines[0].split("\t")
            self.assertEqual(cols[1], "10")
            self.assertEqual(cols[4], "G,GCTG")
            ann_vals = [p for p in cols[7].split(";") if p.startswith("ANN=")]
            self.assertEqual(len(ann_vals), 1)
            # 两条等位基因 ANN 以逗号合并
            self.assertIn(",", ann_vals[0])

    def test_p1_3_p1_4_p2_3_compare_non_rice_search_and_export_trait(self) -> None:
        """P1-3, P1-4, P2-3: Compare 全量搜索命中非水稻离线蛋白/跨物种同源，导出支持 trait，domain_hit 透传扫描上限。"""
        from app.compare_analyzer import query_compare_genes, stream_compare_genes_csv

        with tempfile.TemporaryDirectory() as td:
            cmp_dir = Path(td) / "compare"
            cmp_dir.mkdir(parents=True)
            genes = [
                {
                    "gene_id": "TraesCS4B02G043100",
                    "gene_name": "TraesCS4B02G043100",
                    "chrom": "chr4B",
                    "gene_start": 30861268,
                    "gene_end": 30863723,
                    "strand": "+",
                    "description": "",  # 故意留空，模拟无 Note= 的小麦 GFF3
                    "max_impact": "MODERATE",
                    "n_total": 1,
                    "n_coding": 1,
                    "n_high": 0,
                    "n_moderate": 1,
                    "n_hom": 1,
                    "n_het": 0,
                    "in_gene_body": True,
                    "top_hgvs_p": "p.Gly42Glu",
                    "top_mutations": "30,861,268 missense_variant [p.Gly42Glu, 纯合]",
                },
                {
                    "gene_id": "OsZH11G0304653200.01",
                    "gene_name": "OsZH11G0304653200.01",
                    "chrom": "Chr3",
                    "gene_start": 13012697,
                    "gene_end": 13015000,
                    "strand": "+",
                    "description": "",
                    "max_impact": "HIGH",
                    "n_total": 1,
                    "n_coding": 1,
                    "n_high": 1,
                    "n_moderate": 0,
                    "n_hom": 1,
                    "n_het": 0,
                    "in_gene_body": True,
                    "top_hgvs_p": "p.Trp31*",
                    "top_mutations": "13,012,697 stop_gained [p.Trp31*, 纯合]",
                },
            ]
            (cmp_dir / "mutated_genes.json").write_text(json.dumps(genes, ensure_ascii=False), encoding="utf-8")

            # 搜索小麦基因的跨物种水稻同源符号 SLR1 与编号 OS03G0707600 均必须命中
            r_slr1 = query_compare_genes(td, search="SLR1")
            self.assertEqual([x["gene_id"] for x in r_slr1["items"]], ["TraesCS4B02G043100"])

            r_oid = query_compare_genes(td, search="OS03G0707600")
            self.assertEqual([x["gene_id"] for x in r_oid["items"]], ["TraesCS4B02G043100"])

            # 搜索英文结构域/功能关键词 DELLA
            r_della = query_compare_genes(td, search="DELLA")
            self.assertEqual([x["gene_id"] for x in r_della["items"]], ["TraesCS4B02G043100"])

            # domain_hit 响应应携带 domain_scan_limit 与 domain_scan_capped
            r_dom = query_compare_genes(td, trait="domain_hit")
            self.assertEqual(r_dom["domain_scan_limit"], 500)
            self.assertFalse(r_dom["domain_scan_capped"])
            self.assertGreaterEqual(r_dom["total"], 1)

            # CSV 导出支持 trait="domain_hit" 且回填离线描述
            _, chunks = stream_compare_genes_csv(td, search="SLR1", trait="domain_hit")
            csv_txt = b"".join(chunks).decode("utf-8-sig")
            self.assertIn("TraesCS4B02G043100", csv_txt)
            self.assertNotIn("OsZH11G0304653200.01", csv_txt)

    def test_p2_5_transgene_insertion_loci_total(self) -> None:
        """P2-5: 转基因分析结果在空载体与非空载体路径均包含 insertion_loci_total 字段。"""
        from app.transgene_analyzer import analyze_tdna_status

        res_empty = analyze_tdna_status([], {}, {}, gff_genes={})
        self.assertEqual(res_empty.get("insertion_loci_total"), 0)
        res_vec = analyze_tdna_status([], {"vec1": "ACGT" * 100}, {}, gff_genes={})
        self.assertEqual(res_vec.get("insertion_loci_total"), 0)

    def test_p1_5_p2_2_frontend_code_assertions(self) -> None:
        """P1-5, P2-2, P2-3, P2-5: 验证 app.js 保留页码、跨物种同源徽章、domain 上限提示与转基因筛选逻辑存在。"""
        js = (PROJECT_ROOT / "app" / "static" / "app.js").read_text(encoding="utf-8")
        self.assertIn("genePage: state.briefGenePage || 1", js)
        self.assertIn("sitePage: state.briefSitePage || 1", js)
        self.assertIn("refreshBriefServerData(res, generation, targetGenePage, targetSitePage)", js)
        self.assertIn("g.pheno_hit?.via_ortholog", js)
        self.assertIn("state.briefDomainScanCapped", js)
        self.assertIn("tgVerdictFilter", js)
        self.assertIn("r.insertion_loci_total", js)


if __name__ == "__main__":
    unittest.main()
