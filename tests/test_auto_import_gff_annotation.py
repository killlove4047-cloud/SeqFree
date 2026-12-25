"""选基因组自动导入配套 GFF3/GTF 注释（后端智能匹配 + 新建分析/专业调参联动）专项回归测试。"""

import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from app.genome_hub import guess_sibling_annotation

ROOT = Path(__file__).resolve().parents[1]


class TestAutoImportGffAnnotation(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def _write(self, name: str, content: str) -> str:
        p = os.path.join(self.dir, name)
        with open(p, "w", encoding="utf-8") as fh:
            fh.write(content)
        return p

    def test_genome_hub_known_pair_takes_priority(self):
        fa = self._write("custom_ref.fa", ">Chr1\nACGTACGT\n")
        gff = self._write("completely_different_name.gff3", "##gff-version 3\nChr1\tsrc\tgene\t1\t4\t.\t+\t.\tID=g1\n")
        fake_hub = SimpleNamespace(
            list_genomes=lambda: {"genomes": [{"fasta_path": fa, "gff_path": gff}]}
        )
        res = guess_sibling_annotation(fa, genome_hub=fake_hub)
        self.assertTrue(res["matched"])
        self.assertEqual(res["match_type"], "genome_hub")
        self.assertEqual(os.path.abspath(res["gff_path"]), os.path.abspath(gff))

    def test_single_different_name_gff_auto_matches_when_contigs_compatible(self):
        fa = self._write("ZH11_genome.fa", ">Chr1\nACGT\n>Chr2\nACGT\n")
        gff = self._write(
            "ZH11_genes.gff3",
            "##gff-version 3\n"
            "Chr1\tMSU\tgene\t1\t4\t.\t+\t.\tID=G1\n"
            "Chr2\tMSU\tgene\t1\t4\t.\t+\t.\tID=G2\n",
        )
        res = guess_sibling_annotation(fa)
        self.assertTrue(res["matched"])
        self.assertEqual(res["match_type"], "single_contig_verified")
        self.assertEqual(os.path.abspath(res["gff_path"]), os.path.abspath(gff))

    def test_single_incompatible_contigs_does_not_auto_match(self):
        fa = self._write("ZH11_genome.fa", ">Chr1\nACGT\n>Chr2\nACGT\n")
        gff = self._write(
            "other_assembly.gff3",
            "##gff-version 3\n"
            "chr01\tRAP\tgene\t1\t4\t.\t+\t.\tID=G1\n"
            "chr02\tRAP\tgene\t1\t4\t.\t+\t.\tID=G2\n",
        )
        res = guess_sibling_annotation(fa)
        self.assertFalse(res["matched"])
        self.assertTrue(res["needs_confirmation"])
        self.assertEqual(os.path.abspath(res["suggested_path"]), os.path.abspath(gff))

    def test_multiple_gffs_picks_unique_prefix_and_contig_compatible(self):
        fa = self._write("Rice_ZH11_genome.fa", ">Chr1\nACGT\n>Chr2\nACGT\n")
        good_gff = self._write(
            "Rice_ZH11_genes.gff3",
            "##gff-version 3\nChr1\tMSU\tgene\t1\t4\t.\t+\t.\tID=G1\n",
        )
        self._write(
            "Other_NIP_genes.gff3",
            "##gff-version 3\nChr1\tMSU\tgene\t1\t4\t.\t+\t.\tID=G9\n",
        )
        res = guess_sibling_annotation(fa)
        self.assertTrue(res["matched"])
        self.assertEqual(res["match_type"], "prefix_contig_verified")
        self.assertEqual(os.path.abspath(res["gff_path"]), os.path.abspath(good_gff))

    def test_multiple_gffs_with_multiple_compatible_stays_ambiguous(self):
        fa = self._write("custom_v1.fa", ">Chr1\nACGT\n>Chr2\nACGT\n")
        self._write("annot_old.gff3", "##gff-version 3\nChr1\ts\tgene\t1\t4\t.\t+\t.\tID=1\n")
        self._write("annot_new.gff3", "##gff-version 3\nChr1\ts\tgene\t1\t4\t.\t+\t.\tID=2\n")
        res = guess_sibling_annotation(fa)
        self.assertFalse(res["matched"])
        self.assertTrue(res["ambiguous"])

    def test_frontend_auto_import_contracts_express_and_setup(self):
        js = (ROOT / "app/static/app.js").read_text(encoding="utf-8")
        mod_dir = ROOT / "app/static/modules"
        if mod_dir.is_dir():
            js += "\n" + "\n".join(p.read_text(encoding="utf-8") for p in sorted(mod_dir.glob("*.js")))
        html = (ROOT / "app/static/index.html").read_text(encoding="utf-8")
        self.assertIn('if (state.setupMode === "transgene") return "setup_transgene";', js)
        self.assertIn("setup_transgene:", js)
        self.assertIn("autoMountGenomeAAnnotation", js)
        self.assertIn("genomeAGffAuto", js)
        self.assertIn("syncTransgeneGffAuto", js)
        self.assertIn("已随基准基因组 A 自动导入", js)
        self.assertIn("无需重复选择", js)
        self.assertIn("选基准基因组 A 时将自动导入", html)
        self.assertIn("clearAutoMatchedAnnotation(\"stg-gff-path\")", js)
        self.assertIn("markAnnotationManual(\"tg-gff-path\")", js)
        self.assertIn("markAnnotationManual(\"stg-gff-path\")", js)
        self.assertIn("state.express.genomeAGff = null;", js)


if __name__ == "__main__":
    unittest.main()
