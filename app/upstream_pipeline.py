"""Raw Data (FASTQ -> VCF) 上游处理引擎：FASTQ 原生体检、WSL2/Docker 检测、标准生信脚本生成与端到端调度。"""

from __future__ import annotations

import copy
from datetime import datetime
import gzip
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import threading
import tempfile
import time
from typing import Any, Optional

# WSL2 环境探测线程安全缓存：就绪态长缓存，未就绪/失败态短缓存（15s）防前端并发刷新风暴
_UPSTREAM_ENV_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}
_UPSTREAM_ENV_LOCK = threading.Lock()
_UPSTREAM_ENV_PROBE_LOCK = threading.Lock()
_UPSTREAM_ENV_READY_TTL_SEC = 600.0
_UPSTREAM_ENV_NEGATIVE_TTL_SEC = 15.0


def invalidate_upstream_env_cache(conda_env: Optional[str] = None) -> None:
    """清除已缓存的 WSL2 上游环境探测结果。"""
    with _UPSTREAM_ENV_LOCK:
        if conda_env:
            _UPSTREAM_ENV_CACHE.pop(conda_env, None)
        else:
            _UPSTREAM_ENV_CACHE.clear()

# 常见 Illumina / MGI 接头核心片段（用于快速抽检 Raw Data 接头残留）
_ADAPTER_MOTIFS = (
    "AGATCGGAAGAGC",      # Illumina TruSeq / Universal
    "CTGTCTCTTATACAC",    # Nextera Transposase
    "AAGTCGGAGGCCAAGC",   # BGI / MGI DNBSEQ
)


def _get_fixed_windows_drives(include_removable: bool = False) -> list[tuple[str, int]]:
    """枚举本机 Windows 固定硬盘（可选含大容量外置盘）分区及剩余字节数 [(drive_root, free_bytes), ...]。"""
    drives: list[tuple[str, int]] = []
    if sys.platform != "win32":
        return drives
    try:
        import ctypes
        bitmask = ctypes.windll.kernel32.GetLogicalDrives()
        for idx in range(26):
            if not (bitmask & (1 << idx)):
                continue
            letter = chr(ord("A") + idx)
            root = f"{letter}:\\"
            # DRIVE_REMOVABLE = 2, DRIVE_FIXED = 3
            dtype = ctypes.windll.kernel32.GetDriveTypeW(root)
            if dtype != 3 and not (include_removable and dtype == 2):
                continue
            try:
                usage = shutil.disk_usage(root)
                if dtype == 2 and usage.total < 8 * (1024 ** 3):
                    continue
                drives.append((root, int(usage.free)))
            except OSError:
                continue
    except Exception:
        pass
    return drives


_DRIVE_IO_CACHE: dict[str, dict[str, Any]] = {}
_WINDOWS_BUS_NAMES = {
    0: "Unknown",
    1: "SCSI",
    2: "ATAPI",
    3: "ATA",
    4: "1394",
    5: "SSA",
    6: "Fibre",
    7: "USB",
    8: "RAID",
    9: "iSCSI",
    10: "SAS",
    11: "SATA",
    12: "SD",
    13: "MMC",
    17: "NVMe",
}


def probe_windows_drive_io(drive_or_path: Optional[str]) -> dict[str, Any]:
    """探测 Windows 盘符的总线与固态/机械属性，识别 USB 外置盘与机械硬盘。"""
    empty = {
        "drive": "",
        "bus_type": "Unknown",
        "is_usb": False,
        "is_hdd": False,
        "is_ssd": False,
        "is_slow_io": False,
        "storage_tag": "",
        "storage_tag_en": "",
    }
    if sys.platform != "win32" or not drive_or_path:
        return empty
    clean = str(drive_or_path).strip().strip('"').strip("'")
    m = re.match(r"^([A-Za-z]):(?:[\\/]|$)", clean)
    if not m:
        drv_part = os.path.splitdrive(clean)[0]
        m = re.match(r"^([A-Za-z]):$", drv_part)
    if not m:
        return empty
    letter = m.group(1).upper()
    drv = f"{letter}:"
    cached = _DRIVE_IO_CACHE.get(drv)
    if cached is not None:
        return dict(cached)

    bus_id = -1
    seek_penalty: Optional[bool] = None
    dtype = 0
    try:
        import ctypes
        import struct
        from ctypes import wintypes

        kernel32 = ctypes.windll.kernel32
        dtype = int(kernel32.GetDriveTypeW(f"{letter}:\\"))
        h = kernel32.CreateFileW(
            f"\\\\.\\{letter}:",
            0,
            1 | 2,  # FILE_SHARE_READ | FILE_SHARE_WRITE
            None,
            3,      # OPEN_EXISTING
            0,
            None,
        )
        invalid_handle = ctypes.c_void_p(-1).value
        if h not in (0, None, invalid_handle):
            try:
                q_dev = struct.pack("<II4B", 0, 0, 0, 0, 0, 0)
                buf_dev = ctypes.create_string_buffer(1024)
                br = wintypes.DWORD(0)
                if kernel32.DeviceIoControl(h, 0x2D1400, q_dev, len(q_dev), buf_dev, len(buf_dev), ctypes.byref(br), None) and br.value >= 32:
                    bus_id = struct.unpack_from("<I", buf_dev.raw, 28)[0]

                q_seek = struct.pack("<II4B", 7, 0, 0, 0, 0, 0)
                buf_seek = ctypes.create_string_buffer(64)
                br2 = wintypes.DWORD(0)
                if kernel32.DeviceIoControl(h, 0x2D1400, q_seek, len(q_seek), buf_seek, len(buf_seek), ctypes.byref(br2), None) and br2.value >= 9:
                    seek_penalty = bool(buf_seek.raw[8])
            finally:
                kernel32.CloseHandle(h)
    except Exception:
        pass

    bus_type = _WINDOWS_BUS_NAMES.get(bus_id, "Unknown")
    is_usb = (bus_id in (7, 12, 13)) or (dtype == 2)
    is_network = dtype == 4
    is_hdd = (seek_penalty is True) and not is_usb
    is_ssd = (bus_id == 17 or seek_penalty is False) and not is_usb and not is_network
    is_slow_io = bool(is_usb or is_hdd or is_network)

    if bus_id == 17 and is_ssd:
        tag_zh, tag_en = "NVMe 固态", "NVMe SSD"
    elif is_ssd:
        tag_zh, tag_en = "固态盘", "SSD"
    elif is_usb:
        tag_zh, tag_en = "USB 外置盘", "USB External"
    elif is_hdd:
        tag_zh, tag_en = "机械盘", "HDD"
    elif is_network:
        tag_zh, tag_en = "网络盘", "Network"
    else:
        tag_zh, tag_en = "", ""

    info = {
        "drive": drv,
        "bus_type": bus_type,
        "is_usb": is_usb,
        "is_hdd": is_hdd,
        "is_ssd": is_ssd,
        "is_slow_io": is_slow_io,
        "storage_tag": tag_zh,
        "storage_tag_en": tag_en,
    }
    _DRIVE_IO_CACHE[drv] = info
    return dict(info)


def resolve_safe_parallel_samples(
    requested_parallel: bool,
    sample1_paths: list[str],
    sample2_paths: list[str],
    work_dir: str = "",
    target_env: str = "wsl",
    force_parallel: bool = False,
) -> tuple[bool, Optional[str]]:
    """
    当存在双样本并发比对时，检测真实存在的 FASTQ 输入或工作盘是否位于 USB 外置盘/机械盘；
    若命中低速存储，自动切换为「单样本满核顺序比对」，避免并发争抢磁盘 I/O 导致 CPU 闲置与数倍降速。
    """
    if not requested_parallel or force_parallel or target_env != "wsl" or sys.platform != "win32":
        return bool(requested_parallel), None

    s1_real = [p for p in (sample1_paths or []) if p and os.path.isfile(p)]
    s2_real = [p for p in (sample2_paths or []) if p and os.path.isfile(p)]
    if not s1_real or not s2_real:
        return True, None

    check_paths: list[str] = [*s1_real, *s2_real]
    if work_dir:
        w_drv = os.path.splitdrive(os.path.abspath(work_dir))[0]
        if w_drv and os.path.isdir(w_drv + "\\"):
            check_paths.append(work_dir)

    slow_drives: list[str] = []
    seen_drv: set[str] = set()
    for p in check_paths:
        info = probe_windows_drive_io(p)
        drv = info.get("drive") or ""
        if drv and info.get("is_slow_io") and drv not in seen_drv:
            seen_drv.add(drv)
            tag = info.get("storage_tag") or info.get("bus_type") or "低速盘"
            slow_drives.append(f"{drv}（{tag}）")

    if slow_drives:
        drv_desc = "、".join(slow_drives)
        return False, (
            f"[磁盘 I/O 加速保护] 检测到输入或工作目录位于低速/外置存储（{drv_desc}），"
            "已自动切换为「单样本满核顺序比对」（避免多路并发争抢磁盘 I/O 导致 CPU 闲置与数倍降速），"
            "并按单样本释放原生 /tmp 高速排序空间。"
        )
    return True, None


def normalize_drive_letter(raw: Optional[str]) -> Optional[str]:
    """规范化用户指定的 Windows 盘符（如 'f', 'F:', 'F:\\' -> 'F:'）；'auto' 或空值返回 None。"""
    s = (raw or "").strip().strip('"').strip("'")
    if not s or s.lower() == "auto":
        return None
    m = re.match(r"^([A-Za-z]):?[\\/]?$", s)
    if m:
        return f"{m.group(1).upper()}:"
    return None


def list_available_work_drives(default_work_dir: str = "") -> dict[str, Any]:
    """列出本机所有可用于存放上游大文件（BAM / 排序缓存）的可用硬盘分区，并标明自动默认盘符。"""
    drives_info: list[dict[str, Any]] = []
    def_drv = os.path.splitdrive(os.path.abspath(default_work_dir))[0].upper() if default_work_dir else ""
    if sys.platform != "win32":
        try:
            u = shutil.disk_usage(default_work_dir or "/")
            drives_info.append({
                "drive": "/",
                "root": "/",
                "total_gb": round(u.total / (1024 ** 3), 1),
                "free_gb": round(u.free / (1024 ** 3), 1),
                "used_pct": round(((u.total - u.free) / u.total * 100.0), 1) if u.total else 0.0,
                "is_system": True,
                "is_removable": False,
                "is_app_drive": True,
                "recommended": True,
            })
        except OSError:
            pass
        return {
            "drives": drives_info,
            "auto_default_drive": "/",
            "auto_default_free_gb": drives_info[0]["free_gb"] if drives_info else 0.0,
            "app_drive": "/",
        }

    try:
        import ctypes
        bitmask = ctypes.windll.kernel32.GetLogicalDrives()
        for idx in range(26):
            if not (bitmask & (1 << idx)):
                continue
            letter = chr(ord("A") + idx)
            drv = f"{letter}:"
            root = f"{letter}:\\"
            dtype = ctypes.windll.kernel32.GetDriveTypeW(root)
            if dtype not in (2, 3):
                continue
            try:
                u = shutil.disk_usage(root)
                # 忽略极小的 U 盘 (< 8 GB)
                if dtype == 2 and u.total < 8 * (1024 ** 3):
                    continue
            except OSError:
                continue
            total_gb = round(u.total / (1024 ** 3), 1)
            free_gb = round(u.free / (1024 ** 3), 1)
            used_pct = round(((u.total - u.free) / u.total * 100.0), 1) if u.total else 0.0
            io_info = probe_windows_drive_io(drv)
            drives_info.append({
                "drive": drv,
                "root": root,
                "total_gb": total_gb,
                "free_gb": free_gb,
                "used_pct": used_pct,
                "is_system": drv == "C:",
                "is_removable": dtype == 2,
                "is_app_drive": drv == def_drv,
                "bus_type": io_info["bus_type"],
                "is_ssd": io_info["is_ssd"],
                "is_external": io_info["is_usb"],
                "is_slow_io": io_info["is_slow_io"],
                "storage_tag": io_info["storage_tag"],
                "storage_tag_en": io_info["storage_tag_en"],
                "recommended": False,
            })
    except Exception:
        pass

    # 决定“自动选择”时的默认盘符：优先高速固态盘且剩余 >= 80 GB 的非系统盘，再回退最大剩余空间的非系统盘
    fast_ssd = [
        d for d in drives_info
        if not d["is_system"] and not d["is_slow_io"] and d["is_ssd"] and d["free_gb"] >= 80.0
    ]
    if fast_ssd:
        best = max(fast_ssd, key=lambda d: d["free_gb"])
    else:
        non_sys = [d for d in drives_info if not d["is_system"] and not d["is_removable"] and not d["is_slow_io"]]
        if not non_sys:
            non_sys = [d for d in drives_info if not d["is_system"] and not d["is_removable"]]
        if not non_sys:
            non_sys = [d for d in drives_info if not d["is_system"]]
        best = max(non_sys, key=lambda d: d["free_gb"]) if non_sys else (max(drives_info, key=lambda d: d["free_gb"]) if drives_info else None)
    if best:
        best["recommended"] = True

    # 排序：推荐盘最前 → 其他非 C 盘按剩余空间降序 → C 盘最后
    drives_info.sort(key=lambda d: (0 if d["recommended"] else (2 if d["is_system"] else 1), -d["free_gb"]))
    return {
        "drives": drives_info,
        "auto_default_drive": best["drive"] if best else (def_drv or "C:"),
        "auto_default_free_gb": best["free_gb"] if best else 0.0,
        "app_drive": def_drv or "C:",
    }


