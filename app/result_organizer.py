"""结果单层平铺交付视图与自定义默认 runs 总目录管理模块。"""

from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
from typing import Any

_CONFIG_FILENAME = "runs_storage_config.json"


def _config_path(project_root: str) -> str:
    return os.path.join(project_root, _CONFIG_FILENAME)


def _is_dir_writable(path: str) -> bool:
    try:
        os.makedirs(path, exist_ok=True)
        fd, probe = tempfile.mkstemp(prefix=".seqfree_probe_", dir=path)
        os.close(fd)
        os.remove(probe)
        return True
    except OSError:
        return False


def resolve_runs_dir(project_root: str) -> dict[str, Any]:
    """按优先级解析生效的 runs 总目录（环境变量 > 持久化配置 > 默认 runs/），不可用时安全回退。"""
    default_dir = os.path.abspath(os.path.join(project_root, "runs"))
    env_dir = str(os.environ.get("SEQFREE_RUNS_DIR") or os.environ.get("PHENOBSA_RUNS_DIR") or "").strip()
    if env_dir:
        cand = os.path.abspath(env_dir)
        if _is_dir_writable(cand):
            return {
                "effective_dir": cand,
                "default_dir": default_dir,
                "configured_dir": cand,
                "is_custom": os.path.normcase(cand) != os.path.normcase(default_dir),
                "fallback_warning": "",
            }

    cfg_file = _config_path(project_root)
    configured_dir = ""
    if os.path.isfile(cfg_file):
        try:
            with open(cfg_file, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            configured_dir = str((data or {}).get("runs_dir") or "").strip()
        except Exception:
            configured_dir = ""

    if configured_dir:
        cand = os.path.abspath(configured_dir)
        drive, _ = os.path.splitdrive(cand)
        if (not drive or os.path.exists(drive + os.sep)) and _is_dir_writable(cand):
            return {
                "effective_dir": cand,
                "default_dir": default_dir,
                "configured_dir": cand,
                "is_custom": os.path.normcase(cand) != os.path.normcase(default_dir),
                "fallback_warning": "",
            }
        os.makedirs(default_dir, exist_ok=True)
        return {
            "effective_dir": default_dir,
            "default_dir": default_dir,
            "configured_dir": cand,
            "is_custom": False,
            "fallback_warning": f"自定义结果目录不可用（{cand}），已自动回退到默认目录：{default_dir}",
        }

    os.makedirs(default_dir, exist_ok=True)
    return {
        "effective_dir": default_dir,
        "default_dir": default_dir,
        "configured_dir": "",
        "is_custom": False,
        "fallback_warning": "",
    }


def save_runs_dir_config(project_root: str, custom_dir: str) -> dict[str, Any]:
    """保存或恢复默认 runs 总保存目录配置（独立存储在程序根目录，不随目标盘消失）。"""
    cfg_file = _config_path(project_root)
    default_dir = os.path.abspath(os.path.join(project_root, "runs"))
    cleaned = str(custom_dir or "").strip()
    if not cleaned or os.path.normcase(os.path.abspath(cleaned)) == os.path.normcase(default_dir):
        if os.path.isfile(cfg_file):
            try:
                os.remove(cfg_file)
            except OSError:
                pass
        os.makedirs(default_dir, exist_ok=True)
        res = resolve_runs_dir(project_root)
        res["message"] = "已恢复为程序默认结果保存目录。"
        return res

    target = os.path.abspath(cleaned)
    if not _is_dir_writable(target):
        raise ValueError(f"目标目录不可写或无法创建：{target}")

    tmp = cfg_file + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump({"runs_dir": target}, fh, ensure_ascii=False, indent=2)
    os.replace(tmp, cfg_file)
    res = resolve_runs_dir(project_root)
    res["message"] = "已保存自定义默认结果保存目录，重启软件或新建任务即可生效。"
    return res


def _link_or_copy(src: str, dst: str) -> str:
    """优先使用零空间占用的同盘硬链接，跨盘或失败时安全回退复制。"""
    if os.path.exists(dst):
        try:
            os.remove(dst)
        except OSError:
            pass
    try:
        os.link(src, dst)
        return "hardlink"
    except OSError:
        shutil.copy2(src, dst)
        return "copy"


def derive_analysis_type_token(meta: dict[str, Any] | None = None, out_dir: str = "") -> str:
    """根据任务配置或输出目录产物推导英文分析类型标签。"""
    cfg = meta if isinstance(meta, dict) else {}
    nested = cfg.get("config") if isinstance(cfg.get("config"), dict) else {}
    mode = str(cfg.get("mode") or nested.get("mode") or "").strip().lower()
    cmp_input = str(cfg.get("compare_input_mode") or nested.get("compare_input_mode") or "").strip().lower()

    if not mode and out_dir:
        if os.path.isfile(os.path.join(out_dir, "transgene", "transgene_summary.json")):
            mode = "transgene"
        elif os.path.isfile(os.path.join(out_dir, "compare", "genome_alignment_stats.json")):
            mode = "compare"
            cmp_input = "two_genomes"
        elif os.path.isfile(os.path.join(out_dir, "compare", "compare_summary.json")):
            mode = "compare"

    if mode == "transgene":
        return "Transgene_TDNA"
    if mode == "compare":
        return "GenomeCompare" if cmp_input == "two_genomes" else "VariantCompare"
    if mode == "mutmap_plus":
        return "GeneCloning_MutMapPlus"
    return "GeneCloning_MutMap"


def build_analysis_report_filename(job: dict[str, Any], job_id: str) -> str:
    """生成包含英文分析项目名称的离线 HTML 报告下载文件名。"""
    job_dict = job if isinstance(job, dict) else {}
    type_tok = derive_analysis_type_token(job_dict, str(job_dict.get("out_dir") or ""))
    raw_name = str(job_dict.get("name") or job_id)
    safe_stem = re.sub(r"[^A-Za-z0-9._\-\u4e00-\u9fa5]+", "_", raw_name).strip("._-")[:64] or job_id
    if type_tok.lower() in safe_stem.lower():
        return f"{safe_stem}_Report.html"
    return f"{safe_stem}_{type_tok}_Report.html"


def organize_flat_deliverables(
    job_dir: str,
    out_dir: str,
    job_meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """在保留原始 out/ 子目录结构零破坏的前提下，生成单层平铺直达目录 00_核心结果直达/ 与 _system_manifest.json。"""
    if not job_dir or not out_dir or not os.path.isdir(out_dir):
        return {"flat_dir": "", "count": 0, "files": []}

    flat_dir = os.path.join(job_dir, "00_核心结果直达")
    os.makedirs(flat_dir, exist_ok=True)
    analysis_tag = derive_analysis_type_token(job_meta, out_dir=out_dir)

    specs: list[tuple[str, list[str]]] = [
        (f"01_{analysis_tag}_Report.html", ["report.html"]),
        ("02_交互式缩放图谱.html", ["interactive_viewer.html"]),
        ("03_全基因组SNP-index峰值图.png", ["plots/snp_index_manhattan.png"]),
        ("04_分染色体SNP-index图.png", ["plots/snp_index.png"]),
        ("05_多算法交叉验证图.png", ["plots/multi_method_comparison.png"]),
        ("06_基因型表型总览图.png", ["plots/genotype_phenotype_overview.png"]),
        ("07_品种对比分布图.png", ["plots/compare_chrom_distribution.png"]),
        ("08_品种对比替换谱图.png", ["plots/compare_effect_spectrum.png"]),
        ("09_染色体SNP-index汇总表.csv", ["tables/chrom_snp_index_summary.csv"]),
        ("10_候选位点与基因表.tsv", ["candidates/candidate_variants.tsv"]),
        ("11_基因型表型关联详表.csv", ["phenotype/genotype_phenotype_correlations.csv", "phenotype/phenotype_correlations.tsv"]),
        ("11b_克隆基因表型汇总表.csv", ["phenotype/cloned_gene_phenotype_summary.csv"]),
        ("12_受累突变基因表.tsv", ["compare/mutated_genes.tsv"]),
        ("12b_基因编辑靶点验证表.csv", ["compare/editing_targets_summary.csv"]),
        ("12c_双基因组结构变异表.tsv", ["compare/structural_variants.tsv"]),
        ("13_转基因检测总表.csv", ["transgene/transgene_summary.csv"]),
        ("14_残留元件注释明细表.csv", ["transgene/transgene_elements_detail.csv"]),
        ("15_植物基因组插入位点表.csv", ["transgene/transgene_insertions.csv"]),
        ("16_转基因覆盖度图.png", ["plots/transgene_coverage_summary.png"]),
        ("17_转基因元件残留热图.png", ["plots/transgene_elements_heatmap.png"]),
    ]

    placed: list[dict[str, str]] = []
    for flat_name, candidates in specs:
        for rel in candidates:
            src = os.path.join(out_dir, *rel.split("/"))
            if os.path.isfile(src) and os.path.getsize(src) > 0:
                dst = os.path.join(flat_dir, flat_name)
                method = _link_or_copy(src, dst)
                placed.append({"name": flat_name, "source": src, "method": method})
                break

    # 挂载上游标准 VCF（若存在）
    vcf_cand = None
    if isinstance(job_meta, dict):
        for k in ("upstream_vcf_path", "vcf_path"):
            p = str(job_meta.get(k) or "").strip()
            if p and os.path.isfile(p) and os.path.getsize(p) > 0:
                vcf_cand = p
                break
    if vcf_cand is None:
        up_vcf_dir = os.path.join(job_dir, "upstream", "out", "vcf")
        if os.path.isdir(up_vcf_dir):
            for fn in sorted(os.listdir(up_vcf_dir)):
                if fn.endswith((".vcf.gz", ".vcf")):
                    fp = os.path.join(up_vcf_dir, fn)
                    if os.path.isfile(fp) and os.path.getsize(fp) > 0:
                        vcf_cand = fp
                        break
    if vcf_cand:
        ext = ".vcf.gz" if vcf_cand.endswith(".vcf.gz") else ".vcf"
        v_name = f"13_上游标准变异文件{ext}"
        method = _link_or_copy(vcf_cand, os.path.join(flat_dir, v_name))
        placed.append({"name": v_name, "source": vcf_cand, "method": method})

    manifest = {
        "flat_dir": flat_dir,
        "system_dirs": {
            "out_dir": out_dir,
            "logs": os.path.join(job_dir, "job.log"),
            "upstream": os.path.join(job_dir, "upstream"),
        },
        "deliverables": placed,
    }
    manifest_path = os.path.join(job_dir, "_system_manifest.json")
    try:
        with open(manifest_path + ".tmp", "w", encoding="utf-8") as fh:
            json.dump(manifest, fh, ensure_ascii=False, indent=2)
        os.replace(manifest_path + ".tmp", manifest_path)
    except OSError:
        pass

    return {"flat_dir": flat_dir, "count": len(placed), "files": [x["name"] for x in placed]}
