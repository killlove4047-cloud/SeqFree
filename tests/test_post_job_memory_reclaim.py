"""任务完成后自动释放主进程日志缓冲、GC 与 WSL2 Linux 页缓存的专项回归测试。"""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import app.runner as runner_mod
from app.runner import JobManager, _job_uses_wsl, reclaim_wsl_page_cache

ROOT = Path(__file__).resolve().parents[1]


class TestPostJobMemoryReclaim(unittest.TestCase):
    def test_job_uses_wsl_classification(self):
        self.assertFalse(_job_uses_wsl({"mode": "mutmap", "job_type": "vcf"}))
        self.assertTrue(_job_uses_wsl({"mode": "mutmap", "job_type": "fastq_wsl"}))
        self.assertTrue(_job_uses_wsl({"mode": "transgene", "wt_fastq_r1": "/a/wt_1.fq.gz"}))
        self.assertTrue(_job_uses_wsl({"mode": "transgene", "samples": [{"name": "L1", "fastq_r1": "/a/1.fq.gz"}]}))
        self.assertFalse(_job_uses_wsl({"mode": "transgene", "samples": [{"name": "L1", "alignment_path": "/a/1.bam"}]}))
        self.assertTrue(_job_uses_wsl({"mode": "compare", "compare_input_mode": "two_genomes", "genome_engine": "auto"}))
        self.assertFalse(_job_uses_wsl({"mode": "compare", "compare_input_mode": "two_genomes", "genome_engine": "python_native"}))

    def test_reclaim_wsl_page_cache_command_and_skip_flag(self):
        with mock.patch.object(runner_mod.sys, "platform", "win32"), \
             mock.patch.object(runner_mod.shutil, "which", return_value="C:\\Windows\\System32\\wsl.exe"), \
             mock.patch.object(runner_mod.subprocess, "run", return_value=SimpleNamespace(returncode=0)) as mock_run:
            ok = reclaim_wsl_page_cache(wsl_distro="Ubuntu")
            self.assertTrue(ok)
            cmd = mock_run.call_args.args[0]
            self.assertEqual(cmd[:5], ["C:\\Windows\\System32\\wsl.exe", "-d", "Ubuntu", "-u", "root"])
            self.assertIn("drop_caches", cmd[-1])

        with mock.patch.object(runner_mod.sys, "platform", "win32"), \
             mock.patch.dict(os.environ, {"SEQFREE_SKIP_WSL_DROP_CACHES": "1"}), \
             mock.patch.object(runner_mod.subprocess, "run") as mock_run2:
            self.assertFalse(reclaim_wsl_page_cache(wsl_distro="Ubuntu"))
            mock_run2.assert_not_called()

    def test_reclaim_post_job_memory_frees_log_buffer_and_reads_from_disk(self):
        with tempfile.TemporaryDirectory() as tmp:
            runs_dir = os.path.join(tmp, "runs")
            job_id = "job_mem_reclaim"
            job_dir = os.path.join(runs_dir, job_id)
            os.makedirs(job_dir, exist_ok=True)
            jm = JobManager(project_root=str(ROOT), runs_dir=runs_dir)
            jm._jobs[job_id] = {
                "id": job_id,
                "status": "completed",
                "mode": "mutmap",
                "config": {"mode": "mutmap", "job_type": "vcf"},
            }
            jm._append_log(job_id, "step 1 ok")
            jm._append_log(job_id, "step 2 done")

            # 未落盘时不释放内存日志
            res_no_disk = jm._reclaim_post_job_memory(job_id, job_dir, {"mode": "mutmap", "job_type": "vcf"})
            self.assertFalse(res_no_disk["log_buffer_freed"])
            self.assertIn(job_id, jm._logs)

            # 落盘后释放内存日志，并可无缝从 job.log 读回
            (Path(job_dir) / "job.log").write_text("step 1 ok\nstep 2 done\n", encoding="utf-8")
            with mock.patch.object(runner_mod, "reclaim_wsl_page_cache", return_value=False) as mock_wsl:
                res_disk = jm._reclaim_post_job_memory(job_id, job_dir, {"mode": "mutmap", "job_type": "vcf"})
            mock_wsl.assert_not_called()
            self.assertTrue(res_disk["log_buffer_freed"])
            self.assertNotIn(job_id, jm._logs)
            self.assertEqual(jm.get_logs(job_id), ["step 1 ok", "step 2 done"])

            # WSL 任务会触发页缓存回收
            with mock.patch.object(runner_mod.sys, "platform", "win32"), \
                 mock.patch.object(runner_mod, "reclaim_wsl_page_cache", return_value=True) as mock_wsl2:
                res_wsl = jm._reclaim_post_job_memory(job_id, job_dir, {"mode": "mutmap", "job_type": "fastq_wsl"})
            mock_wsl2.assert_called_once()
            self.assertTrue(res_wsl["wsl_cache_dropped"])


if __name__ == "__main__":
    unittest.main()