def detect_wsl_host_drive_free_gb(distro: Optional[str] = None) -> tuple[str, float]:
    """查询 WSL2 虚拟磁盘 (ext4.vhdx) 所在 Windows 真实分区的剩余空间（GB），防止原生 /tmp 撑爆宿主机盘。"""
    if sys.platform != "win32":
        try:
            u = shutil.disk_usage("/tmp")
            return "/", round(u.free / (1024 ** 3), 1)
        except OSError:
            return "/", 0.0
    drv = "C:"
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Lxss") as root:
            n_sub = winreg.QueryInfoKey(root)[0]
            for i in range(n_sub):
                sub_name = winreg.EnumKey(root, i)
                with winreg.OpenKey(root, sub_name) as sk:
                    try:
                        dname, _ = winreg.QueryValueEx(sk, "DistributionName")
                        bpath, _ = winreg.QueryValueEx(sk, "BasePath")
                    except OSError:
                        continue
                    if not distro or str(dname).lower() == str(distro).lower():
                        clean_p = str(bpath).replace("\\\\?\\", "")
                        d = os.path.splitdrive(clean_p)[0].upper()
                        if d:
                            drv = d
                            break
    except Exception:
        pass
    try:
        free_gb = shutil.disk_usage(drv + "\\").free / (1024 ** 3)
        return drv, round(free_gb, 1)
    except OSError:
        return drv, 0.0


def can_use_wsl_fast_tmp(
    sample1_paths: list[str],
    sample2_paths: list[str],
    distro: Optional[str] = None,
    parallel_samples: bool = True,
) -> tuple[bool, str]:
    """判断 WSL2 宿主机分区是否有充足余量在 Linux 原生 ext4 (/tmp) 中暂存排序临时块。"""
    def _est_sort_spill_gb(paths: list[str]) -> float:
        tot_gb = 0.0
        for p in paths:
            if p and os.path.isfile(p):
                try:
                    sz_gb = os.path.getsize(p) / (1024 ** 3)
                    low = p.lower()
                    # 未压缩 FASTQ 的实际比对/排序临时块约 0.55x；压缩 .fq.gz 约对应 1.5x 压缩体积
                    tot_gb += sz_gb * (1.5 if low.endswith((".gz", ".bgz")) else 0.55)
                except OSError:
                    pass
        return tot_gb

    s1_gb = _est_sort_spill_gb(sample1_paths)
    s2_gb = _est_sort_spill_gb(sample2_paths)
    two_new = s1_gb > 0 and s2_gb > 0
    if parallel_samples and two_new:
        peak_gb = (s1_gb + s2_gb) * 1.2
        mode_desc = "双样本并发安全余量"
    else:
        peak_gb = max(s1_gb, s2_gb) * 1.2
        mode_desc = "单样本峰值安全余量"

    need_gb = max(20.0, peak_gb + 15.0)
    drv, free_gb = detect_wsl_host_drive_free_gb(distro=distro)
    if free_gb >= need_gb:
        if sys.platform != "win32":
            msg = (
                f"[多核极速加速] 检测到本机 /tmp 分区剩余 {free_gb:.1f} GB（{mode_desc} {need_gb:.0f} GB），"
                "将启用原生高速排序。"
            )
        else:
            msg = (
                f"[多核极速加速] 检测到 WSL2 宿主机 {drv} 盘剩余 {free_gb:.1f} GB（{mode_desc} {need_gb:.0f} GB），"
                "将复核 Linux /tmp 可用空间后启用原生高速排序。"
            )
        return True, msg
    if sys.platform != "win32":
        msg = (
            f"[空间保护] 本机 /tmp 分区剩余 {free_gb:.1f} GB（低于{mode_desc} {need_gb:.0f} GB），"
            "排序临时块保留在数据工作盘以策安全。"
        )
    else:
        msg = (
            f"[空间保护] WSL2 宿主机 {drv} 盘剩余 {free_gb:.1f} GB（低于{mode_desc} {need_gb:.0f} GB），"
            "排序临时块保留在数据工作盘以策安全。"
        )
    return False, msg


def choose_upstream_work_dir(
    default_work_dir: str,
    job_id: str,
    hint_paths: Optional[list[str]] = None,
    preferred_drive: Optional[str] = None,
) -> tuple[str, Optional[str]]:
    """
    智能选择上游大文件比对/排序工作目录（支持用户手动指定盘符，默认严防撑爆 C 盘）：
    - 若用户显式指定了有效盘符（如 'D:' / 'F:'），则优先使用 `<Drive>:\\MutMapStudio_Work\\<job_id>` 并报告剩余空间；
    - 否则（留空或 'auto'）：估算所需临时空间 max(60 GB, 输入 FASTQ 总体积 × 2.5)，
      自动切到剩余空间充足的非 C 盘（优先选择输入 FASTQ 所在大空间数据盘），规避中文路径与 C 盘爆盘风险。
    返回 (chosen_work_dir, notice_or_none)。
    """
    if sys.platform != "win32":
        return default_work_dir, None

    total_input_bytes = 0
    hint_drives: list[str] = []
    for hp in hint_paths or []:
        if hp and os.path.isfile(hp):
            try:
                total_input_bytes += os.path.getsize(hp)
            except OSError:
                pass
            drv = os.path.splitdrive(os.path.abspath(hp))[0].upper()
            if drv and drv not in hint_drives:
                hint_drives.append(drv)

    # 45 GB 双样本未压缩 FASTQ 排序与 BAM 约需 60~110 GB 临时峰值空间；小示例保持 >= 20 GB 门槛
    min_need_gb = 60.0 if total_input_bytes >= 500 * 1024 * 1024 else 20.0
    required_bytes = max(int(min_need_gb * (1024 ** 3)), int(total_input_bytes * 2.5))
    safe_jid = re.sub(r"[^A-Za-z0-9._\-\u4e00-\u9fa5]+", "_", job_id or "run").strip("._-") or "run"

    # 0. 若用户手动指定了可用盘符（非 auto），优先尊重用户指定
    req_drv = normalize_drive_letter(preferred_drive)
    if req_drv:
        req_root = req_drv + "\\"
        if os.path.isdir(req_root):
            try:
                req_free = int(shutil.disk_usage(req_root).free)
            except OSError:
                req_free = 0
            chosen = os.path.join(req_root, "MutMapStudio_Work", safe_jid)
            req_free_gb = req_free / (1024 ** 3)
            need_gb = required_bytes / (1024 ** 3)
            if req_free < required_bytes:
                notice = (
                    f"[工作盘指定 · 空间提醒] 已按您指定将上游大文件工作目录设为 {chosen}（{req_drv} 剩余 {req_free_gb:.1f} GB，"
                    f"低于推荐安全余量 {need_gb:.0f} GB，请留意磁盘剩余空间）；完成后将自动回传标准 VCF！"
                )
            else:
                notice = (
                    f"[工作盘指定] 已按您指定将上游大文件工作目录设为 {chosen}（{req_drv} 剩余 {req_free_gb:.1f} GB），"
                    "完成后将自动把标准 VCF 回传到任务目录！"
                )
            return chosen, notice

    def_abs = os.path.abspath(default_work_dir)
    def_drv = os.path.splitdrive(def_abs)[0].upper()
    try:
        def_free = int(shutil.disk_usage(def_drv + "\\" if def_drv else def_abs).free)
    except OSError:
        def_free = 0

    # 若默认目录不在 C 盘且为高速盘且空间足够，或者 C 盘跑小示例且空间足够，可直接原地跑
    def_slow = probe_windows_drive_io(def_drv)["is_slow_io"] if def_drv else False
    if def_drv != "C:" and not def_slow and def_free >= required_bytes:
        return default_work_dir, None
    if def_drv == "C:" and total_input_bytes < 500 * 1024 * 1024 and def_free >= required_bytes:
        return default_work_dir, None

    # 候选磁盘：所有非 C 固定分区（加上输入文件所在盘，即使其是移动硬盘/大容量盘）
    candidates: dict[str, int] = {}
    for root, free_b in _get_fixed_windows_drives():
        d = root[:2].upper()
        if d != "C:":
            candidates[d] = free_b
    for d in hint_drives:
        if d != "C:" and d not in candidates:
            try:
                candidates[d] = int(shutil.disk_usage(d + "\\").free)
            except OSError:
                pass

    if not candidates:
        return default_work_dir, None

    # 优先选高速非 C 盘（如 NVMe/SATA SSD）且空间 >= required_bytes，避免把 BAM 和排序写到慢速 USB/机械盘
    io_map = {d: probe_windows_drive_io(d) for d in candidates}
    best_drv = None
    for d in hint_drives:
        if d in candidates and not io_map[d]["is_slow_io"] and candidates[d] >= required_bytes:
            best_drv = d
            break
    if not best_drv:
        fast_enough = [d for d, free_b in candidates.items() if not io_map[d]["is_slow_io"] and free_b >= required_bytes]
        if fast_enough:
            best_drv = max(fast_enough, key=lambda d: (1 if io_map[d]["is_ssd"] else 0, candidates[d]))
    if not best_drv:
        for d in hint_drives:
            if d in candidates and candidates[d] >= required_bytes:
                best_drv = d
                break
    if not best_drv:
        best_drv = max(candidates.items(), key=lambda kv: kv[1])[0]

    best_free = candidates[best_drv]
    switching_to_faster = def_slow and not io_map[best_drv]["is_slow_io"] and best_free >= required_bytes
    if best_free <= def_free and not switching_to_faster:
        return default_work_dir, None

    chosen = os.path.join(best_drv + "\\", "MutMapStudio_Work", safe_jid)
    notice = (
        f"[空间保护] 当前 {def_drv or '默认盘'} 仅剩 {def_free / (1024**3):.1f} GB"
        f"（输入数据总计 {total_input_bytes / (1024**3):.1f} GB，排序与 BAM 需要充裕临时空间），"
        f"已自动将上游大文件工作目录切换至 {chosen}（所在盘剩余 {best_free / (1024**3):.1f} GB），"
        f"完成后将自动把标准 VCF 回传到任务目录！"
    )
    return chosen, notice


def win_to_wsl_path(win_path: str) -> str:
    """将 Windows 绝对路径转换为 WSL2 /mnt/<drive>/... 路径；若已是 POSIX 路径则原样返回。"""
    p = (win_path or "").strip().strip('"').strip("'")
    if not p:
        return ""
    if p.startswith("/"):
        return p
    if p.startswith("\\\\") or p.startswith("//"):
        raise ValueError(f"暂不支持网络 UNC 路径直接传入 WSL2，请将文件拷贝到本地硬盘（如 D:\\）：{p}")
    m = re.match(r"^([A-Za-z]):[\\/](.*)$", p)
    if m:
        drive = m.group(1).lower()
        rest = m.group(2).replace("\\", "/")
        return f"/mnt/{drive}/{rest}"
    return p.replace("\\", "/")


def map_path_for_target(path: str, target_env: str = "wsl", remote_prefix: str = "") -> str:
    """按目标执行环境映射文件路径（本机 WSL2 映射 /mnt/x/...，远程 Linux 服务器使用文件名或前缀）。"""
    p = (path or "").strip().strip('"').strip("'")
    if not p:
        return ""
    if target_env == "wsl":
        return win_to_wsl_path(p)
    if target_env == "local_posix":
        return p if p.startswith("/") else os.path.abspath(p)
    # 远程 Linux 服务器：如果用户填了远程目录前缀则拼接文件名，否则保留原路径/相对路径
    prefix = (remote_prefix or "").strip().rstrip("/")
    filename = p.replace("\\", "/").rsplit("/", 1)[-1]
    if prefix:
        return f"{prefix}/{filename}"
    if re.match(r"^[A-Za-z]:[\\/]", p):
        return f"./data/{filename}"
    return p.replace("\\", "/")


def _decode_wsl_output(raw: bytes) -> str:
    """wsl.exe 在 Windows 下经常输出 UTF-16LE（带空字节），需安全自动解码。"""
    if not raw:
        return ""
    if b"\x00" in raw:
        try:
            return raw.decode("utf-16-le", errors="replace").lstrip("\ufeff")
        except Exception:
            pass
    return raw.decode("utf-8", errors="replace")


_EXCLUDED_WSL_DISTRO_PREFIXES = (
    "docker-desktop",
    "rancher-desktop",
    "podman-machine",
    "k3d-",
    "minikube",
)


def is_usable_wsl_distro(name: str) -> bool:
    """判断 WSL 发行版名称是否为用户可用 Linux 系统（排除 docker-desktop 等容器内部发行版）。"""
    clean = (name or "").strip().replace("\x00", "").replace("\ufeff", "").strip()
    if not clean:
        return False
    low = clean.lower()
    if any(low.startswith(p) for p in ("windows", "适用于", "the windows subsystem", "wsl")):
        return False
    if any(low.startswith(p) for p in _EXCLUDED_WSL_DISTRO_PREFIXES):
        return False
    return True


def filter_usable_wsl_distros(names: list[str]) -> list[str]:
    """过滤非用户态容器 WSL 发行版并优先排序 Ubuntu / Debian。"""
    usable: list[str] = []
    seen: set[str] = set()
    for raw in names or []:
        clean = (raw or "").strip().replace("\x00", "").replace("\ufeff", "").strip()
        if not is_usable_wsl_distro(clean):
            continue
        low = clean.lower()
        if low in seen:
            continue
        seen.add(low)
        usable.append(clean)

    def _prio(n: str) -> tuple[int, str]:
        l = n.lower()
        if l == "ubuntu":
            return (0, l)
        if l.startswith("ubuntu"):
            return (1, l)
        if l.startswith("debian"):
            return (2, l)
        return (3, l)

    usable.sort(key=_prio)
    return usable


