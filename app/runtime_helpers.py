"""跨模块共享的跨平台 Bash 与 Windows 宿主机内存诊断工具（消除 worker 与 transgene_analyzer 循环导入）。"""

from __future__ import annotations

import os
import shutil


def _find_posix_bash() -> str:
    """查找 macOS / Linux 本机可用的 bash 可执行文件。"""
    found = shutil.which("bash")
    if found:
        return found
    for cand in ("/opt/homebrew/bin/bash", "/usr/local/bin/bash", "/bin/bash"):
        if os.path.isfile(cand) and os.access(cand, os.X_OK):
            return cand
    return "/bin/bash"


def _wsl_host_memory_hint() -> str:
    """检查 Windows 宿主机页面文件与剩余提交内存，返回诊断提示（正常时返回空串）。"""
    try:
        from app.wsl_memory_config import get_windows_commit_info_gb

        pf_gb, avail_gb = get_windows_commit_info_gb()
    except Exception:
        return ""
    if (pf_gb is not None and pf_gb < 1.0) or (avail_gb is not None and avail_gb < 4.0):
        pf_txt = f"{pf_gb:.1f} GB" if pf_gb is not None else "未知"
        av_txt = f"{avail_gb:.1f} GB" if avail_gb is not None else "未知"
        return (
            f"检测到 Windows 宿主机虚拟内存/页面文件偏低（pagefile={pf_txt}，剩余提交内存={av_txt}），"
            "WSL2 虚拟机易触发 Windows 资源耗尽强制终止（Event ID 2004）。"
            "建议在 Windows 高级系统设置中开启系统托管页面文件，或在 %USERPROFILE%\\.wslconfig 中将 memory=8GB 后执行 wsl --shutdown。"
        )
    return ""
