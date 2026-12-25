"""专项回归测试：验证材料对比受累基因表与差异位点表可按克隆基因符号（如 SE5）、别名、RAP-DB ID、表型类别与编辑靶点名检索。"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.compare_analyzer import query_compare_genes, query_compare_variants  # noqa: E402


class TestCompareGeneSymbolSearch(unittest.TestCase):
    def _build_fixture_out_dir(self, base: str) -> str:
        cmp_dir = os.path.join(base, "compare")
        ph_dir = os.path.join(base, "phenotype")
        os.makedirs(cmp_dir, exist_ok=True)
        os.makedirs(ph_dir, exist_ok=True)

        genes = [
            {
                "gene_id": "OsZH11G0613978000.01",
                "gene_name": "OsZH11G0613978000.01",
                "chrom": "Chr6",
                "gene_start": 24516895,
                "gene_end": 24521368,
                "strand": "-",
                "description": "heme oxygenase 1, putative, expressed (LOC_Os06g40080)",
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
                "effects_summary": "frameshift_variant (1)",
                "top_mutations": "24,520,686 frameshift_variant [c.383_384insT, 杂合]",
                "top_pos": 24520686,
                "top_ref": "GA",
                "top_alt": "GAA",
                "top_effect": "frameshift_variant",
                "top_hgvs_p": "",
            },
            {
                "gene_id": "OsZH11G0100001000.01",
                "gene_name": "OsZH11G0100001000.01",
                "chrom": "Chr1",
                "gene_start": 1000,
                "gene_end": 4000,
                "strand": "+",
                "description": "hypothetical protein",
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
                "effects_summary": "missense_variant (1)",
                "top_mutations": "2,500 missense_variant [p.Ala10Val]",
                "top_pos": 2500,
                "top_ref": "C",
                "top_alt": "T",
                "top_effect": "missense_variant",
                "top_hgvs_p": "p.Ala10Val",
            },
        ]
        with open(os.path.join(cmp_dir, "mutated_genes.json"), "w", encoding="utf-8") as fh:
            json.dump(genes, fh, ensure_ascii=False)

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
                "gene_desc": "heme oxygenase 1",
                "mat_zyg": "het",
                "mat_dp": 7,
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
                "gene_desc": "hypothetical protein",
                "mat_zyg": "hom",
                "mat_dp": 18,
            },
        ]
        with open(os.path.join(cmp_dir, "differential_variants.json"), "w", encoding="utf-8") as fh:
            json.dump(variants, fh, ensure_ascii=False)

        with open(os.path.join(cmp_dir, "compare_summary.json"), "w", encoding="utf-8") as fh:
            json.dump(
                {
                    "editing_verification": {
                        "enabled": True,
                        "targets": [
                            {"name": "CustomEditTargetX", "chrom": "Chr1", "start": 2480, "end": 2505, "sgrna": "ACGTACGTACGTACGTACGT"}
                        ],
                    }
                },
                fh,
                ensure_ascii=False,
            )

        correlations = [
            {
                "gene_id": "OsZH11G0613978000.01",
                "locus_id": "LOC_Os06g40080",
                "msu_id": "LOC_Os06g40080",
                "rap_id": "Os06g0603000",
                "symbol": "Se5",
                "aliases": "OsHY1, OsHO1, YGL2, YE1",
                "correlation_tier": "S",
                "correlation_score": 86,
                "species": "rice",
                "species_zh": "水稻",
                "primary_category": "leaf_chloroplast",
                "primary_category_zh": "叶片形态与叶绿素/衰老",
                "trait_categories": ["leaf_chloroplast", "abiotic_stress", "plant_arch"],
                "keywords": "flower, oxidative, chloroplast, leaf",
                "phenotype_summary": "叶色黄化、抽穗提前与光周期不敏感",
            }
        ]
        with open(os.path.join(ph_dir, "correlations.json"), "w", encoding="utf-8") as fh:
            json.dump(correlations, fh, ensure_ascii=False)
        return base

    def test_search_by_cloned_symbol_alias_rap_id_trait_and_editing_target(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = self._build_fixture_out_dir(tmp)

            # 1. 按克隆基因符号 se5 搜索（区分大小写不敏感）
            r_se5 = query_compare_genes(out_dir, search="se5")
            self.assertEqual(r_se5["total"], 1)
            self.assertEqual(r_se5["items"][0]["gene_id"], "OsZH11G0613978000.01")
            self.assertEqual(r_se5["items"][0]["pheno_hit"]["symbol"], "Se5")

            # 2. 按别名 YGL2、RAP-DB 编号 Os06g0603000、中文表型关键词搜均命中
            for kw in ("YGL2", "OsHY1", "Os06g0603000", "叶色黄化"):
                res = query_compare_genes(out_dir, search=kw)
                self.assertEqual(res["total"], 1, f"关键词 {kw} 未命中 SE5")

            # 3. 按表型分类胶囊过滤（叶色/叶绿素）命中
            r_leaf = query_compare_genes(out_dir, trait="leaf_chloroplast")
            self.assertEqual(r_leaf["total"], 1)
            self.assertEqual(r_leaf["items"][0]["gene_id"], "OsZH11G0613978000.01")

            # 4. 按用户自定义基因编辑靶点名称搜索命中
            r_tgt = query_compare_genes(out_dir, search="CustomEditTargetX")
            self.assertEqual(r_tgt["total"], 1)
            self.assertEqual(r_tgt["items"][0]["gene_id"], "OsZH11G0100001000.01")

            # 5. 差异位点表按 se5 搜索同样命中对应移码位点
            v_se5 = query_compare_variants(out_dir, search="se5")
            self.assertEqual(v_se5["total"], 1)
            self.assertEqual(v_se5["items"][0]["pos"], 24520686)


if __name__ == "__main__":
    unittest.main()
