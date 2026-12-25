"""SeqFree —— FastAPI 主服务装配入口与本地启动器（路由已按业务领域拆分至 app/routers/）。"""

from __future__ import annotations

import argparse
from contextlib import asynccontextmanager
import logging
import os
import secrets
import shutil
import socket
import sys
import threading
import time
from urllib.parse import urlsplit
import webbrowser

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import Response
from fastapi.staticfiles import StaticFiles
import uvicorn

from app import __version__ as STUDIO_VERSION
from app.genome_hub import GenomeHubManager
from app.models import (  # noqa: F401
    BatchPrimerDesignRequest,
    ExpressAnalyzeRequest,
    FastqDetectTypeRequest,
    FastqInspectRequest,
    FileDialogRequest,
    GenomeLocalBindRequest,
    GenomeStorageRequest,
    JobCreateRequest,
    MultiFileDialogRequest,
    OpenExplorerRequest,
    PhenotypeImportRequest,
    PrimerDesignRequest,
    ReferenceAnnotationGuessRequest,
    TransgeneJobRequest,
    TransgenePairFilesRequest,
    UpstreamConfigRequest,
    VcfArchiveDirRequest,
    VcfInspectRequest,
)
from app.phenotype_linker import PhenotypeKnowledgeBase
from app.result_organizer import resolve_runs_dir
from app.runner import COMPARE_STAGES, JobManager, PIPELINE_STAGES, TRANSGENE_STAGES
from app.ui_locale import read_language
from app.wsl_installer import WslAutoInstaller

# 路由子模块与向后兼容符号导出（供外部调用与既有单测直接通过 app.main 访问）
from app.routers._shared import _attachment_headers, _submit_once, register_main_module  # noqa: F401
from app.routers import genomes as _genomes_router
from app.routers import jobs as _jobs_router
from app.routers import phenotype_primers as _phenotype_primers_router
from app.routers import system as _system_router
from app.routers import transgene as _transgene_router
from app.routers import upstream as _upstream_router

from app.routers.genomes import (  # noqa: F401
    api_bind_local_genome,
    api_download_genome,
    api_guess_reference_annotation,
    api_list_genomes,
    api_set_genome_storage,
    api_unbind_local_genome,
)
from app.routers.jobs import (  # noqa: F401
    BriefProteinAnnotationsRequest,
    BriefProteinGeneItem,
    _job_summary_report,
    api_brief_protein_annotations,
    api_cancel_job,
    api_create_job,
    api_delete_job,
    api_export_publication_plot,
    api_export_sci_bundle,
    api_express_analyze,
    api_express_upload,
    api_get_job,
    api_job_candidate_genes,
    api_job_candidate_genes_export,
    api_job_candidate_variants,
    api_job_candidate_variants_export,
    api_job_chrom_sites,
    api_job_chrom_sites_export,
    api_job_compare_genes,
    api_job_compare_genes_export,
    api_job_compare_variants,
    api_job_compare_variants_export,
    api_job_diagnostics,
    api_job_resources,
    api_job_results,
    api_job_sliding_windows,
    api_job_sliding_windows_export,
    api_job_summary_report,
    api_list_jobs,
    api_organize_job_deliverables,
    api_resume_job,
    api_stream_job,
    api_upstream_result,
    api_vcf_inspect,
)
from app.routers.phenotype_primers import (  # noqa: F401
    _collect_nearby_snp_positions,
    api_design_primers,
    api_design_primers_batch,
    api_job_phenotype_correlations,
    api_job_phenotype_correlations_export,
    api_job_phenotype_refresh,
    api_pheno_db_clear_custom,
    api_pheno_db_import,
    api_pheno_db_status,
    api_pheno_db_sync,
    api_pheno_db_template,
)
from app.routers.system import (  # noqa: F401
    api_demo,
    api_dialog_open,
    api_dialog_open_multi,
    api_explorer_open,
    api_get_runs_dir,
    api_guide_seen,
    api_health,
    api_set_runs_dir,
    api_system_hardware,
    api_system_memory_health_check,
    api_system_pagefile_enable,
    api_system_reboot_windows,
    api_system_wsl_memory_apply,
    save_ui_language,
)
from app.routers.transgene import (  # noqa: F401
    api_create_transgene_job,
    api_download_transgene_summary,
    api_transgene_demo,
    api_transgene_elements,
    api_transgene_elements_fasta,
    api_transgene_pair_files,
)
from app.routers.upstream import (  # noqa: F401
    api_detect_fastq_data_type,
    api_generate_upstream,
    api_inspect_fastq,
    api_run_upstream_wsl,
    api_set_upstream_vcf_archive_dir,
    api_upstream_cache,
    api_upstream_cache_clean,
    api_upstream_demo,
    api_upstream_drives,
    api_upstream_env,
    api_upstream_reusable_bams,
    api_upstream_setup_auto_start,
    api_upstream_setup_bios_check,
    api_upstream_setup_cancel,
    api_upstream_setup_reboot_bios,
    api_upstream_setup_start,
    api_upstream_setup_status,
    api_upstream_vcf_archive,
)

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATIC_DIR = os.path.join(PROJECT_ROOT, "app", "static")
_RUNS_INFO = resolve_runs_dir(PROJECT_ROOT)
RUNS_DIR = _RUNS_INFO["effective_dir"]
SAMPLE_DIR = os.path.join(PROJECT_ROOT, "sample_data")
MUTMAP_EXAMPLE_DIR = os.path.join(PROJECT_ROOT, "vendor", "MutMap-master", "example")

