"""Regression tests for built-in multi-cultivar rice ortholog KB & automatic fallback annotation."""

import os
import tempfile
import unittest
from pathlib import Path

from app.compare_analyzer import _parse_gff_gene_metadata
from app.phenotype_linker import PhenotypeKnowledgeBase
from app.protein_annotator import resolve_rice_cultivar_orthologs
from app.rice_ortholog_kb import (
    format_rice_fallback_desc,
    get_rice_ortholog_kb_stats,
    lookup_rice_ortholog,
)

BASE = Path(__file__).resolve().parents[1]


class TestRiceCultivarOrthologKB(unittest.TestCase):
    def test_kb_stats_and_compact_size(self):
        kb_path = BASE / "app" / "data" / "rice_cultivar_orthologs_kb.json.gz"
        self.assertTrue(kb_path.is_file())
        size_mb = kb_path.stat().st_size / (1024 * 1024)
        self.assertLess(size_mb, 3.5)
        stats = get_rice_ortholog_kb_stats()
        counts = stats["cultivar_counts"]
        for key in ("ZH11", "R498", "MH63RS3", "ZS97RS3", "9311_Ensembl", "9311_RiceRC"):
            self.assertIn(key, counts)
            self.assertGreater(counts[key], 25000)

    def test_cross_cultivar_lookup_all_six_sources(self):
        cases = [
            ("OsZH11G0613978000.01", "LOC_Os06g40080", "heme oxygenase"),
            ("OsZH11G0100000100.01", "LOC_Os01g01010", "TBC domain"),
            ("OsR498G0100000700.01", "LOC_Os01g01010", "TBC domain"),
            ("OsMH63_01G0000100", "LOC_Os01g01010", "TBC domain"),
            ("OsMH63_01T0000100-mRNA-1", "LOC_Os01g01010", "TBC domain"),
            ("OsZS97_01G0000300", "LOC_Os01g01010", "TBC domain"),
            ("OsZS97_01T0000300.1", "LOC_Os01g01010", "TBC domain"),
            ("gene:BGIOSGA002569", "LOC_Os01g01010", "TBC domain"),
            ("Os9311G0100000100.01", "LOC_Os01g01010", "TBC domain"),
        ]
        for raw_id, exp_msu, exp_kw in cases:
            oid, desc = lookup_rice_ortholog(raw_id)
            self.assertEqual(oid, exp_msu, f"Failed for {raw_id}")
            self.assertIn(exp_kw.lower(), desc.lower(), f"Missing desc keyword for {raw_id}: {desc}")

    def test_compare_analyzer_autofills_bare_zh11_gff3(self):
        with tempfile.TemporaryDirectory() as tmp:
            gff = os.path.join(tmp, "zh11_bare.gff3")
            with open(gff, "w", encoding="utf-8") as fh:
                fh.write("Chr6\tIGDBv1\tgene\t24517000\t24522000\t.\t-\t.\tID=OsZH11G0613978000.01;Name=OsZH11G0613978000.01;\n")
                fh.write("Chr1\tIGDBv1\tgene\t1957\t9844\t.\t+\t.\tID=OsZH11G0100000100.01;Name=OsZH11G0100000100.01;\n")
            meta, chroms = _parse_gff_gene_metadata(gff)
            self.assertEqual(chroms, {"Chr6", "Chr1"})
            se5_desc = meta["OsZH11G0613978000.01"]["description"]
            self.assertIn("LOC_Os06g40080", se5_desc)
            self.assertIn("heme oxygenase", se5_desc.lower())
            g1_desc = meta["OsZH11G0100000100.01"]["description"]
            self.assertIn("LOC_Os01g01010", g1_desc)

    def test_cloned_kb_lookup_via_builtin_ortholog_fallback(self):
        fb = format_rice_fallback_desc("OsZH11G0613978000.01")
        self.assertIn("LOC_Os06g40080", fb)
        with tempfile.TemporaryDirectory() as tmp:
            kb = PhenotypeKnowledgeBase(str(BASE), tmp)
            hit = kb.lookup("OsZH11G0613978000.01", "OsZH11G0613978000.01", fb, preferred_species="rice")
        self.assertIsNotNone(hit)
        self.assertIn("LOC_Os06g40080", str(hit.get("msu_id") or "") + str(hit.get("gene_id") or "") + str(hit))

    def test_protein_annotator_resolves_without_local_nip_msu7(self):
        res = resolve_rice_cultivar_orthologs("", "", {"OsZH11G0613978000.01", "OsMH63_01G0000100"})
        self.assertEqual(res["OSZH11G0613978000"]["msu_id"], "LOC_Os06g40080")
        self.assertEqual(res["OSZH11G0613978000"]["source"], "builtin_ortholog_kb")
        self.assertEqual(res["OSMH63_01G0000100"]["msu_id"], "LOC_Os01g01010")


if __name__ == "__main__":
    unittest.main()
