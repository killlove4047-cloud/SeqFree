"""专业调参页同步基因编辑靶点验证、转基因残留检测与首页快捷卡的专项回归测试。"""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import app.main as main_mod
from app.models import TransgeneJobRequest, TransgeneSampleInput

ROOT = Path(__file__).resolve().parents[1]


class TestSetupProSyncTargetsAndTransgene(unittest.TestCase):
    def test_transgene_request_accepts_advanced_thresholds(self):
        req = TransgeneJobRequest(
            name="tg_adv_test",
            ref_path="/tmp/ref.fa",
            samples=[TransgeneSampleInput(name="L1", alignment_path="/tmp/l1.bam")],
            dedup_pcr=False,
            host_mask_pad_bp=200,
            host_endogenous_exclude_ratio=0.75,
            conda_env="mutmap",
        )
        self.assertFalse(req.dedup_pcr)
        self.assertEqual(req.host_mask_pad_bp, 200)
        self.assertAlmostEqual(req.host_endogenous_exclude_ratio, 0.75)
        self.assertEqual(req.conda_env, "mutmap")

    def test_html_and_js_have_synced_setup_panels_and_quick_cards(self):
        html = (ROOT / "app" / "static" / "index.html").read_text(encoding="utf-8")
        js = (ROOT / "app" / "static" / "app.js").read_text(encoding="utf-8")

        for dom_id in (
            "card-entry-mutmap",
            "card-entry-compare",
            "card-entry-transgene",
            "card-entry-twogenomes",
            "card-entry-rawdata",
            "card-entry-cleandata",
            "card-entry-latest",
            "setup-cmp-targets-card",
            "setup-cmp-targets-list",
            "up-compare-targets-card",
            "up-cmp-targets-list",
            "setup-mode-transgene",
            "tg-demo-links",
            "stg-ref-path",
            "stg-host-pad-bp",
            "stg-host-exclude-ratio",
            "stg-dedup-pcr",
            "btn-stg-start",
        ):
            self.assertIn(f'id="{dom_id}"', html, f"Missing id={dom_id} in index.html")

        self.assertIn('data-setup-mode="transgene"', html)
        self.assertIn('data-genome-target="setup_transgene"', html)
        self.assertEqual(html.count("<div"), html.count("</div>"))
        self.assertEqual(html.count("<section"), html.count("</section>"))

        for marker in (
            "bindSetupTransgeneEvents",
            'mode === "transgene"',
            "editing_targets: mode === \"compare\" ? getValidExpressEditingTargets() : []",
            "editing_targets: getValidExpressEditingTargets()",
            "card-entry-transgene",
            "card-entry-twogenomes",
            "host_mask_pad_bp",
            "host_endogenous_exclude_ratio",
            "dedup_pcr",
        ):
            self.assertIn(marker, js, f"Missing {marker} in app.js")

    def test_fastapi_transgene_job_forwards_advanced_thresholds(self):
        with tempfile.TemporaryDirectory() as tmp:
            ref = Path(tmp) / "ref.fa"
            gff = Path(tmp) / "ref.gff3"
            bam = Path(tmp) / "s1.bam"
            ref.write_text(">chr1\nACGTACGT\n", encoding="utf-8")
            gff.write_text("##gff-version 3\nchr1\t.\tgene\t1\t8\t.\t+\t.\tID=G1\n", encoding="utf-8")
            bam.write_bytes(b"BAM")

            captured = {}

            def fake_submit(cfg):
                captured.update(cfg)
                return {"id": "mock_tg_job", "status": "queued", "config": cfg}

            req = TransgeneJobRequest(
                name="ProTG",
                ref_path=str(ref),
                gff_path=str(gff),
                samples=[TransgeneSampleInput(name="L1", alignment_path=str(bam))],
                dedup_pcr=False,
                host_mask_pad_bp=150,
                host_endogenous_exclude_ratio=0.65,
                conda_env="mutmap",
                threads=4,
            )
            from app.routers import transgene as tg_router
            with mock.patch.object(tg_router, "_submit_once", side_effect=fake_submit), \
                 mock.patch("app.upstream_pipeline.detect_upstream_env", return_value={"can_run_wsl": True, "tools": {"samtools": True, "minibwa": True, "fastp": True}}):
                resp = main_mod.api_create_transgene_job(req)
            self.assertEqual(resp["job"]["id"], "mock_tg_job")
            self.assertFalse(captured.get("dedup_pcr"))
            self.assertEqual(captured.get("host_mask_pad_bp"), 150)
            self.assertAlmostEqual(captured.get("host_endogenous_exclude_ratio"), 0.65)
            self.assertEqual(captured.get("threads"), 4)
            self.assertEqual(captured.get("conda_env"), "mutmap")


if __name__ == "__main__":
    unittest.main()
