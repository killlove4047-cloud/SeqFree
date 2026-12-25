r"""全自动 WSL2 + 上游生信工具链部署引擎（免命令行、自动选盘避开 C 盘、重启自动续跑）。

设计原则（不给用户添任何麻烦）：
1. 智能磁盘选择：自动挑选剩余空间充裕的非 C 盘（如 D:\WSL\Ubuntu、E:\WSL\Ubuntu、F:\WSL\Ubuntu），绝不塞满 C 盘；
2. 本地缓存优先：优先复用同级目录 wsl_offline_cache\ 或 <盘>:\WSL\cache\ 预下载镜像，没有则自动走国内高速镜像（南大/清华）+ 官方源兜底断点续传；
3. 自动区分系统现状：
   - 若本机已启用 WSL2 与虚拟机平台：全程在后台静默自动完成 Ubuntu 24.04 导入、关闭 60s systemd 卡顿、安装 Miniforge3 与 fastp/minibwa/bwa-mem2/samtools/bcftools，完成后立刻绿灯解锁；
   - 若本机尚未开启 Windows WSL2 功能：自动拉起单次 Windows UAC 提权开启功能、注册一次性开机自动续跑（RunOnce）并同步预缓存镜像，用户只需重启电脑一次，登录后即自动续装完成并自动打开工作台！
"""

from __future__ import annotations

import codecs
import os
import platform
import re
import shutil
import shlex
import subprocess
import sys
import threading
import time
from typing import Any, Optional

from app import __version__
from app.upstream_pipeline import (
    detect_upstream_env,
    filter_usable_wsl_distros,
    normalize_drive_letter,
    win_to_wsl_path,
)

SETUP_STAGES: list[dict[str, str]] = [
    {"id": "check", "label": "体检系统与选盘"},
    {"id": "ubuntu", "label": "部署 Ubuntu 系统"},
    {"id": "conda", "label": "安装轻量化 Conda"},
    {"id": "tools", "label": "安装生信工具链"},
    {"id": "verify", "label": "校验并绿灯解锁"},
]

MACOS_SETUP_STAGES: list[dict[str, str]] = [
    {"id": "check", "label": "体检本机环境"},
    {"id": "ubuntu", "label": "检测包管理器"},
    {"id": "conda", "label": "安装 Miniforge3"},
    {"id": "tools", "label": "安装生信工具链"},
    {"id": "verify", "label": "校验并绿灯解锁"},
]

UBUNTU_TAR_NAME = "ubuntu-noble-wsl-amd64-24.04lts.rootfs.tar.gz"
MINIFORGE_SH_NAME = "Miniforge3-Linux-x86_64.sh"
BIOENV_OFFLINE_TAR_NAME = "seqfree-bioenv-linux-x86_64.tar.gz"
WSL_KERNEL_MSI_NAME = "wsl_update_x64.msi"
WSL_KERNEL_MSI_URL = "https://wslstorestorage.blob.core.windows.net/wslblob/wsl_update_x64.msi"
UBUNTU_EXPECTED_BYTES = 356_736_729
MINIFORGE_EXPECTED_BYTES = 85_000_000
UBUNTU_MIRROR_URL = f"https://mirrors.nju.edu.cn/ubuntu-cloud-images/wsl/releases/24.04/current/{UBUNTU_TAR_NAME}"
UBUNTU_OFFICIAL_URL = f"https://cloud-images.ubuntu.com/wsl/releases/24.04/current/{UBUNTU_TAR_NAME}"
UBUNTU_MIRROR_SOURCES: list[tuple[str, str]] = [
    ("南京大学国内镜像", UBUNTU_MIRROR_URL),
    ("兰州大学国内镜像", f"https://mirror.lzu.edu.cn/ubuntu-cloud-images/wsl/releases/24.04/current/{UBUNTU_TAR_NAME}"),
    ("中科院软件所镜像", f"https://mirror.iscas.ac.cn/ubuntu-cloud-images/wsl/releases/24.04/current/{UBUNTU_TAR_NAME}"),
    ("浙江大学国内镜像", f"https://mirrors.zju.edu.cn/ubuntu-cloud-images/wsl/releases/24.04/current/{UBUNTU_TAR_NAME}"),
    ("Ubuntu 官方源", UBUNTU_OFFICIAL_URL),
]
MINIFORGE_MIRROR_URL = f"https://mirrors.tuna.tsinghua.edu.cn/github-release/conda-forge/miniforge/LatestRelease/{MINIFORGE_SH_NAME}"
MINIFORGE_OFFICIAL_URL = f"https://github.com/conda-forge/miniforge/releases/latest/download/{MINIFORGE_SH_NAME}"


def is_wsl2_kernel_error_text(text: str) -> bool:
    """判断 WSL 输出是否提示需要安装或更新 WSL2 Linux 内核组件。"""
    if not text:
        return False
    return bool(re.search(r"(wsl2kernel|内核组件|requires an update to its kernel|kernel component)", text, re.IGNORECASE))


def has_wsl2_kernel_installed() -> bool:
    """快速判断 Windows 本机是否已存在 WSL2 Linux 内核文件或现代 Microsoft Store/MSI 版 WSL。"""
    if sys.platform != "win32":
        return True
    sys_root = os.environ.get("SystemRoot") or os.environ.get("WINDIR") or r"C:\Windows"
    legacy_kernel = os.path.join(sys_root, "System32", "lxss", "tools", "kernel")
    if os.path.isfile(legacy_kernel):
        return True
    prog_files = os.environ.get("ProgramFiles") or r"C:\Program Files"
    modern_wsl = os.path.join(prog_files, "WSL", "wsl.exe")
    if os.path.isfile(modern_wsl):
        return True
    return False


def choose_best_wsl_drive(drive_free_gb: Optional[dict[str, float]] = None) -> tuple[str, float]:
    """智能挑选最适合存放 WSL2 虚拟磁盘的盘符（优先选剩余 >= 15 GB 的非 C 盘，保护 C 盘空间）。"""
    if drive_free_gb is None:
        drive_free_gb = {}
        if sys.platform == "win32":
            for letter in "DEFGHIJKLMNOPQRSTUVWXYZC":
                root = f"{letter}:\\"
                if os.path.exists(root):
                    try:
                        usage = shutil.disk_usage(root)
                        drive_free_gb[letter] = round(usage.free / (1024 ** 3), 1)
                    except OSError:
                        pass

    if not drive_free_gb:
        return "C:", 0.0

    # 优先选择剩余 >= 15 GB 的非 C 盘（按剩余空间从大到小，若 D 盘已有 >= 20 GB 则优先 D 盘保持直观路径）
    non_c = [(k.upper(), float(v)) for k, v in drive_free_gb.items() if k.upper() != "C" and float(v) >= 15.0]
    if non_c:
        for k, v in non_c:
            if k == "D" and v >= 20.0:
                return "D:", v
        non_c.sort(key=lambda x: -x[1])
        return f"{non_c[0][0]}:", non_c[0][1]

    # 兜底选剩余空间最大的盘
    all_d = sorted([(k.upper(), float(v)) for k, v in drive_free_gb.items()], key=lambda x: -x[1])
    return f"{all_d[0][0]}:", all_d[0][1]


def registered_user_distros() -> list[str]:
    """Read current user's registered WSL distributions without launching WSL.

    An enumeration error is deliberately propagated; automatic setup must not
    interpret inaccessible registration data as proof of an empty machine.
    """
    import winreg
    try:
        root = winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Lxss")
    except FileNotFoundError:
        return []
    names = []
    with root:
        count = winreg.QueryInfoKey(root)[0]
        for i in range(count):
            name = winreg.EnumKey(root, i)
            with winreg.OpenKey(root, name) as item:
                try:
                    distro = winreg.QueryValueEx(item, "DistributionName")[0]
                except FileNotFoundError:
                    continue
                if isinstance(distro, str) and distro.strip():
                    names.append(distro.strip())
    return filter_usable_wsl_distros(names)


def find_cached_file(filename: str, min_bytes: int, extra_dirs: Optional[list[str]] = None) -> Optional[str]:
    """在便携包离线缓存目录及各盘 WSL\\cache 中查找已预下载的合法缓存文件。"""
    candidates: list[str] = []
    for d in extra_dirs or []:
        if d:
            candidates.append(os.path.join(d, filename))
    if sys.platform == "win32":
        for letter in "DEFGC":
            candidates.append(os.path.join(f"{letter}:\\", "WSL", "cache", filename))
    for p in candidates:
        try:
            if os.path.isfile(p) and os.path.getsize(p) >= min_bytes:
                return p
        except OSError:
            continue
    return None


