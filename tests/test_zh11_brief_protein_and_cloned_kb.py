"""水稻品种（ZH11 / R498 / 93-11 等）蛋白功能、结构域与克隆基因表型注释专项回归测试。"""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app import compare_analyzer as ca
from app import main as main_mod
from app import protein_annotator as pa


class TestZh11BriefProteinAndClonedKb(unittest.TestCase):
    def test_lookup_cloned_gene_brief_reads_compact_schema(self):
        hit_msu = pa.lookup_cloned_gene_brief("LOC_Os07g46460")
        self.assertIsNotNone(hit_msu)
        self.assertEqual(hit_msu["symbol"], "ABC1")
        self.assertEqual(hit_msu["msu_id"], "LOC_Os07g46460")
        self.assertTrue(hit_msu["primary_category_zh"])
        self.assertTrue(hit_msu["phenotype_summary"])

        hit_rap = pa.lookup_cloned_gene_brief("Os07g0658400")
        self.assertIsNotNone(hit_rap)
        self.assertEqual(hit_rap["symbol"], "ABC1")

    def test_api_brief_protein_annotations_works_without_local_ref_files(self):
        fake_job = {
            "id": "fake_zh11_job",
            "out_dir": tempfile.gettempdir(),
            "config": {
                "ref_path": r"Z:\nonexistent\ZH11.fa",
                "gff_path": r"Z:\nonexistent\ZH11.gff3",
            },
        }
        req = main_mod.BriefProteinAnnotationsRequest(
            genes=[
                main_mod.BriefProteinGeneItem(gene_id="OsZH11G0304653200.01", hgvs="p.Trp31*", impact="HIGH"),
                main_mod.BriefProteinGeneItem(gene_id="OsZH11G0511020500.01", hgvs="c.208_209insG", impact="HIGH"),
                main_mod.BriefProteinGeneItem(gene_id="OsZH11G0305957200.01", hgvs="p.Arg485*", impact="HIGH"),
                main_mod.BriefProteinGeneItem(gene_id="OsZH11G0100072000.01", hgvs="p.Cys214*", impact="HIGH"),
            ]
        )
        with patch.object(main_mod.job_manager, "get_job", return_value=fake_job):
            res = main_mod.api_brief_protein_annotations("fake_zh11_job", req)

        ann = res["annotations"]
        g1 = ann["OsZH11G0304653200.01"]
        self.assertEqual(g1["ortholog_id"], "LOC_Os03g22600")
        self.assertTrue(g1["desc"])
        self.assertGreater(g1["protein_len"], 100)
        self.assertTrue(g1["domains"])
        self.assertEqual(g1["uniprot_id"], "Q10LI7")

        for gid in ("OsZH11G0511020500.01", "OsZH11G0305957200.01", "OsZH11G0100072000.01"):
            self.assertTrue(ann[gid]["ortholog_id"].startswith("LOC_Os"), gid)
            self.assertTrue(ann[gid]["desc"], gid)

    def test_query_compare_genes_backfills_missing_zh11_desc(self):
        with tempfile.TemporaryDirectory() as tmp:
            cmp_dir = Path(tmp) / "compare"
            cmp_dir.mkdir(parents=True, exist_ok=True)
            rows = [
                {
                    "gene_id": "OsZH11G0304653200.01",
                    "gene_name": "OsZH11G0304653200.01",
                    "chrom": "Chr3",
                    "gene_start": 13012697,
                    "gene_end": 13015000,
                    "max_impact": "HIGH",
                    "n_total": 2,
                    "n_high": 1,
                    "n_moderate": 0,
                    "n_low": 0,
                    "n_modifier": 0,
                    "n_coding": 1,
                    "n_hom": 1,
                    "n_het": 0,
                    "n_snp": 1,
                    "n_indel": 1,
                    "in_gene_body": True,
                    "description": "",
                }
            ]
            (cmp_dir / "mutated_genes.json").write_text(json.dumps(rows), encoding="utf-8")
            out = ca.query_compare_genes(tmp)
            self.assertEqual(len(out["items"]), 1)
            self.assertIn("LOC_Os03g22600", out["items"][0]["description"])

    def test_build_viewer_gene_meta_resolves_zh11_ortholog(self):
        meta = pa.build_viewer_gene_meta(["OsZH11G0304653200.01"])
        key = pa.normalize_gene_key("OsZH11G0304653200.01")
        self.assertIn(key, meta)
        self.assertTrue(meta[key].get("desc"))
        self.assertTrue(meta[key].get("dom"))


if __name__ == "__main__":
    unittest.main()
