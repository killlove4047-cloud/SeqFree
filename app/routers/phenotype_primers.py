"""克隆基因表型知识库、基因型-表型关联查询及 Sanger/KASP/CAPS 引物设计路由。"""

from __future__ import annotations

import os

from fastapi import APIRouter, HTTPException
from fastapi.responses import Response, StreamingResponse

from app.models import (
    BatchPrimerDesignRequest,
    PhenotypeImportRequest,
    PrimerDesignRequest,
)
from app.phenotype_linker import (
    CUSTOM_TEMPLATE_CSV,
    build_genotype_phenotype_analysis,
    query_phenotype_correlations,
    stream_phenotype_correlations_csv,
)
from app.primer_designer import design_batch_variant_markers, design_variant_markers
from app.routers._shared import _attachment_headers, _ctx

router = APIRouter(tags=["phenotype_primers"])


def _collect_nearby_snp_positions(out_dir: str, chrom: str, pos_1: int, radius: int = 500) -> set[int]:
    """从任务结果表中收集目标位点侧翼的已知背景 SNP 坐标，用于引物避让提示。"""
    if not out_dir or not chrom:
        return set()
    lo = max(1, int(pos_1) - max(100, int(radius)))
    hi = int(pos_1) + max(100, int(radius))
    hits: set[int] = set()
    import csv as _csv

    sites_csv = os.path.join(out_dir, "tables", "snp_index_sites_by_chrom.csv")
    if os.path.isfile(sites_csv):
        try:
            with open(sites_csv, "r", encoding="utf-8-sig", errors="replace", newline="") as fh:
                for row in _csv.DictReader(fh):
                    if str(row.get("CHROM") or "") != chrom:
                        continue
                    try:
                        p = int(float(row.get("POS") or 0))
                    except (TypeError, ValueError):
                        continue
                    if lo <= p <= hi:
                        hits.add(p)
            return hits
        except OSError:
            pass

    cand_tsv = os.path.join(out_dir, "candidates", "candidate_variants.tsv")
    if os.path.isfile(cand_tsv):
        try:
            with open(cand_tsv, "r", encoding="utf-8-sig", errors="replace", newline="") as fh:
                for row in _csv.DictReader(fh, delimiter="\t"):
                    if str(row.get("CHROM") or row.get("chrom") or "") != chrom:
                        continue
                    try:
                        p = int(float(row.get("POSI") or row.get("POS") or 0))
                    except (TypeError, ValueError):
                        continue
                    if lo <= p <= hi:
                        hits.add(p)
            return hits
        except OSError:
            pass

    cmp_sqlite = os.path.join(out_dir, "compare", "differential_variants.sqlite3")
    if os.path.isfile(cmp_sqlite):
        try:
            import sqlite3 as _sqlite3

            conn = _sqlite3.connect(f"file:{cmp_sqlite}?mode=ro", uri=True, timeout=5.0)
            try:
                cur = conn.execute(
                    "SELECT pos FROM variants WHERE chrom = ? AND pos BETWEEN ? AND ?",
                    (chrom, lo, hi),
                )
                for (p_val,) in cur:
                    if p_val is not None:
                        hits.add(int(p_val))
            finally:
                conn.close()
            return hits
        except Exception:
            pass

    cmp_vars = os.path.join(out_dir, "compare", "differential_variants.json")
    if os.path.isfile(cmp_vars):
        try:
            from app.json_stream import iter_json_array_objects

            for row in iter_json_array_objects(cmp_vars):
                if str(row.get("chrom") or "") != chrom:
                    continue
                try:
                    p = int(row.get("pos") or 0)
                except (TypeError, ValueError):
                    continue
                if lo <= p <= hi:
                    hits.add(p)
        except Exception:
            pass
    return hits


@router.post("/api/primers/design")
def api_design_primers(req: PrimerDesignRequest):
    fasta_path = (req.fasta_path or "").strip().strip('"').strip("'") or None
    job = _ctx("job_manager").get_job(req.job_id) if req.job_id else None
    if not fasta_path and job:
        fasta_path = (job.get("config") or {}).get("ref_path") or None

    if not fasta_path or not os.path.isfile(fasta_path):
        raise HTTPException(
            status_code=400,
            detail="提取侧翼序列与设计引物需要有效的参考基因组 FASTA 文件。请在下方指定本地 FASTA 路径。",
        )

    known_snps = _collect_nearby_snp_positions(
        job.get("out_dir") or "", req.chrom, req.pos, radius=max(300, req.flank_bp + 100)
    ) if job else None

    try:
        return design_variant_markers(
            fasta_path=fasta_path,
            chrom=req.chrom,
            pos_1=req.pos,
            ref_allele=req.ref,
            alt_allele=req.alt,
            flank_bp=req.flank_bp,
            min_prod=req.min_prod,
            max_prod=req.max_prod,
            opt_tm=req.opt_tm,
            gene_name=req.gene,
            effect=req.effect,
            known_snp_positions=known_snps or None,
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"引物设计失败：{exc}") from exc


