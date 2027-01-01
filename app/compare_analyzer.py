"""任意材料 / 品种 vs 野生型比较突变分析与受累基因汇总引擎（纯 Python 原生）。

支持三种常见实验对比场景：
1. joint_vcf: 单个多样本 VCF 中选择「野生型对照 (WT)」与「待测材料 / 品种 / 突变体」两列对比；
2. two_vcf: 分别提供「野生型 VCF」与「待测材料 VCF」两个独立文件对比；
3. single_vcf_vs_ref: 仅提供单个「待测材料 VCF」，直接以参考基因组作为野生型对照。

自动复用 MutMap v3.0.0 内置纯 Python GFF3/GTF + FASTA 编码区效应注释器（VariantAnnotator），
额外解析 GFF3 基因功能描述（Note / description / product），输出受累突变基因总表、
全基因组差异位点明细、按染色体汇总统计、碱基替换谱（含 Ti/Tv 与 EMS G>A/C>T 特征）
以及出版级高分辨率统计图与 Excel 友好 CSV 文件。
"""

from __future__ import annotations

from collections import Counter, defaultdict
import csv
import gzip
import io
import json
import math
import os
import re
import sqlite3
import sys
import threading
from typing import Any, Callable, Optional
from urllib.parse import unquote

from app.protein_annotator import format_gene_fallback_desc
from app.vcf_utils import open_text_auto

IMPACT_ORDER = {"HIGH": 0, "MODERATE": 1, "LOW": 2, "MODIFIER": 3, "": 4}

DIFF_TYPE_LABELS = {
    "hom_novel": "纯合新突变 (0/0→1/1)",
    "het_novel": "杂合新突变 (0/0→0/1)",
    "biallelic_het": "双等位复合杂合 (0/0→1/2)",
    "het_to_hom": "杂合转纯合 (0/1→1/1)",
    "alt_switch": "多等位切换",
    "wt_only_hom": "野生型独有 (1/1→0/0)",
    "wt_only_het": "野生型差异 (偏向参考)",
}

EFFECT_ZH_MAP = {
    "stop_gained": "无义突变(提前终止)",
    "stop_lost": "终止密码子丢失",
    "start_lost": "起始密码子丢失",
    "frameshift_variant": "移码突变",
    "splice_donor_variant": "剪接供体破坏",
    "splice_acceptor_variant": "剪接受体破坏",
    "missense_variant": "错义突变",
    "inframe_insertion": "框内插入",
    "inframe_deletion": "框内缺失",
    "disruptive_inframe_insertion": "破坏性框内插入",
    "disruptive_inframe_deletion": "破坏性框内缺失",
    "synonymous_variant": "同义突变",
    "splice_region_variant": "剪接区附近变异",
    "5_prime_UTR_variant": "5' UTR 变异",
    "3_prime_UTR_variant": "3' UTR 变异",
    "intron_variant": "内含子变异",
    "upstream_gene_variant": "基因上游 2kb 调控区",
    "downstream_gene_variant": "基因下游 2kb 调控区",
    "non_coding_transcript_exon_variant": "非编码外显子变异",
    "intergenic_region": "基因间区",
}

_FLANK_ONLY_EFFECTS = frozenset({"upstream_gene_variant", "downstream_gene_variant", "intergenic_region"})

# 6 类标准化单碱基替换谱（按嘧啶参考碱基折叠）
_SUB_FOLD = {
    ("C", "T"): "C>T / G>A",
    ("G", "A"): "C>T / G>A",
    ("T", "C"): "T>C / A>G",
    ("A", "G"): "T>C / A>G",
    ("C", "A"): "C>A / G>T",
    ("G", "T"): "C>A / G>T",
    ("C", "G"): "C>G / G>C",
    ("G", "C"): "C>G / G>C",
    ("T", "A"): "T>A / A>T",
    ("A", "T"): "T>A / A>T",
    ("T", "G"): "T>G / A>C",
    ("A", "C"): "T>G / A>C",
}
_SUB_ORDER = [
    "C>T / G>A",
    "T>C / A>G",
    "C>A / G>T",
    "C>G / G>C",
    "T>A / A>T",
    "T>G / A>C",
]
_TRANSITIONS = frozenset({("A", "G"), ("G", "A"), ("C", "T"), ("T", "C")})
_EMS_CHANGES = frozenset({("G", "A"), ("C", "T")})

_NATURAL_RE = re.compile(r"(\d+)")
_GTF_ATTR_RE = re.compile(r'([A-Za-z_][A-Za-z0-9_.-]*)\s+(?:"([^"]*)"|([^;\s"]+))')


def _chrom_sort_key(chrom: str) -> tuple[Any, ...]:
    parts = _NATURAL_RE.split(str(chrom))
    return tuple((0, int(p)) if p.isdigit() else (1, p.lower()) for p in parts)


def _safe_int(val: Any, default: int = 0) -> int:
    try:
        return int(float(val))
    except Exception:
        return default


def _safe_float(val: Any, default: Optional[float] = None) -> Optional[float]:
    if val is None or val == "" or val == ".":
        return default
    try:
        return float(val)
    except Exception:
        return default


def _parse_sample_call(fmt_fields: list[str], sample_raw: str) -> dict[str, Any]:
    """解析单个样本列的 GT / DP / AD / GQ，兼容 bcftools、GATK、FreeBayes 等各类 VCF。"""
    vals = sample_raw.split(":")
    kv = {k: vals[i] for i, k in enumerate(fmt_fields) if i < len(vals)}

    gt_raw = kv.get("GT", "./.")
    if not gt_raw or gt_raw in (".", "./.", ".|."):
        alleles: Optional[list[int]] = None
    else:
        sep = "|" if "|" in gt_raw else "/"
        parts = gt_raw.split(sep)
        if any(p == "." or p == "" for p in parts):
            alleles = None
        else:
            try:
                alleles = [int(p) for p in parts]
            except ValueError:
                alleles = None

    ad_counts: Optional[list[int]] = None
    ad_str = kv.get("AD")
    if ad_str and ad_str != ".":
        try:
            ad_counts = [int(x) for x in ad_str.split(",") if x != "."]
        except ValueError:
            ad_counts = None

    dp: Optional[int] = None
    dp_str = kv.get("DP")
    if dp_str and dp_str != ".":
        try:
            dp = int(dp_str)
        except ValueError:
            dp = None
    if dp is None and ad_counts:
        dp = sum(ad_counts)

    gq = _safe_float(kv.get("GQ"), None)

    return {
        "gt_raw": gt_raw,
        "alleles": alleles,
        "dp": dp,
        "ad": ad_counts,
        "gq": gq,
    }


def _allele_af(call: dict[str, Any], allele_idx: int) -> Optional[float]:
    ad = call.get("ad")
    if not ad or allele_idx < 0 or allele_idx >= len(ad):
        return None
    total = sum(ad)
    if total <= 0:
        return None
    return ad[allele_idx] / total


def _gt_display(alleles: Optional[list[int]], fallback: str = "./.") -> str:
    if not alleles:
        return fallback
    return "/".join(str(a) for a in sorted(alleles))


def _zygosity(alleles: Optional[list[int]]) -> str:
    """判定基因型纯杂合状态：ref_hom / alt_hom / het / missing。"""
    if not alleles:
        return "missing"
    s = set(alleles)
    if s == {0}:
        return "ref_hom"
    if len(s) == 1:
        return "alt_hom"
    return "het"


def _classify_pair(
    wt_alleles: list[int],
    mat_alleles: list[int],
    alts: list[str],
) -> Optional[tuple[str, int, str, str]]:
    """比较野生型与待测材料基因型。

    返回 (diff_type, chosen_alt_idx_1based, alt_seq, mat_zygosity) 或 None（无差异）。
    """
    wt_sorted = sorted(wt_alleles)
    mat_sorted = sorted(mat_alleles)
    if wt_sorted == mat_sorted:
        return None

    wt_set = set(wt_sorted)
    mat_set = set(mat_sorted)
    wt_zyg = _zygosity(wt_sorted)
    mat_zyg = _zygosity(mat_sorted)

    # 优先选待测材料中相对野生型新增的非参考等位基因
    mat_non_ref = [a for a in mat_sorted if a > 0]
    wt_non_ref = [a for a in wt_sorted if a > 0]
    novel_in_mat = [a for a in mat_non_ref if a not in wt_set]

    if wt_zyg == "ref_hom" and mat_non_ref:
        alt_idx = novel_in_mat[0] if novel_in_mat else mat_non_ref[0]
        if alt_idx < 1 or alt_idx > len(alts):
            return None
        diff_type = "hom_novel" if mat_zyg == "alt_hom" else "het_novel"
        return diff_type, alt_idx, alts[alt_idx - 1], ("hom" if mat_zyg == "alt_hom" else "het")

    if wt_zyg == "het" and mat_zyg == "alt_hom" and mat_non_ref:
        alt_idx = mat_non_ref[0]
        if alt_idx < 1 or alt_idx > len(alts):
            return None
        diff_type = "het_to_hom" if alt_idx in wt_set else "alt_switch"
        return diff_type, alt_idx, alts[alt_idx - 1], "hom"

    if novel_in_mat:
        alt_idx = novel_in_mat[0]
        if alt_idx < 1 or alt_idx > len(alts):
            return None
        return "alt_switch", alt_idx, alts[alt_idx - 1], ("hom" if mat_zyg == "alt_hom" else "het")

    # 其余为野生型携带 ALT 而待测材料回复为参考（或由纯合变为杂合）
    if wt_non_ref:
        alt_idx = wt_non_ref[0]
        if alt_idx < 1 or alt_idx > len(alts):
            return None
        if wt_zyg == "alt_hom" and mat_zyg == "ref_hom":
            return "wt_only_hom", alt_idx, alts[alt_idx - 1], "ref"
        return "wt_only_het", alt_idx, alts[alt_idx - 1], ("ref" if mat_zyg == "ref_hom" else "het")

    return None


def _classify_pair_all(
    wt_alleles: list[int],
    mat_alleles: list[int],
    alts: list[str],
) -> list[tuple[str, int, str, str]]:
    """比较野生型与待测材料基因型，完整拆分同一坐标的双等位复合杂合（如 0/0→1/2）。"""
    wt_sorted = sorted(wt_alleles)
    mat_sorted = sorted(mat_alleles)
    if wt_sorted == mat_sorted:
        return []
    wt_set = set(wt_sorted)
    novel_unique = list(dict.fromkeys(a for a in mat_sorted if a > 0 and a not in wt_set))
    if len(novel_unique) >= 2 and all(a > 0 for a in mat_sorted):
        out: list[tuple[str, int, str, str]] = []
        for alt_idx in novel_unique:
            if 1 <= alt_idx <= len(alts):
                out.append(("biallelic_het", alt_idx, alts[alt_idx - 1], "het"))
        if out:
            return out
    single = _classify_pair(wt_alleles, mat_alleles, alts)
    return [single] if single is not None else []


def _is_biallelic_gt(gt_str: Any) -> bool:
    """判定 GT 字符串是否为不含参考等位基因的双等位复合杂合（如 1/2、1|2）。"""
    s = str(gt_str or "").strip()
    if not s or s in (".", "./.", ".|."):
        return False
    parts = [p for p in re.split(r"[/|]", s) if p != ""]
    if len(parts) < 2:
        return False
    try:
        vals = [int(p) for p in parts]
    except ValueError:
        return False
    return len(set(vals)) >= 2 and all(v > 0 for v in vals)


def _build_target_windows(
    cleaned_inputs: list[dict[str, Any]],
    hits_by_idx: dict[int, list[dict[str, Any]]],
) -> dict[str, list[tuple[int, int]]]:
    """构建按归一化染色体名索引的靶点窗口区间表（前后外扩 5 bp 以覆盖贴边 InDel）。"""
    wins: dict[str, list[tuple[int, int]]] = defaultdict(list)
    for item in cleaned_inputs:
        win_bp = int(item.get("window_bp") or 20)
        for h in hits_by_idx.get(item["idx"]) or []:
            ch = str(h.get("chrom") or "").strip().lower()
            if not ch:
                continue
            iv = (max(1, int(h["start"]) - win_bp - 5), int(h["end"]) + win_bp + 5)
            wins[ch].append(iv)
            stripped = re.sub(r"^chr0*", "", ch)
            if stripped and stripped != ch:
                wins[stripped].append(iv)
    return wins


def _is_in_target_windows(
    chrom: str,
    pos: int,
    ref_len: int,
    wins_by_chrom: dict[str, list[tuple[int, int]]],
) -> bool:
    if not wins_by_chrom:
        return False
    ch = str(chrom or "").strip().lower()
    ivs = wins_by_chrom.get(ch)
    if not ivs:
        stripped = re.sub(r"^chr0*", "", ch)
        ivs = wins_by_chrom.get(stripped)
    if not ivs:
        return False
    v_end = pos + max(1, ref_len) - 1
    for ws, we in ivs:
        if not (v_end < ws or pos > we):
            return True
    return False


def _parse_existing_ann(info_str: str, chosen_alt: str) -> Optional[dict[str, str]]:
    """若输入 VCF 已自带 SnpEff / MutMap 格式 INFO/ANN= 字段，直接提取最高影响注释。"""
    if not info_str or "ANN=" not in info_str:
        return None
    ann_val = ""
    for part in info_str.split(";"):
        if part.startswith("ANN="):
            ann_val = part[4:]
            break
    if not ann_val:
        return None

    best_matched: Optional[tuple[int, dict[str, str]]] = None
    best_fallback: Optional[tuple[int, dict[str, str]]] = None
    for entry in ann_val.split(","):
        fields = entry.split("|")
        if len(fields) < 5:
            continue
        allele = fields[0].upper() if fields[0] else ""
        effect = (fields[1] or "").split("&")[0]
        impact = (fields[2] or "MODIFIER").upper()
        gene_name = fields[3] or fields[4] or ""
        gene_id = fields[4] or fields[3] or ""
        tx_id = fields[6] if len(fields) > 6 else ""
        hgvs_c = fields[9] if len(fields) > 9 else ""
        hgvs_p = fields[10] if len(fields) > 10 else ""
        rank = IMPACT_ORDER.get(impact, 4)
        cand = {
            "effect": effect,
            "impact": impact,
            "gene_name": gene_name,
            "gene_id": gene_id,
            "transcript_id": tx_id,
            "hgvs_c": hgvs_c,
            "hgvs_p": hgvs_p,
            "allele_matched": True,
        }
        if chosen_alt and allele and allele == chosen_alt.upper():
            if best_matched is None or rank < best_matched[0]:
                best_matched = (rank, cand)
        elif not chosen_alt:
            if best_matched is None or rank < best_matched[0]:
                best_matched = (rank, cand)
        else:
            if best_fallback is None or rank < best_fallback[0]:
                fb = dict(cand)
                fb["allele_matched"] = False
                best_fallback = (rank, fb)
    if best_matched is not None:
        return best_matched[1]
    return best_fallback[1] if best_fallback else None


def _parse_ann_string(ann_val: str) -> dict[str, str]:
    """解析 VariantAnnotator.annotate_variant 返回的 ANN 字符串（已按影响严重度排好序）。"""
    first = ann_val.split(",", 1)[0]
    fields = first.split("|")
    effect = (fields[1] if len(fields) > 1 else "").split("&")[0] or "sequence_variant"
    impact = (fields[2] if len(fields) > 2 else "MODIFIER").upper() or "MODIFIER"
    gene_name = fields[3] if len(fields) > 3 else ""
    gene_id = fields[4] if len(fields) > 4 else ""
    tx_id = fields[6] if len(fields) > 6 else ""
    hgvs_c = fields[9] if len(fields) > 9 else ""
    hgvs_p = fields[10] if len(fields) > 10 else ""
    return {
        "effect": effect,
        "impact": impact,
        "gene_name": gene_name or gene_id,
        "gene_id": gene_id or gene_name,
        "transcript_id": tx_id,
        "hgvs_c": hgvs_c,
        "hgvs_p": hgvs_p,
    }


