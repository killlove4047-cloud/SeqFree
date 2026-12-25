"""作业全生命周期、快捷上传解析、结果查询分页、报告与 SCI 图包导出路由。"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import platform
import re
import shutil
import threading
import time
from typing import Optional
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import FileResponse, HTMLResponse, Response, StreamingResponse
from pydantic import BaseModel, Field as _PydField

from app import __version__ as STUDIO_VERSION
from app.chrom_stats import (
    query_candidate_genes,
    query_candidate_variants,
    query_chrom_sites,
    query_sliding_windows,
    stream_candidate_genes_csv,
    stream_filtered_candidate_variants_csv,
    stream_filtered_chrom_sites_csv,
    stream_filtered_sliding_windows_csv,
)
from app.compare_analyzer import (
    query_compare_genes,
    query_compare_variants,
    stream_compare_genes_csv,
    stream_compare_variants_csv,
)
from app.express_helper import (
    analyze_express_attachments,
    classify_attachment_role,
    sanitize_upload_filename,
)
from app.hardware_check import _get_memory_info_bytes
from app.models import ExpressAnalyzeRequest, JobCreateRequest, VcfInspectRequest
from app.result_cache import clear_under
from app.result_integrity import inspect_core_outputs
from app.result_organizer import (
    build_analysis_report_filename,
    derive_analysis_type_token,
    organize_flat_deliverables,
)
from app.routers._shared import _attachment_headers, _ctx, _submit_once
from app.runner import PIPELINE_STAGES
from app.summary_report import (
    build_cloning_summary_report_html,
    has_current_report_layout,
    is_cloning_summary_html,
    migrate_legacy_interactive_report,
    write_cloning_summary_report,
)
from app.ui_locale import read_language
from app.vcf_utils import inspect_vcf

router = APIRouter(tags=["jobs"])
_LOGGER = logging.getLogger(__name__)
_PLOT_MEDIA = {"png": "image/png", "pdf": "application/pdf", "svg": "image/svg+xml"}
_report_locks = [threading.Lock() for _ in range(16)]


@router.post("/api/express/upload")
async def api_express_upload(
    request: Request,
    filename: str = Query(..., min_length=1, max_length=260),
    batch_id: Optional[str] = Query(default=None, max_length=80),
):
    """零依赖流式上传拖拽附件；同一批附件使用同一目录，便于自动配对 FASTA/GFF3。"""
    safe_name = sanitize_upload_filename(filename)
    if batch_id is not None and not re.fullmatch(r"[A-Za-z0-9_-]{8,80}", batch_id):
        raise HTTPException(status_code=400, detail="上传批次标识无效，请重新选择附件。")
    upload_folder = batch_id or time.strftime("%Y%m%d_%H%M%S")
    upload_root = os.path.join(_ctx("RUNS_DIR"), "_uploads", upload_folder)
    os.makedirs(upload_root, exist_ok=True)
    try:
        if shutil.disk_usage(upload_root).free < 512 * 1024**2:
            raise HTTPException(status_code=507, detail="程序所在磁盘可用空间不足 512 MB，请清理空间后再上传。")
    except OSError:
        pass
    cl_hdr = request.headers.get("content-length")
    if cl_hdr and cl_hdr.isdigit() and int(cl_hdr) > _ctx("_MAX_UPLOAD_BYTES"):
        max_mb = _ctx("_MAX_UPLOAD_BYTES") // (1024**2)
        raise HTTPException(status_code=413, detail=f"单次上传文件超过上限（{max_mb} MB），大文件建议直接填入本地路径。")
    dest_path = os.path.join(upload_root, safe_name)
    # 若同秒重名，自动附加序号
    idx = 1
    while os.path.exists(dest_path):
        dest_path = os.path.join(upload_root, f"{idx}_{safe_name}")
        idx += 1

    total_bytes = 0
    try:
        with open(dest_path, "wb") as out_fh:
            async for chunk in request.stream():
                if chunk:
                    total_bytes += len(chunk)
                    if total_bytes > _ctx("_MAX_UPLOAD_BYTES"):
                        raise HTTPException(status_code=413, detail="上传文件体积超过限制，已中止接收。")
                    await asyncio.to_thread(out_fh.write, chunk)
    except HTTPException:
        try:
            if os.path.exists(dest_path):
                os.remove(dest_path)
        except OSError:
            pass
        raise
    except Exception as exc:
        try:
            if os.path.exists(dest_path):
                os.remove(dest_path)
        except OSError:
            pass
        raise HTTPException(status_code=500, detail=f"接收附件失败：{exc}") from exc

    if total_bytes == 0:
        try:
            os.remove(dest_path)
        except OSError:
            pass
        raise HTTPException(status_code=400, detail="上传的附件内容为空。")

    role = classify_attachment_role(safe_name)
    return {
        "path": dest_path,
        "name": safe_name,
        "role": role,
        "size_bytes": total_bytes,
    }


@router.post("/api/express/analyze")
def api_express_analyze(req: ExpressAnalyzeRequest):
    """一键剖析全部已附文件：自动分类、显式/自动 WT vs F2 突变池配对、VCF/FASTQ 体检、本机基因组自动匹配。"""
    try:
        return analyze_express_attachments(
            paths=req.paths,
            wt_paths=req.wt_paths,
            mut_paths=req.mut_paths,
            intent=req.intent,
            auto_mode=req.auto_mode,
            genome_hub=_ctx("genome_hub"),
            demo_dir=_ctx("MUTMAP_EXAMPLE_DIR"),
            sample_dir=_ctx("SAMPLE_DIR"),
            single_bulk_vs_ref=req.single_bulk_vs_ref,
            selected_genome_id=req.selected_genome_id,
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"解析附件失败：{exc}") from exc


@router.post("/api/vcf/inspect")
def api_vcf_inspect(req: VcfInspectRequest):
    path = req.path.strip().strip('"').strip("'")
    if not path or not os.path.isfile(path):
        raise HTTPException(status_code=404, detail=f"找不到指定 VCF 文件：{path}")
    try:
        return inspect_vcf(path)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"解析 VCF 失败：{exc}") from exc


@router.get("/api/jobs")
def api_list_jobs(rescan: bool = Query(default=False)):
    jobs, recovered_count = _ctx("job_manager").list_jobs_with_scan_info(rescan=rescan)
    return {"jobs": jobs, "stages": PIPELINE_STAGES, "recovered_count": recovered_count}


@router.post("/api/jobs")
def api_create_job(req: JobCreateRequest):
    is_two_genomes = req.mode == "compare" and req.compare_input_mode == "two_genomes"
    vcf_path = (req.vcf_path or "").strip().strip('"').strip("'")
    ref_genome_path = (req.ref_genome_path or "").strip().strip('"').strip("'") or None
    query_genome_path = (req.query_genome_path or "").strip().strip('"').strip("'") or None

    if is_two_genomes:
        if not ref_genome_path or not os.path.isfile(ref_genome_path):
            raise HTTPException(status_code=400, detail=f"基准品种基因组 FASTA 不存在：{ref_genome_path or '未指定'}")
        if not query_genome_path or not os.path.isfile(query_genome_path):
            raise HTTPException(status_code=400, detail=f"对比品种基因组 FASTA 不存在：{query_genome_path or '未指定'}")
        if os.path.normcase(os.path.abspath(ref_genome_path)) == os.path.normcase(os.path.abspath(query_genome_path)):
            raise HTTPException(status_code=400, detail="基准品种基因组与对比品种基因组不能选择同一份文件。")
    else:
        if not vcf_path or not os.path.isfile(vcf_path):
            raise HTTPException(status_code=400, detail=f"VCF 文件不存在：{vcf_path}")

    wt_vcf_path = (req.wt_vcf_path or "").strip().strip('"').strip("'") or None
    if req.mode == "compare":
        if req.compare_input_mode == "joint_vcf" and req.sample1_index == req.sample2_index:
            raise HTTPException(status_code=400, detail="野生型对照与待测材料不能选择相同的样本列。")
        if req.compare_input_mode == "two_vcf":
            if not wt_vcf_path or not os.path.isfile(wt_vcf_path):
                raise HTTPException(status_code=400, detail=f"双独立 VCF 模式下必须提供有效的野生型对照 VCF 文件：{wt_vcf_path or '未指定'}")
    else:
        if not req.single_bulk_vs_ref and req.sample1_index == req.sample2_index:
            raise HTTPException(status_code=400, detail="亲本/野生型池与突变体池不能选择相同的样本列。")

    gff_path = (req.gff_path or "").strip().strip('"').strip("'") or None
    ref_path = (req.ref_path or "").strip().strip('"').strip("'") or None
    if is_two_genomes and not ref_path:
        ref_path = ref_genome_path
    _rice_pheno_demo_path = os.path.normcase(os.path.abspath(os.path.join(_ctx("SAMPLE_DIR"), "demo_rice_cloned_pheno.vcf.gz")))
    _is_builtin_rice_pheno_demo = bool(
        not is_two_genomes
        and vcf_path
        and os.path.normcase(os.path.abspath(vcf_path)) == _rice_pheno_demo_path
    )
    if not _is_builtin_rice_pheno_demo:
        if not ref_path or not os.path.isfile(ref_path):
            raise HTTPException(
                status_code=400,
                detail=f"必须提供有效的参考基因组 FASTA 文件才能启动分析（参考基因组与基因注释缺一不可）：{ref_path or '未指定'}",
            )
        if not gff_path or not os.path.isfile(gff_path):
            raise HTTPException(
                status_code=400,
                detail=f"必须提供有效的基因注释 GFF3/GTF 文件才能启动分析（参考基因组与基因注释缺一不可）：{gff_path or '未指定'}",
            )
    else:
        if gff_path and not os.path.isfile(gff_path):
            raise HTTPException(status_code=400, detail=f"GFF3/GTF 文件不存在：{gff_path}")
        if ref_path and not os.path.isfile(ref_path):
            raise HTTPException(status_code=400, detail=f"参考基因组 FASTA 文件不存在：{ref_path}")

    if req.mode != "compare":
        if req.single_bulk_vs_ref and req.mode != "mutmap":
            raise HTTPException(400, "MutMap+ 需要两个混池，不能使用单混池模式。")
        parsed = {}
        for key, label in (("window", "滑窗大小"), ("step", "滑窗步长"),
                           ("min_depth", "最小深度"), ("max_depth", "最大深度"),
                           ("min_contig_len", "最短序列长度")):
            raw = getattr(req, key).strip().lower()
            if raw in ("", "auto"):
                continue
            lower = 0 if key == "min_contig_len" else 1
            if not re.fullmatch(r"[0-9]{1,10}", raw) or int(raw) < lower:
                raise HTTPException(400, f"{label}请输入不小于 {lower} 的整数，或填 auto。")
            parsed[key] = int(raw)
        if parsed.get("min_depth", 0) > parsed.get("max_depth", float("inf")):
            raise HTTPException(400, "最小深度不能大于最大深度。")
        if req.null_method == "sim" and req.seed < 0:
            raise HTTPException(400, "随机种子不能为负数。")
    cfg = req.model_dump()
    cfg["vcf_path"] = "" if is_two_genomes else vcf_path
    cfg["wt_vcf_path"] = wt_vcf_path
    cfg["ref_genome_path"] = ref_genome_path
    cfg["query_genome_path"] = query_genome_path
    cfg["gff_path"] = gff_path
    cfg["ref_path"] = ref_path
    if is_two_genomes:
        cfg["sample1_index"] = 0
        cfg["sample2_index"] = 1

    job = _submit_once(cfg)
    return {"job": job}


@router.get("/api/jobs/{job_id}")
def api_get_job(job_id: str, after: int | None = None):
    snapshot = _ctx("job_manager").monitor_snapshot(job_id, after)
    if not snapshot:
        raise HTTPException(status_code=404, detail="找不到指定任务。")
    return snapshot


@router.get("/api/jobs/{job_id}/stream")
async def api_stream_job(job_id: str, request: Request, after: int | None = None):
    if not _ctx("job_manager").get_job(job_id):
        raise HTTPException(status_code=404, detail="找不到指定任务。")
    last_id = request.headers.get("last-event-id", "")
    if last_id.isdecimal() and len(last_id) <= 18:
        after = int(last_id)
    return StreamingResponse(
        _ctx("job_manager").stream_job_events(job_id, after=after),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/api/jobs/{job_id}/cancel")
def api_cancel_job(job_id: str, expected_run: int | None = None):
    try:
        ok = _ctx("job_manager").cancel_job(job_id, expected_run=expected_run)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    if not ok:
        raise HTTPException(status_code=400, detail="任务未处于运行状态或不存在。")
    return {"ok": True}


@router.post("/api/jobs/{job_id}/resume")
def api_resume_job(job_id: str, expected_run: int | None = None, expected_status: str | None = None):
    try:
        return _ctx("job_manager").resume_job(job_id, expected_run=expected_run, expected_status=expected_status)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"热重启续跑失败：{exc}") from exc


@router.delete("/api/jobs/{job_id}")
def api_delete_job(job_id: str, clean_work_dir: bool = False):
    existing = _ctx("job_manager").get_job(job_id)
    out_dir_before = existing.get("out_dir") if existing else None
    try:
        ok = _ctx("job_manager").delete_job(job_id, clean_work_dir=clean_work_dir)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    if not ok:
        raise HTTPException(status_code=404, detail="找不到指定任务。")
    clear_under(os.path.join(_ctx("RUNS_DIR"), job_id))
    if out_dir_before:
        clear_under(out_dir_before)
    return {"ok": True}


@router.get("/api/jobs/{job_id}/resources")
def api_job_resources(job_id: str):
    job = _ctx("job_manager").get_job(job_id)
    if not job:
        raise HTTPException(404, "Job not found")
    total, available = _get_memory_info_bytes()
    def disk_free(path):
        if not path:
            return None
        try:
            return shutil.disk_usage(path).free
        except OSError:
            return None
    return {"memory_total": total or None, "memory_available": available if total else None,
            "result_disk_free": disk_free(job.get("out_dir")),
            "work_disk_free": disk_free(job.get("upstream_work_dir")),
            "worker_alive": job.get("worker_alive"), "idle_sec": job.get("idle_sec")}


@router.get("/api/jobs/{job_id}/diagnostics")
def api_job_diagnostics(job_id: str, include_logs: bool = False):
    job = _ctx("job_manager").get_job(job_id)
    if not job:
        raise HTTPException(404, "Job not found")
    out_dir = job["out_dir"]
    artifacts = {}
    for rel in ("summary.json", "qc/qc_metrics.json", "tables/snp_index.tsv", "tables/sliding_window.tsv",
                "candidates/candidate_regions.tsv", "candidates/candidate_variants.tsv",
                "compare/compare_summary.json", "compare/differential_variants.json",
                "phenotype/phenotype_summary.json", "multi_method/multi_method_summary.json", "report.html"):
        try:
            st = os.stat(os.path.join(out_dir, *rel.split("/")))
            artifacts[rel] = {"bytes": st.st_size, "modified_unix": st.st_mtime}
            if job.get("status") == "completed" and st.st_size <= 4*1024**2:
                try:
                    with open(os.path.join(out_dir, *rel.split("/")), "rb") as fh:
                        digest = hashlib.sha256(fh.read()).hexdigest()
                    after = os.stat(os.path.join(out_dir, *rel.split("/")))
                    if (after.st_size, after.st_mtime_ns, after.st_ctime_ns) == (st.st_size, st.st_mtime_ns, st.st_ctime_ns):
                        artifacts[rel]["sha256"] = digest
                except OSError:
                    pass
        except OSError:
            artifacts[rel] = None
    # Local download only. Parameters and error/log messages may include sensitive paths.
    payload = {"diagnostic_schema": 1, "exported_by": STUDIO_VERSION, "python": platform.python_version(),
               "platform": platform.system(), "job": job, "resources": api_job_resources(job_id),
               "artifacts": artifacts, "integrity": inspect_core_outputs(out_dir, job.get("mode")) if job.get("status") == "completed" else None, "notes": "File presence is not proof of biological validity. Review private paths before sharing."}
    if include_logs:
        payload["recent_logs"] = [line[:4096] for line in _ctx("job_manager").get_logs(job_id)[-100:]]
    return Response(json.dumps(payload, ensure_ascii=False, indent=2, default=str),
                    media_type="application/json", headers={"Content-Disposition": 'attachment; filename="seqfree_diagnostics.json"', "Cache-Control": "no-store"})


@router.get("/api/jobs/{job_id}/upstream-vcf/{filename}")
def api_upstream_result(job_id: str, filename: str):
    path = _ctx("job_manager").upstream_result_path(job_id)
    if path:
        for suffix in ("", ".tbi", ".csi"):
            file = path + suffix
            if filename == os.path.basename(file) and os.path.isfile(file) and not os.path.islink(file):
                return FileResponse(file, filename=filename, media_type="application/octet-stream")
    raise HTTPException(status_code=404, detail="该任务的 VCF 或索引不可用，请检查原工作盘。")


@router.get("/api/jobs/{job_id}/results")
def api_job_results(job_id: str):
    res = _ctx("job_manager").get_job_results(job_id)
    if not res:
        raise HTTPException(status_code=404, detail="找不到指定任务。")
    out_dir = (res.get("job") or {}).get("out_dir") or ""
    snp_p = os.path.join(out_dir, "tables", "snp_index.tsv")
    win_p = os.path.join(out_dir, "tables", "sliding_window.tsv")
    res["can_export_plot"] = (
        res.get("job", {}).get("mode") != "compare"
        and os.path.isfile(snp_p) and os.path.getsize(snp_p) > 0
        and os.path.isfile(win_p) and os.path.getsize(win_p) > 0
    )
    return res


class BriefProteinGeneItem(BaseModel):
    gene_id: str = ""
    hgvs: str = ""
    impact: str = ""
    pheno_hit: Optional[dict] = None


class BriefProteinAnnotationsRequest(BaseModel):
    genes: list[BriefProteinGeneItem] = _PydField(default_factory=list)


@router.post("/api/jobs/{job_id}/brief-protein-annotations")
def api_brief_protein_annotations(job_id: str, req: BriefProteinAnnotationsRequest):
    """为结果总览候选基因表按需提供蛋白功能 / 结构域 / Grantham 注释（最多 60 个基因）。"""
    from app.protein_annotator import (
        _infer_species_from_id,
        annotate_gene_protein,
        extract_gff_gene_meta,
        lookup_cloned_gene_brief,
        lookup_protein_kb,
        normalize_gene_key,
        resolve_rice_cultivar_orthologs,
    )

    job = _ctx("job_manager").get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="找不到指定任务。")
    genes = [g for g in req.genes if g.gene_id.strip()][:60]
    gff_path = ""
    ref_path = ""
    cfg = job.get("config") or {}
    cands = [cfg.get("gff_path")]
    ref_cands = [cfg.get("ref_path"), cfg.get("ref_genome_path")]
    try:
        with open(os.path.join(job.get("out_dir") or "", "summary.json"), "r", encoding="utf-8") as fh:
            sm = json.load(fh)
        cands += [(sm.get("parameters") or {}).get("gff"), sm.get("gff")]
        ref_cands += [(sm.get("parameters") or {}).get("ref"), sm.get("ref"), sm.get("ref_path")]
    except (OSError, ValueError):
        pass
    for c in cands:
        if c and os.path.isfile(str(c)):
            gff_path = str(c)
            break
    for rc in ref_cands:
        if rc and os.path.isfile(str(rc)):
            ref_path = str(rc)
            break
    ids = {g.gene_id.strip() for g in genes}
    try:
        meta = extract_gff_gene_meta(gff_path, target_genes=ids) if (gff_path and ids) else {}
    except Exception as exc:
        _LOGGER.warning("提取 GFF3 蛋白元数据失败 (%s): %s", gff_path, exc)
        meta = {}

    # 对直接查库未命中的水稻品种基因（如 OsZH11G/Os9311G/OsR498G/OsZS97_）离线映射至 NIP_MSU7
    # 不再要求原磁盘 ref_path/gff_path 存在：resolve_rice_cultivar_orthologs 会优先查内置 21.8 万条离线同源库
    orthologs: dict[str, dict] = {}
    unresolved_rice = {
        gid
        for gid in ids
        if _infer_species_from_id(gid) == "rice"
        and not normalize_gene_key(gid).startswith("LOC_OS")
        and lookup_protein_kb(gid) is None
    }
    if unresolved_rice:
        try:
            orthologs = resolve_rice_cultivar_orthologs(ref_path, gff_path, unresolved_rice)
            for oinfo in orthologs.values():
                msu_id = oinfo.get("msu_id")
                if msu_id:
                    ch = lookup_cloned_gene_brief(msu_id)
                    if ch:
                        oinfo["cloned_hit"] = ch
        except Exception as exc:
            _LOGGER.warning("水稻品种同源映射失败 (%s): %s", ref_path, exc)
            orthologs = {}

    out: dict = {}
    for g in genes:
        gid = g.gene_id.strip()
        try:
            nk = normalize_gene_key(gid)
            gm = meta.get(nk)
            oinfo = orthologs.get(nk)
            out[gid] = annotate_gene_protein(
                gid,
                hgvs_p=g.hgvs,
                impact=(g.impact or "").upper(),
                gff_meta_entry=gm,
                pheno_hit=g.pheno_hit,
                ortholog_info=oinfo,
            )
        except Exception as exc:
            _LOGGER.warning("蛋白结构域注释失败 (%s): %s", gid, exc)
            continue
    return {"annotations": out}


@router.post("/api/jobs/{job_id}/organize-deliverables")
def api_organize_job_deliverables(job_id: str):
    job = _ctx("job_manager").get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="找不到指定任务。")
    out_dir = job.get("out_dir") or ""
    job_dir = os.path.dirname(out_dir) if out_dir else os.path.join(_ctx("RUNS_DIR"), job_id)
    res = organize_flat_deliverables(job_dir, out_dir, {**(job.get("config") or {}), "mode": job.get("mode"), "upstream_vcf_path": job.get("upstream_vcf_path")})
    updated = _ctx("job_manager").get_job(job_id) or {}
    res["flat_dir"] = updated.get("flat_dir") or res.get("flat_dir") or ""
    res["display_dir"] = updated.get("display_dir") or res["flat_dir"] or out_dir
    return res


@router.get("/api/jobs/{job_id}/sci-bundle")
def api_export_sci_bundle(
    job_id: str,
    formats: str = Query("png,pdf,svg"),
    dpi: int = Query(300, ge=72, le=600),
):
    """一键打包 6 类 SCI 出版图（PNG/PDF/SVG）+ 7 类规范化附表 + Methods 模板 ZIP。"""
    job = _ctx("job_manager").get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="找不到指定任务。")
    out_dir = job.get("out_dir") or ""
    if not out_dir or not os.path.isdir(out_dir):
        raise HTTPException(status_code=404, detail="找不到该任务的输出目录。")
    fmt_tuple = tuple(f.strip().lower() for f in formats.split(",") if f.strip())
    from app.pub_export import build_sci_submission_bundle

    with _ctx("_PLOT_API_SEM"):
        try:
            data = build_sci_submission_bundle(job, out_dir, formats=fmt_tuple, dpi=dpi)
        except Exception as exc:
            raise HTTPException(status_code=422, detail=f"打包 SCI 投稿图包失败：{exc}") from exc
    raw_name = str(job.get("name") or job_id)
    stem = re.sub(r"[^A-Za-z0-9._\-\u4e00-\u9fa5]+", "_", raw_name).strip("._-")[:64] or job_id
    analysis_tag = derive_analysis_type_token(job, out_dir)
    fname = (
        f"{stem}_SCI_Submission_Bundle.zip"
        if analysis_tag.lower() in stem.lower()
        else f"{stem}_{analysis_tag}_SCI_Submission_Bundle.zip"
    )
    return Response(content=data, media_type="application/zip", headers=_attachment_headers(fname))


@router.get("/api/jobs/{job_id}/plots/export")
def api_export_publication_plot(
    job_id: str,
    kind: str = Query("manhattan"),
    fmt: str = Query("png"),
    dpi: int = Query(300, ge=72, le=600),
):
    """按需用最新投稿级样式重绘 SNP-index 峰值图（PNG / PDF / SVG），支持缓存与并发限流。"""
    import tempfile

    if kind not in ("manhattan", "chromosomes") or fmt not in _PLOT_MEDIA:
        raise HTTPException(status_code=400, detail="kind 须为 manhattan/chromosomes，fmt 须为 png/pdf/svg。")
    job = _ctx("job_manager").get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="找不到指定任务。")
    out_dir = job.get("out_dir") or ""
    tables_dir = os.path.join(out_dir, "tables")
    snp_path = os.path.join(tables_dir, "snp_index.tsv")
    win_path = os.path.join(tables_dir, "sliding_window.tsv")
    if not (os.path.isfile(snp_path) and os.path.getsize(snp_path) > 0 and os.path.isfile(win_path) and os.path.getsize(win_path) > 0):
        raise HTTPException(status_code=404, detail="该任务没有可用于重绘的 SNP-index 数据表。")

    cfg = job.get("config") or {}
    params: dict = {}
    try:
        with open(os.path.join(out_dir, "summary.json"), "r", encoding="utf-8") as fh:
            params = (json.load(fh).get("parameters") or {})
    except (OSError, ValueError):
        pass
    vcf_path = ""
    for cand in (params.get("vcf"), cfg.get("vcf_path"), job.get("vcf_path")):
        if cand and os.path.isfile(str(cand)):
            vcf_path = str(cand)
            break

    # 优先使用 summary.json 中实际生效的 parameters（已解析 auto），cfg 仅作兜底
    raw_chroms = params.get("chroms") if params.get("chroms") is not None else cfg.get("chroms")
    chroms = str(raw_chroms or "").strip() or None
    raw_min_len = params.get("min_contig_len") if params.get("min_contig_len") is not None else cfg.get("min_contig_len")
    try:
        min_contig_len = int(raw_min_len or 0)
    except (TypeError, ValueError):
        min_contig_len = 0
    raw_max_c = params.get("max_contigs") if params.get("max_contigs") is not None else cfg.get("max_contigs")
    try:
        max_contigs = int(raw_max_c or 50)
    except (TypeError, ValueError):
        max_contigs = 50
    include_indel = bool(params.get("include_indel")) if "include_indel" in params else bool(cfg.get("include_indel", False))

    # 磁盘导出缓存（按数据表 mtime/size + 参数哈希）
    cache_dir = os.path.join(out_dir, "plots", "_export")
    sig_src = f"{os.path.getmtime(snp_path)}:{os.path.getsize(snp_path)}:{os.path.getmtime(win_path)}:{os.path.getsize(win_path)}:{kind}:{dpi}:{chroms}:{min_contig_len}:{max_contigs}:{include_indel}:{bool(vcf_path)}"
    sig_hash = hashlib.sha1(sig_src.encode("utf-8")).hexdigest()[:12]
    cache_file = os.path.join(cache_dir, f"{kind}_{dpi}dpi_{sig_hash}.{fmt}")

    raw_name = str(job.get("name") or job_id)
    stem = re.sub(r"[^A-Za-z0-9._\-\u4e00-\u9fa5]+", "_", raw_name).strip("._-")[:64] or job_id
    fname = f"{stem}_{kind}.{fmt}"
    extra_hdr = {"X-PhenoBSA-Warning": "vcf-missing-estimated-lengths"} if not vcf_path else None
    headers = _attachment_headers(fname, extra=extra_hdr)

    if os.path.isfile(cache_file) and os.path.getsize(cache_file) > 0:
        with open(cache_file, "rb") as cfh:
            return Response(content=cfh.read(), media_type=_PLOT_MEDIA[fmt], headers=headers)

    with open(snp_path, "r", encoding="utf-8", errors="ignore") as fh:
        first = next((ln for ln in fh if ln.strip()), "")
    has_annotation = len(first.rstrip("\r\n").split("\t")) >= 8
    from mutmap.window import load_tables
    from mutmap.plotting import export_single_plot

    with _ctx("_PLOT_API_SEM"):
        if os.path.isfile(cache_file) and os.path.getsize(cache_file) > 0:
            with open(cache_file, "rb") as cfh:
                return Response(content=cfh.read(), media_type=_PLOT_MEDIA[fmt], headers=headers)
        try:
            snp_df, win_df = load_tables(tables_dir, has_annotation=has_annotation)
            with tempfile.TemporaryDirectory() as td:
                path = export_single_plot(
                    td, kind, vcf_path, snp_df, win_df,
                    str(cfg.get("line_colors") or "#007AFF,#FF9500,#FF3B30"),
                    str(cfg.get("dot_color") or "#8E9AAF"),
                    out_format=fmt, dpi=dpi,
                    mutmap_plus=(job.get("mode") == "mutmap_plus"),
                    has_annotation=has_annotation,
                    include_indel=include_indel,
                    chroms=chroms,
                    min_contig_len=min_contig_len,
                    max_contigs=max_contigs,
                )
                with open(path, "rb") as fh:
                    data = fh.read()
        except Exception as exc:
            raise HTTPException(status_code=422, detail=f"导出出版图失败：{exc}") from exc
        try:
            os.makedirs(cache_dir, exist_ok=True)
            tmp_c = cache_file + ".tmp"
            with open(tmp_c, "wb") as wfh:
                wfh.write(data)
            os.replace(tmp_c, cache_file)
        except OSError:
            pass
    return Response(content=data, media_type=_PLOT_MEDIA[fmt], headers=headers)


@router.get("/api/jobs/{job_id}/summary-report")
def api_job_summary_report(job_id: str, download: bool = False, lang: str = ""):
    # Serialize same-job report requests; different jobs usually proceed independently.
    with _report_locks[hash(job_id) % len(_report_locks)]:
        return _job_summary_report(job_id, download, lang)


def _job_summary_report(
    job_id: str,
    download: bool = False,
    lang: str = "",
):
    job = _ctx("job_manager").get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="找不到指定任务。")
    effective_lang = "en" if (lang.lower() == "en" or (not lang and read_language(_ctx("RUNS_DIR")) == "en")) else "zh"
    out_dir = job["out_dir"]
    migrate_legacy_interactive_report(out_dir)
    rep_file = os.path.join(out_dir, "report.html")
    if effective_lang == "en":
        en_file = os.path.join(out_dir, "cloning_report.en.html")
        if os.path.isfile(en_file):
            cached_report = en_file
        elif os.path.isfile(rep_file) and is_cloning_summary_html(rep_file):
            try:
                with open(rep_file, "r", encoding="utf-8", errors="ignore") as _fh:
                    _head = _fh.read(256).lower()
                cached_report = rep_file if '<html lang="en"' in _head else en_file
            except OSError:
                cached_report = en_file
        else:
            cached_report = en_file
    else:
        zh_legacy = os.path.join(out_dir, "cloning_report.zh.html")
        if os.path.isfile(rep_file) and is_cloning_summary_html(rep_file):
            try:
                with open(rep_file, "r", encoding="utf-8", errors="ignore") as _fh:
                    _head = _fh.read(256).lower()
                cached_report = rep_file if '<html lang="en"' not in _head else zh_legacy
            except OSError:
                cached_report = rep_file
        else:
            cached_report = zh_legacy if os.path.isfile(zh_legacy) else rep_file
    html_text = None
    cached_ok = False
    if os.path.isfile(cached_report) and is_cloning_summary_html(cached_report) and has_current_report_layout(cached_report):
        try:
            rep_mtime = os.path.getmtime(cached_report)
            deps = [
                os.path.join(out_dir, "summary.json"),
                os.path.join(out_dir, "interactive_viewer.html"),
                os.path.join(out_dir, "qc", "qc_metrics.json"),
                os.path.join(out_dir, "single_bulk_audit.json"),
                os.path.join(out_dir, "phenotype", "phenotype_summary.json"),
                os.path.join(out_dir, "compare", "compare_summary.json"),
                os.path.join(out_dir, "compare", "genome_alignment_stats.json"),
                os.path.join(out_dir, "transgene", "transgene_summary.json"),
                os.path.join(out_dir, "multi_method", "multi_method_summary.json"),
                os.path.join(out_dir, "candidates", "candidate_variants.tsv"),
                os.path.join(out_dir, "candidates", "candidate_regions.tsv"),
            ]
            # Include result subdirectories, chart images and data read by report tables.
            for sub in ("plots", "tables", "candidates", "qc", "phenotype", "compare", "multi_method", "transgene"):
                directory = os.path.join(out_dir, sub)
                if os.path.isdir(directory):
                    deps.append(directory)
                    with os.scandir(directory) as it:
                        deps.extend(e.path for e in it if e.is_file())
            cached_ok = all(not os.path.exists(d) or os.path.getmtime(d) <= rep_mtime for d in deps)
            if cached_ok and not is_cloning_summary_html(os.path.join(out_dir, "report.html")):
                with open(cached_report, "r", encoding="utf-8", errors="replace") as fh:
                    html_text = fh.read()
                cached_ok = False
        except Exception:
            html_text = None
            cached_ok = False
    if not cached_ok and html_text is None:
        res = _ctx("job_manager").get_job_results(job_id)
        if not res:
            raise HTTPException(404, "找不到指定任务。")
        html_text = build_cloning_summary_report_html(res, out_dir, lang=effective_lang)
        try:
            write_cloning_summary_report(res, out_dir, lang=effective_lang, html_text=html_text)
            job_dir = os.path.dirname(os.path.normpath(out_dir))
            if effective_lang == "zh" and os.path.isdir(os.path.join(job_dir, "00_核心结果直达")):
                job_obj = res.get("job") or {}
                organize_flat_deliverables(
                    job_dir,
                    out_dir,
                    {
                        **(job_obj.get("config") or {}),
                        "mode": job_obj.get("mode"),
                        "upstream_vcf_path": job_obj.get("upstream_vcf_path"),
                    },
                )
        except Exception as exc:
            _LOGGER.warning("写入克隆总结报告失败 (%s): %s", out_dir, exc)
    elif not cached_ok and ((not os.path.isfile(os.path.join(out_dir, "report.html"))) or (
        not is_cloning_summary_html(os.path.join(out_dir, "report.html"))
    )):
        try:
            res = _ctx("job_manager").get_job_results(job_id)
            if res:
                write_cloning_summary_report(res, out_dir, lang=effective_lang, html_text=html_text)
        except Exception as exc:
            _LOGGER.warning("补写克隆总结报告失败 (%s): %s", out_dir, exc)
    if download:
        fname = build_analysis_report_filename(job, job_id)
        fallback_name = f"{derive_analysis_type_token(job, out_dir)}_Report.html"
        ascii_fb = re.sub(r"[^A-Za-z0-9._-]+", "_", fname).strip("_") or fallback_name
        headers = {"Content-Disposition": f'attachment; filename="{ascii_fb}"; filename*=UTF-8\'\'{quote(fname)}', "Cache-Control": "no-store"}
        if cached_ok:
            return FileResponse(cached_report, media_type="text/html; charset=utf-8", headers=headers)
        return Response(content=html_text.encode("utf-8"), media_type="text/html; charset=utf-8", headers=headers)
    if cached_ok:
        return FileResponse(cached_report, media_type="text/html; charset=utf-8", headers={"Cache-Control": "no-store"})
    return HTMLResponse(content=html_text)


@router.get("/api/jobs/{job_id}/candidate-genes")
def api_job_candidate_genes(
    job_id: str,
    chrom: str = "",
    start: int | None = None,
    end: int | None = None,
    search: str = "",
    limit: int = 60,
    page: int = 1,
    page_size: int | None = None,
    trait: str = "all",
):
    job = _ctx("job_manager").get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="找不到指定任务。")
    return query_candidate_genes(
        out_dir=job["out_dir"],
        chrom=chrom,
        start=start,
        end=end,
        search=search,
        limit=limit,
        phenotype_kb=_ctx("phenotype_kb"),
        page=page,
        page_size=page_size,
        trait=trait,
    )


@router.get("/api/jobs/{job_id}/candidate-genes/export")
def api_job_candidate_genes_export(
    job_id: str,
    chrom: str = "",
    start: int | None = None,
    end: int | None = None,
    search: str = "",
    trait: str = "all",
):
    job = _ctx("job_manager").get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="找不到指定任务。")
    filename, chunks = stream_candidate_genes_csv(
        out_dir=job["out_dir"],
        chrom=chrom,
        start=start,
        end=end,
        search=search,
        trait=trait,
        phenotype_kb=_ctx("phenotype_kb"),
    )
    return StreamingResponse(
        chunks,
        media_type="text/csv; charset=utf-8",
        headers=_attachment_headers(filename),
    )


@router.get("/api/jobs/{job_id}/candidate-variants")
def api_job_candidate_variants(
    job_id: str,
    impact: str = "ALL",
    chrom: str = "",
    start: int | None = None,
    end: int | None = None,
    search: str = "",
    page: int = 1,
    page_size: int = 100,
):
    job = _ctx("job_manager").get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="找不到指定任务。")
    return query_candidate_variants(
        out_dir=job["out_dir"],
        impact=impact,
        chrom=chrom,
        start=start,
        end=end,
        search=search,
        page=page,
        page_size=page_size,
    )


@router.get("/api/jobs/{job_id}/candidate-variants/export")
def api_job_candidate_variants_export(
    job_id: str,
    impact: str = "ALL",
    chrom: str = "",
    start: int | None = None,
    end: int | None = None,
    search: str = "",
):
    job = _ctx("job_manager").get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="找不到指定任务。")
    filename, data = stream_filtered_candidate_variants_csv(
        out_dir=job["out_dir"],
        impact=impact,
        chrom=chrom,
        start=start,
        end=end,
        search=search,
    )
    return StreamingResponse(
        content=data,
        media_type="text/csv; charset=utf-8",
        headers=_attachment_headers(filename),
    )


@router.get("/api/jobs/{job_id}/chrom-sites")
def api_job_chrom_sites(
    job_id: str,
    chrom: str = "ALL",
    sig: str = "ALL",
    min_index: float | None = None,
    search: str = "",
    sort_by: str = "pos",
    sort_dir: str = "asc",
    page: int = 1,
    page_size: int = 100,
):
    job = _ctx("job_manager").get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="找不到指定任务。")
    return query_chrom_sites(
        out_dir=job["out_dir"],
        mode=job.get("mode", "mutmap"),
        chrom=chrom,
        sig=sig,
        min_index=min_index,
        search=search,
        sort_by=sort_by,
        sort_dir=sort_dir,
        page=page,
        page_size=page_size,
    )


@router.get("/api/jobs/{job_id}/chrom-sites/export")
def api_job_chrom_sites_export(
    job_id: str,
    chrom: str = "ALL",
    sig: str = "ALL",
    min_index: float | None = None,
    search: str = "",
):
    job = _ctx("job_manager").get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="找不到指定任务。")
    filename, chunks = stream_filtered_chrom_sites_csv(
        out_dir=job["out_dir"],
        mode=job.get("mode", "mutmap"),
        chrom=chrom,
        sig=sig,
        min_index=min_index,
        search=search,
    )
    return StreamingResponse(
        chunks,
        media_type="text/csv; charset=utf-8",
        headers=_attachment_headers(filename),
    )


@router.get("/api/jobs/{job_id}/sliding-windows")
def api_job_sliding_windows(
    job_id: str,
    chrom: str = "ALL",
    sig: str = "ALL",
    min_index: float | None = None,
    search: str = "",
    sort_by: str = "snp_index",
    sort_dir: str = "desc",
    page: int = 1,
    page_size: int = 100,
):
    job = _ctx("job_manager").get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="找不到指定任务。")
    return query_sliding_windows(
        out_dir=job["out_dir"],
        mode=job.get("mode", "mutmap"),
        chrom=chrom,
        sig=sig,
        min_index=min_index,
        search=search,
        sort_by=sort_by,
        sort_dir=sort_dir,
        page=page,
        page_size=page_size,
    )


@router.get("/api/jobs/{job_id}/sliding-windows/export")
def api_job_sliding_windows_export(
    job_id: str,
    chrom: str = "ALL",
    sig: str = "ALL",
    min_index: float | None = None,
    search: str = "",
):
    job = _ctx("job_manager").get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="找不到指定任务。")
    filename, chunks = stream_filtered_sliding_windows_csv(
        out_dir=job["out_dir"],
        mode=job.get("mode", "mutmap"),
        chrom=chrom,
        sig=sig,
        min_index=min_index,
        search=search,
    )
    return StreamingResponse(
        chunks,
        media_type="text/csv; charset=utf-8",
        headers=_attachment_headers(filename),
    )


@router.get("/api/jobs/{job_id}/compare/genes")
def api_job_compare_genes(
    job_id: str,
    impact: str = "ALL",
    chrom: str = "ALL",
    hom_only: bool = False,
    gene_body_only: bool = False,
    search: str = "",
    sort_by: str = "impact",
    page: int = 1,
    page_size: int = 50,
    trait: str = "all",
):
    job = _ctx("job_manager").get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="找不到指定任务。")
    return query_compare_genes(
        out_dir=job["out_dir"],
        impact=impact,
        chrom=chrom,
        hom_only=hom_only,
        gene_body_only=gene_body_only,
        search=search,
        sort_by=sort_by,
        page=page,
        page_size=page_size,
        trait=trait,
    )


@router.get("/api/jobs/{job_id}/compare/genes/export")
def api_job_compare_genes_export(
    job_id: str,
    impact: str = "ALL",
    chrom: str = "ALL",
    hom_only: bool = False,
    gene_body_only: bool = False,
    search: str = "",
    trait: str = "all",
):
    job = _ctx("job_manager").get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="找不到指定任务。")
    filename, chunks = stream_compare_genes_csv(
        out_dir=job["out_dir"],
        impact=impact,
        chrom=chrom,
        hom_only=hom_only,
        gene_body_only=gene_body_only,
        search=search,
        trait=trait,
    )
    return StreamingResponse(
        chunks,
        media_type="text/csv; charset=utf-8",
        headers=_attachment_headers(filename),
    )


@router.get("/api/jobs/{job_id}/compare/variants")
def api_job_compare_variants(
    job_id: str,
    chrom: str = "ALL",
    impact: str = "ALL",
    diff_type: str = "ALL",
    var_type: str = "ALL",
    gene: str = "",
    search: str = "",
    sort_by: str = "impact",
    sort_dir: str = "asc",
    page: int = 1,
    page_size: int = 80,
):
    job = _ctx("job_manager").get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="找不到指定任务。")
    return query_compare_variants(
        out_dir=job["out_dir"],
        chrom=chrom,
        impact=impact,
        diff_type=diff_type,
        var_type=var_type,
        gene=gene,
        search=search,
        sort_by=sort_by,
        sort_dir=sort_dir,
        page=page,
        page_size=page_size,
    )


@router.get("/api/jobs/{job_id}/compare/variants/export")
def api_job_compare_variants_export(
    job_id: str,
    chrom: str = "ALL",
    impact: str = "ALL",
    diff_type: str = "ALL",
    var_type: str = "ALL",
    gene: str = "",
    search: str = "",
):
    job = _ctx("job_manager").get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="找不到指定任务。")
    filename, chunks = stream_compare_variants_csv(
        out_dir=job["out_dir"],
        chrom=chrom,
        impact=impact,
        diff_type=diff_type,
        var_type=var_type,
        gene=gene,
        search=search,
    )
    return StreamingResponse(
        chunks,
        media_type="text/csv; charset=utf-8",
        headers=_attachment_headers(filename),
    )

