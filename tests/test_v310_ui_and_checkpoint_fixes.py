"""Regression tests for SeqFree 3.1.0 UI cross-mode isolation and worker checkpoint validation fixes."""

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path

from app.worker import (
    _compare_input_stamps,
    _diagnose_upstream_inputs,
    _file_signature,
    _save_upstream_checkpoint,
    _upstream_input_stamp,
    verified_upstream_vcf,
)

BASE = Path(__file__).resolve().parents[1]


class TestV310CheckpointFixes(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.cfg = {"mode": "mutmap", "job_type": "fastq_wsl"}
        for key in ("ref_path", "sample1_r1", "sample1_r2", "sample2_r1", "sample2_r2"):
            src = self.root / key
            src.write_text(f"data-{key}", encoding="utf-8")
            self.cfg[key] = str(src)
        (self.root / "upstream").mkdir()
        self.vcf = str(self.root / "out.vcf.gz")
        shutil.copy2(BASE / "sample_data" / "demo_mutmap_plus.vcf.gz", self.vcf)
        Path(self.vcf + ".csi").write_bytes(b"index")

    def tearDown(self):
        self._tmp.cleanup()

    def test_file_signature_strips_quotes_and_whitespace(self):
        p = Path(self.cfg["ref_path"])
        sig_plain = _file_signature(str(p))
        sig_quoted = _file_signature(f'  "{p}"  ')
        sig_single = _file_signature(f"'{p}'")
        self.assertEqual(sig_plain, sig_quoted)
        self.assertEqual(sig_plain, sig_single)

    def test_save_checkpoint_tolerates_mtime_only_drift(self):
        before = _upstream_input_stamp(self.cfg)
        self.assertIsNotNone(before)

        p = Path(self.cfg["sample2_r1"])
        st = p.stat()
        os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000_000))

        after = _upstream_input_stamp(self.cfg)
        status, detail = _compare_input_stamps(before, after)
        self.assertEqual(status, "mtime_only")
        self.assertIn("sample2_r1", detail)

        _save_upstream_checkpoint(self.root, self.cfg, before, self.vcf)
        ckpt = json.loads((self.root / "upstream" / "verified_vcf.json").read_text(encoding="utf-8"))
        self.assertEqual(ckpt["source"], after)
        self.assertEqual(verified_upstream_vcf(self.root, self.cfg), self.vcf)

    def test_save_checkpoint_rejects_content_replacement_with_detail(self):
        before = _upstream_input_stamp(self.cfg)
        p = Path(self.cfg["sample2_r2"])
        st = p.stat()
        p.write_bytes(b"Z" * st.st_size)
        os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns))

        with self.assertRaises(ValueError) as ctx:
            _save_upstream_checkpoint(self.root, self.cfg, before, self.vcf)
        self.assertIn("sample2_r2", str(ctx.exception))
        self.assertIn("内容指纹变化", str(ctx.exception))

    def test_save_checkpoint_rejects_none_stamp_with_detail(self):
        with self.assertRaises(ValueError) as ctx:
            _save_upstream_checkpoint(self.root, self.cfg, None, self.vcf)
        self.assertIn("启动前输入指纹为空", str(ctx.exception))

    def test_diagnose_missing_and_empty_inputs(self):
        bad_cfg = dict(self.cfg)
        bad_cfg["sample1_r1"] = str(self.root / "missing_file.fq.gz")
        empty = self.root / "empty.fq.gz"
        empty.write_bytes(b"")
        bad_cfg["sample2_r1"] = str(empty)
        self.assertIsNone(_upstream_input_stamp(bad_cfg))
        issues = _diagnose_upstream_inputs(bad_cfg)
        joined = " | ".join(issues)
        self.assertIn("sample1_r1", joined)
        self.assertIn("sample2_r1", joined)

    def test_worker_fail_fast_before_launching_wsl_or_bash(self):
        src = (BASE / "app" / "worker.py").read_text(encoding="utf-8")
        main_idx = src.find("def main(")
        self.assertGreater(main_idx, 0)
        main_src = src[main_idx:]
        guard_idx = main_src.find("if input_stamp is None:")
        wsl_idx = main_src.find("_run_wsl_script_via_stdin(")
        bash_idx = main_src.find("_run_local_bash_script_via_stdin(")
        self.assertGreater(guard_idx, 0)
        self.assertLess(guard_idx, wsl_idx)
        self.assertLess(guard_idx, bash_idx)


class TestV310ExpressUIIsolation(unittest.TestCase):
    def test_app_js_mode_isolation_guards(self):
        js = (BASE / "app" / "static" / "app.js").read_text(encoding="utf-8")
        # 1. syncExpressSingleBulkSlotUI hides Step 3 genome picker, WT dropbox, and notices
        self.assertIn('classList.toggle("hidden", Boolean(plan.singleBulk) || isGenomeCmp || isTg)', js)
        self.assertIn('if ($("express-notices") && (isGenomeCmp || isTg)) $("express-notices").classList.add("hidden");', js)
        self.assertIn('if ($("express-wt-files")) $("express-wt-files").classList.add("hidden");', js)
        # 2. renderExpressAnalysisUI isolates generic FASTQ bar, Step 3 genome picker, WT dropbox, and notices
        self.assertIn("const hideGenericExpressPanels = isTg || isGenomeCmp;", js)
        self.assertIn("const hideStep3GenomePicker = Boolean(state.express.singleBulk) || hideGenericExpressPanels;", js)
        self.assertIn('wtFilesEl.classList.toggle("hidden", Boolean(state.express.singleBulk));', js)
        self.assertIn('fqBarEl.classList.toggle("hidden", hideGenericExpressPanels);', js)
        self.assertIn('classList.toggle("hidden", hideStep3GenomePicker);', js)
        # 3. Stale FASTA warning filtered when reference genome is already resolved
        self.assertIn("const resolvedRef = resolveExpressFastqGenome();", js)
        self.assertIn('!ws.includes("以参考基因组为对照比对需要配套 FASTA")', js)


if __name__ == "__main__":
    unittest.main()