def _parse_gff_gene_metadata(gff_path: str) -> tuple[dict[str, dict[str, Any]], set[str]]:
    """轻量单遍扫描 GFF3/GTF，提取基因坐标与功能描述（Note / description / product）及染色体集合。"""
    meta: dict[str, dict[str, Any]] = {}
    gff_chroms: set[str] = set()
    is_gtf_default = gff_path.lower().endswith((".gtf", ".gtf.gz"))

    with open_text_auto(gff_path, "rt") as fh:
        for raw in fh:
            if not raw or raw.startswith("#"):
                continue
            cols = raw.rstrip("\r\n").split("\t")
            if len(cols) < 9:
                continue
            chrom = cols[0]
            gff_chroms.add(chrom)
            ftype = cols[2].lower()
            if ftype not in ("gene", "mrna", "transcript", "protein_coding_gene", "ncrna_gene", "pseudogene"):
                continue
            start = _safe_int(cols[3], 0)
            end = _safe_int(cols[4], 0)
            strand = cols[6] if cols[6] in ("+", "-") else "+"
            attr_str = cols[8]

            attrs: dict[str, str] = {}
            is_gtf = is_gtf_default and "=" not in attr_str.split(";", 1)[0]
            if is_gtf:
                for m in _GTF_ATTR_RE.finditer(attr_str):
                    attrs[m.group(1)] = m.group(2) if m.group(2) is not None else (m.group(3) or "")
            else:
                for p in attr_str.split(";"):
                    p = p.strip()
                    if not p or "=" not in p:
                        continue
                    k, v = p.split("=", 1)
                    attrs[k.strip()] = unquote(v.strip())

            desc = (
                attrs.get("Note")
                or attrs.get("note")
                or attrs.get("description")
                or attrs.get("Description")
                or attrs.get("product")
                or attrs.get("gene_biotype")
                or ""
            ).strip()
            # 清理 Ensembl 常见的 [Source:...] 尾部冗长引用，使表格简洁可读
            if "[Source:" in desc:
                desc = desc.split("[Source:", 1)[0].strip()

            gid = (
                attrs.get("gene_id")
                or attrs.get("Parent")
                or attrs.get("ID")
                or attrs.get("Locus_id")
                or ""
            )
            if "," in gid:
                gid = gid.split(",", 1)[0]
            # 兼容 Ensembl Plants 的 "gene:Zm00001eb..." 前缀
            gid_clean = gid.split(":", 1)[1] if ":" in gid and gid.split(":", 1)[0].lower() in ("gene", "transcript", "mrna") else gid
            gname = attrs.get("gene_name") or attrs.get("Name") or attrs.get("symbol") or attrs.get("Alias") or gid_clean
            if not desc or desc.lower() in ("protein_coding", "gene", "mrna", "transcript", "ncrna", "pseudogene"):
                fb_desc = format_gene_fallback_desc(gid_clean or gid, gname)
                if fb_desc:
                    desc = fb_desc

            info = {
                "gene_id": gid_clean or gid,
                "gene_name": gname or gid_clean,
                "chrom": chrom,
                "start": start,
                "end": end,
                "strand": strand,
                "description": desc,
            }

            keys_to_register = {k for k in (gid, gid_clean, attrs.get("ID", ""), gname) if k}
            for k in keys_to_register:
                prev = meta.get(k)
                if prev is None:
                    meta[k] = dict(info)
                else:
                    if not prev.get("description") and desc:
                        prev["description"] = desc
                    if ftype in ("gene", "protein_coding_gene"):
                        prev["start"] = start
                        prev["end"] = end
                        prev["strand"] = strand

    return meta, gff_chroms


def _load_wt_vcf_index(
    wt_vcf_path: str,
    wt_sample_index: int,
    min_depth: int,
    min_qual: float,
) -> tuple[dict[tuple[str, int, str], dict[str, Any]], str, int]:
    """在 two_vcf 模式下读取野生型 VCF，建立按 (chrom, pos, ref) 索引的轻量字典。"""
    wt_map: dict[tuple[str, int, str], dict[str, Any]] = {}
    wt_name = os.path.basename(wt_vcf_path)
    total_wt = 0

    with open_text_auto(wt_vcf_path, "rt") as fh:
        for raw in fh:
            if not raw or raw.startswith("##"):
                continue
            if raw.startswith("#CHROM"):
                cols = raw.rstrip("\r\n").split("\t")
                samples = cols[9:]
                if samples and 0 <= wt_sample_index < len(samples):
                    wt_name = samples[wt_sample_index]
                continue
            cols = raw.rstrip("\r\n").split("\t")
            if len(cols) < 10:
                continue
            total_wt += 1
            chrom = cols[0]
            pos = _safe_int(cols[1], 0)
            ref = cols[3].upper()
            alts = [a.upper() for a in cols[4].split(",") if a and a != "."]
            # Explicit reference calls (ALT=.) are valid evidence, unlike absent records.
            if cols[6] not in ("PASS", "."):
                continue
            qual = _safe_float(cols[5], None)
            if min_qual > 0 and (qual is None or qual < min_qual):
                continue
            fmt = cols[8].split(":")
            col_idx = 9 + wt_sample_index
            if col_idx >= len(cols):
                continue
            call = _parse_sample_call(fmt, cols[col_idx])
            alleles = call["alleles"]
            if not alleles or any(a < 0 or a > len(alts) for a in alleles):
                continue
            dp = call["dp"]
            if min_depth > 0 and (dp is None or dp < min_depth):
                continue
            # 存储实际出现的碱基集合及其纯杂合，便于跨 VCF 精准比对
            allele_seqs = []
            for a in alleles:
                if a == 0:
                    allele_seqs.append(ref)
                elif 1 <= a <= len(alts):
                    allele_seqs.append(alts[a - 1])
            wt_map[(chrom, pos, ref)] = {
                "alleles": alleles,
                "allele_seqs": sorted(allele_seqs),
                "alts": alts,
                "gt_raw": _gt_display(alleles, call["gt_raw"]),
                "dp": dp,
                "ad": call["ad"],
            }

    return wt_map, wt_name, total_wt


def _write_csv_bom(path: str, headers: list[str], rows: list[dict[str, Any]]) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=headers, extrasaction="ignore")
        writer.writeheader()
        for r in rows:
            writer.writerow(r)


def _write_tsv(path: str, headers: list[str], rows: list[dict[str, Any]]) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=headers, delimiter="\t", extrasaction="ignore")
        writer.writeheader()
        for r in rows:
            writer.writerow(r)


def _generate_compare_plots(
    out_dir: str,
    chrom_rows: list[dict[str, Any]],
    variants: list[dict[str, Any]],
    spectrum: dict[str, int],
    effect_counts: Counter,
    ti_tv: Optional[float],
    ems_pct: float,
    out_format: str = "png",
    dpi: int = 300,
) -> list[str]:
    """生成两张 Apple / 出版级静态统计图：分染色体突变分布图 + 功能分类与碱基替换谱双联图。"""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np

    rc_style = {
        "font.family": "sans-serif",
        "font.sans-serif": ["PingFang SC", "Hiragino Sans GB", "STHeiti", "Arial Unicode MS", "Segoe UI", "Microsoft YaHei", "DejaVu Sans", "Arial"],
        "axes.edgecolor": "#111827",
        "axes.linewidth": 1.0,
        "axes.grid": True,
        "grid.color": "#E2E8F0",
        "grid.linestyle": "--",
        "grid.linewidth": 0.65,
        "axes.axisbelow": True,
        "xtick.color": "#111827",
        "ytick.color": "#111827",
        "text.color": "#0F172A",
        "pdf.fonttype": 42,
        "svg.fonttype": "none",
    }

    plots_dir = os.path.join(out_dir, "plots")
    os.makedirs(plots_dir, exist_ok=True)
    saved: list[str] = []

    with plt.rc_context(rc_style):
        # ---- 图 1：按染色体差异突变堆叠分布 + 受累编码基因数 ----
        top_chroms = chrom_rows[:24]
        if top_chroms:
            fig, (ax1, ax2) = plt.subplots(
                2, 1, figsize=(max(8.8, min(14.5, 0.72 * len(top_chroms) + 3.0)), 7.2),
                gridspec_kw={"height_ratios": [1.25, 1.0]},
            )
            fig.patch.set_facecolor("#FFFFFF")
            labels = [r["chrom"] for r in top_chroms]
            x = np.arange(len(labels))
            hi = np.array([r["n_high"] for r in top_chroms], dtype=float)
            md = np.array([r["n_moderate"] for r in top_chroms], dtype=float)
            lo = np.array([r["n_low"] for r in top_chroms], dtype=float)
            mf = np.array([r["n_modifier"] for r in top_chroms], dtype=float)
            totals = hi + md + lo + mf

            w = 0.58
            ax1.bar(x, hi, width=w, label="HIGH (Loss-of-Function)", color="#D55E00", edgecolor="none")
            ax1.bar(x, md, width=w, bottom=hi, label="MODERATE (Missense/Inframe)", color="#E69F00", edgecolor="none")
            ax1.bar(x, lo, width=w, bottom=hi + md, label="LOW (Synonymous/Splice)", color="#0072B2", edgecolor="none")
            ax1.bar(x, mf, width=w, bottom=hi + md + lo, label="MODIFIER (Non-coding)", color="#94A3B8", edgecolor="none")
            for xi, tot in zip(x, totals):
                if tot > 0:
                    ax1.text(xi, tot + max(totals) * 0.02, f"{int(tot):,}", ha="center", va="bottom", fontsize=8.5, color="#334155")
            ax1.set_title("Per-Chromosome Differential Variants by Functional Impact", fontsize=12.5, fontweight="bold", pad=10, loc="left")
            ax1.set_ylabel("Differential Variants", fontsize=10.5)
            ax1.set_xticks(x)
            ax1.set_xticklabels(labels, rotation=28 if len(labels) > 10 else 0, ha="right" if len(labels) > 10 else "center", fontsize=9.5)
            ax1.set_ylim(0, max(1.0, float(np.max(totals)) * 1.18))
            ax1.spines["top"].set_visible(False)
            ax1.spines["right"].set_visible(False)
            ax1.legend(frameon=True, facecolor="#FFFFFF", edgecolor="#E2E8F0", ncol=4, fontsize=8.5, loc="upper right")

            # 下图：每条染色体受累基因总数 vs 含破坏性/错义突变（HIGH+MODERATE）基因数
            g_all = np.array([r["n_mutated_genes"] for r in top_chroms], dtype=float)
            g_cod = np.array([r["n_coding_genes"] for r in top_chroms], dtype=float)
            bw = 0.34
            ax2.bar(x - bw / 2, g_all, width=bw, label="All Mutated Genes", color="#0072B2", alpha=0.88)
            ax2.bar(x + bw / 2, g_cod, width=bw, label="HIGH / MODERATE Coding Genes", color="#D55E00", alpha=0.92)
            for xi, gv, cv in zip(x, g_all, g_cod):
                if cv > 0:
                    ax2.text(xi + bw / 2, cv + max(1.0, float(np.max(g_all))) * 0.02, f"{int(cv)}", ha="center", va="bottom", fontsize=8, color="#B45309", fontweight="bold")
            ax2.set_title("Mutated Genes per Chromosome (Total vs HIGH/MODERATE Coding)", fontsize=12.5, fontweight="bold", pad=10, loc="left")
            ax2.set_ylabel("Mutated Genes", fontsize=10.5)
            ax2.set_xticks(x)
            ax2.set_xticklabels(labels, rotation=28 if len(labels) > 10 else 0, ha="right" if len(labels) > 10 else "center", fontsize=9.5)
            ax2.set_ylim(0, max(1.0, float(np.max(g_all)) * 1.22))
            ax2.spines["top"].set_visible(False)
            ax2.spines["right"].set_visible(False)
            ax2.legend(frameon=True, facecolor="#FFFFFF", edgecolor="#E2E8F0", ncol=2, fontsize=8.5, loc="upper right")

            fig.tight_layout(pad=1.8)
            p1 = os.path.join(plots_dir, f"compare_chrom_distribution.{out_format}")
            fig.savefig(p1, dpi=dpi, bbox_inches="tight", pad_inches=0.2, facecolor="#FFFFFF")
            plt.close(fig)
            saved.append(p1)

        # ---- 图 2：变异功能类型 Top 10 + 碱基替换谱（Ti/Tv 与 EMS 特征高亮） ----
        fig, (ax_eff, ax_sub) = plt.subplots(1, 2, figsize=(12.2, 4.9))
        fig.patch.set_facecolor("#FFFFFF")

        top_effs = effect_counts.most_common(10)
        if top_effs:
            eff_labels = [k for k, _ in reversed(top_effs)]
            eff_vals = [v for _, v in reversed(top_effs)]
            eff_colors = []
            for eff_name in eff_labels:
                if eff_name in ("stop_gained", "stop_lost", "start_lost", "frameshift_variant", "splice_donor_variant", "splice_acceptor_variant"):
                    eff_colors.append("#D55E00")
                elif eff_name in ("missense_variant", "inframe_insertion", "inframe_deletion", "disruptive_inframe_insertion", "disruptive_inframe_deletion"):
                    eff_colors.append("#E69F00")
                elif eff_name in ("synonymous_variant", "splice_region_variant"):
                    eff_colors.append("#0072B2")
                else:
                    eff_colors.append("#64748B")
            y_pos = np.arange(len(eff_labels))
            ax_eff.barh(y_pos, eff_vals, height=0.62, color=eff_colors, alpha=0.92)
            for yi, val in zip(y_pos, eff_vals):
                ax_eff.text(val + max(eff_vals) * 0.02, yi, f"{val:,}", va="center", ha="left", fontsize=8.5, color="#334155")
            ax_eff.set_yticks(y_pos)
            ax_eff.set_yticklabels(eff_labels, fontsize=9)
            ax_eff.set_xlim(0, max(1.0, max(eff_vals) * 1.18))
            ax_eff.set_xlabel("Variant Count", fontsize=10)
        else:
            ax_eff.text(0.5, 0.5, "No annotated effects", ha="center", va="center", color="#64748B")
        ax_eff.set_title("Top Functional Consequences", fontsize=12, fontweight="bold", pad=10, loc="left")
        ax_eff.spines["top"].set_visible(False)
        ax_eff.spines["right"].set_visible(False)

        sub_vals = [spectrum.get(k, 0) for k in _SUB_ORDER]
        sub_colors = ["#009E73", "#0072B2", "#94A3B8", "#94A3B8", "#94A3B8", "#94A3B8"]
        sx = np.arange(len(_SUB_ORDER))
        ax_sub.bar(sx, sub_vals, width=0.58, color=sub_colors, alpha=0.92)
        max_sub = max(sub_vals) if sub_vals else 1
        for xi, val in zip(sx, sub_vals):
            if val > 0:
                ax_sub.text(xi, val + max(1.0, max_sub) * 0.02, f"{val:,}", ha="center", va="bottom", fontsize=8.5, color="#334155")
        ax_sub.set_xticks(sx)
        ax_sub.set_xticklabels(_SUB_ORDER, rotation=20, ha="right", fontsize=9)
        ax_sub.set_ylabel("SNP Count", fontsize=10)
        ax_sub.set_ylim(0, max(1.0, max_sub * 1.24))
        ti_str = f"{ti_tv:.2f}" if ti_tv is not None else "N/A"
        ax_sub.set_title(f"SNP Substitution Spectrum  (Ti/Tv = {ti_str} · G>A/C>T = {ems_pct:.1f}%)", fontsize=11.2, fontweight="bold", pad=10, loc="left")
        ax_sub.spines["top"].set_visible(False)
        ax_sub.spines["right"].set_visible(False)

        fig.tight_layout(pad=1.8)
        p2 = os.path.join(plots_dir, f"compare_spectrum_and_impact.{out_format}")
        fig.savefig(p2, dpi=dpi, bbox_inches="tight", pad_inches=0.2, facecolor="#FFFFFF")
        plt.close(fig)
        saved.append(p2)

    return saved


_IUPAC_MAP = {
    "A": "A", "C": "C", "G": "G", "T": "T", "U": "T",
    "R": "[AG]", "Y": "[CT]", "S": "[GC]", "W": "[AT]",
    "K": "[GT]", "M": "[AC]", "B": "[CGT]", "D": "[AGT]",
    "H": "[ACT]", "V": "[ACG]", "N": "[ACGT]",
}
_REVCOMP_IUPAC = str.maketrans("ACGTURYSWKMBDHVNacgturyswkmbdhvn", "TGCAAYRSWMKVHDBNTGCAAYRSWMKVHDBN")


def _revcomp_iupac(seq: str) -> str:
    return (seq or "").translate(_REVCOMP_IUPAC)[::-1]


def _iupac_to_regex(seq: str) -> str:
    return "".join(_IUPAC_MAP.get(ch, re.escape(ch)) for ch in (seq or "").upper())


def _parse_target_locus(raw_locus: str) -> Optional[tuple[str, int, int]]:
    txt = str(raw_locus or "").strip()
    if not txt:
        return None
    m = re.match(r"^([^:\s]+)\s*:\s*([\d,]+)(?:\s*[-–..]+\s*([\d,]+))?$", txt)
    if not m:
        return None
    chrom = m.group(1).strip()
    s = int(m.group(2).replace(",", ""))
    e = int(m.group(3).replace(",", "")) if m.group(3) else s
    if e < s:
        s, e = e, s
    return chrom, max(1, s), max(1, e)


def _resolve_chrom_alias(chrom: str, available: set[str]) -> str:
    if chrom in available:
        return chrom
    norm = re.sub(r"^(chr|chrom|c)", "", chrom, flags=re.IGNORECASE).lstrip("0") or "0"
    for cand in available:
        cnorm = re.sub(r"^(chr|chrom|c)", "", cand, flags=re.IGNORECASE).lstrip("0") or "0"
        if cnorm.lower() == norm.lower():
            return cand
    return chrom


