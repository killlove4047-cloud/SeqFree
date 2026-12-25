"""SeqFree 内置植物常用转基因/T-DNA 残留元件库与自定义载体自动注释模块。"""

from __future__ import annotations

from collections import defaultdict
import json
import os
import threading
from typing import Any

_REVCOMP_TABLE = str.maketrans("ACGTNacgtn", "TGCANtgcan")
_CATALOG_LOCK = threading.Lock()
_CATALOG_CACHE: dict[str, Any] | None = None


def _revcomp(seq: str) -> str:
    return (seq or "").upper().translate(_REVCOMP_TABLE)[::-1]


def _catalog_path() -> str:
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "common_transgene_elements.json")


def _load_catalog() -> dict[str, Any]:
    global _CATALOG_CACHE
    with _CATALOG_LOCK:
        if _CATALOG_CACHE is None:
            path = _catalog_path()
            with open(path, "r", encoding="utf-8") as fh:
                _CATALOG_CACHE = json.load(fh)
        return _CATALOG_CACHE


def get_builtin_transgene_elements(include_sequence: bool = False) -> list[dict[str, Any]]:
    """返回内置 46 种常用植物转基因/T-DNA 残留元件元数据列表。"""
    items = _load_catalog().get("elements") or []
    if include_sequence:
        return [dict(item) for item in items]
    return [{k: v for k, v in item.items() if k != "sequence"} for item in items]


def get_builtin_transgene_seqs() -> dict[str, str]:
    """返回 {element_id: sequence} 字典，供比对建库与序列级残留筛查。"""
    items = _load_catalog().get("elements") or []
    return {str(item["id"]): str(item["sequence"]).upper() for item in items if item.get("id") and item.get("sequence")}


def get_transgene_element_map() -> dict[str, dict[str, Any]]:
    """返回 {element_id: metadata_dict} 字典（不含 sequence 字段）。"""
    return {str(item["id"]): item for item in get_builtin_transgene_elements(include_sequence=False)}


def render_builtin_tdna_fasta_text() -> str:
    """将内置常用转基因/T-DNA 元件库渲染为 80 列折行的 FASTA 文本。"""
    lines: list[str] = []
    for item in get_builtin_transgene_elements(include_sequence=True):
        hdr = (
            f">{item['id']} | {item['name_en']} | {item['category']} "
            f"| {item['region_type']} | {item['accession']}"
        )
        lines.append(hdr)
        seq = str(item.get("sequence") or "").upper()
        for i in range(0, len(seq), 80):
            lines.append(seq[i : i + 80])
    return "\n".join(lines) + "\n"


