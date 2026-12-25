from __future__ import annotations

import gzip
import os
import tempfile
import unittest

from app.express_helper import auto_attach_sibling_annotations, analyze_express_attachments
from app.genome_hub import guess_sibling_annotation


class TestSiblingAnnotationDetection(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, name, data=b"x"):
        path = os.path.join(self.folder, name)
        with open(path, "wb") as fh:
            fh.write(data)
        return path

    def test_exact_maize_b73_basename_auto_matches_gff3(self):
        fasta = self.write("Zea_mays_B73_v5.fa", b">1\nACGT\n")
        gff = self.write("Zea_mays_B73_v5.gff3", b"##gff-version 3\n")
        result = guess_sibling_annotation(fasta)
        self.assertTrue(result["matched"])
        self.assertEqual(os.path.abspath(gff), result["gff_path"])
        self.assertEqual("same_basename", result["match_type"])

    def test_case_insensitive_and_compressed_sidecar(self):
        fasta = self.write("Zea_mays_B73_v5.FA.GZ", b"")
        gff = self.write("zea_mays_b73_v5.GFF3.GZ", gzip.compress(b"##gff-version 3\n"))
        result = guess_sibling_annotation(fasta)
        self.assertTrue(result["matched"])
        self.assertEqual(os.path.abspath(gff), result["gff_path"])

    def test_prefers_gff3_over_gtf_for_same_stem(self):
        fasta = self.write("ref.fa", b">chr1\nACGT\n")
        gff = self.write("ref.gff3", b"##gff-version 3\n")
        self.write("ref.gtf", b"chr1\ttest\tgene\t1\t4\t.\t+\t.\tgene_id \"g1\";\n")
        result = guess_sibling_annotation(fasta)
        self.assertTrue(result["matched"])
        self.assertEqual(os.path.abspath(gff), result["gff_path"])

    def test_single_nonmatching_annotation_is_suggestion_not_auto_match(self):
        fasta = self.write("B73_v5.fa", b">1\nACGT\n")
        gff = self.write("annotation.gff3", b"##gff-version 3\n")
        result = guess_sibling_annotation(fasta)
        self.assertFalse(result["matched"])
        self.assertEqual(os.path.abspath(gff), result["suggested_path"])
        self.assertTrue(result["needs_confirmation"])

    def test_multiple_nonmatching_annotations_are_not_guessed(self):
        fasta = self.write("B73_v5.fa", b">1\nACGT\n")
        self.write("B73_v4.gff3", b"##gff-version 3\n")
        self.write("B73_v5_old.gff3", b"##gff-version 3\n")
        result = guess_sibling_annotation(fasta)
        self.assertFalse(result["matched"])
        self.assertTrue(result["ambiguous"])
        self.assertEqual(2, len(result["candidates"]))

    def test_express_attachments_auto_add_matching_annotation(self):
        fasta = self.write("Zea_mays_B73_v5.fa", b">1\nACGT\n")
        gff = self.write("Zea_mays_B73_v5.gff3", b"##gff-version 3\n")
        paths, auto_paths, suggestions = auto_attach_sibling_annotations([fasta])
        self.assertIn(gff, paths)
        self.assertEqual([gff], auto_paths)
        self.assertEqual([], suggestions)


    def test_express_analysis_marks_auto_matched_annotation(self):
        fasta = self.write("Zea_mays_B73_v5.fa", b">1\nACGT\n")
        gff = self.write("Zea_mays_B73_v5.gff3", b"##gff-version 3\n")
        result = analyze_express_attachments([fasta], intent="mutmap", genome_hub=None)
        matched = [x for x in result["attachments"] if x["role"] == "gff"]
        self.assertEqual(1, len(matched))
        self.assertEqual(os.path.abspath(gff), matched[0]["path"])
        self.assertTrue(matched[0]["auto_matched"])

    def test_express_does_not_guess_when_multiple_fastas(self):
        fa1 = self.write("B73_v5.fa", b">1\nACGT\n")
        fa2 = self.write("B73_v4.fa", b">1\nACGT\n")
        gff = self.write("B73_v5.gff3", b"##gff-version 3\n")
        paths, auto_paths, suggestions = auto_attach_sibling_annotations([fa1, fa2])
        self.assertEqual([fa1, fa2], paths)
        self.assertEqual([], auto_paths)
        self.assertEqual([], suggestions)

    def test_express_fastq_rejects_multiple_fastas_or_gffs(self):
        wt1 = self.write("wt_1.fq", b"@r1/1\nACGT\n+\nIIII\n")
        wt2 = self.write("wt_2.fq", b"@r1/2\nACGT\n+\nIIII\n")
        mut1 = self.write("mut_1.fq", b"@r2/1\nACGT\n+\nIIII\n")
        mut2 = self.write("mut_2.fq", b"@r2/2\nACGT\n+\nIIII\n")
        fa1 = self.write("Arabidopsis_TAIR10.fa", b">1\nACGT\n")
        fa2 = self.write("Zm_B73.fa", b">1\nACGT\n")
        res = analyze_express_attachments(
            paths=[fa1, fa2],
            wt_paths=[wt1, wt2],
            mut_paths=[mut1, mut2],
            intent="mutmap",
            genome_hub=None,
        )
        self.assertFalse(res["ready"])
        self.assertTrue(any("只保留一套参考基因组" in w for w in res["warnings"]))

    def test_app_js_clears_previous_project_and_reference(self):
        from pathlib import Path
        app_js = (Path(__file__).resolve().parents[1] / "app" / "static" / "app.js").read_text(encoding="utf-8")
        self.assertIn("resetExpressDraft({ silent: true })", app_js)
        self.assertIn("function setExpressLocalFasta(fastaPath)", app_js)
        self.assertIn("function setExpressHubGenome(genomeId)", app_js)
        self.assertIn("stripExpressReferenceFiles({ removeFasta: true, removeGff: true })", app_js)


if __name__ == "__main__":
    unittest.main()
