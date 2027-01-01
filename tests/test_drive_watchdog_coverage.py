from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

import app.runner as runner_mod
from app.runner import JobManager, _collect_monitored_paths

ROOT = Path(__file__).resolve().parents[1]


class DriveWatchdogCoverageTests(unittest.TestCase):
    def setUp(self) -> None:
        self._prev_skip_drop = os.environ.get("SEQFREE_SKIP_WSL_DROP_CACHES")
        os.environ["SEQFREE_SKIP_WSL_DROP_CACHES"] = "1"

    def tearDown(self) -> None:
        if self._prev_skip_drop is None:
            os.environ.pop("SEQFREE_SKIP_WSL_DROP_CACHES", None)
        else:
            os.environ["SEQFREE_SKIP_WSL_DROP_CACHES"] = self._prev_skip_drop

    def _run_mock_job_until_watchdog_stops(
        self,
        jm: JobManager,
        job_id: str,
        job_dir: str,
        out_dir: str,
        worker_code: str,
        trigger_fn,
    ) -> dict | None:
        payload_path = os.path.join(job_dir, "payload.json")
        with open(payload_path, "w", encoding="utf-8") as fh:
            json.dump({}, fh)

        orig_popen = subprocess.Popen

        def fake_popen(*args, **kwargs):
            return orig_popen(
                [sys.executable, "-c", worker_code],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
            )

        orig_runner_popen = runner_mod.subprocess.Popen
        runner_mod.subprocess.Popen = fake_popen
        try:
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

            trigger_fn()

            t.join(timeout=15.0)
            if t.is_alive():
                jm._terminate_proc_safely(jm._procs.get(job_id))
                t.join(timeout=2.0)
                self.fail(f"Watchdog did not terminate job in time: job={jm.get_job(job_id)}")
        finally:
            runner_mod.subprocess.Popen = orig_runner_popen

        return jm.get_job(job_id)

    def test_collect_monitored_paths_transgene_stages(self) -> None:
        cfg = {
            "mode": "transgene",
            "ref_path": r"D:\ref\host.fa",
            "gff_path": r"D:\ref\host.gff3",
            "vector_fasta_path": r"E:\vec\pCAMBIA.fa",
            "wt_alignment_path": r"E:\wt\wt.bam",
            "wt_fastq_r1": r"E:\wt\wt_1.fq.gz",
            "wt_fastq_r2": r"E:\wt\wt_2.fq.gz",
            "upstream_work_dir": r"E:\work\tg_work",
            "samples": [
                {
                    "name": "L1",
                    "alignment_path": r"E:\samples\L1.bam",
                    "fastq_r1": r"E:\samples\L1_1.fq.gz",
                    "fastq_r2": r"E:\samples\L1_2.fq.gz",
                },
                {
                    "name": "L2",
                    "fastq_r1": r"E:\samples\L2_1.fq.gz",
                    "fastq_r2": r"E:\samples\L2_2.fq.gz",
                },
            ],
        }
        out_dir = r"D:\runs\tg_1\out"

        for stage in ("prepare", "align"):
            got = _collect_monitored_paths(cfg, stage, out_dir)
            for expected in (
                cfg["ref_path"],
                cfg["gff_path"],
                cfg["vector_fasta_path"],
                cfg["wt_alignment_path"],
                cfg["wt_fastq_r1"],
                cfg["wt_fastq_r2"],
                cfg["upstream_work_dir"],
                r"E:\samples\L1.bam",
                r"E:\samples\L1_1.fq.gz",
                r"E:\samples\L1_2.fq.gz",
                r"E:\samples\L2_1.fq.gz",
                r"E:\samples\L2_2.fq.gz",
                out_dir,
            ):
                self.assertIn(expected, got, f"stage={stage} missing {expected}")

        screen_got = _collect_monitored_paths(cfg, "screen", out_dir)
        for expected in (
            cfg["ref_path"],
            cfg["gff_path"],
            cfg["vector_fasta_path"],
            cfg["wt_alignment_path"],
            cfg["upstream_work_dir"],
            r"E:\samples\L1.bam",
            out_dir,
        ):
            self.assertIn(expected, screen_got)
        self.assertNotIn(r"E:\samples\L1_1.fq.gz", screen_got)
        self.assertNotIn(cfg["wt_fastq_r1"], screen_got)

        plot_got = _collect_monitored_paths(cfg, "plot", out_dir)
        for expected in (
            cfg["ref_path"],
            cfg["gff_path"],
            cfg["vector_fasta_path"],
            cfg["upstream_work_dir"],
            out_dir,
        ):
            self.assertIn(expected, plot_got)
        self.assertNotIn(r"E:\samples\L1.bam", plot_got)

    def test_collect_monitored_paths_fastq_wsl_includes_out_dir_in_upstream(self) -> None:
        cfg = {
            "job_type": "fastq_wsl",
            "mode": "mutmap",
            "sample1_r1": r"E:\fq\wt_1.fq.gz",
            "sample2_r1": r"E:\fq\mut_1.fq.gz",
            "ref_path": r"D:\ref\genome.fa",
            "upstream_work_dir": r"E:\work\up1",
        }
        out_dir = r"E:\runs\j1\out"
        for stage in ("queued", "upstream"):
            got = _collect_monitored_paths(cfg, stage, out_dir)
            self.assertIn(out_dir, got)
            self.assertIn(cfg["upstream_work_dir"], got)
            self.assertIn(cfg["sample2_r1"], got)

    def test_watchdog_transgene_sample_fastq_unplug_during_align(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            runs_dir = os.path.join(tmp, "runs")
            usb_dir = os.path.join(tmp, "usb_tg")
            os.makedirs(runs_dir, exist_ok=True)
            os.makedirs(usb_dir, exist_ok=True)

            ref_fa = os.path.join(tmp, "host.fa")
            s_r1 = os.path.join(usb_dir, "line1_1.fq.gz")
            s_r2 = os.path.join(usb_dir, "line1_2.fq.gz")
            for p in (ref_fa, s_r1, s_r2):
                with open(p, "wb") as fh:
                    fh.write(b"data")

            jm = JobManager(project_root=str(ROOT), runs_dir=runs_dir)
            jm._watchdog_interval = 0.05

            job_id = "tg_align_unplug"
            job_dir = os.path.join(runs_dir, job_id)
            out_dir = os.path.join(job_dir, "out")
            os.makedirs(out_dir, exist_ok=True)

            jm._jobs[job_id] = {
                "id": job_id,
                "name": "TG_Align_Unplug",
                "mode": "transgene",
                "status": "running",
                "stage": "align",
                "stage_label": "FASTQ 合并载体比对",
                "stage_states": {"align": "running"},
                "out_dir": out_dir,
                "created_at": "2026-12-21 07:30:00",
                "config": {
                    "mode": "transgene",
                    "ref_path": ref_fa,
                    "samples": [{"name": "Line_1", "fastq_r1": s_r1, "fastq_r2": s_r2}],
                },
            }

            def _trigger() -> None:
                time.sleep(0.1)
                os.remove(s_r1)

            job = self._run_mock_job_until_watchdog_stops(
                jm, job_id, job_dir, out_dir, "import time; time.sleep(10)", _trigger
            )
            self.assertIsNotNone(job)
            self.assertEqual(job["status"], "failed")
            self.assertEqual(job["stage"], "failed")
            self.assertIn("硬盘已断开或输入文件丢失", job.get("error", ""))

    def test_watchdog_transgene_vector_and_wt_bam_unplug_during_screen(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            runs_dir = os.path.join(tmp, "runs")
            usb_dir = os.path.join(tmp, "usb_tg_screen")
            os.makedirs(runs_dir, exist_ok=True)
            os.makedirs(usb_dir, exist_ok=True)

            ref_fa = os.path.join(tmp, "host.fa")
            vec_fa = os.path.join(usb_dir, "vector.fa")
            wt_bam = os.path.join(usb_dir, "wt.bam")
            s_bam = os.path.join(tmp, "line1.bam")
            for p in (ref_fa, vec_fa, wt_bam, s_bam):
                with open(p, "wb") as fh:
                    fh.write(b"data")

            jm = JobManager(project_root=str(ROOT), runs_dir=runs_dir)
            jm._watchdog_interval = 0.05

            job_id = "tg_screen_unplug"
            job_dir = os.path.join(runs_dir, job_id)
            out_dir = os.path.join(job_dir, "out")
            os.makedirs(out_dir, exist_ok=True)

            jm._jobs[job_id] = {
                "id": job_id,
                "name": "TG_Screen_Unplug",
                "mode": "transgene",
                "status": "running",
                "stage": "screen",
                "stage_label": "转基因成分与插入位点检测",
                "stage_states": {"screen": "running"},
                "out_dir": out_dir,
                "created_at": "2026-12-21 07:30:00",
                "config": {
                    "mode": "transgene",
                    "ref_path": ref_fa,
                    "vector_fasta_path": vec_fa,
                    "wt_alignment_path": wt_bam,
                    "samples": [{"name": "Line_1", "alignment_path": s_bam}],
                },
            }

            def _trigger() -> None:
                time.sleep(0.1)
                os.remove(vec_fa)

            job = self._run_mock_job_until_watchdog_stops(
                jm, job_id, job_dir, out_dir, "import time; time.sleep(10)", _trigger
            )
            self.assertIsNotNone(job)
            self.assertEqual(job["status"], "failed")
            self.assertIn("硬盘已断开或输入文件丢失", job.get("error", ""))

    def test_watchdog_dynamic_upstream_work_dir_unplug(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            runs_dir = os.path.join(tmp, "runs")
            dyn_work = os.path.join(tmp, "usb_work_dir")
            os.makedirs(runs_dir, exist_ok=True)
            os.makedirs(dyn_work, exist_ok=True)

            ref_fa = os.path.join(tmp, "host.fa")
            fq1 = os.path.join(tmp, "mut_1.fq.gz")
            with open(ref_fa, "wb") as fh:
                fh.write(b"ref")
            with open(fq1, "wb") as fh:
                fh.write(b"fq")

            jm = JobManager(project_root=str(ROOT), runs_dir=runs_dir)
            jm._watchdog_interval = 0.05

            job_id = "dyn_work_unplug"
            job_dir = os.path.join(runs_dir, job_id)
            out_dir = os.path.join(job_dir, "out")
            os.makedirs(out_dir, exist_ok=True)

            jm._jobs[job_id] = {
                "id": job_id,
                "name": "Dyn_Work_Unplug",
                "mode": "mutmap",
                "status": "running",
                "stage": "upstream",
                "stage_label": "FASTQ → VCF",
                "stage_states": {"upstream": "running"},
                "out_dir": out_dir,
                "created_at": "2026-12-21 07:30:00",
                "config": {
                    "job_type": "fastq_wsl",
                    "mode": "mutmap",
                    "ref_path": ref_fa,
                    "sample2_r1": fq1,
                },
            }

            worker_code = (
                "import time; "
                f"print('@@WORK_DIR:' + {dyn_work!r} + '@@', flush=True); "
                "time.sleep(10)"
            )

            def _trigger() -> None:
                deadline = time.time() + 5.0
                while time.time() < deadline:
                    cur = jm.get_job(job_id) or {}
                    if cur.get("upstream_work_dir") == dyn_work:
                        break
                    time.sleep(0.02)
                self.assertEqual((jm.get_job(job_id) or {}).get("upstream_work_dir"), dyn_work)
                time.sleep(0.1)
                shutil.rmtree(dyn_work)

            job = self._run_mock_job_until_watchdog_stops(
                jm, job_id, job_dir, out_dir, worker_code, _trigger
            )
            self.assertIsNotNone(job)
            self.assertEqual(job["status"], "failed")
            self.assertIn("硬盘已断开或输入文件丢失", job.get("error", ""))

    def test_watchdog_out_dir_unplug_during_fastq_upstream(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            runs_dir = os.path.join(tmp, "runs")
            usb_out = os.path.join(tmp, "usb_out_dir")
            os.makedirs(runs_dir, exist_ok=True)
            os.makedirs(usb_out, exist_ok=True)

            fq1 = os.path.join(tmp, "mut_1.fq.gz")
            with open(fq1, "wb") as fh:
                fh.write(b"fq")

            jm = JobManager(project_root=str(ROOT), runs_dir=runs_dir)
            jm._watchdog_interval = 0.05

            job_id = "out_dir_upstream_unplug"
            job_dir = os.path.join(runs_dir, job_id)
            os.makedirs(job_dir, exist_ok=True)

            jm._jobs[job_id] = {
                "id": job_id,
                "name": "OutDir_Upstream_Unplug",
                "mode": "mutmap",
                "status": "running",
                "stage": "upstream",
                "stage_label": "FASTQ → VCF",
                "stage_states": {"upstream": "running"},
                "out_dir": usb_out,
                "created_at": "2026-12-21 07:30:00",
                "config": {
                    "job_type": "fastq_wsl",
                    "mode": "mutmap",
                    "sample2_r1": fq1,
                },
            }

            def _trigger() -> None:
                time.sleep(0.1)
                shutil.rmtree(usb_out)

            job = self._run_mock_job_until_watchdog_stops(
                jm, job_id, job_dir, usb_out, "import time; time.sleep(10)", _trigger
            )
            self.assertIsNotNone(job)
            self.assertEqual(job["status"], "failed")
            self.assertIn("硬盘已断开或输入文件丢失", job.get("error", ""))

    def test_watchdog_dynamic_work_dir_drive_root_vanishes_before_subdir_exists(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            runs_dir = os.path.join(tmp, "runs")
            os.makedirs(runs_dir, exist_ok=True)

            fq1 = os.path.join(tmp, "mut_1.fq.gz")
            with open(fq1, "wb") as fh:
                fh.write(b"fq")

            jm = JobManager(project_root=str(ROOT), runs_dir=runs_dir)
            jm._watchdog_interval = 0.05

            job_id = "dyn_drive_root_unplug"
            job_dir = os.path.join(runs_dir, job_id)
            out_dir = os.path.join(job_dir, "out")
            os.makedirs(out_dir, exist_ok=True)

            synthetic_work_dir = r"Z:\MutMapStudio_Work\dyn_drive_root_unplug"
            drive_state = {"online": True}
            orig_exists = runner_mod.os.path.exists

            def fake_exists(path_arg):
                norm = os.path.normcase(str(path_arg))
                if norm == "z:\\":
                    return drive_state["online"]
                if norm.startswith("z:\\"):
                    return False
                return orig_exists(path_arg)

            jm._jobs[job_id] = {
                "id": job_id,
                "name": "Dyn_Drive_Root_Unplug",
                "mode": "mutmap",
                "status": "running",
                "stage": "upstream",
                "stage_label": "FASTQ → VCF",
                "stage_states": {"upstream": "running"},
                "out_dir": out_dir,
                "created_at": "2026-12-21 07:30:00",
                "config": {
                    "job_type": "fastq_wsl",
                    "mode": "mutmap",
                    "sample2_r1": fq1,
                },
            }

            worker_code = (
                "import time; "
                f"print('@@WORK_DIR:' + {synthetic_work_dir!r} + '@@', flush=True); "
                "time.sleep(10)"
            )

            def _trigger() -> None:
                deadline = time.time() + 5.0
                while time.time() < deadline:
                    cur = jm.get_job(job_id) or {}
                    if cur.get("upstream_work_dir") == synthetic_work_dir:
                        break
                    time.sleep(0.02)
                self.assertEqual((jm.get_job(job_id) or {}).get("upstream_work_dir"), synthetic_work_dir)
                time.sleep(0.1)
                drive_state["online"] = False

            runner_mod.os.path.exists = fake_exists
            try:
                job = self._run_mock_job_until_watchdog_stops(
                    jm, job_id, job_dir, out_dir, worker_code, _trigger
                )
            finally:
                runner_mod.os.path.exists = orig_exists

            self.assertIsNotNone(job)
            self.assertEqual(job["status"], "failed")
            self.assertIn("硬盘已断开或输入文件丢失", job.get("error", ""))


if __name__ == "__main__":
    unittest.main()
