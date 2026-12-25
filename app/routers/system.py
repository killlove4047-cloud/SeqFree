"""系统健康检查、硬件体检、WSL2/页面文件配置、本地目录与对话框路由。"""

from __future__ import annotations

import os
import platform
import sys

from fastapi import APIRouter, Body, HTTPException, Request

from app import __version__ as STUDIO_VERSION
from app.hardware_check import inspect_system_hardware
from app.models import (
    FileDialogRequest,
    MultiFileDialogRequest,
    OpenExplorerRequest,
)
from app.result_cache import clear_under
from app.result_organizer import resolve_runs_dir, save_runs_dir_config
from app.routers._shared import _ctx, _set_ctx
from app.runner import COMPARE_STAGES, PIPELINE_STAGES, TRANSGENE_STAGES
from app.ui_locale import LanguagePreference, write_language
from app.vcf_utils import ensure_demo_dataset
from app.win_dialog import (
    open_in_explorer,
    open_native_file_dialog,
    open_native_multi_file_dialog,
)

router = APIRouter(tags=["system"])


@router.post("/api/settings/ui-language")
def save_ui_language(preference: LanguagePreference, request: Request):
    origin = request.headers.get("origin")
    if origin and origin != str(request.base_url).rstrip("/"):
        raise HTTPException(status_code=403, detail="Local workspace only")
    try:
        write_language(_ctx("RUNS_DIR"), preference)
    except OSError as exc:
        raise HTTPException(status_code=503, detail="Cannot save UI language") from exc
    return {"language": preference.language}


@router.get("/api/health")
def api_health():
    mutmap_ver = "unknown"
    try:
        import mutmap
        mutmap_ver = getattr(mutmap, "__version__", "3.0.0")
    except Exception:
        pass
    return {
        "status": "ok",
        "studio_version": STUDIO_VERSION,
        "guide_pending": not os.path.exists(os.path.join(_ctx("RUNS_DIR"), ".guide-v2-done")),
        "mutmap_version": mutmap_ver,
        "python_version": platform.python_version(),
        "os": f"{platform.system()} {platform.release()}",
        "project_root": _ctx("PROJECT_ROOT"),
        "runs_dir": _ctx("RUNS_DIR"),
        "stages": PIPELINE_STAGES,
        "compare_stages": COMPARE_STAGES,
        "transgene_stages": TRANSGENE_STAGES,
    }


@router.post("/api/guide/seen")
def api_guide_seen():
    """Remember a skip or completion for this installation, even on a different local port."""
    try:
        with open(os.path.join(_ctx("RUNS_DIR"), ".guide-v2-done"), "a", encoding="ascii"):
            pass
    except OSError as exc:
        raise HTTPException(status_code=503, detail="无法保存使用向导状态") from exc
    return {"saved": True}