def _locate_editing_targets(
    editing_targets: list[dict[str, Any]],
    ref_path: Optional[str] = None,
    avail_chroms: Optional[set[str]] = None,
) -> tuple[list[dict[str, Any]], dict[int, list[dict[str, Any]]], bool]:
    """清洗编辑靶点输入并在参考基因组 FASTA 上定位 sgRNA + PAM 或坐标区间。"""
    cleaned_inputs: list[dict[str, Any]] = []
    for idx, raw in enumerate(editing_targets or [], start=1):
        if not isinstance(raw, dict):
            continue
        name = str(raw.get("name") or "").strip() or f"Target_{idx}"
        sgrna = re.sub(r"[^ACGTURYSWKMBDHVN]", "", str(raw.get("sgrna") or "").upper().replace("U", "T"))
        pam = re.sub(r"[^ACGTURYSWKMBDHVN]", "", str(raw.get("pam") or "").upper().replace("U", "T"))
        pam_side = "5prime" if str(raw.get("pam_side") or "3prime").strip().lower() == "5prime" else "3prime"
        locus = str(raw.get("locus") or "").strip()
        try:
            win_bp = max(0, min(500, int(raw.get("window_bp") if raw.get("window_bp") is not None else 20)))
        except (TypeError, ValueError):
            win_bp = 20
        if len(sgrna) < 10 and not locus:
            continue
        cleaned_inputs.append({
            "idx": idx,
            "name": name,
            "sgrna": sgrna,
            "pam": pam,
            "pam_side": pam_side,
            "locus": locus,
            "window_bp": win_bp,
        })

    if not cleaned_inputs:
        return [], {}, bool(ref_path and os.path.isfile(ref_path))

    chrom_set = avail_chroms or set()
    need_seq_search: list[tuple[int, re.Pattern[str], re.Pattern[str], dict[str, Any]]] = []
    hits_by_idx: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for item in cleaned_inputs:
        parsed_locus = _parse_target_locus(item["locus"])
        if parsed_locus:
            l_ch, l_s, l_e = parsed_locus
            if chrom_set:
                l_ch = _resolve_chrom_alias(l_ch, chrom_set)
            hits_by_idx[item["idx"]].append({
                "chrom": l_ch,
                "start": l_s,
                "end": l_e,
                "strand": "+",
                "cut_pos": (l_s + l_e) // 2,
                "matched_seq": "",
            })
        elif len(item["sgrna"]) >= 10:
            full_fwd = (item["pam"] + item["sgrna"]) if item["pam_side"] == "5prime" else (item["sgrna"] + item["pam"])
            full_rev = _revcomp_iupac(full_fwd)
            pat_f = re.compile(_iupac_to_regex(full_fwd))
            pat_r = re.compile(_iupac_to_regex(full_rev))
            need_seq_search.append((item["idx"], pat_f, pat_r, item))

    has_ref = bool(ref_path and os.path.isfile(ref_path))
    if need_seq_search and has_ref:
        def _scan_chrom(chrom_name: str, chunks: list[str]) -> None:
            if not chrom_name or not chunks:
                return
            seq = "".join(chunks).upper()
            for tidx, pat_f, pat_r, meta in need_seq_search:
                if len(hits_by_idx[tidx]) >= 10:
                    continue
                sg_len = len(meta["sgrna"])
                pam_len = len(meta["pam"])
                for m in pat_f.finditer(seq):
                    s1 = m.start() + 1
                    e1 = m.end()
                    cut = (s1 + pam_len + min(sg_len, 18)) if meta["pam_side"] == "5prime" else (s1 + max(0, sg_len - 3))
                    hits_by_idx[tidx].append({
                        "chrom": chrom_name,
                        "start": s1,
                        "end": e1,
                        "strand": "+",
                        "cut_pos": cut,
                        "matched_seq": m.group(0),
                    })
                    if len(hits_by_idx[tidx]) >= 10:
                        break
                if len(hits_by_idx[tidx]) < 10:
                    for m in pat_r.finditer(seq):
                        s1 = m.start() + 1
                        e1 = m.end()
                        cut = (e1 - pam_len - min(sg_len, 18)) if meta["pam_side"] == "5prime" else (s1 + pam_len + 3)
                        hits_by_idx[tidx].append({
                            "chrom": chrom_name,
                            "start": s1,
                            "end": e1,
                            "strand": "-",
                            "cut_pos": max(s1, min(e1, cut)),
                            "matched_seq": m.group(0),
                        })
                        if len(hits_by_idx[tidx]) >= 10:
                            break

        cur_c = ""
        seq_buf: list[str] = []
        with open_text_auto(ref_path, "rt") as rfh:
            for raw_ln in rfh:
                ln = raw_ln.strip()
                if not ln:
                    continue
                if ln.startswith(">"):
                    _scan_chrom(cur_c, seq_buf)
                    cur_c = ln[1:].strip().split()[0] if ln[1:].strip() else ""
                    seq_buf = []
                else:
                    seq_buf.append(ln)
        _scan_chrom(cur_c, seq_buf)

    return cleaned_inputs, hits_by_idx, has_ref