os.makedirs(RUNS_DIR, exist_ok=True)
os.makedirs(SAMPLE_DIR, exist_ok=True)

_LOGGER = logging.getLogger(__name__)
_CSRF_TOKEN = secrets.token_urlsafe(24)
_ALLOW_REMOTE = False
_PLOT_API_SEM = threading.Semaphore(2)
_MAX_UPLOAD_BYTES = int(
    os.environ.get("SEQFREE_MAX_UPLOAD_BYTES")
    or os.environ.get("PHENOBSA_MAX_UPLOAD_BYTES")
    or (2 * 1024**3)
)


def _cleanup_old_uploads(days: int = 7) -> None:
    uploads_root = os.path.join(RUNS_DIR, "_uploads")
    if not os.path.isdir(uploads_root):
        return
    cutoff = time.time() - days * 86400
    try:
        for entry in os.scandir(uploads_root):
            try:
                if entry.is_dir(follow_symlinks=False) and entry.stat().st_mtime < cutoff:
                    shutil.rmtree(entry.path, ignore_errors=True)
            except OSError:
                pass
    except OSError:
        pass


@asynccontextmanager
async def _app_lifespan(_app: FastAPI):
    """服务启动后后台预热知识库并清理过期上传批次。"""
    threading.Thread(target=phenotype_kb._ensure_loaded, name="kb-prewarm", daemon=True).start()
    threading.Thread(target=_cleanup_old_uploads, name="upload-cleanup", daemon=True).start()
    yield


phenotype_kb = PhenotypeKnowledgeBase(project_root=PROJECT_ROOT, runs_dir=RUNS_DIR)
job_manager = JobManager(project_root=PROJECT_ROOT, runs_dir=RUNS_DIR, phenotype_kb=phenotype_kb)
genome_hub = GenomeHubManager(project_root=PROJECT_ROOT, runs_dir=RUNS_DIR)
wsl_installer = WslAutoInstaller(project_root=PROJECT_ROOT, runs_dir=RUNS_DIR)

app = FastAPI(
    title="SeqFree",
    version=STUDIO_VERSION,
    description="SeqFree: Code-free, HPC-free, Fee-free desktop workbench for routine plant resequencing",
    lifespan=_app_lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=r"^https?://(127\.0\.0\.1|localhost)(:\d+)?$",
    allow_methods=["*"],
    allow_headers=["*"],
)
app.add_middleware(GZipMiddleware, minimum_size=1024)


