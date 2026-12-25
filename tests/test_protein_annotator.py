import tempfile
import unittest
from pathlib import Path

from app import protein_annotator as pa
from app import summary_report as sr


class ProteinAnnotatorTests(unittest.TestCase):
    def test_hgvs_and_grantham_scoring(self):
        c1 = pa.parse_hgvs_protein_change("p.Ala331Val", impact="MODERATE")
        self.assertEqual(c1["pos_aa"], 331)
        self.assertEqual(c1["ref_aa"], "A")
        self.assertEqual(c1["alt_aa"], "V")
        self.assertEqual(c1["grantham_score"], 64)
        self.assertEqual(c1["grantham_tier"], "moderately_conservative")

        c2 = pa.parse_hgvs_protein_change("p.Gln45*", impact="HIGH")
        self.assertEqual(c2["pos_aa"], 45)
        self.assertEqual(c2["grantham_tier"], "truncating")

        c3 = pa.parse_hgvs_protein_change("p.Gly1033Gly", impact="LOW")
        self.assertEqual(c3["grantham_score"], 0)
        self.assertEqual(c3["grantham_tier"], "synonymous")

    def test_five_species_domain_kb_benchmarks(self):
        # 1. Rice Hd16 via MSU ID -> RAP-DB lookup -> p.Ala331Val hits PF00069 / IPR000719
        hd16 = pa.annotate_gene_protein("LOC_Os03g57940", hgvs_p="p.Ala331Val", impact="MODERATE")
        self.assertEqual(hd16["uniprot_id"], "Q852L0")
        self.assertTrue(hd16["has_domain_hit"])
        self.assertTrue(any(d["pfam"] == "PF00069" for d in hd16["domain_hits"]))
        self.assertIn("<svg", hd16["domain_svg"])

        # 2. Maize RA3 p.Lys329Asn hits PF02358 / IPR003337 (Trehalose_PPase)
        ra3 = pa.annotate_gene_protein("Zm00001eb327910", hgvs_p="p.Lys329Asn", impact="MODERATE")
        self.assertEqual(ra3["uniprot_id"], "Q1W5S8")
        self.assertTrue(ra3["has_domain_hit"])
        self.assertTrue(any(d["pfam"] == "PF02358" for d in ra3["domain_hits"]))

        # 3. Arabidopsis BIG
        big = pa.annotate_gene_protein("AT3G02260")
        self.assertEqual(big["uniprot_id"], "Q9SRU2")
        self.assertGreaterEqual(len(big["domains"]), 5)

    def test_gff_extraction_and_domain_svg(self):
        with tempfile.TemporaryDirectory() as td:
            gff = Path(td) / "test.gff3"
            gff.write_text(
                "Chr1\tMSU\tgene\t1\t1500\t.\t+\t.\tID=LOC_Os01g01010;Note=Test%20kinase%20protein\n"
                "Chr1\tMSU\tmRNA\t1\t1500\t.\t+\t.\tID=LOC_Os01g01010.1;Parent=LOC_Os01g01010\n"
                "Chr1\tMSU\tCDS\t1\t903\t.\t+\t0\tParent=LOC_Os01g01010.1\n",
                encoding="utf-8",
            )
            meta = pa.extract_gff_gene_meta(str(gff), target_genes={"LOC_Os01g01010"})
            self.assertEqual(meta["LOC_OS01G01010"]["desc"], "Test kinase protein")
            self.assertEqual(meta["LOC_OS01G01010"]["cds_aa_len"], 300)

        svg = pa.render_domain_lollipop_svg(
            707,
            [{"ipr": "IPR000719", "pfam": "PF00069", "name": "Prot_kinase_dom", "start": 147, "end": 379, "hit": True}],
            pos_aa=331,
            hgvs_p="p.Ala331Val",
        )
        self.assertIn("<svg", svg)
        self.assertIn("Prot_kinase_dom", svg)
        self.assertIn("707 aa", svg)

    def test_summary_report_renders_protein_domains_and_links(self):
        with tempfile.TemporaryDirectory() as td:
            gff = Path(td) / "mini.gff3"
            gff.write_text(
                "Chr3\tMSU\tgene\t1\t3000\t.\t+\t.\tID=LOC_Os03g57940;Note=Casein%20kinase%201\n"
                "Chr3\tMSU\tgene\t4000\t7000\t.\t+\t.\tID=LOC_Os03g99999;Note=Uncloned%20zinc%20finger%20protein\n",
                encoding="utf-8",
            )
            res = {
                "job": {"id": "j1", "mode": "mutmap", "name": "Test", "config": {"gff_path": str(gff)}},
                "candidate_regions": [{"CHROM": "Chr3", "START": 1, "END": 10000, "PEAK_SNPINDEX": 1.0, "SIGNIFICANCE": "p99"}],
                "candidate_variants": [
                    {
                        "CHROM": "Chr3", "POSI": 1000, "REF": "C", "ALT": "T",
                        "IMPACT": "MODERATE", "EFFECT": "missense_variant",
                        "GENE": "LOC_Os03g57940", "HGVS_P": "p.Ala331Val",
                        "SNPINDEX": 1.0, "SIGNIFICANCE": "p99",
                    },
                    {
                        "CHROM": "Chr3", "POSI": 5000, "REF": "G", "ALT": "A",
                        "IMPACT": "MODERATE", "EFFECT": "missense_variant",
                        "GENE": "LOC_Os03g99999", "HGVS_P": "p.Gly120Arg",
                        "SNPINDEX": 0.9, "SIGNIFICANCE": "p95",
                    },
                ],
            }
            html_out = sr.build_cloning_summary_report_html(res, td, lang="zh")
            self.assertIn("蛋白功能 · 结构域 · 已克隆表型", html_out)
            self.assertIn("Uncloned zinc finger protein", html_out)
            self.assertIn("UniProt", html_out)


if __name__ == "__main__":
    unittest.main()
