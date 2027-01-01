# -*- coding: utf-8 -*-
"""结果主页变异基因全量分页与目标基因检索回归测试。"""

from __future__ import annotations

import json
import os
import tempfile
import unittest

from app.chrom_stats import query_candidate_genes
from app.compare_analyzer import query_compare_genes


class _DummyPhenoKB:
    def lookup_batch(self, gene_symbols: list[str]) -> dict[str, dict]:
        out = {}
        for g in gene_symbols:
            if g.lower() == "gene_052":
                out[g.lower()] = {
                    "symbol": "DWARF52",
                    "species": "rice",
                    "species_zh": "水稻",
                    "primary_category": "plant_arch",
                    "primary_category_id": "plant_arch",
                    "primary_category_zh": "株型与生长发育",
                    "trait_categories": ["plant_arch"],
                    "phenotype_summary": "semi-dwarf plant height regulator",
                    "best_tier": "A",
                    "best_score": 88,
                }
        return out


class TestBriefAllVariantsPagination(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_compare_genes_full_pagination_and_target_search(self) -> None:
        out_dir = os.path.join(self.tmp.name, "cmp_run")
        os.makedirs(os.path.join(out_dir, "compare"), exist_ok=True)
        os.makedirs(os.path.join(out_dir, "phenotype"), exist_ok=True)

        # 构造 60 个已排序突变基因：前 25 个为 HIGH，后 35 个为 MODERATE / LOW / MODIFIER
        genes = []
        for i in range(1, 61):
            if i <= 25:
                imp = "HIGH"
            elif i <= 45:
                imp = "MODERATE"
            else:
                imp = "LOW"
            gid = "OsZH11G0304653200.01" if i == 55 else f"Gene_{i:03d}"
            genes.append({
                "gene_id": gid,
                "gene_name": gid,
                "chrom": "Chr3" if i == 55 else "Chr1",
                "gene_start": i * 1000,
                "gene_end": i * 1000 + 800,
                "top_pos": i * 1000 + 100,
                "top_ref": "A",
                "top_alt": "G",
                "max_impact": imp,
                "top_effect": "stop_gained" if imp == "HIGH" else "missense_variant",
                "top_effect_zh": "终止密码子获得" if imp == "HIGH" else "错义突变",
                "n_total": 3 if i <= 25 else 1,
                "n_hom": 1,
                "n_het": 0,
                "n_high": 1 if imp == "HIGH" else 0,
                "n_coding": 1 if imp in ("HIGH", "MODERATE") else 0,
                "description": "" if i == 55 else f"desc {i}",
                "effects_summary": "missense_variant",
                "top_mutations": "100 missense_variant [p.Ala10Val, 纯合]",
            })
        with open(os.path.join(out_dir, "compare", "mutated_genes.json"), "w", encoding="utf-8") as fh:
            json.dump(genes, fh, ensure_ascii=False)
        with open(os.path.join(out_dir, "phenotype", "phenotype_analysis.json"), "w", encoding="utf-8") as fh:
            json.dump({
                "top_genes": [{
                    "gene_id": "Gene_048",
                    "gene_name": "Gene_048",
                    "symbol": "MY_TARGET_SD1",
                    "primary_category": "plant_arch",
                    "trait_categories": ["plant_arch"],
                    "phenotype_summary": "gibberellin dwarfism",
                }]
            }, fh, ensure_ascii=False)

        # 第 1 页：Top 25 在最前，共 3 页 60 个基因
        p1 = query_compare_genes(out_dir, page=1, page_size=25, sort_by="impact")
        self.assertEqual(p1["total"], 60)
        self.assertEqual(p1["total_all"], 60)
        self.assertEqual(p1["total_pages"], 3)
        self.assertEqual(len(p1["items"]), 25)
        self.assertEqual(p1["items"][0]["rank"], 1)
        self.assertEqual(p1["items"][-1]["rank"], 25)
        self.assertTrue(all(x["max_impact"] == "HIGH" for x in p1["items"]))

        # 第 2 页与第 3 页可浏览全部基因（不再截断 Top 25）
        p2 = query_compare_genes(out_dir, page=2, page_size=25, sort_by="impact")
        self.assertEqual(len(p2["items"]), 25)
        self.assertEqual(p2["items"][0]["rank"], 26)
        p3 = query_compare_genes(out_dir, page=3, page_size=25, sort_by="impact")
        self.assertEqual(len(p3["items"]), 10)
        self.assertEqual(p3["items"][0]["rank"], 51)
        self.assertEqual(p3["items"][-1]["rank"], 60)

        # 搜索排在第 55 名的 ZH11 目标基因（按基因名或按 MSU 同源 LOC_Os03g22600 均可命中！）
        s_zh11 = query_compare_genes(out_dir, search="OsZH11G0304653200", page=1, page_size=25)
        self.assertEqual(s_zh11["total"], 1)
        self.assertEqual(s_zh11["items"][0]["gene_id"], "OsZH11G0304653200.01")

        s_msu = query_compare_genes(out_dir, search="LOC_Os03g22600", page=1, page_size=25)
        self.assertEqual(s_msu["total"], 1)
        self.assertEqual(s_msu["items"][0]["gene_id"], "OsZH11G0304653200.01")

        # 搜索第 48 名的克隆基因符号 & 表型分类过滤
        s_sym = query_compare_genes(out_dir, search="MY_TARGET_SD1", page=1, page_size=25)
        self.assertEqual(s_sym["total"], 1)
        self.assertEqual(s_sym["items"][0]["gene_id"], "Gene_048")

        s_trait = query_compare_genes(out_dir, trait="plant_arch", page=1, page_size=25)
        self.assertEqual(s_trait["total"], 1)
        self.assertEqual(s_trait["items"][0]["gene_id"], "Gene_048")

    def test_mutmap_candidate_genes_pagination_and_search(self) -> None:
        out_dir = os.path.join(self.tmp.name, "mm_run")
        os.makedirs(os.path.join(out_dir, "candidates"), exist_ok=True)
        tsv_path = os.path.join(out_dir, "candidates", "candidate_variants.tsv")
        with open(tsv_path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write("CHROM\tPOSI\tREF\tALT\tIMPACT\tEFFECT\tGENE\tGENE_ID\tHGVS_P\tSNPINDEX\tSIGNIFICANCE\n")
            for i in range(1, 56):
                imp = "HIGH" if i <= 25 else "MODERATE"
                fh.write(f"Chr1\t{i*1000}\tG\tA\t{imp}\tmissense_variant\tGene_{i:03d}\tGene_{i:03d}\tp.Gly{i}Asp\t0.{99-i:02d}\tp99\n")

        kb = _DummyPhenoKB()
        p1 = query_candidate_genes(out_dir, page=1, page_size=25, phenotype_kb=kb)
        self.assertEqual(p1["total_genes"], 55)
        self.assertEqual(p1["total_pages"], 3)
        self.assertEqual(len(p1["items"]), 25)
        self.assertEqual(p1["items"][0]["rank"], 1)

        p3 = query_candidate_genes(out_dir, page=3, page_size=25, phenotype_kb=kb)
        self.assertEqual(len(p3["items"]), 5)
        self.assertEqual(p3["items"][0]["rank"], 51)

        # 按克隆基因符号搜索排在后面的 Gene_052
        s_sym = query_candidate_genes(out_dir, search="DWARF52", page=1, page_size=25, phenotype_kb=kb)
        self.assertEqual(s_sym["total_genes"], 1)
        self.assertEqual(s_sym["items"][0]["gene_symbol"], "Gene_052")

        # 按表型大类筛选
        s_tr = query_candidate_genes(out_dir, trait="plant_arch", page=1, page_size=25, phenotype_kb=kb)
        self.assertEqual(s_tr["total_genes"], 1)
        self.assertEqual(s_tr["items"][0]["gene_symbol"], "Gene_052")

        # 兼容旧 limit 参数调用
        legacy = query_candidate_genes(out_dir, limit=15, phenotype_kb=kb)
        self.assertEqual(len(legacy["items"]), 15)
        self.assertTrue(legacy["truncated"])

    def test_frontend_brief_pager_hooks_present(self) -> None:
        with open(os.path.join(self.root, "app", "static", "index.html"), "r", encoding="utf-8") as fh:
            html_txt = fh.read()
        with open(os.path.join(self.root, "app", "static", "app.js"), "r", encoding="utf-8") as fh:
            js_txt = fh.read()
        for token in ("brief-genes-pager", "brief-genes-pagesize", "btn-brief-genes-next", "brief-sites-pager"):
            self.assertIn(token, html_txt)
        for token in ("async function loadBriefGenesPage", "async function loadBriefSitesPage", "Top 25 排在首页"):
            self.assertIn(token, js_txt)
        self.assertNotIn("2. 优先受累突变基因列表（Top 25）", js_txt)


if __name__ == "__main__":
    unittest.main()
