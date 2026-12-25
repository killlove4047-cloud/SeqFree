"""任务队列、子进程调度、日志流式推送、进度阶段追踪与结果汇总管理器。"""

from __future__ import annotations

import asyncio
from contextlib import contextmanager
from collections import deque
from itertools import islice
import csv
from datetime import datetime
import gc
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
from typing import Any, Optional
from urllib.parse import quote
import uuid

from app.chrom_stats import candidate_counts
from app import __version__ as STUDIO_VERSION
from app.wsl_transport import bash_command, stop_input
from app.result_integrity import inspect_core_outputs

_WIN_RESERVED_NAMES = frozenset(
    {"CON", "PRN", "AUX", "NUL"}
    | {f"COM{i}" for i in range(1, 10)}
    | {f"LPT{i}" for i in range(1, 10)}
)
_SYSTEM_RUN_SUBDIRS = frozenset(
    {"_uploads", "vcf_archive", "pheno_kb", "detached_work", "genomes", "genome", "tmp", "temp"}
)
_JSON_INCOMPLETE = object()
_FOLDER_TS_RE = re.compile(r"(?:^|_)(\d{8})_(\d{6})(?:_[0-9a-fA-F]{4,8})?$")
_GENERIC_VCF_TOKENS = frozenset({"mutmap_input", "input", "variants", "merged", "joint", "sample", "vcf"})
_GENERIC_MUTANT_NAMES = frozenset({"mutant", "mutant_bulk", "bulk", "sample2", "mut", "target"})
_GENERIC_REF_TOKENS = frozenset({
    "ref", "reference", "genome", "assembly", "chr", "chrom",
    "contigs", "scaffolds", "fasta", "fa", "fna", "test",
    "demo", "demo_ref", "mutmap_ref", "official_demo_ref",
})

_CATALOG_SPECIES_EN: dict[str, str] = {
    "oryza sativa (japonica)": "Rice",
    "oryza sativa (indica)": "Rice",
    "zea mays": "Maize",
    "triticum aestivum": "Wheat",
    "sorghum bicolor": "Sorghum",
    "hordeum vulgare": "Barley",
    "setaria italica": "Foxtail",
    "glycine max": "Soybean",
    "brassica napus": "Rapeseed",
    "gossypium hirsutum": "Cotton",
    "arachis hypogaea": "Peanut",
    "solanum lycopersicum": "Tomato",
    "cucumis sativus": "Cucumber",
    "brassica rapa": "Cabbage",
    "solanum tuberosum": "Potato",
    "capsicum annuum": "Pepper",
    "arabidopsis thaliana": "Arabidopsis",
}

_SPECIES_KEYWORD_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("Arabidopsis", ("arabidopsis", "tair10", "tair", "araport", "拟南芥")),
    ("Rice", ("oryza", "rice", "nip_msu", "nip_rap", "nipponbare", "irgsp", "msu7", "rapdb", "r498", "mh63", "zs97", "zh11", "9311", "93-11", "水稻", "粳稻", "籼稻")),
    ("Maize", ("maize", "zea_mays", "zm-b73", "b73", "nam-5", "玉米")),
    ("Wheat", ("wheat", "triticum", "iwgsc", "chinese_spring", "小麦")),
    ("Sorghum", ("sorghum", "btx623", "高粱")),
    ("Barley", ("barley", "hordeum", "morex", "大麦")),
    ("Foxtail", ("foxtail", "setaria", "yugu1", "谷子")),
    ("Soybean", ("soybean", "glycine_max", "wm82", "w82", "soyzh13", "大豆")),
    ("Rapeseed", ("rapeseed", "brassica_napus", "bnapus", "油菜")),
    ("Cotton", ("cotton", "gossypium", "tm-1", "tm1", "棉花", "陆地棉")),
    ("Peanut", ("peanut", "arachis", "tifrunner", "花生")),
    ("Tomato", ("tomato", "solanum_lycopersicum", "sl3.0", "sl3_", "itag", "番茄")),
    ("Cucumber", ("cucumber", "cucumis", "9930", "黄瓜")),
    ("Cabbage", ("cabbage", "brassica_rapa", "brapa", "大白菜")),
    ("Potato", ("potato", "solanum_tuberosum", "soltub", "马铃薯", "土豆")),
    ("Pepper", ("pepper", "capsicum", "zunla", "辣椒")),
    ("Watermelon", ("watermelon", "citrullus", "西瓜")),
    ("Tobacco", ("tobacco", "nicotiana", "烟草")),
)


def _match_species_keywords(text: str) -> str:
    low = (text or "").strip().lower()
    if not low:
        return ""
    for sp_en, kws in _SPECIES_KEYWORD_RULES:
        for kw in kws:
            if kw.isascii() and len(kw) <= 4:
                if re.search(rf"(?<![a-z0-9]){re.escape(kw)}(?![a-z0-9])", low):
                    return sp_en
            elif kw in low:
                return sp_en
    return ""


def _any_path_parts(path_text: str) -> tuple[str, str]:
    clean = (path_text or "").strip().strip('"').strip("'").replace("\\", "/").rstrip("/")
    if not clean:
        return "", ""
    parts = [p for p in clean.split("/") if p]
    fname = parts[-1].lower() if parts else ""
    parent = parts[-2].lower() if len(parts) >= 2 else ""
    return fname, parent


def _match_catalog_species(path_text: str) -> str:
    fname, parent = _any_path_parts(path_text)
    if not fname:
        return ""
    try:
        from app.genome_hub import GENOME_CATALOG
    except Exception:
        return ""
    for entry in GENOME_CATALOG:
        fa = (entry.get("fasta_filename") or "").lower()
        gff = (entry.get("gff_filename") or "").lower()
        folder = (entry.get("folder") or "").lower()
        if fname in (fa, gff) or (folder and parent == folder):
            sp_raw = (entry.get("species") or "").strip().lower()
            if sp_raw in _CATALOG_SPECIES_EN:
                return _CATALOG_SPECIES_EN[sp_raw]
    return ""


def derive_species_folder_token(config: dict[str, Any]) -> str:
    """从配置及参考基因组/GFF3/VCF 文件名推断简洁英文物种名，用于任务目录归类。"""
    from app.upstream_pipeline import _extract_clean_sample_token, _sanitize_file_token

    explicit_sp = str(config.get("species") or "").strip()
    if explicit_sp:
        matched = _match_species_keywords(explicit_sp)
        if matched:
            return matched
        cleaned = _sanitize_file_token(explicit_sp, max_len=24)
        if cleaned:
            return cleaned

    ref_path = str(config.get("ref_path") or "").strip()
    gff_path = str(config.get("gff_path") or "").strip()
    for path_val in (ref_path, gff_path):
        if path_val:
            sp = _match_catalog_species(path_val)
            if sp:
                return sp

    for path_val in (ref_path, gff_path):
        if path_val:
            sp = _match_species_keywords(path_val)
            if sp:
                return sp

    for key in ("wt_bam_path", "vcf_path"):
        raw = str(config.get(key) or "").strip()
        if raw:
            fname, _ = _any_path_parts(raw)
            sp = _match_species_keywords(fname)
            if sp:
                return sp

    if ref_path:
        ref_tok = _extract_clean_sample_token(ref_path, max_len=24)
        if ref_tok and ref_tok.lower() not in _GENERIC_REF_TOKENS:
            return _sanitize_file_token(ref_tok, max_len=24)

    return ""


def _combine_species_and_sample(species_tok: str, sample_tok: str) -> str:
    if species_tok and sample_tok:
        s_low = sample_tok.lower()
        sp_low = species_tok.lower()
        if s_low == sp_low or any(s_low.startswith(sp_low + sep) for sep in ("_", "-", ".")):
            return sample_tok
        return f"{species_tok}_{sample_tok}"
    return sample_tok or species_tok


def derive_job_folder_prefix(config: dict[str, Any]) -> str:
    """从物种与突变体/待测材料文件名推导任务目录前缀，确保结果目录易辨识且跨 Windows/WSL/URL 安全。"""
    from app.upstream_pipeline import _extract_clean_sample_token, _sanitize_file_token

    def _clean_token(tok: str) -> str:
        s = re.sub(r"\.{2,}", ".", tok or "").strip("._-")
        if not s:
            return ""
        base = s.split(".", 1)[0].upper()
        if base in _WIN_RESERVED_NAMES:
            s = f"mut_{s}"
        return s

    sample_tok = ""
    s2_src = (config.get("sample2_r1") or config.get("sample2_r2") or "").strip()
    if s2_src:
        sample_tok = _clean_token(_extract_clean_sample_token(str(s2_src), max_len=40))

    if not sample_tok and config.get("compare_input_mode") == "two_genomes":
        q_fa = (config.get("query_genome_path") or "").strip()
        if q_fa:
            sample_tok = _clean_token(_extract_clean_sample_token(str(q_fa), max_len=40))

    if not sample_tok and config.get("mode") == "transgene":
        tg_samples = [s for s in (config.get("samples") or []) if isinstance(s, dict)]
        if tg_samples:
            first_name = _clean_token(_sanitize_file_token(str(tg_samples[0].get("name") or ""), max_len=32))
            if not first_name:
                src0 = str(tg_samples[0].get("fastq_r1") or tg_samples[0].get("alignment_path") or "").strip()
                if src0:
                    first_name = _clean_token(_extract_clean_sample_token(src0, max_len=32))
            if first_name:
                sample_tok = first_name if len(tg_samples) == 1 else f"{first_name}_{len(tg_samples)}Lines"

    if not sample_tok:
        vcf_src = (config.get("vcf_path") or "").strip()
        if vcf_src:
            vcf_tok = _clean_token(_extract_clean_sample_token(str(vcf_src), max_len=40))
            if vcf_tok.lower() in _GENERIC_VCF_TOKENS:
                s2_name = _clean_token(_sanitize_file_token(str(config.get("sample2_name") or ""), max_len=40))
                if s2_name and s2_name.lower() not in _GENERIC_MUTANT_NAMES:
                    sample_tok = s2_name
            if not sample_tok and vcf_tok:
                sample_tok = vcf_tok

    if not sample_tok:
        s2_name = _clean_token(_sanitize_file_token(str(config.get("sample2_name") or ""), max_len=40))
        if s2_name:
            sample_tok = s2_name

    if not sample_tok:
        name_tok = _clean_token(_sanitize_file_token(str(config.get("name") or ""), max_len=40))
        if name_tok:
            sample_tok = name_tok

    species_tok = derive_species_folder_token(config)
    return _combine_species_and_sample(species_tok, sample_tok)


PIPELINE_STAGES = [
    {"id": "prepare", "label": "VCF 预处理", "progress": 10},
    {"id": "annotate", "label": "GFF3 注释", "progress": 24},
    {"id": "depth", "label": "深度与调参", "progress": 38},
    {"id": "index", "label": "SNP-index", "progress": 54},
    {"id": "window", "label": "滑窗候选区", "progress": 68},
    {"id": "plot", "label": "出版级绘图", "progress": 80},
    {"id": "report", "label": "交互报告", "progress": 83},
    {"id": "chrom_stats", "label": "位点统计", "progress": 87},
    {"id": "multi_method", "label": "多算法验证", "progress": 91},
    {"id": "phenotype", "label": "克隆库关联", "progress": 97},
    {"id": "phenotype_plot", "label": "表型统计绘图", "progress": 98},
    {"id": "finalize", "label": "结果校验收尾", "progress": 99},
]

COMPARE_STAGES = [
    {"id": "prepare", "label": "读取与质控", "progress": 16},
    {"id": "compare", "label": "差异位点检出", "progress": 42},
    {"id": "annotate", "label": "GFF3 基因注释", "progress": 68},
    {"id": "genes", "label": "突变基因汇总", "progress": 84},
    {"id": "plot", "label": "图表与文件导出", "progress": 94},
    {"id": "phenotype", "label": "克隆库关联", "progress": 97},
    {"id": "phenotype_plot", "label": "表型统计绘图", "progress": 98},
    {"id": "finalize", "label": "结果校验收尾", "progress": 99},
]

TRANSGENE_STAGES = [
    {"id": "prepare", "label": "读取参考与载体库", "progress": 12},
    {"id": "screen", "label": "转基因成分与插入位点检测", "progress": 75},
    {"id": "plot", "label": "生成报告图表与明细表", "progress": 92},
    {"id": "finalize", "label": "结果校验收尾", "progress": 99},
]

STAGE_LABELS = {s["id"]: s["label"] for s in PIPELINE_STAGES}
for _cs in (*COMPARE_STAGES, *TRANSGENE_STAGES):
    STAGE_LABELS.setdefault(_cs["id"], _cs["label"])
STAGE_LABELS["queued"] = "等待启动"
STAGE_LABELS["align"] = "FASTQ 合并载体比对"
STAGE_LABELS["genome_align"] = "双基因组比对"
STAGE_LABELS["done"] = "分析完成"
STAGE_LABELS["failed"] = "运行失败"
STAGE_LABELS["cancelled"] = "已手动终止"


def stages_for_mode(mode: Optional[str]) -> list[dict[str, Any]]:
    if mode == "compare":
        return COMPARE_STAGES
    if mode == "transgene":
        return TRANSGENE_STAGES
    return PIPELINE_STAGES


def _job_stages(mode, config):
    base = stages_for_mode(mode)
    if mode == "transgene":
        has_fq = bool((config or {}).get("wt_fastq_r1")) or any(
            (s or {}).get("fastq_r1") for s in ((config or {}).get("samples") or [])
        )
        if has_fq:
            out: list[dict[str, Any]] = []
            for st in base:
                out.append(st)
                if st.get("id") == "prepare":
                    out.append({"id": "align", "label": "FASTQ 合并载体比对", "progress": 40})
            return out
        return base
    if (config or {}).get("job_type") == "fastq_wsl":
        return [{"id": "upstream", "label": "FASTQ → VCF", "progress": 4}, *base]
    if mode == "compare" and (config or {}).get("compare_input_mode") == "two_genomes":
        return [{"id": "genome_align", "label": "双基因组比对", "progress": 28}, *base]
    return base


def _error_summary(lines: list[str], ret: int) -> str:
    """Keep actionable diagnostics. Tracebacks stay available in job.log."""
    useful = []
    for msg in lines:
        msg = msg.strip().removeprefix("[ERROR] ").strip()
        if not msg or msg.startswith(("Traceback", 'File "', "raise ", "During handling")):
            continue
        msg = re.sub(r"^(?:\w*Error|Exception):\s+", "", msg)
        if msg not in useful:
            useful.append(msg[:480])
    if not useful:
        return f"分析进程异常退出（退出码 {ret}）。请查看下方日志。"
    code = [m for m in useful if m.startswith("WSL2 上游流程已停止")]
    concrete = [m for m in useful if m not in code and not m.startswith("上游处理失败，退出码")]
    return "\n".join((concrete or [m for m in useful if m not in code])[-2:] + code[-1:])


def _attach_display_paths(job: dict[str, Any]) -> dict[str, Any]:
    """为任务快照附加平铺交付目录 flat_dir 与界面展示目录 display_dir（优先 00_核心结果直达）。"""
    out_dir = str(job.get("out_dir") or "").strip()
    flat_dir = ""
    if out_dir:
        cand = os.path.join(os.path.dirname(out_dir), "00_核心结果直达")
        try:
            if os.path.isdir(cand) and os.listdir(cand):
                flat_dir = cand
        except OSError:
            pass
    job["flat_dir"] = flat_dir
    job["display_dir"] = flat_dir or out_dir
    return job


