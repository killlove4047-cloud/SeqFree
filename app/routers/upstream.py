"""上游 FASTQ 比对环境检测、WSL2 自动装机、缓存与上游流程调度路由。"""

from __future__ import annotations

import os
import sys
from typing import Optional
from urllib.parse import quote, urlsplit

from fastapi import APIRouter, HTTPException, Request

from app.models import (
    FastqDetectTypeRequest,
    FastqInspectRequest,
    UpstreamConfigRequest,
    VcfArchiveDirRequest,
)
from app.routers._shared import _ctx, _submit_once
from app.upstream_pipeline import (
    _extract_clean_sample_token,
    choose_upstream_work_dir,
    detect_fastq_data_type,
    detect_upstream_env,
    discover_reusable_wt_bams,
    generate_upstream_bundle,
    inspect_fastq_pair,
    list_archived_vcfs,
    list_available_work_drives,
    resolve_safe_aligner,
    set_vcf_archive_dir,
)
from app.wsl_installer import probe_bios_virtualization, reboot_to_uefi_bios

router = APIRouter(tags=["upstream"])


@router.get("/api/upstream/env")
def api_upstream_env(conda_env: str = "mutmap", force: bool = False):
    return {**detect_upstream_env(conda_env=conda_env, force_refresh=force), "is_windows": sys.platform == "win32"}


@router.get("/api/upstream/reusable-bams")
def api_upstream_reusable_bams():
    """自动扫描本机历史任务与工作盘中已比对去重的野生型 BAM 文件，供一键复用提速。"""
    try:
        return {"bams": discover_reusable_wt_bams(_ctx("RUNS_DIR"))}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"扫描可复用野生型 BAM 失败：{exc}") from exc


@router.get("/api/upstream/drives")
def api_upstream_drives():
    """返回本机所有可用硬盘分区及剩余空间，以及自动模式默认选用的盘符。"""
    try:
        return list_available_work_drives(_ctx("RUNS_DIR"))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"检测本机可用工作盘失败：{exc}") from exc


@router.get("/api/upstream/cache")
def api_upstream_cache():
    """统计各盘 MutMapStudio_Work 工作盘缓存占用（运行中 / 已完成 / 已删除任务残留）。"""
    try:
        return _ctx("job_manager").inspect_work_drive_cache()
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"扫描工作盘缓存失败：{exc}") from exc


@router.post("/api/upstream/cache/clean")
def api_upstream_cache_clean(include_completed: bool = False):
    """清理工作盘缓存：默认只清已删除任务的残留，可选连同已完成任务；绝不触碰运行中任务。"""
    return _ctx("job_manager").clean_work_drive_cache(include_completed=include_completed)


@router.get("/api/upstream/vcf-archive")
def api_upstream_vcf_archive():
    """列出上游比对集中保存目录中的全部材料 VCF 文件及目录路径。"""
    try:
        return list_archived_vcfs(_ctx("RUNS_DIR"))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"扫描上游 VCF 归档目录失败：{exc}") from exc


@router.post("/api/upstream/vcf-archive/dir")
def api_set_upstream_vcf_archive_dir(req: VcfArchiveDirRequest):
    """自定义多材料上游比对生成 VCF 的集中保存目录。"""
    try:
        new_dir = set_vcf_archive_dir(_ctx("RUNS_DIR"), req.archive_dir)
        res = list_archived_vcfs(_ctx("RUNS_DIR"))
        res["archive_dir"] = new_dir
        return res
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"设置 VCF 保存目录失败：{exc}") from exc


@router.get("/api/upstream/setup/status")
def api_upstream_setup_status():
    return _ctx("wsl_installer").get_status()


@router.post("/api/upstream/setup/start")
def api_upstream_setup_start(conda_env: str = "mutmap", install_drive: Optional[str] = None):
    return _ctx("wsl_installer").start(conda_env=conda_env, install_drive=install_drive)


