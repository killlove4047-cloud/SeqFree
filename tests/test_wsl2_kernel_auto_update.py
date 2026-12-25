"""WSL2 内核组件缺失自动检测与更新的专项回归测试。"""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app import wsl_installer as wi

ROOT = Path(__file__).resolve().parents[1]
PS1_PATH = ROOT / "scripts" / "wsl_setup" / "post_reboot_setup_wsl.ps1"


class TestWsl2KernelAutoUpdate(unittest.TestCase):
    def test_is_wsl2_kernel_error_text(self):
        self.assertTrue(
            wi.is_wsl2_kernel_error_text(
                "WSL 2 需要更新其内核组件。有关信息，请访问 https://aka.ms/wsl2kernel"
            )
        )
        self.assertTrue(
            wi.is_wsl2_kernel_error_text(
                "WSL 2 requires an update to its kernel component. For information please visit https://aka.ms/wsl2kernel"
            )
        )
        self.assertTrue(wi.is_wsl2_kernel_error_text("Please install WSL2 kernel component."))
        self.assertFalse(wi.is_wsl2_kernel_error_text("操作成功完成。"))
        self.assertFalse(wi.is_wsl2_kernel_error_text(""))

    def test_has_wsl2_kernel_installed_checks_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = {"SystemRoot": os.path.join(tmp, "Windows"), "ProgramFiles": os.path.join(tmp, "PF")}
            with patch.object(wi.sys, "platform", "win32"), patch.dict(wi.os.environ, env, clear=False):
                self.assertFalse(wi.has_wsl2_kernel_installed())
                legacy = Path(env["SystemRoot"]) / "System32" / "lxss" / "tools" / "kernel"
                legacy.parent.mkdir(parents=True, exist_ok=True)
                legacy.write_bytes(b"k")
                self.assertTrue(wi.has_wsl2_kernel_installed())
                legacy.unlink()
                self.assertFalse(wi.has_wsl2_kernel_installed())
                modern = Path(env["ProgramFiles"]) / "WSL" / "wsl.exe"
                modern.parent.mkdir(parents=True, exist_ok=True)
                modern.write_bytes(b"w")
                self.assertTrue(wi.has_wsl2_kernel_installed())

    def test_post_reboot_ps1_ast_and_markers(self):
        txt = PS1_PATH.read_text(encoding="utf-8-sig")
        for marker in (
            "wsl_update_x64.msi",
            "Test-Wsl2KernelPresent",
            "Install-Wsl2Kernel",
            "Invoke-WslCommand",
            "SeqFree",
            "docker-desktop",
        ):
            self.assertIn(marker, txt)
        if os.name == "nt":
            ps_cmd = (
                "$errs=$null; $tok=$null; "
                f"$null=[System.Management.Automation.Language.Parser]::ParseFile('{str(PS1_PATH).replace(chr(39), chr(39)*2)}',[ref]$tok,[ref]$errs); "
                "if ($errs.Count -gt 0) { $errs | ForEach-Object { Write-Output $_.ToString() }; exit 1 }; "
                "Write-Output 'AST_OK'"
            )
            res = subprocess.run(
                ["powershell", "-NoProfile", "-Command", ps_cmd],
                capture_output=True,
                text=True,
                timeout=15,
            )
            self.assertEqual(res.returncode, 0, msg=res.stdout + "\n" + res.stderr)
            self.assertIn("AST_OK", res.stdout)

    def test_worker_retries_import_after_kernel_error_without_corrupting_tar(self):
        with tempfile.TemporaryDirectory() as tmp:
            project_root = Path(tmp) / "app_root"
            runs_dir = Path(tmp) / "runs"
            cache_dir = Path(tmp) / "WSL" / "cache"
            wsl_root = Path(tmp) / "WSL" / "Ubuntu"
            cache_dir.mkdir(parents=True, exist_ok=True)
            runs_dir.mkdir(parents=True, exist_ok=True)
            (project_root / "scripts" / "wsl_setup").mkdir(parents=True, exist_ok=True)
            (project_root / "scripts" / "wsl_setup" / "setup_bioenv.sh").write_text("#!/bin/bash\n", encoding="utf-8")
            (project_root / "scripts" / "wsl_setup" / "environment_upstream.yml").write_text("name: mutmap\n", encoding="utf-8")
            tar_file = cache_dir / wi.UBUNTU_TAR_NAME
            tar_file.write_bytes(b"x" * 16)

            inst = wi.WslAutoInstaller(str(project_root), str(runs_dir))
            import_calls = []
            kernel_calls = []

            def fake_run_stream(cmd, input_bytes=None, timeout_sec=None):
                if "--import" in cmd:
                    import_calls.append(list(cmd))
                    if len(import_calls) == 1:
                        inst._log("WSL 2 需要更新其内核组件。有关信息，请访问 https://aka.ms/wsl2kernel")
                        return -1
                    return 0
                return 0

            def fake_ensure_kernel(wsl_exe, cdir, offdir):
                kernel_calls.append((wsl_exe, cdir, offdir))
                return True

            env_initial = {"can_run_wsl": False, "wsl_ready": True, "wsl_distros": [], "tools": {}}
            env_final = {"can_run_wsl": True, "wsl_ready": True, "wsl_distros": ["Ubuntu"], "tools": {"fastp": "/bin/fastp"}}

            with patch.object(wi.sys, "platform", "win32"), \
                 patch.object(wi, "detect_upstream_env", side_effect=[env_initial, env_final]), \
                 patch.object(wi, "probe_bios_virtualization", return_value={"enabled": True}), \
                 patch.object(wi, "probe_windows_wsl_features", return_value={"needs_enable_and_reboot": False}), \
                 patch.object(wi, "choose_best_wsl_drive", return_value=(str(Path(tmp)), 50.0)), \
                 patch.object(wi, "normalize_drive_letter", return_value=None), \
                 patch.object(wi, "has_wsl2_kernel_installed", return_value=True), \
                 patch.object(wi, "find_cached_file", side_effect=lambda name, *a, **kw: str(tar_file) if name == wi.UBUNTU_TAR_NAME else None), \
                 patch.object(wi.shutil, "which", return_value="wsl.exe"), \
                 patch.object(wi, "win_to_wsl_path", return_value="/mnt/d/setup.sh"), \
                 patch("app.wsl_memory_config.ensure_wsl_memory_config", return_value={"changed": False}), \
                 patch.object(inst, "_run_stream", side_effect=fake_run_stream), \
                 patch.object(inst, "_ensure_wsl2_kernel", side_effect=fake_ensure_kernel):
                # 兼容 tmp 无盘符场景：把 os.path.join(best_drive + "\\", "WSL", ...) 指向 tmp
                orig_join = wi.os.path.join
                def fake_join(a, *p):
                    if a == str(Path(tmp)) + "\\":
                        return orig_join(tmp, *p)
                    return orig_join(a, *p)
                with patch.object(wi.os.path, "join", side_effect=fake_join):
                    inst._worker("mutmap", None)

            status = inst.get_status()
            self.assertEqual(status["state"], "done", msg=status)
            self.assertEqual(len(import_calls), 2)
            self.assertEqual(len(kernel_calls), 1)
            self.assertTrue(tar_file.exists(), "Ubuntu cache tar must not be renamed to .corrupt on kernel error")
            self.assertFalse(Path(str(tar_file) + ".corrupt").exists())

    def test_probe_windows_wsl_features_handles_kernel_error_without_reboot(self):
        from types import SimpleNamespace
        kernel_msg = "WSL 2 需要更新其内核组件。有关信息，请访问 https://aka.ms/wsl2kernel".encode("utf-16-le")
        fake_res = SimpleNamespace(returncode=-1, stdout=kernel_msg, stderr=b"")
        with patch.object(wi.sys, "platform", "win32"), \
             patch.object(wi.shutil, "which", return_value="wsl.exe"), \
             patch.object(wi.subprocess, "run", return_value=fake_res):
            info = wi.probe_windows_wsl_features()
        self.assertTrue(info["wsl_feature_enabled"])
        self.assertTrue(info["vmp_feature_enabled"])
        self.assertFalse(info["needs_enable_and_reboot"])

    def test_setup_bioenv_offline_fast_path_synced_and_lf_only(self):
        from app.upstream_pipeline import SETUP_BIOENV_SH
        sh_path = ROOT / "scripts" / "wsl_setup" / "setup_bioenv.sh"
        raw = sh_path.read_bytes()
        self.assertNotIn(b"\r", raw)
        sh_txt = raw.decode("utf-8")
        for label, txt in (("setup_bioenv.sh", sh_txt), ("SETUP_BIOENV_SH", SETUP_BIOENV_SH)):
            self.assertIn("BIOENV_OFFLINE_TAR", txt, label)
            self.assertIn("seqfree-bioenv-linux-x86_64.tar.gz", txt, label)
            self.assertIn("fastp --version", txt, label)

    def test_worker_uses_offline_bioenv_and_skips_miniforge_download(self):
        with tempfile.TemporaryDirectory() as tmp:
            project_root = Path(tmp) / "app_root"
            runs_dir = Path(tmp) / "runs"
            offline_dir = project_root / "wsl_offline_cache"
            offline_dir.mkdir(parents=True, exist_ok=True)
            runs_dir.mkdir(parents=True, exist_ok=True)
            (project_root / "scripts" / "wsl_setup").mkdir(parents=True, exist_ok=True)
            (project_root / "scripts" / "wsl_setup" / "setup_bioenv.sh").write_text("#!/bin/bash\n", encoding="utf-8")
            (project_root / "scripts" / "wsl_setup" / "environment_upstream.yml").write_text("name: mutmap\n", encoding="utf-8")
            bioenv_tar = offline_dir / wi.BIOENV_OFFLINE_TAR_NAME
            bioenv_tar.write_bytes(b"z" * 16)

            inst = wi.WslAutoInstaller(str(project_root), str(runs_dir))
            captured_scripts = []
            dl_calls = []

            def fake_run_stream(cmd, input_bytes=None, timeout_sec=None):
                if input_bytes:
                    captured_scripts.append(input_bytes.decode("utf-8", errors="replace"))
                return 0

            env_initial = {"can_run_wsl": False, "wsl_ready": True, "wsl_distros": ["Ubuntu"], "tools": {}}
            env_final = {"can_run_wsl": True, "wsl_ready": True, "wsl_distros": ["Ubuntu"], "tools": {"fastp": "/bin/fastp"}}

            with patch.object(wi.sys, "platform", "win32"), \
                 patch.object(wi, "detect_upstream_env", side_effect=[env_initial, env_final]), \
                 patch.object(wi, "probe_bios_virtualization", return_value={"enabled": True}), \
                 patch.object(wi, "probe_windows_wsl_features", return_value={"needs_enable_and_reboot": False}), \
                 patch.object(wi, "choose_best_wsl_drive", return_value=("D:", 50.0)), \
                 patch.object(wi, "normalize_drive_letter", return_value=None), \
                 patch.object(wi, "find_cached_file", side_effect=lambda name, *a, **kw: str(bioenv_tar) if name == wi.BIOENV_OFFLINE_TAR_NAME else None), \
                 patch.object(wi.shutil, "which", return_value="wsl.exe"), \
                 patch.object(wi, "win_to_wsl_path", side_effect=lambda p: "/mnt/d/" + os.path.basename(p)), \
                 patch("app.wsl_memory_config.ensure_wsl_memory_config", return_value={"changed": False}), \
                 patch.object(wi.subprocess, "run", return_value=type("R", (), {"returncode": 0})()), \
                 patch.object(inst, "_run_stream", side_effect=fake_run_stream), \
                 patch.object(inst, "_download_with_fallback", side_effect=lambda *a, **kw: dl_calls.append(a)):
                inst._worker("mutmap", None)

            self.assertEqual(inst.get_status()["state"], "done")
            self.assertEqual(dl_calls, [], "Should skip Miniforge3 download when offline bioenv tar is present")
            self.assertTrue(any("BIOENV_OFFLINE_TAR=" in s for s in captured_scripts))


if __name__ == "__main__":
    unittest.main()
