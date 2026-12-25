"""Windows 下 WSL2 内存上限自动检测与 .wslconfig 安全合并配置模块。"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
from typing import Any, Optional

from app.hardware_check import _get_memory_info_bytes

_SECTION_RE = re.compile(r"^\s*\[([^\]]+)\]\s*(?:[#;].*)?$")
_KV_RE = re.compile(r"^\s*([A-Za-z0-9_.-]+)\s*=\s*(.*?)\s*$")
_NO_RUNNING_HINTS = (
    "no running",
    "没有正在运行",
    "windows",
    "适用于",
    "the windows subsystem",
    "wsl",
)


def get_windows_commit_info_gb() -> tuple[Optional[float], Optional[float]]:
    """返回 (宿主机页面文件大小 GB, 当前剩余可提交虚拟内存 GB)；非 Windows 或失败返回 (None, None)。"""
    if sys.platform != "win32":
        return None, None
    try:
        import ctypes

        class _MEMSTAT(ctypes.Structure):
            _fields_ = [
                ("dwLength", ctypes.c_ulong),
                ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
            ]

        st = _MEMSTAT()
        st.dwLength = ctypes.sizeof(_MEMSTAT)
        if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st)):
            return None, None
        gib = float(1024 ** 3)
        pagefile_gb = max(0.0, (st.ullTotalPageFile - st.ullTotalPhys) / gib)
        avail_commit_gb = max(0.0, st.ullAvailPageFile / gib)
        return round(pagefile_gb, 2), round(avail_commit_gb, 2)
    except Exception:
        return None, None


def _parse_paging_files_entries(entries: Optional[list[str]]) -> dict[str, Any]:
    """解析 Windows 注册表 Memory Management\\PagingFiles (REG_MULTI_SZ) 条目。"""
    if entries is None:
        return {"known": False, "system_managed": None, "max_pagefile_gb": None, "entries": []}
    cleaned = [str(x).strip() for x in entries if str(x or "").strip()]
    if not cleaned:
        return {"known": True, "system_managed": False, "max_pagefile_gb": 0.0, "entries": []}
    has_system_managed = False
    total_max_mb = 0
    has_fixed = False
    for raw in cleaned:
        if raw.startswith("?:") or raw.startswith("?\\"):
            has_system_managed = True
            continue
        m = re.match(r"^(.*?)\s+(\d+)\s+(\d+)\s*$", raw)
        if not m:
            has_system_managed = True
            continue
        init_mb = int(m.group(2))
        max_mb = int(m.group(3))
        if init_mb == 0 and max_mb == 0:
            has_system_managed = True
        else:
            has_fixed = True
            total_max_mb += max(init_mb, max_mb)
    if has_system_managed:
        return {
            "known": True,
            "system_managed": True,
            "max_pagefile_gb": None,
            "entries": cleaned,
        }
    return {
        "known": True,
        "system_managed": False,
        "max_pagefile_gb": round(total_max_mb / 1024.0, 2) if has_fixed else 0.0,
        "entries": cleaned,
    }


def get_windows_pagefile_policy(platform_name: Optional[str] = None) -> dict[str, Any]:
    """通过 Windows 注册表（<1ms、无需管理员权限）读取页面文件托管模式与固定上限。"""
    plat = platform_name or sys.platform
    if plat != "win32":
        return {"known": False, "system_managed": None, "max_pagefile_gb": None, "entries": []}
    try:
        import winreg

        subkey = r"SYSTEM\CurrentControlSet\Control\Session Manager\Memory Management"
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, subkey) as key:
            val, _vtype = winreg.QueryValueEx(key, "PagingFiles")
        if isinstance(val, str):
            raw_list = [val]
        elif isinstance(val, (list, tuple)):
            raw_list = list(val)
        else:
            raw_list = []
        return _parse_paging_files_entries(raw_list)
    except Exception:
        return {"known": False, "system_managed": None, "max_pagefile_gb": None, "entries": []}


def recommend_wsl_memory_profile(
    total_ram_gb: float,
    pagefile_gb: Optional[float] = None,
    *,
    pagefile_system_managed: Optional[bool] = None,
    pagefile_max_gb: Optional[float] = None,
) -> dict[str, Any]:
    """根据宿主机物理总内存（及页面文件托管模式/余量）计算推荐的 WSL2 memory/swap 及回收策略。"""
    ram = max(1.0, float(total_ram_gb))
    if ram < 10.0:
        memory_gb, swap_gb = 4, 4
    elif ram < 15.0:
        memory_gb, swap_gb = 6, 6
    elif ram < 22.0:
        memory_gb, swap_gb = 10, 8
    elif ram < 30.0:
        memory_gb, swap_gb = 16, 8
    elif ram < 44.0:
        memory_gb, swap_gb = 24, 8
    elif ram < 60.0:
        memory_gb, swap_gb = 36, 12
    else:
        nominal = round(ram)
        memory_gb = min(int(nominal * 0.75), max(36, nominal - 16))
        swap_gb = 16
    auto_reclaim = "gradual"
    if pagefile_gb is not None:
        pf_val = float(pagefile_gb)
        # 仅当当前无生效页面文件（<1 GB），或确认为手动固定大小且上限偏低（<4 GB）时，才压低 WSL2 上限；
        # Windows 系统动态托管页面文件在空载时常见 1.5~3.5 GB，会按需自动扩容，不应误降 WSL2 内存。
        pf_disabled = pf_val < 1.0
        pf_fixed_small = (
            not pf_disabled
            and pf_val < 4.0
            and pagefile_system_managed is False
            and (pagefile_max_gb is None or float(pagefile_max_gb) < 4.0)
        )
        if pf_disabled or pf_fixed_small:
            memory_gb = min(int(memory_gb), max(4, int(ram * 0.28)))
            auto_reclaim = "dropcache"
    return {
        "memory_gb": int(memory_gb),
        "swap_gb": int(swap_gb),
        "auto_memory_reclaim": auto_reclaim,
    }


def _scan_ini_sections(lines: list[str]) -> dict[str, dict[str, Any]]:
    """扫描 INI 行，记录各 section 的起止范围与已有键集合（小写）。"""
    sections: dict[str, dict[str, Any]] = {}
    current_sec: Optional[str] = None

    for idx, line in enumerate(lines):
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or stripped.startswith(";"):
            continue
        sec_m = _SECTION_RE.match(line)
        if sec_m:
            sec_name = sec_m.group(1).strip().lower()
            current_sec = sec_name
            if sec_name not in sections:
                sections[sec_name] = {
                    "start": idx,
                    "end": idx + 1,
                    "keys": set(),
                }
            else:
                sections[sec_name]["end"] = idx + 1
            continue

        if current_sec is not None:
            sections[current_sec]["end"] = idx + 1
            kv_m = _KV_RE.match(line)
            if kv_m:
                sections[current_sec]["keys"].add(kv_m.group(1).strip().lower())

    return sections


def _insert_into_section(lines: list[str], section_name: str, new_entries: list[str]) -> list[str]:
    """在指定 section 末尾（跳过尾部空行）插入新键值；若无该 section 则追加。"""
    if not new_entries:
        return lines

    sections = _scan_ini_sections(lines)
    sec_key = section_name.lower()
    if sec_key not in sections:
        out = list(lines)
        while out and not out[-1].strip():
            out.pop()
        if out:
            out.append("")
        out.append(f"[{section_name}]")
        out.extend(new_entries)
        return out

    # 找到该 section 的结束行（下一个 section 开始前），并跳过尾部空行
    sec_start = sections[sec_key]["start"]
    next_sec_idx = len(lines)
    for i in range(sec_start + 1, len(lines)):
        if _SECTION_RE.match(lines[i]):
            next_sec_idx = i
            break

    insert_at = next_sec_idx
    while insert_at > sec_start + 1 and not lines[insert_at - 1].strip():
        insert_at -= 1

    return lines[:insert_at] + list(new_entries) + lines[insert_at:]


def merge_wslconfig_text(
    existing_text: str,
    memory_gb: int,
    swap_gb: int,
    auto_reclaim: str = "gradual",
) -> tuple[str, bool, str]:
    """无损合并 .wslconfig 内容，保留注释与用户原有配置，绝不覆盖已有 memory=。"""
    clean_text = (existing_text or "").lstrip("\ufeff")
    if not clean_text.strip():
        lines = [
            "# Auto-configured by SeqFree based on host RAM (edit freely; SeqFree will not overwrite custom memory=)",
            "[wsl2]",
            f"memory={int(memory_gb)}GB",
            f"swap={int(swap_gb)}GB",
        ]
        if auto_reclaim:
            lines.extend(["", "[experimental]", f"autoMemoryReclaim={auto_reclaim}"])
        return "\n".join(lines) + "\n", True, "created"

    lines = clean_text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    while lines and not lines[-1]:
        lines.pop()

    sections = _scan_ini_sections(lines)
    wsl2_keys = sections.get("wsl2", {}).get("keys", set())
    if "memory" in wsl2_keys:
        return existing_text, False, "already_configured"

    wsl2_entries = [f"memory={int(memory_gb)}GB"]
    if "swap" not in wsl2_keys:
        wsl2_entries.append(f"swap={int(swap_gb)}GB")
    lines = _insert_into_section(lines, "wsl2", wsl2_entries)

    if auto_reclaim:
        sections = _scan_ini_sections(lines)
        exp_keys = sections.get("experimental", {}).get("keys", set())
        if "automemoryreclaim" not in exp_keys:
            lines = _insert_into_section(lines, "experimental", [f"autoMemoryReclaim={auto_reclaim}"])

    return "\n".join(lines) + "\n", True, "updated"


def _decode_wsl_bytes(raw: bytes) -> str:
    """解码 wsl.exe 输出（兼容 UTF-16LE 与 UTF-8）。"""
    if not raw:
        return ""
    if raw.startswith(b"\xff\xfe") or raw.startswith(b"\xfe\xff") or b"\x00" in raw:
        try:
            return raw.decode("utf-16-le", errors="replace").lstrip("\ufeff")
        except Exception:
            pass
    return raw.decode("utf-8", errors="replace").lstrip("\ufeff")


def _parse_running_distros_output(raw: bytes, returncode: int) -> list[str]:
    """解析 `wsl --list --running --quiet` 输出，返回正在运行的发行版列表。"""
    if returncode != 0:
        return []
    text = _decode_wsl_bytes(raw)
    distros: list[str] = []
    for line in text.splitlines():
        clean = line.strip().replace("\x00", "").replace("\ufeff", "").strip()
        if not clean:
            continue
        low = clean.lower()
        if any(low.startswith(prefix) or prefix in low for prefix in _NO_RUNNING_HINTS if prefix in ("no running", "没有正在运行")):
            continue
        if any(low.startswith(prefix) for prefix in ("windows", "适用于", "the windows subsystem", "wsl")):
            continue
        distros.append(clean)
    return distros


def is_wsl_running(wsl_exe: Optional[str] = None, timeout_sec: float = 4.0) -> bool:
    """检测当前是否有正在运行的 WSL 实例（绝不自动关闭或重启 WSL）。"""
    exe = wsl_exe or shutil.which("wsl")
    if not exe:
        return False
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        proc = subprocess.run(
            [exe, "--list", "--running", "--quiet"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=timeout_sec,
            creationflags=creationflags,
        )
        return len(_parse_running_distros_output(proc.stdout or b"", proc.returncode)) > 0
    except Exception:
        return False


def shutdown_wsl_safely(wsl_exe: Optional[str] = None, timeout_sec: float = 12.0) -> bool:
    """Safely invoke `wsl --shutdown` on Windows without flashing a console window."""
    if os.name != "nt":
        return False
    exe = wsl_exe or shutil.which("wsl.exe") or shutil.which("wsl")
    if not exe:
        return False
    try:
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        p = subprocess.run(
            [exe, "--shutdown"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=timeout_sec,
            creationflags=creationflags,
        )
        return p.returncode == 0
    except Exception:
        return False


def ensure_wsl_memory_config(
    config_path: Optional[str] = None,
    total_ram_gb: Optional[float] = None,
    *,
    require_wsl_exe: bool = True,
    check_running: bool = True,
    auto_shutdown: bool = False,
    platform_name: Optional[str] = None,
) -> dict[str, Any]:
    """检测宿主机内存并在安全前提下自动初始化/合并 %USERPROFILE%\\.wslconfig。"""
    result: dict[str, Any] = {
        "action": "skipped",
        "changed": False,
        "restart_required": False,
        "config_path": config_path or os.path.join(os.path.expanduser("~"), ".wslconfig"),
        "profile": None,
        "message": "",
    }
    try:
        env_flag = (os.environ.get("PHENOBSA_AUTO_WSLCONFIG") or "").strip().lower()
        if env_flag in ("0", "false", "no", "off"):
            result["action"] = "skipped_disabled"
            result["message"] = "已通过环境变量 PHENOBSA_AUTO_WSLCONFIG 禁用自动配置。"
            return result

        plat = platform_name or sys.platform
        if plat != "win32":
            result["action"] = "skipped_non_windows"
            result["message"] = "非 Windows 平台，跳过 .wslconfig 配置。"
            return result

        wsl_exe = shutil.which("wsl")
        if require_wsl_exe and not wsl_exe:
            result["action"] = "skipped_no_wsl"
            result["message"] = "未检测到 wsl.exe，跳过 .wslconfig 配置。"
            return result

        if total_ram_gb is None:
            total_b, _ = _get_memory_info_bytes()
            if total_b <= 0:
                result["action"] = "skipped_no_ram_info"
                result["message"] = "无法读取宿主机物理内存，跳过 .wslconfig 配置。"
                return result
            ram_gb = total_b / (1024 ** 3)
            pf_st = get_windows_pagefile_status(platform_name=plat) if plat == "win32" else {}
            pf_gb = pf_st.get("pagefile_gb")
            pf_sys_managed = pf_st.get("system_managed")
            pf_max_gb = pf_st.get("max_pagefile_gb")
        else:
            ram_gb = float(total_ram_gb)
            pf_gb = None
            pf_sys_managed = None
            pf_max_gb = None

        profile = recommend_wsl_memory_profile(
            ram_gb,
            pagefile_gb=pf_gb,
            pagefile_system_managed=pf_sys_managed,
            pagefile_max_gb=pf_max_gb,
        )
        result["profile"] = profile

        target_path = result["config_path"]
        existing_text = ""
        existed = os.path.isfile(target_path)
        if existed:
            with open(target_path, "r", encoding="utf-8", errors="ignore") as fh:
                existing_text = fh.read()

        merged_text, changed, merge_status = merge_wslconfig_text(
            existing_text,
            memory_gb=profile["memory_gb"],
            swap_gb=profile["swap_gb"],
            auto_reclaim=profile["auto_memory_reclaim"],
        )
        swap_dir_res = ensure_wsl_swapfile_dir(target_path)
        result["swapfile_dir_created"] = bool(swap_dir_res.get("created"))
        if not changed:
            if swap_dir_res.get("created") and check_running and auto_shutdown and wsl_exe:
                try:
                    if is_wsl_running(wsl_exe=wsl_exe):
                        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
                        p = subprocess.run(
                            [wsl_exe, "--shutdown"],
                            stdin=subprocess.DEVNULL,
                            capture_output=True,
                            timeout=12,
                            creationflags=creationflags,
                        )
                        if p.returncode == 0:
                            result["restarted_wsl"] = True
                            result["message"] = f"已自动补建 WSL2 swap 目录 ({swap_dir_res.get('dir')}) 并重启 WSL2 使其生效。"
                            result["action"] = "repaired_swapdir"
                            return result
                except Exception:
                    pass
            result["action"] = "repaired_swapdir" if swap_dir_res.get("created") else "skipped_existing"
            result["message"] = (
                f"已自动补建 WSL2 swap 目录 ({swap_dir_res.get('dir')})；保留原有 memory= 设置。"
                if swap_dir_res.get("created")
                else "检测到 .wslconfig 已自定义 memory=，保留原有设置。"
            )
            return result

        parent_dir = os.path.dirname(os.path.abspath(target_path))
        os.makedirs(parent_dir, exist_ok=True)
        if existed:
            bak_path = f"{target_path}.phenobsa.bak"
            if not os.path.exists(bak_path):
                shutil.copy2(target_path, bak_path)

        fd, tmp_path = tempfile.mkstemp(prefix=".wslconfig.", suffix=".tmp", dir=parent_dir)
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(merged_text)
            os.replace(tmp_path, target_path)
        finally:
            if os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass

        wsl_running = is_wsl_running(wsl_exe=wsl_exe) if check_running else False
        result["changed"] = True
        result["action"] = merge_status
        result["restarted_wsl"] = False
        if wsl_running and auto_shutdown and wsl_exe:
            try:
                creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
                p = subprocess.run(
                    [wsl_exe, "--shutdown"],
                    stdin=subprocess.DEVNULL,
                    capture_output=True,
                    timeout=12,
                    creationflags=creationflags,
                )
                if p.returncode == 0:
                    result["restarted_wsl"] = True
                    result["restart_required"] = False
                    result["message"] = (
                        f"已按本机内存自动写入 WSL2 配置（memory={profile['memory_gb']}GB, swap={profile['swap_gb']}GB），"
                        "并已自动重启 WSL2 使其立即生效。"
                    )
                    return result
            except Exception:
                pass
        result["restart_required"] = bool(wsl_running)
        if wsl_running:
            result["message"] = (
                f"已按本机内存自动写入 WSL2 配置（memory={profile['memory_gb']}GB, swap={profile['swap_gb']}GB）；"
                "检测到 WSL2 当前正在运行，请手动执行 wsl --shutdown 重启后生效。"
            )
        else:
            result["message"] = (
                f"已按本机内存自动写入 WSL2 配置（memory={profile['memory_gb']}GB, swap={profile['swap_gb']}GB），"
                "下次开始分析时将自动生效，无需手动操作。"
            )
        return result
    except Exception as exc:
        result["action"] = "error"
        result["changed"] = False
        result["message"] = f"自动配置 .wslconfig 时出现异常：{exc}"
        return result


def ensure_wslconfig_disable_gui_apps(
    config_path: Optional[str] = None,
    *,
    force: bool = False,
    platform_name: Optional[str] = None,
) -> dict[str, Any]:
    """在 %USERPROFILE%\\.wslconfig 的 [wsl2] 节安全写入 guiApplications=false，阻止 WSLg 后台弹框。

    仅在用户明确启用或确证 rdclientax.dll 损坏（force=True）时覆盖已有 guiApplications=true。
    """
    result: dict[str, Any] = {
        "action": "skipped",
        "changed": False,
        "config_path": config_path or os.path.join(os.path.expanduser("~"), ".wslconfig"),
        "message": "",
    }
    try:
        plat = platform_name or sys.platform
        if plat != "win32":
            result["action"] = "skipped_non_windows"
            result["message"] = "非 Windows 平台，跳过 guiApplications 配置。"
            return result

        target_path = result["config_path"]
        existed = os.path.isfile(target_path)
        existing_text = ""
        if existed:
            with open(target_path, "r", encoding="utf-8", errors="ignore") as fh:
                existing_text = fh.read()

        clean_text = (existing_text or "").lstrip("\ufeff")
        if not clean_text.strip():
            new_text = (
                "# Auto-configured by SeqFree to prevent broken WSLg RemoteApp popups\n"
                "[wsl2]\n"
                "guiApplications=false\n"
            )
            action = "created"
        else:
            lines = clean_text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
            while lines and not lines[-1]:
                lines.pop()
            sections = _scan_ini_sections(lines)
            wsl2_sec = sections.get("wsl2")
            found_idx: Optional[int] = None
            found_val = ""
            if wsl2_sec is not None:
                start = wsl2_sec["start"]
                next_sec_idx = len(lines)
                for i in range(start + 1, len(lines)):
                    if _SECTION_RE.match(lines[i]):
                        next_sec_idx = i
                        break
                for i in range(start + 1, next_sec_idx):
                    kv_m = _KV_RE.match(lines[i])
                    if kv_m and kv_m.group(1).strip().lower() == "guiapplications":
                        found_idx = i
                        found_val = kv_m.group(2).strip().lower()
                        break

            if found_idx is not None:
                if found_val == "false":
                    result["action"] = "already_disabled"
                    result["message"] = "检测到 .wslconfig 已设置 guiApplications=false。"
                    return result
                if not force:
                    result["action"] = "skipped_existing"
                    result["message"] = "检测到 .wslconfig 已自定义 guiApplications，保留原有设置。"
                    return result
                lines[found_idx] = "guiApplications=false"
                new_text = "\n".join(lines) + "\n"
                action = "updated"
            else:
                lines = _insert_into_section(lines, "wsl2", ["guiApplications=false"])
                new_text = "\n".join(lines) + "\n"
                action = "updated"

        parent_dir = os.path.dirname(os.path.abspath(target_path))
        os.makedirs(parent_dir, exist_ok=True)
        if existed:
            bak_path = f"{target_path}.phenobsa.bak"
            if not os.path.exists(bak_path):
                shutil.copy2(target_path, bak_path)

        fd, tmp_path = tempfile.mkstemp(prefix=".wslconfig.", suffix=".tmp", dir=parent_dir)
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(new_text)
            os.replace(tmp_path, target_path)
        finally:
            if os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass

        result["changed"] = True
        result["action"] = action
        result["message"] = "已自动在 .wslconfig 中写入 guiApplications=false（禁用 WSLg 图形界面以彻底避免 rdclientax.dll 弹窗）。"
        return result
    except Exception as exc:
        result["action"] = "error"
        result["changed"] = False
        result["message"] = f"写入 guiApplications=false 时出现异常：{exc}"
        return result


def ensure_wsl_swapfile_dir(config_path: Optional[str] = None) -> dict[str, Any]:
    """确保 .wslconfig 中指定的 swapFile= 父目录存在（盘符必须已挂载），避免 WSL2 启动报路径缺失。"""
    target_path = config_path or os.path.join(os.path.expanduser("~"), ".wslconfig")
    res: dict[str, Any] = {"checked": True, "created": False, "dir": None}
    if not os.path.isfile(target_path):
        return res
    try:
        with open(target_path, "r", encoding="utf-8", errors="ignore") as fh:
            lines = fh.read().lstrip("\ufeff").splitlines()
    except OSError:
        return res
    in_wsl2 = False
    swap_file = ""
    for raw in lines:
        s = raw.strip()
        if not s or s.startswith("#") or s.startswith(";"):
            continue
        if s.startswith("[") and s.endswith("]"):
            in_wsl2 = s[1:-1].strip().lower() == "wsl2"
            continue
        if in_wsl2 and "=" in s:
            k, v = s.split("=", 1)
            if k.strip().lower() == "swapfile":
                swap_file = v.strip().strip('"').strip("'")
                break
    if not swap_file:
        return res
    # Unescape double backslashes commonly used in .wslconfig
    norm_path = re.sub(r"\\{2,}", lambda _m: "\\", swap_file)
    m = re.match(r"^([A-Za-z]:)[\\/](.*)$", norm_path)
    if not m:
        return res
    drive_root = m.group(1) + "\\"
    if not os.path.isdir(drive_root):
        return res
    parent_dir = os.path.dirname(norm_path)
    if not parent_dir or parent_dir.rstrip("\\") == m.group(1):
        return res
    res["dir"] = parent_dir
    if not os.path.isdir(parent_dir):
        try:
            os.makedirs(parent_dir, exist_ok=True)
            res["created"] = True
        except OSError:
            pass
    return res


def _choose_pagefile_drive() -> str:
    """优先选择剩余空间 >= 16 GB 且最充裕的非 C 盘作为 Windows 页面文件盘；否则回退 C:。"""
    if sys.platform != "win32":
        return "C:"
    best_drive = "C:"
    best_free = -1.0
    for code in range(ord("D"), ord("Z") + 1):
        drv = f"{chr(code)}:"
        root = drv + "\\"
        if not os.path.isdir(root):
            continue
        try:
            free_gb = shutil.disk_usage(root).free / (1024 ** 3)
        except OSError:
            continue
        if free_gb >= 16.0 and free_gb > best_free:
            best_drive = drv
            best_free = free_gb
    return best_drive


def get_windows_pagefile_status(platform_name: Optional[str] = None) -> dict[str, Any]:
    """检测 Windows 当前生效的虚拟内存页面文件状态与系统托管策略。"""
    plat = platform_name or sys.platform
    if plat != "win32":
        return {
            "is_windows": False,
            "pagefile_gb": None,
            "avail_commit_gb": None,
            "total_ram_gb": None,
            "system_managed": None,
            "max_pagefile_gb": None,
            "fixed_too_small": False,
            "needs_enable": False,
            "recommended_drive": None,
        }
    pf_gb, avail_gb = get_windows_commit_info_gb()
    total_b, _ = _get_memory_info_bytes()
    ram_gb = round(total_b / (1024 ** 3), 1) if total_b > 0 else None
    policy = get_windows_pagefile_policy(platform_name=plat)
    system_managed = policy.get("system_managed")
    max_pf_gb = policy.get("max_pagefile_gb")
    disabled_or_unapplied = pf_gb is not None and pf_gb < 1.0
    fixed_too_small = (
        not disabled_or_unapplied
        and pf_gb is not None
        and pf_gb < 4.0
        and system_managed is False
        and (max_pf_gb is None or max_pf_gb < 4.0)
    )
    needs_enable = bool(disabled_or_unapplied or fixed_too_small)
    return {
        "is_windows": True,
        "pagefile_gb": pf_gb,
        "avail_commit_gb": avail_gb,
        "total_ram_gb": ram_gb,
        "system_managed": system_managed,
        "max_pagefile_gb": max_pf_gb,
        "fixed_too_small": bool(fixed_too_small),
        "needs_enable": needs_enable,
        "recommended_drive": _choose_pagefile_drive(),
    }


def build_enable_windows_pagefile_ps1(preferred_drive: Optional[str] = None) -> str:
    """生成用于开启 Windows 系统托管虚拟内存页面文件的 PowerShell 代码段（需管理员权限）。"""
    pref = (preferred_drive or "").strip().rstrip("\\").upper()
    if pref and not re.match(r"^[A-Z]:$", pref):
        pref = ""
    return (
        "# 检测并自动开启 Windows 系统托管虚拟内存页面文件（未开启 <1 GB 或手动固定上限 <4 GB 时切换为系统托管）\n"
        "try {\n"
        "    $pfMb = 0\n"
        "    $pfUsed = Get-CimInstance Win32_PageFileUsage -ErrorAction SilentlyContinue\n"
        "    if ($pfUsed) {\n"
        "        $pfMb = ($pfUsed | Measure-Object -Property AllocatedBaseSize -Sum).Sum\n"
        "    }\n"
        "    $needEnablePf = ([double]$pfMb -lt 1024)\n"
        "    if (-not $needEnablePf -and [double]$pfMb -lt 4096) {\n"
        "        $csCheck = Get-CimInstance Win32_ComputerSystem -ErrorAction SilentlyContinue\n"
        "        if ($csCheck -and -not $csCheck.AutomaticManagedPagefile) {\n"
        "            $pfSettings = @(Get-CimInstance Win32_PageFileSetting -ErrorAction SilentlyContinue)\n"
        "            $hasSysManaged = ($pfSettings | Where-Object { $_.InitialSize -eq 0 -and $_.MaximumSize -eq 0 }).Count -gt 0\n"
        "            $maxSumMb = ($pfSettings | Measure-Object -Property MaximumSize -Sum).Sum\n"
        "            if (-not $hasSysManaged -and [double]$maxSumMb -lt 4096) {\n"
        "                $needEnablePf = $true\n"
        "            }\n"
        "        }\n"
        "    }\n"
        "    if ($needEnablePf) {\n"
        f"        $targetDrive = '{pref}'\n"
        "        $needPick = $true\n"
        "        if ($targetDrive -and (Test-Path ($targetDrive + '\\'))) {\n"
        "            try {\n"
        "                $di = Get-PSDrive -Name $targetDrive.Substring(0,1) -ErrorAction Stop\n"
        "                if (($di.Free / 1GB) -ge 16) { $needPick = $false }\n"
        "            } catch {}\n"
        "        }\n"
        "        if ($needPick) {\n"
        "            $cand = Get-PSDrive -PSProvider FileSystem | Where-Object { $_.Name -ne 'C' -and ($_.Free / 1GB) -ge 16 } | Sort-Object Free -Descending | Select-Object -First 1\n"
        "            if ($cand) { $targetDrive = $cand.Name + ':' } else { $targetDrive = 'C:' }\n"
        "        }\n"
        "        $cs = Get-CimInstance Win32_ComputerSystem\n"
        "        if ($targetDrive -ne 'C:') {\n"
        "            try {\n"
        "                Set-CimInstance -InputObject $cs -Property @{ AutomaticManagedPagefile = $false } | Out-Null\n"
        "                $pfPath = $targetDrive + '\\pagefile.sys'\n"
        "                $existing = Get-CimInstance Win32_PageFileSetting -Filter (\"Name='\" + $pfPath.Replace('\\','\\\\') + \"'\") -ErrorAction SilentlyContinue\n"
        "                if ($existing) {\n"
        "                    Set-CimInstance -InputObject $existing -Property @{ InitialSize = 0; MaximumSize = 0 } | Out-Null\n"
        "                } else {\n"
        "                    New-CimInstance -ClassName Win32_PageFileSetting -Property @{ Name = $pfPath; InitialSize = 0; MaximumSize = 0 } | Out-Null\n"
        "                }\n"
        "                Write-Host ('已开启 Windows 系统托管页面文件：' + $pfPath + '（重启电脑后生效）。') -ForegroundColor Green\n"
        "            } catch {\n"
        "                Set-CimInstance -InputObject $cs -Property @{ AutomaticManagedPagefile = $true } | Out-Null\n"
        "                Write-Host '已开启 Windows 自动管理页面文件（重启电脑后生效）。' -ForegroundColor Green\n"
        "            }\n"
        "        } else {\n"
        "            Set-CimInstance -InputObject $cs -Property @{ AutomaticManagedPagefile = $true } | Out-Null\n"
        "            Write-Host '已开启 Windows 自动管理页面文件（重启电脑后生效）。' -ForegroundColor Green\n"
        "        }\n"
        "    } else {\n"
        "        Write-Host ('检测到 Windows 页面文件已启用（约 ' + [math]::Round($pfMb/1024,1) + ' GB），无需更改。') -ForegroundColor DarkGray\n"
        "    }\n"
        "} catch {\n"
        "    Write-Host ('[提示] 自动配置 Windows 页面文件未完成：' + $_.Exception.Message) -ForegroundColor Yellow\n"
        "}\n"
    )


def enable_windows_pagefile_elevated(
    preferred_drive: Optional[str] = None,
    runs_dir: Optional[str] = None,
) -> dict[str, Any]:
    """通过单次 Windows UAC 管理员授权开启系统托管虚拟内存页面文件（重启后生效）。"""
    if sys.platform != "win32":
        raise RuntimeError("仅 Windows 系统支持配置虚拟内存页面文件。")
    drv = (preferred_drive or _choose_pagefile_drive()).strip().upper()
    if not re.match(r"^[A-Z]:$", drv):
        drv = "C:"
    out_dir = runs_dir or tempfile.gettempdir()
    os.makedirs(out_dir, exist_ok=True)
    ps1_path = os.path.join(out_dir, "_enable_pagefile_once.ps1")
    script = (
        "$ErrorActionPreference = 'Stop'\n"
        "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8\n"
        + build_enable_windows_pagefile_ps1(preferred_drive=drv)
    )
    with open(ps1_path, "w", encoding="utf-8-sig") as fh:
        fh.write(script)
    ps1_esc = ps1_path.replace("'", "''")
    uac_cmd = (
        f"$p = Start-Process powershell.exe -Verb RunAs -Wait -PassThru "
        f"-ArgumentList '-NoProfile','-ExecutionPolicy','Bypass','-File','{ps1_esc}'; "
        f"exit $p.ExitCode"
    )
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    proc = subprocess.run(
        ["powershell", "-NoProfile", "-Command", uac_cmd],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=120,
        creationflags=creationflags,
    )
    if proc.returncode != 0:
        raise RuntimeError("未获得 Windows 管理员授权或配置失败，请重试并在弹窗中点击「是」。")
    return {
        "ok": True,
        "needs_reboot": True,
        "drive": drv,
        "message": f"已开启 Windows 系统托管虚拟内存页面文件（优先 {drv} 盘），重启电脑后生效。",
    }


def reboot_windows_safely(delay_seconds: int = 10) -> dict[str, Any]:
    """经用户明确确认后计划正常重启 Windows（不强制杀死未保存文档）。"""
    if sys.platform != "win32":
        raise RuntimeError("仅 Windows 系统支持此重启操作。")
    delay = max(5, min(60, int(delay_seconds)))
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    proc = subprocess.run(
        ["shutdown", "/r", "/t", str(delay), "/c", "SeqFree: 应用 WSL2 内存与 Windows 页面文件配置"],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=15,
        creationflags=creationflags,
    )
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or b"").decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"无法计划重启电脑：{err or proc.returncode}")
    return {
        "ok": True,
        "delay_seconds": delay,
        "message": f"系统将在 {delay} 秒后重启以生效虚拟内存与 WSL2 配置（可在命令行运行 shutdown /a 取消）。",
    }


def run_windows_memory_health_check(
    *,
    auto_repair_wslconfig: bool = True,
    auto_shutdown_if_repaired: bool = True,
    platform_name: Optional[str] = None,
) -> dict[str, Any]:
    """按需执行 Windows 三项内存与环境体检（.wslconfig / swapFile 目录 / 页面文件），非 Windows 直接跳过。"""
    plat = platform_name or sys.platform
    if plat != "win32":
        return {
            "is_windows": False,
            "needs_modal": False,
            "repaired_wslconfig": False,
            "restarted_wsl": False,
            "wslconfig": None,
            "pagefile": get_windows_pagefile_status(platform_name=plat),
            "summary": "",
        }
    if auto_repair_wslconfig:
        wsl_mem = ensure_wsl_memory_config(
            require_wsl_exe=False,
            auto_shutdown=auto_shutdown_if_repaired,
            platform_name=plat,
        )
    else:
        wsl_mem = {
            "action": "skipped",
            "changed": False,
            "restart_required": False,
            "swapfile_dir_created": False,
            "restarted_wsl": False,
            "message": "",
        }
    pf = get_windows_pagefile_status(platform_name=plat)
    repaired = bool(wsl_mem.get("changed") or wsl_mem.get("swapfile_dir_created"))
    needs_modal = bool(pf.get("needs_enable") or wsl_mem.get("restart_required"))
    parts: list[str] = []
    if repaired:
        parts.append(wsl_mem.get("message") or "已自动修复 .wslconfig 内存/swap 配置。")
    if pf.get("needs_enable"):
        pf_val = pf.get("pagefile_gb")
        pf_txt = f"{pf_val:.1f} GB" if isinstance(pf_val, (int, float)) else "0.0 GB"
        if pf.get("fixed_too_small") and isinstance(pf.get("max_pagefile_gb"), (int, float)):
            parts.append(
                f"检测到 Windows 虚拟内存页面文件被手动固定偏小（当前 {pf_txt}，上限 {float(pf['max_pagefile_gb']):.1f} GB），建议切换为系统托管页面文件并重启生效。"
            )
        else:
            parts.append(f"检测到 Windows 虚拟内存页面文件偏低（{pf_txt}），建议开启系统托管页面文件并重启生效。")
    elif wsl_mem.get("restart_required"):
        parts.append("WSL2 内存配置已更新，需重启 WSL2 或电脑后生效。")
    summary = " ".join(parts) if parts else "生信环境、WSL2 内存配置与 Windows 页面文件均已就绪。"
    return {
        "is_windows": True,
        "needs_modal": needs_modal,
        "repaired_wslconfig": repaired,
        "restarted_wsl": bool(wsl_mem.get("restarted_wsl")),
        "wslconfig": wsl_mem,
        "pagefile": pf,
        "summary": summary,
    }


def _parse_wsl_size_gb(raw: Optional[str]) -> Optional[float]:
    """解析 .wslconfig 中的内存/交换大小（支持 GB/G、MB/M、KB/K 或纯字节整数），返回 GB。"""
    s = (raw or "").strip().strip('"').strip("'")
    if not s:
        return None
    m = re.fullmatch(r"([0-9]+(?:\.[0-9]+)?)\s*([a-zA-Z]*)", s)
    if not m:
        return None
    val = float(m.group(1))
    unit = (m.group(2) or "").lower()
    if unit in ("gb", "g", "gib"):
        return round(val, 2)
    if unit in ("mb", "m", "mib"):
        return round(val / 1024.0, 2)
    if unit in ("kb", "k", "kib"):
        return round(val / (1024.0 * 1024.0), 3)
    if unit in ("tb", "t", "tib"):
        return round(val * 1024.0, 2)
    if unit in ("", "b"):
        # .wslconfig 无单位时按字节处理（例如 21474836480 = 20 GB）
        return round(val / (1024.0 ** 3), 2)
    return None


def get_wsl_memory_status(
    config_path: Optional[str] = None,
    total_ram_gb: Optional[float] = None,
    pagefile_status: Optional[dict[str, Any]] = None,
    *,
    platform_name: Optional[str] = None,
) -> dict[str, Any]:
    r"""读取当前 %USERPROFILE%\.wslconfig 的内存/swap 设置并结合宿主机内存与页面文件评估风险。"""
    plat = platform_name or sys.platform
    cfg_path = config_path or os.path.join(os.path.expanduser("~"), ".wslconfig")
    if plat != "win32":
        return {
            "is_windows": False,
            "configured": False,
            "configured_memory_gb": None,
            "configured_swap_gb": None,
            "swapfile_path": None,
            "swapfile_dir_exists": True,
            "recommended_memory_gb": None,
            "recommended_swap_gb": None,
            "risk_level": "ok",
            "risk_code": "non_windows",
            "risk_message": "",
            "risk_message_en": "",
            "config_path": cfg_path,
        }

    ram_gb = float(total_ram_gb or 0.0)
    if ram_gb <= 0:
        total_b, _ = _get_memory_info_bytes()
        ram_gb = round(total_b / (1024 ** 3), 2) if total_b > 0 else 16.0

    pf = pagefile_status if isinstance(pagefile_status, dict) else get_windows_pagefile_status(platform_name=plat)
    pf_gb = pf.get("pagefile_gb")
    pf_sys_managed = pf.get("system_managed")
    pf_max_gb = pf.get("max_pagefile_gb")
    pf_needs = bool(pf.get("needs_enable"))
    rec = recommend_wsl_memory_profile(
        ram_gb,
        pagefile_gb=pf_gb,
        pagefile_system_managed=pf_sys_managed,
        pagefile_max_gb=pf_max_gb,
    )
    rec_mem = int(rec["memory_gb"])
    rec_swap = int(rec["swap_gb"])
    rec_with_pf = recommend_wsl_memory_profile(ram_gb, pagefile_gb=8.0, pagefile_system_managed=True)

    mem_raw: Optional[str] = None
    swap_raw: Optional[str] = None
    swapfile_raw: Optional[str] = None
    if os.path.isfile(cfg_path):
        try:
            with open(cfg_path, "r", encoding="utf-8-sig", errors="replace") as fh:
                lines = fh.read().splitlines()
            in_wsl2 = False
            for line in lines:
                st = line.strip()
                if not st or st.startswith("#") or st.startswith(";"):
                    continue
                if st.startswith("[") and st.endswith("]"):
                    in_wsl2 = st[1:-1].strip().lower() == "wsl2"
                    continue
                if in_wsl2 and "=" in st:
                    k, v = st.split("=", 1)
                    kl = k.strip().lower()
                    if kl == "memory":
                        mem_raw = v.strip()
                    elif kl == "swap":
                        swap_raw = v.strip()
                    elif kl == "swapfile":
                        swapfile_raw = v.strip()
        except Exception:
            pass

    cfg_mem_gb = _parse_wsl_size_gb(mem_raw)
    cfg_swap_gb = _parse_wsl_size_gb(swap_raw)
    swapfile_clean = None
    swapdir_ok = True
    if swapfile_raw:
        swapfile_clean = re.sub(r"\\{2,}", lambda _m: "\\", swapfile_raw.strip().strip('"').strip("'"))
        parent = os.path.dirname(swapfile_clean)
        if parent:
            swapdir_ok = os.path.isdir(parent)

    risk_level = "ok"
    risk_code = "ok"
    risk_msg = ""
    risk_msg_en = ""

    if not swapdir_ok:
        risk_level = "warn"
        risk_code = "swapdir_missing"
        risk_msg = f"检测到 .wslconfig 中 swapFile 目录不存在（{os.path.dirname(swapfile_clean or '')}），WSL2 交换空间可能无法挂载。"
        risk_msg_en = f"swapFile parent folder in .wslconfig does not exist ({os.path.dirname(swapfile_clean or '')}); WSL2 swap may fail to mount."
    elif cfg_mem_gb is None:
        risk_level = "warn"
        risk_code = "unconfigured"
        risk_msg = f"尚未在 .wslconfig 指定 WSL2 内存上限（Windows 默认约 50% 物理内存）；推荐配置 memory={rec_mem}GB / swap={rec_swap}GB。"
        risk_msg_en = f".wslconfig memory= is not set (Windows defaults to ~50% RAM); recommended memory={rec_mem}GB / swap={rec_swap}GB."
    elif pf_needs and cfg_mem_gb > rec_mem + 1.0:
        risk_level = "danger"
        risk_code = "too_high_no_pagefile"
        pf_issue_zh = (
            f"但 Windows 页面文件被手动固定偏小（当前 {float(pf_gb or 0):.1f} GB，上限 {float(pf_max_gb):.1f} GB）"
            if pf.get("fixed_too_small") and pf_max_gb is not None
            else f"但 Windows 页面文件仅 {float(pf_gb or 0):.1f} GB"
        )
        pf_issue_en = (
            f"while Windows pagefile is manually capped too low ({float(pf_gb or 0):.1f} GB, max {float(pf_max_gb):.1f} GB)"
            if pf.get("fixed_too_small") and pf_max_gb is not None
            else f"while Windows pagefile is only {float(pf_gb or 0):.1f} GB"
        )
        risk_msg = (
            f"当前 WSL2 内存上限为 {cfg_mem_gb:g} GB，{pf_issue_zh}，"
            f"宿主机提交内存余量紧张，大任务易触发系统强制终止（Event ID 2004）。"
            f"建议开启 Windows 系统托管页面文件并重启（开启后可安心使用 {int(rec_with_pf['memory_gb'])} GB），或先下调 WSL2 内存至 {rec_mem} GB。"
        )
        risk_msg_en = (
            f"WSL2 memory cap is {cfg_mem_gb:g} GB {pf_issue_en}, risking OS OOM kills (Event ID 2004). "
            f"Enable system-managed Windows pagefile & restart (supports {int(rec_with_pf['memory_gb'])} GB safely), or lower WSL2 memory to {rec_mem} GB."
        )
    elif cfg_mem_gb > ram_gb * 0.80:
        risk_level = "warn"
        risk_code = "too_high"
        risk_msg = f"当前 WSL2 内存上限 {cfg_mem_gb:g} GB 超过宿主机物理内存的 80%（总计 {ram_gb:.1f} GB），建议调整为 {rec_mem} GB 避免拖慢 Windows。"
        risk_msg_en = f"WSL2 memory cap ({cfg_mem_gb:g} GB) exceeds 80% of host RAM ({ram_gb:.1f} GB); recommended {rec_mem} GB."
    elif cfg_mem_gb < 6.0 and ram_gb >= 12.0 and rec_mem > cfg_mem_gb:
        risk_level = "warn"
        risk_code = "too_low"
        risk_msg = f"当前 WSL2 内存上限仅 {cfg_mem_gb:g} GB（宿主机 {ram_gb:.1f} GB），大基因组比对与排序速度会明显受限，建议提升至 {rec_mem} GB。"
        risk_msg_en = f"WSL2 memory cap is only {cfg_mem_gb:g} GB on a {ram_gb:.1f} GB host; recommended {rec_mem} GB for faster alignments."

    return {
        "is_windows": True,
        "configured": cfg_mem_gb is not None,
        "configured_memory_gb": cfg_mem_gb,
        "configured_swap_gb": cfg_swap_gb,
        "swapfile_path": swapfile_clean,
        "swapfile_dir_exists": swapdir_ok,
        "recommended_memory_gb": rec_mem,
        "recommended_swap_gb": rec_swap,
        "recommended_memory_with_pagefile_gb": int(rec_with_pf["memory_gb"]),
        "risk_level": risk_level,
        "risk_code": risk_code,
        "risk_message": risk_msg,
        "risk_message_en": risk_msg_en,
        "config_path": cfg_path,
    }


def apply_recommended_wsl_memory_config(
    config_path: Optional[str] = None,
    total_ram_gb: Optional[float] = None,
    *,
    auto_shutdown: bool = True,
    platform_name: Optional[str] = None,
) -> dict[str, Any]:
    """按当前宿主机内存与页面文件状况，显式写入推荐的 WSL2 memory/swap 配置并备份旧配置。"""
    plat = platform_name or sys.platform
    cfg_path = config_path or os.path.join(os.path.expanduser("~"), ".wslconfig")
    if plat != "win32":
        return {"ok": False, "changed": False, "message": "非 Windows 平台，无需修改 .wslconfig。"}

    ram_gb = float(total_ram_gb or 0.0)
    if ram_gb <= 0:
        total_b, _ = _get_memory_info_bytes()
        ram_gb = round(total_b / (1024 ** 3), 2) if total_b > 0 else 16.0

    pf = get_windows_pagefile_status(platform_name=plat)
    profile = recommend_wsl_memory_profile(
        ram_gb,
        pagefile_gb=pf.get("pagefile_gb"),
        pagefile_system_managed=pf.get("system_managed"),
        pagefile_max_gb=pf.get("max_pagefile_gb"),
    )
    rec_mem = int(profile["memory_gb"])
    rec_swap = int(profile["swap_gb"])
    rec_reclaim = str(profile.get("auto_memory_reclaim") or "gradual")

    if not os.path.isfile(cfg_path):
        res = ensure_wsl_memory_config(
            config_path=cfg_path,
            total_ram_gb=ram_gb,
            require_wsl_exe=False,
            check_running=True,
            auto_shutdown=auto_shutdown,
            platform_name=plat,
        )
        res["ok"] = True
        return res

    with open(cfg_path, "r", encoding="utf-8-sig", errors="replace") as fh:
        orig_text = fh.read()
    ensure_wsl_swapfile_dir(cfg_path)

    lines = orig_text.splitlines()
    out_lines: list[str] = []
    in_wsl2 = False
    in_exp = False
    saw_wsl2 = False
    set_mem = False
    set_swap = False
    for line in lines:
        st = line.strip()
        if st.startswith("[") and st.endswith("]"):
            if in_wsl2:
                if not set_mem:
                    out_lines.append(f"memory={rec_mem}GB")
                    set_mem = True
                if not set_swap:
                    out_lines.append(f"swap={rec_swap}GB")
                    set_swap = True
            sec_low = st[1:-1].strip().lower()
            in_wsl2 = sec_low == "wsl2"
            in_exp = sec_low == "experimental"
            if in_wsl2:
                saw_wsl2 = True
            out_lines.append(line)
            continue
        if in_wsl2 and "=" in st and not st.startswith("#") and not st.startswith(";"):
            k = st.split("=", 1)[0].strip().lower()
            if k == "memory":
                out_lines.append(f"memory={rec_mem}GB")
                set_mem = True
                continue
            if k == "swap":
                out_lines.append(f"swap={rec_swap}GB")
                set_swap = True
                continue
        if in_exp and "=" in st and not st.startswith("#") and not st.startswith(";"):
            k = st.split("=", 1)[0].strip().lower()
            if k == "automemoryreclaim":
                out_lines.append(f"autoMemoryReclaim={rec_reclaim}")
                continue
        out_lines.append(line)

    if in_wsl2:
        if not set_mem:
            out_lines.append(f"memory={rec_mem}GB")
        if not set_swap:
            out_lines.append(f"swap={rec_swap}GB")
    elif not saw_wsl2:
        out_lines.extend(["", "[wsl2]", f"memory={rec_mem}GB", f"swap={rec_swap}GB"])

    new_text = "\n".join(out_lines).rstrip() + "\n"
    bak_path = f"{cfg_path}.phenobsa.bak"
    try:
        with open(bak_path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(orig_text)
    except OSError:
        pass
    tmp_path = f"{cfg_path}.tmp.{os.getpid()}"
    with open(tmp_path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(new_text)
    os.replace(tmp_path, cfg_path)

    restarted = False
    if auto_shutdown and is_wsl_running():
        restarted = shutdown_wsl_safely()

    msg = (
        f"已将 WSL2 配置更新为 memory={rec_mem}GB、swap={rec_swap}GB"
        + ("，并已自动重启 WSL2 立即生效。" if restarted else "（当前 WSL2 未运行，下次开始分析时将自动按新配置启动，无需手动操作）。")
    )
    return {
        "ok": True,
        "changed": True,
        "restarted_wsl": restarted,
        "profile": profile,
        "config_path": cfg_path,
        "message": msg,
    }
