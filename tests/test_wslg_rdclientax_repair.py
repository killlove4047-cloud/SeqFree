"""WSLg rdclientax.dll 损坏检测、guiApplications=false 止血与自动修复专项测试。"""

from __future__ import annotations

import os
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from app.wsl_memory_config import ensure_wslconfig_disable_gui_apps
from app.wslg_health import (
    check_and_repair_wslg_rdclientax,
    inspect_rdclientax_dll,
    validate_pe_file,
)


def _make_minimal_pe64(total_size: int = 131072) -> bytes:
    """构造一个结构合法的最小 PE64 (AMD64) 二进制测试文件。"""
    buf = bytearray(total_size)
    buf[0:2] = b"MZ"
    e_lfanew = 0x80
    struct.pack_into("<I", buf, 0x3C, e_lfanew)
    buf[e_lfanew : e_lfanew + 4] = b"PE\x00\x00"
    # COFF Header: Machine=0x8664 (AMD64), NumberOfSections=1, SizeOfOptionalHeader=0xF0
    struct.pack_into("<HHIIIHH", buf, e_lfanew + 4, 0x8664, 1, 0, 0, 0, 0xF0, 0x2022)
    sec_off = e_lfanew + 24 + 0xF0
    buf[sec_off : sec_off + 5] = b".text"
    # SizeOfRawData=512, PointerToRawData=1024
    struct.pack_into("<II", buf, sec_off + 16, 512, 1024)
    return bytes(buf)


