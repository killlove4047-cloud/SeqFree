from __future__ import annotations

import json
import os
import pathlib
import tempfile
import unittest
from unittest.mock import patch

from app import phenotype_linker as pl

ROOT = pathlib.Path(__file__).resolve().parents[1]


class PhenotypeSqliteOomFixTests(unittest.TestCase):
    def _sample_rows(self) -> list[dict]:
        return [
            {
                "correlation_tier": "S",
                "correlation_score": 98.5,
                "evidence_note": "克隆基因",
                "species": "rice",
                "species_zh": "水稻",
                "symbol": "SD1",
                "aliases": "OsGA20ox2",
                "gene_id": "LOC_Os01g66100",
                "locus_id": "LOC_Os01g66100",
                "msu_id": "LOC_Os01g66100",
                "rap_id": "Os01g0883800",
                "match_type": "cloned_verified",
                "sources": ["FunRiceGenes", "Oryzabase"],
                "sources_text": "FunRiceGenes / Oryzabase",
                "trait_categories": ["plant_arch", "yield_grain"],
                "primary_category_zh": "株型/矮化",
                "keywords": "dwarf, semi-dwarf, 矮秆",
                "phenotype_summary": "Green Revolution semi-dwarf gene",
                "paper_title": "Sasaki et al., Nature 2002",
                "chrom": "Chr10",
                "pos": 1500,
                "ref": "G",
                "alt": "A",
                "var_type": "SNP",
                "genotype_summary": "1/1",
                "genetic_tag": "EMS",
                "impact": "HIGH",
                "effect": "stop_gained",
                "effect_zh": "无义突变",
                "hgvs_c": "c.100C>T",
                "hgvs_p": "p.Gln34*",
            },
            {
                "correlation_tier": "A",
                "correlation_score": 82.0,
                "evidence_note": "拟南芥",
                "species": "arabidopsis",
                "species_zh": "拟南芥",
                "symbol": "SON1",
                "aliases": "AT2G17310",
                "gene_id": "AT2G17310",
                "locus_id": "AT2G17310",
                "msu_id": "",
                "rap_id": "",
                "match_type": "cloned_verified",
                "sources": ["TAIR/Araport11"],
                "sources_text": "TAIR/Araport11",
                "trait_categories": ["biotic_stress"],
                "primary_category_zh": "抗病/抗逆",
                "keywords": "defense, SAR",
                "phenotype_summary": "F-box protein regulating SAR",
                "paper_title": "Kim et al., Plant Cell 2002",
                "chrom": "Chr2",
                "pos": 900,
                "ref": "C",
                "alt": "T",
                "var_type": "SNP",
                "genotype_summary": "1/1",
                "genetic_tag": "EMS",
                "impact": "MODERATE",
                "effect": "missense_variant",
                "effect_zh": "错义突变",
                "hgvs_c": "c.200G>A",
                "hgvs_p": "p.Gly67Asp",
            },
            {
                "correlation_tier": "B",
                "correlation_score": 55.0,
                "evidence_note": "自定义表型",
                "species": "maize",
                "species_zh": "玉米",
                "symbol": "ZmCustom1",
                "aliases": "",
                "gene_id": "Zm00001eb0001",
                "locus_id": "Zm00001eb0001",
                "msu_id": "",
                "rap_id": "",
                "match_type": "custom_kb",
                "sources": ["MyLab_KB"],
                "sources_text": "MyLab_KB",
                "trait_categories": ["leaf_pigment"],
                "primary_category_zh": "叶色/叶绿体",
                "keywords": "chlorophyll",
                "phenotype_summary": "Custom lab chlorophyll mutant",
                "paper_title": "",
                "chrom": "Chr1",
                "pos": 250,
                "ref": "A",
                "alt": "G",
                "var_type": "SNP",
                "genotype_summary": "0/1",
                "genetic_tag": "Het",
                "impact": "LOW",
                "effect": "synonymous_variant",
                "effect_zh": "同义突变",
                "hgvs_c": "c.30A>G",
                "hgvs_p": "p.Lys10Lys",
            },
        ]

    def test_iter_json_array_objects_small_chunks_utf8(self) -> None:
        rows = self._sample_rows()
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, "correlations.json")
            with open(p, "w", encoding="utf-8") as fh:
                json.dump(rows, fh, ensure_ascii=False, indent=2)
            parsed = list(pl._iter_json_array_objects(p, chunk_size=19))
            self.assertEqual(parsed, rows)

    def test_sqlite_query_and_csv_match_in_memory_filters(self) -> None:
        rows = self._sample_rows()
        with tempfile.TemporaryDirectory() as td:
            pheno_dir = os.path.join(td, "phenotype")
            os.makedirs(pheno_dir, exist_ok=True)
            json_path = os.path.join(pheno_dir, "correlations.json")
            with open(json_path, "w", encoding="utf-8") as fh:
                json.dump(rows, fh, ensure_ascii=False)

            filter_cases = [
                {},
                {"tier": "SA"},
                {"tier": "B"},
                {"trait_cat": "plant_arch"},
                {"species": "arabidopsis"},
                {"source_scope": "funrice"},
                {"source_scope": "tair"},
                {"source_scope": "custom"},
                {"source_scope": "cloned_only"},
                {"impact": "CODING"},
                {"impact": "LOW"},
                {"chrom": "Chr2"},
                {"search": "矮秆"},
                {"sort_by": "pos"},
                {"sort_by": "impact"},
                {"page": 1, "page_size": 10},
            ]
            mem_results = [pl.query_phenotype_correlations(td, **kw) for kw in filter_cases]
            mem_csv = pl.export_phenotype_correlations_csv(td, tier="SA")

            with patch.object(pl, "CORR_SQLITE_THRESHOLD_BYTES", 1):
                sql_results = [pl.query_phenotype_correlations(td, **kw) for kw in filter_cases]
                sql_csv = pl.export_phenotype_correlations_csv(td, tier="SA")

            self.assertTrue(os.path.isfile(os.path.join(pheno_dir, "correlations.sqlite3")))
            self.assertEqual(sql_results, mem_results)
            self.assertEqual(sql_csv, mem_csv)

    def test_upstream_fast_caps_wsl_sort_memory(self) -> None:
        sh = (ROOT / "app" / "upstream_fast.sh").read_text(encoding="utf-8")
        self.assertIn("MAX_SORT_MB=3072", sh)
        self.assertIn("MAX_SORT_MB=256", sh)
        self.assertIn("MAX_SORT_MB=512", sh)
        self.assertIn('if (( SAFE_SORT_MB > MAX_SORT_MB )); then SAFE_SORT_MB=$MAX_SORT_MB; fi', sh)

    def test_unfiltered_sqlite_query_uses_meta_total_all(self) -> None:
        src = (ROOT / "app" / "phenotype_linker.py").read_text(encoding="utf-8")
        self.assertIn("if where_sql:\n            total = int(conn.execute", src)
        self.assertIn("else:\n            total = total_all", src)

    def test_app_js_lazy_loads_phenotype_and_guards_cross_view_toast(self) -> None:
        app_js = (ROOT / "app" / "static" / "app.js").read_text(encoding="utf-8")
        state_js = (ROOT / "app" / "static" / "modules" / "state.js").read_text(encoding="utf-8")
        self.assertIn("phLoadedJobId: null,", app_js + "\n" + state_js)
        self.assertIn('subName === "phenotype"', app_js)
        self.assertIn("nCorr > 50000", app_js)
        self.assertIn('id="btn-ph-retry"', app_js)
        self.assertIn('$("view-results")?.classList.contains("active") && $("subtab-phenotype")?.classList.contains("active")', app_js)

    def test_wsl_memory_profile_caps_when_pagefile_is_low(self) -> None:
        from app.wsl_memory_config import recommend_wsl_memory_profile

        normal = recommend_wsl_memory_profile(32.0)
        self.assertEqual(normal["memory_gb"], 24)
        self.assertEqual(normal["auto_memory_reclaim"], "gradual")

        low_pf = recommend_wsl_memory_profile(32.0, pagefile_gb=0.0)
        self.assertEqual(low_pf["memory_gb"], 8)
        self.assertEqual(low_pf["auto_memory_reclaim"], "dropcache")

    def test_worker_host_memory_hint_triggers_on_zero_pagefile(self) -> None:
        import app.worker as worker_mod

        with patch("app.wsl_memory_config.get_windows_commit_info_gb", return_value=(0.0, 2.5)):
            hint = worker_mod._wsl_host_memory_hint()
            self.assertIn("Event ID 2004", hint)
            self.assertIn("pagefile=0.0 GB", hint)

        with patch("app.wsl_memory_config.get_windows_commit_info_gb", return_value=(16.0, 24.0)):
            self.assertEqual(worker_mod._wsl_host_memory_hint(), "")


if __name__ == "__main__":
    unittest.main()
