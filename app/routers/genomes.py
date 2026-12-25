"""参考基因组库查询、下载、本地绑定与注释自动匹配路由。"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException

from app.genome_hub import guess_sibling_annotation
from app.models import (
    GenomeLocalBindRequest,
    GenomeStorageRequest,
    ReferenceAnnotationGuessRequest,
)
from app.routers._shared import _ctx

router = APIRouter(tags=["genomes"])


@router.post("/api/reference/guess-annotation")
def api_guess_reference_annotation(req: ReferenceAnnotationGuessRequest):
    """按 GenomeHub 已知配对、同名文件前缀或染色体兼容性自动识别配套 GFF3/GTF。"""
    return guess_sibling_annotation(req.fasta_path, genome_hub=_ctx("genome_hub"))


@router.get("/api/genomes")
def api_list_genomes():
    try:
        return _ctx("genome_hub").list_genomes()
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"扫描参考基因组库失败：{exc}") from exc


@router.post("/api/genomes/{genome_id}/download")
def api_download_genome(genome_id: str):
    try:
        return _ctx("genome_hub").start_download(genome_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"启动下载失败：{exc}") from exc


@router.post("/api/genomes/storage")
def api_set_genome_storage(req: GenomeStorageRequest):
    try:
        new_dir = _ctx("genome_hub").set_storage_dir(req.storage_dir)
        res = _ctx("genome_hub").list_genomes()
        res["storage_dir"] = new_dir
        return res
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"设置存储目录失败：{exc}") from exc


@router.post("/api/genomes/{genome_id}/bind-local")
def api_bind_local_genome(genome_id: str, req: GenomeLocalBindRequest):
    try:
        return _ctx("genome_hub").bind_local_genome(
            genome_id=genome_id,
            fasta_path=req.fasta_path,
            gff_path=req.gff_path,
            name=req.name,
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"关联本机参考基因组失败：{exc}") from exc


@router.delete("/api/genomes/{genome_id}/bind-local")
def api_unbind_local_genome(genome_id: str):
    try:
        return _ctx("genome_hub").unbind_local_genome(genome_id=genome_id)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"取消本机参考基因组关联失败：{exc}") from exc

