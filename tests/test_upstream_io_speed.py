"""Tests for Windows storage I/O detection, safe sequential fallback, and /tmp spill thresholds."""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.upstream_pipeline import (
    can_use_wsl_fast_tmp,
    choose_upstream_work_dir,
    generate_upstream_bundle,
    list_available_work_drives,
    probe_windows_drive_io,
    resolve_safe_parallel_samples,
)


class TestUpstreamIOSpeed(unittest.TestCase):
    def test_probe_windows_drives_on_host(self):
        if os.name != "nt":
            self.skipTest("Windows only")
        d_info = probe_windows_drive_io("D:\\")
        e_info = probe_windows_drive_io("E:\\")
        f_info = probe_windows_drive_io("F:\\")
        self.assertEqual(d_info["drive"], "D:")
        self.assertFalse(d_info["is_slow_io"])
        self.assertTrue(d_info["is_ssd"])
        if os.path.isdir("E:\\"):
            self.assertFalse(e_info["is_slow_io"])
            self.assertTrue(e_info["is_ssd"])
        if os.path.isdir("F:\\"):
            self.assertTrue(f_info["is_slow_io"])
            self.assertTrue(f_info["is_usb"])

    def test_resolve_safe_parallel_samples_protects_slow_io(self):
        if os.name != "nt":
            self.skipTest("Windows only")
        with tempfile.TemporaryDirectory() as tmp:
            p1 = Path(tmp) / "s1_1.fq"
            p2 = Path(tmp) / "s2_1.fq"
            p1.write_text("@r\nACGT\n+\nIIII\n", encoding="ascii")
            p2.write_text("@r\nACGT\n+\nIIII\n", encoding="ascii")

            def fake_probe(path_or_drv):
                s = str(path_or_drv).upper()
                if s.startswith("F:"):
                    return {"drive": "F:", "bus_type": "USB", "is_usb": True, "is_hdd": False, "is_ssd": False, "is_slow_io": True, "storage_tag": "USB 外置盘", "storage_tag_en": "USB External"}
                return {"drive": "E:", "bus_type": "NVMe", "is_usb": False, "is_hdd": False, "is_ssd": True, "is_slow_io": False, "storage_tag": "NVMe 固态", "storage_tag_en": "NVMe SSD"}

            with patch("app.upstream_pipeline.probe_windows_drive_io", side_effect=fake_probe):
                # 虚构路径与 linux_server 不应被禁用并发
                ok_virt, msg_virt = resolve_safe_parallel_samples(True, ["WT_1.fq.gz"], ["F2_1.fq.gz"], work_dir=r"F:\work", target_env="wsl")
                self.assertTrue(ok_virt)
                self.assertIsNone(msg_virt)

                ok_srv, msg_srv = resolve_safe_parallel_samples(True, [str(p1)], [str(p2)], work_dir=r"F:\work", target_env="linux_server")
                self.assertTrue(ok_srv)
                self.assertIsNone(msg_srv)

                # 真实双样本 + 慢速 work_dir（假设 F: 盘存在）应自动切单样本顺序
                if os.path.isdir("F:\\"):
                    ok_slow, msg_slow = resolve_safe_parallel_samples(True, [str(p1)], [str(p2)], work_dir=r"F:\MutMapStudio_Work\t1", target_env="wsl")
                    self.assertFalse(ok_slow)
                    self.assertIn("单样本满核顺序比对", msg_slow or "")

                # 真实双样本 + 高速 E: 应保持并发
                if os.path.isdir("E:\\"):
                    ok_fast, msg_fast = resolve_safe_parallel_samples(True, [str(p1)], [str(p2)], work_dir=r"E:\MutMapStudio_Work\t1", target_env="wsl")
                    self.assertTrue(ok_fast)
                    self.assertIsNone(msg_fast)

    def test_can_use_wsl_fast_tmp_thresholds(self):
        with tempfile.TemporaryDirectory() as tmp:
            fq_a = Path(tmp) / "a.fq"
            fq_b = Path(tmp) / "b.fq"
            fq_gz = Path(tmp) / "c.fq.gz"
            fq_a.write_bytes(b"A")
            fq_b.write_bytes(b"B")
            fq_gz.write_bytes(b"C")

            # 模拟：10079 (26 GB) + SC247 (19 GB)，宿主机 D: 剩 52.0 GB
            gb = 1024 ** 3
            size_map = {
                str(fq_a): 26 * gb,
                str(fq_b): 19 * gb,
                str(fq_gz): 17.7 * gb,
            }
            with patch("app.upstream_pipeline.os.path.getsize", side_effect=lambda p: int(size_map[p])), \
                 patch("app.upstream_pipeline.detect_wsl_host_drive_free_gb", return_value=("D:", 52.0)):
                # 顺序模式下按单样本估算：26 * 0.55 * 1.2 + 15 ≈ 32.16 GB <= 52 GB -> True
                ok_seq, msg_seq = can_use_wsl_fast_tmp([str(fq_a)], [str(fq_b)], parallel_samples=False)
                self.assertTrue(ok_seq, msg_seq)
                self.assertIn("单样本峰值安全余量", msg_seq)

                # 并发模式下两样本相加：45 * 0.55 * 1.2 + 15 ≈ 44.7 GB <= 52 GB -> True
                ok_par, _ = can_use_wsl_fast_tmp([str(fq_a)], [str(fq_b)], parallel_samples=True)
                self.assertTrue(ok_par)

                # 单样本 .fq.gz (17.7 GB)：17.7 * 1.5 * 1.2 + 15 ≈ 46.86 GB <= 52 GB -> True
                ok_gz, _ = can_use_wsl_fast_tmp([], [str(fq_gz)], parallel_samples=False)
                self.assertTrue(ok_gz)

    def test_list_and_choose_work_drive_prefers_fast_ssd(self):
        if os.name != "nt":
            self.skipTest("Windows only")
        info = list_available_work_drives(os.getcwd())
        e_entry = next((d for d in info["drives"] if d["drive"] == "E:"), None)
        if e_entry and e_entry["free_gb"] >= 80.0 and e_entry["is_ssd"]:
            self.assertEqual(info["auto_default_drive"], "E:")

        with tempfile.TemporaryDirectory() as tmp:
            f_fake = Path(tmp) / "s_1.fq"
            f_fake.write_bytes(b"0")
            gb = 1024 ** 3
            with patch("app.upstream_pipeline._get_fixed_windows_drives", return_value=[("D:\\", 52 * gb), ("E:\\", 141 * gb)]), \
                 patch("app.upstream_pipeline.shutil.disk_usage", side_effect=lambda p: type("U", (), {"free": (1447 if str(p).upper().startswith("F:") else 141 if str(p).upper().startswith("E:") else 52) * gb})()), \
                 patch("app.upstream_pipeline.probe_windows_drive_io", side_effect=lambda p: {"drive": str(p)[:2].upper(), "is_ssd": not str(p).upper().startswith("F:"), "is_slow_io": str(p).upper().startswith("F:"), "bus_type": "USB" if str(p).upper().startswith("F:") else "NVMe", "storage_tag": "", "storage_tag_en": ""}):
                # 输入总计 ~40 GB -> required ~100 GB，应优先选 E: (141 GB NVMe) 而非 C:/D:
                with patch("app.upstream_pipeline.os.path.getsize", return_value=40 * gb):
                    chosen, _ = choose_upstream_work_dir(r"C:\runs\j1\upstream\work", "j1", hint_paths=[str(f_fake)])
                    self.assertTrue(chosen.upper().startswith("E:\\MUTMAPSTUDIO_WORK\\"))

                # 输入总计 ~80 GB -> required ~200 GB，E: (141 GB) 不足而 D: (52 GB) 不足，应回退到最大空闲盘 E: 或其他盘
                with patch("app.upstream_pipeline.os.path.getsize", return_value=80 * gb):
                    chosen2, _ = choose_upstream_work_dir(r"C:\runs\j2\upstream\work", "j2", hint_paths=[str(f_fake)])
                    self.assertTrue(chosen2.upper().startswith(("E:\\", "F:\\")))

    def test_real_rice_bundle_and_wsl_bash_syntax(self):
        r1 = r"F:\mutmap-测试数据-Gemini\10079\10079_1_clean.fq"
        r2 = r"F:\mutmap-测试数据-Gemini\10079\10079_2_clean.fq"
        s1 = r"F:\mutmap-测试数据-Gemini\sc247-hd16\SC247_1_clean.fq"
        s2 = r"F:\mutmap-测试数据-Gemini\sc247-hd16\SC247_2_clean.fq"
        ref = r"D:\genome\NIP_MSU7\NIP_MSU7.fa"
        if not all(os.path.isfile(p) for p in (r1, r2, s1, s2, ref)):
            self.skipTest("Real rice dataset not present on host")
        with tempfile.TemporaryDirectory() as tmp:
            b = generate_upstream_bundle(tmp, {
                "data_type": "clean",
                "mode": "mutmap",
                "aligner": "minibwa",
                "ref_path": ref,
                "sample1_r1": r1,
                "sample1_r2": r2,
                "sample2_r1": s1,
                "sample2_r2": s2,
                "out_dir": r"E:\MutMapStudio_Work\dry_run_test",
                "target_env": "wsl",
            })
            self.assertFalse(b["parallel_samples"])
            self.assertIsNotNone(b["parallel_notice"])
            self.assertIn('PARALLEL_SAMPLES="false"', b["script_content"])
            self.assertIn('USE_NATIVE_FAST_TMP="true"', b["script_content"])
            self.assertNotIn(b"\r", Path(b["run_script_path"]).read_bytes())

            # Validate generated script syntax with WSL bash -n
            proc = subprocess.run(
                ["wsl", "-d", "Ubuntu", "--", "bash", "-n"],
                input=b["script_content"].encode("utf-8"),
                capture_output=True,
                timeout=20,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr.decode("utf-8", errors="replace"))


if __name__ == "__main__":
    unittest.main()
