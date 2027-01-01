import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from fastapi import HTTPException

from app import main as main_mod
from app import wsl_installer as wi
from app import wsl_memory_config as wm

ROOT = Path(__file__).resolve().parents[1]


class TestV310WslPagefileAutosetup(unittest.TestCase):
    def test_swapfile_dir_created_when_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            missing_dir = os.path.join(tmp, "PhenoBSA_WSL_Test")
            swap_path = os.path.join(missing_dir, "swap.vhdx").replace("\\", "\\\\")
            cfg = os.path.join(tmp, ".wslconfig")
            Path(cfg).write_text(f"[wsl2]\nmemory=8GB\nswap=8GB\nswapFile={swap_path}\n", encoding="utf-8")
            self.assertFalse(os.path.isdir(missing_dir))
            res = wm.ensure_wsl_swapfile_dir(cfg)
            self.assertTrue(res["created"])
            self.assertTrue(os.path.isdir(missing_dir))

    def test_ensure_wsl_memory_config_auto_shutdown(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = os.path.join(tmp, ".wslconfig")
            with patch.object(wm.shutil, "which", return_value="wsl.exe"), \
                 patch.object(wm, "is_wsl_running", return_value=True), \
                 patch.object(wm.subprocess, "run", return_value=SimpleNamespace(returncode=0)) as m_run:
                res = wm.ensure_wsl_memory_config(
                    config_path=cfg,
                    total_ram_gb=32.0,
                    auto_shutdown=True,
                    platform_name="win32",
                )
            self.assertTrue(res["changed"])
            self.assertTrue(res["restarted_wsl"])
            self.assertFalse(res["restart_required"])
            m_run.assert_called_once()
            self.assertIn("--shutdown", m_run.call_args.args[0])

    def test_get_windows_pagefile_status_detection(self):
        with patch.object(wm, "get_windows_commit_info_gb", return_value=(0.0, 6.3)), \
             patch.object(wm, "_get_memory_info_bytes", return_value=(32 * 1024 ** 3, 16 * 1024 ** 3)):
            st = wm.get_windows_pagefile_status(platform_name="win32")
            self.assertTrue(st["is_windows"])
            self.assertTrue(st["needs_enable"])
            self.assertEqual(st["pagefile_gb"], 0.0)

        with patch.object(wm, "get_windows_commit_info_gb", return_value=(8.0, 20.0)), \
             patch.object(wm, "_get_memory_info_bytes", return_value=(32 * 1024 ** 3, 16 * 1024 ** 3)):
            st2 = wm.get_windows_pagefile_status(platform_name="win32")
            self.assertFalse(st2["needs_enable"])

        st_mac = wm.get_windows_pagefile_status(platform_name="darwin")
        self.assertFalse(st_mac["is_windows"])
        self.assertFalse(st_mac["needs_enable"])

    def test_elevated_wsl_script_includes_pagefile_setup(self):
        ps1 = wi.build_elevated_enable_wsl_script(
            r"D:\SeqFree\scripts\wsl_setup\post_reboot_setup_wsl.ps1",
            install_drive="D:",
            enable_pagefile=True,
            pagefile_drive="D:",
        )
        self.assertIn("Microsoft-Windows-Subsystem-Linux", ps1)
        self.assertIn("Win32_PageFileUsage", ps1)
        self.assertIn("AutomaticManagedPagefile", ps1)

    def test_api_pagefile_and_reboot_require_csrf_header(self):
        fake_req = MagicMock()
        fake_req.url.hostname = "127.0.0.1"
        fake_req.url.scheme = "http"
        fake_req.url.netloc = "127.0.0.1:18765"
        fake_req.headers = {"origin": "http://127.0.0.1:18765"}
        with self.assertRaises(HTTPException) as c1:
            main_mod.api_system_pagefile_enable(fake_req)
        self.assertEqual(c1.exception.status_code, 403)
        with self.assertRaises(HTTPException) as c2:
            main_mod.api_system_reboot_windows(fake_req)
        self.assertEqual(c2.exception.status_code, 403)

    def test_home_ui_and_i18n_wired(self):
        html = (ROOT / "app/static/index.html").read_text(encoding="utf-8")
        js = (ROOT / "app/static/app.js").read_text(encoding="utf-8") + "\n" + (ROOT / "app/static/modules/hardware_env.js").read_text(encoding="utf-8")
        i18n = (ROOT / "app/static/i18n.js").read_text(encoding="utf-8")
        for tok in ("home-pagefile-banner", "btn-home-enable-pagefile", "btn-home-reboot-windows"):
            self.assertIn(tok, html)
            self.assertIn(tok, js)
        self.assertIn("开启页面文件（需授权）", i18n)
        self.assertIn("重启电脑生效", i18n)

    def test_run_windows_memory_health_check_tiered_logic(self):
        with patch.object(wm, "ensure_wsl_memory_config", return_value={"changed": False, "swapfile_dir_created": False, "restart_required": False, "restarted_wsl": False, "message": ""}), \
             patch.object(wm, "get_windows_pagefile_status", return_value={"is_windows": True, "pagefile_gb": 0.0, "needs_enable": True}):
            res = wm.run_windows_memory_health_check(platform_name="win32")
            self.assertTrue(res["is_windows"])
            self.assertTrue(res["needs_modal"])
            self.assertIn("0.0 GB", res["summary"])

        with patch.object(wm, "ensure_wsl_memory_config", return_value={"changed": False, "swapfile_dir_created": False, "restart_required": False, "restarted_wsl": False, "message": ""}), \
             patch.object(wm, "get_windows_pagefile_status", return_value={"is_windows": True, "pagefile_gb": 8.0, "needs_enable": False}):
            res_ok = wm.run_windows_memory_health_check(platform_name="win32")
            self.assertFalse(res_ok["needs_modal"])

        res_mac = wm.run_windows_memory_health_check(platform_name="darwin")
        self.assertFalse(res_mac["is_windows"])
        self.assertFalse(res_mac["needs_modal"])

    def test_installer_early_ready_attaches_memory_health_without_running_commands(self):
        with tempfile.TemporaryDirectory() as tmp:
            setup = wi.WslAutoInstaller(tmp, tmp)
            fake_health = {"is_windows": True, "needs_modal": True, "pagefile": {"needs_enable": True, "pagefile_gb": 0.0}, "summary": "low pagefile"}
            with patch.object(wi, "sys", SimpleNamespace(platform="win32")), \
                 patch.object(wi, "detect_upstream_env", return_value={"can_run_wsl": True, "tools": {"fastp": True}, "default_distro": "Ubuntu"}), \
                 patch.object(wm, "run_windows_memory_health_check", return_value=fake_health) as m_hc, \
                 patch.object(setup, "_run_stream") as m_run:
                setup._worker("mutmap")
                m_hc.assert_called_once()
                m_run.assert_not_called()
                st = setup.get_status()
                self.assertEqual(st["state"], "done")
                self.assertEqual(st["memory_health"], fake_health)
                self.assertIn("页面文件", st["message"])

    def test_env_health_modal_and_route_wired(self):
        html = (ROOT / "app/static/index.html").read_text(encoding="utf-8")
        js = (ROOT / "app/static/app.js").read_text(encoding="utf-8") + "\n" + (ROOT / "app/static/modules/hardware_env.js").read_text(encoding="utf-8")
        i18n = (ROOT / "app/static/i18n.js").read_text(encoding="utf-8")
        mp = (ROOT / "app/main.py").read_text(encoding="utf-8") + "\n" + (ROOT / "app/routers/system.py").read_text(encoding="utf-8")
        self.assertIn('"/api/system/memory-health-check"', mp)
        for tok in ("env-health-dialog", "btn-env-health-enable-pf", "btn-env-health-reboot", "btn-env-health-close"):
            self.assertIn(tok, html)
            self.assertIn(tok, js)
        for key in ("Windows 运行环境与内存体检", "保存文档后重启电脑", "暂不处理"):
            self.assertIn(key, i18n)


if __name__ == "__main__":
    unittest.main()