@router.post("/api/upstream/setup/auto-start")
def api_upstream_setup_auto_start(
    request: Request,
    conda_env: str = "mutmap",
    install_drive: Optional[str] = None,
):
    # Restrict this action to the local desktop workbench. Some embedded
    # browsers omit Origin on same-origin POSTs, so validate it when present.
    local_hosts = {"127.0.0.1", "localhost", "::1"}
    origin = request.headers.get("origin")
    origin_ok = True
    if origin:
        try:
            parsed = urlsplit(origin)
            origin_ok = (
                parsed.scheme == request.url.scheme
                and parsed.hostname in local_hosts
                and parsed.port == request.url.port
            )
        except Exception:
            origin_ok = False
    if (
        request.url.hostname not in local_hosts
        or not origin_ok
        or request.headers.get("x-phenobsa-startup") != "first-run-setup"
    ):
        raise HTTPException(status_code=403, detail="Local workbench startup only")
    return _ctx("wsl_installer").start(conda_env=conda_env, install_drive=install_drive, automatic=True)


@router.post("/api/upstream/setup/cancel")
def api_upstream_setup_cancel():
    return _ctx("wsl_installer").cancel()


@router.get("/api/upstream/setup/bios-check")
def api_upstream_setup_bios_check():
    return probe_bios_virtualization()


@router.post("/api/upstream/setup/reboot-bios")
def api_upstream_setup_reboot_bios(request: Request):
    # Only the confirmation button in this local workbench may request the UEFI restart.
    if (request.url.hostname not in {"127.0.0.1", "localhost", "::1"}
            or request.headers.get("origin") != f"{request.url.scheme}://{request.url.netloc}"
            or request.headers.get("x-phenobsa-confirm") != "uefi-restart"):
        raise HTTPException(status_code=403, detail="请在本机工作台确认是否重启进入 UEFI。")
    if _ctx("wsl_installer").get_status().get("state") != "bios_required":
        raise HTTPException(status_code=409, detail="当前无需进入 UEFI，请重新检测环境。")
    try:
        return reboot_to_uefi_bios(delay_seconds=5)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/api/upstream/demo")
def api_upstream_demo():
    """返回官方自带的成对 FASTQ 示例（同时供 Raw Data 与 Clean Data 演示体验）。"""
    c_r1 = os.path.join(_ctx("MUTMAP_EXAMPLE_DIR"), "mutmap_cultivar.1.fastq.gz")
    c_r2 = os.path.join(_ctx("MUTMAP_EXAMPLE_DIR"), "mutmap_cultivar.2.fastq.gz")
    b_r1 = os.path.join(_ctx("MUTMAP_EXAMPLE_DIR"), "mutmap_bulk.1.fastq.gz")
    b_r2 = os.path.join(_ctx("MUTMAP_EXAMPLE_DIR"), "mutmap_bulk.2.fastq.gz")
    ref = os.path.join(_ctx("MUTMAP_EXAMPLE_DIR"), "mutmap_ref.fasta")
    gff = os.path.join(_ctx("MUTMAP_EXAMPLE_DIR"), "mutmap_genes.gff3")
    available = all(os.path.isfile(p) for p in (c_r1, c_r2, b_r1, b_r2, ref))
    base_demo = {
        "name": "官方 Raw Data 示例 (Cultivar vs Bulk PE100)",
        "data_type": "raw",
        "mode": "mutmap",
        "ref_path": ref if os.path.isfile(ref) else "",
        "gff_path": gff if os.path.isfile(gff) else "",
        "sample1_r1": c_r1 if os.path.isfile(c_r1) else "",
        "sample1_r2": c_r2 if os.path.isfile(c_r2) else "",
        "sample2_r1": b_r1 if os.path.isfile(b_r1) else "",
        "sample2_r2": b_r2 if os.path.isfile(b_r2) else "",
        "n_bulk": 20,
    }
    clean_demo = dict(
        base_demo,
        name="官方 Clean Data 直连示例 (Cultivar vs Bulk PE100)",
        data_type="clean",
    )
    return {
        "available": available,
        "demo": base_demo,
        "clean_demo": clean_demo,
    }


