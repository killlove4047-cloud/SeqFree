"""Windows WSLg RemoteApp 核心组件 rdclientax.dll 损坏检测与自动修复模块。

背景：
    WSL2 的图形子系统 WSLg 后台启动时会通过 msrdc.exe / RemoteApp 调用 rdclientax.dll。
    若该 DLL 文件损坏或丢失，Windows 会反复弹出「错误的映像 / 损坏的 DLL」提示框。
    SeqFree 的生信分析流程纯命令行运行，完全不依赖 WSLg 图形界面。

策略（无弹窗、零误报、先止血再修复）：
    1. 检测 %ProgramFiles%\\WSL\\rdclientax.dll（及 msrdc.exe 同目录完整性）与
       %SystemRoot%\\System32\\rdclientax.dll 的 PE 头结构与数字签名；
    2. 一旦确证损坏，立即在 %USERPROFILE%\\.wslconfig 中写入 guiApplications=false 禁用 WSLg 弹框；
    3. 按损坏位置自动执行官方修复：
       - WSL 目录：wsl --update --web-download（失败回退 wsl --update）
       - System32：单次 UAC 提权执行 sfc /scanfile（仍异常则补跑 DISM RestoreHealth + 再次 sfc）
    4. 结果写入 runs/wslg_rdclientax_health.json，相同指纹命中缓存时不重复耗时检测或反复弹窗。
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import time
from typing import Any, Optional

from app.wsl_memory_config import ensure_wslconfig_disable_gui_apps

HEALTH_CACHE_FILENAME = "wslg_rdclientax_health.json"
_VALID_PE_MACHINES = frozenset({0x8664, 0xAA64, 0x014C})  # AMD64 / ARM64 / x86
_CORRUPT_MSG_HINTS = ("corrupt", "bad image", "invalid", "malformed", "损坏", "无效", "tamper")


def validate_pe_file(path: str, min_bytes: int = 65536) -> tuple[bool, str]:
    """纯 Python 校验 DLL 是否具备合法且未截断的 PE 文件头与节表结构。"""
    try:
        if not os.path.isfile(path):
            return False, "missing"
        size = os.path.getsize(path)
        if size < min_bytes:
            return False, f"too_small:{size}"
        with open(path, "rb") as fh:
            dos_hdr = fh.read(64)
            if len(dos_hdr) < 64 or dos_hdr[:2] != b"MZ":
                return False, "bad_dos_header"
            e_lfanew = struct.unpack_from("<I", dos_hdr, 0x3C)[0]
            if e_lfanew < 64 or e_lfanew + 24 > size:
                return False, "bad_pe_offset"
            fh.seek(e_lfanew)
            pe_hdr = fh.read(24)
            if len(pe_hdr) < 24 or pe_hdr[:4] != b"PE\x00\x00":
                return False, "bad_pe_signature"
            machine, num_sections, _ts, _sym_ptr, _num_sym, opt_hdr_size, _chars = struct.unpack_from(
                "<HHIIIHH", pe_hdr, 4
            )
            if machine not in _VALID_PE_MACHINES:
                return False, f"unexpected_machine:0x{machine:04x}"
            if num_sections == 0 or num_sections > 96:
                return False, f"bad_section_count:{num_sections}"
            sec_table_end = e_lfanew + 24 + opt_hdr_size + num_sections * 40
            if sec_table_end > size:
                return False, "truncated_section_table"
            fh.seek(e_lfanew + 24 + opt_hdr_size)
            sec_bytes = fh.read(num_sections * 40)
            if len(sec_bytes) < num_sections * 40:
                return False, "short_section_read"
            for i in range(num_sections):
                raw_size, raw_ptr = struct.unpack_from("<II", sec_bytes, i * 40 + 16)
                if raw_size > 0 and raw_ptr + raw_size > size:
                    return False, f"section_out_of_bounds:{i}"
        return True, "ok"
    except OSError as exc:
        return False, f"io_error:{exc}"


def verify_authenticode_signature(path: str, timeout_sec: float = 12.0) -> dict[str, Any]:
    """通过 PowerShell Get-AuthenticodeSignature 校验 DLL 数字签名状态（无窗口）。"""
    if sys.platform != "win32":
        return {"status": "Skipped", "status_message": "non_windows", "subject": ""}
    esc = path.replace("'", "''")
    ps_cmd = (
        "$ErrorActionPreference='SilentlyContinue'; "
        "[Console]::OutputEncoding=[System.Text.Encoding]::UTF8; "
        f"$s = Get-AuthenticodeSignature -LiteralPath '{esc}'; "
        "if ($null -eq $s) { Write-Output '{\"status\":\"Unavailable\",\"status_message\":\"\",\"subject\":\"\"}' } "
        "else { $o = @{ status=[string]$s.Status; status_message=[string]$s.StatusMessage; "
        "subject=if($s.SignerCertificate){[string]$s.SignerCertificate.Subject}else{''} }; "
        "$o | ConvertTo-Json -Compress }"
    )
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps_cmd],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=timeout_sec,
            creationflags=creationflags,
        )
        out = (proc.stdout or b"").decode("utf-8", errors="replace").strip()
        if out.startswith("{"):
            data = json.loads(out)
            return {
                "status": str(data.get("status") or "Unavailable"),
                "status_message": str(data.get("status_message") or ""),
                "subject": str(data.get("subject") or ""),
            }
    except Exception as exc:
        return {"status": "Unavailable", "status_message": str(exc), "subject": ""}
    return {"status": "Unavailable", "status_message": "", "subject": ""}


def _build_fingerprint(targets: list[dict[str, Any]]) -> str:
    raw = json.dumps(
        [
            (t.get("kind"), t.get("path"), t.get("exists"), t.get("size"), int(t.get("mtime") or 0), t.get("msrdc_exists"))
            for t in targets
        ],
        ensure_ascii=False,
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def inspect_rdclientax_dll(
    program_files: Optional[str] = None,
    system_root: Optional[str] = None,
    *,
    check_signature: bool = True,
) -> dict[str, Any]:
    """检测 WSLg / System32 两处 rdclientax.dll 的完整性与签名状态。"""
    prog_dir = program_files if program_files is not None else (os.environ.get("ProgramFiles") or r"C:\Program Files")
    sys_dir = system_root if system_root is not None else (os.environ.get("SystemRoot") or os.environ.get("WINDIR") or r"C:\Windows")

    wsl_dir = os.path.join(prog_dir, "WSL")
    candidates = [
        ("wsl_dir", os.path.join(wsl_dir, "rdclientax.dll"), os.path.isfile(os.path.join(wsl_dir, "msrdc.exe"))),
        ("system32", os.path.join(sys_dir, "System32", "rdclientax.dll"), False),
    ]

    targets: list[dict[str, Any]] = []
    corrupted_targets: list[dict[str, Any]] = []
    any_relevant = False

    for kind, dll_path, msrdc_exists in candidates:
        exists = os.path.isfile(dll_path)
        size = 0
        mtime = 0.0
        if exists:
            any_relevant = True
            try:
                st = os.stat(dll_path)
                size = st.st_size
                mtime = st.st_mtime
            except OSError:
                pass
        elif kind == "wsl_dir" and msrdc_exists:
            any_relevant = True

        item: dict[str, Any] = {
            "kind": kind,
            "path": dll_path,
            "exists": exists,
            "msrdc_exists": msrdc_exists,
            "size": size,
            "mtime": mtime,
            "pe_ok": None,
            "pe_reason": "",
            "sig_status": "",
            "sig_message": "",
            "corrupted": False,
            "reason": "",
        }

        if not exists:
            if kind == "wsl_dir" and msrdc_exists:
                item["corrupted"] = True
                item["reason"] = "wsl_rdclientax_missing"
        else:
            pe_ok, pe_reason = validate_pe_file(dll_path)
            item["pe_ok"] = pe_ok
            item["pe_reason"] = pe_reason
            if not pe_ok:
                item["corrupted"] = True
                item["reason"] = f"pe_invalid:{pe_reason}"
            elif check_signature:
                sig = verify_authenticode_signature(dll_path)
                sig_status = sig.get("status") or ""
                sig_msg = sig.get("status_message") or ""
                item["sig_status"] = sig_status
                item["sig_message"] = sig_msg
                low_msg = sig_msg.lower()
                if sig_status in ("HashMismatch", "NotSigned"):
                    item["corrupted"] = True
                    item["reason"] = f"sig_{sig_status.lower()}"
                elif sig_status == "UnknownError" and any(h in low_msg for h in _CORRUPT_MSG_HINTS):
                    item["corrupted"] = True
                    item["reason"] = f"sig_corrupt:{sig_msg[:120]}"

        targets.append(item)
        if item["corrupted"]:
            corrupted_targets.append(item)

    if corrupted_targets:
        status = "corrupted"
        desc = "; ".join(f"{t['kind']}({t['reason']})" for t in corrupted_targets)
        summary = f"检测到 rdclientax.dll 异常：{desc}"
    elif not any_relevant:
        status = "not_applicable"
        summary = "未检测到 WSLg rdclientax.dll（旧版 WSL 或尚未安装 WSLg），无需修复。"
    else:
        status = "healthy"
        summary = "WSLg rdclientax.dll 完整性与签名检测正常。"

    return {
        "status": status,
        "targets": targets,
        "corrupted_targets": corrupted_targets,
        "fingerprint": _build_fingerprint(targets),
        "summary": summary,
    }


def _run_hidden(cmd: list[str], timeout_sec: int = 300) -> int:
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        proc = subprocess.run(
            cmd,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=timeout_sec,
            creationflags=creationflags,
        )
        return int(proc.returncode)
    except Exception:
        return -1


def repair_rdclientax_dll(
    inspect_res: dict[str, Any],
    *,
    config_path: Optional[str] = None,
    program_files: Optional[str] = None,
    system_root: Optional[str] = None,
) -> dict[str, Any]:
    """针对已确证的 rdclientax.dll 损坏执行「先禁用 WSLg 防弹框 + 官方组件修复 + 复检」。"""
    actions: list[str] = []
    # 第 1 步：零管理员权限止血，禁止 WSLg 后台拉起损坏的 RemoteApp 组件弹框
    gui_res = ensure_wslconfig_disable_gui_apps(config_path=config_path, force=True)
    if gui_res.get("changed") or gui_res.get("action") == "already_disabled":
        actions.append("wslconfig_gui_disabled")
    wslg_disabled = gui_res.get("changed") or gui_res.get("action") == "already_disabled"

    corrupted_kinds = {t.get("kind") for t in (inspect_res.get("corrupted_targets") or [])}
    wsl_exe = shutil.which("wsl") or "wsl"

    # 第 2 步：按损坏位置触发官方修复
    if "wsl_dir" in corrupted_kinds:
        rc = _run_hidden([wsl_exe, "--update", "--web-download"], timeout_sec=300)
        actions.append(f"wsl_update_web_download:rc={rc}")
        if rc != 0:
            rc2 = _run_hidden([wsl_exe, "--update"], timeout_sec=300)
            actions.append(f"wsl_update:rc={rc2}")

    if "system32" in corrupted_kinds:
        sys_dll = next(
            (t.get("path") for t in (inspect_res.get("corrupted_targets") or []) if t.get("kind") == "system32"),
            os.path.join(os.environ.get("SystemRoot") or r"C:\Windows", "System32", "rdclientax.dll"),
        )
        esc_dll = str(sys_dll).replace("'", "''")
        ps_sfc = (
            f"$p = Start-Process sfc.exe -Verb RunAs -Wait -PassThru "
            f"-ArgumentList '/scanfile=\"{esc_dll}\"'; exit $p.ExitCode"
        )
        rc_sfc = _run_hidden(["powershell", "-NoProfile", "-Command", ps_sfc], timeout_sec=300)
        actions.append(f"sfc_scanfile:rc={rc_sfc}")

        mid_check = inspect_rdclientax_dll(program_files=program_files, system_root=system_root)
        if any(t.get("kind") == "system32" for t in mid_check.get("corrupted_targets") or []):
            ps_dism = (
                "$p = Start-Process DISM.exe -Verb RunAs -Wait -PassThru "
                "-ArgumentList '/Online','/Cleanup-Image','/RestoreHealth'; exit $p.ExitCode"
            )
            rc_dism = _run_hidden(["powershell", "-NoProfile", "-Command", ps_dism], timeout_sec=900)
            actions.append(f"dism_restorehealth:rc={rc_dism}")
            rc_sfc2 = _run_hidden(["powershell", "-NoProfile", "-Command", ps_sfc], timeout_sec=300)
            actions.append(f"sfc_scanfile_retry:rc={rc_sfc2}")

    # 第 3 步：复检修复结果
    post_check = inspect_rdclientax_dll(program_files=program_files, system_root=system_root)
    repaired = post_check.get("status") != "corrupted"
    if repaired:
        msg = "已自动修复 rdclientax.dll 并写入 guiApplications=false（彻底防止 WSLg 弹框）。"
    else:
        msg = (
            "检测到 rdclientax.dll 仍异常；已自动写入 guiApplications=false 阻止 WSLg 后台弹框，"
            "SeqFree 命令行生信分析可正常使用。"
        )
    return {
        "repaired": repaired,
        "wslg_disabled": wslg_disabled,
        "actions": actions,
        "post_check": post_check,
        "message": msg,
    }


def _write_json_atomic(path: str, payload: dict[str, Any]) -> None:
    parent = os.path.dirname(os.path.abspath(path))
    os.makedirs(parent, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(prefix=".wslg_health.", suffix=".tmp", dir=parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=2)
        os.replace(tmp_path, path)
    finally:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass


def check_and_repair_wslg_rdclientax(
    runs_dir: str,
    *,
    auto_repair: bool = True,
    force: bool = False,
    program_files: Optional[str] = None,
    system_root: Optional[str] = None,
    config_path: Optional[str] = None,
    platform_name: Optional[str] = None,
) -> dict[str, Any]:
    """首次运行 / 指纹变化时检测并自动修复 WSLg rdclientax.dll，带持久化缓存防重复弹窗。"""
    plat = platform_name or sys.platform
    if plat != "win32":
        return {"status": "skipped_non_windows", "cached": False, "repair": None, "summary": "非 Windows 平台，跳过。"}

    cache_path = os.path.join(runs_dir, HEALTH_CACHE_FILENAME)
    cached: Optional[dict[str, Any]] = None
    if not force and os.path.isfile(cache_path):
        try:
            with open(cache_path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            if isinstance(data, dict):
                cached = data
        except Exception:
            cached = None

    # 若缓存指纹与当前文件元数据一致且上次已处理完成，直接返回缓存（免去 PowerShell 签名检查开销）
    if cached and cached.get("fingerprint"):
        meta_check = inspect_rdclientax_dll(
            program_files=program_files,
            system_root=system_root,
            check_signature=False,
        )
        if meta_check.get("fingerprint") == cached.get("fingerprint") and meta_check.get("status") != "corrupted":
            return {**cached, "cached": True}

    inspect_res = inspect_rdclientax_dll(
        program_files=program_files,
        system_root=system_root,
        check_signature=True,
    )
    record: dict[str, Any] = {
        "checked_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "status": inspect_res["status"],
        "fingerprint": inspect_res["fingerprint"],
        "summary": inspect_res["summary"],
        "repair": None,
        "cached": False,
    }

    if inspect_res["status"] == "corrupted" and auto_repair:
        repair_res = repair_rdclientax_dll(
            inspect_res,
            config_path=config_path,
            program_files=program_files,
            system_root=system_root,
        )
        record["repair"] = repair_res
        record["status"] = "repaired" if repair_res.get("repaired") else "corrupted_mitigated"
        record["fingerprint"] = repair_res["post_check"]["fingerprint"]
        record["summary"] = repair_res["message"]

    try:
        _write_json_atomic(cache_path, record)
    except Exception:
        pass
    return record
