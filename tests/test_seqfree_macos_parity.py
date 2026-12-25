from __future__ import annotations

import os
import signal
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import app.genome_compare as gc_mod
import app.hardware_check as hw_mod
import app.runner as runner_mod
import app.upstream_pipeline as up_mod
import app.win_dialog as wd_mod
import app.worker as worker_mod

ROOT = Path(__file__).resolve().parents[1]


class TestSeqFreeMacOSParity(unittest.TestCase):
    """Verify SeqFree 3.0.0 macOS native parity across upstream FASTQ, minimap2, killpg, dialogs, and CJK fonts."""

    def test_upstream_env_and_bundle_on_darwin(self) -> None:
        up_mod.invalidate_upstream_env_cache()
        with mock.patch.object(up_mod.sys, "platform", "darwin"), mock.patch.object(
            up_mod.shutil, "which", side_effect=lambda t, path=None: f"/opt/homebrew/bin/{t}"
        ):
            env = up_mod.detect_upstream_env(conda_env="mutmap", force_refresh=True)
            self.assertTrue(env["can_run_wsl"])
            self.assertEqual(env["execution_mode"], "local_posix")
            self.assertEqual(env["default_distro"], "macOS Local")
            self.assertTrue(env["has_minimap2"])

        with tempfile.TemporaryDirectory() as tmp:
            ref = Path(tmp) / "ref.fa"
            s1_r1 = Path(tmp) / "wt_1.fq.gz"
            s1_r2 = Path(tmp) / "wt_2.fq.gz"
            s2_r1 = Path(tmp) / "mut_1.fq.gz"
            s2_r2 = Path(tmp) / "mut_2.fq.gz"
            for p in (ref, s1_r1, s1_r2, s2_r1, s2_r2):
                p.write_text("@read1\nACGT\n+\nIIII\n", encoding="utf-8")
            bundle = up_mod.generate_upstream_bundle(
                os.path.join(tmp, "scripts"),
                {
                    "target_env": "local_posix",
                    "data_type": "raw",
                    "mode": "mutmap",
                    "aligner": "bwa",
                    "ref_path": str(ref),
                    "sample1_r1": str(s1_r1),
                    "sample1_r2": str(s1_r2),
                    "sample2_r1": str(s2_r1),
                    "sample2_r2": str(s2_r2),
                    "out_dir": os.path.join(tmp, "work"),
                },
            )
            script = bundle["script_content"]
            self.assertNotIn("\r", script)
            self.assertIn("SeqFree", script)
            self.assertIn('WSL_TARGET="false"', script)
            self.assertNotIn("mapfile", script)
            self.assertIn("export -f call_one_chunk call_variants sha256_hash", script)

    def test_genome_compare_runner_dialog_hardware_and_fonts(self) -> None:
        # runner.py killpg
        mgr = runner_mod.JobManager.__new__(runner_mod.JobManager)
        fake_proc = mock.MagicMock(pid=42424)
        fake_proc.poll.return_value = None
        fake_proc.wait.return_value = 0
        with mock.patch.object(runner_mod.sys, "platform", "darwin"), mock.patch.object(
            runner_mod.os, "killpg", create=True
        ) as m_killpg:
            mgr._terminate_proc_safely(fake_proc)
            m_killpg.assert_called_once_with(42424, signal.SIGTERM)

        # win_dialog.py activate + list guard
        fake_dlg = mock.MagicMock(returncode=0, stdout="/Users/demo/only_one.fq.gz\n")
        with mock.patch.object(wd_mod.sys, "platform", "darwin"), mock.patch.object(
            wd_mod.subprocess, "run", return_value=fake_dlg
        ) as m_run:
            res = wd_mod.open_native_multi_file_dialog(language="zh")
            self.assertEqual(res, ["/Users/demo/only_one.fq.gz"])
            self.assertIn("tell current application to activate", m_run.call_args.args[0][2])
            self.assertIn("if class of chosenFiles is not list then set chosenFiles to {chosenFiles}", m_run.call_args.args[0][2])

        # hardware_check.py native RAM text
        with mock.patch.object(hw_mod.sys, "platform", "darwin"):
            rep = hw_mod.evaluate_hardware_profile(
                cpu_cores=10,
                total_ram_gb=32.0,
                avail_ram_gb=20.0,
                wsl_ram_gb=32.0,
                wsl_ram_custom=False,
                drives=[{"drive": "/", "free_gb": 300.0, "total_gb": 500.0, "is_system_c": False, "is_ssd": True, "is_usb": False}],
            )
            joined = str(rep["capabilities"]) + str(rep["recommendations"])
            self.assertNotIn(".wslconfig", joined)
            self.assertNotIn("WSL2 默认分配", joined)
            self.assertNotIn("PhenoBSA", joined)

        # CJK fonts in all 3 plot modules (edit_analyzer stripped in 1.4.0)
        for rel in ("app/bsa_algorithms.py", "app/compare_analyzer.py", "app/phenotype_linker.py"):
            self.assertIn("PingFang SC", (ROOT / rel).read_text(encoding="utf-8"), f"{rel} missing PingFang SC")
        self.assertFalse((ROOT / "app" / "edit_analyzer.py").exists())

        # main.py POSIX lock & local_posix (delegated to routers/upstream.py)
        main_txt = (ROOT / "app" / "main.py").read_text(encoding="utf-8")
        up_router_txt = (ROOT / "app" / "routers" / "upstream.py").read_text(encoding="utf-8")
        self.assertIn("fcntl.flock", main_txt)
        self.assertIn('cfg_dict["target_env"] = "local_posix"', main_txt + "\n" + up_router_txt)

        # genome_compare.py local minimap2 helper exists
        self.assertTrue(hasattr(gc_mod, "_align_genomes_local_minimap2"))


if __name__ == "__main__":
    unittest.main()