@router.post("/api/upstream/inspect-fastq")
def api_inspect_fastq(req: FastqInspectRequest):
    r1 = req.r1_path.strip().strip('"').strip("'")
    r2 = req.r2_path.strip().strip('"').strip("'")
    try:
        return inspect_fastq_pair(r1, r2, data_type=req.data_type)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"FASTQ 体检失败：{exc}") from exc


@router.post("/api/upstream/detect-data-type")
def api_detect_fastq_data_type(req: FastqDetectTypeRequest):
    """快速抽检一组或多组双端 FASTQ，自动判定 Clean Data vs Raw Data。"""
    try:
        clean_pairs = [
            (str(pair[0]), str(pair[1]))
            for pair in (req.pairs or [])
            if isinstance(pair, (list, tuple)) and len(pair) >= 2
        ]
        return detect_fastq_data_type(clean_pairs)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"FASTQ 类型自动识别失败：{exc}") from exc


@router.post("/api/upstream/generate")
def api_generate_upstream(req: UpstreamConfigRequest):
    from datetime import datetime
    import re as _re
    from app.runner import _combine_species_and_sample, derive_species_folder_token

    default_tag = "cleandata_bsa" if req.data_type == "clean" else "rawdata_bsa"
    mutant_tag = _extract_clean_sample_token(req.sample2_r1, max_len=40) if req.sample2_r1 else ""
    safe_tag = _re.sub(r"[^A-Za-z0-9_\u4e00-\u9fa5-]+", "_", (req.name or "").strip())[:36] or default_tag
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    cfg_dict = req.model_dump()
    species_tag = derive_species_folder_token(cfg_dict)
    prefix = _combine_species_and_sample(species_tag, mutant_tag or safe_tag)
    folder_name = f"{prefix}_{stamp}"
    script_dir = os.path.join(_ctx("RUNS_DIR"), "upstream_scripts", folder_name)
    try:
        if sys.platform != "win32" and cfg_dict.get("target_env") == "wsl":
            cfg_dict["target_env"] = "local_posix"
        if cfg_dict.get("target_env") == "wsl" and req.work_drive:
            chosen_dir, _ = choose_upstream_work_dir(
                default_work_dir=os.path.join(script_dir, "work"),
                job_id=folder_name,
                preferred_drive=req.work_drive,
            )
            cfg_dict["out_dir"] = chosen_dir
        bundle = generate_upstream_bundle(script_dir, cfg_dict)
        folder_q = quote(folder_name, safe="-._~")
        bundle["run_script_url"] = f"/runs/upstream_scripts/{folder_q}/run_upstream_bsa.sh"
        bundle["setup_script_url"] = f"/runs/upstream_scripts/{folder_q}/setup_bioenv.sh"
        bundle["env_yml_url"] = f"/runs/upstream_scripts/{folder_q}/environment_upstream.yml"
        return bundle
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"生成上游脚本失败：{exc}") from exc


