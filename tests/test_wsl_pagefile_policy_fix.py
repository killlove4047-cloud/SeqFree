"""WSL2 页面文件托管模式识别、防误降 4GB 与防循环告警专项单元测试。"""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app import wsl_memory_config as wm


class TestWslPagefilePolicyFix(unittest.TestCase):
    def test_parse_paging_files_entries_variants(self):
        # 1. 全局系统自动托管
        p_global = wm._parse_paging_files_entries([r"?:\pagefile.sys"])
        self.assertTrue(p_global["known"])
        self.assertTrue(p_global["system_managed"])
        self.assertIsNone(p_global["max_pagefile_gb"])

        # 2. 单盘系统管理 (0 0)
        p_drive_auto = wm._parse_paging_files_entries([r"D:\pagefile.sys 0 0"])
        self.assertTrue(p_drive_auto["system_managed"])
        self.assertIsNone(p_drive_auto["max_pagefile_gb"])

        # 3. 手动锁死小上限 (2 GB)
        p_fixed_small = wm._parse_paging_files_entries([r"C:\pagefile.sys 2048 2048"])
        self.assertFalse(p_fixed_small["system_managed"])
        self.assertEqual(p_fixed_small["max_pagefile_gb"], 2.0)

        # 4. 手动设置小初始值但充足上限 (2 GB ~ 16 GB)
        p_fixed_wide = wm._parse_paging_files_entries([r"C:\pagefile.sys 2048 16384"])
        self.assertFalse(p_fixed_wide["system_managed"])
        self.assertEqual(p_fixed_wide["max_pagefile_gb"], 16.0)

        # 5. 混合盘：一盘固定 + 一盘系统托管 -> 整体具备动态扩容能力
        p_mixed = wm._parse_paging_files_entries([r"C:\pagefile.sys 1024 2048", r"D:\pagefile.sys 0 0"])
        self.assertTrue(p_mixed["system_managed"])

        # 6. 完全关闭页面文件
        p_off = wm._parse_paging_files_entries([])
        self.assertTrue(p_off["known"])
        self.assertFalse(p_off["system_managed"])
        self.assertEqual(p_off["max_pagefile_gb"], 0.0)

    def test_15gb_host_system_managed_idle_2_4gb_not_downgraded_to_4gb(self):
        # 15 GB (16 GB) 电脑，Windows 默认系统托管空载仅分配 2.4 GB：不应误压低到 4 GB
        with patch.object(wm, "get_windows_commit_info_gb", return_value=(2.4, 11.5)), \
             patch.object(wm, "_get_memory_info_bytes", return_value=(15 * 1024 ** 3, 9 * 1024 ** 3)), \
             patch.object(wm, "get_windows_pagefile_policy", return_value={"known": True, "system_managed": True, "max_pagefile_gb": None, "entries": [r"?:\pagefile.sys"]}):
            pf = wm.get_windows_pagefile_status(platform_name="win32")
            self.assertFalse(pf["needs_enable"])
            self.assertFalse(pf["fixed_too_small"])
            self.assertTrue(pf["system_managed"])

            with tempfile.TemporaryDirectory() as tmp:
                cfg = os.path.join(tmp, ".wslconfig")
                # 模拟此前因旧 Bug 被写入 4GB + dropcache
                Path(cfg).write_text("[wsl2]\nmemory=4GB\nswap=8GB\n\n[experimental]\nautoMemoryReclaim=dropcache\n", encoding="utf-8")
                st = wm.get_wsl_memory_status(config_path=cfg, total_ram_gb=15.0, pagefile_status=pf, platform_name="win32")
                self.assertEqual(st["recommended_memory_gb"], 10)
                self.assertEqual(st["risk_code"], "too_low")
                self.assertIn("10 GB", st["risk_message"])

                # 一键调整后恢复至 10GB + gradual，且提示语直白易懂
                with patch.object(wm, "is_wsl_running", return_value=False):
                    res = wm.apply_recommended_wsl_memory_config(config_path=cfg, total_ram_gb=15.0, auto_shutdown=True, platform_name="win32")
                self.assertTrue(res["ok"])
                self.assertEqual(res["profile"]["memory_gb"], 10)
                self.assertIn("无需手动操作", res["message"])
                updated = Path(cfg).read_text(encoding="utf-8")
                self.assertIn("memory=10GB", updated)
                self.assertIn("autoMemoryReclaim=gradual", updated)

    def test_15gb_host_manual_fixed_2gb_triggers_enable_and_no_loop_warning(self):
        # 15 GB 电脑手动锁死 2 GB 固定页面文件：应标记 fixed_too_small + needs_enable，并给 4 GB 保守上限且不循环报 too_low
        with patch.object(wm, "get_windows_commit_info_gb", return_value=(2.0, 9.0)), \
             patch.object(wm, "_get_memory_info_bytes", return_value=(15 * 1024 ** 3, 8 * 1024 ** 3)), \
             patch.object(wm, "get_windows_pagefile_policy", return_value={"known": True, "system_managed": False, "max_pagefile_gb": 2.0, "entries": [r"C:\pagefile.sys 2048 2048"]}):
            pf = wm.get_windows_pagefile_status(platform_name="win32")
            self.assertTrue(pf["needs_enable"])
            self.assertTrue(pf["fixed_too_small"])
            self.assertEqual(pf["max_pagefile_gb"], 2.0)

            with tempfile.TemporaryDirectory() as tmp:
                cfg = os.path.join(tmp, ".wslconfig")
                Path(cfg).write_text("[wsl2]\nmemory=4GB\nswap=8GB\n", encoding="utf-8")
                st = wm.get_wsl_memory_status(config_path=cfg, total_ram_gb=15.0, pagefile_status=pf, platform_name="win32")
                self.assertEqual(st["recommended_memory_gb"], 4)
                # 关键：已经是推荐的 4 GB，绝不能报 too_low（建议提升至 4 GB）死循环！
                self.assertEqual(st["risk_level"], "ok")
                self.assertEqual(st["risk_code"], "ok")

    def test_zero_active_pagefile_still_needs_enable_even_if_registry_system_managed(self):
        # 刚修改注册表尚未重启电脑（当前生效仍为 0.0 GB）：仍须保持保守保护与开启/重启提示
        with patch.object(wm, "get_windows_commit_info_gb", return_value=(0.0, 6.0)), \
             patch.object(wm, "_get_memory_info_bytes", return_value=(15 * 1024 ** 3, 7 * 1024 ** 3)), \
             patch.object(wm, "get_windows_pagefile_policy", return_value={"known": True, "system_managed": True, "max_pagefile_gb": None, "entries": [r"?:\pagefile.sys"]}):
            pf = wm.get_windows_pagefile_status(platform_name="win32")
            self.assertTrue(pf["needs_enable"])
            self.assertFalse(pf["fixed_too_small"])
            prof = wm.recommend_wsl_memory_profile(15.0, pagefile_gb=pf["pagefile_gb"], pagefile_system_managed=pf["system_managed"])
            self.assertEqual(prof["memory_gb"], 4)
            self.assertEqual(prof["auto_memory_reclaim"], "dropcache")

    def test_enable_pagefile_ps1_handles_fixed_small_cap(self):
        ps1 = wm.build_enable_windows_pagefile_ps1("D:")
        self.assertIn("Win32_PageFileSetting", ps1)
        self.assertIn("4096", ps1)
        self.assertIn("AutomaticManagedPagefile", ps1)


if __name__ == "__main__":
    unittest.main()
