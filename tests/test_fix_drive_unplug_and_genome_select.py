from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from app.genome_hub import GenomeHubManager
from app.runner import JobManager

ROOT = Path(__file__).resolve().parents[1]


class DriveUnplugAndGenomeSelectTests(unittest.TestCase):
    def test_drive_unplug_watchdog_terminates_running_job_and_marks_failed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            runs_dir = os.path.join(tmp, "runs")
            data_dir = os.path.join(tmp, "usb_clean_data")
            os.makedirs(runs_dir, exist_ok=True)
            os.makedirs(data_dir, exist_ok=True)

            fq1 = os.path.join(data_dir, "mut_1.fq.gz")
            fq2 = os.path.join(data_dir, "mut_2.fq.gz")
            with open(fq1, "wb") as fh:
                fh.write(b"dummy1")
            with open(fq2, "wb") as fh:
                fh.write(b"dummy2")

            jm = JobManager(project_root=str(ROOT), runs_dir=runs_dir)
            jm._watchdog_interval = 0.05

            job_id = "unplug_test_job"
            job_dir = os.path.join(runs_dir, job_id)
            out_dir = os.path.join(job_dir, "out")
            os.makedirs(out_dir, exist_ok=True)

            jm._jobs[job_id] = {
                "id": job_id,
                "name": "Unplug_Test",
                "mode": "mutmap",
                "status": "running",
                "stage": "upstream",
                "stage_label": "上游基因组比对与去重",
                "stage_states": {"upstream": "running"},
                "out_dir": out_dir,
                "created_at": "2026-12-18 17:30:00",
                "config": {
                    "job_type": "fastq_wsl",
                    "mode": "mutmap",
                    "sample2_r1": fq1,
                    "sample2_r2": fq2,
                },
            }

            # 模拟独立子进程长时间运行（未打开 fq1 句柄，便于测试删除模拟拔盘）
            payload_path = os.path.join(job_dir, "payload.json")
            with open(payload_path, "w", encoding="utf-8") as fh:
                json.dump({}, fh)

            orig_popen = subprocess.Popen

            def fake_popen(*args, **kwargs):
                return orig_popen(
                    [sys.executable, "-c", "import time; time.sleep(10)"],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                )

            import app.runner as runner_mod
            orig_runner_popen = runner_mod.subprocess.Popen
            runner_mod.subprocess.Popen = fake_popen
            try:
                import threading
                t = threading.Thread(
                    target=jm._run_worker_inner,
                    args=(job_id, job_dir, out_dir, payload_path, None, False),
                    daemon=True,
                )
                t.start()
                deadline = time.time() + 5.0
                while job_id not in jm._procs and time.time() < deadline:
                    time.sleep(0.02)
                self.assertIn(job_id, jm._procs, "Mock worker process did not start")
                time.sleep(0.1)
                os.remove(fq1)
                t.join(timeout=15.0)
                if t.is_alive():
                    jm._terminate_proc_safely(jm._procs.get(job_id))
                    t.join(timeout=2.0)
                    self.fail(f"Watchdog did not terminate job in time: job={jm.get_job(job_id)}")
            finally:
                runner_mod.subprocess.Popen = orig_runner_popen

            job = jm.get_job(job_id)
            self.assertIsNotNone(job)
            self.assertEqual(job["status"], "failed")
            self.assertEqual(job["stage"], "failed")
            self.assertIn("硬盘已断开或输入文件丢失", job.get("error", ""))

    def test_upstream_fast_sh_has_online_verification_and_truncation_guards(self) -> None:
        sh_path = ROOT / "app" / "upstream_fast.sh"
        raw = sh_path.read_bytes()
        self.assertNotIn(b"\r\n", raw)
        txt = raw.decode("utf-8")
        self.assertIn("_verify_inputs_online()", txt)
        self.assertIn("prefetch.log", txt)
        self.assertIn("Input/output error", txt)
        self.assertIn("可能中途拔盘或文件截断", txt)

        if os.name == "nt":
            try:
                probe = subprocess.run(["wsl", "-l", "-q"], capture_output=True, timeout=5)
                if probe.returncode == 0:
                    p_posix = f"/mnt/{str(sh_path)[0].lower()}{str(sh_path)[2:].replace(os.sep, '/')}"
                    res = subprocess.run(["wsl", "-d", "Ubuntu", "--", "bash", "-n", p_posix], capture_output=True, text=True, timeout=8)
                    if res.returncode == 0 or "Ubuntu" not in (res.stderr or ""):
                        self.assertEqual(res.returncode, 0, res.stderr)
            except subprocess.TimeoutExpired:
                pass

    def test_genome_hub_maize_fallback_scan_and_missing_override_warning(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            runs_dir = os.path.join(tmp, "runs")
            storage_dir = os.path.join(tmp, "genomes")
            maize_dir = os.path.join(storage_dir, "Maize_B73_v5")
            os.makedirs(runs_dir, exist_ok=True)
            os.makedirs(maize_dir, exist_ok=True)

            # 写入一个超过 5MB 的稀疏 FASTA 文件（无 GFF3 也应可一键选用）
            fa_path = os.path.join(maize_dir, "Custom_B73_v5.fa")
            with open(fa_path, "wb") as fh:
                fh.seek(5_500_000)
                fh.write(b">chr1\nACGT\n")

            hub = GenomeHubManager(project_root=str(ROOT), runs_dir=runs_dir)
            hub.set_storage_dir(storage_dir)
            st = hub.list_genomes()
            maize = next(g for g in st["genomes"] if g["id"] == "maize_b73")
            self.assertTrue(maize["is_ready"])
            self.assertEqual(maize["status"], "ready")
            self.assertEqual(os.path.abspath(maize["fasta_path"]), os.path.abspath(fa_path))

            # 测试失效的 local_overrides 给出明确提示
            hub._local_overrides["wheat_iwgsc"] = {
                "fasta_path": r"Z:\MissingDrive\wheat.fa",
                "gff_path": "",
            }
            st2 = hub.list_genomes()
            wheat = next(g for g in st2["genomes"] if g["id"] == "wheat_iwgsc")
            self.assertFalse(wheat["is_ready"])
            self.assertEqual(wheat["status"], "error")
            self.assertIn("MissingDrive", wheat["local_missing_path"])
            self.assertIn("请检查外置硬盘", wheat["message"])

    def test_frontend_genome_select_contracts(self) -> None:
        app_js = (ROOT / "app" / "static" / "app.js").read_text(encoding="utf-8")
        mod_dir = ROOT / "app" / "static" / "modules"
        if mod_dir.is_dir():
            app_js += "\n" + "\n".join(p.read_text(encoding="utf-8") for p in sorted(mod_dir.glob("*.js")))
        html = (ROOT / "app" / "static" / "index.html").read_text(encoding="utf-8")

        self.assertIn("barley_morex3", app_js)
        self.assertNotIn('"barley_morex"', app_js)
        self.assertIn("Boolean(g.is_ready || g.status === \"ready\") && g.fasta_path", app_js)
        self.assertIn("if (typeof renderExpressRefAsWtPills === \"function\") renderExpressRefAsWtPills();", app_js)
        self.assertRegex(html, r"app\.js\?v=\d+\.\d+\.\d+(?:\.\d+)?")


if __name__ == "__main__":
    unittest.main()
