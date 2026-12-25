"""转基因成分与 T-DNA 插入位点检测路由。"""

from __future__ import annotations

import os
import re
import sys

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse, Response

from app.models import TransgeneJobRequest, TransgenePairFilesRequest
from app.routers._shared import _attachment_headers, _ctx, _submit_once
from app.upstream_pipeline import detect_upstream_env

router = APIRouter(tags=["transgene"])


@router.post("/api/transgene/pair-files")
def api_transgene_pair_files(req: TransgenePairFilesRequest):
    from app.transgene_analyzer import pair_transgene_fastq_files
    from app.upstream_pipeline import detect_fastq_data_type

    paired = pair_transgene_fastq_files(req.paths)
    fq_pairs = [
        (s["fastq_r1"], s["fastq_r2"])
        for s in (paired.get("samples") or [])
        if s.get("fastq_r1") and s.get("fastq_r2")
    ]
    if fq_pairs:
        paired["data_type_detection"] = detect_fastq_data_type(fq_pairs)
    return paired


@router.post("/api/transgene/jobs")
def api_create_transgene_job(req: TransgeneJobRequest):
    ref_path = (req.ref_path or "").strip().strip('"').strip("'")
    if not ref_path or not os.path.isfile(ref_path):
        raise HTTPException(status_code=400, detail=f"找不到宿主参考基因组 FASTA：{ref_path or '未指定'}")
    gff_path = (req.gff_path or "").strip().strip('"').strip("'") or None
    if not gff_path or not os.path.isfile(gff_path):
        raise HTTPException(
            status_code=400,
            detail=f"必须提供宿主基因注释 GFF3/GTF 文件才能启动转基因检测（参考基因组与基因注释缺一不可）：{gff_path or '未指定'}",
        )
    vec_path = (req.vector_fasta_path or "").strip().strip('"').strip("'") or None
    if vec_path and not os.path.isfile(vec_path):
        raise HTTPException(status_code=400, detail=f"找不到载体序列 FASTA/GenBank：{vec_path}")
    clean_custom_elements: list[dict[str, str]] = []
    for idx, cel in enumerate(req.custom_elements or [], start=1):
        cname = (cel.name or "").strip() or f"CustomSeq_{idx}"
        raw_lines = [ln.strip() for ln in str(cel.sequence or "").splitlines() if ln.strip() and not ln.lstrip().startswith(">")]
        cseq = re.sub(r"\s+", "", "".join(raw_lines)).upper()
        if not cseq:
            continue
        if re.search(r"[^ACGTN]", cseq):
            raise HTTPException(status_code=400, detail=f"自定义序列「{cname}」包含非 DNA 字符（仅支持 A/C/G/T/N）。")
        if len(cseq) < 20:
            raise HTTPException(status_code=400, detail=f"自定义序列「{cname}」长度仅 {len(cseq)} bp，至少需要 20 bp。")
        clean_custom_elements.append({"name": cname, "sequence": cseq})
    if not vec_path and not clean_custom_elements and not req.use_builtin_tdna_panel:
        raise HTTPException(status_code=400, detail="请上传自定义载体序列、手动添加自定义序列，或启用内置 46 植物转基因元件库。")

    wt_ap = (req.wt_alignment_path or "").strip().strip('"').strip("'") or None
    wt_r1 = (req.wt_fastq_r1 or "").strip().strip('"').strip("'") or None
    wt_r2 = (req.wt_fastq_r2 or "").strip().strip('"').strip("'") or None
    if wt_ap and not os.path.isfile(wt_ap):
        raise HTTPException(status_code=400, detail=f"找不到野生型对照比对文件：{wt_ap}")
    if wt_r1 or wt_r2:
        if not (wt_r1 and wt_r2):
            raise HTTPException(status_code=400, detail="野生型对照使用双端 FASTQ 时，请同时提供 R1 和 R2。")
        if not os.path.isfile(wt_r1):
            raise HTTPException(status_code=400, detail=f"找不到野生型对照 R1 FASTQ：{wt_r1}")
        if not os.path.isfile(wt_r2):
            raise HTTPException(status_code=400, detail=f"找不到野生型对照 R2 FASTQ：{wt_r2}")

    samples = []
    for s in req.samples:
        sd = s.model_dump()
        ap = (sd.get("alignment_path") or "").strip().strip('"').strip("'") or None
        r1 = (sd.get("fastq_r1") or "").strip().strip('"').strip("'") or None
        r2 = (sd.get("fastq_r2") or "").strip().strip('"').strip("'") or None
        if ap and not os.path.isfile(ap):
            raise HTTPException(status_code=400, detail=f"株系 {sd['name']} 的比对文件不存在：{ap}")
        if r1 or r2:
            if not (r1 and r2):
                raise HTTPException(status_code=400, detail=f"株系 {sd['name']} 使用双端 FASTQ 时，请同时提供 R1 和 R2。")
            if not os.path.isfile(r1):
                raise HTTPException(status_code=400, detail=f"株系 {sd['name']} 的 R1 FASTQ 不存在：{r1}")
            if not os.path.isfile(r2):
                raise HTTPException(status_code=400, detail=f"株系 {sd['name']} 的 R2 FASTQ 不存在：{r2}")
        if not ap and not (r1 and r2):
            raise HTTPException(status_code=400, detail=f"株系 {sd['name']} 需要提供双端 FASTQ (R1+R2) 或 BAM/SAM 文件。")
        sd["alignment_path"] = ap
        sd["fastq_r1"] = r1
        sd["fastq_r2"] = r2
        samples.append(sd)

    cfg = req.model_dump()
    cfg["mode"] = "transgene"
    cfg["vcf_path"] = ""
    cfg["ref_path"] = ref_path
    cfg["gff_path"] = gff_path
    cfg["vector_fasta_path"] = vec_path
    cfg["custom_elements"] = clean_custom_elements
    cfg["use_builtin_tdna_panel"] = bool(req.use_builtin_tdna_panel)
    cfg["dedup_pcr"] = bool(req.dedup_pcr)
    cfg["host_mask_pad_bp"] = int(req.host_mask_pad_bp)
    cfg["host_endogenous_exclude_ratio"] = float(req.host_endogenous_exclude_ratio)
    conda_env = (req.conda_env or "mutmap").strip() or "mutmap"
    needs_fastq = bool((wt_r1 and wt_r2) or any(s.get("fastq_r1") and s.get("fastq_r2") for s in samples))
    needs_bam = bool(
        (wt_ap and wt_ap.lower().endswith(".bam"))
        or any((s.get("alignment_path") or "").lower().endswith(".bam") for s in samples)
    )
    resolved_wsl_distro = req.wsl_distro
    if needs_fastq or needs_bam:
        env_info = detect_upstream_env(conda_env=conda_env)
        if not env_info.get("can_run_wsl"):
            env_info = detect_upstream_env(conda_env=conda_env, force_refresh=True, max_attempts=3)
        tools = env_info.get("tools") or {}
        if sys.platform == "win32" and not env_info.get("wsl_ready"):
            raise HTTPException(
                status_code=400,
                detail="转基因 FASTQ/BAM 分析需要 WSL2 与生信工具链。请先点击「一键自动配置本机环境」，或改用已比对的 .sam / .sam.gz 文件。",
            )
        missing_tools: list[str] = []
        if not tools.get("samtools"):
            missing_tools.append("samtools")
        if needs_fastq:
            if not (tools.get("minibwa") or tools.get("bwa") or tools.get("bwa-mem2")):
                missing_tools.append("bwa/minibwa/bwa-mem2")
            if req.data_type == "raw" and not tools.get("fastp"):
                missing_tools.append("fastp")
        if missing_tools:
            if sys.platform == "darwin":
                hint = "请先在工作台点击「一键自动配置」，或双击目录中的「安装上游生信工具_macOS.command」。"
            elif sys.platform == "win32":
                hint = "请先点击「一键自动配置本机环境」。"
            else:
                hint = "请先运行 setup_bioenv.sh 安装所需生信工具。"
            raise HTTPException(
                status_code=400,
                detail=f"转基因 {'FASTQ' if needs_fastq else 'BAM'} 分析缺少生信工具：{', '.join(missing_tools)}。{hint}",
            )
        resolved_wsl_distro = req.wsl_distro or env_info.get("default_distro")

    cfg["conda_env"] = conda_env
    cfg["wsl_distro"] = resolved_wsl_distro
    cfg["work_drive"] = (req.work_drive or "").strip() or None
    cfg["wt_alignment_path"] = wt_ap
    cfg["wt_fastq_r1"] = wt_r1
    cfg["wt_fastq_r2"] = wt_r2
    cfg["samples"] = samples
    cfg["name"] = (req.name or "").strip() or f"TransgeneAudit_{len(samples)}Lines"

    job = _submit_once(cfg)
    return {"job": job}