def probe_windows_wsl_features() -> dict[str, Any]:
    """检测 Windows 的 WSL 与虚拟机平台可选功能是否已启用（无需管理员权限即可通过注册表/dism探测）。"""
    info = {
        "is_windows": sys.platform == "win32",
        "has_wsl_exe": bool(shutil.which("wsl")),
        "wsl_feature_enabled": False,
        "vmp_feature_enabled": False,
        "needs_enable_and_reboot": False,
    }
    if sys.platform != "win32":
        return info

    # 1. 先检查 wsl --status 是否已经正常可用，或仅缺内核（说明功能已开启，无需再重启）
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    if info["has_wsl_exe"]:
        try:
            p = subprocess.run(
                [shutil.which("wsl") or "wsl", "--status"],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                timeout=6,
                creationflags=creationflags,
            )
            if p.returncode == 0:
                info["wsl_feature_enabled"] = True
                info["vmp_feature_enabled"] = True
                return info
            raw_out = (p.stdout or b"") + b"\n" + (p.stderr or b"")
            enc = "utf-16-le" if b"\x00" in raw_out else "utf-8"
            status_txt = raw_out.decode(enc, errors="replace")
            if is_wsl2_kernel_error_text(status_txt):
                info["wsl_feature_enabled"] = True
                info["vmp_feature_enabled"] = True
                info["needs_enable_and_reboot"] = False
                return info
        except Exception:
            pass

    # 2. 尝试通过 PowerShell 查询可选功能状态（若当前已提权可精确判断）
    ps_cmd = (
        "$ErrorActionPreference='SilentlyContinue';"
        "$a=(Get-WindowsOptionalFeature -Online -FeatureName Microsoft-Windows-Subsystem-Linux).State;"
        "$b=(Get-WindowsOptionalFeature -Online -FeatureName VirtualMachinePlatform).State;"
        "Write-Output \"WSL=$a|VMP=$b\""
    )
    try:
        p = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps_cmd],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=10,
            creationflags=creationflags,
        )
        out = p.stdout or ""
        if "WSL=Enabled" in out:
            info["wsl_feature_enabled"] = True
        if "VMP=Enabled" in out:
            info["vmp_feature_enabled"] = True
    except Exception:
        pass

    # 3. 非管理员权限下 Get-WindowsOptionalFeature 可能返回空：只读探测系统服务注册表键避免误判需重启
    if not (info["wsl_feature_enabled"] and info["vmp_feature_enabled"]):
        try:
            import winreg
            if not info["wsl_feature_enabled"]:
                try:
                    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Services\LxssManager"):
                        info["wsl_feature_enabled"] = True
                except OSError:
                    pass
            if not info["vmp_feature_enabled"]:
                try:
                    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Services\vmcompute"):
                        info["vmp_feature_enabled"] = True
                except OSError:
                    pass
        except Exception:
            pass

    info["needs_enable_and_reboot"] = not (info["wsl_feature_enabled"] and info["vmp_feature_enabled"])
    return info


def probe_bios_virtualization() -> dict[str, Any]:
    """前置检测主板 BIOS/UEFI 的 CPU 硬件虚拟化（Intel VT-x / AMD-V）是否已开启。

    注意：当 Windows 已启用 Hyper-V / VBS / WSL2 时，Win32_Processor.VirtualizationFirmwareEnabled
    可能返回 False，因此必须先判断 Win32_ComputerSystem.HypervisorPresent == True。
    若因权限或环境无法判定，返回 enabled=None（不误拦截）。
    """
    info: dict[str, Any] = {
        "is_windows": sys.platform == "win32",
        "checked": False,
        "enabled": None,
        "hypervisor_present": False,
        "cpu_vendor": "unknown",
        "is_uefi": None,
        "bios_option_hint": "Intel Virtualization Technology (VT-x) 或 AMD SVM Mode",
    }
    if sys.platform != "win32":
        return info

    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    ps_cmd = (
        "$ErrorActionPreference='SilentlyContinue';"
        "$cs = Get-CimInstance -ClassName Win32_ComputerSystem;"
        "$cpu = Get-CimInstance -ClassName Win32_Processor | Select-Object -First 1;"
        "$hv = $cs.HypervisorPresent;"
        "$vfe = $cpu.VirtualizationFirmwareEnabled;"
        "$mfr = $cpu.Manufacturer;"
        "$fw = $env:firmware_type;"
        "if (-not $fw) { try { $null = Confirm-SecureBootUEFI; $fw='UEFI' } catch { $fw='' } };"
        'Write-Output "HV=$hv|VFE=$vfe|MFR=$mfr|FW=$fw"'
    )
    try:
        p = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps_cmd],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=10,
            creationflags=creationflags,
        )
        out = (p.stdout or "").strip()
        kv: dict[str, str] = {}
        for part in out.split("|"):
            if "=" in part:
                k, v = part.split("=", 1)
                kv[k.strip().upper()] = v.strip()
        mfr_low = kv.get("MFR", "").lower()
        if "intel" in mfr_low:
            info["cpu_vendor"] = "intel"
            info["bios_option_hint"] = "Intel Virtualization Technology (VT-x)"
        elif "amd" in mfr_low:
            info["cpu_vendor"] = "amd"
            info["bios_option_hint"] = "SVM Mode (AMD-V)"

        fw_up = kv.get("FW", "").upper()
        if "UEFI" in fw_up:
            info["is_uefi"] = True
        elif "LEGACY" in fw_up or "BIOS" in fw_up:
            info["is_uefi"] = False

        hv_str = kv.get("HV", "").lower()
        vfe_str = kv.get("VFE", "").lower()
        if hv_str == "true":
            info["checked"] = True
            info["hypervisor_present"] = True
            info["enabled"] = True
        elif vfe_str == "true":
            info["checked"] = True
            info["enabled"] = True
        elif vfe_str == "false":
            info["checked"] = True
            info["enabled"] = False
    except Exception:
        pass
    return info


def reboot_to_uefi_bios(delay_seconds: int = 5) -> dict[str, Any]:
    """通过 Windows 管理员 UAC 授权调用 shutdown /r /fw，重启电脑并直接进入主板 UEFI/BIOS 设置界面。"""
    if sys.platform != "win32":
        raise RuntimeError("一键进入 UEFI/BIOS 仅支持 Windows 10 / 11 桌面系统。")
    bios = probe_bios_virtualization()
    if bios.get("is_uefi") is False:
        raise RuntimeError(
            "当前主板为传统 Legacy BIOS 模式，不支持从 Windows 一键直达 BIOS。"
            "请手动重启电脑，并在开机出现品牌 Logo 时连续按 F2 / Del / F10 进入 BIOS 开启虚拟化。"
        )
    sec = max(3, min(int(delay_seconds), 30))
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    uac_cmd = (
        "$ErrorActionPreference='Stop'; "
        "$p = Start-Process (Join-Path $env:SystemRoot 'System32\\shutdown.exe') -Verb RunAs -Wait -PassThru "
        f"-ArgumentList '/r','/fw','/t','{sec}'; "
        "exit $p.ExitCode"
    )
    p = subprocess.run(
        ["powershell", "-NoProfile", "-Command", uac_cmd],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=60,
        creationflags=creationflags,
    )
    if p.returncode != 0:
        raise RuntimeError("未能获取管理员授权或主板不支持 /fw 快速引导，请手动重启并按 F2 / Del 进入 BIOS。")
    return {
        "ok": True,
        "delay_seconds": sec,
        "message": f"已获得授权！电脑将在 {sec} 秒后重启并自动进入 UEFI/BIOS 设置界面。",
    }


def build_elevated_enable_wsl_script(
    post_reboot_ps1: str,
    studio_exe: Optional[str] = None,
    language: str = "zh",
    conda_env: str = "mutmap",
    install_drive: Optional[str] = None,
    enable_pagefile: bool = True,
    pagefile_drive: Optional[str] = None,
) -> str:
    """生成用于首次开启 WSL2 Windows 功能并写入开机自动续跑（RunOnce）的 PowerShell 脚本。"""
    ps1_esc = post_reboot_ps1.replace("'", "''")
    exe_arg = f" -AutoLaunchExe '{studio_exe.replace(chr(39), chr(39)*2)}'" if studio_exe else ""
    env_arg = f" -CondaEnv '{conda_env.replace(chr(39), chr(39)*2)}'" if conda_env else ""
    drv_arg = f" -InstallDrive '{install_drive.replace(chr(39), chr(39)*2)}'" if install_drive else ""
    runonce_cmd = f'powershell.exe -NoProfile -ExecutionPolicy Bypass -File "{post_reboot_ps1}"{exe_arg}{env_arg}{drv_arg}'
    runonce_esc = runonce_cmd.replace("'", "''")
    script = (
        "$ErrorActionPreference = 'Stop'\n"
        "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8\n"
        "Write-Host '正在为您开启 Windows WSL2 与虚拟机平台功能（无需手动敲命令）...' -ForegroundColor Cyan\n"
        "dism.exe /online /enable-feature /featurename:Microsoft-Windows-Subsystem-Linux /all /norestart | Out-Host\n"
        "dism.exe /online /enable-feature /featurename:VirtualMachinePlatform /all /norestart | Out-Host\n"
        + (build_enable_windows_pagefile_ps1_safe(pagefile_drive or install_drive) if enable_pagefile else "")
        + "# 注册一次性开机自动续跑任务：电脑重启登录后自动装完 Ubuntu 与生信工具，并自动打开 SeqFree\n"
        "$runOnceKey = 'HKCU:\\Software\\Microsoft\\Windows\\CurrentVersion\\RunOnce'\n"
        "if (!(Test-Path $runOnceKey)) { New-Item -Path $runOnceKey -Force | Out-Null }\n"
        f"Set-ItemProperty -Path $runOnceKey -Name 'MutMapStudioWslSetup' -Value '{runonce_esc}'\n"
        f"Write-Host '已注册重启后自动续装脚本：{ps1_esc}' -ForegroundColor Green\n"
        "Write-Host '基础系统功能已开启！请重启一次电脑，重启后系统将全自动完成剩余配置。' -ForegroundColor Green\n"
    )
    if language == "en":
        script = script.replace("正在为您开启 Windows WSL2 与虚拟机平台功能（无需手动敲命令）...", "Enabling WSL2 and Virtual Machine Platform...")
        script = script.replace("已注册重启后自动续装脚本：", "Setup will resume after restart from ")
        script = script.replace("基础系统功能已开启！请重启一次电脑，重启后系统将全自动完成剩余配置。", "Features enabled. Restart once to resume setup.")
    return script


def build_enable_windows_pagefile_ps1_safe(preferred_drive: Optional[str] = None) -> str:
    try:
        from app.wsl_memory_config import build_enable_windows_pagefile_ps1

        return build_enable_windows_pagefile_ps1(preferred_drive=preferred_drive)
    except Exception:
        return ""