@router.post("/api/primers/design-batch")
def api_design_primers_batch(req: BatchPrimerDesignRequest):
    fasta_path = (req.fasta_path or "").strip().strip('"').strip("'") or None
    if not fasta_path and req.job_id:
        job = _ctx("job_manager").get_job(req.job_id)
        if job:
            fasta_path = (job.get("config") or {}).get("ref_path") or None
    if not fasta_path or not os.path.isfile(fasta_path):
        raise HTTPException(
            status_code=400,
            detail="批量设计引物需要有效的参考基因组 FASTA 文件。请先指定本地 FASTA 路径。",
        )
    try:
        return design_batch_variant_markers(
            fasta_path=fasta_path,
            variants=[v.model_dump() for v in req.variants],
            flank_bp=req.flank_bp,
            min_prod=req.min_prod,
            max_prod=req.max_prod,
            opt_tm=req.opt_tm,
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"批量引物设计失败：{exc}") from exc


@router.get("/api/pheno-db/status")
def api_pheno_db_status():
    try:
        return _ctx("phenotype_kb").get_status()
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"读取克隆基因知识库状态失败：{exc}") from exc


@router.post("/api/pheno-db/sync")
def api_pheno_db_sync():
    return _ctx("phenotype_kb").start_online_sync()


@router.post("/api/pheno-db/import")
def api_pheno_db_import(req: PhenotypeImportRequest):
    try:
        return _ctx("phenotype_kb").import_custom_csv(
            file_path=(req.file_path or "").strip().strip('"').strip("'") or None,
            csv_text=req.csv_text,
            db_name=req.db_name,
            replace=req.replace,
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"导入自定义克隆基因库失败：{exc}") from exc


@router.delete("/api/pheno-db/custom")
def api_pheno_db_clear_custom():
    return _ctx("phenotype_kb").clear_custom_db()


@router.get("/api/pheno-db/template")
def api_pheno_db_template():
    return Response(
        content=CUSTOM_TEMPLATE_CSV.encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="custom_cloned_genes_template.csv"'},
    )


@router.get("/api/jobs/{job_id}/phenotype/correlations")
def api_job_phenotype_correlations(
    job_id: str,
    tier: str = "ALL",
    trait_cat: str = "ALL",
    source_scope: str = "ALL",
    impact: str = "ALL",
    chrom: str = "ALL",
    search: str = "",
    sort_by: str = "score",
    page: int = 1,
    page_size: int = 60,
    species: str = "ALL",
):
    job = _ctx("job_manager").get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="找不到指定任务。")
    return query_phenotype_correlations(
        out_dir=job["out_dir"],
        tier=tier,
        trait_cat=trait_cat,
        source_scope=source_scope,
        impact=impact,
        chrom=chrom,
        search=search,
        sort_by=sort_by,
        page=page,
        page_size=page_size,
        species=species,
    )


@router.get("/api/jobs/{job_id}/phenotype/correlations/export")
def api_job_phenotype_correlations_export(
    job_id: str,
    tier: str = "ALL",
    trait_cat: str = "ALL",
    source_scope: str = "ALL",
    impact: str = "ALL",
    chrom: str = "ALL",
    search: str = "",
    species: str = "ALL",
):
    job = _ctx("job_manager").get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="找不到指定任务。")
    filename, chunks = stream_phenotype_correlations_csv(
        out_dir=job["out_dir"],
        tier=tier,
        trait_cat=trait_cat,
        source_scope=source_scope,
        impact=impact,
        chrom=chrom,
        search=search,
        species=species,
    )
    return StreamingResponse(
        chunks,
        media_type="text/csv; charset=utf-8",
        headers=_attachment_headers(filename),
    )


@router.post("/api/jobs/{job_id}/phenotype/refresh")
def api_job_phenotype_refresh(job_id: str):
    job = _ctx("job_manager").get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="找不到指定任务。")
    ph = build_genotype_phenotype_analysis(
        out_dir=job["out_dir"],
        mode=job.get("mode", "mutmap"),
        kb=_ctx("phenotype_kb"),
    )
    ph = dict(ph)
    ph["corr_csv_url"] = f"/runs/{job_id}/out/{ph['corr_csv_rel']}"
    ph["gene_csv_url"] = f"/runs/{job_id}/out/{ph['gene_csv_rel']}"
    if ph.get("plot_rel"):
        ph["plot_url"] = f"/runs/{job_id}/out/{ph['plot_rel']}"
    return {"phenotype": ph}