def write_builtin_tdna_fasta(out_path: str) -> str:
    """将内置转基因/T-DNA 元件库写入指定 FASTA 文件路径。"""
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    with open(out_path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(render_builtin_tdna_fasta_text())
    return out_path


def _find_kmer_span(
    contig_seq: str,
    elem_seq: str,
    k: int,
    step: int = 4,
) -> tuple[int, int, int] | None:
    """利用共线 k-mer 对角线聚类在载体序列上定位目标元件的 (start_0, end_0, matched_bp)。"""
    n_c = len(contig_seq)
    n_e = len(elem_seq)
    if n_c < k or n_e < k:
        return None

    kmer_pos: dict[str, list[int]] = defaultdict(list)
    for pos in range(0, n_c - k + 1):
        kmer_pos[contig_seq[pos : pos + k]].append(pos)

    diag_hits: dict[int, list[tuple[int, int]]] = defaultdict(list)
    for e_pos in range(0, n_e - k + 1, step):
        km = elem_seq[e_pos : e_pos + k]
        c_hits = kmer_pos.get(km)
        if not c_hits:
            continue
        for c_pos in c_hits:
            diag = c_pos - e_pos
            diag_hits[diag].append((c_pos, e_pos))

    if not diag_hits:
        return None

    # 合并邻近对角线（允许小幅 InDel 偏移 <= 6 bp）并选出覆盖最长的簇
    sorted_diags = sorted(diag_hits.keys())
    clusters: list[list[tuple[int, int]]] = []
    cur_diag = sorted_diags[0]
    cur_pts: list[tuple[int, int]] = list(diag_hits[cur_diag])
    for d in sorted_diags[1:]:
        if d - cur_diag <= 6:
            cur_pts.extend(diag_hits[d])
            cur_diag = d
        else:
            clusters.append(cur_pts)
            cur_diag = d
            cur_pts = list(diag_hits[d])
    clusters.append(cur_pts)

    best: tuple[int, int, int] | None = None
    best_span = 0
    for pts in clusters:
        c_min = min(p[0] for p in pts)
        c_max = max(p[0] for p in pts) + k
        e_min = min(p[1] for p in pts)
        e_max = max(p[1] for p in pts) + k
        # 按元件首尾外推并裁剪到 contig 边界
        est_start = max(0, c_min - e_min)
        est_end = min(n_c, c_max + (n_e - e_max))
        matched_bp = min(n_e, e_max - e_min + min(c_min - est_start, e_min) + min(est_end - c_max, n_e - e_max))
        # 以命中点数与覆盖长度共同评估真实匹配度
        covered_kmer_bp = min(n_e, len({p[1] for p in pts}) * step + k)
        effective_bp = max(covered_kmer_bp, min(matched_bp, c_max - c_min))
        if effective_bp > best_span:
            best_span = effective_bp
            best = (est_start, est_end, effective_bp)
    return best


def annotate_custom_vector_seqs(vec_seqs: dict[str, str], k: int = 21) -> list[dict[str, Any]]:
    """在用户上传的自定义载体 FASTA 正负链上自动识别并注释内置转基因/T-DNA 元件。"""
    if not vec_seqs:
        return []
    elements = get_builtin_transgene_elements(include_sequence=True)
    annotations: list[dict[str, Any]] = []

    for contig, raw_seq in vec_seqs.items():
        c_seq = (raw_seq or "").upper()
        c_len = len(c_seq)
        if not c_len:
            continue

        for item in elements:
            e_seq = str(item.get("sequence") or "").upper()
            e_len = len(e_seq)
            if not e_len:
                continue

            best_hit: tuple[int, int, str, int] | None = None
            if e_len < 100:
                # 短元件（如 80 bp gRNA scaffold）直接精确子串匹配正负链
                idx_f = c_seq.find(e_seq)
                if idx_f >= 0:
                    best_hit = (idx_f + 1, idx_f + e_len, "+", e_len)
                else:
                    rc_e = _revcomp(e_seq)
                    idx_r = c_seq.find(rc_e)
                    if idx_r >= 0:
                        best_hit = (idx_r + 1, idx_r + e_len, "-", e_len)
            else:
                min_req = min(120, int(0.6 * e_len))
                hit_f = _find_kmer_span(c_seq, e_seq, k=k)
                if hit_f and hit_f[2] >= min_req:
                    best_hit = (hit_f[0] + 1, hit_f[1], "+", hit_f[2])
                rc_e = _revcomp(e_seq)
                hit_r = _find_kmer_span(c_seq, rc_e, k=k)
                if hit_r and hit_r[2] >= min_req:
                    if best_hit is None or hit_r[2] > best_hit[3]:
                        best_hit = (hit_r[0] + 1, hit_r[1], "-", hit_r[2])

            if best_hit is None:
                continue

            start1, end1, strand, matched_bp = best_hit
            cov_pct = round(min(100.0, 100.0 * matched_bp / e_len), 1)
            annotations.append(
                {
                    "element_id": item["id"],
                    "name_zh": item["name_zh"],
                    "name_en": item["name_en"],
                    "category": item["category"],
                    "category_zh": item["category_zh"],
                    "category_en": item["category_en"],
                    "region_type": item["region_type"],
                    "region_type_zh": item["region_type_zh"],
                    "region_type_en": item["region_type_en"],
                    "risk_level": item["risk_level"],
                    "accession": item["accession"],
                    "source_vector": item["source_vector"],
                    "annotation_zh": item["annotation_zh"],
                    "annotation_en": item["annotation_en"],
                    "contig": contig,
                    "start": start1,
                    "end": end1,
                    "strand": strand,
                    "matched_bp": int(matched_bp),
                    "length_bp": e_len,
                    "coverage_of_element_pct": cov_pct,
                }
            )

    annotations.sort(key=lambda x: (str(x["contig"]), int(x["start"]), -float(x["coverage_of_element_pct"])))
    return annotations
