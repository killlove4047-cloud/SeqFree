"""回归测试：验证 `python -s -m app.main` 实机启动路由上下文、坏盘 OSError 容错、目录热切换与前端弹窗重试态。"""

from __future__ import annotations

import json
import os
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock
from urllib.request import urlopen

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


def _pick_ephemeral_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


class TestMainModuleLaunchAndResilience(unittest.TestCase):
    def test_real_python_m_app_main_launch_serves_all_core_apis(self):
        """按 SeqFree.exe / Launch_SeqFree_Debug.bat 真实方式 `python -s -m app.main` 启动并实测全部核心路由返回 200。"""
        port = _pick_ephemeral_port()
        with tempfile.TemporaryDirectory(prefix="seqfree_launch_smoke_") as tmpdir:
            env = os.environ.copy()
            env["SEQFREE_RUNS_DIR"] = tmpdir
            env["PYTHONUTF8"] = "1"
            env["PYTHONIOENCODING"] = "utf-8"
            env["PYTHONNOUSERSITE"] = "1"
            env["MPLBACKEND"] = "Agg"
            env["PYTHONPATH"] = os.pathsep.join(
                [str(PROJECT_ROOT), str(PROJECT_ROOT / "vendor" / "MutMap-master")]
            )
            proc = subprocess.Popen(
                [sys.executable, "-s", "-m", "app.main", "--no-browser", "--port", str(port)],
                cwd=str(PROJECT_ROOT),
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
            try:
                base = f"http://127.0.0.1:{port}"
                ready = False
                last_err = None
                deadline = time.time() + 25.0
                while time.time() < deadline:
                    if proc.poll() is not None:
                        out, err = proc.communicate(timeout=3)
                        self.fail(f"python -m app.main 异常提前退出 (code={proc.returncode})\nSTDOUT:\n{out}\nSTDERR:\n{err}")
                    try:
                        with urlopen(f"{base}/api/health", timeout=2.0) as resp:
                            if resp.status == 200:
                                data = json.loads(resp.read().decode("utf-8"))
                                if data.get("status") == "ok":
                                    ready = True
                                    break
                    except Exception as exc:
                        last_err = exc
                        time.sleep(0.25)

                if not ready:
                    proc.terminate()
                    out, err = proc.communicate(timeout=5)
                    self.fail(f"/api/health 未在 25s 内返回 200 (last_err={last_err})\nSTDOUT:\n{out}\nSTDERR:\n{err}")

                # 核对全部首屏与弹窗核心 GET 路由均返回 200 且可正常解析
                checks = [
                    ("/api/genomes", lambda d: isinstance(d.get("genomes"), list) and len(d["genomes"]) >= 20 and bool(d.get("storage_dir"))),
                    ("/api/upstream/drives", lambda d: isinstance(d.get("drives"), list)),
                    ("/api/jobs", lambda d: isinstance(d.get("jobs"), list)),
                    ("/api/settings/runs-dir", lambda d: bool(d.get("active_runs_dir"))),
                    ("/api/transgene/elements", lambda d: isinstance(d.get("elements"), list) and len(d["elements"]) >= 40),
                    ("/api/pheno-db/status", lambda d: int(d.get("total_indexed_genes", 0)) > 0),
                    ("/api/upstream/cache", lambda d: "total_gb" in d),
                    ("/api/upstream/vcf-archive", lambda d: "archive_dir" in d),
                    ("/api/upstream/reusable-bams", lambda d: isinstance(d.get("bams"), list)),
                    ("/api/system/hardware", lambda d: "ram" in d and "drives" in d),
                ]
                for path, validator in checks:
                    with urlopen(f"{base}{path}", timeout=15.0) as resp:
                        self.assertEqual(resp.status, 200, f"{path} 未返回 200")
                        payload = json.loads(resp.read().decode("utf-8"))
                        self.assertTrue(validator(payload), f"{path} 载荷校验失败: {str(payload)[:200]}")
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait(timeout=3)
                for strm in (proc.stdout, proc.stderr):
                    if strm is not None:
                        try:
                            strm.close()
                        except OSError:
                            pass

    def test_genome_hub_rebind_runs_dir_updates_cfg_path_and_reloads(self):
        from app.genome_hub import GenomeHubManager

        with tempfile.TemporaryDirectory() as d1, tempfile.TemporaryDirectory() as d2:
            custom_dir_2 = os.path.join(d2, "custom_genomes_store")
            os.makedirs(custom_dir_2, exist_ok=True)
            with open(os.path.join(d2, "genome_hub_config.json"), "w", encoding="utf-8") as fh:
                json.dump({"storage_dir": custom_dir_2, "local_overrides": {}, "custom_genomes": []}, fh)

            gh = GenomeHubManager(project_root=str(PROJECT_ROOT), runs_dir=d1)
            self.assertEqual(os.path.normcase(gh._cfg_path), os.path.normcase(os.path.join(d1, "genome_hub_config.json")))

            gh.rebind_runs_dir(d2)
            self.assertEqual(os.path.normcase(gh.runs_dir), os.path.normcase(d2))
            self.assertEqual(os.path.normcase(gh._cfg_path), os.path.normcase(os.path.join(d2, "genome_hub_config.json")))
            self.assertEqual(os.path.normcase(gh.get_storage_dir()), os.path.normcase(custom_dir_2))

    def test_disk_scan_functions_survive_single_entry_oserror(self):
        from app.upstream_pipeline import discover_reusable_wt_bams, list_archived_vcfs

        with tempfile.TemporaryDirectory() as tmpdir:
            arch = os.path.join(tmpdir, "vcf_archive")
            os.makedirs(arch, exist_ok=True)
            good_vcf = os.path.join(arch, "sample_ok.vcf.gz")
            bad_vcf = os.path.join(arch, "sample_bad.vcf.gz")
            with open(good_vcf, "wb") as fh:
                fh.write(b"ok")
            with open(bad_vcf, "wb") as fh:
                fh.write(b"bad")

            real_stat = os.stat

            def flaky_stat(path, *args, **kwargs):
                if str(path).endswith("sample_bad.vcf.gz"):
                    raise OSError("Simulated broken drive sector")
                return real_stat(path, *args, **kwargs)

            with mock.patch("app.upstream_pipeline.os.stat", side_effect=flaky_stat):
                res = list_archived_vcfs(tmpdir)
            self.assertEqual(res["count"], 1)
            self.assertEqual(res["items"][0]["filename"], "sample_ok.vcf.gz")

            with mock.patch("glob.glob", side_effect=OSError("Simulated locked BitLocker drive")):
                bams = discover_reusable_wt_bams(tmpdir)
            self.assertIsInstance(bams, list)

    def test_collect_nearby_snp_positions_uses_sqlite_and_streaming_without_load_json(self):
        from app.routers.phenotype_primers import _collect_nearby_snp_positions

        with tempfile.TemporaryDirectory() as tmpdir:
            cmp_dir = os.path.join(tmpdir, "compare")
            os.makedirs(cmp_dir, exist_ok=True)
            # 1. SQLite 优先路径
            db_path = os.path.join(cmp_dir, "differential_variants.sqlite3")
            conn = sqlite3.connect(db_path)
            conn.execute("CREATE TABLE variants (id INTEGER PRIMARY KEY, chrom TEXT, pos INTEGER)")
            conn.executemany(
                "INSERT INTO variants (chrom, pos) VALUES (?, ?)",
                [("Chr1", 100), ("Chr1", 1050), ("Chr1", 1120), ("Chr2", 1060)],
            )
            conn.commit()
            conn.close()

            hits = _collect_nearby_snp_positions(tmpdir, "Chr1", 1000, radius=150)
            self.assertEqual(hits, {1050, 1120})

            # 2. 无 SQLite 时走流式 JSON（不调用 result_cache.load_json）
            os.remove(db_path)
            json_path = os.path.join(cmp_dir, "differential_variants.json")
            with open(json_path, "w", encoding="utf-8") as fh:
                json.dump(
                    [
                        {"chrom": "Chr1", "pos": 920},
                        {"chrom": "Chr1", "pos": 1080},
                        {"chrom": "Chr1", "pos": 5000},
                    ],
                    fh,
                )
            with mock.patch("app.result_cache.load_json", side_effect=AssertionError("不得全量 load_json")):
                hits2 = _collect_nearby_snp_positions(tmpdir, "Chr1", 1000, radius=150)
            self.assertEqual(hits2, {920, 1080})

    def test_frontend_modals_and_tables_have_inline_retry_and_no_false_hw_toast(self):
        hw_src = (PROJECT_ROOT / "app" / "static" / "modules" / "hardware_env.js").read_text(encoding="utf-8")
        app_src = (PROJECT_ROOT / "app" / "static" / "app.js").read_text(encoding="utf-8")
        cw_src = (PROJECT_ROOT / "app" / "static" / "modules" / "chrom_window_tables.js").read_text(encoding="utf-8")

        self.assertIn("btn-hw-retry-inline", hw_src)
        self.assertIn("const ok = await refreshHardwareReport", hw_src)
        self.assertIn("btn-kb-retry-inline", app_src)
        self.assertIn("btn-jobs-retry-inline", app_src)
        self.assertIn("btn-cache-retry-inline", app_src)
        self.assertIn("btn-results-retry-inline", app_src)
        self.assertIn("btn-cmpg-retry-inline", app_src)
        self.assertIn("btn-cmpv-retry-inline", app_src)
        self.assertIn("loadAndRenderTransgenePanel", app_src)
        self.assertIn("btn-cs-retry-inline", cw_src)
        self.assertIn("btn-sw-retry-inline", cw_src)


if __name__ == "__main__":
    unittest.main()
