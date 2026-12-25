from __future__ import annotations

import os
import random
import re
import tempfile
import unittest
from pathlib import Path

from app.models import TransgeneJobRequest
import app.transgene_analyzer as tg_mod

ROOT = Path(__file__).resolve().parent.parent
INDEX_HTML = ROOT / "app" / "static" / "index.html"
GUIDE_JS = ROOT / "app" / "static" / "guide.js"


class TransgeneMutMapLayoutAndCustomElementsTests(unittest.TestCase):
    def test_index_html_matches_mutmap_step_order_with_step4_custom_elements(self) -> None:
        html = INDEX_HTML.read_text(encoding="utf-8")
        # Step 2 contains WT/Target dual slots without nested Step 1/2/3 cards
        pos_step2 = html.index('id="step-card-samples"')
        pos_tg_box = html.index('id="express-transgene-box"')
        pos_step3 = html.index('id="step-card-params"')
        pos_tg_params = html.index('id="express-transgene-params-bar"')
        pos_tg_ref = html.index('id="tg-ref-section"')
        pos_step4 = html.index('id="step-card-transgene-vector"')
        pos_tg_panel = html.index('id="tg-panel-section"')
        pos_add_custom = html.index('id="btn-tg-add-custom-seq"')

        self.assertLess(pos_step2, pos_tg_box)
        self.assertLess(pos_tg_box, pos_step3)
        self.assertLess(pos_step3, pos_tg_params)
        self.assertLess(pos_tg_params, pos_tg_ref)
        self.assertLess(pos_tg_ref, pos_step4)
        self.assertLess(pos_step4, pos_tg_panel)
        self.assertLess(pos_tg_panel, pos_add_custom)

    def test_guide_js_follows_top_to_bottom_transgene_step_order(self) -> None:
        guide = GUIDE_JS.read_text(encoding="utf-8")
        self.assertRegex(guide, r'if \(s === 1\)\s*\{\s*if \(isTg\) return "#express-transgene-box";')
        self.assertRegex(guide, r'if \(s === 2\)\s*\{\s*if \(isTg\) return "#tg-ref-section";')
        self.assertRegex(guide, r'if \(s === 3\)\s*\{\s*if \(isTg\) return "#step-card-transgene-vector";')

    def test_custom_elements_model_combined_ref_and_pipeline_end_to_end(self) -> None:
        rng = random.Random(20261221)
        host_seq = "".join(rng.choice("ACGT") for _ in range(1000))
        custom_seq = "".join(rng.choice("ACGT") for _ in range(300))

        with tempfile.TemporaryDirectory() as tmp:
            ref_fa = os.path.join(tmp, "host.fa")
            sam_p = os.path.join(tmp, "Line_Custom.sam")
            work_dir = os.path.join(tmp, "work")
            out_dir = os.path.join(tmp, "out")
            Path(ref_fa).write_text(f">Chr1\n{host_seq}\n", encoding="utf-8")

            sam_lines = [
                "@HD\tVN:1.6\tSO:coordinate",
                "@SQ\tSN:Chr1\tLN:1000",
                "@SQ\tSN:My_Custom_Promoter\tLN:300",
            ]
            for i in range(6):
                sam_lines.append(
                    f"r{i}\t99\tMy_Custom_Promoter\t1\t60\t220M\t=\t1\t220\t{custom_seq[:220]}\t{'I'*220}"
                )
            Path(sam_p).write_text("\n".join(sam_lines) + "\n", encoding="utf-8")

            req = TransgeneJobRequest(
                name="CustomSeqTest",
                ref_path=ref_fa,
                vector_fasta_path=None,
                custom_elements=[{"name": "My Custom Promoter", "sequence": f">hdr\n{custom_seq}\n"}],
                use_builtin_tdna_panel=False,
                samples=[{"name": "Line_Custom", "alignment_path": sam_p}],
            )
            self.assertEqual(len(req.custom_elements), 1)

            combined = tg_mod._prepare_combined_ref_fasta(
                ref_fa,
                None,
                work_dir,
                use_builtin_tdna_panel=False,
                custom_elements=[{"name": "My Custom Promoter", "sequence": custom_seq}],
            )
            _, cseqs = tg_mod._read_fasta_dict(combined)
            self.assertIn("My_Custom_Promoter", cseqs)
            self.assertEqual(cseqs["My_Custom_Promoter"], custom_seq)

            summary = tg_mod.run_transgene_pipeline(
                {
                    "name": "CustomSeqTest",
                    "mode": "transgene",
                    "ref_path": ref_fa,
                    "vector_fasta_path": None,
                    "custom_elements": [{"name": "My Custom Promoter", "sequence": custom_seq}],
                    "use_builtin_tdna_panel": False,
                    "samples": [{"name": "Line_Custom", "alignment_path": sam_p}],
                    "out_format": "png",
                    "dpi": 120,
                },
                out_dir=out_dir,
            )
            self.assertEqual(summary["n_samples"], 1)
            self.assertEqual(summary["n_transgene_present"], 1)
            self.assertEqual(summary["tdna_screening"][0]["verdict"], "FAIL")
            self.assertGreaterEqual(summary["tdna_screening"][0]["max_contiguous_bp"], 200)


if __name__ == "__main__":
    unittest.main()