def _collect_monitored_paths(cfg: dict[str, Any], stage: str, out_dir: str) -> list[str]:
    """收集当前阶段需要持续在线校验的输入/工作路径，用于检测外置硬盘热拔出。"""
    cfg = cfg or {}
    paths: list[str] = []
    seen: set[str] = set()

    def _add(val: Any) -> None:
        s = str(val or "").strip()
        if not s:
            return
        norm = os.path.normcase(os.path.abspath(s))
        if norm not in seen:
            seen.add(norm)
            paths.append(s)

    is_transgene = cfg.get("mode") == "transgene"
    is_fastq = cfg.get("job_type") == "fastq_wsl"

    if is_transgene:
        if stage in ("queued", "prepare", "align", ""):
            keys = (
                "ref_path", "gff_path", "vector_fasta_path",
                "wt_alignment_path", "wt_fastq_r1", "wt_fastq_r2",
                "upstream_work_dir",
            )
            sample_keys = ("alignment_path", "fastq_r1", "fastq_r2")
        elif stage == "screen":
            keys = (
                "ref_path", "gff_path", "vector_fasta_path",
                "wt_alignment_path", "upstream_work_dir",
            )
            sample_keys = ("alignment_path",)
        else:
            keys = ("ref_path", "gff_path", "vector_fasta_path", "upstream_work_dir")
            sample_keys = ()

        for k in keys:
            _add(cfg.get(k))
        if sample_keys:
            for smp in cfg.get("samples") or []:
                if isinstance(smp, dict):
                    for sk in sample_keys:
                        _add(smp.get(sk))
    else:
        if is_fastq and stage in ("queued", "upstream", ""):
            keys = (
                "sample1_r1", "sample1_r2", "sample2_r1", "sample2_r2",
                "wt_bam_path", "ref_path", "gff_path", "target_bed_path", "upstream_work_dir",
            )
        elif is_fastq:
            keys = ("ref_path", "gff_path")
        else:
            keys = (
                "vcf_path", "wt_vcf_path", "ref_path", "gff_path",
                "ref_genome_path", "query_genome_path",
            )
        for k in keys:
            _add(cfg.get(k))

    if out_dir:
        _add(out_dir)
    return paths


def _is_path_online(path_val: str) -> bool:
    """检查目标路径及其所在盘符根目录是否仍在线可访问。"""
    try:
        drive, _ = os.path.splitdrive(os.path.abspath(path_val))
        if drive and not os.path.exists(drive + os.sep):
            return False
        return os.path.exists(path_val)
    except OSError:
        return False


def _now_iso() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _read_json_dict_strict(path: str) -> Any:
    """只读解析 JSON 字典：文件不存在返回 None，正在写入/截断或解析失败返回 _JSON_INCOMPLETE。"""
    if not os.path.isfile(path):
        return None
    try:
        with open(path, "r", encoding="utf-8") as fh:
            obj = json.load(fh)
        return obj if isinstance(obj, dict) else _JSON_INCOMPLETE
    except (OSError, ValueError):
        return _JSON_INCOMPLETE


def _parse_folder_timestamp(folder_name: str) -> Optional[str]:
    m = _FOLDER_TS_RE.search(folder_name or "")
    if not m:
        return None
    try:
        dt = datetime.strptime(f"{m.group(1)}_{m.group(2)}", "%Y%m%d_%H%M%S")
        return dt.strftime("%Y-%m-%d %H:%M:%S")
    except ValueError:
        return None


def _dir_scan_signature(job_dir: str) -> tuple[int, int]:
    """返回 (任务目录 mtime_ns, out 目录 mtime_ns)，用于跳过无变化的非结果目录。"""
    try:
        d_mtime = os.stat(job_dir).st_mtime_ns
    except OSError:
        d_mtime = 0
    out_dir = os.path.join(job_dir, "out")
    try:
        o_mtime = os.stat(out_dir).st_mtime_ns
    except OSError:
        o_mtime = 0
    return (d_mtime, o_mtime)


def _deleted_dir_signature(job_dir: str) -> Optional[tuple[int, int, int]]:
    """返回删除残留目录的身份签名 (inode, ctime_ns, out_mtime_ns)，防文件锁残留导致任务幽灵复活。"""
    try:
        st = os.stat(job_dir)
    except OSError:
        return None
    out_dir = os.path.join(job_dir, "out")
    try:
        o_mtime = os.stat(out_dir).st_mtime_ns
    except OSError:
        o_mtime = 0
    return (st.st_ino, st.st_ctime_ns, o_mtime)


def _job_uses_wsl(cfg: dict[str, Any]) -> bool:
    """判断任务是否可能调用 WSL2 执行重型比对/分析（用于任务结束后按需回收 Linux 页缓存）。"""
    cfg = cfg or {}
    if cfg.get("job_type") == "fastq_wsl":
        return True
    if cfg.get("mode") == "transgene":
        if str(cfg.get("wt_fastq_r1") or "").strip():
            return True
        if any(isinstance(s, dict) and str(s.get("fastq_r1") or "").strip() for s in (cfg.get("samples") or [])):
            return True
    if cfg.get("mode") == "compare" and cfg.get("compare_input_mode") == "two_genomes":
        if str(cfg.get("genome_engine") or "auto").strip().lower() != "python_native":
            return True
    return False


def reclaim_wsl_page_cache(wsl_distro: Optional[str] = None, timeout_sec: float = 8.0) -> bool:
    """静默回收 WSL2 Linux 内核页缓存（不删除任何磁盘文件、不强关其他 WSL 终端）。"""
    if sys.platform != "win32":
        return False
    if os.environ.get("SEQFREE_SKIP_WSL_DROP_CACHES", "").strip() == "1":
        return False
    wsl_exe = shutil.which("wsl")
    if not wsl_exe:
        return False
    distro = str(wsl_distro or "").strip()
    cmd = [wsl_exe]
    if distro:
        cmd.extend(["-d", distro])
    cmd.extend([
        "-u", "root", "--", "sh", "-c",
        "sync; if [ -w /proc/sys/vm/drop_caches ]; then echo 3 > /proc/sys/vm/drop_caches; fi",
    ])
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        proc = subprocess.run(
            cmd,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=timeout_sec,
            creationflags=creationflags,
        )
        return proc.returncode == 0
    except Exception:
        return False