@app.middleware("http")
async def security_and_cache_middleware(request: Request, call_next):
    """本地 Host 防重绑定校验、写操作 CSRF 防护与静态资源缓存控制。"""
    local_hosts = {"127.0.0.1", "localhost", "::1", "testserver"}
    req_host = (request.url.hostname or "").lower()
    if not _ALLOW_REMOTE and req_host and req_host not in local_hosts:
        return Response("Forbidden host", status_code=403)
    host_hdr = (request.headers.get("host") or "").split(":", 1)[0].strip("[]").lower()
    if not _ALLOW_REMOTE and host_hdr and host_hdr not in local_hosts:
        return Response("Forbidden Host header", status_code=403)

    if request.method not in ("GET", "HEAD", "OPTIONS"):
        sfs = (request.headers.get("sec-fetch-site") or "").strip().lower()
        if sfs == "cross-site":
            return Response("Cross-site request blocked", status_code=403)
        origin = request.headers.get("origin")
        if origin:
            try:
                parsed = urlsplit(origin)
                if not _ALLOW_REMOTE and (
                    (parsed.hostname or "").lower() not in local_hosts
                    or (request.url.port is not None and parsed.port != request.url.port)
                ):
                    return Response("Cross-origin request blocked", status_code=403)
            except Exception:
                return Response("Invalid Origin header", status_code=403)
        # 浏览器发起的写请求要求携带页面注入的 CSRF Token（兼容自带 startup 头与测试）
        if (origin or sfs) and request.url.path != "/api/upstream/setup/auto-start":
            tok = request.headers.get("x-seqfree-token") or request.headers.get("x-phenobsa-token") or ""
            if not secrets.compare_digest(tok, _CSRF_TOKEN):
                return Response(
                    "会话已更新（服务可能刚重启），请按 F5 刷新页面后重试 / Session expired after restart; please refresh the page (F5).",
                    status_code=403,
                )

    response = await call_next(request)
    p = request.url.path
    if p == "/" or p.startswith("/static/"):
        if p.startswith("/static/") and request.query_params.get("v") and response.status_code == 200:
            response.headers["Cache-Control"] = "no-cache"
        else:
            response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
            response.headers["Pragma"] = "no-cache"
            response.headers["Expires"] = "0"
    return response


app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
_runs_static = StaticFiles(directory=RUNS_DIR)
app.mount("/runs", _runs_static, name="runs")


@app.get("/")
def serve_index():
    # A package setting also applies on a newly assigned localhost port.
    with open(os.path.join(STATIC_DIR, "index.html"), encoding="utf-8") as index:
        text = index.read()
    text = text.replace("<head>", f'<head>\n  <meta name="phenobsa-token" content="{_CSRF_TOKEN}">', 1)
    language = read_language(RUNS_DIR)
    if language:
        text = text.replace('<html lang="zh-CN">', f'<html lang="zh-CN" data-ui-language="{language}">', 1)
    return Response(content=text, media_type="text/html")


# 注册主模块上下文：当以 `python -m app.main` 或脚本方式启动时，Python 仅将其载入 __main__，
# 必须同步注册到 _shared 与 sys.modules["app.main"]，避免所有路由 _ctx() 报错及重复初始化单例。
_CURRENT_MAIN_MODULE = sys.modules[__name__]
if __name__ == "__main__":
    sys.modules.setdefault("app.main", _CURRENT_MAIN_MODULE)
register_main_module(_CURRENT_MAIN_MODULE)

# 注册按业务领域拆分的 APIRouter（路由路径与行为与拆分前 100% 一致）
app.include_router(_system_router.router)
app.include_router(_transgene_router.router)
app.include_router(_upstream_router.router)
app.include_router(_genomes_router.router)
app.include_router(_phenotype_primers_router.router)
app.include_router(_jobs_router.router)


def _pick_free_port(preferred: int = 18765, host: str = "127.0.0.1") -> int:
    probe_host = "127.0.0.1" if host in ("0.0.0.0", "::", "") else host
    for port in range(preferred, preferred + 50):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind((probe_host, port))
                return port
            except OSError:
                continue
    return preferred