@router.get("/api/transgene/elements")
def api_transgene_elements():
    from app.transgene_elements import get_builtin_transgene_elements

    items = get_builtin_transgene_elements(include_sequence=False)
    return {"count": len(items), "elements": items}


@router.get("/api/transgene/elements/fasta")
def api_transgene_elements_fasta():
    from app.transgene_elements import render_builtin_tdna_fasta_text

    return Response(
        content=render_builtin_tdna_fasta_text(),
        media_type="text/plain; charset=utf-8",
        headers=_attachment_headers("SeqFree_Common_Plant_Transgene_Elements.fa"),
    )


@router.post("/api/transgene/demo")
def api_transgene_demo(start: bool = False):
    from app.transgene_analyzer import ensure_transgene_demo_dataset

    demo_dir = os.path.join(_ctx("SAMPLE_DIR"), "demo_transgene_check")
    cfg = ensure_transgene_demo_dataset(demo_dir)
    if start:
        job = _submit_once(cfg)
        return {"config": cfg, "job": job}
    return {"config": cfg}


@router.get("/api/jobs/{job_id}/transgene-summary.csv")
def api_download_transgene_summary(job_id: str):
    job = _ctx("job_manager").get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="找不到指定任务。")
    out_dir = job.get("out_dir") or ""
    csv_path = os.path.join(out_dir, "transgene", "transgene_summary.csv")
    if not os.path.isfile(csv_path):
        raise HTTPException(status_code=404, detail="未找到转基因检测总表。")
    return FileResponse(csv_path, filename=f"{job_id}_transgene_summary.csv", media_type="text/csv; charset=utf-8")