class TestWslgRdclientaxRepair(unittest.TestCase):
    def test_validate_pe_file_valid_and_corrupt(self):
        with tempfile.TemporaryDirectory() as tmp:
            good = Path(tmp) / "good.dll"
            good.write_bytes(_make_minimal_pe64())
            self.assertEqual(validate_pe_file(str(good)), (True, "ok"))

            tiny = Path(tmp) / "tiny.dll"
            tiny.write_bytes(b"MZ" + b"\x00" * 100)
            ok, reason = validate_pe_file(str(tiny))
            self.assertFalse(ok)
            self.assertTrue(reason.startswith("too_small:"))

            bad_magic = Path(tmp) / "bad.dll"
            bad_magic.write_bytes(b"XX" * 40000)
            self.assertEqual(validate_pe_file(str(bad_magic)), (False, "bad_dos_header"))

            bad_sec = Path(tmp) / "trunc.dll"
            data = bytearray(_make_minimal_pe64())
            struct.pack_into("<II", data, 0x80 + 24 + 0xF0 + 16, 999999, 1024)
            bad_sec.write_bytes(data)
            ok2, reason2 = validate_pe_file(str(bad_sec))
            self.assertFalse(ok2)
            self.assertTrue(reason2.startswith("section_out_of_bounds:"))

    def test_inspect_not_applicable_and_corrupt_cases(self):
        with tempfile.TemporaryDirectory() as tmp:
            pf = Path(tmp) / "PF"
            sr = Path(tmp) / "Windows"
            pf.mkdir()
            (sr / "System32").mkdir(parents=True)

            # 1. 无 WSL 目录且无 System32 DLL -> not_applicable
            res0 = inspect_rdclientax_dll(program_files=str(pf), system_root=str(sr))
            self.assertEqual(res0["status"], "not_applicable")

            # 2. 有 msrdc.exe 但缺失 rdclientax.dll -> corrupted
            wsl_dir = pf / "WSL"
            wsl_dir.mkdir()
            (wsl_dir / "msrdc.exe").write_bytes(b"exe")
            res1 = inspect_rdclientax_dll(program_files=str(pf), system_root=str(sr))
            self.assertEqual(res1["status"], "corrupted")
            self.assertEqual(res1["corrupted_targets"][0]["reason"], "wsl_rdclientax_missing")

            # 3. DLL 存在且 PE 合法，但签名 HashMismatch -> corrupted
            dll = wsl_dir / "rdclientax.dll"
            dll.write_bytes(_make_minimal_pe64())
            with mock.patch(
                "app.wslg_health.verify_authenticode_signature",
                return_value={"status": "HashMismatch", "status_message": "hash mismatch", "subject": ""},
            ):
                res2 = inspect_rdclientax_dll(program_files=str(pf), system_root=str(sr), check_signature=True)
            self.assertEqual(res2["status"], "corrupted")
            self.assertEqual(res2["corrupted_targets"][0]["reason"], "sig_hashmismatch")

    def test_ensure_wslconfig_disable_gui_apps(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = os.path.join(tmp, ".wslconfig")
            # 空文件创建
            r1 = ensure_wslconfig_disable_gui_apps(config_path=cfg, platform_name="win32")
            self.assertTrue(r1["changed"])
            self.assertIn("[wsl2]\nguiApplications=false", Path(cfg).read_text(encoding="utf-8"))

            # 重复调用跳过
            r2 = ensure_wslconfig_disable_gui_apps(config_path=cfg, platform_name="win32")
            self.assertFalse(r2["changed"])
            self.assertEqual(r2["action"], "already_disabled")

            # 保留原有 memory= 追加 guiApplications=false
            Path(cfg).write_text("[wsl2]\nmemory=16GB\n", encoding="utf-8")
            r3 = ensure_wslconfig_disable_gui_apps(config_path=cfg, platform_name="win32")
            self.assertTrue(r3["changed"])
            txt3 = Path(cfg).read_text(encoding="utf-8")
            self.assertIn("memory=16GB", txt3)
            self.assertIn("guiApplications=false", txt3)

            # 已有 true 时：force=False 保留，force=True 覆盖
            Path(cfg).write_text("[wsl2]\nguiApplications=true\n", encoding="utf-8")
            r4 = ensure_wslconfig_disable_gui_apps(config_path=cfg, force=False, platform_name="win32")
            self.assertFalse(r4["changed"])
            r5 = ensure_wslconfig_disable_gui_apps(config_path=cfg, force=True, platform_name="win32")
            self.assertTrue(r5["changed"])
            self.assertIn("guiApplications=false", Path(cfg).read_text(encoding="utf-8"))

    def test_check_and_repair_auto_mitigates_and_caches(self):
        with tempfile.TemporaryDirectory() as tmp:
            pf = Path(tmp) / "PF"
            sr = Path(tmp) / "Windows"
            runs = Path(tmp) / "runs"
            cfg = Path(tmp) / ".wslconfig"
            wsl_dir = pf / "WSL"
            wsl_dir.mkdir(parents=True)
            (sr / "System32").mkdir(parents=True)
            runs.mkdir()
            (wsl_dir / "msrdc.exe").write_bytes(b"exe")
            # 写入截断损坏 DLL
            dll = wsl_dir / "rdclientax.dll"
            dll.write_bytes(b"CORRUPT" * 100)

            hidden_calls = []

            def fake_run_hidden(cmd, timeout_sec=300):
                hidden_calls.append(list(cmd))
                # 模拟 wsl --update 修复了 DLL
                dll.write_bytes(_make_minimal_pe64())
                return 0

            with mock.patch("app.wslg_health._run_hidden", side_effect=fake_run_hidden), \
                 mock.patch(
                     "app.wslg_health.verify_authenticode_signature",
                     return_value={"status": "Valid", "status_message": "", "subject": "Microsoft"},
                 ):
                r1 = check_and_repair_wslg_rdclientax(
                    str(runs),
                    auto_repair=True,
                    program_files=str(pf),
                    system_root=str(sr),
                    config_path=str(cfg),
                    platform_name="win32",
                )
                self.assertEqual(r1["status"], "repaired")
                self.assertTrue(r1["repair"]["repaired"])
                self.assertIn("guiApplications=false", cfg.read_text(encoding="utf-8"))
                self.assertEqual(len(hidden_calls), 1)
                self.assertIn("--update", hidden_calls[0])

                # 第二次调用同指纹命中缓存，不重复调用修复或签名检查
                r2 = check_and_repair_wslg_rdclientax(
                    str(runs),
                    auto_repair=True,
                    program_files=str(pf),
                    system_root=str(sr),
                    config_path=str(cfg),
                    platform_name="win32",
                )
                self.assertTrue(r2["cached"])
                self.assertEqual(len(hidden_calls), 1)

    @unittest.skipUnless(sys.platform == "win32", "Windows host check")
    def test_live_host_rdclientax_healthy_if_present(self):
        host_dll = Path(os.environ.get("ProgramFiles") or r"C:\Program Files") / "WSL" / "rdclientax.dll"
        if not host_dll.is_file():
            self.skipTest("No WSL rdclientax.dll on this machine")
        res = inspect_rdclientax_dll(check_signature=True)
        self.assertEqual(res["status"], "healthy", msg=res)


if __name__ == "__main__":
    unittest.main()