def main() -> None:
    global _ALLOW_REMOTE
    parser = argparse.ArgumentParser(description="启动 SeqFree 零代码植物常规重测序桌面工作台")
    parser.add_argument("--host", default="127.0.0.1", help="监听地址（默认 127.0.0.1）")
    parser.add_argument("--port", type=int, default=0, help="监听端口（0 表示自动从 18765 起分配空闲端口）")
    parser.add_argument("--no-browser", action="store_true", help="启动时不自动打开系统浏览器")
    parser.add_argument("--allow-remote", action="store_true", help="允许非本机回环地址访问（局域网共享时显式启用）")
    args = parser.parse_args()

    local_hosts = {"127.0.0.1", "localhost", "::1"}
    if args.host not in local_hosts and not args.allow_remote:
        raise SystemExit(f"[安全拒绝] 默认仅允许监听本机回环地址，禁止绑定到 {args.host}（如需局域网访问请显式传入 --allow-remote）。")
    _ALLOW_REMOTE = bool(args.allow_remote)

    # 单实例锁：避免多开同时覆写 runs/jobs.json
    lock_fh = None
    lock_path = os.path.join(RUNS_DIR, ".server.lock")
    try:
        lock_fh = open(lock_path, "a+b")
        if sys.platform == "win32":
            import msvcrt
            lock_fh.seek(0)
            msvcrt.locking(lock_fh.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(lock_fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        if lock_fh is not None:
            try:
                lock_fh.close()
            except OSError:
                pass
        active_file = os.path.join(RUNS_DIR, ".active_url.txt")
        existing_url = ""
        if os.path.isfile(active_file):
            try:
                existing_url = open(active_file, "r", encoding="utf-8").read().strip()
            except OSError:
                pass
        print(f"[SeqFree] 检测到工作台实例已在运行：{existing_url or 'http://127.0.0.1:18765'}", flush=True)
        if existing_url and not args.no_browser:
            try:
                webbrowser.open(existing_url)
            except Exception:
                pass
        return

    port = args.port if args.port > 0 else _pick_free_port(18765, args.host)
    browse_host = "127.0.0.1" if args.host in ("0.0.0.0", "::", "") else args.host
    url = f"http://{browse_host}:{port}"
    active_url_path = os.path.join(RUNS_DIR, ".active_url.txt")
    try:
        with open(active_url_path, "w", encoding="utf-8") as _auf:
            _auf.write(url)
    except OSError:
        pass

    try:
        from app.wsl_memory_config import ensure_wsl_memory_config

        wsl_mem_res = ensure_wsl_memory_config(auto_shutdown=True)
        if wsl_mem_res.get("changed") or wsl_mem_res.get("swapfile_dir_created"):
            print(f"[SeqFree] {wsl_mem_res.get('message')}", flush=True)
    except Exception as exc:
        _LOGGER.debug("WSL memory auto-config skipped: %s", exc)

    def _bg_wslg_rdclientax_check():
        try:
            from app.wslg_health import check_and_repair_wslg_rdclientax

            res = check_and_repair_wslg_rdclientax(runs_dir=RUNS_DIR, auto_repair=True)
            st = res.get("status")
            if st in ("repaired", "corrupted_mitigated", "corrupted"):
                print(f"[SeqFree] [WSLg 自检] {res.get('summary')}", flush=True)
        except Exception as exc:
            _LOGGER.debug("WSLg rdclientax.dll health check skipped: %s", exc)

    if sys.platform == "win32":
        threading.Thread(target=_bg_wslg_rdclientax_check, daemon=True).start()

    print("=" * 60, flush=True)
    print(f"  SeqFree v{STUDIO_VERSION} Ready (Bilingual EN / 中文)", flush=True)
    print(f"  Local URL: {url}", flush=True)
    print("  Press Ctrl+C to shut down safely", flush=True)
    print("=" * 60, flush=True)

    if not args.no_browser:
        def _open_later():
            time.sleep(1.1)
            try:
                webbrowser.open(url)
            except Exception:
                pass

        threading.Thread(target=_open_later, daemon=True).start()

    try:
        uvicorn.run(app, host=args.host, port=port, log_level="warning")
    finally:
        try:
            if os.path.isfile(active_url_path):
                os.unlink(active_url_path)
        except OSError:
            pass
        if lock_fh is not None:
            try:
                if sys.platform == "win32":
                    import msvcrt
                    lock_fh.seek(0)
                    msvcrt.locking(lock_fh.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(lock_fh.fileno(), fcntl.LOCK_UN)
                lock_fh.close()
            except OSError:
                pass


if __name__ == "__main__":
    main()