def iter_console_lines(stream):
    """Decode Windows WSL UTF-16 and Linux UTF-8 without splitting code units.

    The pipe is read incrementally to retain live installation progress.
    """
    read = getattr(stream, "read1", stream.read)
    first = read(4096)
    while first and len(first) < 128 and b"\n" not in first:
        more = read(4096)
        if not more:
            break
        first += more
    if not first:
        return
    if first.startswith(codecs.BOM_UTF16_BE):
        encoding = "utf-16"
    elif first.startswith(codecs.BOM_UTF16_LE):
        encoding = "utf-16"
    elif b"\x00" in first:
        encoding = "utf-16-le"
    else:
        encoding = "utf-8-sig"
    decoder = codecs.getincrementaldecoder(encoding)(errors="replace")
    pending = ""
    chunk = first
    while chunk:
        pending += decoder.decode(chunk)
        parts = pending.split("\n")
        pending = parts.pop()
        for line in parts:
            yield line.rstrip("\r")
        # Bound memory even for tools that only emit carriage-return progress.
        if len(pending) > 16384:
            yield pending
            pending = ""
        chunk = read(4096)
    pending += decoder.decode(b"", final=True)
    if pending:
        yield pending.rstrip("\r")


def _probe_http_reachable(url: str, timeout_sec: float = 4.0) -> bool:
    """快速探测镜像 URL 是否可达（返回 2xx/3xx），避免使用返回 403 的镜像。"""
    ok, _ = _probe_remote_content_length(url, timeout_sec=timeout_sec)
    return ok


