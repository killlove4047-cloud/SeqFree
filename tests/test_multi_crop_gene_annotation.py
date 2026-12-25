# -*- coding: utf-8 -*-
"""多作物与多品种离线蛋白结构域及跨物种同源表型关联回归测试。"""

from __future__ import annotations

import gzip
import json
import os
import unittest

from app import protein_annotator as pa
from app.phenotype_linker import _infer_species_from_id as pl_infer_species
from app.phenotype_linker import _normalize_gene_token as pl_norm_token
from app.rice_ortholog_kb import get_rice_ortholog_kb_stats, lookup_rice_ortholog


class TestMultiCropGeneAnnotation(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        cls.prot_path = os.path.join(cls.root, "app", "data", "protein_domains_kb.json.gz")
        with gzip.open(cls.prot_path, "rt", encoding="utf-8") as fh:
            cls.pkb = json.load(fh)

    def test_kb_format_coverage_and_size(self) -> None:
        size_mb = os.path.getsize(self.prot_path) / (1024 * 1024)
        self.assertLessEqual(size_mb, 28.0, f"protein_domains_kb.json.gz 体积超限: {size_mb:.2f} MB")
        self.assertEqual(self.pkb.get("format"), "v2_dict")
        sp_counts = self.pkb.get("species_counts") or {}
        self.assertGreaterEqual(len(sp_counts), 14, f"覆盖物种不足: {list(sp_counts.keys())}")
        for sp in ("rice", "maize", "arabidopsis", "tomato", "soybean", "wheat", "barley", "sorghum", "foxtail", "rapeseed", "cabbage", "cucumber", "potato", "pepper", "peanut"):
            self.assertGreater(sp_counts.get(sp, 0), 0, f"缺少物种数据: {sp}")

    def test_species_inference_and_normalization(self) -> None:
        cases = [
            ("TraesCS4B02G043100.1", "wheat", "TRAESCS4B02G043100"),
            ("HORVU.MOREX.r3.1HG0000100.1", "barley", "HORVU.MOREX.R3.1HG0000100"),
            ("Sobic.001G000100.1", "sorghum", "SOBIC.001G000100"),
            ("SORBI_3001G000100", "sorghum", "SORBI_3001G000100"),
            ("SETIT_000001mg", "foxtail", "SETIT_000001MG"),
            ("BnaA09g55980D", "rapeseed", "BNAA09G55980D"),
            ("Bra000001", "cabbage", "BRA000001"),
            ("Csa1G000010", "cucumber", "CSA1G000010"),
            ("PGSC0003DMG400000001", "potato", "PGSC0003DMG400000001"),
            ("CA02g19260", "pepper", "CA02G19260"),
            ("arahy.Tifrunner.gnm2.ann1.Arahy.01G000100.1", "peanut", "ARAHY.01G000100"),
            ("glyma.Wm82.gnm6.ann1.Glyma.01G141900.1", "soybean", "GLYMA.01G141900"),
            ("Solyc04g011850.1", "tomato", "SOLYC04G011850"),
            ("OsZH11G0304653200.01", "rice", "OSZH11G0304653200"),
        ]
        for raw, exp_sp, exp_norm in cases:
            self.assertEqual(pa._infer_species_from_id(raw), exp_sp, f"protein_annotator 物种识别失败: {raw}")
            self.assertEqual(pl_infer_species(raw), exp_sp, f"phenotype_linker 物种识别失败: {raw}")
            self.assertEqual(pa.normalize_gene_key(raw), exp_norm, f"normalize_gene_key 失败: {raw}")
        # phenotype_linker 高粱 Sobic -> SORBI_3 归一化验证
        self.assertEqual(pl_norm_token("Sobic.001G000100.1")[0], "SORBI_3001G000100")

    def test_wheat_rht_b1_domains_and_rice_ortholog(self) -> None:
        info = pa.annotate_gene_protein("TraesCS4B02G043100", hgvs_p="p.Glu64*", impact="HIGH")
        self.assertEqual(info["species"], "wheat")
        self.assertGreaterEqual(len(info["domains"]), 1, "Wheat Rht-B1 应命中 GRAS/DELLA 结构域")
        self.assertTrue(info["ortholog_id"].upper().startswith("OS"), f"Wheat Rht-B1 应映射水稻同源: {info['ortholog_id']}")
        self.assertEqual(info["ortholog_species"], "rice")
        self.assertIsNotNone(info["cloned_hit"], "Wheat Rht-B1 应通过水稻 SLR1 命中克隆基因表型简报")
        self.assertTrue(info["cloned_hit"].get("via_ortholog"))
        fb = pa.format_gene_fallback_desc("TraesCS4B02G043100")
        self.assertTrue(bool(fb), "Wheat Rht-B1 回退描述不应为空")

    def test_original_5_species_cross_format(self) -> None:
        # 大豆 Wm82 gnm6 长前缀
        soy = pa.lookup_protein_kb("glyma.Wm82.gnm6.ann1.Glyma.01G141900.1")
        self.assertIsNotNone(soy, "大豆 Wm82 gnm6 长前缀应命中结构域库")
        # 番茄 SL3/SL4
        tom = pa.lookup_protein_kb("Solyc04g011850.1")
        self.assertIsNotNone(tom, "番茄 Solyc ID 应命中结构域库")
        # 玉米 v5
        zm = pa.lookup_protein_kb("Zm00001eb096110")
        self.assertIsNotNone(zm, "玉米 v5 ID 应命中结构域库")
        # 拟南芥
        at = pa.lookup_protein_kb("AT5G16970.1")
        self.assertIsNotNone(at, "拟南芥 ID 应命中结构域库")

    def test_new_crops_kb_and_ortholog_bridge(self) -> None:
        # 从知识库动态抽样各新增作物有结构域/同源的代表基因验证完整 annotate_gene_protein 流程
        genes = self.pkb.get("genes") or {}
        seen_sp: set[str] = set()
        for sp in ("barley", "sorghum", "foxtail", "rapeseed", "cabbage", "cucumber", "potato", "pepper", "peanut"):
            sample_gid = next(
                (gid for gid, rec in genes.items() if rec.get("sp") == sp and (rec.get("dom") or rec.get("o"))),
                None,
            )
            self.assertIsNotNone(sample_gid, f"物种 {sp} 未找到含结构域或同源的代表基因")
            info = pa.annotate_gene_protein(sample_gid)
            self.assertEqual(info["species"], sp)
            self.assertTrue(bool(info["domains"] or info["ortholog_id"] or info["desc"]), f"{sp}:{sample_gid} 注释为空")
            self.assertTrue(bool(pa.format_gene_fallback_desc(sample_gid)), f"{sp}:{sample_gid} 回退描述为空")
            seen_sp.add(sp)
        self.assertEqual(len(seen_sp), 9)

    def test_rice_cultivar_expansion(self) -> None:
        stats = get_rice_ortholog_kb_stats()
        counts = stats.get("cultivar_counts") or {}
        self.assertGreaterEqual(len(counts), 7)
        # 原有 ZH11/R498 依然可用
        oid, _ = lookup_rice_ortholog("OsZH11G0304653200.01")
        self.assertTrue(oid.upper().startswith("LOC_OS"))
        # 新增 IR64 / N22 / Azucena 水稻品种可直接映射至 LOC_Os
        for sample_id in ("OSIR64_08G0004940", "OSN22_11G006060", "OSAZU_06G0019330"):
            oid_new, _ = lookup_rice_ortholog(sample_id)
            self.assertTrue(oid_new.upper().startswith("LOC_OS"), f"新增水稻品种映射失败: {sample_id} -> {oid_new}")


if __name__ == "__main__":
    unittest.main()
