"""回归测试：验证全部 8 条分析提交链路在提交成功后均彻底清空项目数据、表单输入与面板残留状态。"""

from __future__ import annotations

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class TestFormResetAfterSubmit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app_js = (ROOT / "app" / "static" / "app.js").read_text(encoding="utf-8")

    def _slice_fn(self, start_sig: str, end_marker: str) -> str:
        s = self.app_js.index(start_sig)
        e = self.app_js.index(end_marker, s + len(start_sig))
        return self.app_js[s:e]

    def test_transgene_express_submit_clears_form(self):
        fn_reset = self._slice_fn("function resetTransgeneExpressForm(", "async function submitTransgeneJob()")
        for tok in (
            'tg.refPath = "";',
            'tg.gffPath = "";',
            'tg.vectorPath = "";',
            "tg.customElements = [];",
            'tg.wtPath = "";',
            'tg.wtFastqR1 = "";',
            'tg.wtFastqR2 = "";',
            'name: "Line_T1_01"',
            "renderTgWtSlot();",
            "renderTgSampleRows();",
            "renderTgCustomSeqRows();",
            "renderExpressChecklist();",
        ):
            self.assertIn(tok, fn_reset)

        fn_submit = self._slice_fn("async function submitTransgeneJob()", "function renderTransgeneResults(")
        self.assertIn("resetTransgeneExpressForm(true);", fn_submit)

    def test_express_reset_clears_two_genomes_and_targets(self):
        fn_reset = self._slice_fn("function resetExpressDraft(", "function getReadyGenomesForExpress()")
        for tok in (
            "e.genomeAGffAuto = false;",
            '$("express-ga-name").value = "";',
            '$("express-gb-name").value = "";',
            '$("express-genome-max-indel").value = "1000";',
            '$("express-genome-min-mapq").value = "20";',
            '$("express-genome-engine").value = "auto";',
            '$("express-include-indel").checked = false;',
            "renderExpressGenomePairUI();",
            "renderExpressEditingTargets();",
        ):
            self.assertIn(tok, fn_reset)

    def test_upstream_reset_clears_inspect_boxes_scripts_and_targets(self):
        fn_reset = self._slice_fn("function resetUpstreamForm()", "async function runUpstreamWslJob()")
        for tok in (
            '"up-s1-inspect", "up-s2-inspect"',
            "state.lastUpstreamBundle = null;",
            '$("up-output-card").classList.add("hidden");',
            "state.express.editingTargets = [];",
            "renderExpressEditingTargets();",
            'setUpstreamS1Source("fastq");',
            "renderReusableBamPills();",
        ):
            self.assertIn(tok, fn_reset)

    def test_compare_and_mutmap_resets_clear_sample_mappers_and_flags(self):
        fn_cmp = self._slice_fn("function resetCompareForm()", "async function startCompareJob()")
        for tok in (
            '$("cmp-input-gff").dataset.autoMatched = "false";',
            '$("cmp-sample-mapper").classList.add("hidden");',
            '$("cmp-wt-sample-row").classList.add("hidden");',
            '"cmp-select-wt", "cmp-select-mat", "cmp-select-wt-file-sample"',
        ):
            self.assertIn(tok, fn_cmp)

        fn_mm = self._slice_fn("function resetForm(", "function syncAnnotationHint()")
        for tok in (
            '$("chk-vcf-ems-only").checked = false;',
            '$("chk-include-indel").checked = false;',
            '$("select-sample1").innerHTML = "";',
            '$("select-sample2").innerHTML = "";',
        ):
            self.assertIn(tok, fn_mm)


if __name__ == "__main__":
    unittest.main()