@router.get("/api/system/hardware")
def api_system_hardware():
    """实时检测本机 CPU、内存、WSL2 限额及各硬盘分区容量，并给出三档分析可行性与配置建议。"""
    try:
        rep = inspect_system_hardware(app_dir=_ctx("PROJECT_ROOT"))
        try:
            from app.wsl_memory_config import get_windows_pagefile_status, get_wsl_memory_status

            pf_st = get_windows_pagefile_status()
            rep["pagefile_status"] = pf_st
            ram_total = float((rep.get("ram") or {}).get("total_gb") or 0.0)
            wsl_st = get_wsl_memory_status(total_ram_gb=ram_total or None, pagefile_status=pf_st)
            rep["wsl_memory_status"] = wsl_st
            if sys.platform == "win32":
                recs = rep.setdefault("recommendations", [])
                pf_gb = pf_st.get("pagefile_gb")
                cfg_mem = wsl_st.get("configured_memory_gb")
                cfg_swap = wsl_st.get("configured_swap_gb")
                mem_desc = f"{cfg_mem:g} GB" if cfg_mem is not None else "未指定（默认约 50% 物理内存）"
                swap_desc = f"{cfg_swap:g} GB" if cfg_swap is not None else "默认"
                pf_desc = f"{float(pf_gb):.1f} GB" if pf_gb is not None else "未知"
                if pf_st.get("system_managed") and not pf_st.get("needs_enable"):
                    pf_desc = f"{pf_desc}（系统托管）"
                    pf_desc_en = f"{float(pf_gb):.1f} GB (System-Managed)" if pf_gb is not None else "Unknown"
                else:
                    pf_desc_en = f"{float(pf_gb):.1f} GB" if pf_gb is not None else "Unknown"
                if pf_st.get("needs_enable") or wsl_st.get("risk_level") in ("warn", "danger"):
                    lvl = "danger" if (wsl_st.get("risk_level") == "danger" or pf_st.get("needs_enable")) else "warn"
                    detail_parts = []
                    if wsl_st.get("risk_message"):
                        detail_parts.append(wsl_st["risk_message"])
                    elif pf_st.get("fixed_too_small") and pf_st.get("max_pagefile_gb") is not None:
                        detail_parts.append(
                            f"Windows 页面文件被手动固定偏小（当前 {pf_desc}，上限 {float(pf_st['max_pagefile_gb']):.1f} GB），大基因组比对易触发系统强制终止（Event ID 2004）。"
                            f"建议在首页顶部点击「开启页面文件（需授权）」切换为系统托管并重启电脑。"
                        )
                    elif pf_st.get("needs_enable"):
                        detail_parts.append(
                            f"Windows 页面文件当前仅 {pf_desc}，大基因组比对易触发系统强制终止（Event ID 2004）。"
                            f"建议在首页顶部点击「开启页面文件（需授权）」并重启电脑。"
                        )
                    detail_en_parts = []
                    if wsl_st.get("risk_message_en"):
                        detail_en_parts.append(wsl_st["risk_message_en"])
                    elif pf_st.get("fixed_too_small") and pf_st.get("max_pagefile_gb") is not None:
                        detail_en_parts.append(
                            f"Windows pagefile is manually capped too low ({pf_desc_en}, max {float(pf_st['max_pagefile_gb']):.1f} GB); switch to system-managed pagefile from the Home banner and restart."
                        )
                    elif pf_st.get("needs_enable"):
                        detail_en_parts.append(
                            f"Windows pagefile is only {pf_desc_en}; large alignments may hit OS OOM kills. Enable pagefile from the top Home banner and restart."
                        )
                    recs.insert(0, {
                        "level": lvl,
                        "title": f"WSL2 内存（{mem_desc} / Swap {swap_desc}）与 Windows 页面文件（{pf_desc}）需要关注",
                        "title_en": f"WSL2 Memory ({mem_desc} / Swap {swap_desc}) & Windows Pagefile ({pf_desc_en}) Need Attention",
                        "detail": " ".join(detail_parts),
                        "detail_en": " ".join(detail_en_parts),
                    })
                else:
                    recs.append({
                        "level": "ok",
                        "title": f"WSL2 内存（{mem_desc} / Swap {swap_desc}）与页面文件（{pf_desc}）配置健康",
                        "title_en": f"WSL2 Memory ({mem_desc} / Swap {swap_desc}) & Pagefile ({pf_desc_en}) Healthy",
                        "detail": f"配置文件：{wsl_st.get('config_path')}（已自动适配本机内存，无需手动调整）。",
                        "detail_en": f"Config: {wsl_st.get('config_path')} (properly matched to host RAM).",
                    })
        except Exception:
            rep["pagefile_status"] = {"is_windows": sys.platform == "win32", "needs_enable": False}
            rep["wsl_memory_status"] = {"is_windows": sys.platform == "win32", "risk_level": "ok"}
        return rep
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"本机硬件体检失败：{exc}") from exc


@router.post("/api/system/memory-health-check")
def api_system_memory_health_check():
    """按需体检 Windows WSL2 内存配置、swap 目录与页面文件状态（非 Windows 静默跳过）。"""
    try:
        from app.wsl_memory_config import run_windows_memory_health_check

        return run_windows_memory_health_check(
            auto_repair_wslconfig=True,
            auto_shutdown_if_repaired=True,
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"内存与环境体检失败：{exc}") from exc


@router.post("/api/system/wsl-memory/apply")
def api_system_wsl_memory_apply(request: Request):
    client_host = request.client.host if request.client else ""
    if (client_host not in ("127.0.0.1", "::1", "localhost")
            or request.headers.get("x-phenobsa-confirm") != "apply-wsl-memory"):
        raise HTTPException(status_code=403, detail="仅允许在本机工作台确认后调整 WSL2 内存配置。")
    try:
        from app.wsl_memory_config import apply_recommended_wsl_memory_config

        return apply_recommended_wsl_memory_config(auto_shutdown=True)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"调整 WSL2 内存配置失败：{exc}") from exc


@router.post("/api/system/pagefile/enable")
def api_system_pagefile_enable(request: Request):
    if (request.url.hostname not in {"127.0.0.1", "localhost", "::1"}
            or request.headers.get("origin") not in (None, f"{request.url.scheme}://{request.url.netloc}")
            or request.headers.get("x-phenobsa-confirm") != "enable-pagefile"):
        raise HTTPException(status_code=403, detail="请在本机工作台确认开启 Windows 页面文件。")
    try:
        from app.wsl_memory_config import enable_windows_pagefile_elevated

        return enable_windows_pagefile_elevated(runs_dir=_ctx("RUNS_DIR"))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/api/system/reboot-windows")