def _probe_wsl_distros(
    wsl_exe: str,
    creationflags: int,
    max_attempts: int = 3,
    timeout_sec: int = 20,
) -> list[str]:
    """枚举本机已安装的用户态 WSL2 发行版（自动过滤 docker-desktop 等容器发行版，并容忍冷启动抖动）。"""
    skip_prefixes = ("windows", "适用于", "the windows subsystem", "wsl")
    for attempt in range(1, max(1, max_attempts) + 1):
        try:
            proc = subprocess.run(
                [wsl_exe, "-l", "-q"],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                timeout=timeout_sec,
                creationflags=creationflags,
            )
            txt = _decode_wsl_output(proc.stdout)
            if proc.returncode == 0 and "wsl.exe" not in txt.lower():
                raw_found: list[str] = []
                for line in txt.splitlines():
                    name = line.strip().replace("\x00", "").replace("\ufeff", "").strip()
                    if not name:
                        continue
                    low = name.lower()
                    if any(low.startswith(p) for p in skip_prefixes):
                        continue
                    raw_found.append(name)
                usable = filter_usable_wsl_distros(raw_found)
                if usable:
                    return usable
                if raw_found:
                    return []
        except subprocess.TimeoutExpired:
            pass
        except Exception:
            pass
        if attempt < max_attempts:
            time.sleep(1.5)
    return []


def _probe_wsl_tools(
    wsl_exe: str,
    distro: str,
    probe_script: bytes,
    creationflags: int,
    max_attempts: int = 3,
    timeout_sec: int = 45,
) -> tuple[dict[str, bool], int]:
    """在指定 WSL2 发行版内探测生信工具链；若首次撞上虚拟机休眠冷启动，自动唤醒并重试。"""
    base_keys = ("fastp", "minibwa", "bwa-mem2", "bwa", "samtools", "bcftools", "tabix", "mutmap")
    attempts_used = 0
    for attempt in range(1, max(1, max_attempts) + 1):
        attempts_used = attempt
        tools_status = {k: False for k in base_keys}
        try:
            p2 = subprocess.run(
                [wsl_exe, "-d", distro, "--", "bash", "-s"],
                input=probe_script,
                capture_output=True,
                timeout=timeout_sec,
                creationflags=creationflags,
            )
            out_txt = _decode_wsl_output(p2.stdout)
            parsed_any = False
            for line in out_txt.splitlines():
                s = line.strip()
                if s.startswith("OK:"):
                    parsed_any = True
                    tname = s[3:].strip()
                    if tname in tools_status:
                        tools_status[tname] = True
                elif s.startswith("NO:"):
                    parsed_any = True
            has_aligner = tools_status["minibwa"] or tools_status["bwa-mem2"] or tools_status["bwa"]
            if has_aligner and tools_status["samtools"] and tools_status["bcftools"] and tools_status["tabix"]:
                return tools_status, attempts_used
            # 若脚本已正常跑完并明确返回 OK:/NO:，且仅缺部分工具（非冷启动中断），直接返回无需重复等待
            if p2.returncode == 0 and parsed_any:
                return tools_status, attempts_used
        except subprocess.TimeoutExpired:
            pass
        except Exception:
            pass

        if attempt < max_attempts:
            # 轻量化唤醒 WSL2 虚拟机后再重试，避免首次冷启动失败导致前端误报
            try:
                subprocess.run(
                    [wsl_exe, "-d", distro, "--", "true"],
                    stdin=subprocess.DEVNULL,
                    capture_output=True,
                    timeout=20,
                    creationflags=creationflags,
                )
            except Exception:
                pass
            time.sleep(1.5)

    return {k: False for k in base_keys}, attempts_used


def _build_posix_tool_search_path(conda_env: str = "mutmap") -> str:
    """构建 macOS / Linux 本机生信工具探测与执行时的 PATH（覆盖 Conda/Miniforge 与 Homebrew）。"""
    env_name = (conda_env or "mutmap").strip() or "mutmap"
    home = os.path.expanduser("~")
    candidates = [
        os.path.join(home, "miniforge3", "envs", env_name, "bin"),
        os.path.join(home, "miniconda3", "envs", env_name, "bin"),
        os.path.join(home, "mambaforge", "envs", env_name, "bin"),
        os.path.join(home, "anaconda3", "envs", env_name, "bin"),
        f"/opt/homebrew/Caskroom/miniforge/base/envs/{env_name}/bin",
        os.path.join(home, "miniforge3", "bin"),
        os.path.join(home, "miniconda3", "bin"),
        "/opt/homebrew/bin",
        "/usr/local/bin",
    ]
    seen: set[str] = set()
    ordered: list[str] = []
    for d in candidates:
        if d and d not in seen and os.path.isdir(d):
            seen.add(d)
            ordered.append(d)
    for d in (os.environ.get("PATH") or "").split(os.pathsep):
        if d and d not in seen:
            seen.add(d)
            ordered.append(d)
    return os.pathsep.join(ordered)


def _probe_posix_local_tools(conda_env: str = "mutmap") -> tuple[dict[str, bool], bool]:
    """在 macOS / Linux 本机直接探测上游生信工具链与 minimap2。"""
    base_keys = ("fastp", "minibwa", "bwa-mem2", "bwa", "samtools", "bcftools", "tabix", "mutmap")
    search_path = _build_posix_tool_search_path(conda_env)
    tools_status = {k: bool(shutil.which(k, path=search_path)) for k in base_keys}
    has_minimap2 = bool(shutil.which("minimap2", path=search_path))
    return tools_status, has_minimap2


def detect_upstream_env(
    conda_env: str = "mutmap",
    force_refresh: bool = False,
    max_attempts: int = 3,
) -> dict[str, Any]:
    """检测本机 Windows 的 WSL2 发行版（或 macOS/Linux 本机生信工具链）与 Docker 就绪状态。"""
    now = time.monotonic()
    if not force_refresh:
        with _UPSTREAM_ENV_LOCK:
            cached = _UPSTREAM_ENV_CACHE.get(conda_env)
            if cached:
                age = now - cached[0]
                is_ready = bool(cached[1].get("can_run_wsl"))
                ttl = _UPSTREAM_ENV_READY_TTL_SEC if is_ready else _UPSTREAM_ENV_NEGATIVE_TTL_SEC
                if age < ttl:
                    res_copy = copy.deepcopy(cached[1])
                    res_copy["cached"] = True
                    return res_copy

    # 若已有未过期缓存，立即无锁返回；若正在探测且已有旧缓存，也优先返回旧缓存避免界面卡死
    with _UPSTREAM_ENV_LOCK:
        cached = _UPSTREAM_ENV_CACHE.get(conda_env)
        if not force_refresh and cached:
            age = time.monotonic() - cached[0]
            is_ready = bool(cached[1].get("can_run_wsl"))
            ttl = _UPSTREAM_ENV_READY_TTL_SEC if is_ready else _UPSTREAM_ENV_NEGATIVE_TTL_SEC
            if age < ttl:
                res_copy = copy.deepcopy(cached[1])
                res_copy["cached"] = True
                return res_copy

    if not _UPSTREAM_ENV_PROBE_LOCK.acquire(blocking=False):
        if cached:
            res_copy = copy.deepcopy(cached[1])
            res_copy["cached"] = True
            res_copy["probing"] = True
            return res_copy
        _UPSTREAM_ENV_PROBE_LOCK.acquire()
    try:
        with _UPSTREAM_ENV_LOCK:
            cached = _UPSTREAM_ENV_CACHE.get(conda_env)
            if not force_refresh and cached:
                age = time.monotonic() - cached[0]
                is_ready = bool(cached[1].get("can_run_wsl"))
                ttl = _UPSTREAM_ENV_READY_TTL_SEC if is_ready else _UPSTREAM_ENV_NEGATIVE_TTL_SEC
                if age < ttl:
                    res_copy = copy.deepcopy(cached[1])
                    res_copy["cached"] = True
                    return res_copy

        wsl_exe = shutil.which("wsl")
        docker_exe = shutil.which("docker")
        distros: list[str] = []
        wsl_ready = False
        tools_status: dict[str, bool] = {
            "fastp": False,
            "minibwa": False,
            "bwa-mem2": False,
            "bwa": False,
            "samtools": False,
            "bcftools": False,
            "tabix": False,
            "mutmap": False,
        }
        default_distro: Optional[str] = None
        probe_attempts = 0
        has_minimap2 = False

        if sys.platform != "win32":
            tools_status, has_minimap2 = _probe_posix_local_tools(conda_env)
            has_aligner = tools_status["minibwa"] or tools_status["bwa-mem2"] or tools_status["bwa"]
            can_run_local = has_aligner and tools_status["samtools"] and tools_status["bcftools"] and tools_status["tabix"]
            default_distro = "macOS Local" if sys.platform == "darwin" else "Linux Local"
            if sys.platform == "darwin":
                guide_note = (
                    f"已检测到本机 macOS 生信工具链（{default_distro}），可直接在 SeqFree 工作台一键运行 FASTQ 上游、多基因编辑比对与 minimap2！"
                    if can_run_local
                    else "当前 macOS 尚未检测到完整上游生信工具。可直接在工作台点击「一键自动配置」，或双击目录中的「安装上游生信工具_macOS.command」一键安装 fastp / bwa / minimap2 / samtools / bcftools，完成后点击「重新检测」。"
                )
            else:
                guide_note = (
                    f"已检测到本机 Linux 生信工具链（{default_distro}），可直接在 SeqFree 工作台一键运行！"
                    if can_run_local
                    else "当前 Linux 尚未检测到完整上游生信工具。请运行 setup_bioenv.sh 安装工具后点击「重新检测」。"
                )
            result: dict[str, Any] = {
                "has_wsl_binary": False,
                "wsl_distros": [default_distro] if can_run_local else [],
                "default_distro": default_distro,
                "wsl_ready": can_run_local,
                "docker_available": bool(docker_exe),
                "conda_env": conda_env,
                "tools": tools_status,
                "can_run_wsl": can_run_local,
                "execution_mode": "local_posix",
                "is_windows": False,
                "platform": sys.platform,
                "has_minimap2": has_minimap2,
                "cached": False,
                "probe_attempts": 1,
                "install_guide": {
                    "step1_wsl": "双击 安装上游生信工具_macOS.command" if sys.platform == "darwin" else "bash setup_bioenv.sh",
                    "step2_env": "安装完成后点击工作台「重新检测」",
                    "note": guide_note,
                },
            }
            with _UPSTREAM_ENV_LOCK:
                _UPSTREAM_ENV_CACHE[conda_env] = (time.monotonic(), copy.deepcopy(result))
            return result

        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        if wsl_exe and sys.platform == "win32":
            distros = _probe_wsl_distros(
                wsl_exe=wsl_exe,
                creationflags=creationflags,
                max_attempts=max_attempts,
                timeout_sec=20,
            )

        if distros:
            wsl_ready = True
            default_distro = distros[0]
            # 探测默认 WSL 发行版中的生信工具（通过 bash -s 标准输入传脚本，彻底避免 Windows/WSL 引号转义死锁）
            env_q = shlex.quote(conda_env)
            probe_script = (
                'export PATH="/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"\n'
                f'env_name={env_q}\n'
                'for b in "$HOME/miniforge3/envs/$env_name/bin" "$HOME/miniconda3/envs/$env_name/bin" '
                '"$HOME/mambaforge/envs/$env_name/bin" "$HOME/anaconda3/envs/$env_name/bin"; do\n'
                '  [ -d "$b" ] && export PATH="$b:$PATH"\n'
                'done\n'
                'if ! command -v samtools >/dev/null 2>&1; then\n'
                '  for c in "$HOME/miniforge3/etc/profile.d/conda.sh" '
                '"$HOME/miniconda3/etc/profile.d/conda.sh" '
                '"$HOME/mambaforge/etc/profile.d/conda.sh" '
                '"$HOME/anaconda3/etc/profile.d/conda.sh"; do\n'
                '    [ -f "$c" ] && . "$c" && break\n'
                '  done\n'
                f'  command -v conda >/dev/null 2>&1 && conda activate {env_q} >/dev/null 2>&1 || true\n'
                'fi\n'
                'for t in fastp minibwa bwa-mem2 bwa samtools bcftools tabix mutmap; do\n'
                '  command -v "$t" >/dev/null 2>&1 && echo "OK:$t" || echo "NO:$t"\n'
                'done\n'
            ).encode("utf-8")
            tools_status, probe_attempts = _probe_wsl_tools(
                wsl_exe=wsl_exe,
                distro=default_distro,
                probe_script=probe_script,
                creationflags=creationflags,
                max_attempts=max_attempts,
                timeout_sec=45,
            )

        has_aligner = tools_status["minibwa"] or tools_status["bwa-mem2"] or tools_status["bwa"]
        can_run_wsl = wsl_ready and has_aligner and tools_status["samtools"] and tools_status["bcftools"] and tools_status["tabix"]

        result: dict[str, Any] = {
            "has_wsl_binary": bool(wsl_exe),
            "wsl_distros": distros,
            "default_distro": default_distro,
            "wsl_ready": wsl_ready,
            "docker_available": bool(docker_exe),
            "conda_env": conda_env,
            "tools": tools_status,
            "can_run_wsl": can_run_wsl,
            "execution_mode": "wsl",
            "is_windows": True,
            "platform": sys.platform,
            "has_minimap2": has_minimap2,
            "cached": False,
            "probe_attempts": probe_attempts,
            "install_guide": {
                "step1_wsl": "wsl --install -d Ubuntu",
                "step2_env": "bash setup_bioenv.sh",
                "note": (
                    "当前 Windows 尚未安装可用的 Linux 发行版或上游生信工具。"
                    "您现在即可直接体检本地 Raw Data 并生成完整的 Linux / WSL2 上游脚本包，"
                    "拷贝到实验室 Linux 服务器执行，或安装 WSL2 Ubuntu 后直接在工作台一键运行。"
                    if not can_run_wsl
                    else f"已检测到 WSL2 ({default_distro}) 及完整生信工具链，可直接在工作台一键端到端运行！"
                ),
            },
        }
        with _UPSTREAM_ENV_LOCK:
            _UPSTREAM_ENV_CACHE[conda_env] = (time.monotonic(), copy.deepcopy(result))
        return result
    finally:
        _UPSTREAM_ENV_PROBE_LOCK.release()