def _query_target_bam_depths(
    bam_path: Optional[str],
    cleaned_inputs: list[dict[str, Any]],
    hits_by_idx: dict[int, list[dict[str, Any]]],
    *,
    wsl_distro: Optional[str] = None,
    conda_env: str = "mutmap",
) -> dict[int, float]:
    """若提供材料 BAM，用 samtools depth -a 精确查询每个靶点区间的平均覆盖深度（区分 UNEDITED 与 NO_COVERAGE）。"""
    if not bam_path or not os.path.isfile(bam_path):
        return {}
    abs_bam = os.path.abspath(bam_path)
    has_idx = any(
        os.path.isfile(cand)
        for cand in (abs_bam + ".bai", abs_bam + ".csi", os.path.splitext(abs_bam)[0] + ".bai")
    )
    if not has_idx:
        return {}

    import shutil
    import subprocess
    import shlex

    regions: list[tuple[int, str, int, int]] = []
    for item in cleaned_inputs:
        tidx = item["idx"]
        hits = hits_by_idx.get(tidx) or []
        if not hits:
            continue
        h = hits[0]
        s1 = max(1, int(h["start"]))
        e1 = max(s1, int(h["end"]))
        regions.append((tidx, str(h["chrom"]), s1, e1))
    if not regions:
        return {}

    depths: dict[int, float] = {}
    for tidx, ch, s1, e1 in regions:
        reg_str = f"{ch}:{s1}-{e1}"
        out_lines: list[str] = []
        try:
            if sys.platform != "win32":
                from app.upstream_pipeline import _build_posix_tool_search_path

                sam_bin = shutil.which("samtools", path=_build_posix_tool_search_path(conda_env))
                if not sam_bin:
                    return {}
                proc = subprocess.run(
                    [sam_bin, "depth", "-a", "-r", reg_str, abs_bam],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    timeout=60,
                )
                if proc.returncode == 0:
                    out_lines = proc.stdout.decode("utf-8", errors="replace").splitlines()
            else:
                from app.upstream_pipeline import detect_upstream_env, win_to_wsl_path
                from app.wsl_transport import bash_command, bash_input

                distro = (wsl_distro or "").strip() or str(detect_upstream_env(conda_env=conda_env).get("default_distro") or "").strip()
                wsl_bam = win_to_wsl_path(abs_bam)
                cmd = (
                    "set -uo pipefail\n"
                    "export LC_ALL=C\n"
                    'export PATH="/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin:$PATH"\n'
                    f'for b in "$HOME/.seqfree/biotools/bin" "$HOME/.phenobsa/biotools/bin" "$HOME/miniforge3/envs/{conda_env}/bin" "$HOME/miniconda3/envs/{conda_env}/bin" "$HOME/mambaforge/envs/{conda_env}/bin" "$HOME/anaconda3/envs/{conda_env}/bin" "/root/miniforge3/envs/{conda_env}/bin" "/opt/conda/envs/{conda_env}/bin" "$HOME/miniforge3/bin" "$HOME/miniconda3/bin"; do\n'
                    '  if [ -d "$b" ]; then export PATH="$b:$PATH"; fi\n'
                    "done\n"
                    f"samtools depth -a -r {shlex.quote(reg_str)} {shlex.quote(wsl_bam)}\n"
                )
                proc = subprocess.run(
                    bash_command(distro),
                    input=bash_input(cmd),
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    timeout=60,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                if proc.returncode == 0:
                    out_lines = proc.stdout.decode("utf-8", errors="replace").splitlines()
        except Exception:
            continue
        dp_vals = []
        for ln in out_lines:
            parts = ln.split("\t")
            if len(parts) >= 3:
                try:
                    dp_vals.append(int(parts[2]))
                except ValueError:
                    pass
        span_len = max(1, e1 - s1 + 1)
        depths[tidx] = round(sum(dp_vals) / float(span_len), 2) if dp_vals else 0.0
    return depths


def verify_gene_editing_targets(
    editing_targets: list[dict[str, Any]],
    clean_variants: list[dict[str, Any]],
    ref_path: Optional[str] = None,
    prelocated: Optional[tuple[list[dict[str, Any]], dict[int, list[dict[str, Any]]], bool]] = None,
    target_depths: Optional[dict[int, float]] = None,
    min_depth: int = 5,
) -> dict[str, Any]:
    """针对 CRISPR/Cas9/Cas12a 等多基因编辑位点（sgRNA + PAM 或坐标），批量核对差异变异并判定编辑成功状态。"""
    # 按染色体建立变异索引
    vars_by_chrom: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for v in clean_variants or []:
        ch = str(v.get("chrom") or "").strip()
        if ch:
            vars_by_chrom[ch].append(v)
    avail_chroms = set(vars_by_chrom.keys())

    if prelocated is not None:
        cleaned_inputs, hits_by_idx, has_ref = prelocated
    else:
        cleaned_inputs, hits_by_idx, has_ref = _locate_editing_targets(
            editing_targets,
            ref_path=ref_path,
            avail_chroms=avail_chroms,
        )

    if not cleaned_inputs:
        return {
            "enabled": False,
            "n_targets": 0,
            "n_edited": 0,
            "n_edited_hom": 0,
            "n_edited_het": 0,
            "n_unedited": 0,
            "n_flanking_only": 0,
            "n_no_coverage": 0,
            "n_low_coverage": 0,
            "n_not_found": 0,
            "n_rescued_variants": 0,
            "targets": [],
        }

    status_labels = {
        "EDITED_HOM": "纯合/双等位编辑成功",
        "EDITED_HET": "杂合/候选编辑信号",
        "UNEDITED": "未检出编辑变异",
        "FLANKING_SNP_ONLY": "仅旁侧窗口SNP（非核心切点编辑）",
        "NO_COVERAGE": "靶区零覆盖（无法判读）",
        "LOW_COVERAGE": "靶区覆盖深度不足（无法排除编辑）",
        "TARGET_NOT_FOUND": "参考基因组未找到靶点",
        "NO_REF_FASTA": "缺少参考基因组 FASTA（无法定位靶点）",
    }

    target_results: list[dict[str, Any]] = []
    n_hom = 0
    n_het = 0
    n_uned = 0
    n_flank = 0
    n_nocov = 0
    n_lowcov = 0
    n_nf = 0

    for item in cleaned_inputs:
        tidx = item["idx"]
        hits = hits_by_idx.get(tidx) or []
        win_bp = item["window_bp"]
        if not hits:
            st = "NO_REF_FASTA" if (not item["locus"] and not has_ref) else "TARGET_NOT_FOUND"
            n_nf += 1
            target_results.append({
                "name": item["name"],
                "sgrna": item["sgrna"],
                "pam": item["pam"],
                "pam_side": item["pam_side"],
                "locus_input": item["locus"],
                "window_bp": win_bp,
                "status": st,
                "status_label": status_labels[st],
                "chrom": "-",
                "start": 0,
                "end": 0,
                "strand": "-",
                "cut_pos": 0,
                "n_genome_hits": 0,
                "n_variants": 0,
                "n_flanking_variants": 0,
                "has_lof_or_frameshift": False,
                "coverage_verified": False,
                "target_mean_depth": None,
                "unphased_multi_hit": False,
                "phasing_note": "",
                "variants_summary": "-",
                "variants": [],
            })
            continue

        core_vars: list[dict[str, Any]] = []
        flanking_snps: list[dict[str, Any]] = []
        seen_var_keys: set[tuple[str, int, str, str]] = set()
        primary_hit = hits[0]
        for h in hits:
            h_ch = _resolve_chrom_alias(h["chrom"], avail_chroms)
            core_s = int(h["start"])
            core_e = int(h["end"])
            cut_p = int(h.get("cut_pos") or ((core_s + core_e) // 2))
            ws = max(1, core_s - win_bp)
            we = core_e + win_bp
            for v in vars_by_chrom.get(h_ch, []):
                v_start = int(v.get("pos") or 0)
                v_ref = str(v.get("ref") or "")
                v_alt = str(v.get("alt") or "")
                v_end = v_start + max(1, len(v_ref)) - 1
                if not (v_end < ws or v_start > we):
                    vkey = (h_ch, v_start, v_ref, v_alt)
                    if vkey not in seen_var_keys:
                        seen_var_keys.add(vkey)
                        is_indel = (len(v_ref) != len(v_alt)) or (str(v.get("var_type") or "").upper() == "INDEL")
                        in_core = not (v_end < core_s or v_start > core_e)
                        near_cut = abs(v_start - cut_p) <= 5 or abs(v_end - cut_p) <= 5
                        if is_indel or in_core or near_cut:
                            core_vars.append(v)
                        else:
                            flanking_snps.append(v)
                        primary_hit = h

        def _var_af(v: dict[str, Any]) -> float:
            raw_af = v.get("mat_af") if v.get("mat_af") is not None else v.get("target_af")
            try:
                return float(raw_af or 0.0)
            except (TypeError, ValueError):
                return 0.0

        def _var_zyg(v: dict[str, Any]) -> str:
            return str(v.get("mat_zyg") or v.get("zygosity") or "")

        core_vars.sort(key=lambda v: (IMPACT_ORDER.get(str(v.get("impact") or ""), 4), -_var_af(v)))
        flanking_snps.sort(key=lambda v: (IMPACT_ORDER.get(str(v.get("impact") or ""), 4), -_var_af(v)))
        matched_vars = core_vars if core_vars else flanking_snps

        tdp = None
        if isinstance(target_depths, dict):
            if tidx in target_depths:
                tdp = target_depths[tidx]
            elif item["name"] in target_depths:
                tdp = target_depths[item["name"]]
        cov_verified = tdp is not None
        unphased_multi_hit = False
        phasing_note = ""

        if not core_vars:
            if flanking_snps:
                st = "FLANKING_SNP_ONLY"
                n_flank += 1
            elif tdp is not None and tdp <= 0.0:
                st = "NO_COVERAGE"
                n_nocov += 1
            elif tdp is not None and min_depth > 0 and tdp < float(min_depth):
                st = "LOW_COVERAGE"
                n_lowcov += 1
            else:
                st = "UNEDITED"
                n_uned += 1
                if not cov_verified:
                    phasing_note = "VCF-only review without BAM; unedited cannot be distinguished from zero coverage."
        else:
            max_af = max(_var_af(v) for v in core_vars)
            has_hom = any(_var_zyg(v) == "hom" for v in core_vars)
            has_biallelic = any(
                v.get("diff_type") == "biallelic_het" or _is_biallelic_gt(v.get("mat_gt"))
                for v in core_vars
            )
            distinct_positions = {int(v.get("pos") or 0) for v in core_vars}
            if has_hom or has_biallelic or max_af >= 0.85:
                st = "EDITED_HOM"
                n_hom += 1
            else:
                st = "EDITED_HET"
                n_het += 1
                if len(distinct_positions) >= 2 and sum(_var_af(v) for v in core_vars) >= 0.85:
                    unphased_multi_hit = True
                    phasing_note = (
                        "Multiple unphased heterozygous variants in window; cis/trans phasing "
                        "or mosaicism cannot be resolved from short-read VCF alone."
                    )

        has_lof = any(
            str(v.get("impact") or "") == "HIGH"
            or "frameshift" in str(v.get("effect") or "").lower()
            or "stop_gained" in str(v.get("effect") or "").lower()
            for v in core_vars
        )

        def _fmt_var(v: dict[str, Any]) -> str:
            extras: list[str] = []
            gt = str(v.get("mat_gt") or "").strip()
            if gt:
                extras.append(f"GT={gt}")
            else:
                extras.append(_var_zyg(v) or "?")
            extras.append(f"AF={round(_var_af(v), 2)}")
            if v.get("mat_dp") not in (None, ""):
                extras.append(f"DP={v.get('mat_dp')}")
            eff_s = str(v.get("effect") or "-")
            if eff_s and eff_s != "-":
                extras.append(eff_s)
            if v.get("target_rescue"):
                extras.append("低频/杂合救回")
            return f"{v.get('chrom')}:{v.get('pos')} {v.get('ref')}>{v.get('alt')} ({', '.join(extras)})"

        var_sum = "; ".join(_fmt_var(v) for v in matched_vars[:5]) or "-"

        target_results.append({
            "name": item["name"],
            "sgrna": item["sgrna"],
            "pam": item["pam"],
            "pam_side": item["pam_side"],
            "locus_input": item["locus"],
            "window_bp": win_bp,
            "status": st,
            "status_label": status_labels[st],
            "chrom": primary_hit["chrom"],
            "start": primary_hit["start"],
            "end": primary_hit["end"],
            "strand": primary_hit["strand"],
            "cut_pos": primary_hit["cut_pos"],
            "n_genome_hits": len(hits),
            "n_variants": len(core_vars),
            "n_flanking_variants": len(flanking_snps),
            "has_lof_or_frameshift": has_lof,
            "coverage_verified": cov_verified,
            "target_mean_depth": tdp,
            "unphased_multi_hit": unphased_multi_hit,
            "phasing_note": phasing_note,
            "variants_summary": var_sum,
            "variants": matched_vars[:10],
        })

    return {
        "enabled": True,
        "n_targets": len(target_results),
        "n_edited": n_hom + n_het,
        "n_edited_hom": n_hom,
        "n_edited_het": n_het,
        "n_unedited": n_uned,
        "n_flanking_only": n_flank,
        "n_no_coverage": n_nocov,
        "n_low_coverage": n_lowcov,
        "n_not_found": n_nf,
        "n_rescued_variants": 0,
        "targets": target_results,
    }


def run_compare_pipeline(
    cfg: dict[str, Any],
    out_dir: str,
    stage_cb: Optional[Callable[[str, str], None]] = None,
) -> dict[str, Any]:
    """执行完整「材料 / 品种 vs 野生型」比较突变分析与受累基因汇总流水线。"""
    def _emit(stage: str, msg: str) -> None:
        if stage_cb:
            stage_cb(stage, msg)
        else:
            print(f"[{stage}] {msg}", flush=True)

    os.makedirs(out_dir, exist_ok=True)
    tables_dir = os.path.join(out_dir, "tables")
    compare_dir = os.path.join(out_dir, "compare")
    os.makedirs(tables_dir, exist_ok=True)
    os.makedirs(compare_dir, exist_ok=True)

    input_mode = str(cfg.get("compare_input_mode") or "joint_vcf")
    vcf_path = str(cfg.get("vcf_path") or "").strip()
    wt_vcf_path = str(cfg.get("wt_vcf_path") or "").strip()
    sample1_idx = int(cfg.get("sample1_index", 0))
    sample2_idx = int(cfg.get("sample2_index", 1))
    min_depth = max(0, int(cfg.get("compare_min_depth", 5)))
    min_qual = max(0.0, float(cfg.get("compare_min_qual", 20.0)))
    min_alt_af = max(0.0, min(1.0, float(cfg.get("compare_min_alt_af", 0.2))))
    wt_max_alt_af = max(0.0, min(1.0, float(cfg.get("compare_wt_max_alt_af", 0.1))))
    zygosity_filter = str(cfg.get("compare_zygosity") or "all")  # all / hom_only / het_only
    diff_scope = str(cfg.get("compare_diff_scope") or "target_mutations")  # target_mutations / all_diff
    include_indel = bool(cfg.get("include_indel", True))
    ems_only = bool(cfg.get("compare_ems_only", False))
    gff_path = (cfg.get("gff_path") or "").strip() or None
    ref_path = (cfg.get("ref_path") or "").strip() or None
    out_format = str(cfg.get("out_format") or "png")
    dpi = int(cfg.get("dpi") or 300)

    if input_mode == "two_genomes":
        min_depth = 0
        min_alt_af = 0.0
        wt_max_alt_af = 1.0

    if not vcf_path or not os.path.isfile(vcf_path):
        raise FileNotFoundError(f"找不到输入 VCF 文件：{vcf_path}")
    if input_mode == "two_vcf" and (not wt_vcf_path or not os.path.isfile(wt_vcf_path)):
        raise FileNotFoundError(f"找不到野生型对照 VCF 文件：{wt_vcf_path}")
    if gff_path and not os.path.isfile(gff_path):
        raise FileNotFoundError(f"找不到 GFF3/GTF 文件：{gff_path}")
    if gff_path and (not ref_path or not os.path.isfile(ref_path)):
        raise ValueError("启用 GFF3/GTF 基因注释时，必须同时指定参考基因组 FASTA 文件。")

    if ref_path:
        from app.reference_qc import validate_reference
        _emit("prepare", "Checking VCF/FASTA/GFF reference compatibility / 核对参考基因组...")
        ref_qc = validate_reference([vcf_path, wt_vcf_path if input_mode == "two_vcf" else None], ref_path, gff_path)
        with open(os.path.join(out_dir, "reference_qc.json"), "w", encoding="utf-8") as fh:
            json.dump(ref_qc, fh, ensure_ascii=False, indent=2)
    # ---- 阶段 1：加载野生型对照索引（仅 two_vcf 模式）与解析输入 ----
    _emit("prepare", f"正在初始化比较分析（模式：{input_mode}，最小深度 {min_depth}×，最小 QUAL {min_qual}）...")
    wt_index: dict[tuple[str, int, str], dict[str, Any]] = {}
    wt_sample_name = cfg.get("sample1_name") or "Wild-Type"
    target_sample_name = cfg.get("sample2_name") or "Target Material"
    wt_vcf_records = 0

    if input_mode == "two_vcf":
        _emit("prepare", f"正在读取野生型对照 VCF：{os.path.basename(wt_vcf_path)}...")
        wt_index, detected_wt, wt_vcf_records = _load_wt_vcf_index(wt_vcf_path, sample1_idx, min_depth, min_qual)
        if not cfg.get("sample1_name"):
            wt_sample_name = detected_wt
        print(f"[野生型 VCF] 读取 {wt_vcf_records:,} 条记录，建立 {len(wt_index):,} 个变异索引位点。", flush=True)
    elif input_mode == "single_vcf_vs_ref":
        wt_sample_name = "参考基因组 (REF)"

    # ---- 阶段 2：流式扫描待测 VCF，精确筛选材料 vs 野生型差异位点 ----
    _emit("compare", f"正在比对基因型并检出差异突变位点：{os.path.basename(vcf_path)}...")
    funnel = {
        "total_vcf_records": 0,
        "discard_low_qual": 0,
        "discard_missing_gt": 0,
        "discard_low_depth": 0,
        "discard_same_genotype": 0,
        "discard_wt_only_scope": 0,
        "discard_zygosity": 0,
        "discard_indel": 0,
        "discard_low_af": 0,
        "discard_non_ems": 0,
        "kept_variants": 0,
        "kept_snps": 0,
        "kept_indels": 0,
    }

    raw_diffs: list[dict[str, Any]] = []
    target_rescue_diffs: list[dict[str, Any]] = []
    raw_editing_targets = cfg.get("editing_targets") or []
    prelocated_targets: Optional[tuple[list[dict[str, Any]], dict[int, list[dict[str, Any]]], bool]] = None
    target_win_by_chrom: dict[str, list[tuple[int, int]]] = {}
    if raw_editing_targets:
        _emit("prepare", "正在预定位基因编辑靶点窗口以启用杂合/低频嵌合独立验证通道...")
        prelocated_targets = _locate_editing_targets(raw_editing_targets, ref_path=ref_path)
        target_win_by_chrom = _build_target_windows(prelocated_targets[0], prelocated_targets[1])
    rescue_min_qual = min(min_qual, 10.0) if min_qual > 0 else 0.0
    rescue_min_depth = min(min_depth, 2) if min_depth > 0 else 0
    rescue_min_alt_af = min(min_alt_af, 0.08)
    rescue_wt_max_af = max(wt_max_alt_af, 0.15)
    unknown_path = os.path.join(compare_dir, "unverified_wt_sites.tsv")
    funnel["unverified_wt_sites"] = 0
    funnel["discard_filter"] = 0
    funnel["discard_symbolic_alt"] = 0
    vcf_header_lines: list[str] = []
    vcf_chrom_header = ""
    vcf_chroms_seen: set[str] = set()
    has_existing_ann = False

    with open_text_auto(vcf_path, "rt") as fh, open(unknown_path, "w", encoding="utf-8", newline="") as unknown_fh:
        unknown_writer = csv.writer(unknown_fh, delimiter="\t")
        unknown_writer.writerow(["chrom", "pos", "ref", "alt", "target_gt", "target_dp", "reason"])
        for raw_line in fh:
            if not raw_line:
                continue
            if raw_line.startswith("##"):
                vcf_header_lines.append(raw_line)
                if raw_line.startswith("##INFO=<ID=ANN,"):
                    has_existing_ann = True
                continue
            if raw_line.startswith("#CHROM"):
                vcf_chrom_header = raw_line.rstrip("\r\n")
                cols = vcf_chrom_header.split("\t")
                samples = cols[9:]
                if input_mode in ("joint_vcf", "two_genomes"):
                    if len(samples) < 2:
                        raise ValueError("双样本对比模式要求输入 VCF 至少包含 2 列样本；若仅含单样本，请切换至「单样本对比参考基因组」模式。")
                    if sample1_idx >= len(samples) or sample2_idx >= len(samples):
                        raise ValueError(f"选择的样本列索引超出范围（VCF 共 {len(samples)} 列样本）。")
                    if not cfg.get("sample1_name"):
                        wt_sample_name = samples[sample1_idx]
                    if not cfg.get("sample2_name"):
                        target_sample_name = samples[sample2_idx]
                else:
                    if not samples:
                        raise ValueError("输入 VCF 不包含任何样本基因型列。")
                    idx_t = sample2_idx if sample2_idx < len(samples) else 0
                    sample2_idx = idx_t
                    if not cfg.get("sample2_name"):
                        target_sample_name = samples[idx_t]
                continue

            cols = raw_line.rstrip("\r\n").split("\t")
            if len(cols) < 10:
                continue
            funnel["total_vcf_records"] += 1

            chrom = cols[0]
            vcf_chroms_seen.add(chrom)
            pos = _safe_int(cols[1], 0)
            ref = cols[3].upper()
            alts = [a.upper() for a in cols[4].split(",") if a and a != "."]
            if not alts:
                funnel["discard_missing_gt"] += 1
                continue

            if cols[6] not in ("PASS", "."):
                funnel["discard_filter"] += 1
                continue
            in_target_win = _is_in_target_windows(chrom, pos, len(ref), target_win_by_chrom)
            qual = _safe_float(cols[5], None)
            qual_ok = (min_qual <= 0) or (qual is not None and qual >= min_qual)
            if not qual_ok:
                if not in_target_win or (qual is not None and qual < rescue_min_qual):
                    funnel["discard_low_qual"] += 1
                    continue

            info_str = cols[7]
            if "ANN=" in info_str:
                has_existing_ann = True
            fmt_fields = cols[8].split(":")

            # 解析 WT 与待测材料基因型
            depth_ok = True
            if input_mode in ("joint_vcf", "two_genomes"):
                wt_call = _parse_sample_call(fmt_fields, cols[9 + sample1_idx])
                mat_call = _parse_sample_call(fmt_fields, cols[9 + sample2_idx])
                if not wt_call["alleles"] or not mat_call["alleles"]:
                    funnel["discard_missing_gt"] += 1
                    continue
                if min_depth > 0:
                    if (wt_call["dp"] is None or wt_call["dp"] < min_depth) or (
                        mat_call["dp"] is None or mat_call["dp"] < min_depth
                    ):
                        depth_ok = False
                        if not in_target_win or (mat_call["dp"] is not None and mat_call["dp"] < rescue_min_depth):
                            funnel["discard_low_depth"] += 1
                            continue
                wt_alleles = wt_call["alleles"]
                mat_alleles = mat_call["alleles"]
            elif input_mode == "single_vcf_vs_ref":
                mat_call = _parse_sample_call(fmt_fields, cols[9 + sample2_idx])
                if not mat_call["alleles"]:
                    funnel["discard_missing_gt"] += 1
                    continue
                if min_depth > 0 and (mat_call["dp"] is None or mat_call["dp"] < min_depth):
                    depth_ok = False
                    if not in_target_win or (mat_call["dp"] is not None and mat_call["dp"] < rescue_min_depth):
                        funnel["discard_low_depth"] += 1
                        continue
                wt_call = {"gt_raw": "0/0", "alleles": [0, 0], "dp": None, "ad": None, "gq": None}
                wt_alleles = [0, 0]
                mat_alleles = mat_call["alleles"]
            else:
                # two_vcf 模式：将 WT 索引的碱基映射到当前记录的 REF/ALT 空间
                mat_call = _parse_sample_call(fmt_fields, cols[9 + sample2_idx])
                if not mat_call["alleles"]:
                    funnel["discard_missing_gt"] += 1
                    continue
                if min_depth > 0 and (mat_call["dp"] is None or mat_call["dp"] < min_depth):
                    depth_ok = False
                    if not in_target_win or (mat_call["dp"] is not None and mat_call["dp"] < rescue_min_depth):
                        funnel["discard_low_depth"] += 1
                        continue
                mat_alleles = mat_call["alleles"]
                wt_rec = wt_index.get((chrom, pos, ref))
                if wt_rec is None:
                    # No explicit usable WT call: cannot infer homozygous reference.
                    if any(0 < a <= len(alts) for a in mat_alleles):
                        funnel["unverified_wt_sites"] += 1
                        unknown_writer.writerow([chrom, pos, ref, ",".join(alts), mat_call["gt_raw"], mat_call["dp"], "WT_ABSENT_OR_QC_FAILED"])
                    continue
                else:
                    # 将 WT 的实际等位基因序列映射到当前 record 的 [ref, *alts] 索引中
                    allele_lookup = {ref: 0}
                    for i_a, a_seq in enumerate(alts, start=1):
                        allele_lookup[a_seq] = i_a
                    mapped_wt: list[int] = []
                    extra_alts = list(alts)
                    for seq in wt_rec["allele_seqs"]:
                        if seq in allele_lookup:
                            mapped_wt.append(allele_lookup[seq])
                        else:
                            extra_alts.append(seq)
                            allele_lookup[seq] = len(extra_alts)
                            mapped_wt.append(len(extra_alts))
                    alts = extra_alts
                    wt_alleles = mapped_wt or [0, 0]
                    wt_call = {
                        "gt_raw": wt_rec["gt_raw"],
                        "alleles": wt_alleles,
                        "dp": wt_rec["dp"],
                        "ad": wt_rec["ad"],
                        "gq": None,
                    }

            pair_list = _classify_pair_all(wt_alleles, mat_alleles, alts)
            if not pair_list:
                funnel["discard_same_genotype"] += 1
                continue

            for diff_type, alt_idx, chosen_alt, mat_zyg in pair_list:
                if chosen_alt == "*" or chosen_alt.startswith("<") or any(ch not in "ACGTN" for ch in chosen_alt):
                    funnel["discard_symbolic_alt"] += 1
                    continue

                is_snp = len(ref) == 1 and len(chosen_alt) == 1
                mat_af = _allele_af(mat_call, alt_idx)
                wt_af = _allele_af(wt_call, alt_idx)

                # 先按全基因组严格条件评估
                pass_global = qual_ok and depth_ok
                fail_reason = ""
                if not qual_ok:
                    fail_reason = "discard_low_qual"
                elif not depth_ok:
                    fail_reason = "discard_low_depth"
                elif diff_scope == "target_mutations" and diff_type in ("wt_only_hom", "wt_only_het"):
                    pass_global = False
                    fail_reason = "discard_wt_only_scope"
                elif zygosity_filter == "hom_only" and mat_zyg != "hom":
                    pass_global = False
                    fail_reason = "discard_zygosity"
                elif zygosity_filter == "het_only" and mat_zyg != "het":
                    pass_global = False
                    fail_reason = "discard_zygosity"
                elif not include_indel and not is_snp:
                    pass_global = False
                    fail_reason = "discard_indel"
                elif ems_only and (not is_snp or (ref, chosen_alt) not in _EMS_CHANGES):
                    pass_global = False
                    fail_reason = "discard_non_ems"
                elif diff_type in ("hom_novel", "het_novel", "biallelic_het", "het_to_hom", "alt_switch"):
                    if mat_af is not None and mat_af < min_alt_af:
                        pass_global = False
                        fail_reason = "discard_low_af"
                if pass_global and diff_type in ("hom_novel", "het_novel", "biallelic_het") and input_mode == "joint_vcf":
                    if wt_af is not None and wt_af > wt_max_alt_af:
                        pass_global = False
                        fail_reason = "discard_low_af"

                rec_obj = {
                    "chrom": chrom,
                    "pos": pos,
                    "ref": ref,
                    "alt": chosen_alt,
                    "var_type": "SNP" if is_snp else "INDEL",
                    "qual": round(qual, 1) if qual is not None else "",
                    "wt_gt": _gt_display(wt_alleles, wt_call["gt_raw"]),
                    "wt_dp": wt_call["dp"] if wt_call["dp"] is not None else "",
                    "wt_af": round(wt_af, 3) if wt_af is not None else "",
                    "mat_gt": _gt_display(mat_alleles, mat_call["gt_raw"]),
                    "mat_dp": mat_call["dp"] if mat_call["dp"] is not None else "",
                    "mat_af": round(mat_af, 3) if mat_af is not None else "",
                    "mat_zyg": mat_zyg,
                    "diff_type": diff_type,
                    "diff_label": DIFF_TYPE_LABELS.get(diff_type, diff_type),
                    "info_str": info_str,
                    "raw_cols": cols,
                }

                if pass_global:
                    funnel["kept_variants"] += 1
                    if is_snp:
                        funnel["kept_snps"] += 1
                    else:
                        funnel["kept_indels"] += 1
                    raw_diffs.append(rec_obj)
                    continue

                if fail_reason:
                    funnel[fail_reason] += 1

                # 靶点窗口独立抗噪救回通道：仅送入靶点验证，不污染全基因组差异表与图表
                # v3.2.0 严格化：要求至少 2 条 ALT 支持读段（禁止单读段例外）且拒绝 QUAL/DP/AD 全缺失记录放行
                if in_target_win and diff_type in ("hom_novel", "het_novel", "biallelic_het", "het_to_hom", "alt_switch"):
                    r_qual_ok = (rescue_min_qual <= 0) or (qual is not None and qual >= rescue_min_qual)
                    r_dp_ok = (rescue_min_depth <= 0) or (mat_call["dp"] is not None and mat_call["dp"] >= rescue_min_depth)
                    mat_ad = mat_call.get("ad")
                    if mat_ad and 0 <= alt_idx < len(mat_ad):
                        alt_ad = mat_ad[alt_idx]
                        r_ad_ok = alt_ad >= 2
                        r_af_ok = (mat_af is not None) and (mat_af >= rescue_min_alt_af)
                    else:
                        # 无 AD 字段时仍要求明确存在 DP 与 QUAL（禁止缺失字段穿透救回通道）
                        r_ad_ok = (mat_call["dp"] is not None) and (qual is not None) and (mat_call["dp"] >= max(2, rescue_min_depth))
                        r_af_ok = (mat_af is None) or (mat_af >= rescue_min_alt_af)
                    r_wt_ok = True
                    if input_mode == "joint_vcf" and diff_type in ("hom_novel", "het_novel", "biallelic_het"):
                        r_wt_ok = (wt_af is None) or (wt_af <= rescue_wt_max_af)
                    if r_qual_ok and r_dp_ok and r_af_ok and r_ad_ok and r_wt_ok:
                        rec_obj["target_rescue"] = True
                        target_rescue_diffs.append(rec_obj)

    print(
        f"[差异检出] 扫描 {funnel['total_vcf_records']:,} 条 VCF 记录 → 保留 {funnel['kept_variants']:,} 个差异位点"
        f"（SNP {funnel['kept_snps']:,} · INDEL {funnel['kept_indels']:,}）。",
        flush=True,
    )

    # ---- 阶段 3：纯 Python GFF3 基因注释与功能描述映射 ----
    diagnostics: list[dict[str, str]] = []
    gene_meta: dict[str, dict[str, Any]] = {}
    gff_chroms: set[str] = set()
    annotation_source = "none"
    annotation_stats: dict[str, Any] = {}

    if gff_path and ref_path:
        _emit("annotate", f"正在加载参考基因组与 GFF3 注释并推算编码区氨基酸变化（{os.path.basename(gff_path)}）...")
        from mutmap.annotate import ANN_HEADER, VariantAnnotator

        gene_meta, gff_chroms = _parse_gff_gene_metadata(gff_path)
        annotator = VariantAnnotator(ref_path, gff_path)
        annotation_source = "gff3_builtin"
        annotation_stats = {
            "gff_file": os.path.basename(gff_path),
            "ref_file": os.path.basename(ref_path),
            "loaded_transcripts": int(getattr(annotator, "loaded_transcripts", 0)),
            "loaded_coding_transcripts": int(getattr(annotator, "loaded_coding_transcripts", 0)),
        }

        if raw_diffs and gff_chroms and not (vcf_chroms_seen & gff_chroms):
            sample_v = ", ".join(sorted(vcf_chroms_seen, key=_chrom_sort_key)[:5])
            sample_g = ", ".join(sorted(gff_chroms, key=_chrom_sort_key)[:5])
            diagnostics.append({
                "severity": "error",
                "code": "CHROM_MISMATCH",
                "message": f"VCF 染色体命名（如 {sample_v}）与 GFF3 染色体命名（如 {sample_g}）完全不重合，无法关联到具体基因！",
                "suggestion": "请检查并选用与测序比对一致的参考基因组版本（例如 MSU7 使用 Chr1~Chr12，RAP-DB 使用 chr01~chr12，Ensembl 使用 1~12）。",
            })

        # 同步输出带 ANN= 的差异位点 VCF.GZ 供用户归档或导入 IGV
        ann_vcf_path = os.path.join(compare_dir, "differential_annotated.vcf.gz")
        with gzip.open(ann_vcf_path, "wt", encoding="utf-8") as vfh:
            ann_hdr_present = False
            for h in vcf_header_lines:
                if h.startswith("##INFO=<ID=ANN,"):
                    ann_hdr_present = True
                vfh.write(h)
            if not ann_hdr_present:
                vfh.write(ANN_HEADER + "\n")
            if vcf_chrom_header:
                vfh.write(vcf_chrom_header + "\n")
            vcf_grouped: list[tuple[list[str], list[str]]] = []
            vcf_group_idx: dict[tuple[int, str, int, str, str], int] = {}
            for item in raw_diffs:
                ann_str = annotator.annotate_variant(item["chrom"], item["pos"], item["ref"], item["alt"])
                parsed = _parse_ann_string(ann_str)
                item.update(parsed)
                raw_cols = item["raw_cols"]
                gkey = (id(raw_cols), item["chrom"], item["pos"], item["ref"], raw_cols[4] if len(raw_cols) > 4 else item["alt"])
                gi = vcf_group_idx.get(gkey)
                if gi is None:
                    vcf_group_idx[gkey] = len(vcf_grouped)
                    vcf_grouped.append((list(raw_cols), [ann_str] if ann_str else []))
                elif ann_str and ann_str not in vcf_grouped[gi][1]:
                    vcf_grouped[gi][1].append(ann_str)
            for c, ann_list in vcf_grouped:
                info_parts = [p for p in c[7].split(";") if p and p != "." and not p.startswith("ANN=")]
                if ann_list:
                    info_parts.append("ANN=" + ",".join(ann_list))
                c[7] = ";".join(info_parts) if info_parts else "."
                vfh.write("\t".join(c) + "\n")
        for r_item in target_rescue_diffs:
            r_ann_str = annotator.annotate_variant(r_item["chrom"], r_item["pos"], r_item["ref"], r_item["alt"])
            r_item.update(_parse_ann_string(r_ann_str))
        print(
            f"[GFF3 注释] 完成 {len(raw_diffs):,} 个差异位点的编码区与剪接位点注释（转录本 {annotation_stats['loaded_transcripts']:,} 条）。",
            flush=True,
        )
    elif has_existing_ann:
        _emit("annotate", "检测到输入 VCF 已包含 INFO/ANN 功能注释，正在自动解析基因与效应...")
        annotation_source = "vcf_ann"
        for item in raw_diffs:
            parsed = _parse_existing_ann(item["info_str"], item["alt"])
            if parsed:
                item.update(parsed)
            else:
                item.update({
                    "effect": "intergenic_region",
                    "impact": "MODIFIER",
                    "gene_name": "",
                    "gene_id": "",
                    "transcript_id": "",
                    "hgvs_c": "",
                    "hgvs_p": "",
                })
        for r_item in target_rescue_diffs:
            r_parsed = _parse_existing_ann(r_item["info_str"], r_item["alt"])
            r_item.update(r_parsed or {
                "effect": "intergenic_region", "impact": "MODIFIER", "gene_name": "",
                "gene_id": "", "transcript_id": "", "hgvs_c": "", "hgvs_p": "",
            })
    else:
        _emit("annotate_skip", "未提供 GFF3/GTF 且 VCF 无内置 ANN 注释，跳过基因功能注释步骤。")
        diagnostics.append({
            "severity": "warn",
            "code": "NO_GFF_ANNOTATION",
            "message": "本次分析未挂载 GFF3/GTF 与参考基因组 FASTA，因此无法汇总受累突变基因及氨基酸变化。",
            "suggestion": "可在分析配置页点击「参考基因组快选」一键填入内置 23 套常用作物参考库后重新运行，即可完整列出全部存在突变的基因。",
        })
        for item in raw_diffs:
            item.update({
                "effect": "unannotated",
                "impact": "MODIFIER",
                "gene_name": "",
                "gene_id": "",
                "transcript_id": "",
                "hgvs_c": "",
                "hgvs_p": "",
            })

    if input_mode == "two_vcf":
        diagnostics.append({
            "severity": "warn" if funnel["unverified_wt_sites"] else "info",
            "code": "TWO_VCF_UNVERIFIED_WT",
            "message": f"两个独立 VCF：{funnel['unverified_wt_sites']:,} 条待测材料变异因缺少可用 WT 基因型而单独导出，未纳入已检出差异统计。",
            "suggestion": "查看 compare/unverified_wt_sites.tsv；推荐联合变异检测，或提供含显式参考基因型的 VCF。本模式只扫描待测 VCF 的记录，不解析 gVCF 区间块或独有 WT 记录。",
        })
    elif input_mode == "single_vcf_vs_ref":
        diagnostics.append({
            "severity": "info",
            "code": "SINGLE_VS_REF",
            "message": "当前为「单样本对比参考基因组」模式：所有检出的变异均为待测材料相对参考基因组序列的差异位点。",
            "suggestion": "若要剔除同背景品种共有的背景多态性，可选择同一亲本/野生型对照进行双样本比较。",
        })
    elif input_mode == "two_genomes":
        g_stats_path = os.path.join(compare_dir, "genome_alignment_stats.json")
        g_stats = None
        if os.path.isfile(g_stats_path):
            try:
                with open(g_stats_path, "r", encoding="utf-8") as gfh:
                    g_stats = json.load(gfh)
            except Exception:
                g_stats = None
        if isinstance(g_stats, dict):
            diagnostics.append({
                "severity": "info",
                "code": "TWO_GENOMES_ALIGN",
                "message": (
                    f"双基因组共线性比对完成（引擎：{g_stats.get('engine', 'auto')} · 预设：{g_stats.get('preset', 'asm5')}）："
                    f"参考覆盖率 {g_stats.get('coverage_pct', 0)}%，序列一致性 {g_stats.get('identity_pct', 0)}%，"
                    f"比对区块 {g_stats.get('n_blocks', 0):,} 个，大片段结构变异 {g_stats.get('n_svs', 0):,} 个。"
                ),
                "suggestion": "超过最大 InDel 阈值的大片段插入/缺失已单独导出至 compare/structural_variants.tsv。",
            })

    # ---- 阶段 4：按基因与按染色体汇总统计 ----
    _emit("genes", "正在汇总存在突变的基因清单、染色体分布与碱基替换谱...")

    gene_buckets: dict[str, list[dict[str, Any]]] = defaultdict(list)
    chrom_var_buckets: dict[str, list[dict[str, Any]]] = defaultdict(list)
    spectrum_counter: Counter = Counter()
    effect_counter: Counter = Counter()
    impact_counter: Counter = Counter()
    diff_type_counter: Counter = Counter()
    n_ti = 0
    n_tv = 0
    n_ems = 0
    n_snp_total = 0

    clean_variants: list[dict[str, Any]] = []
    for item in raw_diffs:
        eff = item.get("effect") or "unannotated"
        imp = (item.get("impact") or "MODIFIER").upper()
        gid = (item.get("gene_id") or "").strip()
        gname = (item.get("gene_name") or gid).strip()
        eff_zh = EFFECT_ZH_MAP.get(eff, eff)
        in_body = eff not in _FLANK_ONLY_EFFECTS and bool(gid)

        meta = gene_meta.get(gid) or gene_meta.get(gname) or {}
        gdesc = meta.get("description") or format_gene_fallback_desc(gid, gname) or ""

        v_row = {
            "chrom": item["chrom"],
            "pos": item["pos"],
            "ref": item["ref"],
            "alt": item["alt"],
            "var_type": item["var_type"],
            "qual": item["qual"],
            "wt_gt": item["wt_gt"],
            "wt_dp": item["wt_dp"],
            "wt_af": item["wt_af"],
            "mat_gt": item["mat_gt"],
            "mat_dp": item["mat_dp"],
            "mat_af": item["mat_af"],
            "mat_zyg": item["mat_zyg"],
            "diff_type": item["diff_type"],
            "diff_label": item["diff_label"],
            "impact": imp,
            "effect": eff,
            "effect_zh": eff_zh,
            "gene_id": gid,
            "gene_name": gname,
            "transcript_id": item.get("transcript_id") or "",
            "hgvs_c": item.get("hgvs_c") or "",
            "hgvs_p": item.get("hgvs_p") or "",
            "gene_desc": gdesc,
            "in_gene_body": in_body,
        }
        clean_variants.append(v_row)
        chrom_var_buckets[v_row["chrom"]].append(v_row)
        effect_counter[eff] += 1
        impact_counter[imp] += 1
        diff_type_counter[v_row["diff_type"]] += 1

        if v_row["var_type"] == "SNP":
            n_snp_total += 1
            pair = (v_row["ref"], v_row["alt"])
            folded = _SUB_FOLD.get(pair)
            if folded:
                spectrum_counter[folded] += 1
            if pair in _TRANSITIONS:
                n_ti += 1
            elif len(v_row["ref"]) == 1 and len(v_row["alt"]) == 1:
                n_tv += 1
            if pair in _EMS_CHANGES:
                n_ems += 1

        if gid and eff != "intergenic_region":
            gene_buckets[gid].append(v_row)

    # 汇总受累突变基因总表
    mutated_genes: list[dict[str, Any]] = []
    chrom_genes_all: dict[str, set[str]] = defaultdict(set)
    chrom_genes_coding: dict[str, set[str]] = defaultdict(set)

    for gid, vlist in gene_buckets.items():
        vlist.sort(key=lambda v: (IMPACT_ORDER.get(v["impact"], 4), 0 if v["mat_zyg"] == "hom" else 1, v["pos"]))
        top_v = vlist[0]
        gname = top_v["gene_name"] or gid
        chrom = top_v["chrom"]
        meta = gene_meta.get(gid) or gene_meta.get(gname) or {}

        n_high = sum(1 for v in vlist if v["impact"] == "HIGH")
        n_mod = sum(1 for v in vlist if v["impact"] == "MODERATE")
        n_low = sum(1 for v in vlist if v["impact"] == "LOW")
        n_modif = sum(1 for v in vlist if v["impact"] == "MODIFIER")
        n_hom = sum(1 for v in vlist if v["mat_zyg"] == "hom")
        n_het = sum(1 for v in vlist if v["mat_zyg"] == "het")
        n_snp = sum(1 for v in vlist if v["var_type"] == "SNP")
        n_indel = sum(1 for v in vlist if v["var_type"] == "INDEL")
        has_body = any(v["in_gene_body"] for v in vlist)
        max_imp = top_v["impact"]

        eff_cnt = Counter(v["effect"] for v in vlist)
        effects_summary = "; ".join(f"{e} ({c})" for e, c in eff_cnt.most_common(4))

        top_muts_parts = []
        for mv in vlist[:3]:
            chg = mv["hgvs_p"] or mv["hgvs_c"] or f"{mv['ref']}>{mv['alt']}"
            zyg_tag = "纯合" if mv["mat_zyg"] == "hom" else ("杂合" if mv["mat_zyg"] == "het" else "对照")
            top_muts_parts.append(f"{mv['pos']:,} {mv['effect']} [{chg}, {zyg_tag}]")
        top_mutations = " ; ".join(top_muts_parts)

        chrom_genes_all[chrom].add(gid)
        if n_high + n_mod > 0:
            chrom_genes_coding[chrom].add(gid)

        mutated_genes.append({
            "gene_id": gid,
            "gene_name": gname,
            "chrom": chrom,
            "gene_start": meta.get("start") or min(v["pos"] for v in vlist),
            "gene_end": meta.get("end") or max(v["pos"] for v in vlist),
            "strand": meta.get("strand") or ".",
            "description": meta.get("description") or format_gene_fallback_desc(gid, gname) or "",
            "max_impact": max_imp,
            "n_total": len(vlist),
            "n_high": n_high,
            "n_moderate": n_mod,
            "n_low": n_low,
            "n_modifier": n_modif,
            "n_coding": n_high + n_mod,
            "n_hom": n_hom,
            "n_het": n_het,
            "n_snp": n_snp,
            "n_indel": n_indel,
            "in_gene_body": has_body,
            "effects_summary": effects_summary,
            "top_mutations": top_mutations,
            "top_pos": top_v["pos"],
            "top_ref": top_v["ref"],
            "top_alt": top_v["alt"],
            "top_effect": top_v["effect"],
            "top_hgvs_p": top_v["hgvs_p"],
        })

    mutated_genes.sort(
        key=lambda g: (
            IMPACT_ORDER.get(g["max_impact"], 4),
            -g["n_high"],
            -g["n_moderate"],
            -g["n_hom"],
            -g["n_total"],
            _chrom_sort_key(g["chrom"]),
            g["gene_start"],
        )
    )

    # 按染色体统计总表
    chrom_rows: list[dict[str, Any]] = []
    for chrom in sorted(chrom_var_buckets.keys(), key=_chrom_sort_key):
        vlist = chrom_var_buckets[chrom]
        chrom_rows.append({
            "chrom": chrom,
            "n_total": len(vlist),
            "n_snp": sum(1 for v in vlist if v["var_type"] == "SNP"),
            "n_indel": sum(1 for v in vlist if v["var_type"] == "INDEL"),
            "n_hom": sum(1 for v in vlist if v["mat_zyg"] == "hom"),
            "n_het": sum(1 for v in vlist if v["mat_zyg"] == "het"),
            "n_high": sum(1 for v in vlist if v["impact"] == "HIGH"),
            "n_moderate": sum(1 for v in vlist if v["impact"] == "MODERATE"),
            "n_low": sum(1 for v in vlist if v["impact"] == "LOW"),
            "n_modifier": sum(1 for v in vlist if v["impact"] == "MODIFIER"),
            "n_mutated_genes": len(chrom_genes_all.get(chrom, set())),
            "n_coding_genes": len(chrom_genes_coding.get(chrom, set())),
        })

    chrom_total = {
        "chrom": "全基因组总计",
        "n_total": len(clean_variants),
        "n_snp": sum(r["n_snp"] for r in chrom_rows),
        "n_indel": sum(r["n_indel"] for r in chrom_rows),
        "n_hom": sum(r["n_hom"] for r in chrom_rows),
        "n_het": sum(r["n_het"] for r in chrom_rows),
        "n_high": sum(r["n_high"] for r in chrom_rows),
        "n_moderate": sum(r["n_moderate"] for r in chrom_rows),
        "n_low": sum(r["n_low"] for r in chrom_rows),
        "n_modifier": sum(r["n_modifier"] for r in chrom_rows),
        "n_mutated_genes": len(mutated_genes),
        "n_coding_genes": sum(1 for g in mutated_genes if g["n_coding"] > 0),
    }

    ti_tv = round(n_ti / n_tv, 3) if n_tv > 0 else None
    ems_pct = round((n_ems / n_snp_total) * 100.0, 2) if n_snp_total > 0 else 0.0
    spectrum_dict = {k: int(spectrum_counter.get(k, 0)) for k in _SUB_ORDER}

    # ---- 导出表格文件（UTF-8 BOM CSV + TSV，Excel 双击无乱码） ----
    gene_headers = [
        "gene_id", "gene_name", "chrom", "gene_start", "gene_end", "strand",
        "max_impact", "n_total", "n_high", "n_moderate", "n_low", "n_modifier",
        "n_hom", "n_het", "n_snp", "n_indel", "effects_summary", "top_mutations", "description",
    ]
    var_headers = [
        "chrom", "pos", "ref", "alt", "var_type", "qual",
        "wt_gt", "wt_dp", "wt_af", "mat_gt", "mat_dp", "mat_af", "mat_zyg",
        "diff_type", "diff_label", "impact", "effect", "effect_zh",
        "gene_id", "gene_name", "transcript_id", "hgvs_c", "hgvs_p", "gene_desc",
    ]
    chrom_headers = [
        "chrom", "n_total", "n_snp", "n_indel", "n_hom", "n_het",
        "n_high", "n_moderate", "n_low", "n_modifier", "n_mutated_genes", "n_coding_genes",
    ]

    genes_csv_rel = "compare/mutated_genes_summary.csv"
    genes_tsv_rel = "compare/mutated_genes.tsv"
    vars_csv_rel = "compare/differential_variants.csv"
    vars_tsv_rel = "compare/differential_variants.tsv"
    chrom_csv_rel = "compare/chrom_compare_summary.csv"

    _write_csv_bom(os.path.join(out_dir, genes_csv_rel), gene_headers, mutated_genes)
    _write_tsv(os.path.join(out_dir, genes_tsv_rel), gene_headers, mutated_genes)
    _write_csv_bom(os.path.join(out_dir, vars_csv_rel), var_headers, clean_variants)
    _write_tsv(os.path.join(out_dir, vars_tsv_rel), var_headers, clean_variants)
    _write_csv_bom(os.path.join(out_dir, chrom_csv_rel), chrom_headers, chrom_rows + [chrom_total])

    # 写入兼容 filter_summary.tsv（复用结果中心的过滤漏斗可视化）
    total_rec = max(1, funnel["total_vcf_records"])
    funnel_rows = [
        {"stage": k, "count": str(v), "percent": f"{(v / total_rec) * 100.0:.2f}"}
        for k, v in funnel.items()
    ]
    _write_tsv(os.path.join(tables_dir, "filter_summary.tsv"), ["stage", "count", "percent"], funnel_rows)

    # 写入兼容 candidate_variants.tsv（供引物设计下拉框自动读取 Top HIGH/MODERATE 变异！）
    cand_dir = os.path.join(out_dir, "candidates")
    os.makedirs(cand_dir, exist_ok=True)
    priority_vars = sorted(
        clean_variants,
        key=lambda v: (IMPACT_ORDER.get(v["impact"], 4), 0 if v["mat_zyg"] == "hom" else 1, _chrom_sort_key(v["chrom"]), v["pos"]),
    )[:2000]
    cand_rows = [
        {
            "CHROM": v["chrom"],
            "POSI": v["pos"],
            "REF": v["ref"],
            "ALT": v["alt"],
            "WT_GT": v["wt_gt"],
            "MAT_GT": v["mat_gt"],
            "DIFF_TYPE": v["diff_label"],
            "IMPACT": v["impact"],
            "EFFECT": v["effect"],
            "GENE": v["gene_name"] or v["gene_id"],
            "HGVS_P": v["hgvs_p"] or v["hgvs_c"],
        }
        for v in priority_vars
    ]
    _write_tsv(
        os.path.join(cand_dir, "candidate_variants.tsv"),
        ["CHROM", "POSI", "REF", "ALT", "WT_GT", "MAT_GT", "DIFF_TYPE", "IMPACT", "EFFECT", "GENE", "HGVS_P"],
        cand_rows,
    )

    # ---- 阶段 5：出版级静态绘图 ----
    _emit("plot", "正在绘制分染色体突变统计图与碱基替换谱（Ti/Tv · EMS 特征）...")
    try:
        _generate_compare_plots(
            out_dir=out_dir,
            chrom_rows=chrom_rows,
            variants=clean_variants,
            spectrum=spectrum_dict,
            effect_counts=effect_counter,
            ti_tv=ti_tv,
            ems_pct=ems_pct,
            out_format=out_format,
            dpi=dpi,
        )
    except Exception as exc:
        print(f"[对比绘图] 非致命警告：{exc}", flush=True)

    editing_verification: Optional[dict[str, Any]] = None
    editing_csv_rel: Optional[str] = None
    if raw_editing_targets:
        rescued_clean_variants: list[dict[str, Any]] = []
        seen_ed_keys = {
            (str(v.get("chrom") or ""), int(v.get("pos") or 0), str(v.get("ref") or ""), str(v.get("alt") or ""))
            for v in clean_variants
        }
        for r_item in target_rescue_diffs:
            r_key = (str(r_item["chrom"]), int(r_item["pos"]), str(r_item["ref"]), str(r_item["alt"]))
            if r_key in seen_ed_keys:
                continue
            seen_ed_keys.add(r_key)
            r_eff = r_item.get("effect") or "unannotated"
            r_imp = (r_item.get("impact") or "MODIFIER").upper()
            r_gid = (r_item.get("gene_id") or "").strip()
            r_gname = (r_item.get("gene_name") or r_gid).strip()
            r_meta = gene_meta.get(r_gid) or gene_meta.get(r_gname) or {}
            rescued_clean_variants.append({
                "chrom": r_item["chrom"],
                "pos": r_item["pos"],
                "ref": r_item["ref"],
                "alt": r_item["alt"],
                "var_type": r_item["var_type"],
                "qual": r_item["qual"],
                "wt_gt": r_item["wt_gt"],
                "wt_dp": r_item["wt_dp"],
                "wt_af": r_item["wt_af"],
                "mat_gt": r_item["mat_gt"],
                "mat_dp": r_item["mat_dp"],
                "mat_af": r_item["mat_af"],
                "mat_zyg": r_item["mat_zyg"],
                "diff_type": r_item["diff_type"],
                "diff_label": r_item["diff_label"],
                "impact": r_imp,
                "effect": r_eff,
                "effect_zh": EFFECT_ZH_MAP.get(r_eff, r_eff),
                "gene_id": r_gid,
                "gene_name": r_gname,
                "transcript_id": r_item.get("transcript_id") or "",
                "hgvs_c": r_item.get("hgvs_c") or "",
                "hgvs_p": r_item.get("hgvs_p") or "",
                "gene_desc": r_meta.get("description") or format_gene_fallback_desc(r_gid, r_gname) or "",
                "in_gene_body": r_eff not in _FLANK_ONLY_EFFECTS and bool(r_gid),
                "target_rescue": True,
            })
        editing_candidates = clean_variants + rescued_clean_variants
        mat_bam_path = str(cfg.get("material_bam_path") or cfg.get("sample2_bam") or cfg.get("bam_path") or "").strip() or None
        target_depths_map = cfg.get("target_depths")
        if not isinstance(target_depths_map, dict) and mat_bam_path and prelocated_targets is not None:
            target_depths_map = _query_target_bam_depths(
                mat_bam_path,
                prelocated_targets[0],
                prelocated_targets[1],
                wsl_distro=cfg.get("wsl_distro"),
                conda_env=str(cfg.get("conda_env") or "mutmap"),
            )
        editing_verification = verify_gene_editing_targets(
            raw_editing_targets,
            editing_candidates,
            ref_path=ref_path,
            prelocated=prelocated_targets,
            target_depths=target_depths_map if isinstance(target_depths_map, dict) else None,
            min_depth=min_depth,
        )
        if editing_verification.get("enabled"):
            editing_verification["n_rescued_variants"] = len(rescued_clean_variants)
            ed_headers = [
                "Target_Name", "sgRNA", "PAM", "PAM_Side", "Status", "Status_Label",
                "Chrom", "Start", "End", "Strand", "Cut_Pos", "Genome_Hits",
                "Matched_Variants", "Flanking_SNPs", "Coverage_Verified", "Target_Mean_Depth",
                "LOF_or_Frameshift", "Variants_Detail", "Phasing_or_Coverage_Note",
            ]
            ed_rows = [
                {
                    "Target_Name": t["name"],
                    "sgRNA": t["sgrna"] or "-",
                    "PAM": t["pam"] or "-",
                    "PAM_Side": t["pam_side"],
                    "Status": t["status"],
                    "Status_Label": t["status_label"],
                    "Chrom": t["chrom"],
                    "Start": t["start"],
                    "End": t["end"],
                    "Strand": t["strand"],
                    "Cut_Pos": t["cut_pos"],
                    "Genome_Hits": t["n_genome_hits"],
                    "Matched_Variants": t["n_variants"],
                    "Flanking_SNPs": t.get("n_flanking_variants", 0),
                    "Coverage_Verified": "YES" if t.get("coverage_verified") else "NO",
                    "Target_Mean_Depth": t["target_mean_depth"] if t.get("target_mean_depth") is not None else "-",
                    "LOF_or_Frameshift": "YES" if t.get("has_lof_or_frameshift") else "NO",
                    "Variants_Detail": t["variants_summary"],
                    "Phasing_or_Coverage_Note": t.get("phasing_note") or "-",
                }
                for t in editing_verification.get("targets") or []
            ]
            editing_csv_rel = "compare/editing_targets_summary.csv"
            _write_csv_bom(os.path.join(compare_dir, "editing_targets_summary.csv"), ed_headers, ed_rows)
            _write_tsv(os.path.join(compare_dir, "editing_targets_summary.tsv"), ed_headers, ed_rows)

    # 汇总 JSON 存档（供前端极速渲染与后续分页查询）
    compare_payload = {
        "input_mode": input_mode,
        "wt_sample_name": wt_sample_name,
        "target_sample_name": target_sample_name,
        "annotation_source": annotation_source,
        "annotation_stats": annotation_stats,
        "filters": {
            "min_depth": min_depth,
            "min_qual": min_qual,
            "min_alt_af": min_alt_af,
            "wt_max_alt_af": wt_max_alt_af,
            "zygosity_filter": zygosity_filter,
            "diff_scope": diff_scope,
            "include_indel": include_indel,
            "ems_only": ems_only,
        },
        "kpi": {
            "n_variants": len(clean_variants),
            "n_snps": funnel["kept_snps"],
            "n_indels": funnel["kept_indels"],
            "n_hom": chrom_total["n_hom"],
            "n_het": chrom_total["n_het"],
            "n_mutated_genes": len(mutated_genes),
            "n_coding_genes": chrom_total["n_coding_genes"],
            "n_high_genes": sum(1 for g in mutated_genes if g["n_high"] > 0),
            "n_high_variants": int(impact_counter.get("HIGH", 0)),
            "n_moderate_variants": int(impact_counter.get("MODERATE", 0)),
            "n_low_variants": int(impact_counter.get("LOW", 0)),
            "n_modifier_variants": int(impact_counter.get("MODIFIER", 0)),
            "ti_tv": ti_tv,
            "n_ti": n_ti,
            "n_tv": n_tv,
            "ems_pct": ems_pct,
            "n_ems": n_ems,
        },
        "diff_type_counts": dict(diff_type_counter),
        "effect_counts": [{"effect": k, "effect_zh": EFFECT_ZH_MAP.get(k, k), "count": v} for k, v in effect_counter.most_common(15)],
        "spectrum": spectrum_dict,
        "chroms": chrom_rows,
        "chrom_total": chrom_total,
        "diagnostics": diagnostics,
        "unverified_wt_count": funnel["unverified_wt_sites"],
        "unverified_wt_rel": "compare/unverified_wt_sites.tsv" if input_mode == "two_vcf" else None,
        "genes_csv_rel": genes_csv_rel,
        "genes_tsv_rel": genes_tsv_rel,
        "vars_csv_rel": vars_csv_rel,
        "vars_tsv_rel": vars_tsv_rel,
        "chrom_csv_rel": chrom_csv_rel,
        "editing_verification": editing_verification,
        "editing_csv_rel": editing_csv_rel,
        "top_genes_preview": mutated_genes[:100],
    }

    with open(os.path.join(compare_dir, "compare_summary.json"), "w", encoding="utf-8") as fh:
        json.dump(compare_payload, fh, ensure_ascii=False, indent=2)

    # 同步保存完整基因与变异列表的紧凑 JSONL 供毫秒级后端分页检索
    with open(os.path.join(compare_dir, "mutated_genes.json"), "w", encoding="utf-8") as fh:
        json.dump(mutated_genes, fh, ensure_ascii=False)
    diff_json_path = os.path.join(compare_dir, "differential_variants.json")
    with open(diff_json_path, "w", encoding="utf-8") as fh:
        json.dump(clean_variants, fh, ensure_ascii=False)
    if len(clean_variants) >= 2000:
        try:
            st_dj = os.stat(diff_json_path)
            _write_variants_sqlite(
                os.path.join(compare_dir, "differential_variants.sqlite3"),
                clean_variants,
                f"{st_dj.st_size}:{st_dj.st_mtime_ns}",
            )
        except Exception:
            pass

    # 同步写入标准 summary.json 供 JobManager 统计总览与历史记录兼容展示
    summary_std = {
        "mode": "compare",
        "compare_input_mode": input_mode,
        "wt_sample_name": wt_sample_name,
        "target_sample_name": target_sample_name,
        "n_variants_kept": len(clean_variants),
        "n_mutated_genes": len(mutated_genes),
        "n_coding_genes": chrom_total["n_coding_genes"],
        "n_high_impact": int(impact_counter.get("HIGH", 0)),
        "filter_summary": funnel,
        "annotation_stats": annotation_stats,
        "qc": {"diagnostics": {"warnings": diagnostics}},
    }
    with open(os.path.join(out_dir, "summary.json"), "w", encoding="utf-8") as fh:
        json.dump(summary_std, fh, ensure_ascii=False, indent=2)

    print(
        f"[受累突变基因汇总] 完成：共发现 {len(mutated_genes):,} 个存在突变的基因"
        f"（其中含 HIGH/MODERATE 破坏性或错义突变基因 {chrom_total['n_coding_genes']:,} 个，"
        f"HIGH 位点 {impact_counter.get('HIGH', 0):,} 个）。",
        flush=True,
    )
    return compare_payload


# ==================== 后端分页检索与按条件导出（支撑万级基因与十万级位点秒开） ====================

_PHENO_LOOKUP_CACHE: dict[str, tuple[tuple[Any, ...], dict[str, dict[str, Any]]]] = {}
_PHENO_LOOKUP_LOCK = threading.Lock()
_PHENO_COMPACT_KEYS = (
    "gene_id",
    "gene_name",
    "symbol",
    "aliases",
    "full_name",
    "locus_id",
    "msu_id",
    "rap_id",
    "ortholog_id",
    "species",
    "species_zh",
    "via_ortholog",
    "correlation_tier",
    "correlation_score",
    "best_tier",
    "best_score",
    "primary_category",
    "primary_category_id",
    "primary_category_zh",
    "trait_categories",
    "keywords",
    "trait_class",
    "phenotype_summary",
)


def _strip_tx_suffix(token: str) -> str:
    return re.sub(r"\.\d+$", "", token)


def _compact_pheno_item(item: dict[str, Any]) -> dict[str, Any]:
    out = {k: item[k] for k in _PHENO_COMPACT_KEYS if k in item and item[k] not in (None, "")}
    if "best_tier" not in out and out.get("correlation_tier"):
        out["best_tier"] = out["correlation_tier"]
    if "best_score" not in out and out.get("correlation_score") is not None:
        out["best_score"] = out["correlation_score"]
    if "primary_category_id" not in out and out.get("primary_category"):
        out["primary_category_id"] = out["primary_category"]
    return out


def _pheno_score(item: dict[str, Any]) -> float:
    for k in ("best_score", "correlation_score"):
        val = item.get(k)
        if val is not None:
            try:
                return float(val)
            except (TypeError, ValueError):
                pass
    return 0.0


def _load_compare_pheno_lookup(out_dir: str) -> dict[str, dict[str, Any]]:
    """读取同任务表型关联（correlations.json / phenotype_summary.json），建立基因 ID/符号 -> 精简表型索引（大文件流式读取防 OOM）。"""
    pheno_dir = os.path.join(out_dir, "phenotype")
    corr_p = os.path.join(pheno_dir, "correlations.json")
    sum_p = os.path.join(pheno_dir, "phenotype_summary.json")
    legacy_p = os.path.join(pheno_dir, "phenotype_analysis.json")

    def _sig(path: str) -> tuple[int, int]:
        try:
            st = os.stat(path)
            return (st.st_mtime_ns, st.st_size)
        except OSError:
            return (0, 0)

    sig = (_sig(corr_p), _sig(sum_p), _sig(legacy_p))
    if sig == ((0, 0), (0, 0), (0, 0)):
        return {}

    cache_key = os.path.normcase(os.path.abspath(out_dir))
    with _PHENO_LOOKUP_LOCK:
        cached = _PHENO_LOOKUP_CACHE.get(cache_key)
        if cached and cached[0] == sig:
            return cached[1]

    out: dict[str, dict[str, Any]] = {}

    def _put(raw_item: Any) -> None:
        if not isinstance(raw_item, dict):
            return
        compact = _compact_pheno_item(raw_item)
        if not compact:
            return
        score = _pheno_score(compact)
        for fk in ("gene_id", "gene_name", "symbol", "locus_id", "msu_id", "rap_id"):
            val = str(compact.get(fk) or "").strip().lower()
            if not val:
                continue
            for key_cand in (val, _strip_tx_suffix(val)):
                if not key_cand:
                    continue
                prev = out.get(key_cand)
                if prev is None or score > _pheno_score(prev):
                    out[key_cand] = compact

    if sig[0] != (0, 0):
        try:
            if sig[0][1] > 15 * 1024 * 1024:
                from app.json_stream import iter_json_array_objects

                for item in iter_json_array_objects(corr_p):
                    _put(item)
            else:
                data = load_json(corr_p)
                if isinstance(data, list):
                    for item in data:
                        _put(item)
                elif isinstance(data, dict):
                    for lst_k in ("correlations", "items", "top_genes", "genes"):
                        for item in (data.get(lst_k) or []):
                            _put(item)
        except Exception:
            pass

    if sig[1] != (0, 0):
        try:
            ph_sum = load_json(sum_p)
            if isinstance(ph_sum, dict):
                if isinstance(ph_sum.get("top_candidate"), dict):
                    _put(ph_sum["top_candidate"])
                for lst_k in ("top_highlights", "top_genes", "genes", "correlations"):
                    for item in (ph_sum.get(lst_k) or []):
                        _put(item)
        except Exception:
            pass

    if not out and sig[2] != (0, 0):
        try:
            ph = load_json(legacy_p)
            if isinstance(ph, dict):
                for lst_k in ("top_genes", "genes", "correlations"):
                    for item in (ph.get(lst_k) or []):
                        _put(item)
        except Exception:
            pass

    with _PHENO_LOOKUP_LOCK:
        if len(_PHENO_LOOKUP_CACHE) >= 16:
            _PHENO_LOOKUP_CACHE.clear()
        _PHENO_LOOKUP_CACHE[cache_key] = (sig, out)
    return out


def _load_compare_editing_targets(out_dir: str) -> list[dict[str, Any]]:
    """读取同任务基因编辑靶点坐标，便于按用户自定义靶点名称直接检出对应受累基因。"""
    p = os.path.join(out_dir, "compare", "compare_summary.json")
    if not os.path.isfile(p):
        return []
    try:
        summary = load_json(p)
        ev = summary.get("editing_verification") if isinstance(summary, dict) else None
        targets = ev.get("targets") if isinstance(ev, dict) else None
        if not isinstance(targets, list):
            return []
        return [t for t in targets if isinstance(t, dict) and t.get("name")]
    except Exception:
        return []


def _pheno_search_text(ph_hit: dict[str, Any]) -> str:
    aliases = ph_hit.get("aliases")
    alias_str = " ".join(str(x) for x in aliases) if isinstance(aliases, list) else str(aliases or "")
    kws = ph_hit.get("keywords")
    kw_str = " ".join(str(x) for x in kws) if isinstance(kws, list) else str(kws or "")
    return " ".join([
        str(ph_hit.get("symbol") or ""),
        alias_str,
        str(ph_hit.get("full_name") or ""),
        str(ph_hit.get("locus_id") or ""),
        str(ph_hit.get("msu_id") or ""),
        str(ph_hit.get("rap_id") or ""),
        str(ph_hit.get("ortholog_id") or ""),
        kw_str,
        str(ph_hit.get("trait_class") or ""),
        str(ph_hit.get("phenotype_summary") or ""),
        str(ph_hit.get("primary_category_zh") or ""),
    ])


def _lookup_pheno_for_gene(ph_map: dict[str, dict[str, Any]], gid: str, gname: str) -> Optional[dict[str, Any]]:
    if not ph_map:
        return None
    for raw in (gname, gid):
        low = str(raw or "").strip().lower()
        if not low:
            continue
        hit = ph_map.get(low) or ph_map.get(_strip_tx_suffix(low))
        if hit is not None:
            return hit
    return None


def _matching_gene_ids_from_pheno(ph_map: dict[str, dict[str, Any]], kw: str) -> set[str]:
    """根据克隆基因符号/别名/编号/表型关键词反查对应的原始基因 ID 集合（供位点检索联动，兼容去转录本后缀）。"""
    if not ph_map or not kw:
        return set()
    matched_gids: set[str] = set()
    seen_ids: set[int] = set()
    for item in ph_map.values():
        oid = id(item)
        if oid in seen_ids:
            continue
        seen_ids.add(oid)
        if kw in _pheno_search_text(item).lower():
            for fk in ("gene_id", "gene_name", "locus_id", "msu_id", "rap_id"):
                val = str(item.get(fk) or "").strip().lower()
                if val:
                    matched_gids.add(val)
                    stripped = _strip_tx_suffix(val)
                    if stripped:
                        matched_gids.add(stripped)
    return matched_gids


def _matching_editing_target_windows(targets: list[dict[str, Any]], kw: str, pad_bp: int = 2000) -> list[tuple[str, int, int]]:
    """根据自定义基因编辑靶点名称/sgRNA 匹配靶点基因组窗口，供差异位点检索联动。"""
    if not targets or not kw:
        return []
    wins: list[tuple[str, int, int]] = []
    for tgt in targets:
        hay = f"{tgt.get('name') or ''} {tgt.get('sgrna') or ''}".lower()
        if kw not in hay:
            continue
        chrom = str(tgt.get("chrom") or "").strip()
        try:
            st = int(tgt.get("start") or 0)
            ed = int(tgt.get("end") or st)
        except (TypeError, ValueError):
            continue
        if chrom and (st > 0 or ed > 0):
            wins.append((chrom, max(1, min(st, ed) - pad_bp), max(st, ed) + pad_bp))
    return wins


def _match_trait_category(ph_hit: Optional[dict[str, Any]], trait: str) -> bool:
    if not ph_hit:
        return False
    tr = (trait or "").strip().lower()
    if not tr or tr == "all":
        return True
    cat = str(ph_hit.get("primary_category_id") or ph_hit.get("primary_category") or "").strip().lower()
    cats = [str(c).strip().lower() for c in (ph_hit.get("trait_categories") or ph_hit.get("c") or [])]
    if tr == "stress":
        return ("stress" in cat) or any("stress" in c for c in cats)
    if tr == "fertility_repro":
        accepted = {"fertility_repro", "heading_flower"}
        return (cat in accepted) or any(c in accepted for c in cats)
    if tr in ("leaf_chloroplast", "leaf_pigment"):
        accepted = {"leaf_chloroplast", "leaf_pigment"}
        return (cat in accepted) or any(c in accepted for c in cats)
    return (cat == tr) or (tr in cats)


def _iter_filtered_genes_list(
    genes: list[dict[str, Any]],
    impact: str = "ALL",
    chrom: str = "ALL",
    hom_only: bool = False,
    gene_body_only: bool = False,
    search: str = "",
    trait: str = "all",
    pheno_lookup: Optional[dict[str, dict[str, Any]]] = None,
    editing_targets: Optional[list[dict[str, Any]]] = None,
    meta_out: Optional[dict[str, Any]] = None,
    domain_scan_limit: int = 500,
):
    imp = (impact or "ALL").upper()
    kw = (search or "").strip().lower()
    tr = (trait or "all").strip().lower()
    ph_map = pheno_lookup or {}

    rice_lookup_fn = None
    kb_matched_keys: frozenset[str] = frozenset()
    norm_key_fn = None
    if kw:
        try:
            from app.rice_ortholog_kb import lookup_rice_ortholog as _lro
            rice_lookup_fn = _lro
        except Exception:
            rice_lookup_fn = None
        if len(kw) >= 2:
            try:
                from app.protein_annotator import normalize_gene_key, search_protein_kb_keys

                norm_key_fn = normalize_gene_key
                kb_matched_keys = search_protein_kb_keys(
                    kw, [str(g.get("gene_id") or g.get("gene_name") or "") for g in genes[:60]]
                )
            except Exception:
                kb_matched_keys = frozenset()

    domain_checked = 0
    domain_capped = False
    for g in genes:
        if chrom and chrom != "ALL" and g.get("chrom") != chrom:
            continue
        if imp == "CODING":
            if g.get("n_coding", 0) <= 0:
                continue
        elif imp in ("HIGH", "MODERATE", "LOW", "MODIFIER"):
            if g.get("max_impact") != imp:
                continue
        if hom_only and g.get("n_hom", 0) <= 0:
            continue
        if gene_body_only and not g.get("in_gene_body", True):
            continue

        gid_s = str(g.get("gene_id") or "")
        gname_s = str(g.get("gene_name") or "")
        ph_hit = _lookup_pheno_for_gene(ph_map, gid_s, gname_s)

        if tr and tr != "all":
            if tr == "domain_hit":
                if g.get("n_coding", 0) <= 0 and str(g.get("max_impact") or "").upper() not in ("HIGH", "MODERATE"):
                    continue
                if domain_checked >= domain_scan_limit:
                    domain_capped = True
                    continue
                domain_checked += 1
                try:
                    from app.protein_annotator import annotate_gene_protein, lookup_gene_ortholog

                    hgvs_p = str(g.get("top_hgvs_p") or g.get("top_hgvs") or "")
                    if not hgvs_p:
                        m_h = re.search(r"\[(p\.[^,\]]+)", str(g.get("top_mutations") or ""), re.IGNORECASE)
                        if m_h:
                            hgvs_p = m_h.group(1)
                    oinfo = None
                    x_o = lookup_gene_ortholog(gid_s, gname_s)
                    if x_o and x_o.get("ortholog_id") and x_o.get("ortholog_species") == "rice":
                        oinfo = {"msu_id": x_o["ortholog_id"], "match_pct": x_o.get("match_pct", 100.0), "msu_desc": x_o.get("desc", "")}
                    pinfo = annotate_gene_protein(gid_s or gname_s, hgvs_p=hgvs_p, impact=str(g.get("max_impact") or ""), ortholog_info=oinfo)
                    if not pinfo.get("has_domain_hit"):
                        continue
                except Exception:
                    continue
            else:
                if not _match_trait_category(ph_hit, tr):
                    continue

        if kw:
            parts = [
                gid_s,
                gname_s,
                str(g.get("chrom") or ""),
                str(g.get("description") or ""),
                str(g.get("effects_summary") or ""),
                str(g.get("top_mutations") or ""),
                str(g.get("top_hgvs_p") or ""),
                str(g.get("top_hgvs") or ""),
            ]
            if ph_hit:
                parts.append(_pheno_search_text(ph_hit))
            if editing_targets:
                g_chr = str(g.get("chrom") or "")
                g_s = int(g.get("gene_start") or 0)
                g_e = int(g.get("gene_end") or 0)
                g_tp = int(g.get("top_pos") or 0)
                for tgt in editing_targets:
                    t_chr = str(tgt.get("chrom") or "")
                    if not t_chr or t_chr != g_chr:
                        continue
                    t_s = int(tgt.get("start") or 0)
                    t_e = int(tgt.get("end") or t_s)
                    if (g_s and g_e and t_s <= g_e + 2000 and t_e >= g_s - 2000) or (g_tp and abs(g_tp - t_s) <= 2000):
                        parts.append(str(tgt.get("name") or ""))
                        parts.append(str(tgt.get("sgrna") or ""))
            hay = " ".join(parts).lower()
            if kw not in hay:
                matched_extra = False
                if kb_matched_keys and norm_key_fn is not None:
                    if norm_key_fn(gid_s) in kb_matched_keys or norm_key_fn(gname_s) in kb_matched_keys:
                        matched_extra = True
                if not matched_extra and rice_lookup_fn is not None:
                    oid, odesc = rice_lookup_fn(gid_s, gname_s)
                    if oid and (kw in oid.lower() or (odesc and kw in odesc.lower())):
                        matched_extra = True
                if not matched_extra:
                    continue
        yield g
    if meta_out is not None:
        meta_out["domain_scan_limit"] = domain_scan_limit if tr == "domain_hit" else None
        meta_out["domain_scan_capped"] = domain_capped


from app.result_cache import load_json
from app.result_export import csv_chunks


def _filter_genes_list(*args, **kwargs):
    return list(_iter_filtered_genes_list(*args, **kwargs))


def query_compare_genes(
    out_dir: str,
    impact: str = "ALL",
    chrom: str = "ALL",
    hom_only: bool = False,
    gene_body_only: bool = False,
    search: str = "",
    sort_by: str = "impact",
    page: int = 1,
    page_size: int = 50,
    trait: str = "all",
) -> dict[str, Any]:
    path = os.path.join(out_dir, "compare", "mutated_genes.json")
    if not os.path.isfile(path):
        return {"total": 0, "total_all": 0, "page": 1, "page_size": page_size, "total_pages": 1, "items": []}
    genes = load_json(path)
    tr = (trait or "all").strip().lower()
    ph_lookup = _load_compare_pheno_lookup(out_dir)
    ed_targets = _load_compare_editing_targets(out_dir) if search.strip() else []

    filter_meta: dict[str, Any] = {}
    filtered = _filter_genes_list(
        genes, impact, chrom, hom_only, gene_body_only, search,
        trait=tr, pheno_lookup=ph_lookup, editing_targets=ed_targets, meta_out=filter_meta,
    )

    if sort_by == "n_total":
        filtered.sort(key=lambda g: (-g.get("n_total", 0), IMPACT_ORDER.get(g.get("max_impact", ""), 4)))
    elif sort_by == "n_coding":
        filtered.sort(key=lambda g: (-g.get("n_coding", 0), -g.get("n_high", 0), -g.get("n_total", 0)))
    elif sort_by == "pos":
        filtered.sort(key=lambda g: (_chrom_sort_key(g.get("chrom", "")), g.get("gene_start", 0)))

    total = len(filtered)
    page_size = max(10, min(200, int(page_size)))
    total_pages = max(1, math.ceil(total / page_size))
    page = max(1, min(total_pages, int(page)))
    start = (page - 1) * page_size
    page_items = []
    for idx_off, g in enumerate(filtered[start:start + page_size]):
        if isinstance(g, dict):
            item = {**g, "rank": start + idx_off + 1}
            if not (item.get("description") or "").strip():
                fb_desc = format_gene_fallback_desc(str(item.get("gene_id") or ""), str(item.get("gene_name") or ""))
                if fb_desc:
                    item["description"] = fb_desc
            if not item.get("pheno_hit"):
                ph_item = _lookup_pheno_for_gene(ph_lookup, str(item.get("gene_id") or ""), str(item.get("gene_name") or ""))
                if ph_item:
                    item["pheno_hit"] = ph_item
            page_items.append(item)
        else:
            page_items.append(g)
    return {
        "total": total,
        "total_all": len(genes),
        "page": page,
        "page_size": page_size,
        "total_pages": total_pages,
        "domain_scan_limit": filter_meta.get("domain_scan_limit"),
        "domain_scan_capped": bool(filter_meta.get("domain_scan_capped")),
        "items": page_items,
    }


def stream_compare_genes_csv(
    out_dir: str,
    impact: str = "ALL",
    chrom: str = "ALL",
    hom_only: bool = False,
    gene_body_only: bool = False,
    search: str = "",
    trait: str = "all",
):
    path = os.path.join(out_dir, "compare", "mutated_genes.json")
    genes = []
    if os.path.isfile(path):
        genes = load_json(path)
    tr = (trait or "all").strip().lower()
    ph_lookup = _load_compare_pheno_lookup(out_dir)
    ed_targets = _load_compare_editing_targets(out_dir) if search.strip() else []

    def _enrich_iter():
        for g in _iter_filtered_genes_list(
            genes, impact, chrom, hom_only, gene_body_only, search,
            trait=tr, pheno_lookup=ph_lookup, editing_targets=ed_targets,
        ):
            if isinstance(g, dict):
                row = dict(g)
                if not (row.get("description") or "").strip():
                    fb_desc = format_gene_fallback_desc(str(row.get("gene_id") or ""), str(row.get("gene_name") or ""))
                    if fb_desc:
                        row["description"] = fb_desc
                ph_item = _lookup_pheno_for_gene(ph_lookup, str(row.get("gene_id") or ""), str(row.get("gene_name") or ""))
                row["cloned_symbol"] = str((ph_item or {}).get("symbol") or "")
                row["phenotype_tier"] = str((ph_item or {}).get("best_tier") or (ph_item or {}).get("correlation_tier") or "")
                row["phenotype_summary"] = str((ph_item or {}).get("phenotype_summary") or "")
                yield row
                continue
            yield g
    headers = [
        "gene_id", "gene_name", "cloned_symbol", "chrom", "gene_start", "gene_end", "strand",
        "max_impact", "n_total", "n_high", "n_moderate", "n_low", "n_modifier",
        "n_hom", "n_het", "n_snp", "n_indel", "effects_summary", "top_mutations",
        "description", "phenotype_tier", "phenotype_summary",
    ]
    tag = f"{chrom}_{impact}".replace("/", "_")
    return f"mutated_genes_{tag}.csv", csv_chunks(headers, _enrich_iter(), dict_rows=True)



def export_compare_genes_csv(*args, **kwargs):
    filename, chunks = stream_compare_genes_csv(*args, **kwargs)
    return filename, b"".join(chunks)


def _iter_filtered_variants_list(
    variants: list[dict[str, Any]],
    chrom: str = "ALL",
    impact: str = "ALL",
    diff_type: str = "ALL",
    var_type: str = "ALL",
    gene: str = "",
    search: str = "",
    extra_gene_ids: Optional[set[str]] = None,
    target_windows: Optional[list[tuple[str, int, int]]] = None,
):
    imp = (impact or "ALL").upper()
    dt = diff_type or "ALL"
    vt = (var_type or "ALL").upper()
    g_exact = (gene or "").strip().lower()
    kw = (search or "").strip().lower()
    extra_gids = extra_gene_ids or set()
    t_wins = target_windows or []

    for v in variants:
        if chrom and chrom != "ALL" and v.get("chrom") != chrom:
            continue
        if imp == "CODING":
            if v.get("impact") not in ("HIGH", "MODERATE"):
                continue
        elif imp in ("HIGH", "MODERATE", "LOW", "MODIFIER"):
            if v.get("impact") != imp:
                continue
        if dt != "ALL" and v.get("diff_type") != dt:
            continue
        if vt in ("SNP", "INDEL") and v.get("var_type") != vt:
            continue
        if g_exact:
            if (v.get("gene_id") or "").lower() != g_exact and (v.get("gene_name") or "").lower() != g_exact:
                continue
        if kw:
            gid_low = str(v.get("gene_id") or "").lower()
            gname_low = str(v.get("gene_name") or "").lower()
            matched = bool(
                extra_gids
                and (
                    gid_low in extra_gids
                    or gname_low in extra_gids
                    or _strip_tx_suffix(gid_low) in extra_gids
                    or _strip_tx_suffix(gname_low) in extra_gids
                )
            )
            if not matched and t_wins:
                v_chr = str(v.get("chrom") or "")
                v_pos = _safe_int(v.get("pos"), 0)
                matched = any(tc == v_chr and ts <= v_pos <= te for tc, ts, te in t_wins)
            if not matched:
                hay = " ".join([
                    str(v.get("chrom") or ""),
                    str(v.get("pos") or ""),
                    str(v.get("gene_id") or ""),
                    str(v.get("gene_name") or ""),
                    str(v.get("effect") or ""),
                    str(v.get("effect_zh") or ""),
                    str(v.get("hgvs_c") or ""),
                    str(v.get("hgvs_p") or ""),
                    str(v.get("gene_desc") or ""),
                ]).lower()
                if kw not in hay:
                    continue
        yield v


def _filter_variants_list(*args, **kwargs):
    return list(_iter_filtered_variants_list(*args, **kwargs))


_SQLITE_BUILD_LOCKS: dict[str, threading.Lock] = {}
_SQLITE_LOCKS_GUARD = threading.Lock()


def _get_sqlite_lock(db_path: str) -> threading.Lock:
    norm = os.path.normcase(os.path.abspath(db_path))
    with _SQLITE_LOCKS_GUARD:
        lk = _SQLITE_BUILD_LOCKS.get(norm)
        if lk is None:
            lk = threading.Lock()
            _SQLITE_BUILD_LOCKS[norm] = lk
        return lk


def _chrom_sort_str(chrom: str) -> str:
    parts = _NATURAL_RE.split(str(chrom))
    return "".join(f"0{int(p):012d}" if p.isdigit() else f"1{p.lower()}" for p in parts)


def _write_variants_sqlite(db_path: str, variants: Any, src_sig: str) -> int:
    tmp_path = f"{db_path}.{threading.get_ident()}.tmp"
    if os.path.exists(tmp_path):
        try:
            os.remove(tmp_path)
        except OSError:
            pass
    conn = sqlite3.connect(tmp_path, timeout=30)
    total = 0
    try:
        conn.execute("PRAGMA journal_mode=OFF")
        conn.execute("PRAGMA synchronous=OFF")
        conn.execute("PRAGMA temp_store=MEMORY")
        conn.execute(
            """CREATE TABLE variants (
                id INTEGER PRIMARY KEY,
                chrom TEXT,
                chrom_ord TEXT,
                pos INTEGER,
                impact TEXT,
                impact_rank INTEGER,
                mat_zyg_rank INTEGER,
                mat_dp INTEGER,
                diff_type TEXT,
                var_type TEXT,
                gene_id_low TEXT,
                gene_name_low TEXT,
                search_blob TEXT,
                raw_json TEXT
            )"""
        )
        conn.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, val TEXT)")

        batch: list[tuple[Any, ...]] = []
        for idx, v in enumerate(variants):
            chrom = str(v.get("chrom") or "")
            imp = str(v.get("impact") or "")
            gid = str(v.get("gene_id") or "")
            gname = str(v.get("gene_name") or "")
            pos = _safe_int(v.get("pos"), 0)
            search_blob = " ".join([
                chrom,
                str(pos),
                gid,
                gname,
                str(v.get("effect") or ""),
                str(v.get("effect_zh") or ""),
                str(v.get("hgvs_c") or ""),
                str(v.get("hgvs_p") or ""),
                str(v.get("gene_desc") or ""),
            ]).lower()
            batch.append((
                idx,
                chrom,
                _chrom_sort_str(chrom),
                pos,
                imp,
                IMPACT_ORDER.get(imp, 4),
                0 if v.get("mat_zyg") == "hom" else 1,
                _safe_int(v.get("mat_dp"), 0),
                str(v.get("diff_type") or ""),
                str(v.get("var_type") or ""),
                gid.lower(),
                gname.lower(),
                search_blob,
                json.dumps(v, ensure_ascii=False),
            ))
            total += 1
            if len(batch) >= 10000:
                conn.executemany(
                    "INSERT INTO variants VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    batch,
                )
                batch.clear()
        if batch:
            conn.executemany(
                "INSERT INTO variants VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                batch,
            )
            batch.clear()
        conn.execute("CREATE INDEX idx_cmpv_default ON variants(impact_rank, mat_zyg_rank, chrom_ord, pos)")
        conn.execute("CREATE INDEX idx_cmpv_chrom_pos ON variants(chrom_ord, pos)")
        conn.execute("CREATE INDEX idx_cmpv_impact ON variants(impact)")
        conn.execute("CREATE INDEX idx_cmpv_gene ON variants(gene_id_low, gene_name_low)")
        conn.execute("INSERT INTO meta VALUES ('src_sig', ?)", (src_sig,))
        conn.execute("INSERT INTO meta VALUES ('total_all', ?)", (str(total),))
        conn.commit()
    finally:
        conn.close()
    os.replace(tmp_path, db_path)
    return total


def _ensure_variants_sqlite(json_path: str) -> Optional[str]:
    from app.json_stream import iter_json_array_objects

    db_path = os.path.join(os.path.dirname(json_path), "differential_variants.sqlite3")
    try:
        st = os.stat(json_path)
    except OSError:
        return None
    src_sig = f"{st.st_size}:{st.st_mtime_ns}"
    with _get_sqlite_lock(db_path):
        if os.path.isfile(db_path):
            try:
                conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=5)
                try:
                    row = conn.execute("SELECT val FROM meta WHERE key='src_sig'").fetchone()
                    if row and row[0] == src_sig:
                        return db_path
                finally:
                    conn.close()
            except Exception:
                pass
        _write_variants_sqlite(db_path, iter_json_array_objects(json_path), src_sig)
        return db_path


def _build_variants_sql_where(
    chrom: str,
    impact: str,
    diff_type: str,
    var_type: str,
    gene: str,
    search: str,
    extra_gene_ids: Optional[set[str]] = None,
    target_windows: Optional[list[tuple[str, int, int]]] = None,
) -> tuple[str, list[Any]]:
    imp = (impact or "ALL").upper()
    dt = diff_type or "ALL"
    vt = (var_type or "ALL").upper()
    g_exact = (gene or "").strip().lower()
    kw = (search or "").strip().lower()

    clauses: list[str] = []
    params: list[Any] = []
    if chrom and chrom != "ALL":
        clauses.append("chrom = ?")
        params.append(chrom)
    if imp == "CODING":
        clauses.append("impact IN ('HIGH', 'MODERATE')")
    elif imp in ("HIGH", "MODERATE", "LOW", "MODIFIER"):
        clauses.append("impact = ?")
        params.append(imp)
    if dt != "ALL":
        clauses.append("diff_type = ?")
        params.append(dt)
    if vt in ("SNP", "INDEL"):
        clauses.append("var_type = ?")
        params.append(vt)
    if g_exact:
        clauses.append("(gene_id_low = ? OR gene_name_low = ?)")
        params.extend([g_exact, g_exact])
    if kw:
        escaped_kw = kw.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        or_parts: list[str] = ["search_blob LIKE ? ESCAPE '\\'"]
        or_params: list[Any] = [f"%{escaped_kw}%"]
        extra_list = sorted(extra_gene_ids)[:200] if extra_gene_ids else []
        if extra_list:
            placeholders = ",".join("?" for _ in extra_list)
            or_parts.append(f"gene_id_low IN ({placeholders})")
            or_parts.append(f"gene_name_low IN ({placeholders})")
            or_params.extend(extra_list)
            or_params.extend(extra_list)
        if target_windows:
            for tc, ts, te in target_windows[:20]:
                or_parts.append("(chrom = ? AND pos BETWEEN ? AND ?)")
                or_params.extend([tc, ts, te])
        clauses.append("(" + " OR ".join(or_parts) + ")")
        params.extend(or_params)

    where_sql = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    return where_sql, params


def _query_variants_sqlite(
    db_path: str,
    chrom: str,
    impact: str,
    diff_type: str,
    var_type: str,
    gene: str,
    search: str,
    sort_by: str,
    sort_dir: str,
    page: int,
    page_size: int,
    extra_gene_ids: Optional[set[str]] = None,
    target_windows: Optional[list[tuple[str, int, int]]] = None,
) -> dict[str, Any]:
    where_sql, params = _build_variants_sql_where(
        chrom, impact, diff_type, var_type, gene, search,
        extra_gene_ids=extra_gene_ids, target_windows=target_windows,
    )
    dir_sql = "DESC" if (sort_dir or "asc").lower() == "desc" else "ASC"
    if sort_by == "pos":
        order_sql = f"ORDER BY chrom_ord {dir_sql}, pos {dir_sql}"
    elif sort_by == "mat_dp":
        order_sql = f"ORDER BY mat_dp {dir_sql}, id {dir_sql}"
    else:
        order_sql = f"ORDER BY impact_rank {dir_sql}, mat_zyg_rank {dir_sql}, chrom_ord {dir_sql}, pos {dir_sql}"

    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=15)
    try:
        tot_row = conn.execute("SELECT val FROM meta WHERE key='total_all'").fetchone()
        total_all = int(tot_row[0]) if tot_row else 0
        if where_sql:
            total = int(conn.execute(f"SELECT COUNT(*) FROM variants {where_sql}", params).fetchone()[0])
        else:
            total = total_all
        page_size = max(10, min(200, int(page_size)))
        total_pages = max(1, math.ceil(total / page_size))
        page = max(1, min(total_pages, int(page)))
        offset = (page - 1) * page_size
        rows = conn.execute(
            f"SELECT raw_json FROM variants {where_sql} {order_sql} LIMIT ? OFFSET ?",
            [*params, page_size, offset],
        ).fetchall()
        items = [json.loads(r[0]) for r in rows]
        return {
            "total": total,
            "total_all": total_all,
            "page": page,
            "page_size": page_size,
            "total_pages": total_pages,
            "items": items,
        }
    finally:
        conn.close()