def _probe_remote_content_length(url: str, timeout_sec: float = 8.0) -> tuple[bool, Optional[int]]:
    """探测远程 URL 是否可达（2xx/3xx）并解析最后一个 Content-Length。"""
    curl_exe = shutil.which("curl.exe") or shutil.which("curl")
    connect_t = max(1, int(timeout_sec))
    max_t = max(2, int(timeout_sec) + 2)
    if curl_exe:
        try:
            p = subprocess.run(
                [
                    curl_exe,
                    "-fsSLI",
                    "--connect-timeout",
                    str(connect_t),
                    "--max-time",
                    str(max_t),
                    "-A",
                    "Mozilla/5.0",
                    url,
                ],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                timeout=max_t + 3,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if p.returncode != 0:
                return False, None
            hdr_text = (p.stdout or b"").decode("utf-8", errors="replace")
            matches = re.findall(r"(?im)^content-length\s*:\s*(\d+)\s*$", hdr_text)
            if matches:
                val = int(matches[-1])
                return True, val if val > 0 else None
            return True, None
        except Exception:
            return False, None
    try:
        import urllib.request

        req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
            ok = 200 <= getattr(resp, "status", 200) < 400
            if not ok:
                return False, None
            cl = resp.headers.get("Content-Length") if getattr(resp, "headers", None) else None
            val = int(cl) if cl and str(cl).strip().isdigit() else None
            return True, val if val and val > 0 else None
    except Exception:
        return False, None


def _guess_source_name(url: str, idx: int = 0) -> str:
    """根据 URL 域名推断简洁中文镜像源名称。"""
    low = (url or "").lower()
    if "mirrors.nju.edu.cn" in low:
        return "南京大学国内镜像"
    if "mirror.lzu.edu.cn" in low:
        return "兰州大学国内镜像"
    if "mirror.iscas.ac.cn" in low:
        return "中科院软件所镜像"
    if "mirrors.zju.edu.cn" in low:
        return "浙江大学国内镜像"
    if "mirrors.tuna.tsinghua.edu.cn" in low:
        return "清华大学国内镜像"
    if "cloud-images.ubuntu.com" in low:
        return "Ubuntu 官方源"
    if "github.com" in low:
        return "GitHub 官方源"
    if "wslstorestorage.blob.core.windows.net" in low:
        return "微软官方下载源"
    return "高速镜像" if idx == 0 else "备用源"


def _format_bytes_human(num_bytes: float) -> str:
    """格式化字节数为可读 MB/KB/GB 文本。"""
    val = max(0.0, float(num_bytes or 0.0))
    if val >= 1024 ** 3:
        return f"{val / (1024 ** 3):.2f} GB"
    if val >= 1024 ** 2:
        return f"{val / (1024 ** 2):.1f} MB"
    if val >= 1024:
        return f"{val / 1024:.0f} KB"
    return f"{int(val)} B"


def _format_speed_human(bps: float) -> str:
    """格式化下载速率为可读 MB/s 或 KB/s。"""
    val = max(0.0, float(bps or 0.0))
    if val >= 1024 ** 2:
        return f"{val / (1024 ** 2):.2f} MB/s"
    if val >= 1024:
        return f"{val / 1024:.0f} KB/s"
    return f"{val:.0f} B/s"


def _format_eta_human(seconds: Optional[float]) -> str:
    """格式化预计剩余时间为中文简洁文本。"""
    if seconds is None or seconds < 0 or seconds != seconds:
        return "计算中…"
    sec = int(round(seconds))
    if sec < 60:
        return f"约 {max(1, sec)} 秒"
    mins, rem = divmod(sec, 60)
    if mins < 60:
        return f"约 {mins} 分 {rem} 秒" if rem else f"约 {mins} 分钟"
    hours, rem_m = divmod(mins, 60)
    return f"约 {hours} 小时 {rem_m} 分"


def _find_macos_conda_solver() -> tuple[Optional[str], Optional[str]]:
    """按优先级查找 macOS 本机可用的 mamba / conda 可执行文件及所属根目录。"""
    home = os.path.expanduser("~")
    roots = [
        os.path.join(home, "miniforge3"),
        os.path.join(home, "miniconda3"),
        os.path.join(home, "mambaforge"),
        os.path.join(home, "anaconda3"),
        "/opt/homebrew/Caskroom/miniforge/base",
    ]
    for root in roots:
        for exe_name in ("mamba", "conda"):
            cand = os.path.join(root, "bin", exe_name)
            if os.path.isfile(cand) and os.access(cand, os.X_OK):
                return cand, root
    extra_dirs = ["/opt/homebrew/bin", "/usr/local/bin"]
    search_path = os.pathsep.join([*extra_dirs, os.environ.get("PATH") or ""])
    for exe_name in ("mamba", "conda"):
        found = shutil.which(exe_name, path=search_path)
        if found:
            parent = os.path.dirname(found)
            root = os.path.dirname(parent) if os.path.basename(parent) == "bin" else parent
            return found, root
    return None, None


class WslAutoInstaller:
    """后台异步执行「自动配置本机 FASTQ 分析环境」的状态管理器。"""

    def __init__(self, project_root: str, runs_dir: str):
        self.project_root = project_root
        self.runs_dir = runs_dir
        # A second start() can request the current status while holding this lock.
        self._lock = threading.RLock()
        self._running = False
        self._automatic_attempt = False
        self._worker_thread = None
        self._cancel_requested = False
        self._active_proc: Optional[subprocess.Popen] = None
        stages = self._active_stages()
        self._state: dict[str, Any] = {
            "state": "idle",  # idle | running | reboot_required | done | error | cancelled
            "stage": "check",
            "stage_label": "等待启动一键配置",
            "progress": 0,
            "target_dir": "",
            "message": "",
            "error": None,
            "needs_reboot": False,
            "download": None,
            "stages": stages,
            "stage_states": {s["id"]: "pending" for s in stages},
            "logs": [],
            "started_at": None,
            "finished_at": None,
        }

    def _active_stages(self) -> list[dict[str, str]]:
        return MACOS_SETUP_STAGES if sys.platform == "darwin" else SETUP_STAGES

    def _log(self, text: str) -> None:
        line = (text or "").rstrip()
        if not line:
            return
        with self._lock:
            logs = self._state["logs"]
            logs.append(line)
            if len(logs) > 250:
                del logs[: len(logs) - 250]

    def _clear_download_progress(self) -> None:
        with self._lock:
            self._state["download"] = None

    def _set_stage(self, stage_id: str, progress: int, message: str) -> None:
        stages = self._active_stages()
        order = [s["id"] for s in stages]
        with self._lock:
            self._state["download"] = None
            self._state["stage"] = stage_id
            self._state["progress"] = max(0, min(100, int(progress)))
            self._state["message"] = message
            lbl = next((s["label"] for s in stages if s["id"] == stage_id), stage_id)
            self._state["stage_label"] = lbl
            if stage_id in order:
                idx = order.index(stage_id)
                for i, sid in enumerate(order):
                    if i < idx:
                        self._state["stage_states"][sid] = "done"
                    elif i == idx:
                        self._state["stage_states"][sid] = "running"
                    else:
                        self._state["stage_states"][sid] = "pending"

    def get_status(self) -> dict[str, Any]:
        with self._lock:
            dl = self._state.get("download")
            return {
                **self._state,
                "download": dict(dl) if isinstance(dl, dict) else None,
                "stage_states": dict(self._state["stage_states"]),
                "logs": list(self._state["logs"][-80:]),
            }

    def start(self, conda_env: str = "mutmap", install_drive: Optional[str] = None, *, automatic: bool = False) -> dict[str, Any]:
        with self._lock:
            if self._running or (self._worker_thread is not None and self._worker_thread.is_alive()):
                return self.get_status()
            # Automatic setup is attempted at most once per writable workbench.
            # A failed/cancelled attempt can only be resumed by an explicit click.
            # Version-scoped marker: a marker written by an older release must
            # not suppress first-run setup in a newer repair release.
            marker_version = re.sub(r"[^0-9A-Za-z_.-]", "_", __version__)
            marker = os.path.join(self.runs_dir, f".wsl-auto-setup-attempted-{marker_version}")
            if automatic:
                if sys.platform not in ("win32", "darwin") or self._state["state"] != "idle":
                    return self.get_status()
                try:
                    os.makedirs(self.runs_dir, exist_ok=True)
                    with open(marker, "x", encoding="ascii") as fh:
                        fh.write(time.strftime("%Y-%m-%d %H:%M:%S"))
                except FileExistsError:
                    return {**self.get_status(), "auto_skipped": "previous_attempt"}
                except OSError:
                    return {**self.get_status(), "auto_skipped": "marker_unavailable"}
            else:
                # An explicit retry also authorizes automatic continuation on the
                # next launch if this attempt is interrupted or requires reboot.
                try:
                    os.makedirs(self.runs_dir, exist_ok=True)
                    if os.path.exists(marker):
                        os.remove(marker)
                except OSError:
                    pass
            self._automatic_attempt = automatic
            self._running = True
            self._cancel_requested = False
            stages = self._active_stages()
            init_msg = (
                "正在自动检测您的 macOS 本机生信环境与可用空间…"
                if sys.platform == "darwin"
                else "正在自动检测您的 Windows 系统功能与磁盘空间…"
            )
            init_log = (
                "[一键配置] 启动 macOS 本机 FASTQ 分析环境全自动部署…"
                if sys.platform == "darwin"
                else "[一键配置] 启动本机 FASTQ 分析环境全自动部署…"
            )
            self._state.update({
                "state": "running",
                "stage": "check",
                "stage_label": stages[0]["label"],
                "progress": 3,
                "message": init_msg,
                "error": None,
                "needs_reboot": False,
                "download": None,
                "needs_bios_virt": False,
                "bios_virtualization": None,
                "stages": stages,
                "stage_states": {s["id"]: ("running" if s["id"] == "check" else "pending") for s in stages},
                "logs": [init_log],
                "started_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                "finished_at": None,
            })

        t = threading.Thread(target=self._worker_entry, args=(conda_env, install_drive), daemon=True)
        self._worker_thread = t
        t.start()
        return self.get_status()

    def cancel(self) -> dict[str, Any]:
        with self._lock:
            self._cancel_requested = True
            proc = self._active_proc
            if proc and proc.poll() is None:
                try:
                    proc.terminate()
                except Exception:
                    pass
            if self._running:
                self._state["state"] = "cancelled"
                self._state["message"] = "已安全中止自动配置（已下载缓存将保留，下次可断点续传）。"
                # Keep the start guard until the cancelled worker actually exits.
        return self.get_status()

    def _worker_entry(self, conda_env, install_drive):
        try:
            self._worker(conda_env, install_drive)
        finally:
            with self._lock:
                self._running = False

    def _run_stream(
        self,
        cmd: list[str],
        input_bytes: Optional[bytes] = None,
        timeout_sec: Optional[int] = None,
    ) -> int:
        if self._cancel_requested:
            return 1
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE if input_bytes is not None else subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            creationflags=creationflags,
        )
        timed_out = threading.Event()
        timer = None
        if timeout_sec and timeout_sec > 0:
            def _terminate_on_timeout():
                if proc.poll() is None:
                    timed_out.set()
                    try:
                        proc.terminate()
                    except Exception:
                        pass
            timer = threading.Timer(timeout_sec, _terminate_on_timeout)
            timer.daemon = True
            timer.start()

        with self._lock:
            self._active_proc = proc
            if self._cancel_requested:
                proc.terminate()

        if input_bytes is not None and proc.stdin is not None:
            try:
                with proc.stdin as input_pipe:
                    input_pipe.write(input_bytes)
            except Exception:
                pass

        assert proc.stdout is not None
        try:
            for line in iter_console_lines(proc.stdout):
                if self._cancel_requested:
                    try:
                        proc.terminate()
                    except Exception:
                        pass
                    break
                clean = line.strip()
                if clean:
                    self._log(clean)
            rc = proc.wait()
            if timed_out.is_set():
                self._log(f"[超时] 外部命令运行超过 {timeout_sec} 秒，已请求终止。")
                return 124
            return rc
        finally:
            if timer is not None:
                timer.cancel()
            try:
                proc.stdout.close()
            finally:
                with self._lock:
                    if self._active_proc is proc:
                        self._active_proc = None

    def _download_with_fallback(
        self,
        dest_path: str,
        urls: list[str],
        label: str,
        min_bytes: int,
        *,
        progress_range: Optional[tuple[int, int]] = None,
        expected_bytes: Optional[int] = None,
        source_names: Optional[list[str]] = None,
    ) -> None:
        curl_exe = shutil.which("curl.exe") or shutil.which("curl")
        if not curl_exe:
            raise RuntimeError("系统缺少 curl.exe，无法自动下载环境包。")
        os.makedirs(os.path.dirname(dest_path) or ".", exist_ok=True)
        last_rc = 1
        total_sources = len(urls)
        try:
            for idx, url in enumerate(urls):
                if self._cancel_requested:
                    return
                src_name = (
                    source_names[idx]
                    if source_names and idx < len(source_names) and source_names[idx]
                    else _guess_source_name(url, idx)
                )
                is_last = idx == total_sources - 1

                # 先探测可用性与精确文件大小，遇 404/403/不可达秒级切源
                reachable, remote_size = _probe_remote_content_length(url, timeout_sec=8.0)
                if not reachable and not is_last:
                    self._log(f"[镜像跳过] {src_name} 暂不可达或返回错误，立即切换下一高速源 ({idx + 1}/{total_sources})")
                    continue
                total_bytes = remote_size or expected_bytes or 0

                # 检查本地已有文件（支持完好复用与异常超大残留清理）
                existing_size = 0
                if os.path.isfile(dest_path):
                    try:
                        existing_size = os.path.getsize(dest_path)
                    except OSError:
                        existing_size = 0
                if remote_size and existing_size == remote_size and existing_size >= min_bytes:
                    self._log(f"[缓存复用] {label} 已完整下载 ({_format_bytes_human(existing_size)})，跳过重复下载。")
                    return
                if remote_size and existing_size > remote_size:
                    self._log(f"[缓存清理] 检测到异常超长残留文件 ({_format_bytes_human(existing_size)} > {_format_bytes_human(remote_size)})，正在清理重下…")
                    try:
                        os.remove(dest_path)
                        existing_size = 0
                    except OSError:
                        pass

                self._log(f"[下载] 正在通过{src_name} ({idx + 1}/{total_sources}) 获取 {label}（支持断点续传）…")

                def _run_one_attempt(resume: bool) -> tuple[int, str]:
                    if is_last:
                        curl_args = [
                            curl_exe, "-fL",
                            *(["-C", "-"] if resume else []),
                            "--retry", "2", "--retry-delay", "3",
                            "--connect-timeout", "20",
                            "--speed-time", "60", "--speed-limit", "5120",
                            "--max-time", "2400",
                            "-sS", url, "-o", dest_path,
                        ]
                        t_sec = 2460
                    else:
                        curl_args = [
                            curl_exe, "-fL",
                            *(["-C", "-"] if resume else []),
                            "--retry", "1", "--retry-delay", "2",
                            "--connect-timeout", "15",
                            "--speed-time", "25", "--speed-limit", "30720",
                            "--max-time", "1800",
                            "-sS", url, "-o", dest_path,
                        ]
                        t_sec = 1860

                    stop_evt = threading.Event()
                    t0 = time.monotonic()
                    samples: list[tuple[float, int]] = []
                    last_log_t = t0
                    last_log_pct_bucket = -1

                    def _update_dl_snapshot(final: bool = False) -> None:
                        nonlocal last_log_t, last_log_pct_bucket
                        now = time.monotonic()
                        cur_bytes = 0
                        try:
                            if os.path.isfile(dest_path):
                                cur_bytes = os.path.getsize(dest_path)
                        except OSError:
                            cur_bytes = 0
                        samples.append((now, cur_bytes))
                        if len(samples) > 8:
                            del samples[:-8]
                        speed_bps = 0.0
                        if len(samples) >= 2:
                            dt = samples[-1][0] - samples[0][0]
                            db = samples[-1][1] - samples[0][1]
                            if dt > 0.05 and db >= 0:
                                speed_bps = db / dt
                        if total_bytes > 0:
                            raw_pct = (cur_bytes / total_bytes) * 100.0
                            pct = round(min(100.0 if final else 99.9, max(0.0, raw_pct)), 1)
                            rem = max(0, total_bytes - cur_bytes)
                            eta_sec = (rem / speed_bps) if speed_bps > 1024 else None
                        else:
                            pct = None
                            eta_sec = None
                        elapsed = max(0.0, now - t0)

                        dl_info = {
                            "active": not final,
                            "label": label,
                            "source": src_name,
                            "source_index": idx + 1,
                            "source_total": total_sources,
                            "downloaded_bytes": cur_bytes,
                            "total_bytes": total_bytes if total_bytes > 0 else None,
                            "percent": pct,
                            "speed_bps": round(speed_bps, 1),
                            "eta_seconds": round(eta_sec, 1) if eta_sec is not None else None,
                            "elapsed_seconds": round(elapsed, 1),
                        }
                        if total_bytes > 0 and pct is not None:
                            msg = (
                                f"正在通过{src_name}下载 {label} · {pct:.1f}%"
                                f"（{_format_bytes_human(cur_bytes)} / {_format_bytes_human(total_bytes)}"
                                f" · {_format_speed_human(speed_bps)}"
                                f" · 预计剩余 {_format_eta_human(eta_sec)}）"
                            )
                        else:
                            msg = (
                                f"正在通过{src_name}下载 {label}"
                                f"（已下载 {_format_bytes_human(cur_bytes)}"
                                f" · {_format_speed_human(speed_bps)}）"
                            )
                        with self._lock:
                            self._state["download"] = dl_info
                            self._state["message"] = msg
                            if progress_range and pct is not None:
                                p_start, p_end = progress_range
                                mapped = int(round(p_start + (p_end - p_start) * (pct / 100.0)))
                                self._state["progress"] = max(0, min(100, mapped))

                        if not final and cur_bytes > 0:
                            pct_bucket = int(pct // 10) if pct is not None else -1
                            if (pct_bucket > last_log_pct_bucket and pct_bucket >= 1) or (now - last_log_t >= 15.0):
                                last_log_t = now
                                if pct_bucket > last_log_pct_bucket:
                                    last_log_pct_bucket = pct_bucket
                                self._log(f"[下载进度] {msg}")

                    def _monitor() -> None:
                        _update_dl_snapshot(final=False)
                        while not stop_evt.wait(0.5):
                            if self._cancel_requested:
                                break
                            _update_dl_snapshot(final=False)

                    mon = threading.Thread(target=_monitor, daemon=True)
                    mon.start()
                    with self._lock:
                        log_start_idx = len(self._state["logs"])
                    try:
                        rc_local = self._run_stream(curl_args, timeout_sec=t_sec)
                    finally:
                        stop_evt.set()
                        mon.join(timeout=1.5)
                    with self._lock:
                        attempt_out = "\n".join(self._state["logs"][log_start_idx:])
                    return rc_local, attempt_out

                rc, out_txt = _run_one_attempt(resume=True)
                last_rc = rc
                if self._cancel_requested:
                    return
                if rc != 0 and (rc == 33 or "416" in out_txt or "range" in out_txt.lower()):
                    self._log(f"[断点重置] {src_name} 检测到续传范围冲突（HTTP 416 / 退出码 {rc}），清理残留后重新下载…")
                    try:
                        if os.path.isfile(dest_path):
                            os.remove(dest_path)
                    except OSError:
                        pass
                    rc, out_txt = _run_one_attempt(resume=False)
                    last_rc = rc
                    if self._cancel_requested:
                        return
                if rc == 0 and os.path.isfile(dest_path) and os.path.getsize(dest_path) >= min_bytes:
                    final_sz = os.path.getsize(dest_path)
                    self._log(f"[下载完成] {label} ({_format_bytes_human(final_sz)}，来源：{src_name})")
                    if progress_range:
                        with self._lock:
                            self._state["progress"] = max(0, min(100, int(progress_range[1])))
                    return
                if not is_last:
                    self._log(f"[源切换] {src_name} 下载中断或过慢（退出码 {rc}），正在切换下一高速源…")
            raise RuntimeError(f"下载 {label} 失败（退出码 {last_rc}，已尝试全部 {total_sources} 个源），请检查网络连接后重试。")
        finally:
            self._clear_download_progress()

    def _ensure_wsl2_kernel(self, wsl_exe: str, cache_dir: str, offline_cache_dir: str) -> bool:
        """自动下载并静默安装微软官方 WSL2 内核更新包（wsl_update_x64.msi），必要时回退 wsl --update。"""
        if sys.platform != "win32":
            return True
        msi_path = find_cached_file(WSL_KERNEL_MSI_NAME, 10_000_000, [offline_cache_dir, cache_dir])
        if not msi_path:
            msi_dest = os.path.join(cache_dir, WSL_KERNEL_MSI_NAME)
            try:
                self._download_with_fallback(
                    msi_dest,
                    [WSL_KERNEL_MSI_URL],
                    "微软官方 WSL2 内核更新包",
                    10_000_000,
                    expected_bytes=17_100_000,
                    source_names=["微软官方下载源"],
                )
                if os.path.isfile(msi_dest) and os.path.getsize(msi_dest) >= 10_000_000:
                    msi_path = msi_dest
            except Exception as dl_exc:
                self._log(f"[内核更新] 下载 {WSL_KERNEL_MSI_NAME} 未完成，将尝试 wsl --update：{dl_exc}")
        if self._cancel_requested:
            return False
        if msi_path and os.path.isfile(msi_path):
            self._log("[内核更新] 正在静默安装微软官方 WSL2 内核组件（如弹出管理员授权窗请点击「是」）…")
            msi_esc = msi_path.replace("'", "''")
            ps_cmd = (
                f"$p = Start-Process msiexec.exe -Verb RunAs -Wait -PassThru "
                f"-ArgumentList '/i','{msi_esc}','/qn','/norestart'; "
                f"exit $p.ExitCode"
            )
            rc_msi = self._run_stream(["powershell", "-NoProfile", "-Command", ps_cmd], timeout_sec=180)
            if rc_msi in (0, 3010):
                self._log("[内核更新] WSL2 内核组件安装完成。")
            else:
                self._log(f"[内核更新] msiexec 返回退出码 {rc_msi}，将尝试 wsl --update 兜底。")
        if not has_wsl2_kernel_installed() and not self._cancel_requested:
            self._log("[内核更新] 回退尝试 wsl --update --web-download…")
            rc_u1 = self._run_stream([wsl_exe, "--update", "--web-download"], timeout_sec=300)
            if rc_u1 != 0 and not has_wsl2_kernel_installed() and not self._cancel_requested:
                self._log("[内核更新] 回退尝试 wsl --update…")
                self._run_stream([wsl_exe, "--update"], timeout_sec=300)
        return has_wsl2_kernel_installed()

    def _worker(self, conda_env: str, install_drive: Optional[str] = None) -> None:
        from app.ui_locale import read_language
        display_language = read_language(self.runs_dir) or "zh"
        try:
            if sys.platform == "darwin":
                self._worker_macos(conda_env)
                return
            if sys.platform != "win32":
                raise RuntimeError("自动 WSL2 配置仅适用于 Windows 10 / 11 桌面系统。")

            # Step 1: 体检现有环境与智能选盘
            self._set_stage("check", 8, "正在检测当前是否已有可用工具链与最充裕磁盘…")
            env_now = detect_upstream_env(conda_env=conda_env, force_refresh=True)
            if self._cancel_requested:
                return
            if env_now.get("can_run_wsl") and (env_now.get("tools") or {}).get("fastp"):
                mem_health = None
                try:
                    from app.wsl_memory_config import run_windows_memory_health_check

                    mem_health = run_windows_memory_health_check(
                        auto_repair_wslconfig=True,
                        auto_shutdown_if_repaired=True,
                    )
                    with self._lock:
                        self._state["memory_health"] = mem_health
                    if mem_health.get("summary"):
                        self._log(f"[环境体检] {mem_health['summary']}")
                except Exception as exc:
                    self._log(f"[环境体检] 内存与页面文件检测已跳过：{exc}")
                if mem_health and (mem_health.get("pagefile") or {}).get("needs_enable"):
                    self._finish_success(
                        f"生信工具链已就绪，但检测到 Windows 页面文件未开启（{(mem_health.get('pagefile') or {}).get('pagefile_gb', 0.0):.1f} GB），建议在弹窗中开启并重启生效。"
                    )
                else:
                    self._finish_success(f"本机已就绪 WSL2 ({env_now.get('default_distro')}) 与完整生信工具链，无需重复安装！")
                return

            if self._automatic_attempt and not env_now.get("wsl_distros"):
                try:
                    registered = registered_user_distros()
                except (OSError, ImportError) as exc:
                    raise RuntimeError(f"无法确认现有 WSL 注册信息，自动配置已暂停。请重新检测或手动续装：{exc}") from exc
                if registered:
                    with self._lock:
                        self._state["auto_skipped"] = "registered_distro_unreachable"
                    raise RuntimeError("已注册 WSL 发行版但本次检测无法连接：" + ", ".join(registered) + "。为保护已有环境，已暂停自动配置，请重新检测。")

            # 前置检测主板 BIOS/UEFI 硬件虚拟化是否已开启（避免装完系统组件后导入 Ubuntu 时才报错）
            self._set_stage("check", 10, "正在前置检测主板 BIOS/UEFI CPU 硬件虚拟化开关…")
            bios_info = probe_bios_virtualization()
            with self._lock:
                self._state["bios_virtualization"] = bios_info
            if self._cancel_requested:
                return
            if bios_info.get("enabled") is False and not env_now.get("can_run_wsl"):
                hint = bios_info.get("bios_option_hint") or "Intel Virtualization Technology (VT-x) 或 AMD SVM Mode"
                self._log(f"[前置检测拦截] 检测到主板 BIOS 硬件虚拟化尚未开启（建议开启项：{hint}）。")
                with self._lock:
                    self._running = False
                    self._state["state"] = "bios_required"
                    self._state["needs_bios_virt"] = True
                    self._state["progress"] = 10
                    self._state["stage_states"]["check"] = "failed"
                    self._state["message"] = (
                        f"检测到本机主板 BIOS/UEFI 尚未开启 CPU 硬件虚拟化（{hint}）。"
                        "Windows 软件无法直接修改主板固件开关：请点击下方「重启并直接进入 UEFI/BIOS 设置」按钮，"
                        f"找到并开启 {hint}（设为 Enabled）后按 F10 保存退出，回到桌面后再次点击「一键自动配置」即可完成安装。"
                    )
                    self._state["finished_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
                return
            elif bios_info.get("enabled") is True:
                self._log("[前置检测通过] CPU 硬件虚拟化已开启（BIOS/UEFI 正常）。")
            else:
                self._log("[前置检测] 暂无法直接读取固件虚拟化标志，继续常规配置流程。")

            best_drive, free_gb = None, 0.0
            manual = normalize_drive_letter(install_drive)
            if manual and os.path.isdir(manual + "\\"):
                try:
                    free_gb = round(shutil.disk_usage(manual + "\\").free / (1024 ** 3), 1)
                    best_drive = manual
                except OSError:
                    best_drive = None
            manual_picked = best_drive is not None
            if best_drive is None:
                best_drive, free_gb = choose_best_wsl_drive()
            if self._automatic_attempt and free_gb < 15:
                raise RuntimeError("自动配置需要至少 15 GiB 可用磁盘空间。请释放空间或手动选择安装盘。")
            wsl_root = os.path.join(best_drive + "\\", "WSL", "Ubuntu")
            cache_dir = os.path.join(best_drive + "\\", "WSL", "cache")
            offline_cache_dir = os.path.join(self.project_root, "wsl_offline_cache")
            with self._lock:
                self._state["target_dir"] = wsl_root
            if manual_picked:
                self._log(f"[选盘策略] 已按您手动指定选定 {wsl_root}（剩余空间 {free_gb:.1f} GB）")
                if free_gb < 15:
                    self._log(f"[空间提醒] {best_drive} 剩余不足 15 GB，Ubuntu 与生信工具链安装后可能空间紧张。")
            else:
                self._log(f"[选盘策略] 已自动选定 {wsl_root}（剩余空间 {free_gb:.1f} GB，保护 C 盘不被占满）")

            feat = probe_windows_wsl_features()
            if feat.get("needs_enable_and_reboot") and not env_now.get("wsl_ready"):
                # 首次在全新 Windows 上需要开启 WSL2 功能并重启一次
                self._set_stage("check", 18, "正在请求系统授权开启 Windows WSL2 功能（请在弹出的确认窗点「是」）…")
                setup_dir = os.path.join(self.project_root, "scripts", "wsl_setup")
                post_ps1 = os.path.join(setup_dir, "post_reboot_setup_wsl.ps1")
                studio_exe = os.path.join(self.project_root, "SeqFree.exe")
                if not os.path.isfile(studio_exe):
                    studio_exe = os.path.join(self.project_root, "PhenoBSA.exe")
                if not os.path.isfile(studio_exe):
                    studio_exe = os.path.join(self.project_root, "MutMapStudio.exe")
                if not os.path.isfile(studio_exe):
                    studio_exe = None

                elev_ps1 = os.path.join(self.runs_dir, "_enable_wsl2_once.ps1")
                os.makedirs(self.runs_dir, exist_ok=True)
                with open(elev_ps1, "w", encoding="utf-8-sig") as fh:
                    fh.write(
                        build_elevated_enable_wsl_script(
                            post_ps1,
                            studio_exe=studio_exe,
                            language=display_language,
                            conda_env=conda_env,
                            install_drive=best_drive if manual_picked else None,
                            enable_pagefile=True,
                            pagefile_drive=best_drive,
                        )
                    )

                self._log("[系统授权] 正在拉起 Windows UAC 授权以自动启用 WSL2 与虚拟机平台并注册重启续跑…")
                uac_cmd = (
                    f"$p = Start-Process powershell.exe -Verb RunAs -Wait -PassThru "
                    f"-ArgumentList '-NoProfile','-ExecutionPolicy','Bypass','-File','{elev_ps1.replace(chr(39), chr(39)*2)}'; "
                    f"exit $p.ExitCode"
                )
                rc_uac = self._run_stream(["powershell", "-NoProfile", "-Command", uac_cmd], timeout_sec=180)
                if rc_uac == 124:
                    raise RuntimeError("等待 Windows 管理员授权超过 180 秒，已停止等待。请检查是否有隐藏的 UAC 确认窗口；确认后再点击「继续配置」。")
                if rc_uac != 0:
                    raise RuntimeError("未能获得管理员授权开启 WSL2 功能。请再次点击一键配置并在系统弹窗中点击「是」。")

                # 提前写入 .wslconfig 内存分配，保证重启后 WSL2 首次冷启动直接生效
                try:
                    from app.wsl_memory_config import ensure_wsl_memory_config

                    mem_cfg = ensure_wsl_memory_config(require_wsl_exe=False, check_running=False)
                    if mem_cfg.get("changed"):
                        self._log(f"[内存配置] {mem_cfg.get('message')}")
                except Exception as exc:
                    self._log(f"[内存配置] 预写入 .wslconfig 已跳过：{exc}")

                # 顺手预缓存 Ubuntu、WSL2 内核更新包与 Miniforge3 安装包到非 C 盘，这样重启后秒速完成
                self._set_stage("ubuntu", 24, "系统 WSL2 功能已开启！正在提前预缓存安装包，重启后将自动完成剩余配置…")
                os.makedirs(cache_dir, exist_ok=True)
                if not find_cached_file(UBUNTU_TAR_NAME, 250_000_000, [offline_cache_dir, cache_dir]):
                    try:
                        self._download_with_fallback(
                            os.path.join(cache_dir, UBUNTU_TAR_NAME),
                            [u for _, u in UBUNTU_MIRROR_SOURCES],
                            "Ubuntu 24.04 LTS WSL 镜像",
                            250_000_000,
                            progress_range=(24, 48),
                            expected_bytes=UBUNTU_EXPECTED_BYTES,
                            source_names=[n for n, _ in UBUNTU_MIRROR_SOURCES],
                        )
                    except Exception as dl_exc:
                        self._log(f"[提示] 预缓存 Ubuntu 可在重启后继续：{dl_exc}")
                if not has_wsl2_kernel_installed() and not find_cached_file(WSL_KERNEL_MSI_NAME, 10_000_000, [offline_cache_dir, cache_dir]):
                    try:
                        self._download_with_fallback(
                            os.path.join(cache_dir, WSL_KERNEL_MSI_NAME),
                            [WSL_KERNEL_MSI_URL],
                            "微软官方 WSL2 内核更新包",
                            10_000_000,
                            expected_bytes=17_100_000,
                            source_names=["微软官方下载源"],
                        )
                    except Exception as dl_exc:
                        self._log(f"[提示] 预缓存 WSL2 内核包可在重启后继续：{dl_exc}")

                with self._lock:
                    self._running = False
                    self._state["state"] = "reboot_required"
                if manual_picked:
                    self._log(f"[提示] 重启后的自动续装脚本将重新按剩余空间选盘；如需固定安装到 {best_drive}，请重启后在工作台再次点击一键配置并选择该盘。")
                with self._lock:
                    self._state["needs_reboot"] = True
                    self._state["progress"] = 50
                    self._state["stage_states"]["check"] = "done"
                    self._state["stage_states"]["ubuntu"] = "pending"
                    self._state["message"] = (
                        "Windows WSL2 功能已为您自动开启，并已登记开机自动续装！"
                        "只需重启一次电脑，重新登录后系统将自动完成剩余环境配置并自动打开 SeqFree，无需任何手动操作。"
                    )
                    self._state["finished_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
                return

            # Step 2: 部署 Ubuntu 24.04 LTS 到充裕非 C 盘并优化秒级启动
            try:
                from app.wsl_memory_config import ensure_wsl_memory_config

                mem_cfg = ensure_wsl_memory_config(require_wsl_exe=False, auto_shutdown=True)
                if mem_cfg.get("changed") or mem_cfg.get("swapfile_dir_created"):
                    self._log(f"[内存配置] {mem_cfg.get('message')}")
            except Exception as exc:
                self._log(f"[内存配置] 自动写入 .wslconfig 已跳过：{exc}")

            try:
                from app.wslg_health import check_and_repair_wslg_rdclientax

                wslg_res = check_and_repair_wslg_rdclientax(runs_dir=self.runs_dir, auto_repair=True)
                if wslg_res.get("status") in ("repaired", "corrupted_mitigated", "corrupted"):
                    self._log(f"[WSLg 自检] {wslg_res.get('summary')}")
            except Exception as exc:
                self._log(f"[WSLg 自检] rdclientax.dll 检测已跳过：{exc}")

            wsl_exe = shutil.which("wsl") or "wsl"
            raw_distros = env_now.get("wsl_distros") or []
            usable_distros = filter_usable_wsl_distros(raw_distros)
            if raw_distros and len(usable_distros) < len(raw_distros):
                skipped = [d for d in raw_distros if d not in usable_distros]
                self._log(f"[提示] 已自动跳过非用户态容器 WSL 发行版：{', '.join(skipped)}")

            target_distro = ""
            creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            for cand in usable_distros:
                try:
                    chk = subprocess.run(
                        [wsl_exe, "-d", cand, "--", "sh", "-c", "command -v bash >/dev/null 2>&1"],
                        stdin=subprocess.DEVNULL,
                        capture_output=True,
                        timeout=15,
                        creationflags=creationflags,
                    )
                    if chk.returncode == 0:
                        target_distro = cand
                        break
                    self._log(f"[提示] 跳过不含 bash 的精简发行版「{cand}」，将部署完整 Ubuntu 24.04 LTS…")
                except Exception as exc:
                    self._log(f"[检测未完成] {cand}: {exc}")

            if not target_distro and usable_distros:
                raise RuntimeError("已发现现有 WSL 发行版，但暂时无法确认可以启动 Bash。请重新检测或检查 WSL 状态；不会覆盖已有发行版。")
            if not target_distro:
                self._set_stage("ubuntu", 22, f"正在准备 Ubuntu 24.04 LTS（安装路径：{wsl_root}）…")
                with self._lock:
                    ver_log_idx = len(self._state["logs"])
                rc_ver = self._run_stream([wsl_exe, "--set-default-version", "2"], timeout_sec=60)
                with self._lock:
                    ver_out = "\n".join(self._state["logs"][ver_log_idx:])
                if (not has_wsl2_kernel_installed()) or rc_ver != 0 or is_wsl2_kernel_error_text(ver_out):
                    self._log("[内核更新] 检测到 WSL2 内核组件缺失或需更新，正在自动安装…")
                    self._ensure_wsl2_kernel(wsl_exe, cache_dir, offline_cache_dir)
                    self._run_stream([wsl_exe, "--set-default-version", "2"], timeout_sec=60)

                tar_path = find_cached_file(UBUNTU_TAR_NAME, 250_000_000, [offline_cache_dir, cache_dir])
                if tar_path:
                    self._log(f"[极速复用] 检测到本地缓存镜像，跳过下载：{tar_path}")
                else:
                    tar_path = os.path.join(cache_dir, UBUNTU_TAR_NAME)
                    self._set_stage("ubuntu", 24, "正在选择国内高速镜像下载 Ubuntu 24.04 LTS（约 340.2 MB，支持断点续传）…")
                    self._download_with_fallback(
                        tar_path,
                        [u for _, u in UBUNTU_MIRROR_SOURCES],
                        "Ubuntu 24.04 LTS 镜像",
                        250_000_000,
                        progress_range=(24, 44),
                        expected_bytes=UBUNTU_EXPECTED_BYTES,
                        source_names=[n for n, _ in UBUNTU_MIRROR_SOURCES],
                    )

                if self._cancel_requested:
                    return

                self._set_stage("ubuntu", 45, f"正在导入 Ubuntu 24.04 LTS 至 {wsl_root}。首次导入可能需要数分钟，请勿关闭软件…")
                os.makedirs(wsl_root, exist_ok=True)
                if os.listdir(wsl_root):
                    raise RuntimeError(f"安装目录 {wsl_root} 非空，可能含已有 Ubuntu 虚拟磁盘。为保护数据已停止导入；请检查已有 WSL，或选择其他空安装目录所在盘。")

                def _run_import_with_heartbeat() -> tuple[int, str]:
                    imp_stop = threading.Event()
                    imp_t0 = time.monotonic()
                    vhdx_path = os.path.join(wsl_root, "ext4.vhdx")

                    def _imp_hb() -> None:
                        while not imp_stop.wait(1.5):
                            if self._cancel_requested:
                                break
                            elapsed = max(0, int(time.monotonic() - imp_t0))
                            written = 0
                            try:
                                if os.path.isfile(vhdx_path):
                                    written = os.path.getsize(vhdx_path)
                            except OSError:
                                written = 0
                            est_pct = min(56, 45 + int(min(11, elapsed // 8)))
                            if written > 0:
                                hb_msg = f"正在导入 Ubuntu 24.04 LTS 至 {wsl_root}（已写入 {_format_bytes_human(written)} · 已耗时 {elapsed} 秒）…"
                            else:
                                hb_msg = f"正在导入 Ubuntu 24.04 LTS 至 {wsl_root}（已耗时 {elapsed} 秒，首次解压写入虚拟磁盘请稍候）…"
                            with self._lock:
                                self._state["progress"] = max(int(self._state.get("progress") or 0), est_pct)
                                self._state["message"] = hb_msg

                    hb_thread = threading.Thread(target=_imp_hb, daemon=True)
                    hb_thread.start()
                    with self._lock:
                        start_idx = len(self._state["logs"])
                    try:
                        rc_local = self._run_stream(
                            [wsl_exe, "--import", "Ubuntu", wsl_root, tar_path, "--version", "2"],
                            timeout_sec=900,
                        )
                    finally:
                        imp_stop.set()
                        hb_thread.join(timeout=1.5)
                    with self._lock:
                        detail_local = "\n".join(self._state["logs"][start_idx:])
                    return rc_local, detail_local

                rc_imp, imp_detail = _run_import_with_heartbeat()
                if rc_imp != 0 and is_wsl2_kernel_error_text(imp_detail) and os.path.isdir(wsl_root) and not os.listdir(wsl_root):
                    self._log("[内核更新] 导入提示需要更新 WSL2 内核组件，正在自动安装并重试导入…")
                    self._ensure_wsl2_kernel(wsl_exe, cache_dir, offline_cache_dir)
                    self._run_stream([wsl_exe, "--set-default-version", "2"], timeout_sec=60)
                    rc_imp, imp_detail = _run_import_with_heartbeat()
                if rc_imp == 124:
                    raise RuntimeError("导入 Ubuntu 超过 15 分钟，已停止等待。请检查 WSL 服务、虚拟机平台和目标磁盘；不会自动删除或覆盖目标目录。")
                if rc_imp != 0:
                    low_detail = imp_detail.lower()
                    is_env_error = (
                        is_wsl2_kernel_error_text(imp_detail)
                        or any(k in low_detail for k in ("virtualization", "虚拟化", "0x80370102", "0x800701bc"))
                    )
                    # 仅在非内核/非虚拟化环境错误时隔离疑似损坏的缓存 tar 包
                    if not is_env_error and tar_path and os.path.isfile(tar_path) and os.path.dirname(tar_path) == cache_dir:
                        try:
                            os.replace(tar_path, tar_path + ".corrupt")
                        except OSError:
                            pass
                    with self._lock:
                        detail = " | ".join(self._state["logs"][-5:])[:600]
                    raise RuntimeError(f"导入 Ubuntu 到 WSL2 失败（退出码 {rc_imp} / 0x{rc_imp & 0xffffffff:08X}）。{detail}。请按实际 WSL 错误检查系统服务、内核、虚拟化和目标目录；不会删除已有数据。")
                self._run_stream([wsl_exe, "--set-default", "Ubuntu"], timeout_sec=30)
                target_distro = "Ubuntu"

                # 关闭非必要 systemd，彻底消除 Ubuntu 24.04 冷启动等待 60 秒问题
                self._log("[性能优化] 优化快速冷启动（关闭非必要 systemd 等待）…")
                self._run_stream(
                    [wsl_exe, "-d", target_distro, "--", "bash", "-s"],
                    input_bytes=b"printf '[boot]\\nsystemd=false\\n' > /etc/wsl.conf\n",
                    timeout_sec=120,
                )
                self._run_stream([wsl_exe, "--terminate", target_distro], timeout_sec=60)
                time.sleep(2)
            else:
                self._set_stage("ubuntu", 48, f"检测到已有 WSL 发行版「{target_distro}」，直接复用！")
                self._log(f"[复用] 复用现有 WSL 发行版：{target_distro}")

            if self._cancel_requested:
                return

            # Step 3: 优先使用随包内置纯净离线生信包（零联网 2-5 秒部署），无离线包时回退 Miniforge3 安装
            bioenv_offline_tar = find_cached_file(BIOENV_OFFLINE_TAR_NAME, 5_000_000, [offline_cache_dir, cache_dir])
            mf_cached = None
            if bioenv_offline_tar:
                self._set_stage("conda", 62, "检测到随包内置离线生信工具链，正在秒速离线部署（无需联网下载）…")
                self._log(f"[离线极速通道] 复用内置生信工具包，跳过 Miniforge3 下载：{bioenv_offline_tar}")
            else:
                self._set_stage("conda", 58, "正在安装轻量化 Miniforge3 与清华 Bioconda 高速源…")
                mf_cached = find_cached_file(MINIFORGE_SH_NAME, 60_000_000, [offline_cache_dir, cache_dir])
                if not mf_cached:
                    try:
                        mf_dest = os.path.join(cache_dir, MINIFORGE_SH_NAME)
                        self._download_with_fallback(
                            mf_dest,
                            [MINIFORGE_MIRROR_URL, MINIFORGE_OFFICIAL_URL],
                            "Miniforge3 安装包",
                            60_000_000,
                            progress_range=(58, 70),
                            expected_bytes=MINIFORGE_EXPECTED_BYTES,
                            source_names=["清华大学国内镜像", "GitHub 官方源"],
                        )
                        mf_cached = mf_dest
                    except Exception as exc:
                        self._log(f"[提示] 宿主机预下载 Miniforge3 未完成，将由 Linux 内自动下载：{exc}")

            if self._cancel_requested:
                return

            setup_dir = os.path.join(self.project_root, "scripts", "wsl_setup")
            setup_sh = os.path.join(setup_dir, "setup_bioenv.sh")
            env_yml = os.path.join(setup_dir, "environment_upstream.yml")
            if not os.path.isfile(setup_sh) or not os.path.isfile(env_yml):
                raise FileNotFoundError(f"缺少安装脚本：{setup_sh}")

            # 强制确保 LF 行尾，防 Windows CRLF / 孤立 CR 报错
            for fpath in (setup_sh, env_yml):
                with open(fpath, "rb") as fh:
                    contents = fh.read()
                normalized = contents.replace(b"\r\n", b"\n").replace(b"\r", b"\n")
                if normalized != contents:
                    with open(fpath, "wb") as fh:
                        fh.write(normalized)

            if bioenv_offline_tar:
                self._set_stage("tools", 76, "正在离线解压并校验 fastp / minibwa / bwa-mem2 / minimap2 / samtools / bcftools…")
            else:
                self._set_stage("tools", 72, "正在自动安装 fastp / minibwa / bwa-mem2 / samtools / bcftools（约 1–3 分钟，请稍候）…")
            setup_sh_wsl = win_to_wsl_path(setup_sh)
            mf_wsl_env = f'export MINIFORGE_CACHE_SH={shlex.quote(win_to_wsl_path(mf_cached))}\n' if mf_cached else ""
            bioenv_wsl_env = f'export BIOENV_OFFLINE_TAR={shlex.quote(win_to_wsl_path(bioenv_offline_tar))}\n' if bioenv_offline_tar else ""
            run_script = (
                'export PATH="/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"\n'
                f"{bioenv_wsl_env}"
                f"{mf_wsl_env}"
                f"export PHENOBSA_UI_LANG={display_language}\n"
                f'bash {shlex.quote(setup_sh_wsl)} {shlex.quote(conda_env)}\n'
            ).encode("utf-8")
            rc_env = self._run_stream([wsl_exe, "-d", target_distro, "--", "bash", "-s"], input_bytes=run_script, timeout_sec=1800)
            if self._cancel_requested:
                return
            if rc_env == 124:
                raise RuntimeError("生信工具链安装超过 30 分钟，已停止等待。已下载的缓存和已安装的软件包会保留，可检查网络后继续配置。")
            if rc_env != 0:
                detail = ""
                with self._lock:
                    recent_logs = list(self._state.get("logs") or [])[-20:]
                for ln in reversed(recent_logs):
                    low_ln = ln.lower()
                    if "[error]" in low_ln or "command not found" in low_ln or "no such file" in low_ln:
                        detail = f"（详情：{ln.strip()[:160]}）"
                        break
                raise RuntimeError(f"生信工具链安装未完成（退出码 {rc_env}）{detail}，请展开下方日志查看详情或点击重试。")

            # Step 5: 最终验证工作台绿灯状态
            self._set_stage("verify", 94, "正在执行全工具链最终体检并解锁一键端到端运行…")
            final_env = detect_upstream_env(conda_env=conda_env, force_refresh=True)
            if not (final_env.get("tools") or {}).get("fastp"):
                raise RuntimeError("尚未检测到 fastp。请检查所选环境或重试安装。")
            if not final_env.get("can_run_wsl"):
                raise RuntimeError("工具链已安装但最终校验未通过，请点击「重新检测环境」刷新查看。")

            try:
                from app.wsl_memory_config import run_windows_memory_health_check

                mem_health = run_windows_memory_health_check(
                    auto_repair_wslconfig=True,
                    auto_shutdown_if_repaired=True,
                )
                with self._lock:
                    self._state["memory_health"] = mem_health
                if mem_health.get("summary"):
                    self._log(f"[环境体检] {mem_health['summary']}")
            except Exception as exc:
                self._log(f"[环境体检] 内存与页面文件检测已跳过：{exc}")
            self._finish_success(f"WSL2 ({target_distro}) 已就绪，已检测到 fastp、比对器、samtools、bcftools 和 tabix。")
        except Exception as exc:
            with self._lock:
                self._running = False
                if not self._cancel_requested:
                    self._state["state"] = "error"
                    self._state["error"] = str(exc)
                    self._state["message"] = f"自动配置中断：{exc}"
                    cur = self._state.get("stage")
                    if cur in self._state["stage_states"]:
                        self._state["stage_states"][cur] = "failed"
                    self._state["finished_at"] = time.strftime("%Y-%m-%d %H:%M:%S")

    def _worker_macos(self, conda_env: str) -> None:
        env_name = (conda_env or "mutmap").strip() or "mutmap"
        self._set_stage("check", 8, "正在检测 macOS 本机已有生信工具链与可用磁盘空间…")
        env_now = detect_upstream_env(conda_env=env_name, force_refresh=True)
        if self._cancel_requested:
            return
        if env_now.get("can_run_wsl") and (env_now.get("tools") or {}).get("fastp") and env_now.get("has_minimap2"):
            self._finish_success("本机 macOS 已就绪完整生信工具链（fastp / 比对器 / minimap2 / samtools / bcftools / tabix），无需重复安装！")
            return

        home_dir = os.path.expanduser("~")
        try:
            free_gb = shutil.disk_usage(home_dir).free / (1024 ** 3)
            self._log(f"[磁盘检查] 用户目录 {home_dir} 剩余可用空间 {free_gb:.1f} GB")
            if free_gb < 3.0:
                raise RuntimeError(f"用户目录所在磁盘剩余空间仅 {free_gb:.1f} GB（至少需要 3.0 GB），请清理空间后重试。")
        except OSError:
            pass

        self._set_stage("ubuntu", 20, "正在检测本机 Conda / Mamba 包管理器…")
        solver, conda_root = _find_macos_conda_solver()
        if solver and conda_root:
            with self._lock:
                self._state["target_dir"] = conda_root
            self._log(f"[包管理器] 检测到已有 Conda/Mamba：{solver}")
            self._set_stage("conda", 50, "已检测到本机 Conda / Mamba，跳过 Miniforge3 安装…")
        else:
            mf_root = os.path.join(home_dir, "miniforge3")
            with self._lock:
                self._state["target_dir"] = mf_root
            arch = "arm64" if platform.machine().lower() in ("arm64", "aarch64") else "x86_64"
            fname = f"Miniforge3-MacOSX-{arch}.sh"
            cache_dir = os.path.join(self.runs_dir, "setup_cache")
            sh_path = os.path.join(cache_dir, fname)

            self._set_stage("conda", 32, f"正在准备 Miniforge3 ({arch}) 安装包…")
            if os.path.isfile(sh_path) and os.path.getsize(sh_path) >= 45_000_000:
                self._log(f"[缓存复用] 已存在 Miniforge3 安装包：{sh_path}")
            else:
                official_url = f"https://github.com/conda-forge/miniforge/releases/latest/download/{fname}"
                mirror_url = f"https://mirrors.tuna.tsinghua.edu.cn/github-release/conda-forge/miniforge/LatestRelease/{fname}"
                urls = [mirror_url, official_url] if _probe_http_reachable(mirror_url) else [official_url, mirror_url]
                names = ["清华大学国内镜像", "GitHub 官方源"] if urls[0] == mirror_url else ["GitHub 官方源", "清华大学国内镜像"]
                self._download_with_fallback(
                    sh_path,
                    urls,
                    f"Miniforge3 ({arch})",
                    45_000_000,
                    progress_range=(32, 46),
                    expected_bytes=MINIFORGE_EXPECTED_BYTES,
                    source_names=names,
                )

            if self._cancel_requested:
                return

            self._set_stage("conda", 48, f"正在静默安装 Miniforge3 至 {mf_root}（无需 sudo 密码）…")
            cmd = ["bash", sh_path, "-b", "-u", "-p", mf_root] if os.path.exists(mf_root) else ["bash", sh_path, "-b", "-p", mf_root]
            rc_mf = self._run_stream(cmd, timeout_sec=600)
            if self._cancel_requested:
                return
            if rc_mf == 124:
                raise RuntimeError("安装 Miniforge3 超时，请检查本机环境后点击重试。")
            if rc_mf != 0:
                raise RuntimeError(f"安装 Miniforge3 失败（退出码 {rc_mf}），请展开日志查看详情。")

            mamba_bin = os.path.join(mf_root, "bin", "mamba")
            conda_bin = os.path.join(mf_root, "bin", "conda")
            solver = mamba_bin if os.path.isfile(mamba_bin) and os.access(mamba_bin, os.X_OK) else conda_bin
            conda_root = mf_root
            if not (os.path.isfile(solver) and os.access(solver, os.X_OK)):
                raise RuntimeError(f"Miniforge3 安装后未找到可执行程序：{solver}")

        if self._cancel_requested:
            return

        subdir = "osx-arm64" if platform.machine().lower() in ("arm64", "aarch64") else "osx-64"
        tuna_probe = f"https://mirrors.tuna.tsinghua.edu.cn/anaconda/cloud/bioconda/{subdir}/repodata.json"
        tuna_ok = _probe_http_reachable(tuna_probe)
        tuna_channels = [
            "--override-channels",
            "-c",
            "https://mirrors.tuna.tsinghua.edu.cn/anaconda/cloud/conda-forge",
            "-c",
            "https://mirrors.tuna.tsinghua.edu.cn/anaconda/cloud/bioconda",
        ]
        official_channels = ["--override-channels", "-c", "conda-forge", "-c", "bioconda"]

        env_dir = os.path.join(conda_root, "envs", env_name)
        subcmd = "install" if os.path.isdir(env_dir) else "create"
        pkgs = ["fastp", "bwa", "minimap2", "samtools", "bcftools", "htslib"]

        self._set_stage("tools", 65, f"正在安装 fastp / bwa / minimap2 / samtools / bcftools / htslib 至环境 {env_name}…")
        channel_args = tuna_channels if tuna_ok else official_channels
        self._log(f"[工具安装] 使用 {'清华 Bioconda 镜像' if tuna_ok else '官方 Bioconda 源'} 执行 {os.path.basename(solver)} {subcmd}…")
        rc_tools = self._run_stream([solver, subcmd, "-y", "-n", env_name, *channel_args, *pkgs], timeout_sec=1800)
        if rc_tools != 0 and tuna_ok and not self._cancel_requested:
            self._log("[源回退] 清华镜像安装未成功，正在自动切换官方 Bioconda 源重试…")
            rc_tools = self._run_stream([solver, subcmd, "-y", "-n", env_name, *official_channels, *pkgs], timeout_sec=1800)

        if self._cancel_requested:
            return
        if rc_tools == 124:
            raise RuntimeError("生信工具链安装超过 30 分钟，已停止等待。已下载缓存会保留，可点击重试继续。")
        if rc_tools != 0:
            detail = ""
            with self._lock:
                recent_logs = list(self._state.get("logs") or [])[-20:]
            for ln in reversed(recent_logs):
                low_ln = ln.lower()
                if "error" in low_ln or "failed" in low_ln or "could not" in low_ln:
                    detail = f"（详情：{ln.strip()[:160]}）"
                    break
            raise RuntimeError(f"macOS 生信工具链安装未完成（退出码 {rc_tools}）{detail}，请展开下方日志查看详情或点击重试。")

        self._set_stage("tools", 88, "核心工具链安装完成，正在尝试安装可选加速比对器 minibwa…")
        rc_mini = self._run_stream([solver, "install", "-y", "-n", env_name, *official_channels, "minibwa"], timeout_sec=300)
        if rc_mini != 0:
            self._log("[提示] 可选组件 minibwa 安装跳过（已具备 bwa 与 minimap2，不影响使用）。")

        if self._cancel_requested:
            return

        self._set_stage("verify", 95, "正在执行全工具链最终体检并解锁一键端到端运行…")
        final_env = detect_upstream_env(conda_env=env_name, force_refresh=True)
        if not (final_env.get("tools") or {}).get("fastp"):
            raise RuntimeError("尚未检测到 fastp。请检查所选环境或重试安装。")
        if not final_env.get("can_run_wsl"):
            raise RuntimeError("工具链已安装但最终校验未通过，请点击「重新检测」刷新查看。")

        self._finish_success(f"macOS 本机生信环境（{env_name}）已就绪，已检测到 fastp、bwa、minimap2、samtools、bcftools 和 tabix。")

    def _finish_success(self, msg: str) -> None:
        with self._lock:
            self._running = False
            self._state["state"] = "done"
            self._state["stage"] = "verify"
            self._state["stage_label"] = "配置完成"
            self._state["progress"] = 100
            self._state["message"] = msg
            self._state["error"] = None
            self._state["needs_reboot"] = False
            for s in self._active_stages():
                self._state["stage_states"][s["id"]] = "done"
            self._state["finished_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
        self._log(f"[完成] {msg}")