def _open_fastq(path: str):
    if path.lower().endswith((".gz", ".bgz")):
        return gzip.open(path, "rt", encoding="ascii", errors="replace")
    return open(path, "r", encoding="ascii", errors="replace")


def _scan_single_fastq(path: str, max_reads: int = 2000) -> dict[str, Any]:
    if not path or not os.path.isfile(path):
        raise FileNotFoundError(f"找不到 FASTQ 文件：{path}")

    size_bytes = os.path.getsize(path)
    n_reads = 0
    total_bases = 0
    gc_bases = 0
    n_bases = 0
    q20_bases = 0
    q30_bases = 0
    adapter_hits = 0
    min_len = 10**9
    max_len = 0
    first_ids: list[str] = []

    with _open_fastq(path) as fh:
        while n_reads < max_reads:
            h = fh.readline()
            if not h:
                break
            seq = fh.readline()
            plus = fh.readline()
            qual = fh.readline()
            if not (seq and plus and qual):
                break
            h = h.strip()
            seq = seq.strip().upper()
            plus = plus.strip()
            qual = qual.strip()
            if not h.startswith("@") or not plus.startswith("+"):
                raise ValueError(f"文件 {os.path.basename(path)} 不符合标准 FASTQ 4 行格式（首字符应为 @ / +）。")
            if len(seq) != len(qual):
                raise ValueError(f"文件 {os.path.basename(path)} 中序列长度与质量值长度不一致。")

            n_reads += 1
            if len(first_ids) < 5:
                rid = h[1:].split()[0]
                rid = re.sub(r"/[12]$", "", rid)
                first_ids.append(rid)

            rlen = len(seq)
            if rlen < min_len:
                min_len = rlen
            if rlen > max_len:
                max_len = rlen
            total_bases += rlen
            gc_bases += seq.count("G") + seq.count("C")
            n_bases += seq.count("N")
            for m in _ADAPTER_MOTIFS:
                if m in seq:
                    adapter_hits += 1
                    break

            for ch in qual:
                q = ord(ch) - 33
                if q >= 20:
                    q20_bases += 1
                if q >= 30:
                    q30_bases += 1

    if n_reads == 0 or total_bases == 0:
        raise ValueError(f"FASTQ 文件为空：{os.path.basename(path)}")

    return {
        "path": os.path.abspath(path),
        "filename": os.path.basename(path),
        "size_bytes": size_bytes,
        "sampled_reads": n_reads,
        "min_read_len": int(min_len),
        "max_read_len": int(max_len),
        "mean_read_len": round(total_bases / n_reads, 1),
        "gc_pct": round(100.0 * gc_bases / total_bases, 2),
        "n_pct": round(100.0 * n_bases / total_bases, 3),
        "q20_pct": round(100.0 * q20_bases / total_bases, 2),
        "q30_pct": round(100.0 * q30_bases / total_bases, 2),
        "adapter_hit_pct": round(100.0 * adapter_hits / n_reads, 2),
        "first_ids": first_ids,
    }


_CLEAN_HINT_RE = re.compile(r"(clean|trimmed|trim|filtered|qc_pass|dedup)", re.I)
_RAW_HINT_RE = re.compile(r"(?:^|[\s_\-.])raw(?:data)?(?:$|[\s_\-.])", re.I)