def _iter_variants_sqlite(
    db_path: str,
    chrom: str,
    impact: str,
    diff_type: str,
    var_type: str,
    gene: str,
    search: str,
    extra_gene_ids: Optional[set[str]] = None,
    target_windows: Optional[list[tuple[str, int, int]]] = None,
):
    where_sql, params = _build_variants_sql_where(
        chrom, impact, diff_type, var_type, gene, search,
        extra_gene_ids=extra_gene_ids, target_windows=target_windows,
    )
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=30)
    try:
        cur = conn.execute(f"SELECT raw_json FROM variants {where_sql} ORDER BY id ASC", params)
        while True:
            rows = cur.fetchmany(1000)
            if not rows:
                break
            for (raw,) in rows:
                yield json.loads(raw)
    finally:
        conn.close()


def _annotate_variant_items_with_pheno(items: list[dict[str, Any]], ph_lookup: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    if not items or not ph_lookup:
        return items
    enriched: list[dict[str, Any]] = []
    for v in items:
        if isinstance(v, dict):
            ph = _lookup_pheno_for_gene(ph_lookup, str(v.get("gene_id") or ""), str(v.get("gene_name") or ""))
            if ph and ph.get("symbol"):
                nv = dict(v)
                nv["pheno_symbol"] = str(ph.get("symbol") or "")
                tier = str(ph.get("best_tier") or ph.get("correlation_tier") or "")
                if tier:
                    nv["pheno_tier"] = tier
                enriched.append(nv)
                continue
        enriched.append(v)
    return enriched


def query_compare_variants(
    out_dir: str,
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
) -> dict[str, Any]:
    path = os.path.join(out_dir, "compare", "differential_variants.json")
    if not os.path.isfile(path):
        return {"total": 0, "page": 1, "page_size": page_size, "total_pages": 1, "items": []}
    kw_clean = (search or "").strip().lower()
    ph_lookup = _load_compare_pheno_lookup(out_dir)
    extra_gids: set[str] = set()
    target_wins: list[tuple[str, int, int]] = []
    if kw_clean:
        extra_gids = _matching_gene_ids_from_pheno(ph_lookup, kw_clean)
        target_wins = _matching_editing_target_windows(_load_compare_editing_targets(out_dir), kw_clean)
    if os.path.getsize(path) > 2 * 1024 * 1024:
        db_path = _ensure_variants_sqlite(path)
        if db_path:
            res_sq = _query_variants_sqlite(
                db_path, chrom, impact, diff_type, var_type, gene, search, sort_by, sort_dir, page, page_size,
                extra_gene_ids=extra_gids, target_windows=target_wins,
            )
            res_sq["items"] = _annotate_variant_items_with_pheno(res_sq.get("items") or [], ph_lookup)
            return res_sq
    variants = load_json(path)

    filtered = _filter_variants_list(
        variants, chrom, impact, diff_type, var_type, gene, search,
        extra_gene_ids=extra_gids, target_windows=target_wins,
    )
    rev = (sort_dir or "asc").lower() == "desc"
    if sort_by == "pos":
        filtered.sort(key=lambda v: (_chrom_sort_key(v.get("chrom", "")), v.get("pos", 0)), reverse=rev)
    elif sort_by == "mat_dp":
        filtered.sort(key=lambda v: _safe_int(v.get("mat_dp"), 0), reverse=rev)
    else:
        filtered.sort(
            key=lambda v: (
                IMPACT_ORDER.get(v.get("impact", ""), 4),
                0 if v.get("mat_zyg") == "hom" else 1,
                _chrom_sort_key(v.get("chrom", "")),
                v.get("pos", 0),
            ),
            reverse=rev,
        )

    total = len(filtered)
    page_size = max(10, min(200, int(page_size)))
    total_pages = max(1, math.ceil(total / page_size))
    page = max(1, min(total_pages, int(page)))
    start = (page - 1) * page_size
    page_items = _annotate_variant_items_with_pheno(filtered[start:start + page_size], ph_lookup)
    return {
        "total": total,
        "total_all": len(variants),
        "page": page,
        "page_size": page_size,
        "total_pages": total_pages,
        "items": page_items,
    }


def stream_compare_variants_csv(
    out_dir: str,
    chrom: str = "ALL",
    impact: str = "ALL",
    diff_type: str = "ALL",
    var_type: str = "ALL",
    gene: str = "",
    search: str = "",
):
    path = os.path.join(out_dir, "compare", "differential_variants.json")
    kw_clean = (search or "").strip().lower()
    ph_lookup = _load_compare_pheno_lookup(out_dir) if kw_clean else {}
    extra_gids = _matching_gene_ids_from_pheno(ph_lookup, kw_clean) if kw_clean else set()
    target_wins = _matching_editing_target_windows(_load_compare_editing_targets(out_dir), kw_clean) if kw_clean else []
    if os.path.isfile(path) and os.path.getsize(path) > 2 * 1024 * 1024:
        db_path = _ensure_variants_sqlite(path)
        if db_path:
            filtered = _iter_variants_sqlite(
                db_path, chrom, impact, diff_type, var_type, gene, search,
                extra_gene_ids=extra_gids, target_windows=target_wins,
            )
        else:
            filtered = _iter_filtered_variants_list(
                load_json(path), chrom, impact, diff_type, var_type, gene, search,
                extra_gene_ids=extra_gids, target_windows=target_wins,
            )
    else:
        variants = load_json(path) if os.path.isfile(path) else []
        filtered = _iter_filtered_variants_list(
            variants, chrom, impact, diff_type, var_type, gene, search,
            extra_gene_ids=extra_gids, target_windows=target_wins,
        )
    headers = [
        "chrom", "pos", "ref", "alt", "var_type", "qual",
        "wt_gt", "wt_dp", "wt_af", "mat_gt", "mat_dp", "mat_af", "mat_zyg",
        "diff_type", "diff_label", "impact", "effect", "effect_zh",
        "gene_id", "gene_name", "transcript_id", "hgvs_c", "hgvs_p", "gene_desc",
    ]
    tag = f"{chrom}_{impact}".replace("/", "_")
    return f"differential_variants_{tag}.csv", csv_chunks(headers, filtered, dict_rows=True)


def export_compare_variants_csv(*args, **kwargs):
    filename, chunks = stream_compare_variants_csv(*args, **kwargs)
    return filename, b"".join(chunks)