class JobManager:
    def __init__(self, project_root: str, runs_dir: str, phenotype_kb: Any = None):
        self.project_root = project_root
        self.runs_dir = runs_dir
        self.phenotype_kb = phenotype_kb
        os.makedirs(self.runs_dir, exist_ok=True)
        self.index_path = os.path.join(self.runs_dir, "jobs.json")
        self._lock = threading.RLock()
        self._jobs: dict[str, dict[str, Any]] = {}
        self._procs: dict[str, subprocess.Popen] = {}
        self._logs: dict[str, deque[str]] = {}
        self._log_chars: dict[str, int] = {}
        self._log_max_chars = 512 * 1024
        # FASTQ 与 VCF 共用单任务资源预算，保守限制并发，避免争抢内存。
        self._heavy_sem = threading.Semaphore(1)
        self._vcf_sem = self._heavy_sem  # shared budget: never run a VCF alongside FASTQ
        self._job_meta: dict[str, dict[str, Any]] = {}
        self._run_tokens: dict[str, str] = {}
        self._last_activity: dict[str, float] = {}
        self._log_totals: dict[str, int] = {}
        self._log_max_lines = 3000
        self._watchdog_interval = 2.5
        self._changing = set()
        self._ignored_scan_sigs: dict[str, tuple[int, int]] = {}
        self._suppressed_deleted: dict[str, tuple[int, int, int]] = {}
        self._last_auto_scan_ts: float = 0.0
        self._load_index()

    def _rehome_portable_path(self, path_val: Any) -> Any:
        if not isinstance(path_val, str) or not path_val.strip():
            return path_val
        norm_runs = os.path.abspath(self.runs_dir)
        m = re.search(r"[\\/]runs[\\/](.+)$", path_val.strip(), re.IGNORECASE)
        if m:
            cand = os.path.join(norm_runs, *re.split(r"[\\/]+", m.group(1)))
            if os.path.exists(cand) and os.path.abspath(path_val) != os.path.abspath(cand):
                return cand
        return path_val

    def _rehome_job_path(self, path_val: Any, folder_name: str, old_job_id: str = "") -> Any:
        """便携路径重定位：先按原 runs 相对路径匹配，若目录被改名拷入再按新 folder_name 尝试匹配。"""
        if not isinstance(path_val, str) or not path_val.strip():
            return path_val
        rehomed = self._rehome_portable_path(path_val)
        if rehomed != path_val:
            return rehomed
        if old_job_id and old_job_id != folder_name:
            m = re.search(
                rf"[\\/]runs[\\/]{re.escape(old_job_id)}[\\/](.+)$",
                path_val.strip(),
                re.IGNORECASE,
            )
            if m:
                cand = os.path.join(os.path.abspath(self.runs_dir), folder_name, *re.split(r"[\\/]+", m.group(1)))
                if os.path.exists(cand):
                    return cand
        return path_val

    def _build_recovered_job(self, folder_name: str, job_dir: str) -> tuple[Optional[dict[str, Any]], bool]:
        """从 runs/<folder_name> 产物目录只读重建已完成任务记录；返回 (job_dict, should_cache_ignore)。"""
        out_dir = os.path.join(job_dir, "out")
        if (
            not os.path.isdir(out_dir)
            or os.path.islink(out_dir)
            or getattr(os.path, "isjunction", lambda p: False)(out_dir)
        ):
            return None, True

        summary_path = os.path.join(out_dir, "summary.json")
        cmp_path = os.path.join(out_dir, "compare", "compare_summary.json")
        tg_path = os.path.join(out_dir, "transgene", "transgene_summary.json")
        payload_path = os.path.join(job_dir, "payload.json")
        worker_res_path = os.path.join(job_dir, "worker_result.json")

        summary = _read_json_dict_strict(summary_path)
        cmp_summary = _read_json_dict_strict(cmp_path)
        tg_summary = _read_json_dict_strict(tg_path)
        if _JSON_INCOMPLETE in (summary, cmp_summary, tg_summary):
            return None, False
        if summary is None and cmp_summary is None and tg_summary is None:
            return None, True

        payload = _read_json_dict_strict(payload_path)
        worker_res = _read_json_dict_strict(worker_res_path)
        if _JSON_INCOMPLETE in (payload, worker_res):
            return None, False

        cfg: dict[str, Any] = dict((payload or {}).get("config") or {})
        old_job_id = str((payload or {}).get("job_id") or "").strip()
        compute_env: dict[str, Any] = dict((payload or {}).get("compute_env") or {})

        cfg_mode = str(cfg.get("mode") or "").strip().lower()
        sum_mode = str((summary or {}).get("mode") or "").strip().lower()
        wr_mode = str((worker_res or {}).get("mode") or "").strip().lower()

        if tg_summary is not None or "transgene" in (cfg_mode, sum_mode, wr_mode):
            mode = "transgene"
            has_tg_marker = tg_summary is not None or (
                summary is not None and any(k in summary for k in ("n_samples", "n_detected_elements", "n_insertion_loci"))
            )
            if not has_tg_marker:
                return None, True
        elif cmp_summary is not None or "compare" in (cfg_mode, sum_mode, wr_mode):
            mode = "compare"
            if cmp_summary is None:
                return None, False
        else:
            has_mutmap_marker = summary is not None and (
                any(k in summary for k in ("n_variants_kept", "candidate_regions", "parameters", "n_windows", "filter_summary"))
                or os.path.isfile(os.path.join(out_dir, "tables", "snp_index.tsv"))
            )
            if not has_mutmap_marker:
                return None, True
            params_obj = (summary or {}).get("parameters") or {}
            if (
                cfg_mode == "mutmap_plus"
                or sum_mode == "mutmap_plus"
                or wr_mode == "mutmap_plus"
                or (isinstance(params_obj, dict) and bool(params_obj.get("mutmap_plus")))
            ):
                mode = "mutmap_plus"
            else:
                mode = "mutmap"

        cfg["mode"] = mode
        if mode == "compare" and not cfg.get("compare_input_mode"):
            inferred_cim = (
                (summary or {}).get("compare_input_mode")
                or (cmp_summary or {}).get("input_mode")
                or ("two_genomes" if os.path.isfile(os.path.join(out_dir, "compare", "genome_alignment_stats.json")) else "")
            )
            if inferred_cim:
                cfg["compare_input_mode"] = inferred_cim
        if mode in ("mutmap", "mutmap_plus") and isinstance((summary or {}).get("parameters"), dict):
            sp = summary["parameters"]
            if not cfg.get("gff_path") and sp.get("gff"):
                cfg["gff_path"] = sp["gff"]
            if not cfg.get("ref_path") and sp.get("ref"):
                cfg["ref_path"] = sp["ref"]
            if not cfg.get("vcf_path") and sp.get("vcf"):
                cfg["vcf_path"] = sp["vcf"]

        for ck in (
            "vcf_path", "wt_vcf_path", "ref_path", "fasta_path", "gff_path",
            "ref_genome_path", "query_genome_path", "vector_fasta_path", "wt_alignment_path",
        ):
            if cfg.get(ck):
                cfg[ck] = self._rehome_job_path(cfg[ck], folder_name, old_job_id)

        vcf_name = str(cfg.get("vcf_name") or "").strip()
        if not vcf_name:
            if mode == "compare" and cfg.get("compare_input_mode") == "two_genomes":
                r_bn = os.path.basename(str(cfg.get("ref_genome_path") or ""))
                q_bn = os.path.basename(str(cfg.get("query_genome_path") or ""))
                vcf_name = f"{r_bn} vs {q_bn}".strip(" vs")
            elif mode != "transgene":
                vcf_name = os.path.basename(str(cfg.get("vcf_path") or cfg.get("sample2_r1") or ""))

        display_name = str(cfg.get("name") or "").strip()
        if not display_name:
            if mode == "compare" and cfg.get("compare_input_mode") == "two_genomes":
                s1 = str(cfg.get("sample1_name") or os.path.basename(str(cfg.get("ref_genome_path") or ""))).strip()
                s2 = str(cfg.get("sample2_name") or os.path.basename(str(cfg.get("query_genome_path") or ""))).strip()
                display_name = f"双基因组对比 - {s2} vs {s1}" if (s1 and s2) else folder_name
            else:
                display_name = folder_name

        has_gff = bool(str(cfg.get("gff_path") or "").strip())
        if not has_gff:
            ann_stats = (summary or {}).get("annotation_stats") or (cmp_summary or {}).get("annotation_stats")
            if isinstance(ann_stats, dict) and any(v for v in ann_stats.values()):
                has_gff = True

        # 推断原始创建/完成时间与耗时
        fin_mtimes: list[float] = []
        for p in (summary_path, cmp_path, tg_path, worker_res_path, os.path.join(out_dir, "report.html")):
            try:
                if os.path.isfile(p):
                    fin_mtimes.append(os.path.getmtime(p))
            except OSError:
                pass
        try:
            dir_mtime = os.path.getmtime(job_dir)
        except OSError:
            dir_mtime = time.time()
        fin_ts = max(fin_mtimes) if fin_mtimes else dir_mtime

        pay_ts: Optional[float] = None
        try:
            if os.path.isfile(payload_path):
                pay_ts = os.path.getmtime(payload_path)
        except OSError:
            pass

        created_at = _parse_folder_timestamp(folder_name)
        if not created_at:
            base_ts = min(t for t in (pay_ts, fin_ts, dir_mtime) if t is not None)
            created_at = datetime.fromtimestamp(base_ts).strftime("%Y-%m-%d %H:%M:%S")
        finished_at = datetime.fromtimestamp(fin_ts).strftime("%Y-%m-%d %H:%M:%S")
        duration_sec: Optional[float] = None
        if pay_ts is not None and 1.0 <= (fin_ts - pay_ts) <= 14 * 86400:
            duration_sec = round(fin_ts - pay_ts, 2)

        active_stages = _job_stages(mode, cfg)
        has_mm = os.path.isfile(os.path.join(out_dir, "multi_method", "multi_method_summary.json"))
        stage_states = {
            s["id"]: (
                "skipped"
                if (s["id"] == "annotate" and not has_gff and mode != "compare")
                or (s["id"] == "multi_method" and not has_mm and not cfg.get("multi_method", True))
                else "done"
            )
            for s in active_stages
        }

        job: dict[str, Any] = {
            "id": folder_name,
            "name": display_name,
            "mode": mode,
            "stages": active_stages,
            "status": "completed",
            "stage": "done",
            "stage_label": STAGE_LABELS["done"],
            "stage_states": stage_states,
            "progress": 100,
            "created_at": created_at,
            "software_version": str((summary or {}).get("version") or STUDIO_VERSION),
            "compute_env": compute_env,
            "started_at": created_at,
            "finished_at": finished_at,
            "duration_sec": duration_sec,
            "eta_sec": None,
            "error": None,
            "vcf_name": vcf_name,
            "has_gff": has_gff,
            "n_variants_kept": None,
            "n_candidate_regions": None,
            "n_mutated_genes": None,
            "n_coding_genes": None,
            "n_high_impact": None,
            "has_report": False,
            "out_dir": out_dir,
            "config": cfg,
            "recovered_from_disk": True,
        }

        # 若目录内带回了上游生成的 VCF，顺手补登记以便结果页下载
        local_vcf_dir = os.path.join(job_dir, "upstream", "work", "vcf")
        if os.path.isdir(local_vcf_dir):
            try:
                vcfs = [
                    os.path.join(local_vcf_dir, f)
                    for f in os.listdir(local_vcf_dir)
                    if f.lower().endswith((".vcf.gz", ".vcf.bgz")) and os.path.isfile(os.path.join(local_vcf_dir, f))
                ]
                if len(vcfs) == 1:
                    job["upstream_vcf_path"] = vcfs[0]
            except OSError:
                pass

        self._enrich_completed_job_unlocked(job, out_dir)

        # 兜底兼容缺少 out/summary.json 但有 compare_summary.json / transgene_summary.json 的旧目录
        if mode == "compare" and isinstance(cmp_summary, dict):
            kpi = cmp_summary.get("kpi") if isinstance(cmp_summary.get("kpi"), dict) else {}
            if job.get("n_variants_kept") is None:
                val = kpi.get("total_differential_variants", kpi.get("n_variants_kept"))
                if val is not None:
                    job["n_variants_kept"] = val
            if job.get("n_mutated_genes") is None:
                val = kpi.get("mutated_genes", kpi.get("n_mutated_genes"))
                if val is not None:
                    job["n_mutated_genes"] = val
            if job.get("n_coding_genes") is None:
                val = kpi.get("coding_mutated_genes", kpi.get("n_coding_genes"))
                if val is not None:
                    job["n_coding_genes"] = val
            if job.get("n_high_impact") is None:
                val = kpi.get("high_impact_variants", kpi.get("n_high_impact"))
                if val is not None:
                    job["n_high_impact"] = val
            if job.get("n_candidate_regions") is None:
                job["n_candidate_regions"] = 0
        elif mode == "transgene" and isinstance(tg_summary, dict):
            if job.get("n_variants_kept") is None:
                job["n_variants_kept"] = tg_summary.get("n_detected_elements", 0)
            if job.get("n_candidate_regions") is None:
                job["n_candidate_regions"] = 0
            if job.get("n_high_impact") is None:
                job["n_high_impact"] = 0

        check = inspect_core_outputs(out_dir, mode)
        job["result_integrity"] = check
        if check.get("problems"):
            warns = list(job.get("warnings") or [])
            msg = "Core output check: " + "; ".join(check["problems"])
            entry = {"module": "result_integrity", "message": msg}
            if entry not in warns:
                warns.append(entry)
            job["warnings"] = warns
            job["warning_count"] = len(warns)
            job["health"] = "warning"

        wcnt = int(job.get("warning_count") or 0)
        job["stage_label"] = f"分析完成（含 {wcnt} 项警告）" if wcnt > 0 else STAGE_LABELS["done"]
        return job, False

    def _discover_unindexed_jobs(self, force: bool = False) -> list[str]:
        """自动扫描 runs 目录中未登记在 jobs.json 里的已完成分析结果并重建索引。"""
        now = time.monotonic()
        with self._lock:
            if not force and (now - self._last_auto_scan_ts) < 1.5:
                return []
            self._last_auto_scan_ts = now
            if force:
                self._ignored_scan_sigs.clear()
            runs_dir = self.runs_dir
            known_ids = set(self._jobs.keys())
            changing_ids = set(self._changing)
            suppressed = dict(self._suppressed_deleted)
            ignored = dict(self._ignored_scan_sigs)

        if not os.path.isdir(runs_dir):
            return []

        present_dirs: set[str] = set()
        candidates: list[tuple[str, str, tuple[int, int]]] = []
        unsuppress_ids: set[str] = set()
        try:
            with os.scandir(runs_dir) as it:
                for entry in it:
                    name = entry.name
                    if not name or name.startswith((".", "_")) or name.lower() in _SYSTEM_RUN_SUBDIRS:
                        continue
                    try:
                        if entry.is_symlink() or getattr(os.path, "isjunction", lambda p: False)(entry.path):
                            continue
                        if not entry.is_dir(follow_symlinks=False):
                            continue
                    except OSError:
                        continue
                    present_dirs.add(name)
                    if name in known_ids or name in changing_ids:
                        continue
                    if name in suppressed:
                        cur_del_sig = _deleted_dir_signature(entry.path)
                        if cur_del_sig == suppressed[name]:
                            continue
                        unsuppress_ids.add(name)
                    sig = _dir_scan_signature(entry.path)
                    if not force and ignored.get(name) == sig:
                        continue
                    candidates.append((name, entry.path, sig))
        except OSError:
            return []

        vanished_suppressed = [k for k in suppressed if k not in present_dirs]
        vanished_ignored = [k for k in ignored if k not in present_dirs]
        if not candidates and not vanished_suppressed and not vanished_ignored and not unsuppress_ids:
            return []

        recovered: dict[str, dict[str, Any]] = {}
        new_ignored: dict[str, tuple[int, int]] = {}
        for name, path, sig in candidates:
            job_rec, should_ignore = self._build_recovered_job(name, path)
            if job_rec is not None:
                recovered[name] = job_rec
            elif should_ignore:
                new_ignored[name] = sig

        added_ids: list[str] = []
        with self._lock:
            if self.runs_dir != runs_dir:
                return []
            for k in vanished_suppressed:
                self._suppressed_deleted.pop(k, None)
            for k in unsuppress_ids:
                self._suppressed_deleted.pop(k, None)
            for k in vanished_ignored:
                self._ignored_scan_sigs.pop(k, None)
            for k, sig in new_ignored.items():
                if k not in self._jobs:
                    self._ignored_scan_sigs[k] = sig
            for jid, job_rec in recovered.items():
                if jid in self._jobs or jid in self._changing:
                    continue
                self._jobs[jid] = job_rec
                self._suppressed_deleted.pop(jid, None)
                self._ignored_scan_sigs.pop(jid, None)
                added_ids.append(jid)
            if added_ids:
                self._save_index_safe()
        return added_ids

    def _load_index(self) -> None:
        raw_data = None
        loaded_from = None
        for cand in (self.index_path, self.index_path + ".bak", self.index_path + ".tmp"):
            if not os.path.isfile(cand):
                continue
            try:
                with open(cand, "r", encoding="utf-8") as fh:
                    parsed = json.load(fh)
                if isinstance(parsed, dict):
                    raw_data = parsed
                    loaded_from = cand
                    break
            except Exception:
                if cand == self.index_path:
                    try:
                        corrupt_dst = f"{self.index_path}.corrupt.{int(time.time())}"
                        os.replace(self.index_path, corrupt_dst)
                    except OSError:
                        pass
        if raw_data is not None:
            if loaded_from != self.index_path:
                try:
                    os.replace(loaded_from, self.index_path)
                except OSError:
                    pass
            for jid, job in raw_data.items():
                if not isinstance(job, dict):
                    continue
                # 便携包移动/复制后，自动重定位旧绝对路径到当前 runs_dir
                expected_out = os.path.join(self.runs_dir, str(jid), "out")
                if job.get("out_dir") and os.path.abspath(str(job["out_dir"])) != os.path.abspath(expected_out):
                    if os.path.isdir(expected_out):
                        job["out_dir"] = expected_out
                for k in ("upstream_vcf_path", "upstream_vcf_archive_path", "upstream_work_dir"):
                    if job.get(k):
                        job[k] = self._rehome_portable_path(job[k])
                cfg = job.get("config")
                if isinstance(cfg, dict):
                    for ck in ("vcf_path", "wt_vcf_path", "ref_path", "fasta_path", "gff_path", "ref_genome_path", "query_genome_path"):
                        if cfg.get(ck):
                            cfg[ck] = self._rehome_portable_path(cfg[ck])
                # 服务重启后，之前处于运行中的任务标记为中断
                if job.get("status") in ("queued", "running"):
                    job["status"] = "failed"
                    job["stage"] = "failed"
                    job["stage_label"] = "上次运行因服务关闭中断"
                    job["error"] = "后台服务已关闭。请点“从断点继续”，沿用原参数和已校验的结果。"
                    for step, state in job.get("stage_states", {}).items():
                        if state == "running":
                            job["stage_states"][step] = "failed"
                    job["eta_sec"] = None
                cfg = job.get("config") or {}
                if cfg.get("job_type") == "fastq_wsl" and job.get("status") == "failed" and (
                        (job.get("progress") or 0) <= 4 and "退出码 74" in str(job.get("error"))
                        and "WSL2" in str(job.get("error")) and "upstream" not in (job.get("stage_states") or {})):
                    job["stages"] = _job_stages(job.get("mode"), cfg)
                    job.setdefault("stage_states", {}).update(upstream="failed", prepare="pending")
                    job.update(failed_stage="upstream", failed_stage_label="启动 WSL2", legacy_wsl_launch=True)
                    job["error"] = "旧版在启动 WSL2 脚本时退出（退出码 74）。当前版本已更换启动方式，可用原参数重新运行。"
                self._jobs[jid] = job
        self._discover_unindexed_jobs(force=True)

    def _save_index(self) -> None:
        tmp = self.index_path + ".tmp"
        bak = self.index_path + ".bak"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(self._jobs, fh, ensure_ascii=False, indent=2)
            fh.flush()
            try:
                os.fsync(fh.fileno())
            except OSError:
                pass
        last_err: Optional[OSError] = None
        for attempt in range(5):
            try:
                if os.path.isfile(self.index_path):
                    try:
                        shutil.copyfile(self.index_path, bak)
                    except OSError:
                        pass
                os.replace(tmp, self.index_path)
                return
            except OSError as exc:
                last_err = exc
                time.sleep(0.05 * (attempt + 1))
        if last_err is not None:
            raise last_err

    def _save_index_safe(self) -> None:
        try:
            self._save_index()
        except Exception as exc:
            import logging
            logging.getLogger(__name__).warning("保存任务索引失败（忽略以继续运行）：%s", exc)

    def _attach_runtime_fields_unlocked(self, job: dict[str, Any]) -> dict[str, Any]:
        out = dict(job)
        out["stage_states"] = dict(job.get("stage_states") or {})
        out["warnings"] = list(job.get("warnings") or [])
        jid = out.get("id", "")
        out["elapsed_sec"] = None
        out["finalizing"] = self._finishing(job)
        out["reused_steps"] = dict(job.get("reused_steps") or {})
        out["run_no"] = int(job.get("resume_count") or 0)
        if out.get("status") == "running" and jid in self._last_activity:
            out["idle_sec"] = int(max(0.0, time.time() - self._last_activity[jid]))
            start = self._job_meta.get(jid, {}).get("start_ts")
            if start:
                out["elapsed_sec"] = int(max(0, time.time() - start))
            proc = self._procs.get(jid)
            out["worker_alive"] = bool(proc is not None and proc.poll() is None)
        else:
            out["idle_sec"] = None
            out["worker_alive"] = False
        out["can_resume"] = not out["finalizing"] and out.get("status") in ("running", "failed", "cancelled")
        return _attach_display_paths(out)

    def list_jobs_with_scan_info(self, rescan: bool = False) -> tuple[list[dict[str, Any]], int]:
        added = self._discover_unindexed_jobs(force=rescan)
        with self._lock:
            items = [self._attach_runtime_fields_unlocked(j) for j in self._jobs.values()]
        items.sort(key=lambda x: x.get("created_at", ""), reverse=True)
        return items, len(added)

    def list_jobs(self, rescan: bool = False) -> list[dict[str, Any]]:
        items, _ = self.list_jobs_with_scan_info(rescan=rescan)
        return items

    def rebind_runs_dir(self, new_dir: str) -> bool:
        """原子切换结果目录：持锁校验无活动任务、清空内存态日志与缓存并重载新目录索引。"""
        with self._lock:
            active_cnt = sum(1 for j in self._jobs.values() if j.get("status") in ("queued", "running"))
            if active_cnt > 0 or self._procs or self._changing:
                return False
            os.makedirs(new_dir, exist_ok=True)
            self.runs_dir = new_dir
            self.index_path = os.path.join(new_dir, "jobs.json")
            self._jobs.clear()
            self._logs.clear()
            self._log_chars.clear()
            self._log_totals.clear()
            self._job_meta.clear()
            self._last_activity.clear()
            self._run_tokens.clear()
            self._ignored_scan_sigs.clear()
            self._suppressed_deleted.clear()
            self._last_auto_scan_ts = 0.0
            self._load_index()
            return True

    def get_job(self, job_id: str) -> Optional[dict[str, Any]]:
        with self._lock:
            job = self._jobs.get(job_id)
            return self._attach_runtime_fields_unlocked(job) if job else None

    def _log_window(self, job_id, after=None):
        """Return a bounded suffix and an absolute cursor, even after ring rotation."""
        with self._lock:
            buf = self._logs.get(job_id)
            if buf is not None:
                total = self._log_totals.get(job_id, len(buf))
                start = total - len(buf)
                reset = after is None or not start <= after <= total
                if not reset and after == total:
                    return [], total, False
                return list(buf if reset else islice(buf, after - start, None)), total, reset
        # A historical log can be gigabytes. Bound both I/O and line count.
        path = os.path.join(self.runs_dir, job_id, "job.log")
        try:
            with open(path, "rb") as fh:
                skip = max(0, fh.seek(0, os.SEEK_END) - 1024 * 1024)
                fh.seek(skip)
                raw = fh.read()
                if skip:
                    raw = raw.partition(b"\n")[2]
            lines = raw.decode("utf-8", "replace")[-self._log_max_chars:].splitlines()[-self._log_max_lines:]
            lines = [line[:16384] + (" …" if len(line) > 16384 else "") for line in lines]
        except OSError:
            lines = []
        return ([] if after == len(lines) else lines), len(lines), after != len(lines)

    def get_logs(self, job_id: str) -> list[str]:
        return self._log_window(job_id)[0]

    def monitor_snapshot(self, job_id, after=None):
        with self._lock:
            job = self.get_job(job_id)
            if not job:
                return None
            if job_id in self._logs:
                lines, cursor, reset = self._log_window(job_id, after)
            else:
                lines = None
        if lines is None:
            lines, cursor, reset = self._log_window(job_id, after)
        return {"job": job, "logs": lines, "log_cursor": cursor, "log_reset": reset}

    def _append_log(self, job_id, line):
        buf = self._logs.get(job_id)
        if buf is None:
            buf = self._logs[job_id] = deque()
        self._log_totals[job_id] = self._log_totals.get(job_id, len(buf)) + 1
        text = line[:16384] + (" …" if len(line) > 16384 else "")
        buf.append(text)
        chars = self._log_chars.get(job_id, 0) + len(text)
        while len(buf) > self._log_max_lines or chars > self._log_max_chars:
            chars -= len(buf.popleft())
        self._log_chars[job_id] = chars

    @contextmanager
    def _changing_job(self, job_id):
        with self._lock:
            if job_id in self._changing:
                raise ValueError("正在处理该任务，请稍候。")
            self._changing.add(job_id)
        try:
            yield
        finally:
            with self._lock:
                self._changing.discard(job_id)

    def create_and_start_job(self, config: dict[str, Any]) -> dict[str, Any]:
        from app.result_organizer import derive_analysis_type_token

        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        prefix = derive_job_folder_prefix(config)
        analysis_tag = derive_analysis_type_token(config)
        if prefix:
            if analysis_tag.lower() in prefix.lower():
                base_id = f"{prefix}_{stamp}"
            else:
                base_id = f"{prefix}_{analysis_tag}_{stamp}"
        else:
            base_id = f"{analysis_tag}_{stamp}_{uuid.uuid4().hex[:6]}"
        with self._lock:
            job_id = base_id
            while job_id in self._jobs or os.path.exists(os.path.join(self.runs_dir, job_id)):
                job_id = f"{base_id}_{uuid.uuid4().hex[:4]}"
            job_dir = os.path.join(self.runs_dir, job_id)
            out_dir = os.path.join(job_dir, "out")
            os.makedirs(out_dir, exist_ok=True)
            self._jobs[job_id] = {"id": job_id, "status": "queued", "out_dir": out_dir}

        mode = config.get("mode", "mutmap")
        vcf_name = os.path.basename(config.get("vcf_path", ""))
        if mode == "compare" and config.get("compare_input_mode") == "two_genomes":
            r_bn = os.path.basename(str(config.get("ref_genome_path") or ""))
            q_bn = os.path.basename(str(config.get("query_genome_path") or ""))
            vcf_name = f"{r_bn} vs {q_bn}".strip()
        display_name = (config.get("name") or "").strip()
        if not display_name:
            if mode == "compare" and config.get("compare_input_mode") == "two_genomes":
                s1 = (config.get("sample1_name") or os.path.basename(str(config.get("ref_genome_path") or "Ref"))).strip()
                s2 = (config.get("sample2_name") or os.path.basename(str(config.get("query_genome_path") or "Query"))).strip()
                display_name = f"双基因组对比 - {s2} vs {s1}"
            else:
                if mode == "compare":
                    mode_tag = "材料对比"
                elif mode == "mutmap_plus":
                    mode_tag = "MutMap+"
                else:
                    mode_tag = "MutMap"
                base = vcf_name.replace(".vcf.gz", "").replace(".vcf.bgz", "").replace(".vcf", "")
                display_name = f"{mode_tag} - {base}"

        has_gff = bool((config.get("gff_path") or "").strip())
        has_mm = bool(config.get("multi_method", True))
        active_stages = _job_stages(mode, config)
        compute_env: dict[str, Any] = {}
        try:
            from app.hardware_check import capture_compute_snapshot

            compute_env = capture_compute_snapshot()
        except Exception:
            compute_env = {}
        job = {
            "id": job_id,
            "name": display_name,
            "mode": mode,
            "stages": active_stages,
            "status": "queued",
            "stage": "queued",
            "stage_label": STAGE_LABELS["queued"],
            "stage_states": {
                s["id"]: (
                    "skipped"
                    if (s["id"] == "annotate" and not has_gff and mode != "compare")
                    or (s["id"] == "multi_method" and not has_mm)
                    or (s["id"] == "report" and not config.get("html_report", True))
                    else "pending"
                )
                for s in active_stages
            },
            "progress": 2,
            "created_at": _now_iso(),
            "software_version": STUDIO_VERSION,
            "compute_env": compute_env,
            "started_at": None,
            "finished_at": None,
            "duration_sec": None,
            "error": None,
            "vcf_name": vcf_name,
            "has_gff": has_gff,
            "n_variants_kept": None,
            "n_candidate_regions": None,
            "n_mutated_genes": None,
            "n_coding_genes": None,
            "n_high_impact": None,
            "has_report": False,
            "out_dir": out_dir,
            "config": config,
        }

        payload_path = os.path.join(job_dir, "payload.json")
        with open(payload_path, "w", encoding="utf-8") as fh:
            json.dump(
                {"job_id": job_id, "job_dir": job_dir, "out_dir": out_dir, "compute_env": compute_env, "config": config},
                fh,
                ensure_ascii=False,
                indent=2,
            )

        run_token = uuid.uuid4().hex
        with self._lock:
            self._jobs[job_id] = job
            self._logs[job_id] = deque()
            self._log_totals[job_id] = 0
            self._run_tokens[job_id] = run_token
            self._last_activity[job_id] = time.time()
            try:
                self._save_index()
            except Exception:
                for mapping in (self._jobs, self._logs, self._log_totals, self._log_chars, self._run_tokens, self._last_activity):
                    mapping.pop(job_id, None)
                raise

        thread = threading.Thread(
            target=self._run_worker_thread,
            args=(job_id, job_dir, out_dir, payload_path, run_token, False),
            daemon=True,
        )
        self._start_thread(thread, job_id)
        return self.get_job(job_id) or dict(job)

    def _start_thread(self, thread, job_id):
        try:
            thread.start()
        except Exception as exc:
            with self._lock:
                job = self._jobs.get(job_id)
                if job and job.get("status") == "queued":
                    msg = f"后台线程启动失败 {exc}"
                    job.update(status="failed", stage="failed", stage_label=STAGE_LABELS["failed"],
                               error=msg, finished_at=_now_iso(), eta_sec=None)
                    self._last_activity.pop(job_id, None)
                    self._append_log(job_id, msg)
                    self._save_index()

    def _set_stage(self, job_id: str, stage_id: str, mark_prev_done: bool = True) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if not job or job.get("status") != "running":
                return
            active_stages = _job_stages(job.get("mode"), job.get("config"))
            order = [s["id"] for s in active_stages]
            states = job.setdefault("stage_states", {})
            if stage_id == "annotate_skip":
                states["annotate"] = "skipped"
                return
            if stage_id == "multi_method_skip":
                states["multi_method"] = "skipped"
                return
            if stage_id == "done":
                for sid in order:
                    if states.get(sid) != "skipped":
                        states[sid] = "done"
                job["stage"] = "finalize" if "finalize" in order else "done"
                job["stage_label"] = STAGE_LABELS.get("finalize", STAGE_LABELS["done"])
                job["progress"] = max(job.get("progress", 0), 99)
                return
            if stage_id in order:
                idx = order.index(stage_id)
                current = job.get("stage")
                if current in order and order.index(current) > idx:
                    return
                if mark_prev_done:
                    for prev_id in order[:idx]:
                        if states.get(prev_id) != "skipped":
                            states[prev_id] = "done"
                if states.get(stage_id) != "skipped":
                    states[stage_id] = "running"
                job["stage"] = stage_id
                job["stage_label"] = next(
                    (s["label"] for s in active_stages if s["id"] == stage_id),
                    STAGE_LABELS.get(stage_id, stage_id),
                )
                prog = next((s["progress"] for s in active_stages if s["id"] == stage_id), job["progress"])
                if (job.get("config") or {}).get("job_type") == "fastq_wsl":
                    if stage_id == "upstream":
                        job["stage_label"] = "启动 WSL2"
                        prog = 4
                    elif prog < 97:
                        prog = round(76 + 20 * prog / 96, 1)
                job["progress"] = max(job["progress"], prog)

    def _record_reuse(self, job_id: str, line: str) -> None:
        """Count only completed reuse events, never plans, progress estimates or old log lines."""
        if not line.startswith(("[索引复用]", "[续跑跳过]", "[热重启续跑]", "[断点续跑]", "[变异检测进度]", "[完成] ")):
            return
        job = self._jobs.get(job_id)
        if not job:
            return
        matched = re.match(r"^\[(?:完成|续跑跳过)\] (.+?) (?:比对与质控用时 |的比对输入和完整性检查通过$)", line)
        if matched:
            samples = self._job_meta.setdefault(job_id, {}).setdefault("finished_samples", set())
            samples.add(matched[1])
            job["aligned_samples"] = len(samples)
        if not job.get("resume_count"):
            return
        key, item = None, "1"
        if line.startswith("[索引复用] 已核验"):
            key = "ref"
        elif line.startswith("[续跑跳过] ") and line.endswith(" 的比对输入和完整性检查通过"):
            key, item = "bam", line
        elif line.startswith("[续跑跳过] ") and line.endswith(" 已完成清洗"):
            key, item = "clean", line
        elif line.startswith(("[续跑跳过] VCF 与输入及参数匹配", "[热重启续跑] 检测到已生成的完整上游 VCF",
                              "[断点续跑] 已校验并复用双样本 VCF")):
            key = "vcf"
        elif line.startswith("[断点续跑] 已复用已完成的 MutMap 核心计算"):
            key = "core"
        elif line.startswith("[变异检测进度]") and line.endswith(" 已复用"):
            m = re.search(r"\((\d+)/\d+\)", line)
            if m:
                key, item = "chunks", m[1]
        if key:
            seen = self._job_meta.setdefault(job_id, {}).setdefault("reuse_" + key, set())
            seen.add(item)
            job.setdefault("reused_steps", {})[key] = len(seen)

    def _update_upstream_progress(self, job_id: str, line: str) -> bool:
        """解析上游控制标记与进度行，平滑推进百分比并估算剩余时间。返回 True 表示该行为纯控制标记，不写入展示日志。"""
        m = re.match(r"^@@WORK_DIR:(.+)@@\s*$", line)
        if m:
            with self._lock:
                job = self._jobs.get(job_id)
                if job:
                    job["upstream_work_dir"] = m.group(1).strip()
                    self._save_index_safe()
            return True
        m = re.match(r"^@@UPSTREAM_VCF:(.+)@@\s*$", line)
        if m:
            with self._lock:
                job = self._jobs.get(job_id)
                if job:
                    job["upstream_vcf_path"] = m.group(1).strip()
                    self._save_index_safe()
            return True
        m = re.match(r"^@@UPSTREAM_VCF_ARCHIVE:(.+)@@\s*$", line)
        if m:
            with self._lock:
                job = self._jobs.get(job_id)
                if job:
                    job["upstream_vcf_archive_path"] = m.group(1).strip()
                    self._save_index_safe()
            return True
        m = re.match(r"^@@WARNING:([^|]+)\|(.+)@@\s*$", line)
        if m:
            mod, msg = m.group(1).strip(), m.group(2).strip()
            with self._lock:
                job = self._jobs.get(job_id)
                if job:
                    warns = job.setdefault("warnings", [])
                    entry = {"module": mod, "message": msg}
                    if entry not in warns:
                        warns.append(entry)
                    job["warning_count"] = len(warns)
                    job["health"] = "warning"
            return False
        m = re.match(r"^@@UPMETA:input_mb=(\d+)@@\s*$", line)
        if m:
            with self._lock:
                self._job_meta.setdefault(job_id, {})["input_mb"] = int(m.group(1))
            return True

        def bump(value: float) -> None:
            with self._lock:
                job = self._jobs.get(job_id)
                if not job or job.get("status") != "running":
                    return
                value = min(99.0, float(value))
                if value > job.get("progress", 0):
                    job["progress"] = round(value, 1)
                prog = job["progress"]
                meta = self._job_meta.setdefault(job_id, {})
                start = meta.get("start_ts")
                # Stage entry percentages alone carry no throughput information.
                if prog <= 14:
                    job["eta_sec"] = None
                elif start and prog < 76:
                    elapsed = max(1.0, time.time() - start)
                    remain = elapsed * (76.0 - prog) / max(prog - 4.0, 1.0) + 90.0
                    job["eta_sec"] = int(remain)
                elif prog >= 76:
                    job["eta_sec"] = None

        m = re.match(r"^@@UPSTAGE:(\w+)@@", line)
        if m:
            base = {"check": 4, "index": 8, "fastp": 12, "align": 14, "call": 58, "done": 76}.get(m.group(1))
            if base is not None:
                bump(base)
            return False
        m = re.search(r"\[比对进度\]\s+(\S+)\s+([0-9.]+)\s+Gb", line)
        if m:
            with self._lock:
                meta = self._job_meta.setdefault(job_id, {})
                gb = meta.setdefault("align_gb", {})
                gb[m.group(1)] = float(m.group(2))
                total_gb = sum(gb.values())
                input_mb = meta.get("input_mb") or 0
                job = self._jobs.get(job_id) or {}
                r1 = str((job.get("config") or {}).get("sample2_r1") or "").lower()
                per_mb = 1.6 if r1.endswith((".gz", ".bgz")) else 0.45
            if input_mb > 0:
                expect_gb = max(input_mb * per_mb / 1024.0, 0.05)
                frac = min(0.98, total_gb / expect_gb)
                bump(14 + 42 * frac)
            return False
        m_tg = re.search(r"\[M::worker_pipeline::[^\]]+\]\s+mapped\s+(\d+)\s+bp\s+in\s+(\d+)\s+sequences", line)
        if m_tg:
            mapped_delta = int(m_tg.group(1))
            with self._lock:
                job = self._jobs.get(job_id)
                if not job or job.get("mode") != "transgene" or job.get("status") != "running":
                    return False
                meta = self._job_meta.setdefault(job_id, {})
                mapped_bp = int(meta.get("tg_mapped_bp") or 0) + mapped_delta
                meta["tg_mapped_bp"] = mapped_bp
                expect_bp = meta.get("tg_expected_bp")
                if not expect_bp:
                    cfg = job.get("config") or {}
                    fq_paths: list[str] = []
                    for fk in ("wt_fastq_r1", "wt_fastq_r2"):
                        fp = str(cfg.get(fk) or "").strip()
                        if fp:
                            fq_paths.append(fp)
                    for smp in cfg.get("samples") or []:
                        if isinstance(smp, dict):
                            for fk in ("fastq_r1", "fastq_r2"):
                                fp = str(smp.get(fk) or "").strip()
                                if fp:
                                    fq_paths.append(fp)
                    est_bp = 0.0
                    for fp in fq_paths:
                        try:
                            sz = os.path.getsize(fp)
                        except OSError:
                            sz = 0
                        if sz > 0:
                            est_bp += sz * (1.6 if fp.lower().endswith((".gz", ".bgz")) else 0.45)
                    expect_bp = max(est_bp, 100_000_000.0) if est_bp > 0 else 3_000_000_000.0
                    meta["tg_expected_bp"] = expect_bp
                frac = min(0.98, mapped_bp / expect_bp)
                target_prog = round(40.0 + 32.0 * frac, 1)
                if target_prog > float(job.get("progress") or 0):
                    job["progress"] = target_prog
                job["stage_label"] = f"FASTQ 合并载体比对（已比对 {mapped_bp / 1e9:.2f} Gb）"
            return False
        m = re.search(r"\[变异检测进度\]\s+\((\d+)/(\d+)\)", line)
        if m:
            done, total = int(m.group(1)), max(int(m.group(2)), 1)
            # The modern script reports a completion event per block. IDs can
            # finish out of order. Keep the older cumulative format readable.
            if "区块编号" in line:
                with self._lock:
                    seen = self._job_meta.setdefault(job_id, {}).setdefault("finished_chunks", set())
                    seen.add(done)
                    done = len(seen)
            bump(58 + 17 * min(done / total, 1.0))
            return False
        return False

    def _infer_stage_from_line(self, job_id: str, line: str) -> None:
        if line.startswith("@@UPSTAGE:"):
            parts = line.split("@@", 2)
            if len(parts) >= 2:
                up = parts[1].replace("UPSTAGE:", "").strip()
                up_labels = {
                    "check": "上游环境核查",
                    "index": "参考基因组建索引",
                    "fastp": "上游 fastp 质控去接头",
                    "align": "上游基因组比对与去重",
                    "call": "上游 bcftools 联合检出",
                    "done": "上游 VCF 已生成",
                }
                self._set_stage(job_id, "upstream")
                if up in up_labels:
                    with self._lock:
                        job = self._jobs.get(job_id)
                        if job and job.get("stage") == "upstream":
                            job["stage_label"] = up_labels[up]
            return
        if line.startswith("@@STAGE:"):
            parts = line.split("@@", 2)
            if len(parts) >= 2:
                st = parts[1].replace("STAGE:", "").strip()
                self._set_stage(job_id, st)
            return

        m_step = re.search(r"^\[多算法交叉验证\] 染色体 (\d+)/(\d+) · (.+)", line)
        if m_step or line.startswith(("[多算法交叉验证] 正在", "[SNP-index] 已检查", "[染色体统计] 已导出")):
            with self._lock:
                job = self._jobs.get(job_id)
                if job and job.get("status") == "running":
                    job["stage_label"] = line.split("] ", 1)[-1]
                    if m_step or job.get("stage") == "multi_method":
                        if m_step:
                            part = (int(m_step[1]) - 1) / max(1, int(m_step[2]))
                        else:
                            part = 0.91 if "绘制" in line else 0.8
                        up = (job.get("config") or {}).get("job_type") == "fastq_wsl"
                        floor = 95 if up else 91
                        job["progress"] = max(job.get("progress", 0), round(floor + (97-floor)*part, 1))
            return

        m_scan = re.search(r"\[多算法交叉验证\]\s*已扫描\s*([\d,]+)\s*条 VCF 记录", line)
        if m_scan:
            with self._lock:
                job = self._jobs.get(job_id)
                if job and job.get("status") == "running":
                    job["stage_label"] = f"多算法验证（已扫描 {m_scan.group(1)} 条）"
            return

        m_pheno = re.search(r"正在关联候选变异[：:]\s*(\d+)\s*/\s*(\d+)", line)
        if m_pheno:
            done_cnt = int(m_pheno.group(1))
            total_cnt = max(int(m_pheno.group(2)), 1)
            frac = min(done_cnt / total_cnt, 1.0)
            with self._lock:
                job = self._jobs.get(job_id)
                if job and job.get("status") == "running":
                    job["stage_label"] = f"克隆库关联 ({done_cnt} / {total_cnt})"
                    job["progress"] = max(job.get("progress", 0), round(97.0 + 0.9 * frac, 1))
            return

        low = line.lower()
        if "annotating variants using gff" in low:
            self._set_stage(job_id, "annotate")
        elif "auto-parameter:" in low or "resolved parameters:" in low:
            self._set_stage(job_id, "depth")
        elif "calculating " in low and "snp-index" in low:
            self._set_stage(job_id, "index")
        elif "computing exact analytical" in low or "simulating monte carlo" in low:
            self._set_stage(job_id, "index")
        elif "sliding window" in low or "smoothing snp-index" in low or "snp-index calculation completed" in low:
            self._set_stage(job_id, "window")
        elif "generating plots" in low:
            self._set_stage(job_id, "plot")
        elif "interactive html report" in low:
            self._set_stage(job_id, "report")

    def _reclaim_post_job_memory(self, job_id: str, job_dir: str, cfg: dict[str, Any]) -> dict[str, Any]:
        """任务结束后、释放队列锁前自动回收已落盘日志缓冲、WSL2 页缓存与 Python 闲置对象。"""
        log_freed = False
        log_path = os.path.join(job_dir, "job.log") if job_dir else ""
        try:
            log_on_disk = bool(log_path and os.path.isfile(log_path) and os.path.getsize(log_path) > 0)
        except OSError:
            log_on_disk = False
        if log_on_disk:
            with self._lock:
                job = self._jobs.get(job_id)
                still_active = bool(job and job.get("status") in ("running", "queued"))
                if not still_active:
                    had_buf = job_id in self._logs
                    self._logs.pop(job_id, None)
                    self._log_chars.pop(job_id, None)
                    self._log_totals.pop(job_id, None)
                    log_freed = had_buf

        wsl_dropped = False
        if sys.platform == "win32" and _job_uses_wsl(cfg):
            wsl_dropped = reclaim_wsl_page_cache(wsl_distro=(cfg or {}).get("wsl_distro"))

        gc_collected = gc.collect()
        return {
            "log_buffer_freed": log_freed,
            "wsl_cache_dropped": wsl_dropped,
            "gc_collected": gc_collected,
        }

    def _run_worker_thread(
        self,
        job_id: str,
        job_dir: str,
        out_dir: str,
        payload_path: str,
        run_token: Optional[str] = None,
        append_log: bool = False,
    ) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            job_cfg = dict((job or {}).get("config") or {})
            heavy = bool(job and job_cfg.get("job_type") == "fastq_wsl")
            active_tok = self._run_tokens.get(job_id)
            if run_token and active_tok and active_tok != run_token:
                return
        sem = self._heavy_sem if heavy else self._vcf_sem
        wait_label = "排队等待上一上游比对任务完成…" if heavy else "排队等待当前分析任务释放内存…"
        got = sem.acquire(blocking=False)
        if not got:
            with self._lock:
                job = self._jobs.get(job_id)
                if job and job.get("status") == "queued":
                    job["stage_label"] = wait_label
            while not got:
                with self._lock:
                    job = self._jobs.get(job_id)
                    if not job or job.get("status") == "cancelled":
                        return
                    if run_token and self._run_tokens.get(job_id) != run_token:
                        return
                got = sem.acquire(timeout=0.5)
        try:
            self._run_worker_inner(job_id, job_dir, out_dir, payload_path,
                                   run_token=run_token, append_log=append_log)
        except Exception as exc:
            # This includes Popen failure, a full disk and errors reading stdout.
            with self._lock:
                if run_token and self._run_tokens.get(job_id) != run_token:
                    return
                proc = self._procs.pop(job_id, None)
                meta = self._job_meta.pop(job_id, {})
                self._last_activity.pop(job_id, None)
                job = self._jobs.get(job_id)
                if job and job.get("status") in ("running", "queued"):
                    error = f"后台任务异常（{type(exc).__name__}）{exc}"
                    if job.get("stage") in job.get("stage_states", {}):
                        job["stage_states"][job["stage"]] = "failed"
                    job.update(status="failed", stage="failed", stage_label=STAGE_LABELS["failed"],
                               finished_at=_now_iso(), error=error, eta_sec=None,
                               duration_sec=round(time.time()-meta.get("start_ts", time.time()), 2))
                    self._append_log(job_id, error)
                    try:
                        self._save_index()
                    except OSError as save_exc:
                        job["error"] += f"。任务状态保存失败 {save_exc}"
            self._terminate_proc_safely(proc)
        finally:
            try:
                self._reclaim_post_job_memory(job_id, job_dir, job_cfg)
            except Exception:
                pass
            sem.release()

    def _run_worker_inner(
        self,
        job_id: str,
        job_dir: str,
        out_dir: str,
        payload_path: str,
        run_token: Optional[str] = None,
        append_log: bool = False,
    ) -> None:
        start_ts = time.time()
        log_path = os.path.join(job_dir, "job.log")

        with self._lock:
            if run_token is None:
                run_token = self._run_tokens.get(job_id)
            elif self._run_tokens.get(job_id) != run_token:
                return
            job = self._jobs.get(job_id)
            if not job:
                return
            if job.get("status") == "cancelled":
                job["finished_at"] = _now_iso()
                self._save_index()
                return
            job["status"] = "running"
            job["started_at"] = _now_iso()
            job["stage_label"] = STAGE_LABELS["queued"]
            self._job_meta[job_id] = {"start_ts": start_ts}
            self._last_activity[job_id] = start_ts
            self._save_index()

        env = os.environ.copy()
        env["PYTHONUTF8"] = "1"
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUNBUFFERED"] = "1"
        env["MPLBACKEND"] = "Agg"
        # Repeated 1D weighted sums are faster without spawning a BLAS thread team
        # for every window. This only affects the private analysis process.
        for key in ("OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "BLIS_NUM_THREADS"):
            env[key] = "1"
        engine = os.path.join(self.project_root, "vendor", "MutMap-master")
        env["PYTHONPATH"] = os.pathsep.join([self.project_root, engine, env.get("PYTHONPATH", "")])

        cmd = [sys.executable, "-m", "app.worker", payload_path]
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)

        popen_kwargs: dict[str, Any] = {
            "cwd": self.project_root,
            "stdin": subprocess.DEVNULL,
            "stdout": subprocess.PIPE,
            "stderr": subprocess.STDOUT,
            "text": True,
            "encoding": "utf-8",
            "errors": "replace",
            "bufsize": 1,
            "env": env,
            "creationflags": creationflags,
        }
        if sys.platform != "win32":
            popen_kwargs["start_new_session"] = True

        proc = subprocess.Popen(cmd, **popen_kwargs)
        with self._lock:
            can_run = ((not run_token or self._run_tokens.get(job_id) == run_token)
                       and self._jobs.get(job_id, {}).get("status") == "running")
            if can_run:
                self._procs[job_id] = proc
        if not can_run:
            self._terminate_proc_safely(proc)
            if proc.stdout:
                proc.stdout.close()
            return

        with self._lock:
            cur_job_init = self._jobs.get(job_id) or {}
            job_cfg_snap = dict(cur_job_init.get("config") or {})
            if cur_job_init.get("upstream_work_dir") and not job_cfg_snap.get("upstream_work_dir"):
                job_cfg_snap["upstream_work_dir"] = cur_job_init["upstream_work_dir"]

        seen_online: dict[str, str] = {}
        seen_drives: set[str] = set()
        watchdog_lock = threading.Lock()

        def _observe_path(path_val: str) -> None:
            p = str(path_val or "").strip()
            if not p:
                return
            abs_p = os.path.abspath(p)
            norm_p = os.path.normcase(abs_p)
            drive, _ = os.path.splitdrive(abs_p)
            drv_root = drive + os.sep if drive else ""
            norm_drv = os.path.normcase(drv_root) if drv_root else ""
            is_online = _is_path_online(p)
            drv_ok = False
            if not is_online and drv_root:
                try:
                    drv_ok = os.path.exists(drv_root)
                except OSError:
                    drv_ok = False
            with watchdog_lock:
                if is_online:
                    seen_online[norm_p] = p
                    if norm_drv:
                        seen_drives.add(norm_drv)
                elif drv_ok and norm_drv:
                    seen_drives.add(norm_drv)

        for p in _collect_monitored_paths(job_cfg_snap, "upstream" if job_cfg_snap.get("job_type") == "fastq_wsl" else "prepare", out_dir):
            _observe_path(p)
        # 下游阶段也监控后续会用到的参考/输出路径（若启动时已存在）
        for p in _collect_monitored_paths(job_cfg_snap, "prepare", out_dir):
            _observe_path(p)

        drive_lost: dict[str, str] = {"error": ""}
        watchdog_stop = threading.Event()

        def _drive_watchdog() -> None:
            interval = max(0.02, float(getattr(self, "_watchdog_interval", 2.5) or 2.5))
            recheck_wait = min(0.5, interval)
            while not watchdog_stop.wait(interval):
                if proc.poll() is not None:
                    break
                with self._lock:
                    cur_job = self._jobs.get(job_id)
                    if not cur_job or cur_job.get("status") != "running":
                        break
                    cur_stage = str(cur_job.get("stage") or "")
                    cur_cfg = dict(cur_job.get("config") or job_cfg_snap)
                    if cur_job.get("upstream_work_dir"):
                        cur_cfg["upstream_work_dir"] = cur_job["upstream_work_dir"]
                # queued/upstream 时，_collect_monitored_paths 会把 stage=="upstream" 纳入 FASTQ 监控
                to_check = _collect_monitored_paths(cur_cfg, cur_stage, out_dir)
                missing_path = None
                missing_drive_root = ""
                for cand in to_check:
                    abs_c = os.path.abspath(cand)
                    norm_c = os.path.normcase(abs_c)
                    drive, _ = os.path.splitdrive(abs_c)
                    drv_root = drive + os.sep if drive else ""
                    norm_drv = os.path.normcase(drv_root) if drv_root else ""
                    with watchdog_lock:
                        was_seen = norm_c in seen_online
                        drv_was_seen = bool(norm_drv and norm_drv in seen_drives)
                    if was_seen:
                        if not _is_path_online(cand):
                            missing_path = cand
                            break
                    else:
                        if _is_path_online(cand):
                            with watchdog_lock:
                                seen_online[norm_c] = cand
                                if norm_drv:
                                    seen_drives.add(norm_drv)
                        elif drv_root:
                            try:
                                drv_ok = os.path.exists(drv_root)
                            except OSError:
                                drv_ok = False
                            if drv_was_seen and not drv_ok:
                                missing_path = cand
                                missing_drive_root = drv_root
                                break
                            if drv_ok:
                                with watchdog_lock:
                                    seen_drives.add(norm_drv)
                if not missing_path:
                    continue
                if watchdog_stop.wait(recheck_wait):
                    break
                if missing_drive_root:
                    try:
                        if os.path.exists(missing_drive_root):
                            continue
                    except OSError:
                        pass
                elif _is_path_online(missing_path):
                    continue
                err_msg = (
                    f"检测到数据所在硬盘已断开或输入文件丢失：{missing_path}"
                    "（可能外置硬盘已被拔出），已立即中止分析以防产生残缺结果！"
                )
                drive_lost["error"] = err_msg
                with self._lock:
                    if self._run_tokens.get(job_id) == run_token:
                        self._append_log(job_id, f"[ERROR] {err_msg}")
                self._terminate_proc_safely(proc)
                try:
                    self._kill_wsl_tree(job_id)
                except Exception:
                    pass
                break

        wd_thread = threading.Thread(target=_drive_watchdog, name=f"drive-watchdog-{job_id}", daemon=True)
        wd_thread.start()

        last_err_lines: list[str] = []
        log_mode = "a" if (append_log and os.path.isfile(log_path)) else "w"
        try:
            with open(log_path, log_mode, encoding="utf-8") as log_fh:
                if append_log:
                    resume_n = int((self.get_job(job_id) or {}).get("resume_count") or 1)
                    banner = f"\n========== ⚡ 热重启 / 断点续跑（第 {resume_n} 次 · {_now_iso()}） =========="
                    log_fh.write(banner + "\n")
                    log_fh.flush()
                assert proc.stdout is not None
                try:
                    for raw in proc.stdout:
                        line = raw.rstrip("\r\n")
                        new_work_dir = ""
                        with self._lock:
                            if ((run_token and self._run_tokens.get(job_id) != run_token)
                                    or self._jobs.get(job_id, {}).get("status") != "running"):
                                break
                            self._last_activity[job_id] = time.time()
                            self._record_reuse(job_id, line)
                            if self._update_upstream_progress(job_id, line):
                                if line.startswith("@@WORK_DIR:"):
                                    new_work_dir = str((self._jobs.get(job_id) or {}).get("upstream_work_dir") or "").strip()
                                else:
                                    continue
                            else:
                                self._infer_stage_from_line(job_id, line)
                        if new_work_dir:
                            _observe_path(new_work_dir)
                            continue
                        display_line = line
                        if line.startswith("@@STAGE:") or line.startswith("@@UPSTAGE:"):
                            parts = line.split("@@", 2)
                            display_line = "▸ " + (parts[2].strip() if len(parts) >= 3 else line)
                        elif line.startswith("@@WARNING:"):
                            wm = re.match(r"^@@WARNING:([^|]+)\|(.+)@@\s*$", line)
                            if wm:
                                display_line = f"⚠ [{wm.group(1).strip()}] {wm.group(2).strip()}"
                        log_fh.write(display_line + "\n")
                        log_fh.flush()
                        if re.search(r"\[ERROR\]|\berror\b|\w*Error:|Exception:|No such file|Permission denied|"
                                     r"No space left|cannot open|not found|failed to|read-only file system|"
                                     r"^wsl:|^bash:|^mktemp:|^错误代码|^Error code|\[E::", line, re.I):
                            last_err_lines.append(display_line[:800])
                        with self._lock:
                            if self._run_tokens.get(job_id) == run_token:
                                self._append_log(job_id, display_line)
                            del last_err_lines[:-10]
                finally:
                    try:
                        proc.stdout.close()
                    except Exception:
                        pass
        finally:
            watchdog_stop.set()
            wd_thread.join(timeout=1.0)

        ret = proc.wait()
        if drive_lost.get("error"):
            ret = 1

        with self._lock:
            if run_token and self._run_tokens.get(job_id) != run_token:
                if self._procs.get(job_id) is proc:
                    self._procs.pop(job_id, None)
                return
            job = self._jobs.get(job_id)
            is_cancelled = bool(job and job.get("status") == "cancelled")
            if ret == 0 and not is_cancelled and not drive_lost.get("error") and job:
                job["stage_label"] = "正在生成离线总结报告…"
                self._job_meta[job_id]["finalizing"] = True
                self._last_activity[job_id] = time.time()
                summary_job = dict(job)
                summary_job["warnings"] = list(job.get("warnings") or [])

        if ret == 0 and not is_cancelled:
            try:
                from app.summary_report import write_cloning_summary_report
                from app.ui_locale import read_language

                res_now = self.get_job_results(job_id)
                if res_now:
                    job_obj = res_now.get("job")
                    if isinstance(job_obj, dict) and not job_obj.get("duration_sec"):
                        res_now = dict(res_now)
                        res_now["job"] = {**job_obj, "duration_sec": round(time.time() - start_ts, 2)}
                    write_cloning_summary_report(res_now, out_dir, lang=read_language(self.runs_dir) or "zh")
            except Exception as exc:
                summary_job["warnings"].append({"module": "summary_report", "message": str(exc)})
            try:
                from app.result_organizer import organize_flat_deliverables

                organize_flat_deliverables(
                    job_dir,
                    out_dir,
                    {
                        **(summary_job.get("config") or {}),
                        "mode": summary_job.get("mode"),
                        "upstream_vcf_path": summary_job.get("upstream_vcf_path"),
                    },
                )
            except Exception:
                pass
            # Parsing and counting large tables must not block every job or the heartbeat.
            self._enrich_completed_job_unlocked(summary_job, out_dir)
            check = inspect_core_outputs(out_dir, summary_job.get("mode"))
            summary_job["result_integrity"] = check
            if check["problems"]:
                summary_job["warnings"].append({"module": "result_integrity", "message": "Core output check: " + "; ".join(check["problems"])})
                summary_job["warning_count"] = len(summary_job["warnings"])
                summary_job["health"] = "warning"

        duration = round(time.time() - start_ts, 2)

        with self._lock:
            if run_token and self._run_tokens.get(job_id) != run_token:
                return
            if self._procs.get(job_id) is proc:
                self._procs.pop(job_id, None)
            self._job_meta.pop(job_id, None)
            self._last_activity.pop(job_id, None)
            job = self._jobs.get(job_id)
            if not job:
                return
            job["finished_at"] = _now_iso()
            job["duration_sec"] = duration
            job["eta_sec"] = None

            if drive_lost.get("error"):
                job["status"] = "failed"
                cur_st = job.get("stage")
                job["failed_stage"] = cur_st
                job["failed_stage_label"] = job.get("stage_label")
                if cur_st in job.get("stage_states", {}):
                    job["stage_states"][cur_st] = "failed"
                job["stage"] = "failed"
                job["stage_label"] = STAGE_LABELS["failed"]
                job["error"] = drive_lost["error"]
            elif job.get("status") == "cancelled":
                job["stage"] = "cancelled"
                job["stage_label"] = STAGE_LABELS["cancelled"]
            elif ret == 0:
                for key in ("n_variants_kept", "n_candidate_regions", "n_mutated_genes", "n_coding_genes",
                            "n_high_impact", "n_consensus_3", "has_report", "warning_count", "warnings", "health", "result_integrity"):
                    if key in summary_job:
                        job[key] = summary_job[key]
                job["status"] = "completed"
                for sid in [s["id"] for s in _job_stages(job.get("mode"), job.get("config"))]:
                    if job["stage_states"].get(sid) != "skipped":
                        job["stage_states"][sid] = "done"
                job["stage"] = "done"
                wcnt = int(job.get("warning_count") or 0)
                job["stage_label"] = f"分析完成（含 {wcnt} 项警告）" if wcnt > 0 else STAGE_LABELS["done"]
                job["progress"] = 100
            else:
                job["status"] = "failed"
                cur_st = job.get("stage")
                job["failed_stage"] = cur_st
                job["failed_stage_label"] = job.get("stage_label")
                if cur_st in job.get("stage_states", {}):
                    job["stage_states"][cur_st] = "failed"
                job["stage"] = "failed"
                job["stage_label"] = STAGE_LABELS["failed"]
                job["error"] = _error_summary(last_err_lines, ret)
            self._save_index()

    def _terminate_proc_safely(self, proc: Optional[subprocess.Popen]) -> None:
        if proc is None:
            return
        try:
            if proc.poll() is None:
                pid = getattr(proc, "pid", None)
                if sys.platform == "win32" and isinstance(pid, int) and pid > 0:
                    try:
                        subprocess.run(
                            ["taskkill", "/F", "/T", "/PID", str(pid)],
                            stdin=subprocess.DEVNULL,
                            stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL,
                            timeout=10,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                        )
                    except Exception:
                        pass
                elif sys.platform != "win32" and isinstance(pid, int) and pid > 0:
                    try:
                        os.killpg(pid, signal.SIGTERM)
                    except (ProcessLookupError, PermissionError, OSError):
                        pass
                    try:
                        proc.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        try:
                            os.killpg(pid, signal.SIGKILL)
                        except (ProcessLookupError, PermissionError, OSError):
                            pass
                        try:
                            proc.wait(timeout=3)
                        except Exception:
                            pass
                if proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait(timeout=3)
        except Exception:
            pass

    @staticmethod
    def _find_existing_upstream_vcf(job: dict[str, Any], job_dir: str) -> Optional[str]:
        from app.worker import verified_upstream_vcf
        return verified_upstream_vcf(job_dir, job.get("config") or {}, job.get("upstream_vcf_path"))

    def _finishing(self, job):
        return job.get("status") == "running" and (
            job.get("stage") in ("finalize", "done") or
            bool(self._job_meta.get(job.get("id"), {}).get("finalizing")))

    def _check_restart(self, job_id, expected_run, expected_status):
        job = self._jobs.get(job_id)
        if not job:
            raise KeyError(f"找不到任务：{job_id}")
        if ((expected_run is not None and int(job.get("resume_count") or 0) != expected_run) or
                (expected_status is not None and job.get("status") != expected_status)):
            raise ValueError("任务已变化，本次没有重启。请刷新状态后再操作。")
        if job.get("status") == "completed":
            raise ValueError("该任务已完成，可直接查看结果。")
        if job.get("status") not in ("running", "failed", "cancelled") or self._finishing(job):
            raise ValueError("正在排队或保存最后的结果，请等待当前步骤完成。")
        return job

    def _stop_for_restart(self, job_id, snap, token):
        # The job may have finished while the results were checked. Revalidate
        # under the same lock as the token change, before signalling anything.
        with self._lock:
            self._check_restart(job_id, int(snap.get("resume_count") or 0), snap["status"])
            self._run_tokens[job_id] = token
            proc = self._procs.get(job_id)
        # Stop the producer first so it cannot start WSL after our PID check.
        self._terminate_proc_safely(proc)
        stopped = self._kill_wsl_tree(job_id)
        if proc is not None and proc.poll() is None:
            raise ValueError("旧进程仍在运行，未启动第二份任务。请稍后刷新状态。")
        with self._lock:
            if self._procs.get(job_id) is proc:
                self._procs.pop(job_id, None)
        if stopped is False:
            raise ValueError("无法确认原 WSL 任务已停止，未启动第二份任务。请检查 WSL 和工作盘，确认后从断点继续。")

    def resume_job(self, job_id: str, *, expected_run=None, expected_status=None) -> dict[str, Any]:
        with self._changing_job(job_id):
            token = uuid.uuid4().hex
            try:
                return self._resume_job(job_id, token, expected_run, expected_status)
            except Exception as exc:
                # Never leave the UI reporting a live worker after a handover
                # failed (full disk, unavailable WSL or a stuck old process).
                with self._lock:
                    job = self._jobs.get(job_id)
                    if job and self._run_tokens.get(job_id) == token and job["status"] in ("queued", "running"):
                        if job.get("stage") in job.get("stage_states", {}):
                            job["stage_states"][job["stage"]] = "failed"
                        job.update(status="failed", stage="failed", stage_label=STAGE_LABELS["failed"],
                                   error=str(exc), finished_at=_now_iso(), eta_sec=None)
                        self._last_activity.pop(job_id, None)
                        self._job_meta.pop(job_id, None)
                        self._append_log(job_id, "[续跑未启动] " + str(exc))
                        try:
                            self._save_index()
                        except OSError:
                            pass
                raise

    def _resume_job(self, job_id, new_token, expected_run, expected_status) -> dict[str, Any]:
        """热重启或断点续跑卡死/失败/中断的任务，自动复用已完成的索引、BAM、分块、VCF 或直接秒级恢复已落盘结果。"""
        with self._lock:
            job = self._check_restart(job_id, expected_run, expected_status)
            job_snap = dict(job)
            out_dir = job["out_dir"]
            job_dir = os.path.dirname(out_dir)
            mode = job.get("mode", "mutmap")

        # Level 0：若全部核心结果文件已落盘，直接秒级恢复完成并补全报告，无需重启任何子进程
        from app.worker import _read_object, _compute_stage_fingerprint
        summary_ok = _read_object(os.path.join(out_dir, "summary.json"))
        worker_ok = _read_object(os.path.join(job_dir, "worker_result.json"))
        pheno_ok = _read_object(os.path.join(out_dir, "phenotype", "phenotype_summary.json"))
        if worker_ok and worker_ok.get("source_fingerprint"):
            verify_cfg = dict(job_snap.get("config") or {})
            if verify_cfg.get("job_type") == "fastq_wsl":
                verified_path = self._find_existing_upstream_vcf(job_snap, job_dir)
                verify_cfg.update(vcf_path=verified_path, sample1_index=0,
                                  sample2_index=0 if verify_cfg.get("single_bulk_vs_ref") else 1)
                if mode == "compare" and verify_cfg.get("single_bulk_vs_ref"):
                    verify_cfg["compare_input_mode"] = "single_vcf_vs_ref"
            if (verify_cfg.get("job_type") == "fastq_wsl" and not verify_cfg.get("vcf_path")) or (
                    worker_ok["source_fingerprint"] != _compute_stage_fingerprint(verify_cfg.get("vcf_path"), verify_cfg)):
                worker_ok = None
        if worker_ok and worker_ok.get("source_fingerprint"):
            from app.worker import _file_signature
            checkpoint = _read_object(os.path.join(out_dir, ".stage_checkpoints.json")) or {}
            if checkpoint.get("fingerprint") != worker_ok["source_fingerprint"]:
                worker_ok = None
            elif mode == "compare":
                cmp = _read_object(os.path.join(out_dir, "compare", "compare_summary.json")) or {}
                if not all(cmp.get(k) and os.path.isfile(os.path.join(out_dir,cmp[k])) for k in
                           ("genes_csv_rel", "vars_csv_rel", "genes_tsv_rel", "vars_tsv_rel")):
                    worker_ok = None
            else:
                files = [os.path.join(out_dir, name) for name in
                         ("summary.json", "tables/snp_index.tsv", "tables/sliding_window.tsv")]
                candidates = [os.path.join(out_dir, "candidates", f) for f in
                              ("candidate_variants.tsv", "candidate_regions.tsv")]
                if (checkpoint.get("core_files") != [_file_signature(f) for f in files]
                    or checkpoint.get("candidate_files") != [_file_signature(f) for f in candidates]
                    or not _read_object(os.path.join(out_dir, "qc", "qc_metrics.json"))
                    or not _read_object(os.path.join(out_dir, "tables", "chrom_snp_index_stats.json"))
                    or not os.path.isfile(os.path.join(out_dir, "tables", "snp_index_sites_by_chrom.csv"))
                    or (verify_cfg.get("multi_method", True) and
                        (not _read_object(os.path.join(out_dir, "multi_method", "multi_method_summary.json"))
                         or not all(os.path.isfile(os.path.join(out_dir, "multi_method", f)) for f in
                                    ("multi_method_windows.tsv", "consensus_regions.tsv"))))):
                    worker_ok = None
        if summary_ok and worker_ok and worker_ok.get("source_fingerprint") and pheno_ok and not worker_ok.get("warnings"):
            self._stop_for_restart(job_id, job_snap, new_token)
            try:
                from app.summary_report import write_cloning_summary_report
                from app.ui_locale import read_language

                res_now = self.get_job_results(job_id)
                if res_now:
                    write_cloning_summary_report(res_now, out_dir, lang=read_language(self.runs_dir) or "zh")
            except Exception as exc:
                job_snap["warnings"] = [*(job_snap.get("warnings") or []), {"module":"summary_report","message":str(exc)}]
            try:
                from app.result_organizer import organize_flat_deliverables

                organize_flat_deliverables(
                    job_dir,
                    out_dir,
                    {
                        **(job_snap.get("config") or {}),
                        "mode": job_snap.get("mode"),
                        "upstream_vcf_path": job_snap.get("upstream_vcf_path"),
                    },
                )
            except Exception:
                pass
            self._enrich_completed_job_unlocked(job_snap, out_dir)
            with self._lock:
                job = self._jobs.get(job_id)
                if job:
                    for key in ("n_variants_kept", "n_candidate_regions", "n_mutated_genes", "n_coding_genes",
                                "n_high_impact", "n_consensus_3", "has_report", "warning_count", "warnings", "health"):
                        if key in job_snap:
                            job[key] = job_snap[key]
                    job["resume_count"] = int(job.get("resume_count") or 0) + 1
                    job.update(reused_steps={"results": 1}, resume_software_version=STUDIO_VERSION)
                    self._job_meta.pop(job_id, None)
                    job["status"] = "completed"
                    for sid in [s["id"] for s in _job_stages(job.get("mode"), job.get("config"))]:
                        if job.get("stage_states", {}).get(sid) != "skipped":
                            job.setdefault("stage_states", {})[sid] = "done"
                    job["stage"] = "done"
                    job["stage_label"] = ("分析完成，请检查警告" if job.get("warnings") else STAGE_LABELS["done"])
                    job["progress"] = 100
                    job["error"] = None
                    job["eta_sec"] = None
                    if not job.get("finished_at"):
                        job["finished_at"] = _now_iso()
                    self._last_activity.pop(job_id, None)
                    self._save_index()
            return {
                "job": self.get_job(job_id),
                "recovered_instantly": True,
                "resume_hint": "已恢复之前生成的结果。请在结果中心核对报告和警告。",
            }

        # Level 1 / 2：先切换 run_token，再安全终止旧进程，防止旧线程退出时覆盖新任务状态
        self._stop_for_restart(job_id, job_snap, new_token)

        cfg = dict(job_snap.get("config") or {})
        init_prog = 2
        if cfg.get("job_type") == "fastq_wsl":
            existing_vcf = self._find_existing_upstream_vcf(job_snap, job_dir)
            if existing_vcf:
                cfg["resume_vcf_path"] = existing_vcf
                cfg.pop("resume_work_dir", None)
                init_prog = 76
                resume_hint = "找到已验证的 VCF。启动时将复核文件，确认后直接进入下游分析。"
            else:
                work_dir = (job_snap.get("upstream_work_dir") or "").strip()
                if work_dir and os.path.isdir(work_dir):
                    cfg["resume_work_dir"] = work_dir
                    cfg.pop("resume_vcf_path", None)
                    init_prog = 2
                    resume_hint = "已请求续跑。正在核对原工作目录中的索引、比对结果和变异分块。"
                else:
                    cfg.pop("resume_vcf_path", None)
                    cfg.pop("resume_work_dir", None)
                    resume_hint = "已发起热重启，正在恢复任务执行…"
        else:
            resume_hint = "已发起热重启，正在恢复下游分析…"

        payload_path = os.path.join(job_dir, "payload.json")
        tmp_path = payload_path + "." + new_token + ".tmp"
        try:
            with open(tmp_path, "x", encoding="utf-8") as fh:
                json.dump({"job_id": job_id, "job_dir": job_dir, "out_dir": out_dir, "config": cfg},
                          fh, ensure_ascii=False, indent=2)
            os.replace(tmp_path, payload_path)
        finally:
            try:
                os.unlink(tmp_path)
            except FileNotFoundError:
                pass

        with self._lock:
            job = self._jobs.get(job_id)
            if not job:
                raise KeyError(f"找不到任务：{job_id}")
            resume_n = int(job.get("resume_count") or 0) + 1
            job["config"] = cfg
            for key in ("failed_stage", "failed_stage_label", "legacy_wsl_launch"):
                job.pop(key, None)
            job["stages"] = _job_stages(mode, cfg)
            states = job.setdefault("stage_states", {})
            for step in job["stages"]:
                states.setdefault(step["id"], "pending")
            job["resume_count"] = resume_n
            job["reused_steps"] = {}
            job["aligned_samples"] = 0
            job["resume_software_version"] = STUDIO_VERSION
            job.update(warnings=[], warning_count=0, health="ok")
            self._job_meta.pop(job_id, None)
            job["status"] = "queued"
            job["stage"] = "queued"
            job["stage_label"] = "正在热重启续跑…"
            job["progress"] = init_prog
            job["error"] = None
            job["finished_at"] = None
            job["duration_sec"] = None
            job["eta_sec"] = None
            states = job.setdefault("stage_states", {})
            for sid in list(states.keys()):
                if states[sid] != "skipped":
                    states[sid] = "pending"
            self._last_activity[job_id] = time.time()
            self._append_log(job_id, f"========== ⚡ 热重启 / 断点续跑（第 {resume_n} 次） ==========")
            try:
                self._save_index()
            except OSError as exc:
                job.update(status="failed", stage="failed", stage_label=STAGE_LABELS["failed"],
                           error=f"续跑状态保存失败 {exc}", finished_at=_now_iso())
                self._last_activity.pop(job_id, None)
                raise

        thread = threading.Thread(
            target=self._run_worker_thread,
            args=(job_id, job_dir, out_dir, payload_path, new_token, True),
            daemon=True,
        )
        self._start_thread(thread, job_id)
        return {
            "job": self.get_job(job_id),
            "recovered_instantly": False,
            "resume_hint": resume_hint,
        }

    def _enrich_completed_job_unlocked(self, job: dict[str, Any], out_dir: str) -> None:
        summary_path = os.path.join(out_dir, "summary.json")
        if os.path.isfile(summary_path):
            try:
                with open(summary_path, "r", encoding="utf-8") as fh:
                    summary = json.load(fh)
                job["n_variants_kept"] = summary.get("n_variants_kept", 0)
                if job.get("mode") == "compare":
                    job["n_mutated_genes"] = summary.get("n_mutated_genes", 0)
                    job["n_coding_genes"] = summary.get("n_coding_genes", 0)
                    job["n_high_impact"] = summary.get("n_high_impact", 0)
                    job["n_candidate_regions"] = 0
                else:
                    job["n_candidate_regions"] = len(summary.get("candidate_regions") or [])
            except Exception:
                pass

        if job.get("mode") != "compare":
            cand_var_path = os.path.join(out_dir, "candidates", "candidate_variants.tsv")
            try:
                job["n_high_impact"] = candidate_counts(cand_var_path)["high"]
            except (OSError, csv.Error):
                job["n_high_impact"] = None

        job["has_report"] = (
            os.path.isfile(os.path.join(out_dir, "interactive_viewer.html"))
            or os.path.isfile(os.path.join(out_dir, "report.html"))
        )

        mm_path = os.path.join(out_dir, "multi_method", "multi_method_summary.json")
        if os.path.isfile(mm_path):
            try:
                with open(mm_path, "r", encoding="utf-8") as fh:
                    mm = json.load(fh)
                job["n_consensus_3"] = (mm.get("method_counts") or {}).get("consensus_3_of_3", 0)
            except Exception:
                pass

        wr_path = os.path.join(os.path.dirname(out_dir), "worker_result.json")
        warns = list(job.get("warnings") or [])
        if os.path.isfile(wr_path):
            try:
                with open(wr_path, "r", encoding="utf-8") as fh:
                    wr = json.load(fh)
                for w in wr.get("warnings") or []:
                    if isinstance(w, dict) and w not in warns:
                        warns.append(w)
            except Exception:
                pass
        job["warnings"] = warns
        job["warning_count"] = len(warns)
        job["health"] = "warning" if warns else "ok"

    def _kill_wsl_tree(self, job_id: str) -> bool:
        """通过上游脚本记录的 PID 文件，递归终止 WSL2 或本机 POSIX 整棵比对/变异检测进程树。"""
        rt_path = os.path.join(self.runs_dir, job_id, "wsl_runtime.json")
        if not os.path.isfile(rt_path):
            return True
        try:
            with open(rt_path, "r", encoding="utf-8") as fh:
                rt = json.load(fh)
        except Exception:
            return False
        pid_file = (rt.get("pid_file") or "").strip()
        if not pid_file:
            return True
        local_work = rt.get("work_dir")
        local_pid_path = os.path.join(local_work, ".phenobsa.pid") if local_work else pid_file
        if local_work and not os.path.isfile(local_pid_path):
            return True
        if sys.platform != "win32":
            if not os.path.isfile(local_pid_path):
                return True
            try:
                raw_pid = open(local_pid_path, "r", encoding="utf-8", errors="ignore").read().strip()
                target_pid = int(raw_pid) if raw_pid.isdigit() else 0
            except Exception:
                return False
            if target_pid <= 1:
                return True
            my_pgid = os.getpgrp() if hasattr(os, "getpgrp") else -1
            for sig in (signal.SIGTERM, signal.SIGKILL):
                try:
                    os.kill(target_pid, 0)
                except OSError:
                    break
                try:
                    pgid = os.getpgid(target_pid) if hasattr(os, "getpgid") else -1
                    if pgid > 1 and pgid != my_pgid and hasattr(os, "killpg"):
                        os.killpg(pgid, sig)
                    else:
                        os.kill(target_pid, sig)
                except OSError:
                    break
                if sig == signal.SIGTERM:
                    for _ in range(15):
                        try:
                            os.kill(target_pid, 0)
                            time.sleep(0.1)
                        except OSError:
                            break
            try:
                os.kill(target_pid, 0)
                return False
            except OSError:
                try:
                    os.remove(local_pid_path)
                except OSError:
                    pass
                return True
        try:
            result = subprocess.run(
                bash_command(rt.get("distro") or ""),
                input=stop_input(pid_file),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=15,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            return result.returncode == 0
        except Exception:
            return False

    def cancel_job(self, job_id: str, *, expected_run=None) -> bool:
        with self._changing_job(job_id):
            return self._cancel_job(job_id, expected_run=expected_run)

    def _cancel_job(self, job_id: str, *, expected_run=None) -> bool:
        with self._lock:
            proc = self._procs.get(job_id)
            job = self._jobs.get(job_id)
            if job and expected_run is not None and (int(job.get("resume_count") or 0) != expected_run or self._finishing(job)):
                raise ValueError("任务已变化或正在保存最终结果，本次没有终止。请刷新状态。")
            if not job or job.get("status") not in ("queued", "running"):
                return False
            job["finished_at"] = _now_iso()
            job["status"] = "cancelled"
            for stage, status in (job.get("stage_states") or {}).items():
                if status == "running":
                    job["stage_states"][stage] = "cancelled"
            self._last_activity.pop(job_id, None)
            job["stage"] = "cancelled"
            job["stage_label"] = STAGE_LABELS["cancelled"]
            job["eta_sec"] = None
            self._save_index()
        self._terminate_proc_safely(proc)
        wsl_killed = self._kill_wsl_tree(job_id)
        if not wsl_killed:
            with self._lock:
                job = self._jobs.get(job_id)
                if job:
                    warns = job.setdefault("warnings", [])
                    warns.append({
                        "module": "cancel",
                        "message": "Windows 进程已停止，但无法确认 WSL2 子进程是否已全部退出；若发现 CPU 仍高占用，可在终端执行 wsl --terminate Ubuntu。",
                    })
                    self._save_index_safe()
        return True

    # ------------------------------------------------------------------
    # 外置工作盘（<盘符>:\\MutMapStudio_Work\\<job_id>）缓存管理
    # ------------------------------------------------------------------
    WORK_CACHE_FOLDER = "MutMapStudio_Work"

    @staticmethod
    def _safe_job_dirname(job_id: str) -> str:
        return re.sub(r"[^A-Za-z0-9._\-\u4e00-\u9fa5]+", "_", job_id or "run").strip("._-") or "run"

    def _work_cache_roots(self) -> list[str]:
        roots: list[str] = []
        if sys.platform != "win32":
            return roots
        try:
            from app.upstream_pipeline import _get_fixed_windows_drives

            for root, _free in _get_fixed_windows_drives(include_removable=True):
                try:
                    cand = os.path.join(root, self.WORK_CACHE_FOLDER)
                    if os.path.isdir(cand):
                        roots.append(cand)
                except OSError:
                    continue
        except Exception:
            pass
        return roots

    def _is_safe_work_dir(self, path: str, job_id: str) -> bool:
        norm = os.path.normpath(path or "")
        parent = os.path.basename(os.path.dirname(norm))
        return (
            bool(norm)
            and os.path.basename(norm) == self._safe_job_dirname(job_id)
            and parent.lower() == self.WORK_CACHE_FOLDER.lower()
        )

    @staticmethod
    def _dir_size_bytes(path: str) -> int:
        total = 0
        for root, _dirs, files in os.walk(path):
            for fn in files:
                try:
                    total += os.path.getsize(os.path.join(root, fn))
                except OSError:
                    pass
        return total

    def _cache_receipt(self, path):
        # Cache roots are shared by separate Windows installations. Remember only
        # a directory that this installation explicitly detached from a job.
        import hashlib
        name = hashlib.sha256(os.path.normcase(os.path.abspath(path)).encode("utf-8")).hexdigest()
        return os.path.join(self.runs_dir, "detached_work", name + ".txt")

    def _remember_cache(self, job_id, path):
        if not path or not self._is_safe_work_dir(path,job_id) or not os.path.isdir(path):
            return
        marker = self._cache_receipt(path)
        os.makedirs(os.path.dirname(marker), exist_ok=True)
        with open(marker, "w", encoding="utf-8") as f:
            f.write(job_id)

    def _shared_cache(self, path):
        prefix = os.path.normcase(os.path.abspath(path)) + os.sep
        with self._lock:
            return any(other.get("status") != "completed" and
                       os.path.normcase(os.path.abspath((other.get("config") or {}).get("wt_bam_path") or ".")).startswith(prefix)
                       for other in self._jobs.values())

    def _cache_state(self, path, job):
        name = os.path.basename(path)
        if (not self._is_safe_work_dir(path, name) or os.path.islink(path)
            or getattr(os.path, "isjunction", lambda p: False)(path)
            or os.path.exists(os.path.join(path, ".phenobsa.pid"))):
            return "protected"
        if self._shared_cache(path):
            return "protected"
        if job is None:
            return "orphan" if os.path.isfile(self._cache_receipt(path)) else "protected"
        if job.get("status") in ("queued", "running"):
            return "running"
        if job.get("status") != "completed":
            return "resumable"
        recorded = job.get("upstream_work_dir")
        if recorded and os.path.normcase(os.path.abspath(recorded)) == os.path.normcase(os.path.abspath(path)):
            return "completed"
        return "protected"

    def inspect_work_drive_cache(self) -> dict[str, Any]:
        """扫描各盘 MutMapStudio_Work 目录，按运行中 / 已完成 / 孤立（任务已删除）分类统计占用。"""
        with self._lock:
            by_safe = {self._safe_job_dirname(jid): dict(j) for jid, j in self._jobs.items()}
        items: list[dict[str, Any]] = []
        for root in self._work_cache_roots():
            try:
                names = sorted(os.listdir(root))
            except OSError:
                continue
            for name in names:
                p = os.path.join(root, name)
                try:
                    if not os.path.isdir(p):
                        continue
                    job = by_safe.get(name)
                    state = self._cache_state(p, job)
                    sz_gb = round(self._dir_size_bytes(p) / (1024 ** 3), 2)
                except OSError:
                    continue
                items.append({
                    "job_id": job.get("id") if job else name,
                    "job_name": (job or {}).get("name") or name,
                    "path": p,
                    "state": state,
                    "size_gb": sz_gb,
                })
        def total(state: Optional[str] = None) -> float:
            return round(sum(i["size_gb"] for i in items if state is None or i["state"] == state), 2)
        return {
            "items": items,
            "total_gb": total(),
            "orphan_gb": total("orphan"),
            "completed_gb": total("completed"),
            "running_gb": total("running"),
            "protected_gb": round(total("protected")+total("resumable"),2),
            "cleanable": sum(i["state"] in ("orphan","completed") for i in items),
            "detached": sum(i["state"] == "orphan" for i in items),
            "roots": self._work_cache_roots(),
        }

    def clean_work_drive_cache(self, include_completed: bool = False) -> dict[str, Any]:
        """清理工作盘上的 BAM 缓存：默认仅清理孤立目录，可选同时清理已完成任务；绝不触碰运行中/排队任务。"""
        report = self.inspect_work_drive_cache()
        removed = 0
        skipped_running = 0
        freed = 0.0
        failed = 0
        allowed = {"orphan", "completed"} if include_completed else {"orphan"}
        for item in report["items"]:
            path = item["path"]
            if item["state"] not in allowed:
                skipped_running += int(item["state"]=="running")
                continue
            try:
                with self._changing_job(item["job_id"]):
                    with self._lock:
                        job = self._jobs.get(item["job_id"])
                        if self._cache_state(path,job) not in allowed:
                            continue
                    shutil.rmtree(path)
                    removed += 1
                    freed += item["size_gb"]
                    marker = self._cache_receipt(path)
                    if os.path.isfile(marker):
                        os.remove(marker)
            except (ValueError, OSError):
                failed += 1
        return {"removed": removed, "freed_gb": round(freed, 2), "skipped_running": skipped_running,
                "failed": failed}

    def _remove_job_work_dir(self, job_id: str, job: Optional[dict[str, Any]]) -> None:
        candidates: list[str] = []
        if job and job.get("upstream_work_dir"):
            candidates.append(job["upstream_work_dir"])
        seen: set[str] = set()
        for cand in candidates:
            key = os.path.normcase(os.path.normpath(cand))
            if key in seen:
                continue
            seen.add(key)
            if (os.path.isdir(cand) and self._is_safe_work_dir(cand, job_id) and
                    self._cache_state(cand, {**(job or {}), "status": "completed"}) == "completed"):
                shutil.rmtree(cand, ignore_errors=True)

    def delete_job(self, job_id: str, clean_work_dir: bool = False) -> bool:
        with self._changing_job(job_id):
            return self._delete_job(job_id, clean_work_dir)

    def _delete_job(self, job_id, clean_work_dir):
        self._cancel_job(job_id)
        with self._lock:
            if job_id not in self._jobs:
                return False
            removed_job = self._jobs.pop(job_id, None)
            self._logs.pop(job_id, None)
            for mapping in (self._procs, self._job_meta, self._run_tokens, self._last_activity, self._log_totals, self._log_chars):
                mapping.pop(job_id, None)
            self._save_index()
        if clean_work_dir:
            self._remove_job_work_dir(job_id, removed_job)
        if removed_job:
            try:
                self._remember_cache(job_id, removed_job.get("upstream_work_dir"))
            except OSError:
                pass
        job_dir = os.path.join(self.runs_dir, job_id)
        if os.path.isdir(job_dir):
            shutil.rmtree(job_dir, ignore_errors=True)
        if os.path.isdir(job_dir):
            # 若因 Windows 文件句柄占用导致目录未能彻底删净，尝试移除摘要标记并登记防幽灵复活签名
            for rel in (
                ("out", "summary.json"),
                ("out", "compare", "compare_summary.json"),
                ("out", "transgene", "transgene_summary.json"),
            ):
                try:
                    p = os.path.join(job_dir, *rel)
                    if os.path.isfile(p):
                        os.remove(p)
                except OSError:
                    pass
            sig = _deleted_dir_signature(job_dir)
            if sig is not None:
                with self._lock:
                    self._suppressed_deleted[job_id] = sig
        else:
            with self._lock:
                self._suppressed_deleted.pop(job_id, None)
                self._ignored_scan_sigs.pop(job_id, None)
        return True

    def upstream_result_path(self, job_id: str) -> Optional[str]:
        job = self.get_job(job_id)
        if not job:
            return None
        local = os.path.join(self.runs_dir, job_id, "upstream", "work", "vcf")
        roots = [local]
        if job.get("upstream_work_dir"):
            roots.append(os.path.join(job["upstream_work_dir"], "vcf"))
        path = job.get("upstream_vcf_path")
        if not path:
            # Legacy jobs did not always store a path. Never guess between files.
            try:
                candidates = [os.path.join(local, f) for f in os.listdir(local)
                              if f.lower().endswith((".vcf.gz", ".vcf.bgz"))]
            except OSError:
                return None
            if len(candidates) != 1:
                return None
            path = candidates[0]
        path = os.path.realpath(path)
        if (os.path.normcase(os.path.dirname(path)) not in {os.path.normcase(os.path.realpath(p)) for p in roots}
                or not path.lower().endswith((".vcf.gz", ".vcf.bgz")) or not os.path.isfile(path)):
            return None
        return path

    def get_job_results(self, job_id: str) -> Optional[dict[str, Any]]:
        job = self.get_job(job_id)
        if not job:
            return None
        out_dir = job["out_dir"]

        def _read_json(rel: str) -> Any:
            p = os.path.join(out_dir, rel)
            if os.path.isfile(p):
                with open(p, "r", encoding="utf-8", errors="replace") as fh:
                    return json.load(fh)
            return None

        def _read_tsv(rel: str, limit: int = 2000) -> list[dict[str, str]]:
            p = os.path.join(out_dir, rel)
            if not os.path.isfile(p):
                return []
            rows: list[dict[str, str]] = []
            with open(p, "r", encoding="utf-8", errors="replace") as fh:
                reader = csv.DictReader(fh, delimiter="\t")
                for idx, row in enumerate(reader):
                    if idx >= limit:
                        break
                    rows.append(dict(row))
            return rows

        summary = _read_json("summary.json") or {}
        qc = _read_json(os.path.join("qc", "qc_metrics.json")) or summary.get("qc") or {}
        is_compare = job.get("mode") == "compare"
        is_transgene = job.get("mode") == "transgene"
        # Read the original audit separately as well, for older result folders.
        if (job.get("config") or {}).get("single_bulk_vs_ref") and not is_compare and not is_transgene and not qc.get("single_bulk_audit"):
            audit = _read_json("single_bulk_audit.json")
            if audit:
                qc["single_bulk_audit"] = audit
        failed_modules = {w.get("module") for w in job.get("warnings") or [] if isinstance(w,dict)}

        jid_url = quote(job_id, safe="-._~")
        compare_data = None
        transgene_data = None
        multi_method = None
        chrom_stats = None
        if is_transgene:
            transgene_data = _read_json(os.path.join("transgene", "transgene_summary.json")) or None
            if transgene_data:
                transgene_data = dict(transgene_data)
                for key, fname in (
                    ("summary_csv_url", "transgene_summary.csv"),
                    ("elements_csv_url", "transgene_elements_detail.csv"),
                    ("insertions_csv_url", "transgene_insertions.csv"),
                ):
                    if os.path.isfile(os.path.join(out_dir, "transgene", fname)):
                        transgene_data[key] = f"/runs/{jid_url}/out/transgene/{fname}"
                if self.phenotype_kb is not None and hasattr(self.phenotype_kb, "lookup"):
                    try:
                        from app.protein_annotator import lookup_gene_ortholog

                        sym_cache: dict[str, dict[str, str]] = {}

                        def _resolve_tg_gene_meta(gene_tok: str) -> dict[str, str]:
                            tok = str(gene_tok or "").strip()
                            if not tok or tok in ("-", "."):
                                return {}
                            low = tok.lower()
                            if low in sym_cache:
                                return sym_cache[low]
                            hit = self.phenotype_kb.lookup(tok, tok)
                            if not hit:
                                xo = lookup_gene_ortholog(tok, tok)
                                if xo and xo.get("ortholog_id"):
                                    hit = self.phenotype_kb.lookup(xo["ortholog_id"])
                            meta: dict[str, str] = {}
                            if isinstance(hit, dict) and hit.get("symbol"):
                                aliases = hit.get("aliases")
                                alias_str = ", ".join(str(x) for x in aliases) if isinstance(aliases, list) else str(aliases or "")
                                meta = {
                                    "gene_symbol": str(hit.get("symbol") or ""),
                                    "gene_aliases": alias_str,
                                    "gene_pheno_summary": str(hit.get("phenotype_summary") or ""),
                                }
                            sym_cache[low] = meta
                            return meta

                        def _enrich_loci_list(loci_raw: Any) -> Any:
                            if not isinstance(loci_raw, list):
                                return loci_raw
                            out_l = []
                            for loc in loci_raw:
                                if isinstance(loc, dict) and loc.get("gene") and not loc.get("gene_symbol"):
                                    meta = _resolve_tg_gene_meta(str(loc.get("gene") or ""))
                                    out_l.append({**loc, **meta} if meta else loc)
                                else:
                                    out_l.append(loc)
                            return out_l

                        transgene_data["insertion_loci"] = _enrich_loci_list(transgene_data.get("insertion_loci"))
                        if isinstance(transgene_data.get("tdna_screening"), list):
                            transgene_data["tdna_screening"] = [
                                ({**r, "insertion_loci": _enrich_loci_list(r.get("insertion_loci"))} if isinstance(r, dict) else r)
                                for r in transgene_data["tdna_screening"]
                            ]
                    except Exception:
                        pass
        elif is_compare:
            compare_data = _read_json(os.path.join("compare", "compare_summary.json")) or None
            if compare_data:
                compare_data = dict(compare_data)
                compare_data["genes_csv_url"] = f"/runs/{jid_url}/out/{quote(str(compare_data['genes_csv_rel']), safe='/-._~')}"
                compare_data["genes_tsv_url"] = f"/runs/{jid_url}/out/{quote(str(compare_data['genes_tsv_rel']), safe='/-._~')}"
                compare_data["vars_csv_url"] = f"/runs/{jid_url}/out/{quote(str(compare_data['vars_csv_rel']), safe='/-._~')}"
                compare_data["vars_tsv_url"] = f"/runs/{jid_url}/out/{quote(str(compare_data['vars_tsv_rel']), safe='/-._~')}"
                compare_data["chrom_csv_url"] = f"/runs/{jid_url}/out/{quote(str(compare_data['chrom_csv_rel']), safe='/-._~')}"
                if compare_data.get("editing_csv_rel") and os.path.isfile(os.path.join(out_dir, compare_data["editing_csv_rel"])):
                    compare_data["editing_csv_url"] = f"/runs/{jid_url}/out/{quote(str(compare_data['editing_csv_rel']), safe='/-._~')}"
                if compare_data.get("unverified_wt_rel") and os.path.isfile(os.path.join(out_dir, compare_data["unverified_wt_rel"])):
                    compare_data["unverified_wt_url"] = f"/runs/{jid_url}/out/{quote(str(compare_data['unverified_wt_rel']), safe='/-._~')}"
                ann_vcf = os.path.join(out_dir, "compare", "differential_annotated.vcf.gz")
                if os.path.isfile(ann_vcf):
                    compare_data["ann_vcf_url"] = f"/runs/{jid_url}/out/compare/differential_annotated.vcf.gz"
                g_stats = _read_json(os.path.join("compare", "genome_alignment_stats.json"))
                if g_stats:
                    compare_data["genome_alignment"] = g_stats
                sv_tsv = os.path.join(out_dir, "compare", "structural_variants.tsv")
                if os.path.isfile(sv_tsv):
                    compare_data["sv_tsv_url"] = f"/runs/{jid_url}/out/compare/structural_variants.tsv"
                raw_diff_vcf = os.path.join(out_dir, "compare", "genome_diff.vcf.gz")
                if os.path.isfile(raw_diff_vcf):
                    compare_data["raw_diff_vcf_url"] = f"/runs/{jid_url}/out/compare/genome_diff.vcf.gz"
        else:
            if "multi_method" not in failed_modules:
                multi_method = _read_json(os.path.join("multi_method", "multi_method_summary.json")) or None
            from app.chrom_stats import load_or_build_chrom_stats
            if "chrom_stats" not in failed_modules:
                chrom_stats = load_or_build_chrom_stats(out_dir, mode=job.get("mode", "mutmap"))
            if chrom_stats:
                chrom_stats = dict(chrom_stats)
                chrom_stats["summary_csv_url"] = f"/runs/{jid_url}/out/{quote(str(chrom_stats['summary_csv_rel']), safe='/-._~')}"
                tsv_rel = chrom_stats.get("summary_tsv_rel")
                chrom_stats["summary_tsv_url"] = (
                    f"/runs/{jid_url}/out/{quote(str(tsv_rel), safe='/-._~')}"
                    if tsv_rel and os.path.isfile(os.path.join(out_dir, tsv_rel))
                    else chrom_stats["summary_csv_url"]
                )
                chrom_stats["sites_csv_url"] = f"/runs/{jid_url}/out/{quote(str(chrom_stats['sites_csv_rel']), safe='/-._~')}"
        # 自动读取或按需补算基因型-表型克隆基因关联结果（支持新旧历史任务）
        phenotype_data = None
        if not is_transgene and self.phenotype_kb is not None and "phenotype" not in failed_modules:
            from app.phenotype_linker import load_or_build_phenotype_analysis

            ph = load_or_build_phenotype_analysis(out_dir, mode=job.get("mode", "mutmap"), kb=self.phenotype_kb)
            if ph:
                phenotype_data = dict(ph)
                phenotype_data["corr_csv_url"] = f"/runs/{jid_url}/out/{quote(str(ph['corr_csv_rel']), safe='/-._~')}"
                phenotype_data["gene_csv_url"] = f"/runs/{jid_url}/out/{quote(str(ph['gene_csv_rel']), safe='/-._~')}"
                if ph.get("plot_rel"):
                    phenotype_data["plot_url"] = f"/runs/{jid_url}/out/{quote(str(ph['plot_rel']), safe='/-._~')}"

        filter_rows = _read_tsv(os.path.join("tables", "filter_summary.tsv"), limit=100)
        candidate_regions = _read_tsv(os.path.join("candidates", "candidate_regions.tsv"), limit=max(500, len(summary.get("candidate_regions") or [])))
        candidate_variants = _read_tsv(os.path.join("candidates", "candidate_variants.tsv"), limit=2000)
        cand_var_path = os.path.join(out_dir, "candidates", "candidate_variants.tsv")
        counts = candidate_counts(cand_var_path)
        candidate_variants_total = counts["total"]

        plots: list[dict[str, Any]] = []
        plots_dir = os.path.join(out_dir, "plots")
        if os.path.isdir(plots_dir):
            for fname in sorted(os.listdir(plots_dir)):
                fpath = os.path.join(plots_dir, fname)
                if os.path.isfile(fpath):
                    low = fname.lower()
                    if "transgene_coverage_summary" in low:
                        title = "转基因 / T-DNA 覆盖度与深度总览图"
                    elif "transgene_elements_heatmap" in low:
                        title = "残留转基因与骨架元件覆盖热图"
                    elif "genotype_phenotype" in low:
                        title = "基因型-表型农艺性状富集与高优先靶点总览图"
                    elif "compare_chrom" in low:
                        title = "按染色体差异突变与受累基因分布图"
                    elif "compare_spectrum" in low:
                        title = "功能影响分类与碱基替换谱 (Ti/Tv · EMS)"
                    elif "multi_method" in low:
                        title = "多算法三轨交叉验证图 (SNP-index · G' · ED⁴)"
                    elif "manhattan" in low:
                        title = "全基因组曼哈顿图"
                    else:
                        title = "分染色体 SNP-index 分布图"
                    plots.append({
                        "filename": fname,
                        "title": title,
                        "is_image": low.endswith((".png", ".svg", ".jpg", ".jpeg")),
                        "url": f"/runs/{jid_url}/out/plots/{quote(fname, safe='-._~')}",
                        "size_bytes": os.path.getsize(fpath),
                    })

        # 收集所有核心导出文件供下载
        export_files: list[dict[str, Any]] = []
        for root, _dirs, files in os.walk(out_dir):
            for fname in sorted(files):
                fpath = os.path.join(root, fname)
                rel = os.path.relpath(fpath, out_dir).replace("\\", "/")
                export_files.append({
                    "rel_path": rel,
                    "filename": fname,
                    "size_bytes": os.path.getsize(fpath),
                    "url": f"/runs/{jid_url}/out/{quote(rel, safe='/-._~')}",
                })

        # 若本次为上游比对任务，附带上带材料名的原始 VCF 下载入口与集中归档路径
        upstream_vcf_info = None
        fpath = self.upstream_result_path(job_id)
        if fpath:
            fname = os.path.basename(fpath)
            url = f"/api/jobs/{jid_url}/upstream-vcf/{quote(fname, safe='-._~')}"
            sz = os.path.getsize(fpath)
            upstream_vcf_info = {
                "filename": fname, "url": url, "size_bytes": sz, "local_path": fpath,
                "archive_path": job.get("upstream_vcf_archive_path") or "",
            }
            for ext in (".csi", ".tbi", ""):
                if os.path.isfile(fpath + ext):
                    export_files.insert(0, {
                        "rel_path": f"upstream_vcf/{fname}{ext}", "filename": fname + ext,
                        "size_bytes": os.path.getsize(fpath + ext), "url": url + ext,
                    })

        from app.summary_report import is_cloning_summary_html

        iv_path = os.path.join(out_dir, "interactive_viewer.html")
        raw_rep_path = os.path.join(out_dir, "report.html")
        if os.path.isfile(iv_path):
            report_url = f"/runs/{jid_url}/out/interactive_viewer.html"
        elif os.path.isfile(raw_rep_path) and not is_cloning_summary_html(raw_rep_path):
            report_url = f"/runs/{jid_url}/out/report.html"
        else:
            report_url = None
        summary_report_url = f"/api/jobs/{jid_url}/summary-report"
        summary_report_download_url = f"/api/jobs/{jid_url}/summary-report?download=true"

        return {
            "job": job,
            "summary": summary,
            "qc": qc,
            "reference_qc": _read_json("reference_qc.json"),
            "exome_qc": _read_json("exome_qc.json"),
            "compare": compare_data,
            "transgene": transgene_data,
            "phenotype": phenotype_data,
            "multi_method": multi_method,
            "chrom_stats": chrom_stats,
            "filter_summary": filter_rows,
            "candidate_regions": candidate_regions,
            "candidate_variants": candidate_variants,
            "candidate_variants_total": candidate_variants_total,
            "candidate_counts": counts,
            "plots": plots,
            "report_url": report_url,
            "summary_report_url": summary_report_url,
            "summary_report_download_url": summary_report_download_url,
            "upstream_vcf": upstream_vcf_info,
            "files": export_files,
        }

    async def stream_job_events(self, job_id: str, after=None, heartbeat_sec=3.0):
        """Push deltas, including an idle heartbeat. Reconnects use the absolute line cursor."""
        sent, previous, last_push = after, None, 0.0
        while True:
            snap = await asyncio.to_thread(self.monitor_snapshot, job_id, sent)
            if not snap:
                yield 'data: {"type":"not_found"}\n\n'
                return
            job = snap["job"]
            sent = snap["log_cursor"]
            signature = (job["status"], job.get("stage"), job.get("stage_label"), job.get("progress"),
                         job.get("eta_sec"), job.get("worker_alive"), job.get("warning_count"),
                         job.get("stage_states"), job.get("run_no"), job.get("reused_steps"), job.get("finalizing"))
            now = time.monotonic()
            if snap["logs"] or signature != previous or now - last_push >= heartbeat_sec:
                previous, last_push = signature, now
                payload = {"type": "update", "job": job, "new_logs": snap["logs"],
                           "log_cursor": sent, "log_reset": snap["log_reset"]}
                yield f"id: {sent}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"
            if job["status"] in ("completed", "failed", "cancelled"):
                yield f"data: {json.dumps({'type': 'done', 'job': job}, ensure_ascii=False)}\n\n"
                return
            await asyncio.sleep(0.35)
