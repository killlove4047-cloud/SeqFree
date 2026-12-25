"""专项回归测试：覆盖全模式克隆基因符号检索、表型胶囊映射、导出文件与离线报告同类问题修复。"""

from __future__ import annotations

import io
import json
import os
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.chrom_stats import (  # noqa: E402
    export_filtered_candidate_variants_csv,
    export_filtered_chrom_sites_csv,
    query_candidate_genes,
    query_candidate_variants,
    query_chrom_sites,
)
from app.compare_analyzer import (  # noqa: E402
    export_compare_genes_csv,
    export_compare_variants_csv,
    query_compare_genes,
    query_compare_variants,
)
from app.phenotype_linker import (  # noqa: E402
    PhenotypeKnowledgeBase,
    _ensure_correlations_sqlite,
    _query_correlations_sqlite,
    query_phenotype_correlations,
)
from app.pub_export import (  # noqa: E402
    _aggregate_candidate_genes_table,
    _phenotype_json_to_csv_bytes,
    build_sci_submission_bundle,
)
from app.result_organizer import organize_flat_deliverables  # noqa: E402
from app.runner import JobManager  # noqa: E402
from app.summary_report import build_cloning_summary_report_html  # noqa: E402


class TestCrossModeSearchAndExports(unittest.TestCase):
    def _write_shared_pheno(self, out_dir: Path) -> None:
        ph_dir = out_dir / "phenotype"
        ph_dir.mkdir(parents=True, exist_ok=True)
        corrs = [
            {
                "gene_id": "OsZH11G0613978000.01",
                "locus_id": "LOC_Os06g40080",
                "msu_id": "LOC_Os06g40080",
                "rap_id": "Os06g0603000",
                "ortholog_id": "LOC_Os06g40080",
                "symbol": "Se5",
                "aliases": "OsHY1, OsHO1, YGL2, YE1",
                "full_name": "photoperiod sensitivity 5 heme oxygenase",
                "correlation_tier": "S",
                "correlation_score": 86,
                "species": "rice",
                "species_zh": "水稻",
                "species_en": "Rice",
                "primary_category": "leaf_chloroplast",
                "primary_category_zh": "叶片形态与叶绿素/衰老",
                "primary_category_en": "Leaf, Chloroplast & Senescence",
                "trait_categories": ["leaf_chloroplast", "abiotic_stress", "heading_flower"],
                "trait_class": "Chlorophyll biosynthesis",
                "keywords": "chloroplast, yellow leaf, early heading",
                "phenotype_summary": "叶色黄化与早抽穗",
                "sources": ["FunRiceGenes"],
                "sources_text": "FunRiceGenes",
                "match_type": "cloned_verified",
                "impact": "HIGH",
                "effect": "frameshift_variant",
                "effect_zh": "移码突变",
                "chrom": "Chr6",
                "pos": 24520686,
            },
            {
                "gene_id": "OsZH11G0100001000.01",
                "locus_id": "LOC_Os06g16370",
                "msu_id": "LOC_Os06g16370",
                "rap_id": "Os06g0275000",
                "symbol": "Hd1",
                "aliases": "Se1",
                "full_name": "Heading date 1",
                "correlation_tier": "A",
                "correlation_score": 78,
                "species": "rice",
                "species_zh": "水稻",
                "species_en": "Rice",
                "primary_category": "heading_flower",
                "primary_category_zh": "抽穗/开花与生育期",
                "primary_category_en": "Heading, Flowering & Maturity",
                "trait_categories": ["heading_flower"],
                "trait_class": "Flowering time",
                "keywords": "heading date, photoperiod",
                "phenotype_summary": "调控水稻抽穗期",
                "sources": ["FunRiceGenes"],
                "sources_text": "FunRiceGenes",
                "match_type": "cloned_verified",
                "impact": "MODERATE",
                "effect": "missense_variant",
                "effect_zh": "错义突变",
                "chrom": "Chr1",
                "pos": 2500,
            },
        ]
        (ph_dir / "correlations.json").write_text(json.dumps(corrs, ensure_ascii=False), encoding="utf-8")
        (ph_dir / "phenotype_summary.json").write_text(
            json.dumps({"top_highlights": [corrs[0]]}, ensure_ascii=False),
            encoding="utf-8",
        )
        (ph_dir / "genotype_phenotype_correlations.csv").write_text("symbol,gene_id\nSe5,OsZH11G0613978000.01\n", encoding="utf-8")
        (ph_dir / "cloned_gene_phenotype_summary.csv").write_text("symbol,gene_id\nSe5,OsZH11G0613978000.01\n", encoding="utf-8")

    def test_mutmap_variants_sites_genes_and_trait_chips(self):
        with tempfile.TemporaryDirectory() as td:
            out_dir = Path(td) / "out"
            self._write_shared_pheno(out_dir)

            (out_dir / "candidates").mkdir(parents=True, exist_ok=True)
            (out_dir / "candidates" / "candidate_variants.tsv").write_text(
                "CHROM\tPOSI\tREF\tALT\tIMPACT\tEFFECT\tGENE\tGENE_ID\tHGVS_P\tSNPINDEX\tSIGNIFICANCE\n"
                "Chr6\t24520686\tGA\tGAA\tHIGH\tframeshift_variant\tOsZH11G0613978000.01\tOsZH11G0613978000.01\tp.Leu128fs\t0.95\tp99\n"
                "Chr1\t2500\tC\tT\tMODERATE\tmissense_variant\tOsZH11G0100001000.01\tOsZH11G0100001000.01\tp.Ala10Val\t0.85\tp95\n",
                encoding="utf-8",
            )
            (out_dir / "tables").mkdir(parents=True, exist_ok=True)
            (out_dir / "tables" / "chrom_snp_index_stats.json").write_text(
                json.dumps({
                    "enabled": True,
                    "mode": "mutmap",
                    "metric_name": "SNP-index",
                    "chroms": [{"chrom": "Chr6", "n_sites": 1, "n_p95": 1, "n_p99": 1}, {"chrom": "Chr1", "n_sites": 1, "n_p95": 1, "n_p99": 0}],
                    "total": {"chrom": "全基因组总计", "n_sites": 2, "n_p95": 2, "n_p99": 1},
                }, ensure_ascii=False),
                encoding="utf-8",
            )
            (out_dir / "tables" / "snp_index_sites_by_chrom.csv").write_text(
                "CHROM,POS,REF,ALT,VARIANT,DEPTH,SNP-index,P95,P99,SIGNIFICANCE,IMPACT,GENE,EFFECT,HGVS_P\n"
                "Chr6,24520686,GA,GAA,indel,22,0.95,0.65,0.80,p99,HIGH,OsZH11G0613978000.01,frameshift_variant,p.Leu128fs\n"
                "Chr1,2500,C,T,snp,18,0.85,0.65,0.80,p95,MODERATE,OsZH11G0100001000.01,missense_variant,p.Ala10Val\n",
                encoding="utf-8",
            )

            # 1. MutMap 候选变异表支持按克隆符号 se5 / 别名 YGL2 检索，且导出 CSV 一致
            cv = query_candidate_variants(str(out_dir), search="se5")
            self.assertEqual(cv["total"], 1)
            self.assertEqual(cv["items"][0]["GENE"], "OsZH11G0613978000.01")
            self.assertEqual(cv["items"][0]["PHENO_SYMBOL"], "Se5")
            _, cv_csv = export_filtered_candidate_variants_csv(str(out_dir), search="YGL2")
            self.assertIn("OsZH11G0613978000.01", cv_csv.decode("utf-8-sig"))

            # 2. MutMap 按染色体 SNP-index 明细表同样支持按 se5 检索与导出
            cs = query_chrom_sites(str(out_dir), search="se5")
            self.assertEqual(cs["total"], 1)
            self.assertEqual(cs["items"][0]["pheno_symbol"], "Se5")
            _, cs_csv = export_filtered_chrom_sites_csv(str(out_dir), search="se5")
            self.assertIn("OsZH11G0613978000.01", cs_csv.decode("utf-8-sig"))

            # 3. MutMap 候选基因表：优先合并 correlations.json（保留 Tier S），fertility_repro 胶囊命中 heading_flower
            cg_fert = query_candidate_genes(str(out_dir), trait="fertility_repro", page=1, page_size=25)
            self.assertEqual(cg_fert["total_genes"], 2)
            cg_se5 = query_candidate_genes(str(out_dir), search="se5", page=1, page_size=25)
            self.assertEqual(cg_se5["total_genes"], 1)
            self.assertEqual(cg_se5["items"][0]["pheno_hit"]["best_tier"], "S")

            # 4. pub_export Table S2 兼容大写列名 candidate_variants.tsv + _phenotype_json_to_csv_bytes 兼容 top_highlights
            t2 = _aggregate_candidate_genes_table(str(out_dir / "candidates" / "candidate_variants.tsv")).decode("utf-8-sig")
            self.assertIn("OsZH11G0613978000.01", t2)
            self.assertIn("24520686", t2)
            ph_fb = _phenotype_json_to_csv_bytes(str(out_dir / "phenotype" / "phenotype_summary.json")).decode("utf-8-sig")
            self.assertIn("Se5", ph_fb)

    def test_compare_exports_targets_phenotype_sqlite_report_and_organizer(self):
        with tempfile.TemporaryDirectory() as td:
            job_dir = Path(td) / "job1"
            out_dir = job_dir / "out"
            cmp_dir = out_dir / "compare"
            cmp_dir.mkdir(parents=True, exist_ok=True)
            self._write_shared_pheno(out_dir)

            genes = [
                {
                    "gene_id": "OsZH11G0613978000.01",
                    "gene_name": "OsZH11G0613978000.01",
                    "chrom": "Chr6",
                    "gene_start": 24516895,
                    "gene_end": 24521368,
                    "strand": "-",
                    "max_impact": "HIGH",
                    "n_total": 1,
                    "n_high": 1,
                    "n_moderate": 0,
                    "n_low": 0,
                    "n_modifier": 0,
                    "n_coding": 1,
                    "n_hom": 0,
                    "n_het": 1,
                    "n_snp": 0,
                    "n_indel": 1,
                    "in_gene_body": True,
                    "top_pos": 24520686,
                    "top_ref": "GA",
                    "top_alt": "GAA",
                    "top_effect": "frameshift_variant",
                    "top_hgvs": "c.383_384insT",
                },
                {
                    "gene_id": "OsZH11G0100001000.01",
                    "gene_name": "OsZH11G0100001000.01",
                    "chrom": "Chr1",
                    "gene_start": 1000,
                    "gene_end": 4000,
                    "strand": "+",
                    "max_impact": "MODERATE",
                    "n_total": 1,
                    "n_high": 0,
                    "n_moderate": 1,
                    "n_low": 0,
                    "n_modifier": 0,
                    "n_coding": 1,
                    "n_hom": 1,
                    "n_het": 0,
                    "n_snp": 1,
                    "n_indel": 0,
                    "in_gene_body": True,
                    "top_pos": 2500,
                    "top_ref": "C",
                    "top_alt": "T",
                    "top_effect": "missense_variant",
                    "top_hgvs": "p.Ala10Val",
                },
            ]
            variants = [
                {
                    "chrom": "Chr6",
                    "pos": 24520686,
                    "ref": "GA",
                    "alt": "GAA",
                    "var_type": "INDEL",
                    "diff_type": "novel_het",
                    "impact": "HIGH",
                    "effect": "frameshift_variant",
                    "effect_zh": "移码突变",
                    "gene_id": "OsZH11G0613978000.01",
                    "gene_name": "OsZH11G0613978000.01",
                    "mat_zyg": "het",
                    "mat_dp": 12,
                },
                {
                    "chrom": "Chr1",
                    "pos": 2500,
                    "ref": "C",
                    "alt": "T",
                    "var_type": "SNP",
                    "diff_type": "novel_hom",
                    "impact": "MODERATE",
                    "effect": "missense_variant",
                    "effect_zh": "错义突变",
                    "gene_id": "OsZH11G0100001000.01",
                    "gene_name": "OsZH11G0100001000.01",
                    "mat_zyg": "hom",
                    "mat_dp": 20,
                },
            ]
            (cmp_dir / "mutated_genes.json").write_text(json.dumps(genes, ensure_ascii=False), encoding="utf-8")
            (cmp_dir / "mutated_genes.tsv").write_text("gene_id\tmax_impact\nOsZH11G0613978000.01\tHIGH\n", encoding="utf-8")
            (cmp_dir / "differential_variants.json").write_text(json.dumps(variants, ensure_ascii=False), encoding="utf-8")
            (cmp_dir / "editing_targets_summary.csv").write_text("Target,Status\nMyTarget1,EDITED_HOM\n", encoding="utf-8")
            (cmp_dir / "structural_variants.tsv").write_text("chrom\tstart\tend\nChr1\t100\t500\n", encoding="utf-8")
            (cmp_dir / "compare_summary.json").write_text(
                json.dumps({
                    "editing_verification": {
                        "enabled": True,
                        "targets": [{"name": "MyTarget1", "chrom": "Chr1", "start": 2480, "end": 2510, "sgrna": "GGCCAATTGGCCAATTGGCC"}],
                    }
                }, ensure_ascii=False),
                encoding="utf-8",
            )

            # 1. Compare fertility_repro 胶囊覆盖 heading_flower，导出 CSV 含 cloned_symbol
            r_fert = query_compare_genes(str(out_dir), trait="fertility_repro")
            self.assertEqual(r_fert["total"], 2)
            _, g_csv = export_compare_genes_csv(str(out_dir), search="se5")
            g_txt = g_csv.decode("utf-8-sig")
            self.assertIn("cloned_symbol", g_txt)
            self.assertIn("Se5", g_txt)

            # 2. Compare 差异位点查询与 CSV 导出均联动 se5 与自定义编辑靶点 MyTarget1，且返回 pheno_symbol
            v_se5 = query_compare_variants(str(out_dir), search="se5")
            self.assertEqual(v_se5["total"], 1)
            self.assertEqual(v_se5["items"][0]["pheno_symbol"], "Se5")
            _, v_csv_se5 = export_compare_variants_csv(str(out_dir), search="se5")
            self.assertIn("24520686", v_csv_se5.decode("utf-8-sig"))
            v_tgt = query_compare_variants(str(out_dir), search="MyTarget1")
            self.assertEqual(v_tgt["total"], 1)
            self.assertEqual(v_tgt["items"][0]["pos"], 2500)
            _, v_csv_tgt = export_compare_variants_csv(str(out_dir), search="MyTarget1")
            self.assertIn("2500", v_csv_tgt.decode("utf-8-sig"))

            # 3. Phenotype 检索：内存路径与 SQLite 路径均支持 full_name/trait_class/stress
            p_mem = query_phenotype_correlations(str(out_dir), search="Chlorophyll biosynthesis", trait_cat="stress")
            self.assertEqual(p_mem["total"], 1)
            db_p = _ensure_correlations_sqlite(str(out_dir / "phenotype" / "correlations.json"))
            self.assertIsNotNone(db_p)
            p_sq = _query_correlations_sqlite(db_p, "ALL", "stress", "ALL", "ALL", "ALL", "Chlorophyll biosynthesis", "score", 1, 20, "ALL")
            self.assertEqual(p_sq["total"], 1)

            # 4. SCI 投稿包正确包含基于 editing_targets_summary.csv 的 Table S8
            zbytes = build_sci_submission_bundle(
                job={"id": "j1", "mode": "compare", "config": {}},
                out_dir=str(out_dir),
                formats=("png",),
                dpi=120,
            )
            with zipfile.ZipFile(io.BytesIO(zbytes), "r") as zf:
                self.assertIn("tables/Table_S8_Editing_Targets_Validation.csv", zf.namelist())
                self.assertIn("MyTarget1", zf.read("tables/Table_S8_Editing_Targets_Validation.csv").decode("utf-8"))

            # 5. 平铺交付目录正确生成 11_基因型表型关联详表.csv、11b 与 12c
            org = organize_flat_deliverables(str(job_dir), str(out_dir), {"mode": "compare"})
            self.assertIn("11_基因型表型关联详表.csv", org["files"])
            self.assertIn("11b_克隆基因表型汇总表.csv", org["files"])
            self.assertIn("12c_双基因组结构变异表.tsv", org["files"])

            # 6. 离线 HTML 报告包含 (Se5)、多分类 data-traits 与别名/靶点 data-search
            html = build_cloning_summary_report_html(
                res={"job": {"id": "j1", "name": "TestCmp", "mode": "compare", "config": {}}, "summary": {}, "compare": {}, "phenotype": {}},
                out_dir=str(out_dir),
                lang="zh",
            )
            self.assertIn("OsZH11G0613978000.01 (Se5)", html)
            self.assertIn('data-traits="leaf_pigment biotic_stress fertility_repro"', html)
            self.assertIn("ygl2", html)
            self.assertIn("mytarget1", html)

    def test_transgene_insertion_host_gene_symbol_enrichment(self):
        with tempfile.TemporaryDirectory() as td:
            runs_dir = Path(td) / "runs"
            job_id = "tg_demo"
            out_dir = runs_dir / job_id / "out"
            tg_dir = out_dir / "transgene"
            tg_dir.mkdir(parents=True, exist_ok=True)
            tg_payload = {
                "n_samples": 1,
                "n_transgene_present": 1,
                "tdna_screening": [
                    {
                        "sample": "Line1",
                        "verdict": "FAIL",
                        "insertion_loci": [{"chrom": "Chr6", "pos": 24520686, "reads": 15, "gene": "OsZH11G0613978000.01", "locus_note": "GeneBody"}],
                    }
                ],
                "insertion_loci": [{"sample": "Line1", "chrom": "Chr6", "pos": 24520686, "reads": 15, "gene": "OsZH11G0613978000.01", "locus_note": "GeneBody"}],
                "detected_elements": [],
            }
            (tg_dir / "transgene_summary.json").write_text(json.dumps(tg_payload, ensure_ascii=False), encoding="utf-8")
            kb = PhenotypeKnowledgeBase(str(ROOT), str(runs_dir))
            jm = JobManager(str(ROOT), str(runs_dir), phenotype_kb=kb)
            jm._jobs[job_id] = {
                "id": job_id,
                "name": "TG_Test",
                "mode": "transgene",
                "status": "completed",
                "out_dir": str(out_dir),
                "config": {},
            }
            res = jm.get_job_results(job_id)
            ins0 = res["transgene"]["insertion_loci"][0]
            self.assertEqual(ins0.get("gene_symbol", "").lower(), "se5")
            screen_ins0 = res["transgene"]["tdna_screening"][0]["insertion_loci"][0]
            self.assertEqual(screen_ins0.get("gene_symbol", "").lower(), "se5")


if __name__ == "__main__":
    unittest.main()
