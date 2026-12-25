from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from app.hardware_check import capture_compute_snapshot
from app.runner import JobManager
from app.summary_report import (
    REPORT_LAYOUT_MARKER,
    _collect_compute_info,
    build_cloning_summary_report_html,
)


class ReportComputeEnvTests(unittest.TestCase):
    def test_capture_compute_snapshot_fields(self) -> None:
        snap = capture_compute_snapshot()
        self.assertTrue(snap["os"])
        self.assertTrue(snap["cpu_model"])
        self.assertGreaterEqual(int(snap["cpu_cores"]), 1)
        self.assertGreater(float(snap["ram_total_gb"]), 0.0)
        self.assertTrue(snap["python_version"])

    def test_collect_compute_info_parses_perf_wsl_and_logs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            job_dir = Path(tmp) / "demo_job"
            out_dir = job_dir / "out"
            qc_dir = job_dir / "upstream" / "work" / "qc"
            out_dir.mkdir(parents=True)
            qc_dir.mkdir(parents=True)

            (job_dir / "payload.json").write_text(
                json.dumps(
                    {
                        "compute_env": {
                            "os": "Windows 11 (x64)",
                            "cpu_model": "Intel Test CPU",
                            "cpu_cores": 12,
                            "ram_total_gb": 31.8,
                            "ram_avail_gb": 20.1,
                            "wsl_ram_gb": 22.9,
                            "python_version": "3.12.16",
                        },
                        "config": {"aligner": "minibwa", "job_type": "fastq_wsl", "wsl_distro": "Ubuntu"},
                    }
                ),
                encoding="utf-8",
            )
            (job_dir / "wsl_runtime.json").write_text(
                json.dumps({"execution_mode": "wsl", "distro": "Ubuntu"}),
                encoding="utf-8",
            )
            (qc_dir / "performance.tsv").write_text(
                "index_sec\tqc_align_sec\tcall_sec\ttotal_sec\tcpu\tsamples_parallel\tmap_threads_each\tsort_mem_each\tfastp_stream\n"
                "0\t1705\t142\t1847\t12\t2\t6\t512M\tfalse\n",
                encoding="utf-8",
            )
            (job_dir / "job.log").write_text(
                "[调度] CPU 12/12 · 可用 23409 MiB · 2 路样本 · 每路比对 6 线程 · 排序 2×512M · fastp 流式 false\n"
                "[变异检测] 基因组 119667750 bp / 7 条序列，切分 40 个区块，12 路并行\n",
                encoding="utf-8",
            )

            res = {"job": {"id": "demo_job", "name": "Demo", "mode": "mutmap"}}
            info = _collect_compute_info(res, str(out_dir))
            self.assertEqual(info["cpu_model"], "Intel Test CPU")
            self.assertEqual(info["cpu_cores"], 12)
            self.assertEqual(info["ram_total_gb"], 31.8)
            self.assertEqual(info["runtime_avail_ram_gb"], 22.9)
            self.assertEqual(info["used_threads"], 12)
            self.assertEqual(info["samples_parallel"], 2)
            self.assertEqual(info["map_threads_each"], 6)
            self.assertEqual(info["sort_mem_spec"], "2×512M")
            self.assertEqual(info["call_parallel"], 12)
            self.assertEqual(info["exec_env"], "WSL2 (Ubuntu)")
            self.assertEqual(info["aligner"], "minibwa")
            self.assertEqual(info["upstream_timing"]["total_sec"], 1847)

            zh_html = build_cloning_summary_report_html(res, str(out_dir), lang="zh")
            en_html = build_cloning_summary_report_html(res, str(out_dir), lang="en")
            for html_text in (zh_html, en_html):
                self.assertIn(REPORT_LAYOUT_MARKER, html_text)
                self.assertIn("compute-env-banner", html_text)
                self.assertIn("Intel Test CPU", html_text)
                self.assertIn("31.8 GB", html_text)
                self.assertIn("22.9 GB", html_text)
                self.assertIn("2×512M", html_text)
                self.assertIn("WSL2 (Ubuntu)", html_text)

    def test_transgene_report_and_tg_align_log(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            job_dir = Path(tmp) / "tg_job"
            out_dir = job_dir / "out"
            out_dir.mkdir(parents=True)
            (job_dir / "job.log").write_text(
                "[tg_align] 调度：比对器=bwa-mem2 · 映射 8 线程 · 排序 2×512M · 可用内存 16384 MiB · 排序临时目录 /tmp/s\n",
                encoding="utf-8",
            )
            res = {
                "job": {
                    "id": "tg_job",
                    "name": "TG Demo",
                    "mode": "transgene",
                    "compute_env": {
                        "os": "Windows 11 (x64)",
                        "cpu_model": "AMD Test CPU",
                        "cpu_cores": 16,
                        "ram_total_gb": 64.0,
                        "python_version": "3.12.16",
                    },
                },
                "transgene": {},
            }
            html_zh = build_cloning_summary_report_html(res, str(out_dir), lang="zh")
            self.assertIn("compute-env-banner", html_zh)
            self.assertIn("AMD Test CPU", html_zh)
            self.assertIn("64.0 GB", html_zh)
            self.assertIn("2×512M", html_zh)
            self.assertIn("bwa-mem2", html_zh)
            self.assertIn("sec-tg-compute", html_zh)

    def test_job_manager_persists_compute_env_in_job_and_payload(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            jm = JobManager(project_root=tmp, runs_dir=tmp)
            vcf = os.path.join(tmp, "demo.vcf")
            with open(vcf, "w", encoding="utf-8") as fh:
                fh.write("##fileformat=VCFv4.2\n#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\tFORMAT\tWT\tMUT\n")
            with mock.patch.object(jm, "_run_worker_thread", return_value=None):
                job = jm.create_and_start_job({"mode": "mutmap", "vcf_path": vcf})
            self.assertIn("compute_env", job)
            self.assertGreaterEqual(int(job["compute_env"].get("cpu_cores") or 0), 1)
            payload_path = os.path.join(tmp, job["id"], "payload.json")
            payload = json.loads(Path(payload_path).read_text(encoding="utf-8"))
            self.assertEqual(payload["compute_env"], job["compute_env"])


if __name__ == "__main__":
    unittest.main()