def detect_fastq_data_type(
    pairs: list[tuple[str, str]],
    max_reads: int = 400,
    max_pairs: int = 4,
) -> dict[str, Any]:
    """统一基于文件名线索与真实 FASTQ 读段抽检（Q30 / 常见接头 / 双端配对）自动识别 Clean vs Raw Data。"""
    valid_pairs: list[tuple[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for pair in pairs or []:
        if not pair or len(pair) < 2:
            continue
        r1 = str(pair[0] or "").strip().strip('"').strip("'")
        r2 = str(pair[1] or "").strip().strip('"').strip("'")
        if not r1 or not r2 or not os.path.isfile(r1) or not os.path.isfile(r2):
            continue
        key = (os.path.normcase(os.path.abspath(r1)), os.path.normcase(os.path.abspath(r2)))
        if key in seen:
            continue
        seen.add(key)
        valid_pairs.append((r1, r2))

    if not valid_pairs:
        return {
            "detected": False,
            "data_type": "clean",
            "run_fastp": False,
            "n_pairs_sampled": 0,
            "min_q30": None,
            "max_adapter_pct": None,
            "paired_id_ok": True,
            "mixed_hint": False,
            "reason_zh": "",
            "reason_en": "",
            "warnings": [],
        }

    # 先按全部有效样本的文件名检查 Clean/Raw 线索，读段抽检最多抽检前 max_pairs 对兼顾精度与速度
    all_pair_names = [f"{os.path.basename(r1)} {os.path.basename(r2)}" for r1, r2 in valid_pairs]
    hint_clean = all(bool(_CLEAN_HINT_RE.search(txt)) for txt in all_pair_names)
    hint_raw = any(bool(_RAW_HINT_RE.search(txt)) for txt in all_pair_names)
    mixed_hint = bool(hint_raw and any(bool(_CLEAN_HINT_RE.search(txt)) for txt in all_pair_names))

    sampled_pairs = valid_pairs[: max(1, int(max_pairs))]
    warnings: list[str] = []
    q30_val: Optional[float] = None
    adapter_pct: Optional[float] = None
    paired_id_ok = True
    try:
        previews = [
            (_scan_single_fastq(r1, max_reads=max_reads), _scan_single_fastq(r2, max_reads=max_reads))
            for r1, r2 in sampled_pairs
        ]
        q30_val = round(min((s1["q30_pct"] + s2["q30_pct"]) / 2.0 for s1, s2 in previews), 1)
        adapter_pct = round(max(max(s1["adapter_hit_pct"], s2["adapter_hit_pct"]) for s1, s2 in previews), 2)
        paired_id_ok = all(bool(s1["first_ids"] and s1["first_ids"] == s2["first_ids"]) for s1, s2 in previews)
    except (OSError, ValueError, EOFError, IndexError) as exc:
        warnings.append(f"无法完成 FASTQ 抽检，请核对文件可读性：{exc}")

    if not paired_id_ok:
        warnings.append("抽检中发现 R1 与 R2 读段编号不一致，请核对双端配对。")
    if mixed_hint:
        warnings.append("文件名同时包含 Raw 和 Clean 标识，为确保安全将推荐开启 fastp 质控去接头。")

    direct_clean = (
        not hint_raw
        and paired_id_ok
        and adapter_pct is not None
        and (
            (hint_clean and adapter_pct <= 1.0)
            or (q30_val is not None and q30_val >= 85.0 and adapter_pct <= 0.5)
        )
    )
    data_type = "clean" if direct_clean else "raw"
    run_fastp = not direct_clean

    stat_zh = (
        f"抽检 {len(sampled_pairs)} 对双端 FASTQ：最低 Q30 {q30_val}%，最高接头检出 {adapter_pct}%"
        if (q30_val is not None and adapter_pct is not None)
        else f"共检查 {len(valid_pairs)} 对双端 FASTQ"
    )
    stat_en = (
        f"Sampled {len(sampled_pairs)} FASTQ pair(s): min Q30 {q30_val}%, max adapter {adapter_pct}%"
        if (q30_val is not None and adapter_pct is not None)
        else f"Checked {len(valid_pairs)} FASTQ pair(s)"
    )
    if direct_clean:
        reason_zh = f"{stat_zh}，自动识别为 Clean Data（已去接头，可跳过 fastp 直连比对）。"
        reason_en = f"{stat_en}; auto-detected as Clean Data (fastp skipped for direct alignment)."
    else:
        why_zh = (
            "文件名含 Raw 标识" if hint_raw else
            ("双端配对异常" if not paired_id_ok else
             ("检测到接头残留或质量偏低" if (adapter_pct is not None and adapter_pct > 0.5) or (q30_val is not None and q30_val < 85.0) else "建议先质控"))
        )
        reason_zh = f"{stat_zh}（{why_zh}），自动识别为 Raw Data（推荐开启 fastp 质控去接头）。"
        reason_en = f"{stat_en}; auto-detected as Raw Data (fastp adapter trimming enabled)."

    return {
        "detected": True,
        "data_type": data_type,
        "run_fastp": run_fastp,
        "n_pairs_sampled": len(sampled_pairs),
        "n_pairs_total": len(valid_pairs),
        "min_q30": q30_val,
        "max_adapter_pct": adapter_pct,
        "paired_id_ok": paired_id_ok,
        "mixed_hint": mixed_hint,
        "reason_zh": reason_zh,
        "reason_en": reason_en,
        "warnings": warnings,
    }


def inspect_fastq_pair(r1_path: str, r2_path: str, data_type: str = "raw") -> dict[str, Any]:
    """纯 Python 原生快速体检一对双端 Raw / Clean Data FASTQ 文件（无需 WSL）。"""
    dtype = "clean" if str(data_type).lower() == "clean" else "raw"
    r1 = _scan_single_fastq(r1_path)
    r2 = _scan_single_fastq(r2_path)

    paired_ok = bool(r1["first_ids"] and r1["first_ids"] == r2["first_ids"])
    checks: list[dict[str, str]] = []

    if paired_ok:
        checks.append({
            "level": "ok",
            "title": "双端 Read ID 配对完全一致",
            "detail": f"前 {len(r1['first_ids'])} 条双端序列名称严格匹配，R1 均长 {r1['mean_read_len']} bp，R2 均长 {r2['mean_read_len']} bp。",
        })
    else:
        checks.append({
            "level": "error",
            "title": "R1 与 R2 序列 ID 不匹配",
            "detail": "抽检的前 5 条 Read ID 不一致，请核对是否误选了不同样本的 R1/R2 文件。",
        })

    min_q30 = min(r1["q30_pct"], r2["q30_pct"])
    max_n_pct = max(r1["n_pct"], r2["n_pct"])
    max_ad = max(r1["adapter_hit_pct"], r2["adapter_hit_pct"])

    if min_q30 >= 85.0:
        checks.append({
            "level": "ok",
            "title": f"碱基质量优良（抽检 Q30: R1 {r1['q30_pct']}% / R2 {r2['q30_pct']}%）",
            "detail": f"Q20 达 {min(r1['q20_pct'], r2['q20_pct'])}%，N 碱基 {max_n_pct}%，GC 含量约 {round((r1['gc_pct'] + r2['gc_pct']) / 2, 1)}%。",
        })
    elif min_q30 >= 75.0:
        checks.append({
            "level": "warn",
            "title": f"碱基质量中等（最低 Q30 {min_q30}%）",
            "detail": (
                "虽为 Clean Data，但 Q30 略低于 85%，建议勾选「开启 fastp 复检清洗」裁切低质量末端。"
                if dtype == "clean"
                else "强烈建议开启 fastp 自动滑窗质控裁切低质量末端。"
            ),
        })
    else:
        checks.append({
            "level": "warn",
            "title": f"检测到偏低质量碱基（最低 Q30 {min_q30}%）",
            "detail": "请开启 fastp 过滤（-q 20 --cut_front --cut_tail），并检查测序公司质控报告。",
        })

    if dtype == "clean":
        if max_ad >= 0.5:
            recommend_trim = True
            checks.append({
                "level": "warn",
                "title": f"Clean Data 复核警告：仍检出约 {max_ad}% 接头残留",
                "detail": "该 Clean Data 疑似仍有少量接头未除净，强烈建议勾选下方「开启 fastp 复检清洗」后再比对。",
            })
        elif min_q30 < 85.0 or max_n_pct >= 1.0:
            recommend_trim = True
            checks.append({
                "level": "warn",
                "title": "Clean Data 建议进行轻度 fastp 复检",
                "detail": f"接头残留极低（{max_ad}%），但质量或 N 比例略偏临界，建议开启 fastp 复检以保证变异检出精度。",
            })
        else:
            recommend_trim = False
            checks.append({
                "level": "ok",
                "title": f"Clean Data 核验通过（接头残留 {max_ad}% < 0.5%）",
                "detail": "序列质量与去接头状态达标，可直接跳过 fastp 极速进入基因组比对！",
            })
    else:
        recommend_trim = True
        if max_ad >= 0.5:
            checks.append({
                "level": "warn",
                "title": f"检测到测序接头特征（约 {max_ad}% reads 含常见接头片段）",
                "detail": "属于典型的未过滤 Raw Data，建议保持开启 fastp（--detect_adapter_for_pe）自动去接头。",
            })
        else:
            checks.append({
                "level": "ok",
                "title": "接头污染极低（< 0.5%）",
                "detail": "对于原始 Raw Data 仍建议保留 fastp 统一质控；若确认已为测序公司去接头后的 Clean Data，可切换至「Clean Data 直连比对」模式提速。",
            })

    return {
        "data_type": dtype,
        "r1": r1,
        "r2": r2,
        "paired_ok": paired_ok,
        "total_size_bytes": r1["size_bytes"] + r2["size_bytes"],
        "recommend_trim": recommend_trim,
        "clean_ready": bool(paired_ok and not recommend_trim),
        "checks": checks,
    }


ENVIRONMENT_UPSTREAM_YML = """name: mutmap
channels:
  - conda-forge
  - bioconda
  - defaults
dependencies:
  - python>=3.10,<3.13
  - fastp>=0.23
  - minibwa
  - bwa-mem2
  - bwa
  - samtools>=1.19
  - bcftools>=1.19
  - htslib>=1.19
  - numpy
  - pandas
  - matplotlib
"""

SETUP_BIOENV_SH = """#!/usr/bin/env bash
set -euo pipefail
set -E

# ==============================================================================
# SeqFree · 上游生信工具链自动配置脚本（适用于 Linux 服务器 / WSL2 Ubuntu）
# 安装：fastp, minibwa, bwa-mem2, bwa, samtools, bcftools, htslib
# ==============================================================================

# 隔离宿主机 Windows PATH 污染，避免非交互式 WSL 下调用到 Windows 版 conda/curl/tar
export PATH="/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
export LC_ALL="${LC_ALL:-C.UTF-8}"

ENV_NAME="${1:-mutmap}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CONDA_ROOT=""
SOLVER_BIN=""

trap 'rc=$?; echo "[ERROR] setup_bioenv.sh line ${BASH_LINENO[0]:-?} failed (rc=$rc): ${BASH_COMMAND} | CONDA_ROOT=${CONDA_ROOT:-none} | PATH=$PATH" >&2; exit "$rc"' ERR

# 离线一体化极速通道：若存在随包内置或本地缓存的纯净生信工具包，解压即用（零联网、2-5 秒完成）
if [ "$(uname -m 2>/dev/null || echo '')" = "x86_64" ] && command -v tar >/dev/null 2>&1; then
    OFFLINE_BIOENV_TAR="${BIOENV_OFFLINE_TAR:-}"
    if [ -z "$OFFLINE_BIOENV_TAR" ] || [ ! -s "$OFFLINE_BIOENV_TAR" ]; then
        OFFLINE_BIOENV_TAR=""
        PARENT_ROOT="$(cd "$SCRIPT_DIR/../.." 2>/dev/null && pwd || true)"
        for cand_tar in \
            "${PARENT_ROOT:+$PARENT_ROOT/wsl_offline_cache/seqfree-bioenv-linux-x86_64.tar.gz}" \
            "/mnt/d/WSL/cache/seqfree-bioenv-linux-x86_64.tar.gz" \
            "/mnt/e/WSL/cache/seqfree-bioenv-linux-x86_64.tar.gz" \
            "/mnt/f/WSL/cache/seqfree-bioenv-linux-x86_64.tar.gz" \
            "/mnt/g/WSL/cache/seqfree-bioenv-linux-x86_64.tar.gz" \
            "/mnt/c/WSL/cache/seqfree-bioenv-linux-x86_64.tar.gz"; do
            if [ -n "$cand_tar" ] && [ -s "$cand_tar" ]; then
                OFFLINE_BIOENV_TAR="$cand_tar"
                break
            fi
        done
    fi
    if [ -n "$OFFLINE_BIOENV_TAR" ] && [ -s "$OFFLINE_BIOENV_TAR" ]; then
        echo "[离线极速通道] 检测到随包内置生信工具链，正在直接解压部署（无需联网）..."
        TARGET_ENV_DIR="$HOME/miniforge3/envs/$ENV_NAME"
        mkdir -p "$TARGET_ENV_DIR"
        if tar -xzf "$OFFLINE_BIOENV_TAR" -C "$TARGET_ENV_DIR"; then
            export PATH="$TARGET_ENV_DIR/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
            if fastp --version >/dev/null 2>&1 \
                && samtools --version >/dev/null 2>&1 \
                && bcftools --version >/dev/null 2>&1 \
                && tabix --version >/dev/null 2>&1 \
                && (command -v minibwa >/dev/null 2>&1 || command -v bwa-mem2 >/dev/null 2>&1 || command -v bwa >/dev/null 2>&1); then
                fastp --version
                samtools --version | head -n 1
                bcftools --version | head -n 1
                command -v tabix
                command -v minibwa || command -v bwa-mem2 || command -v bwa
                echo ""
                echo "[完成] 离线生信环境 $ENV_NAME 已极速就绪（零联网下载）！现在可在 SeqFree 中一键运行。"
                exit 0
            fi
            echo "[提示] 离线生信包校验未通过，自动回退至常规在线安装流程..." >&2
        else
            echo "[提示] 离线生信包解压失败，自动回退至常规在线安装流程..." >&2
        fi
        export PATH="/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
    fi
fi

echo "[1/3] 检查基础工具与 Conda / Mamba..."
missing_sys=()
for sys_cmd in curl bzip2 tar; do
    command -v "$sys_cmd" >/dev/null 2>&1 || missing_sys+=("$sys_cmd")
done
if [ "${#missing_sys[@]}" -gt 0 ]; then
    if command -v apt-get >/dev/null 2>&1; then
        if [ "$(id -u)" -eq 0 ]; then
            DEBIAN_FRONTEND=noninteractive apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq curl ca-certificates bzip2 tar >/dev/null
        elif command -v sudo >/dev/null 2>&1 && sudo -n true 2>/dev/null; then
            sudo -n env DEBIAN_FRONTEND=noninteractive apt-get update -qq && sudo -n env DEBIAN_FRONTEND=noninteractive apt-get install -y -qq curl ca-certificates bzip2 tar >/dev/null
        else
            echo "[ERROR] 缺少基础系统工具: ${missing_sys[*]}，且当前无免密 apt-get 权限。" >&2
            exit 127
        fi
    else
        echo "[ERROR] 缺少基础系统工具: ${missing_sys[*]}。" >&2
        exit 127
    fi
fi

download_file() {
    local url="$1" dest="$2"
    if command -v curl >/dev/null 2>&1; then
        curl -fsSL "$url" -o "$dest"
    elif command -v wget >/dev/null 2>&1; then
        wget -qO "$dest" "$url"
    else
        echo "[ERROR] 缺少 curl 与 wget，无法下载 $url" >&2
        return 127
    fi
}

find_linux_conda() {
    local cand
    for cand in "$HOME/miniforge3" "$HOME/miniconda3" "$HOME/mambaforge" "$HOME/anaconda3" "/opt/conda" "/root/miniforge3"; do
        if [ -x "$cand/bin/conda" ]; then
            printf '%s\\n' "$cand"
            return 0
        fi
    done
    return 1
}

CONDA_ROOT="$(find_linux_conda || true)"

if [ -z "$CONDA_ROOT" ]; then
    echo "未检测到 Conda，正在自动安装轻量 Miniforge3 到 $HOME/miniforge3 ..."
    if [ -n "${MINIFORGE_CACHE_SH:-}" ] && [ -s "$MINIFORGE_CACHE_SH" ]; then
        echo "检测到本地预下载缓存，直接离线安装 Miniforge3..."
        bash "$MINIFORGE_CACHE_SH" -b -u -p "$HOME/miniforge3"
    elif [ -s "/mnt/d/WSL/cache/Miniforge3-Linux-x86_64.sh" ]; then
        echo "检测到本地预下载缓存，直接离线安装 Miniforge3..."
        bash "/mnt/d/WSL/cache/Miniforge3-Linux-x86_64.sh" -b -u -p "$HOME/miniforge3"
    else
        download_file "https://mirrors.tuna.tsinghua.edu.cn/github-release/conda-forge/miniforge/LatestRelease/Miniforge3-Linux-x86_64.sh" /tmp/miniforge.sh \\
            || download_file "https://github.com/conda-forge/miniforge/releases/latest/download/Miniforge3-Linux-x86_64.sh" /tmp/miniforge.sh
        bash /tmp/miniforge.sh -b -u -p "$HOME/miniforge3"
        rm -f /tmp/miniforge.sh
    fi
    CONDA_ROOT="$HOME/miniforge3"
fi

if [ ! -x "$CONDA_ROOT/bin/conda" ]; then
    echo "[ERROR] Miniforge3/Conda 安装不完整：未找到可执行文件 $CONDA_ROOT/bin/conda" >&2
    exit 127
fi

export PATH="$CONDA_ROOT/bin:$CONDA_ROOT/condabin:$PATH"
[ -f "$CONDA_ROOT/etc/profile.d/conda.sh" ] && source "$CONDA_ROOT/etc/profile.d/conda.sh"
[ -f "$CONDA_ROOT/etc/profile.d/mamba.sh" ] && source "$CONDA_ROOT/etc/profile.d/mamba.sh"

if [ -x "$CONDA_ROOT/bin/mamba" ]; then
    SOLVER_BIN="$CONDA_ROOT/bin/mamba"
else
    SOLVER_BIN="$CONDA_ROOT/bin/conda"
fi

# 若国内清华镜像可达且尚未配置自定义源，则启用清华 conda-forge / bioconda 加速
if [ ! -f "$HOME/.condarc" ] && command -v curl >/dev/null 2>&1 && curl -fsSLI --max-time 4 "https://mirrors.tuna.tsinghua.edu.cn/anaconda/cloud/bioconda/linux-64/repodata.json" >/dev/null 2>&1; then
    echo "检测到清华 Bioconda 镜像高速可用，写入 ~/.condarc 加速装包..."
    cat > "$HOME/.condarc" <<'EOF'
channels:
  - conda-forge
  - bioconda
  - defaults
show_channel_urls: true
default_channels:
  - https://mirrors.tuna.tsinghua.edu.cn/anaconda/pkgs/main
  - https://mirrors.tuna.tsinghua.edu.cn/anaconda/pkgs/r
custom_channels:
  conda-forge: https://mirrors.tuna.tsinghua.edu.cn/anaconda/cloud
  bioconda: https://mirrors.tuna.tsinghua.edu.cn/anaconda/cloud
EOF
fi

echo "[2/3] 创建/更新生信环境: $ENV_NAME ..."
"$SOLVER_BIN" env create -y -f "$SCRIPT_DIR/environment_upstream.yml" -n "$ENV_NAME" \\
    || "$SOLVER_BIN" env update -y -f "$SCRIPT_DIR/environment_upstream.yml" -n "$ENV_NAME"

echo "[3/3] 验证核心上游工具版本..."
export PATH="$CONDA_ROOT/envs/$ENV_NAME/bin:$PATH"
conda activate "$ENV_NAME" >/dev/null 2>&1 || true
fastp --version
samtools --version | head -n 1
bcftools --version | head -n 1
command -v tabix
command -v minibwa || command -v bwa-mem2 || command -v bwa

echo ""
echo "[完成] 上游环境 $ENV_NAME 已就绪！现在可在 SeqFree 点击「重新检测环境」并开始运行。"
"""


def _parse_run_script_vars(script_path: str) -> dict[str, str]:
    """从历史 run_upstream_bsa.sh 中提取 S1_R1 / S2_R1 / REF_FASTA 等原始路径。"""
    vals: dict[str, str] = {}
    if not script_path or not os.path.isfile(script_path):
        return vals
    try:
        with open(script_path, "r", encoding="utf-8", errors="ignore") as fh:
            for idx, ln in enumerate(fh):
                if idx > 80:
                    break
                m = re.match(r'^(S1_R1|S2_R1|REF_FASTA|S1_NAME|S2_NAME)="([^"]*)"', ln.strip())
                if m:
                    vals[m.group(1)] = m.group(2)
    except Exception:
        pass
    return vals


def _parse_audit_metadata(audit_path: str) -> dict[str, Any]:
    """从 qc/input_fastq_audit.txt 解析参考基因组、样本路径及唯一 FASTQ 材料名列表。"""
    info: dict[str, Any] = {"ref_name": "", "s1_r1": "", "s2_r1": "", "fq_tokens": []}
    if not audit_path or not os.path.isfile(audit_path):
        return info
    fq_seen: set[str] = set()
    try:
        with open(audit_path, "r", encoding="utf-8", errors="ignore") as af:
            for ln in af:
                s = ln.strip()
                if not s:
                    continue
                if s.startswith("Sample1Name:"):
                    m1 = re.search(r"Sample1R1:\s*(\S+)", s)
                    if m1 and m1.group(1) != "none":
                        info["s1_r1"] = m1.group(1)
                    continue
                if s.startswith("Sample2Name:"):
                    m2 = re.search(r"Sample2R1:\s*(\S+)", s)
                    if m2 and m2.group(1) != "none":
                        info["s2_r1"] = m2.group(1)
                    continue
                if s.startswith("RefFasta:"):
                    rf = s.split(":", 1)[1].strip()
                    if rf:
                        info["ref_name"] = _any_basename(rf)
                    continue
                tok = s.split()[-1]
                low_tok = tok.lower()
                if low_tok.endswith((".fa", ".fasta", ".fna")):
                    if not info["ref_name"]:
                        info["ref_name"] = _any_basename(tok)
                elif re.search(r"\.(?:fastq|fq)(?:\.(?:gz|bgz))?$", low_tok):
                    clean_tok = _extract_clean_sample_token(tok)
                    if clean_tok and clean_tok.lower() not in fq_seen:
                        fq_seen.add(clean_tok.lower())
                        info["fq_tokens"].append(clean_tok)
    except Exception:
        pass
    return info


def discover_reusable_wt_bams(runs_dir: str, max_items: int = 10) -> list[dict[str, Any]]:
    """自动扫描本机历史任务与工作盘中已比对去重完成的野生型 BAM 文件，供用户一键复用。"""
    import glob as _glob
    import json as _json

    search_roots: list[str] = []
    if runs_dir and os.path.isdir(runs_dir):
        search_roots.append(runs_dir)

    # 仅扫描本地固定盘的 MutMapStudio_Work / PhenoBSA_Work 缓存目录（跳过断开的网络盘）
    if sys.platform == "win32":
        import ctypes as _ctypes
        import string as _string
        get_drive_type = getattr(getattr(_ctypes, "windll", None), "kernel32", None)
        get_drive_type_fn = getattr(get_drive_type, "GetDriveTypeW", None) if get_drive_type else None
        for drv in _string.ascii_uppercase:
            try:
                if get_drive_type_fn is not None and get_drive_type_fn(f"{drv}:\\") != 3:
                    continue
                for folder in ("PhenoBSA_Work", "MutMapStudio_Work"):
                    cand = f"{drv}:\\{folder}"
                    if os.path.isdir(cand):
                        search_roots.append(cand)
            except OSError:
                continue

    # 读取 jobs.json 以便把 job_id 关联到可读任务名、参考基因组与样本名
    job_meta: dict[str, dict[str, Any]] = {}
    jobs_json = os.path.join(runs_dir, "jobs.json") if runs_dir else ""
    if jobs_json and os.path.isfile(jobs_json):
        try:
            with open(jobs_json, "r", encoding="utf-8") as fh:
                jlist = _json.load(fh)
            if isinstance(jlist, dict):
                for jid, j in jlist.items():
                    if isinstance(j, dict):
                        job_meta[str(j.get("id") or jid)] = j
            elif isinstance(jlist, list):
                for j in jlist:
                    if isinstance(j, dict) and j.get("id"):
                        job_meta[str(j["id"])] = j
        except Exception:
            pass

    found: list[dict[str, Any]] = []
    seen_norm: set[str] = set()

    def _inspect_bam(bam_path: str, job_id_hint: str = "") -> None:
        nk = os.path.normcase(os.path.realpath(bam_path))
        if nk in seen_norm:
            return
        try:
            sz = os.path.getsize(bam_path)
            if sz < 1024:
                return
            mtime = os.path.getmtime(bam_path)
        except OSError:
            return
        seen_norm.add(nk)

        bn = os.path.basename(bam_path)
        low = bn.lower()
        if low.endswith(".reused.bam"):
            return
        sem_sample, sem_ref, sem_role = _parse_semantic_bam_filename(bn)
        # 跳过明显的突变体混池 BAM，避免在野生型复选卡槽中误导用户
        if any(k in low for k in ("mutant", "mut_bulk", "mutbulk", "f2_mut")) and not any(
            k in low for k in ("cultivar", "wt_bulk", "wildtype")
        ):
            return
        is_s2_material = sem_role == "material" or "material" in low
        is_wt = any(k in low for k in ("cultivar", "wt", "wildtype", "parent", "control")) and "mutant" not in low

        # 从 jobs.json、run_upstream_bsa.sh 与 qc/input_fastq_audit.txt 提取参考基因组和真实材料名
        jinfo = job_meta.get(job_id_hint) or {}
        jcfg = jinfo.get("config") or {}
        ref_path = jcfg.get("ref_path") or ""
        ref_name = _any_basename(ref_path) if ref_path else ""

        work_root = os.path.dirname(os.path.dirname(bam_path))
        script_vars: dict[str, str] = {}
        for sc_cand in (
            os.path.join(runs_dir, job_id_hint, "upstream", "run_upstream_bsa.sh") if (runs_dir and job_id_hint) else "",
            os.path.join(os.path.dirname(work_root), "run_upstream_bsa.sh"),
        ):
            if sc_cand and os.path.isfile(sc_cand):
                script_vars = _parse_run_script_vars(sc_cand)
                if script_vars:
                    break

        audit_meta = _parse_audit_metadata(os.path.join(work_root, "qc", "input_fastq_audit.txt"))

        if not ref_name and sem_ref:
            ref_name = sem_ref
        if not ref_name and script_vars.get("REF_FASTA"):
            ref_name = _any_basename(script_vars["REF_FASTA"])
        if not ref_name and audit_meta.get("ref_name"):
            ref_name = audit_meta["ref_name"]

        wt_sample = sem_sample
        if not wt_sample:
            if is_s2_material:
                wt_sample = _extract_clean_sample_token(str(jcfg.get("sample2_r1") or ""))
            elif is_wt:
                wt_sample = _extract_clean_sample_token(str(jcfg.get("sample1_r1") or ""))
        if not wt_sample:
            if is_s2_material and script_vars.get("S2_R1"):
                wt_sample = _extract_clean_sample_token(script_vars["S2_R1"])
            elif is_wt and script_vars.get("S1_R1"):
                wt_sample = _extract_clean_sample_token(script_vars["S1_R1"])
        if not wt_sample:
            if is_s2_material and audit_meta.get("s2_r1"):
                wt_sample = _extract_clean_sample_token(audit_meta["s2_r1"])
            elif is_wt and audit_meta.get("s1_r1"):
                wt_sample = _extract_clean_sample_token(audit_meta["s1_r1"])
            elif len(audit_meta.get("fq_tokens") or []) == 1:
                wt_sample = audit_meta["fq_tokens"][0]

        if not wt_sample:
            if is_wt and "cultivar" in low:
                wt_sample = "cultivar"
            else:
                wt_sample = _extract_clean_sample_token(bn) or os.path.splitext(bn)[0]

        role_tag = "WT" if is_wt else ("Material" if is_s2_material else "BAM")
        mtime_label = datetime.fromtimestamp(mtime).strftime("%m-%d %H:%M")

        found.append({
            "path": os.path.abspath(bam_path),
            "filename": bn,
            "size_bytes": sz,
            "size_gb": round(sz / (1024 ** 3), 2),
            "has_bai": os.path.isfile(bam_path + ".bai") or os.path.isfile(bam_path[:-4] + ".bai") or os.path.isfile(bam_path + ".csi"),
            "is_wt_preferred": is_wt,
            "job_id": job_id_hint,
            "job_name": jinfo.get("name") or job_id_hint or bn,
            "wt_sample": wt_sample,
            "display_label": wt_sample,
            "role_tag": role_tag,
            "mtime_label": mtime_label,
            "needs_disambig": False,
            "ref_name": ref_name,
            "ref_path": ref_path if (ref_path and os.path.isfile(ref_path)) else "",
            "mtime": mtime,
        })

    for root in search_roots:
        for pat in (
            os.path.join(root, "*", "bam", "*.bam"),
            os.path.join(root, "*", "upstream", "work", "bam", "*.bam"),
        ):
            try:
                matched_paths = _glob.glob(pat)
            except OSError:
                continue
            for bp in matched_paths:
                try:
                    if bp.lower().endswith((".partial", ".partial.bam", ".tmp.bam", ".reused.bam")) or ".tmp_sort." in bp.lower():
                        continue
                    # 提取 job_id 目录名
                    rel_parts = os.path.relpath(bp, root).split(os.sep)
                    jid = rel_parts[0] if rel_parts else ""
                    _inspect_bam(bp, jid)
                except OSError:
                    continue

    # 优先展示野生型亲本 BAM，其次按修改时间倒序
    found.sort(key=lambda x: (0 if x["is_wt_preferred"] else 1, -x["mtime"]))
    selected = found[:max_items]
    key_counts: dict[tuple[str, str], int] = {}
    for item in selected:
        k = (item["wt_sample"].lower(), item["ref_name"].lower())
        key_counts[k] = key_counts.get(k, 0) + 1
    for item in selected:
        k = (item["wt_sample"].lower(), item["ref_name"].lower())
        if key_counts.get(k, 0) > 1:
            item["needs_disambig"] = True
    return selected


def _any_basename(path: str) -> str:
    """跨 Windows/Linux 安全提取文件名（兼容含反斜杠的 Windows 盘符路径在 POSIX 下解析）。"""
    p = (path or "").strip().strip('"').strip("'").replace("\\", "/").rstrip("/")
    return p.rsplit("/", 1)[-1] if p else ""


def _sanitize_file_token(raw: str, max_len: int = 80) -> str:
    """将样本/基因组/自定义前缀清洗为跨 Windows/WSL 安全的文件名片段。"""
    s = (raw or "").strip()
    s = re.sub(r"[^A-Za-z0-9._\-\u4e00-\u9fa5]+", "_", s)
    s = re.sub(r"_+", "_", s).strip("._-")
    return s[:max_len].strip("._-")


def _extract_clean_sample_token(path: str, max_len: int = 80) -> str:
    """从 FASTQ / BAM / FASTA 路径提取干净的材料名或参考名（自动剥离 _R1/_1/clean/fq.gz 等后缀）。"""
    bn = _any_basename(path)
    if not bn:
        return ""
    s = bn
    # 剥离压缩与生信文件扩展名
    for pat in (
        r"\.(?:fastq|fq|fasta|fa|fna|vcf|bam)(?:\.(?:gz|bgz))?$",
        r"\.(?:gz|bgz)$",
    ):
        s = re.sub(pat, "", s, flags=re.IGNORECASE)
    # 迭代剥离双端编号、测序泳道与质控状态后缀
    prev = None
    while prev != s:
        prev = s
        s = re.sub(
            r"(?:[._-](?:R?[12]|read[12]|pair[12]|clean|raw|trimmed|filtered|markdup|reused|sorted|L\d{3}|001))+$",
            "",
            s,
            flags=re.IGNORECASE,
        )
    return _sanitize_file_token(s, max_len=max_len)


def _parse_semantic_bam_filename(filename: str) -> tuple[str, str, str]:
    """从语义化 BAM 文件名（如 10079.NIP_MSU7.cultivar.markdup.bam）中提取 (材料名, 参考名, 角色)。"""
    stem = re.sub(r"\.bam$", "", _any_basename(filename), flags=re.IGNORECASE)
    stem = re.sub(r"(?:\.(?:markdup|reused|sorted))+$", "", stem, flags=re.IGNORECASE)
    parts = [p for p in stem.split(".") if p]
    known_roles = {"cultivar", "wt", "wt_bulk", "wildtype", "material", "mutant_bulk"}
    if len(parts) >= 3 and parts[-1].lower() in known_roles:
        return parts[0], ".".join(parts[1:-1]), parts[-1].lower()
    if len(parts) == 2 and parts[-1].lower() in known_roles:
        return parts[0], "", parts[-1].lower()
    return "", "", stem.lower()


def derive_bam_stem(sample_r1: str, ref_path: str, role_label: str) -> str:
    """为上游比对输出的 .markdup.bam 推导包含真实材料名与参考基因组的语义化前缀。"""
    sample_tok = _extract_clean_sample_token(sample_r1, max_len=64)
    ref_tok = _extract_clean_sample_token(ref_path, max_len=24)
    role = _sanitize_file_token(role_label, max_len=20) or "sample"
    if sample_tok and sample_tok.lower() != role.lower():
        if ref_tok and ref_tok.lower() not in (sample_tok.lower(), role.lower()):
            stem = f"{sample_tok}.{ref_tok}.{role}"
        else:
            stem = f"{sample_tok}.{role}"
    else:
        stem = role
    return _sanitize_file_token(stem, max_len=110) or role


def derive_vcf_filename(cfg: dict[str, Any]) -> str:
    """
    为上游比对检出的 VCF 生成有辨识度的安全文件名：
    1. 若用户填写了 vcf_name，则优先使用自定义名；
    2. 否则自动从待测材料 FASTQ、对照样本（或单样本参考基因组）推导，避免多材料全叫 mutmap_input.vcf.gz。
    """
    custom = (cfg.get("vcf_name") or "").strip()
    if custom:
        stem = re.sub(r"\.vcf(?:\.(?:gz|bgz))?$", "", custom, flags=re.IGNORECASE)
        stem = re.sub(r"\.(?:gz|bgz)$", "", stem, flags=re.IGNORECASE)
        clean = _sanitize_file_token(stem, max_len=80)
        if clean:
            return f"{clean}.vcf.gz"

    mut_tok = _extract_clean_sample_token(str(cfg.get("sample2_r1") or ""))
    ref_tok = _extract_clean_sample_token(str(cfg.get("ref_path") or ""), max_len=24)
    single_bulk = bool(cfg.get("single_bulk_vs_ref", False))

    if single_bulk:
        if mut_tok and ref_tok:
            stem = f"{mut_tok}_vs_{ref_tok}"
        else:
            stem = mut_tok or "mutmap_input"
    else:
        wt_src = str(cfg.get("wt_bam_path") or cfg.get("sample1_r1") or "")
        wt_tok = ""
        if wt_src.lower().endswith(".bam"):
            bam_sample, _, _ = _parse_semantic_bam_filename(_any_basename(wt_src))
            if bam_sample:
                wt_tok = _sanitize_file_token(bam_sample, max_len=64)
        if not wt_tok:
            wt_tok = _extract_clean_sample_token(wt_src)
        if mut_tok and wt_tok and mut_tok.lower() != wt_tok.lower():
            stem = f"{mut_tok}_vs_{wt_tok}" + (f".{ref_tok}" if ref_tok else "")
        elif mut_tok:
            stem = mut_tok + (f".{ref_tok}" if ref_tok else "")
        else:
            stem = "mutmap_input"

    stem = _sanitize_file_token(stem, max_len=84) or "mutmap_input"
    return f"{stem}.vcf.gz"


def get_vcf_archive_dir(runs_dir: str) -> str:
    """读取用户配置的上游 VCF 集中归档目录（默认 <runs_dir>/vcf_archive）。"""
    import json as _json

    cfg_p = os.path.join(runs_dir, "vcf_archive_config.json")
    if os.path.isfile(cfg_p):
        try:
            with open(cfg_p, "r", encoding="utf-8") as fh:
                saved = (str((_json.load(fh) or {}).get("archive_dir") or "")).strip()
            if saved:
                os.makedirs(saved, exist_ok=True)
                return os.path.abspath(saved)
        except Exception:
            pass
    default_dir = os.path.join(runs_dir, "vcf_archive")
    os.makedirs(default_dir, exist_ok=True)
    return os.path.abspath(default_dir)


def set_vcf_archive_dir(runs_dir: str, new_dir: str) -> str:
    """设置并持久化上游 VCF 集中归档目录。"""
    import json as _json

    clean = os.path.abspath((new_dir or "").strip().strip('"').strip("'"))
    if not clean:
        raise ValueError("VCF 归档目录路径不能为空。")
    os.makedirs(clean, exist_ok=True)
    os.makedirs(runs_dir, exist_ok=True)
    cfg_p = os.path.join(runs_dir, "vcf_archive_config.json")
    with open(cfg_p, "w", encoding="utf-8") as fh:
        _json.dump({"archive_dir": clean}, fh, ensure_ascii=False, indent=2)
    return clean


def copy_vcf_atomic(src: str, dest: str) -> None:
    """Avoid publishing incomplete copies if the task or archive volume fills up."""
    directory = os.path.dirname(os.path.abspath(dest))
    indexes = [ext for ext in (".tbi", ".csi") if os.path.isfile(src + ext)]
    size = sum(os.path.getsize(src + ext) for ext in ["", *indexes])
    if shutil.disk_usage(directory).free < size + 128 * 1024 * 1024:
        raise OSError(f"剩余空间不足以复制 VCF 并保留 128 MiB 余量 {directory}")
    with tempfile.TemporaryDirectory(dir=directory, prefix=".vcf-copy-") as tmp:
        draft = os.path.join(tmp, "data")
        for ext in ["", *indexes]:
            shutil.copy2(src + ext, draft + ext)
            if os.path.getsize(src + ext) != os.path.getsize(draft + ext):
                raise OSError(f"VCF 或索引复制不完整 {dest + ext}")
        for ext in (".tbi", ".csi"):
            if ext in indexes:
                os.replace(draft + ext, dest + ext)
            elif os.path.isfile(dest + ext):
                os.remove(dest + ext)
        os.replace(draft, dest)


def archive_vcf_file(src_vcf: str, runs_dir: str, preferred_filename: Optional[str] = None) -> str:
    """将上游生成的 VCF 及索引(.tbi/.csi)集中归档到统一目录，重名时自动附加时间戳绝不覆盖旧材料。"""
    archive_dir = get_vcf_archive_dir(runs_dir)
    base = _any_basename(preferred_filename or src_vcf)
    if not base.lower().endswith(".vcf.gz"):
        base = _sanitize_file_token(re.sub(r"\.vcf(?:\.gz)?$", "", base, flags=re.I), max_len=84) + ".vcf.gz"
    dest = os.path.join(archive_dir, base)
    if os.path.exists(dest):
        try:
            if os.path.samefile(src_vcf, dest):
                return os.path.abspath(dest)
        except OSError:
            pass
        stem = re.sub(r"\.vcf\.gz$", "", base, flags=re.IGNORECASE)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        cand = os.path.join(archive_dir, f"{stem}_{stamp}.vcf.gz")
        idx = 2
        while os.path.exists(cand):
            cand = os.path.join(archive_dir, f"{stem}_{stamp}_{idx}.vcf.gz")
            idx += 1
        dest = cand
    copy_vcf_atomic(src_vcf, dest)
    return os.path.abspath(dest)


def list_archived_vcfs(runs_dir: str) -> dict[str, Any]:
    """列出集中归档目录中保存的全部上游 VCF 文件（单文件异常隔离，防止坏文件拖垮整个目录扫描）。"""
    try:
        archive_dir = get_vcf_archive_dir(runs_dir)
    except OSError:
        archive_dir = os.path.abspath(os.path.join(runs_dir, "vcf_archive"))
        return {"archive_dir": archive_dir, "count": 0, "items": []}
    items: list[dict[str, Any]] = []
    try:
        names = os.listdir(archive_dir)
    except OSError:
        names = []
    for fn in names:
        if not fn.lower().endswith((".vcf.gz", ".vcf.bgz", ".vcf")):
            continue
        p = os.path.join(archive_dir, fn)
        try:
            if not os.path.isfile(p):
                continue
            st = os.stat(p)
            has_idx = os.path.isfile(p + ".tbi") or os.path.isfile(p + ".csi")
            items.append({
                "filename": fn,
                "path": os.path.abspath(p),
                "size_mb": round(st.st_size / (1024 ** 2), 2),
                "has_index": has_idx,
                "mtime": st.st_mtime,
                "updated_at": datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M:%S"),
            })
        except OSError:
            continue
    items.sort(key=lambda x: -x["mtime"])
    return {"archive_dir": archive_dir, "count": len(items), "items": items}


LARGE_GENOME_MINIBWA_THRESHOLD_MB = 1000


def estimate_reference_size_mb(ref_path: Optional[str]) -> float:
    """估算参考基因组未压缩体积（MB）；若本地文件不存在则返回 0.0。"""
    clean = (ref_path or "").strip().strip('"').strip("'")
    if not clean or not os.path.isfile(clean):
        return 0.0
    try:
        sz_mb = os.path.getsize(clean) / (1024.0 * 1024.0)
        if clean.lower().endswith((".gz", ".bgz")):
            sz_mb *= 3.2
        return sz_mb
    except OSError:
        return 0.0


def resolve_safe_aligner(
    aligner: Optional[str],
    ref_path: Optional[str],
    available_tools: Optional[dict[str, bool]] = None,
    force_aligner: bool = False,
) -> tuple[str, Optional[str]]:
    """根据参考基因组体量与已安装工具选择安全的序列比对器（>=1 Gb 自动切 bwa 防 OOM）。"""
    req_aln = (aligner or "auto").strip().lower()
    if req_aln not in ("auto", "minibwa", "bwa-mem2", "bwa"):
        raise ValueError("未知比对器")

    ref_mb = estimate_reference_size_mb(ref_path)

    def _has(tool: str) -> bool:
        if available_tools is None:
            return True
        return bool(available_tools.get(tool))

    if ref_mb >= LARGE_GENOME_MINIBWA_THRESHOLD_MB and not force_aligner:
        if req_aln in ("auto", "minibwa") and _has("bwa"):
            return (
                "bwa",
                f"检测到大型参考基因组（约 {ref_mb / 1024:.2f} GB ≥ 1.0 GB），已自动切换为内存全程恒定的 bwa mem，避免 minibwa 在 15 GB WSL2 环境下内存增长引发 OOM。",
            )

    if req_aln == "auto":
        for cand in ("minibwa", "bwa", "bwa-mem2"):
            if _has(cand):
                return cand, None
        return "minibwa", None

    return req_aln, None


def _open_maybe_gzip_text(path: str):
    """以文本模式打开普通或 gzip 压缩的 BED/GFF/GTF 文件。"""
    if str(path).lower().endswith((".gz", ".bgz")):
        return gzip.open(path, "rt", encoding="utf-8", errors="replace")
    return open(path, "r", encoding="utf-8", errors="replace")


def _read_fai_lengths(ref_path: Optional[str]) -> tuple[dict[str, int], dict[str, int]]:
    """读取 FASTA .fai 索引（若存在），返回 (chrom_lengths, chrom_order)。"""
    lengths: dict[str, int] = {}
    order: dict[str, int] = {}
    clean = (ref_path or "").strip()
    if not clean:
        return lengths, order
    fai = clean + ".fai"
    if not os.path.isfile(fai):
        return lengths, order
    try:
        with open(fai, "r", encoding="utf-8", errors="replace") as fh:
            for idx, ln in enumerate(fh):
                parts = ln.rstrip("\r\n").split("\t")
                if len(parts) >= 2 and parts[0]:
                    try:
                        lengths[parts[0]] = int(parts[1])
                        order[parts[0]] = idx
                    except ValueError:
                        continue
    except OSError:
        pass
    return lengths, order


def prepare_exome_target_bed(
    out_bed_path: str,
    ref_path: Optional[str] = None,
    gff_path: Optional[str] = None,
    user_bed_path: Optional[str] = None,
    padding: int = 200,
) -> dict[str, Any]:
    """构建规范化、排序合并后的外显子/靶向捕获 BED 文件。

    优先级：
    1. 用户提供的捕获探针 BED（直接规范化、按 .fai 裁剪并合并重叠区间）；
    2. 从 GFF3/GTF 自动提取 exon（无 exon 时回退 CDS）并上下游各外扩 padding bp。
    """
    pad = max(0, min(2000, int(padding)))
    chrom_lengths, chrom_order = _read_fai_lengths(ref_path)

    def _merge_intervals(raw_map: dict[str, list[tuple[int, int]]]) -> tuple[list[tuple[str, int, int]], int]:
        merged: list[tuple[str, int, int]] = []
        total_bp = 0
        sorted_chroms = sorted(
            raw_map.keys(),
            key=lambda c: (0, chrom_order[c]) if c in chrom_order else (1, c),
        )
        for chrom in sorted_chroms:
            ivs = sorted(raw_map[chrom])
            if not ivs:
                continue
            cur_s, cur_e = ivs[0]
            for s, e in ivs[1:]:
                if s <= cur_e:
                    if e > cur_e:
                        cur_e = e
                else:
                    merged.append((chrom, cur_s, cur_e))
                    total_bp += cur_e - cur_s
                    cur_s, cur_e = s, e
            merged.append((chrom, cur_s, cur_e))
            total_bp += cur_e - cur_s
        return merged, total_bp

    source = "none"
    raw_intervals: dict[str, list[tuple[int, int]]] = {}
    notice = ""

    clean_bed = (user_bed_path or "").strip().strip('"').strip("'")
    clean_gff = (gff_path or "").strip().strip('"').strip("'")

    if clean_bed and os.path.isfile(clean_bed):
        unfiltered: dict[str, list[tuple[int, int]]] = {}
        with _open_maybe_gzip_text(clean_bed) as fh:
            for ln in fh:
                s_ln = ln.strip()
                if not s_ln or s_ln.startswith(("#", "track ", "browser ")):
                    continue
                parts = s_ln.split("\t")
                if len(parts) < 3:
                    parts = s_ln.split()
                if len(parts) < 3:
                    continue
                chrom = parts[0].strip()
                try:
                    start = max(0, int(parts[1]))
                    end = int(parts[2])
                except ValueError:
                    continue
                if end <= start:
                    continue
                unfiltered.setdefault(chrom, []).append((start, end))
        if chrom_lengths:
            filtered: dict[str, list[tuple[int, int]]] = {}
            for chrom, ivs in unfiltered.items():
                clen = chrom_lengths.get(chrom)
                if clen is None:
                    continue
                for s, e in ivs:
                    ce = min(e, clen)
                    if ce > s:
                        filtered.setdefault(chrom, []).append((s, ce))
            if filtered:
                raw_intervals = filtered
            else:
                raw_intervals = unfiltered
                notice = "所选 BED 染色体命名与参考索引不完全一致，已保留原始 BED 并在运行时再次核对。"
        else:
            raw_intervals = unfiltered
        source = "user_bed"
    elif clean_gff and os.path.isfile(clean_gff):
        exon_map: dict[str, list[tuple[int, int]]] = {}
        cds_map: dict[str, list[tuple[int, int]]] = {}
        with _open_maybe_gzip_text(clean_gff) as fh:
            for ln in fh:
                if not ln or ln.startswith("#"):
                    continue
                parts = ln.rstrip("\r\n").split("\t")
                if len(parts) < 5:
                    continue
                ftype = parts[2].strip().lower()
                if ftype not in ("exon", "cds"):
                    continue
                chrom = parts[0].strip()
                try:
                    start_1 = int(parts[3])
                    end_1 = int(parts[4])
                except ValueError:
                    continue
                if end_1 < start_1:
                    start_1, end_1 = end_1, start_1
                s0 = max(0, start_1 - 1 - pad)
                e0 = end_1 + pad
                if chrom_lengths:
                    clen = chrom_lengths.get(chrom)
                    if clen is None:
                        continue
                    e0 = min(e0, clen)
                if e0 <= s0:
                    continue
                if ftype == "exon":
                    exon_map.setdefault(chrom, []).append((s0, e0))
                else:
                    cds_map.setdefault(chrom, []).append((s0, e0))
        if exon_map:
            raw_intervals = exon_map
            source = "gff_exon"
        elif cds_map:
            raw_intervals = cds_map
            source = "gff_cds"
    else:
        return {
            "bed_path": None,
            "source": "none",
            "n_intervals": 0,
            "target_bp": 0,
            "padding": pad,
            "notice": "外显子模式未检测到捕获 BED 或 GFF3/GTF 注释，将回退全基因组变异检出。",
        }

    merged, target_bp = _merge_intervals(raw_intervals)
    if not merged or target_bp <= 0:
        return {
            "bed_path": None,
            "source": source,
            "n_intervals": 0,
            "target_bp": 0,
            "padding": pad,
            "notice": "未能从所选 BED/GFF3 提取到有效靶区区间，将回退全基因组变异检出。",
        }

    os.makedirs(os.path.dirname(os.path.abspath(out_bed_path)), exist_ok=True)
    tmp_bed = out_bed_path + ".tmp"
    with open(tmp_bed, "w", encoding="utf-8", newline="\n") as out_fh:
        for chrom, s, e in merged:
            out_fh.write(f"{chrom}\t{s}\t{e}\n")
    os.replace(tmp_bed, out_bed_path)

    if not notice:
        mb = target_bp / 1_000_000.0
        if source == "user_bed":
            notice = f"已加载并合并捕获靶区 BED（{len(merged):,} 个区间，共 {mb:.2f} Mb）。"
        else:
            tag = "外显子 (exon)" if source == "gff_exon" else "编码区 (CDS)"
            notice = f"已从基因注释自动提取 {tag} ±{pad} bp 靶区（{len(merged):,} 个区间，共 {mb:.2f} Mb）。"
    return {
        "bed_path": os.path.abspath(out_bed_path),
        "source": source,
        "n_intervals": len(merged),
        "target_bp": target_bp,
        "padding": pad,
        "notice": notice,
    }


def generate_upstream_bundle(
    out_script_dir: str,
    cfg: dict[str, Any],
) -> dict[str, Any]:
    """
    根据图形界面表单参数，生成标准化、可复现、带断点续跑的上游处理脚本包：
    - run_upstream_bsa.sh（支持标准双样本 FASTQ、⚡复用已有 WT BAM 跳过 WT 比对、🧪无亲本单混池 vs Reference）
    - setup_bioenv.sh（Conda/Miniforge 一键装环境脚本）
    - environment_upstream.yml
    """
    os.makedirs(out_script_dir, exist_ok=True)
    data_type = "clean" if str(cfg.get("data_type", "raw")).lower() == "clean" else "raw"
    target_env = cfg.get("target_env", "wsl")
    remote_prefix = cfg.get("remote_prefix", "")
    mode = cfg.get("mode", "mutmap")
    aligner = cfg.get("aligner", "auto")
    eff_aligner, aligner_notice = resolve_safe_aligner(
        aligner,
        cfg.get("ref_path"),
        force_aligner=bool(cfg.get("force_aligner", False)),
    )
    if (
        target_env == "linux_server"
        and str(aligner or "").strip().lower() == "auto"
        and estimate_reference_size_mb(cfg.get("ref_path")) == 0.0
    ):
        eff_aligner = "auto"
    threads = max(0, min(256, int(cfg.get("threads", 0))))
    sort_mem = str(cfg.get("sort_mem") or "auto").strip().upper()
    if not re.fullmatch(r"AUTO|[1-9][0-9]{0,5}[MG]", sort_mem):
        raise ValueError("排序内存请填写 auto、512M 或 2G 等正整数值。")
    out_work_dir = cfg.get("out_dir") or os.path.join(out_script_dir, "upstream_output")
    raw_wt_bam = (cfg.get("wt_bam_path") or "").strip().strip('"').strip("'")
    single_bulk_vs_ref = bool(cfg.get("single_bulk_vs_ref", False)) and mode in ("mutmap", "compare")
    reuse_wt_bam = bool(raw_wt_bam) and not single_bulk_vs_ref
    active_s1_paths = (
        [p for p in (cfg.get("sample1_r1"), cfg.get("sample1_r2")) if p]
        if (not reuse_wt_bam and not single_bulk_vs_ref)
        else []
    )
    active_s2_paths = [p for p in (cfg.get("sample2_r1"), cfg.get("sample2_r2")) if p]

    parallel, parallel_notice = resolve_safe_parallel_samples(
        bool(cfg.get("parallel_samples", True)),
        active_s1_paths,
        active_s2_paths,
        work_dir=out_work_dir,
        target_env=target_env,
        force_parallel=bool(cfg.get("force_parallel_samples", False)),
    )

    use_native_fast_tmp = cfg.get("use_native_fast_tmp")
    if use_native_fast_tmp is None and target_env in ("wsl", "local_posix"):
        use_native_fast_tmp, _ = can_use_wsl_fast_tmp(
            active_s1_paths,
            active_s2_paths,
            distro=cfg.get("wsl_distro"),
            parallel_samples=parallel,
        )
    run_fastp = data_type == "raw" if cfg.get("run_fastp") is None else bool(cfg["run_fastp"])
    keep_clean = bool(cfg.get("keep_clean_fastq", False)) and run_fastp
    min_mq = int(cfg.get("min_mq", 40))
    min_bq = int(cfg.get("min_bq", 18))
    adjust_mq = int(cfg.get("adjust_mq", 50))
    skip_indels = bool(cfg.get("skip_indels", False))
    fastp_strict_order = bool(cfg.get("fastp_strict_order", False))
    use_wsl_ref_cache = bool(cfg.get("use_wsl_ref_cache", target_env == "wsl")) and target_env == "wsl"
    conda_env = str(cfg.get("conda_env", "mutmap")).strip() or "mutmap"
    capture_mode = "exome" if str(cfg.get("capture_mode", "wgs")).strip().lower() == "exome" else "wgs"
    target_padding = max(0, min(2000, int(cfg.get("target_padding", 200))))
    skip_markdup = bool(cfg.get("skip_markdup", False))
    raw_target_bed = (cfg.get("target_bed_path") or "").strip().strip('"').strip("'")
    mpileup_max_depth = 2000 if capture_mode == "exome" else 500
    exome_bed_info: dict[str, Any] = {"bed_path": None, "source": "", "notice": None}
    target_bed_mapped = ""
    if capture_mode == "exome":
        if target_env in ("wsl", "local_posix") or (raw_target_bed and os.path.isfile(raw_target_bed)) or (cfg.get("gff_path") and os.path.isfile(str(cfg.get("gff_path")))):
            merged_bed_win = os.path.join(out_work_dir, "ref", "exome_targets.merged.bed")
            exome_bed_info = prepare_exome_target_bed(
                out_bed_path=merged_bed_win,
                ref_path=cfg.get("ref_path"),
                gff_path=cfg.get("gff_path"),
                user_bed_path=raw_target_bed or None,
                padding=target_padding,
            )
            if exome_bed_info.get("bed_path"):
                target_bed_mapped = map_path_for_target(exome_bed_info["bed_path"], target_env, remote_prefix)
        elif raw_target_bed:
            target_bed_mapped = map_path_for_target(raw_target_bed, target_env, remote_prefix)
            exome_bed_info = {"bed_path": raw_target_bed, "source": "user_bed", "notice": f"使用指定靶区 BED：{raw_target_bed}"}

    if mode == "mutmap_plus":
        s1_label, s2_label = "wt_bulk", "mutant_bulk"
    elif mode == "compare":
        s1_label, s2_label = "wildtype", "material"
    else:
        s1_label, s2_label = "cultivar", "mutant_bulk"

    ref_p = map_path_for_target(cfg["ref_path"], target_env, remote_prefix)
    s1_r1 = map_path_for_target(cfg.get("sample1_r1") or "", target_env, remote_prefix) if (not reuse_wt_bam and not single_bulk_vs_ref) else ""
    s1_r2 = map_path_for_target(cfg.get("sample1_r2") or "", target_env, remote_prefix) if (not reuse_wt_bam and not single_bulk_vs_ref) else ""
    s1_bam_mapped = map_path_for_target(raw_wt_bam, target_env, remote_prefix) if reuse_wt_bam else ""
    s2_r1 = map_path_for_target(cfg["sample2_r1"], target_env, remote_prefix)
    s2_r2 = map_path_for_target(cfg["sample2_r2"], target_env, remote_prefix)

    out_work_mapped = map_path_for_target(out_work_dir, target_env, "" if target_env == "wsl" else "")
    if target_env == "linux_server":
        out_work_mapped = (cfg.get("remote_out_dir") or "./mutmap_upstream_out").strip()

    created_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    if single_bulk_vs_ref and mode == "compare":
        mode_header = "单材料直比参考基因组 (Material vs Reference)"
    elif single_bulk_vs_ref:
        mode_header = "无亲本单混池 MutMap (Mutant Bulk vs Reference)"
    elif reuse_wt_bam:
        mode_header = "极速复用野生型 BAM + F2 突变池（跳过 WT 比对）"
    elif mode == "mutmap_plus":
        mode_header = "MutMap+ / QTL-seq (双混池)"
    elif mode == "compare":
        mode_header = "材料 vs 野生型比较基因组"
    else:
        mode_header = "标准 MutMap (亲本 vs 突变池)"

    if data_type == "clean" and not run_fastp:
        pipeline_title = "SeqFree · 标准化 Clean Data 直连比对流水线（跳过 fastp，支持断点续跑）"
        data_desc = "Clean Data（跳过 fastp 去接头，直连参考基因组比对）"
        step_total = 4
        s_idx, s_aln, s_call, s_done = "[1/4]", "[2/4]", "[3/4]", "[4/4]"
    elif data_type == "clean" and run_fastp:
        pipeline_title = "SeqFree · 标准化 Clean Data（含 fastp 复检清洗）流水线"
        data_desc = "Clean Data（已开启 fastp 复检清洗，确保彻底无接头与低质量末端）"
        step_total = 5
        s_idx, s_aln, s_call, s_done = "[1/5]", "[3/5]", "[4/5]", "[5/5]"
    else:
        pipeline_title = "SeqFree · 标准化 Raw Data 上游处理流水线（支持断点续跑）"
        data_desc = "Raw Data（原始下机双端 FASTQ，启用 fastp 自动去接头与滑窗质控）" if run_fastp else "Raw Data（已手动关闭 fastp，直连参考基因组比对）"
        step_total = 5 if run_fastp else 4
        s_idx = "[1/5]" if run_fastp else "[1/4]"
        s_aln = "[3/5]" if run_fastp else "[2/4]"
        s_call = "[4/5]" if run_fastp else "[3/4]"
        s_done = "[5/5]" if run_fastp else "[4/4]"

    # Single-pass substitution prevents reinterpreting token-like text inside filenames.
    def quoted(value: str) -> str:
        if any(ch in value for ch in ("\x00", "\r", "\n")):
            raise ValueError("文件路径或环境名包含无效换行符或空字符。")
        return '"' + re.sub(r'([\\"$`])', r'\\\1', value) + '"'

    vcf_filename = derive_vcf_filename(cfg)
    allow_multiallelic = (mode == "compare") or bool(cfg.get("editing_targets"))
    s1_bam_stem = (
        derive_bam_stem(str(cfg.get("sample1_r1") or ""), str(cfg.get("ref_path") or ""), s1_label)
        if (not reuse_wt_bam and not single_bulk_vs_ref)
        else s1_label
    )
    s2_bam_stem = derive_bam_stem(str(cfg.get("sample2_r1") or ""), str(cfg.get("ref_path") or ""), s2_label)
    config = {
        "DATA_TYPE": data_type, "SORT_MEM": sort_mem, "CONDA_ENV": conda_env,
        "USE_NATIVE_FAST_TMP": str(bool(use_native_fast_tmp)).lower(),
        "WSL_TARGET": str(target_env == "wsl").lower(),
        "SINGLE_BULK_MODE": str(single_bulk_vs_ref).lower(),
        "RUN_FASTP": str(run_fastp).lower(), "KEEP_CLEAN": str(keep_clean).lower(),
        "FASTP_STRICT_ORDER": str(fastp_strict_order).lower(),
        "USE_WSL_REF_CACHE": str(use_wsl_ref_cache).lower(),
        "PARALLEL_SAMPLES": str(parallel).lower(), "ALIGNER": eff_aligner,
        "REF_FASTA": ref_p, "S1_NAME": s1_label, "S1_BAM_STEM": s1_bam_stem, "S1_R1": s1_r1, "S1_R2": s1_r2,
        "S1_REUSED_BAM": s1_bam_mapped, "S2_NAME": s2_label, "S2_BAM_STEM": s2_bam_stem, "S2_R1": s2_r1,
        "S2_R2": s2_r2, "OUT_DIR": out_work_mapped, "VCF_FILENAME": vcf_filename,
        "CAPTURE_MODE": capture_mode, "TARGET_BED": target_bed_mapped,
        "TARGET_BED_SOURCE": str(exome_bed_info.get("source") or ""),
        "SKIP_MARKDUP": str(skip_markdup).lower(),
        "ALLOW_MULTIALLELIC": str(allow_multiallelic).lower(),
    }
    settings = [f"{key}={quoted(value)}" for key, value in config.items()]
    settings.extend((f"REQ_THREADS={threads}", f"MIN_MQ={min_mq}", f"MIN_BQ={min_bq}",
                     f"ADJUST_MQ={adjust_mq}", "SKIP_INDELS=" + str(skip_indels).lower(),
                     f"MPILEUP_MAX_DEPTH={mpileup_max_depth}"))
    tokens = {
        "TITLE": pipeline_title, "CREATED": created_str, "DATA_DESC": data_desc,
        "MODE": mode_header, "CONFIG": "\n".join(settings),
        "STEP_INDEX": s_idx, "STEP_QC": f"[2/{step_total}]", "STEP_ALIGN": s_aln,
        "STEP_CALL": s_call, "STEP_DONE": s_done,
    }
    template = Path(__file__).with_name("upstream_fast.sh").read_text(encoding="utf-8")
    script_content = re.sub(r"@@@([A-Z_]+)@@@", lambda match: tokens[match[1]], template)

    run_sh_path = os.path.join(out_script_dir, "run_upstream_bsa.sh")
    setup_sh_path = os.path.join(out_script_dir, "setup_bioenv.sh")
    yml_path = os.path.join(out_script_dir, "environment_upstream.yml")

    # 强制使用 LF 换行符（\n），确保在 Linux / WSL2 中直接 bash 执行绝不报 \r 错误！
    with open(run_sh_path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(script_content)
    with open(setup_sh_path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(SETUP_BIOENV_SH)
    with open(yml_path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(ENVIRONMENT_UPSTREAM_YML)

    expected_vcf_win = os.path.join(out_work_dir, "vcf", vcf_filename)
    return {
        "data_type": data_type,
        "run_fastp": run_fastp,
        "keep_clean_fastq": keep_clean,
        "parallel_samples": parallel,
        "parallel_notice": parallel_notice,
        "effective_aligner": eff_aligner,
        "aligner_notice": aligner_notice,
        "capture_mode": capture_mode,
        "target_bed_path": exome_bed_info.get("bed_path"),
        "exome_notice": exome_bed_info.get("notice"),
        "skip_markdup": skip_markdup,
        "vcf_filename": vcf_filename,
        "s1_bam_filename": f"{s1_bam_stem}.markdup.bam",
        "s2_bam_filename": f"{s2_bam_stem}.markdup.bam",
        "script_dir": os.path.abspath(out_script_dir),
        "run_script_path": os.path.abspath(run_sh_path),
        "setup_script_path": os.path.abspath(setup_sh_path),
        "env_yml_path": os.path.abspath(yml_path),
        "expected_vcf_path": os.path.abspath(expected_vcf_win),
        "script_content": script_content,
        "setup_content": SETUP_BIOENV_SH,
        "wsl_run_command": f'wsl bash "{win_to_wsl_path(run_sh_path)}"',
        "linux_run_command": "bash run_upstream_bsa.sh",
    }