def api_system_reboot_windows(request: Request):
    if (request.url.hostname not in {"127.0.0.1", "localhost", "::1"}
            or request.headers.get("origin") not in (None, f"{request.url.scheme}://{request.url.netloc}")
            or request.headers.get("x-phenobsa-confirm") != "windows-restart"):
        raise HTTPException(status_code=403, detail="请在本机工作台确认重启 Windows。")
    try:
        from app.wsl_memory_config import reboot_windows_safely

        return reboot_windows_safely(delay_seconds=10)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/api/demo")
def api_demo():
    try:
        demos = ensure_demo_dataset(_ctx("SAMPLE_DIR"), _ctx("MUTMAP_EXAMPLE_DIR"))
        return {"demos": demos}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"准备示例数据失败：{exc}") from exc


@router.post("/api/dialog/open")
def api_dialog_open(req: FileDialogRequest):
    selected = open_native_file_dialog(kind=req.kind, initial_dir=req.initial_dir, language=req.language)
    return {"path": selected, "cancelled": selected is None}


@router.post("/api/dialog/open-multi")
def api_dialog_open_multi(req: MultiFileDialogRequest):
    paths = open_native_multi_file_dialog(initial_dir=req.initial_dir, title=req.title, language=req.language)
    return {"paths": paths, "cancelled": len(paths) == 0}


@router.post("/api/explorer/open")
def api_explorer_open(req: OpenExplorerRequest):
    target_path = str(req.path or "").strip()
    if target_path and not os.path.exists(target_path):
        try:
            gh = _ctx("genome_hub")
            cur_storage = gh.get_storage_dir() if gh is not None else ""
            if cur_storage and os.path.normcase(os.path.abspath(target_path)) == os.path.normcase(os.path.abspath(cur_storage)):
                target_path = gh.ensure_storage_dir_exists()
        except Exception:
            pass
    ok = open_in_explorer(target_path)
    if not ok:
        raise HTTPException(status_code=400, detail="无法打开指定路径，请确认文件或目录存在。")
    return {"ok": True}


@router.get("/api/settings/runs-dir")
def api_get_runs_dir():
    try:
        info = resolve_runs_dir(_ctx("PROJECT_ROOT"))
        info["active_runs_dir"] = _ctx("RUNS_DIR")
        return info
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"读取默认结果目录设置失败：{exc}") from exc



@router.post("/api/settings/runs-dir")
def api_set_runs_dir(payload: dict = Body(default={})):
    custom_dir = str((payload or {}).get("runs_dir") or "").strip()
    try:
        info = save_runs_dir_config(_ctx("PROJECT_ROOT"), custom_dir)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    new_dir = info["effective_dir"]
    installer_busy = False
    try:
        installer_busy = (_ctx("wsl_installer").get_status() or {}).get("state") == "running"
    except Exception:
        installer_busy = False
    cur_runs = _ctx("RUNS_DIR")
    same_dir = os.path.normcase(new_dir) == os.path.normcase(cur_runs)
    if not same_dir and not installer_busy and _ctx("job_manager").rebind_runs_dir(new_dir):
        old_runs_dir = cur_runs
        clear_under(old_runs_dir)
        _set_ctx("RUNS_DIR", new_dir)
        runs_static = _ctx("_runs_static")
        runs_static.directory = new_dir
        runs_static.all_directories = [new_dir]
        gh = _ctx("genome_hub")
        if hasattr(gh, "rebind_runs_dir"):
            gh.rebind_runs_dir(new_dir)
        elif hasattr(gh, "runs_dir"):
            gh.runs_dir = new_dir
        wi = _ctx("wsl_installer")
        if hasattr(wi, "runs_dir"):
            wi.runs_dir = new_dir
        pkb = _ctx("phenotype_kb")
        if hasattr(pkb, "rebind_runs_dir"):
            pkb.rebind_runs_dir(new_dir)
        try:
            from app.protein_annotator import rebind_protein_cache_dir

            rebind_protein_cache_dir(new_dir)
        except Exception:
            pass
        info["applied_immediately"] = True
    else:
        info["applied_immediately"] = same_dir
        if not same_dir:
            info["message"] = "已保存默认结果目录；当前有分析或环境配置任务正在运行，待完成后重启软件即可切换生效。"
    info["active_runs_dir"] = _ctx("RUNS_DIR")
    return info