@router.post("/api/upstream/run-wsl")
def api_run_upstream_wsl(req: UpstreamConfigRequest):
    env_info = detect_upstream_env(conda_env=req.conda_env)
    if not env_info.get("can_run_wsl"):
        # 若命中了极少数冷启动抖动，再强制复检一次避免误拦截
        env_info = detect_upstream_env(conda_env=req.conda_env, force_refresh=True, max_attempts=3)
    if not env_info.get("can_run_wsl"):
        if sys.platform != "win32":
            detail = (
                "本机尚未检测到完整的上游生信工具链（需要比对器 + samtools + bcftools + tabix）。"
                "请先双击目录中的「安装上游生信工具_macOS.command」（或通过 conda/brew 安装），完成后点击「重新检测」。"
            )
        else:
            reason = (
                f"已检测到 WSL2 ({env_info.get('default_distro')})，但缺少 samtools / bcftools / 比对器"
                if env_info.get("wsl_ready")
                else "未能连接到本机 WSL2 发行版（请确认 WSL2 已安装且未处于系统更新挂起状态）"
            )
            detail = f"本机尚未检测到完整的 WSL2 与上游生信工具链（{reason}）。请先点击“一键自动配置本机环境”或“生成上游流程脚本包”。"
        raise HTTPException(status_code=400, detail=detail)
    tools = env_info.get("tools") or {}
    need_qc = req.data_type == "raw" if req.run_fastp is None else req.run_fastp
    eff_aligner, aligner_notice = resolve_safe_aligner(
        req.aligner,
        req.ref_path,
        available_tools=tools,
        force_aligner=bool(getattr(req, "force_aligner", False)),
    )
    missing = [name for name in [eff_aligner, "samtools", "bcftools", "tabix"] if not tools.get(name)]
    if need_qc and not tools.get("fastp"):
        missing.append("fastp")
    if missing:
        raise HTTPException(status_code=400, detail="本次任务缺少工具 " + ", ".join(missing) + "，请补齐环境或在工作台选择已安装的比对器。")
    wt_bam_clean = (req.wt_bam_path or "").strip().strip('"').strip("'") or None
    is_single_bulk = bool(req.single_bulk_vs_ref) and req.mode in ("mutmap", "compare")
    required_files = [
        ("参考基因组 FASTA", req.ref_path),
        ("基因注释 GFF3/GTF", req.gff_path),
        ("突变体池 R1 FASTQ", req.sample2_r1),
        ("突变体池 R2 FASTQ", req.sample2_r2),
    ]
    if is_single_bulk:
        pass
    elif wt_bam_clean:
        required_files.append(("复用的野生型 BAM", wt_bam_clean))
    else:
        required_files.extend([
            ("样本 1 R1 FASTQ", req.sample1_r1),
            ("样本 1 R2 FASTQ", req.sample1_r2),
        ])
    cfg = req.model_dump()
    seen_paths = {}
    for label, p in required_files:
        clean_p = (p or "").strip().strip('"').strip("'")
        if not clean_p or not os.path.isfile(clean_p):
            raise HTTPException(status_code=400, detail=f"{label} 文件不存在：{clean_p or '未指定'}")
        try:
            if os.path.getsize(clean_p) == 0:
                raise HTTPException(status_code=400, detail=f"{label} 是空文件，请重新选择。")
        except OSError as exc:
            raise HTTPException(status_code=400, detail=f"无法读取 {label}。{exc}") from exc
        key = os.path.normcase(os.path.realpath(clean_p))
        if key in seen_paths:
            raise HTTPException(status_code=400, detail=f"{seen_paths[key]} 和 {label} 选择了同一个文件，请重新核对。")
        seen_paths[key] = label
    for field in ("ref_path", "gff_path", "sample1_r1", "sample1_r2", "sample2_r1", "sample2_r2"):
        if cfg.get(field):
            cfg[field] = cfg[field].strip().strip('"').strip("'")
    cfg["aligner"] = eff_aligner
    cfg["run_fastp"] = need_qc
    cfg["wt_bam_path"] = wt_bam_clean if not is_single_bulk else None
    cfg["single_bulk_vs_ref"] = is_single_bulk
    if req.include_indel is None:
        cfg["include_indel"] = (not bool(req.skip_indels)) if req.mode == "compare" else False
    else:
        cfg["include_indel"] = bool(req.include_indel) and (not bool(req.skip_indels))
    if req.mode == "compare" and is_single_bulk:
        cfg["compare_input_mode"] = "single_vcf_vs_ref"
        cfg["ems_only"] = False
    cfg["job_type"] = "fastq_wsl"
    cfg["vcf_path"] = os.path.basename(cfg["sample2_r1"])
    cfg["wsl_distro"] = req.wsl_distro or env_info.get("default_distro")
    cfg["auto_params"] = True
    cfg["html_report"] = True
    job = _submit_once(cfg)
    return {"job": job, "aligner_notice": aligner_notice}

