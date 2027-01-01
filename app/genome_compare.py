"""双组装基因组序列差异比对引擎（WSL2 minimap2 + 纯 Python 原生双引擎）。

支持直接比较两个已组装好的品种基因组 FASTA（.fa/.fasta/.fna/.gz），
自动处理不同染色体命名、反向互补序列、1-to-1 主共线性去重，
输出标准双样本 VCF（compare/genome_diff.vcf.gz）、比对统计（compare/genome_alignment_stats.json）
以及大片段结构变异表（compare/structural_variants.tsv），无缝衔接下游基因注释与表型关联分析。
"""

from __future__ import annotations

from bisect import bisect_left
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
import csv
import difflib
import gc
import gzip
import json
import os
import shlex
import subprocess
import sys
import threading
from typing import Any, Callable, Optional

import numpy as np

from app.vcf_utils import open_text_auto

_VALID_BASES = frozenset("ACGT")
_REVCOMP_TABLE = str.maketrans("ACGTNacgtn", "TGCANtgcan")
_BASE_LUT = np.full(256, 4, dtype=np.uint8)
for _ch, _val in ((b"A", 0), (b"a", 0), (b"C", 1), (b"c", 1), (b"G", 2), (b"g", 2), (b"T", 3), (b"t", 3)):
    _BASE_LUT[_ch[0]] = _val


def _revcomp(seq: str) -> str:
    return seq.translate(_REVCOMP_TABLE)[::-1]


def _read_fasta_contigs(fasta_path: str) -> tuple[list[str], dict[str, str]]:
    """流式读取 FASTA（支持 .gz），返回 (有序 contig 列表, {contig_id: 大写序列})。"""
    order: list[str] = []
    seqs: dict[str, str] = {}
    cur_id: Optional[str] = None
    chunks: list[str] = []
    with open_text_auto(fasta_path, "rt") as fh:
        for raw in fh:
            line = raw.strip()
            if not line:
                continue
            if line.startswith(">"):
                if cur_id is not None:
                    seqs[cur_id] = "".join(chunks).upper()
                cid = line[1:].strip().split()[0]
                if cid:
                    cur_id = cid
                    if cur_id not in seqs:
                        order.append(cur_id)
                    chunks = []
                else:
                    cur_id = None
                    chunks = []
            elif cur_id is not None:
                chunks.append(line)
        if cur_id is not None:
            seqs[cur_id] = "".join(chunks).upper()
    return order, seqs


def inspect_fasta_summary(fasta_path: str) -> dict[str, Any]:
    """流式统计参考/组装基因组 FASTA 的长度、contig 数量与各序列长度。"""
    clean = os.path.abspath((fasta_path or "").strip().strip('"').strip("'"))
    if not clean or not os.path.isfile(clean):
        raise FileNotFoundError(f"找不到基因组 FASTA 文件：{fasta_path}")

    contig_lengths: dict[str, int] = {}
    contig_order: list[str] = []
    cur_id: Optional[str] = None
    cur_len = 0

    with open_text_auto(clean, "rt") as fh:
        for raw in fh:
            line = raw.strip()
            if not line:
                continue
            if line.startswith(">"):
                if cur_id is not None:
                    contig_lengths[cur_id] = cur_len
                cid = line[1:].strip().split()[0]
                cur_id = cid if cid else None
                if cur_id and cur_id not in contig_lengths:
                    contig_order.append(cur_id)
                cur_len = 0
            elif cur_id is not None:
                cur_len += len(line)
        if cur_id is not None:
            contig_lengths[cur_id] = cur_len

    total_bp = sum(contig_lengths.values())
    max_contig_bp = max(contig_lengths.values()) if contig_lengths else 0
    return {
        "path": clean,
        "name": os.path.basename(clean),
        "size_bytes": os.path.getsize(clean),
        "total_bp": total_bp,
        "n_contigs": len(contig_order),
        "max_contig_bp": max_contig_bp,
        "contig_order": contig_order,
        "contig_lengths": contig_lengths,
    }


def _intervals_overlap_len(intervals: list[tuple[int, int]], start: int, end: int) -> int:
    """计算 [start, end) 与已有有序/无序区间列表的重叠总碱基数。"""
    if start >= end or not intervals:
        return 0
    ov = 0
    for s, e in intervals:
        lo = max(start, s)
        hi = min(end, e)
        if hi > lo:
            ov += hi - lo
    return ov


def _add_covered_interval(intervals: list[tuple[int, int]], start: int, end: int) -> None:
    if start < end:
        intervals.append((start, end))


def _pos_in_intervals(intervals: list[tuple[int, int]], pos0: int) -> bool:
    for s, e in intervals:
        if s <= pos0 < e:
            return True
    return False


def _parse_cs_ops(cs_str: str) -> list[tuple[str, str]]:
    """解析 minimap2 cs:Z: 字符串（同时兼容 --cs=long 与 --cs=short）。"""
    ops: list[tuple[str, str]] = []
    n = len(cs_str)
    i = 0
    while i < n:
        ch = cs_str[i]
        if ch in ("=", "+", "-", "~"):
            j = i + 1
            while j < n and cs_str[j] not in ("=", "*", "+", "-", ":", "~"):
                j += 1
            ops.append((ch, cs_str[i + 1 : j]))
            i = j
        elif ch == ":":
            j = i + 1
            while j < n and cs_str[j].isdigit():
                j += 1
            ops.append((":", cs_str[i + 1 : j]))
            i = j
        elif ch == "*":
            ops.append(("*", cs_str[i + 1 : i + 3]))
            i += 3
        else:
            i += 1
    return ops


def parse_paf_cs_to_variants(
    paf_path: str,
    ref_lengths: dict[str, int],
    min_mapq: int = 20,
    min_block_len: int = 1000,
    max_indel_len: int = 1000,
    ref_seqs: Optional[dict[str, str]] = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    """解析 minimap2 PAF (含 cs:Z: 标签)，执行 1-to-1 主共线性去重并提取 SNP / InDel / SV。"""
    blocks: list[dict[str, Any]] = []
    with open_text_auto(paf_path, "rt") as fh:
        for raw in fh:
            line = raw.rstrip("\r\n")
            if not line or line.startswith("#"):
                continue
            cols = line.split("\t")
            if len(cols) < 12:
                continue
            qname = cols[0]
            qlen = int(cols[1])
            qstart = int(cols[2])
            qend = int(cols[3])
            strand = cols[4]
            tname = cols[5]
            tlen = int(cols[6])
            tstart = int(cols[7])
            tend = int(cols[8])
            nmatch = int(cols[9])
            alen = int(cols[10])
            mapq = int(cols[11])

            tp_val = ""
            cs_val = ""
            for tag in cols[12:]:
                if tag.startswith("tp:A:"):
                    tp_val = tag[5:]
                elif tag.startswith("cs:Z:"):
                    cs_val = tag[5:]
            if tp_val == "S":
                continue
            if not cs_val:
                continue
            contig_len = tlen if tlen > 0 else ref_lengths.get(tname, min_block_len)
            contig_min_block = min(min_block_len, max(50, contig_len // 2)) if min_block_len > 0 else 0
            if mapq < min_mapq or alen < contig_min_block:
                continue

            blocks.append({
                "qname": qname,
                "qlen": qlen,
                "qstart": qstart,
                "qend": qend,
                "strand": strand,
                "tname": tname,
                "tlen": tlen,
                "tstart": tstart,
                "tend": tend,
                "nmatch": nmatch,
                "alen": alen,
                "mapq": mapq,
                "cs": cs_val,
            })

    # 按比对块长度与 MAPQ 从高到低排序，优先保留最长主共线性块
    blocks.sort(key=lambda b: (b["alen"], b["mapq"], b["nmatch"]), reverse=True)

    covered_ref: dict[str, list[tuple[int, int]]] = defaultdict(list)
    accepted_blocks: list[dict[str, Any]] = []
    variants_map: dict[tuple[str, int, str, str], dict[str, Any]] = {}
    sv_records: list[dict[str, Any]] = []
    total_aligned_bp = 0
    total_matched_bp = 0
    chrom_pair_bp: Counter = Counter()

    for blk in blocks:
        tname = blk["tname"]
        tstart = blk["tstart"]
        tend = blk["tend"]
        span_len = max(1, tend - tstart)
        ov = _intervals_overlap_len(covered_ref[tname], tstart, tend)
        if ov > 0.5 * span_len:
            continue

        prior_intervals = list(covered_ref[tname])
        _add_covered_interval(covered_ref[tname], tstart, tend)
        accepted_blocks.append(blk)
        total_aligned_bp += blk["alen"]
        total_matched_bp += blk["nmatch"]
        chrom_pair_bp[(tname, blk["qname"], blk["strand"])] += span_len

        tpos = tstart
        qpos = blk["qstart"] if blk["strand"] == "+" else blk["qend"]
        q_step = 1 if blk["strand"] == "+" else -1
        prev_ref_base = ""
        if ref_seqs and tname in ref_seqs and tpos > 0:
            prev_ref_base = ref_seqs[tname][tpos - 1].upper()

        for op, val in _parse_cs_ops(blk["cs"]):
            if op == "=":
                ln = len(val)
                if ln > 0:
                    prev_ref_base = val[-1].upper()
                    tpos += ln
                    qpos += q_step * ln
            elif op == ":":
                ln = int(val) if val else 0
                if ln > 0:
                    tpos += ln
                    qpos += q_step * ln
                    if ref_seqs and tname in ref_seqs and 0 < tpos <= len(ref_seqs[tname]):
                        prev_ref_base = ref_seqs[tname][tpos - 1].upper()
                    else:
                        prev_ref_base = ""
            elif op == "*":
                if len(val) == 2:
                    r_b = val[0].upper()
                    q_b = val[1].upper()
                    if (
                        r_b in _VALID_BASES
                        and q_b in _VALID_BASES
                        and r_b != q_b
                        and not _pos_in_intervals(prior_intervals, tpos)
                    ):
                        pos1 = tpos + 1
                        key = (tname, pos1, r_b, q_b)
                        if key not in variants_map:
                            variants_map[key] = {
                                "chrom": tname,
                                "pos": pos1,
                                "ref": r_b,
                                "alt": q_b,
                                "qchrom": blk["qname"],
                                "qpos": qpos + 1 if blk["strand"] == "+" else qpos,
                                "qstrand": blk["strand"],
                                "mapq": blk["mapq"],
                                "svlen": 0,
                            }
                    prev_ref_base = r_b
                tpos += 1
                qpos += q_step
            elif op == "+":
                ins_seq = val.upper()
                ins_len = len(ins_seq)
                if ins_len > 0 and not _pos_in_intervals(prior_intervals, max(0, tpos - 1)):
                    if ins_len <= max_indel_len:
                        anchor = prev_ref_base
                        if (not anchor or anchor not in _VALID_BASES) and ref_seqs and tname in ref_seqs and tpos >= 1:
                            anchor = ref_seqs[tname][tpos - 1].upper()
                        if anchor in _VALID_BASES and tpos >= 1 and all(c in _VALID_BASES for c in ins_seq):
                            pos1 = tpos
                            ref_a = anchor
                            alt_a = anchor + ins_seq
                            key = (tname, pos1, ref_a, alt_a)
                            if key not in variants_map:
                                variants_map[key] = {
                                    "chrom": tname,
                                    "pos": pos1,
                                    "ref": ref_a,
                                    "alt": alt_a,
                                    "qchrom": blk["qname"],
                                    "qpos": qpos + 1 if blk["strand"] == "+" else qpos,
                                    "qstrand": blk["strand"],
                                    "mapq": blk["mapq"],
                                    "svlen": ins_len,
                                }
                    else:
                        sv_records.append({
                            "chrom": tname,
                            "start": max(1, tpos),
                            "end": max(1, tpos),
                            "sv_type": "SV_INS",
                            "sv_len": ins_len,
                            "qchrom": blk["qname"],
                            "qpos": qpos,
                            "qstrand": blk["strand"],
                            "mapq": blk["mapq"],
                        })
                qpos += q_step * ins_len
            elif op == "-":
                del_seq = val.upper()
                del_len = len(del_seq)
                orig_tpos = tpos
                if del_len > 0 and not _pos_in_intervals(prior_intervals, orig_tpos):
                    if del_len <= max_indel_len:
                        anchor = prev_ref_base
                        if (not anchor or anchor not in _VALID_BASES) and ref_seqs and tname in ref_seqs and orig_tpos >= 1:
                            anchor = ref_seqs[tname][orig_tpos - 1].upper()
                        if anchor in _VALID_BASES and orig_tpos >= 1 and all(c in _VALID_BASES for c in del_seq):
                            pos1 = orig_tpos
                            ref_a = anchor + del_seq
                            alt_a = anchor
                            key = (tname, pos1, ref_a, alt_a)
                            if key not in variants_map:
                                variants_map[key] = {
                                    "chrom": tname,
                                    "pos": pos1,
                                    "ref": ref_a,
                                    "alt": alt_a,
                                    "qchrom": blk["qname"],
                                    "qpos": qpos + 1 if blk["strand"] == "+" else qpos,
                                    "qstrand": blk["strand"],
                                    "mapq": blk["mapq"],
                                    "svlen": -del_len,
                                }
                    else:
                        sv_records.append({
                            "chrom": tname,
                            "start": orig_tpos + 1,
                            "end": orig_tpos + del_len,
                            "sv_type": "SV_DEL",
                            "sv_len": -del_len,
                            "qchrom": blk["qname"],
                            "qpos": qpos,
                            "qstrand": blk["strand"],
                            "mapq": blk["mapq"],
                        })
                tpos += del_len
                if del_len > 0:
                    prev_ref_base = del_seq[-1]
            elif op == "~":
                # 剪接/内含子跳跃格式如 ~gt1200ag（全基因组比对极少出现）
                digits = "".join(c for c in val if c.isdigit())
                if digits:
                    tpos += int(digits)
                    prev_ref_base = ""

    ref_order_map = {cid: idx for idx, cid in enumerate(ref_lengths.keys())}
    variants = sorted(
        variants_map.values(),
        key=lambda v: (ref_order_map.get(v["chrom"], 999999), v["pos"], v["ref"], v["alt"]),
    )
    sv_records.sort(key=lambda s: (ref_order_map.get(s["chrom"], 999999), s["start"]))

    ref_total_bp = sum(ref_lengths.values())
    cov_bases = sum(
        _merged_span(ivs) for ivs in covered_ref.values()
    )
    coverage_pct = round((cov_bases / ref_total_bp * 100.0), 2) if ref_total_bp > 0 else 0.0
    identity_pct = round((total_matched_bp / total_aligned_bp * 100.0), 2) if total_aligned_bp > 0 else 0.0
    n_snps = sum(1 for v in variants if len(v["ref"]) == 1 and len(v["alt"]) == 1)
    n_indels = len(variants) - n_snps

    chrom_pairs = [
        {"ref_chrom": rc, "query_chrom": qc, "strand": st, "aligned_bp": bp}
        for (rc, qc, st), bp in chrom_pair_bp.most_common(40)
    ]

    stats = {
        "ref_total_bp": ref_total_bp,
        "aligned_bp": total_aligned_bp,
        "matched_bp": total_matched_bp,
        "covered_ref_bp": cov_bases,
        "outer_span_ref_bp": cov_bases,
        "coverage_pct": coverage_pct,
        "outer_span_coverage_pct": coverage_pct,
        "unresolved_ref_bp": 0,
        "identity_pct": identity_pct,
        "n_blocks": len(accepted_blocks),
        "n_snps": n_snps,
        "n_indels": n_indels,
        "n_svs": len(sv_records),
        "n_svs_gt1kb": sum(1 for s in sv_records if s.get("sv_type") in ("SV_INS", "SV_DEL") and abs(int(s.get("sv_len") or 0)) > max_indel_len),
        "n_sv_inversions": sum(1 for s in sv_records if s.get("sv_type") == "SV_INV"),
        "n_unresolved_complex": 0,
        "chrom_pairs": chrom_pairs,
    }
    return variants, sv_records, stats


def _merged_span(intervals: list[tuple[int, int]]) -> int:
    if not intervals:
        return 0
    sorted_ivs = sorted(intervals)
    total = 0
    cur_s, cur_e = sorted_ivs[0]
    for s, e in sorted_ivs[1:]:
        if s <= cur_e:
            if e > cur_e:
                cur_e = e
        else:
            total += cur_e - cur_s
            cur_s, cur_e = s, e
    total += cur_e - cur_s
    return total


# ==================== 纯 Python 原生组装比对引擎（零外部依赖） ====================


def _sparse_kmer_set(seq: str, k: int = 17, target_samples: int = 600) -> set[str]:
    n = len(seq)
    if n < k:
        return set()
    stride = max(1, (n - k) // max(1, target_samples))
    out: set[str] = set()
    for i in range(0, n - k + 1, stride):
        km = seq[i : i + k]
        if "N" not in km:
            out.add(km)
    return out


def _sampled_unique_kmers_numpy(
    seq: str,
    k: int = 21,
    mask: int = 0x7F,
    chunk_bp: int = 2_000_000,
) -> tuple[np.ndarray, np.ndarray]:
    """使用低内存 NumPy 迭代倍增法提取序列中的稀疏唯一 k-mer 哈希及 0-based 位置（含 MemoryError 自动降片重试）。"""
    n = len(seq)
    if n < k or k <= 0 or k > 31:
        return np.empty(0, dtype=np.uint64), np.empty(0, dtype=np.int32)

    def _compute_chunk_kmers(sub: str) -> tuple[Optional[np.ndarray], Optional[np.ndarray]]:
        raw = np.frombuffer(sub.encode("ascii", "replace"), dtype=np.uint8)
        codes = _BASE_LUT[raw]
        m_kmers = len(codes) - k + 1
        if m_kmers <= 0:
            return None, None

        cur_arr = codes.astype(np.uint64)
        cur_val = codes < 4
        del raw, codes

        h: Optional[np.ndarray] = None
        v: Optional[np.ndarray] = None
        step = 1
        tail_offset = k
        shift_bits = 0
        while step <= k:
            if k & step:
                tail_offset -= step
                part_h = cur_arr[tail_offset : tail_offset + m_kmers]
                part_v = cur_val[tail_offset : tail_offset + m_kmers]
                if h is None:
                    h = part_h.copy() if shift_bits == 0 else (part_h << np.uint64(shift_bits))
                    v = part_v.copy()
                else:
                    h |= (part_h << np.uint64(shift_bits))
                    v &= part_v  # type: ignore[operator]
                shift_bits += 2 * step
            if step * 2 <= k:
                next_arr = (cur_arr[:-step] << np.uint64(2 * step)) | cur_arr[step:]
                next_val = cur_val[:-step] & cur_val[step:]
                cur_arr, cur_val = next_arr, next_val
            step *= 2
        del cur_arr, cur_val

        if h is None or v is None:
            return None, None
        if mask > 0:
            keep = v & ((h & np.uint64(mask)) == 0)
        else:
            keep = v
        if not np.any(keep):
            return None, None
        return h[keep], np.nonzero(keep)[0].astype(np.int32)

    hash_chunks: list[np.ndarray] = []
    pos_chunks: list[np.ndarray] = []
    eff_chunk = max(k + 1024, int(chunk_bp))
    start = 0
    while start < n:
        end = min(n, start + eff_chunk)
        sub = seq[start:end]
        if len(sub) >= k:
            try:
                hk, pk = _compute_chunk_kmers(sub)
            except MemoryError:
                gc.collect()
                if eff_chunk <= max(k + 1024, 250_000):
                    raise
                eff_chunk = max(k + 1024, eff_chunk // 4)
                continue
            if hk is not None and pk is not None:
                hash_chunks.append(hk)
                pos_chunks.append(pk + start)

        if end >= n:
            break
        start = end - (k - 1)

    if not hash_chunks:
        return np.empty(0, dtype=np.uint64), np.empty(0, dtype=np.int32)

    all_h = np.concatenate(hash_chunks) if len(hash_chunks) > 1 else hash_chunks[0]
    all_p = np.concatenate(pos_chunks) if len(pos_chunks) > 1 else pos_chunks[0]
    if all_h.size == 0:
        return np.empty(0, dtype=np.uint64), np.empty(0, dtype=np.int32)

    order = np.argsort(all_h, kind="mergesort")
    sh = all_h[order]
    sp = all_p[order]

    diff_prev = np.empty(sh.size, dtype=bool)
    diff_prev[0] = True
    diff_prev[1:] = sh[1:] != sh[:-1]
    diff_next = np.empty(sh.size, dtype=bool)
    diff_next[-1] = True
    diff_next[:-1] = sh[:-1] != sh[1:]
    uniq = diff_prev & diff_next
    return sh[uniq], sp[uniq]


def _unique_kmer_positions(seq: str, k: int, stride: int = 1) -> dict[str, int]:
    """构建序列中仅出现一次的 k-mer 位置字典（用于高精度共线性锚点）。"""
    counts: dict[str, int] = {}
    n = len(seq)
    for i in range(0, n - k + 1, stride):
        km = seq[i : i + k]
        if "N" in km:
            continue
        if km in counts:
            counts[km] = -1
        else:
            counts[km] = i
    return {km: pos for km, pos in counts.items() if pos >= 0}


def _lis_anchor_chain(pairs: list[tuple[int, int]]) -> list[tuple[int, int]]:
    """对按 r_pos 升序排列的 (r_pos, q_pos) 提取最长严格递增子序列共线性链。"""
    if not pairs:
        return []
    pairs.sort(key=lambda x: (x[0], x[1]))
    tails_q: list[int] = []
    tails_idx: list[int] = []
    prev = [-1] * len(pairs)

    for idx, (_rp, qp) in enumerate(pairs):
        pos = bisect_left(tails_q, qp)
        if pos == len(tails_q):
            tails_q.append(qp)
            tails_idx.append(idx)
        else:
            tails_q[pos] = qp
            tails_idx[pos] = idx
        if pos > 0:
            prev[idx] = tails_idx[pos - 1]

    chain: list[tuple[int, int]] = []
    cur = tails_idx[-1]
    while cur != -1:
        chain.append(pairs[cur])
        cur = prev[cur]
    chain.reverse()
    return chain


def _left_normalize_indel(
    ref_seq: str,
    pos1: int,
    ref_allele: str,
    alt_allele: str,
) -> tuple[int, str, str]:
    """按 Tan et al. (2015) 标准对 InDel 进行最简左对齐（left-alignment & parsimony）。"""
    if len(ref_allele) == 1 and len(alt_allele) == 1:
        return pos1, ref_allele, alt_allele
    p = int(pos1)
    r = ref_allele
    a = alt_allele
    n_seq = len(ref_seq)
    if p < 1 or p > n_seq:
        return p, r, a
    # 1. 反复裁剪右侧相同碱基；若任一等位基因将变空且前面有碱基可借，则向左扩展 1 bp
    while r and a and r[-1] == a[-1]:
        if len(r) == 1 or len(a) == 1:
            if p <= 1:
                break
            prev_base = ref_seq[p - 2]
            if prev_base not in _VALID_BASES:
                break
            p -= 1
            r = prev_base + r[:-1]
            a = prev_base + a[:-1]
        else:
            r = r[:-1]
            a = a[:-1]
    # 2. 裁剪冗余左侧前缀（保留至少 1 bp 锚定碱基）
    while len(r) >= 2 and len(a) >= 2 and r[0] == a[0]:
        r = r[1:]
        a = a[1:]
        p += 1
    return p, r, a


def _emit_span_diffs(
    r_seq: str,
    q_seq: str,
    r_start: int,
    r_end: int,
    q_start: int,
    q_end: int,
    tname: str,
    qname: str,
    strand: str,
    q_full_len: int,
    max_indel_len: int,
    prior_intervals: list[tuple[int, int]],
    variants_map: dict[tuple[str, int, str, str], dict[str, Any]],
    sv_records: list[dict[str, Any]],
    allow_refine: bool = True,
) -> tuple[int, int]:
    """比对两个共线性锚点之间的局部区间，返回 (aligned_bp, matched_bp)。"""
    r_sub = r_seq[r_start:r_end]
    q_sub = q_seq[q_start:q_end]
    r_len = len(r_sub)
    q_len = len(q_sub)

    if r_sub == q_sub:
        return r_len, r_len

    def _to_qpos1(q_oriented_idx0: int) -> int:
        if strand == "+":
            return q_oriented_idx0 + 1
        return max(1, q_full_len - q_oriented_idx0)

    # 先裁剪公共前后缀，将局部差异压缩到最小核心区间
    min_len = min(r_len, q_len)
    pref = 0
    while pref + 64 <= min_len and r_sub[pref : pref + 64] == q_sub[pref : pref + 64]:
        pref += 64
    while pref < min_len and r_sub[pref] == q_sub[pref]:
        pref += 1

    suff = 0
    rem = min_len - pref
    while suff + 64 <= rem and r_sub[r_len - suff - 64 : r_len - suff] == q_sub[q_len - suff - 64 : q_len - suff]:
        suff += 64
    while suff < rem and r_sub[r_len - 1 - suff] == q_sub[q_len - 1 - suff]:
        suff += 1

    trim_bp = pref + suff
    r_core = r_sub[pref : r_len - suff]
    q_core = q_sub[pref : q_len - suff]
    rc_len = len(r_core)
    qc_len = len(q_core)

    # 快路径 1：单碱基 SNP
    if rc_len == 1 and qc_len == 1:
        rb = r_core
        qb = q_core
        if rb != qb and rb in _VALID_BASES and qb in _VALID_BASES:
            tpos0 = r_start + pref
            if not _pos_in_intervals(prior_intervals, tpos0):
                pos1 = tpos0 + 1
                key = (tname, pos1, rb, qb)
                if key not in variants_map:
                    variants_map[key] = {
                        "chrom": tname,
                        "pos": pos1,
                        "ref": rb,
                        "alt": qb,
                        "qchrom": qname,
                        "qpos": _to_qpos1(q_start + pref),
                        "qstrand": strand,
                        "mapq": 60,
                        "svlen": 0,
                    }
        return trim_bp + 1, trim_bp

    # 快路径 2：纯插入 / 纯缺失
    if rc_len == 0 or qc_len == 0:
        tpos0 = r_start + pref
        if rc_len == 0:
            if qc_len <= max_indel_len:
                if tpos0 >= 1 and not _pos_in_intervals(prior_intervals, tpos0 - 1):
                    anchor = r_seq[tpos0 - 1]
                    if anchor in _VALID_BASES and all(c in _VALID_BASES for c in q_core):
                        pos_n, ref_a, alt_a = _left_normalize_indel(r_seq, tpos0, anchor, anchor + q_core)
                        key = (tname, pos_n, ref_a, alt_a)
                        if key not in variants_map:
                            variants_map[key] = {
                                "chrom": tname,
                                "pos": pos_n,
                                "ref": ref_a,
                                "alt": alt_a,
                                "qchrom": qname,
                                "qpos": _to_qpos1(q_start + pref),
                                "qstrand": strand,
                                "mapq": 60,
                                "svlen": qc_len,
                            }
            else:
                sv_records.append({
                    "chrom": tname,
                    "start": tpos0 + 1,
                    "end": tpos0 + 1,
                    "sv_type": "SV_INS",
                    "sv_len": qc_len,
                    "ref_span_bp": 0,
                    "query_span_bp": qc_len,
                    "net_len_diff": qc_len,
                    "qchrom": qname,
                    "qpos": _to_qpos1(q_start + pref),
                    "qstrand": strand,
                    "mapq": 60,
                })
            return trim_bp + qc_len, trim_bp
        else:
            if rc_len <= max_indel_len:
                if tpos0 >= 1 and not _pos_in_intervals(prior_intervals, tpos0 - 1):
                    anchor = r_seq[tpos0 - 1]
                    if anchor in _VALID_BASES and all(c in _VALID_BASES for c in r_core):
                        pos_n, ref_a, alt_a = _left_normalize_indel(r_seq, tpos0, anchor + r_core, anchor)
                        key = (tname, pos_n, ref_a, alt_a)
                        if key not in variants_map:
                            variants_map[key] = {
                                "chrom": tname,
                                "pos": pos_n,
                                "ref": ref_a,
                                "alt": alt_a,
                                "qchrom": qname,
                                "qpos": _to_qpos1(q_start + pref),
                                "qstrand": strand,
                                "mapq": 60,
                                "svlen": -rc_len,
                            }
            else:
                sv_records.append({
                    "chrom": tname,
                    "start": tpos0 + 1,
                    "end": tpos0 + rc_len,
                    "sv_type": "SV_DEL",
                    "sv_len": -rc_len,
                    "ref_span_bp": rc_len,
                    "query_span_bp": 0,
                    "net_len_diff": -rc_len,
                    "qchrom": qname,
                    "qpos": _to_qpos1(q_start + pref),
                    "qstrand": strand,
                    "mapq": 60,
                })
            return trim_bp + rc_len, trim_bp

    # 快路径 3：等长核心区间（纯 SNP）
    if rc_len == qc_len and rc_len > 0:
        mismatches = sum(1 for a, b in zip(r_core, q_core) if a != b)
        if rc_len <= 200 or mismatches <= max(3, int(rc_len * 0.1)):
            for idx, (rb, qb) in enumerate(zip(r_core, q_core)):
                if rb != qb and rb in _VALID_BASES and qb in _VALID_BASES:
                    tpos0 = r_start + pref + idx
                    if not _pos_in_intervals(prior_intervals, tpos0):
                        pos1 = tpos0 + 1
                        key = (tname, pos1, rb, qb)
                        if key not in variants_map:
                            variants_map[key] = {
                                "chrom": tname,
                                "pos": pos1,
                                "ref": rb,
                                "alt": qb,
                                "qchrom": qname,
                                "qpos": _to_qpos1(q_start + pref + idx),
                                "qstrand": strand,
                                "mapq": 60,
                                "svlen": 0,
                            }
            return trim_bp + rc_len, trim_bp + rc_len - mismatches

    # 过大非同源/缺口核心区间：v3.2.0 先检测局部染色体倒位（SV_INV），否则严格区分大片段 INS/DEL 与未解析复杂区间
    if rc_len > 4000 or qc_len > 4000:
        sv_diff = qc_len - rc_len
        if allow_refine and rc_len >= 4000 and qc_len >= 4000 and 0.5 <= (qc_len / float(rc_len)) <= 2.0:
            q_core_rc = _revcomp(q_core)
            inv_k = 19
            inv_mask = 0x1F if max(rc_len, qc_len) >= 50_000 else 0x07
            rh_i, rp_i = _sampled_unique_kmers_numpy(r_core, k=inv_k, mask=inv_mask)
            qh_i, qp_i = _sampled_unique_kmers_numpy(q_core_rc, k=inv_k, mask=inv_mask)
            if len(rh_i) >= 15 and len(qh_i) >= 15:
                _, ir_i, iq_i = np.intersect1d(rh_i, qh_i, assume_unique=True, return_indices=True)
                if len(ir_i) >= 15:
                    inv_pairs = list(zip(rp_i[ir_i].tolist(), qp_i[iq_i].tolist()))
                    inv_lis = _lis_anchor_chain(inv_pairs)
                    inv_chain: list[tuple[int, int]] = []
                    for rp0, qp0 in inv_lis:
                        if not inv_chain or (rp0 >= inv_chain[-1][0] + inv_k and qp0 >= inv_chain[-1][1] + inv_k):
                            inv_chain.append((rp0, qp0))
                    if len(inv_chain) >= 15:
                        inv_span = (inv_chain[-1][0] + inv_k) - inv_chain[0][0]
                        if inv_span >= int(0.30 * rc_len):
                            inv_strand = "-" if strand == "+" else "+"
                            sv_records.append({
                                "chrom": tname,
                                "start": r_start + pref + 1,
                                "end": max(r_start + pref + 1, r_end - suff),
                                "sv_type": "SV_INV",
                                "sv_len": rc_len,
                                "ref_span_bp": rc_len,
                                "query_span_bp": qc_len,
                                "net_len_diff": sv_diff,
                                "qchrom": qname,
                                "qpos": _to_qpos1(q_start + pref),
                                "qstrand": inv_strand,
                                "mapq": 55,
                            })
                            # 沿反向锚点链提取倒位区内部小变异并计入真实碱基比对量
                            inv_aln = 0
                            inv_mat = 0
                            base_r = r_start + pref
                            inv_spans: list[tuple[int, int, int, int]] = []
                            if inv_chain[0][0] <= 2000 and inv_chain[0][1] <= 2000 and (inv_chain[0][0] > 0 or inv_chain[0][1] > 0):
                                inv_spans.append((0, inv_chain[0][0], 0, inv_chain[0][1]))
                            for idx_c, (rp0, qp0) in enumerate(inv_chain):
                                inv_spans.append((rp0, rp0 + inv_k, qp0, qp0 + inv_k))
                                if idx_c + 1 < len(inv_chain):
                                    nrp0, nqp0 = inv_chain[idx_c + 1]
                                    if rp0 + inv_k <= nrp0 and qp0 + inv_k <= nqp0:
                                        inv_spans.append((rp0 + inv_k, nrp0, qp0 + inv_k, nqp0))
                            tr_s = inv_chain[-1][0] + inv_k
                            tq_s = inv_chain[-1][1] + inv_k
                            if (rc_len - tr_s) <= 2000 and (qc_len - tq_s) <= 2000 and (tr_s < rc_len or tq_s < qc_len):
                                inv_spans.append((tr_s, rc_len, tq_s, qc_len))
                            for rs0, re0, qs0, qe0 in inv_spans:
                                if rs0 > re0 or qs0 > qe0:
                                    continue
                                a0, m0 = _emit_span_diffs(
                                    r_seq, q_core_rc, base_r + rs0, base_r + re0, qs0, qe0,
                                    tname, qname, inv_strand, qc_len, max_indel_len,
                                    prior_intervals, variants_map, sv_records, allow_refine=False,
                                )
                                inv_aln += a0
                                inv_mat += m0
                            return trim_bp + inv_aln, trim_bp + inv_mat

        if abs(sv_diff) > max_indel_len:
            sv_type = "SV_INS" if sv_diff > 0 else "SV_DEL"
        else:
            sv_type = "UNRESOLVED_COMPLEX"
        sv_records.append({
            "chrom": tname,
            "start": r_start + pref + 1,
            "end": max(r_start + pref + 1, r_end - suff),
            "sv_type": sv_type,
            "sv_len": sv_diff,
            "ref_span_bp": rc_len,
            "query_span_bp": qc_len,
            "net_len_diff": sv_diff,
            "qchrom": qname,
            "qpos": _to_qpos1(q_start + pref),
            "qstrand": strand,
            "mapq": 50,
        })
        return trim_bp, trim_bp

    # 中等区间（500 ~ 4000 bp）先用局部 13-mer 细分锚点拆小，避免 SequenceMatcher O(N^2) 退化
    if rc_len > 500 or qc_len > 500:
        if allow_refine:
            sub_k = 13
            r_km = _unique_kmer_positions(r_core, k=sub_k, stride=1)
            q_km = _unique_kmer_positions(q_core, k=sub_k, stride=1)
            raw_sub = [(r_km[km], q_km[km]) for km in r_km.keys() & q_km.keys()]
            lis_sub = _lis_anchor_chain(raw_sub)
            sub_chain: list[tuple[int, int]] = []
            for rp0, qp0 in lis_sub:
                if not sub_chain or (rp0 >= sub_chain[-1][0] + sub_k and qp0 >= sub_chain[-1][1] + sub_k):
                    sub_chain.append((rp0, qp0))
            if sub_chain:
                base_r = r_start + pref
                base_q = q_start + pref
                sub_aln = 0
                sub_mat = 0
                prev_r = 0
                prev_q = 0
                for rp0, qp0 in sub_chain:
                    if rp0 > prev_r or qp0 > prev_q:
                        a, m = _emit_span_diffs(
                            r_seq, q_seq,
                            base_r + prev_r, base_r + rp0,
                            base_q + prev_q, base_q + qp0,
                            tname, qname, strand, q_full_len, max_indel_len,
                            prior_intervals, variants_map, sv_records,
                            allow_refine=False,
                        )
                        sub_aln += a
                        sub_mat += m
                    sub_aln += sub_k
                    sub_mat += sub_k
                    prev_r = rp0 + sub_k
                    prev_q = qp0 + sub_k
                if prev_r < rc_len or prev_q < qc_len:
                    a, m = _emit_span_diffs(
                        r_seq, q_seq,
                        base_r + prev_r, base_r + rc_len,
                        base_q + prev_q, base_q + qc_len,
                        tname, qname, strand, q_full_len, max_indel_len,
                        prior_intervals, variants_map, sv_records,
                        allow_refine=False,
                    )
                    sub_aln += a
                    sub_mat += m
                return trim_bp + sub_aln, trim_bp + sub_mat

        sv_diff = qc_len - rc_len
        if abs(sv_diff) > max_indel_len:
            sv_type = "SV_INS" if sv_diff > 0 else "SV_DEL"
        else:
            sv_type = "UNRESOLVED_COMPLEX"
        sv_records.append({
            "chrom": tname,
            "start": r_start + pref + 1,
            "end": max(r_start + pref + 1, r_end - suff),
            "sv_type": sv_type,
            "sv_len": sv_diff,
            "ref_span_bp": rc_len,
            "query_span_bp": qc_len,
            "net_len_diff": sv_diff,
            "qchrom": qname,
            "qpos": _to_qpos1(q_start + pref),
            "qstrand": strand,
            "mapq": 50,
        })
        return trim_bp, trim_bp

    sm = difflib.SequenceMatcher(None, r_core, q_core, autojunk=False)
    aligned = trim_bp
    matched = trim_bp
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        r_frag = r_core[i1:i2]
        q_frag = q_core[j1:j2]
        i1 += pref
        i2 += pref
        j1 += pref
        j2 += pref
        if tag == "equal":
            ln = i2 - i1
            aligned += ln
            matched += ln
        elif tag == "replace":
            r_fl = i2 - i1
            q_fl = j2 - j1
            aligned += max(r_fl, q_fl)
            if r_fl == q_fl:
                for off in range(r_fl):
                    rb = r_frag[off]
                    qb = q_frag[off]
                    if rb != qb and rb in _VALID_BASES and qb in _VALID_BASES:
                        tpos0 = r_start + i1 + off
                        if not _pos_in_intervals(prior_intervals, tpos0):
                            pos1 = tpos0 + 1
                            key = (tname, pos1, rb, qb)
                            if key not in variants_map:
                                variants_map[key] = {
                                    "chrom": tname,
                                    "pos": pos1,
                                    "ref": rb,
                                    "alt": qb,
                                    "qchrom": qname,
                                    "qpos": _to_qpos1(q_start + j1 + off),
                                    "qstrand": strand,
                                    "mapq": 60,
                                    "svlen": 0,
                                }
            else:
                # 复合替换：以左锚定碱基表达 InDel
                tpos0 = r_start + i1
                if tpos0 >= 1 and not _pos_in_intervals(prior_intervals, tpos0 - 1):
                    anchor = r_seq[tpos0 - 1]
                    if anchor in _VALID_BASES and all(c in _VALID_BASES for c in r_frag + q_frag):
                        if max(r_fl, q_fl) <= max_indel_len:
                            pos_n, ref_a, alt_a = _left_normalize_indel(r_seq, tpos0, anchor + r_frag, anchor + q_frag)
                            key = (tname, pos_n, ref_a, alt_a)
                            if key not in variants_map:
                                variants_map[key] = {
                                    "chrom": tname,
                                    "pos": pos_n,
                                    "ref": ref_a,
                                    "alt": alt_a,
                                    "qchrom": qname,
                                    "qpos": _to_qpos1(q_start + j1),
                                    "qstrand": strand,
                                    "mapq": 60,
                                    "svlen": q_fl - r_fl,
                                }
                        else:
                            sv_records.append({
                                "chrom": tname,
                                "start": tpos0 + 1,
                                "end": tpos0 + r_fl,
                                "sv_type": "UNRESOLVED_COMPLEX" if abs(q_fl - r_fl) <= max_indel_len else ("SV_INS" if q_fl > r_fl else "SV_DEL"),
                                "sv_len": q_fl - r_fl,
                                "ref_span_bp": r_fl,
                                "query_span_bp": q_fl,
                                "net_len_diff": q_fl - r_fl,
                                "qchrom": qname,
                                "qpos": _to_qpos1(q_start + j1),
                                "qstrand": strand,
                                "mapq": 55,
                            })
        elif tag == "insert":
            ins_len = j2 - j1
            aligned += ins_len
            tpos0 = r_start + i1
            if tpos0 >= 1 and not _pos_in_intervals(prior_intervals, tpos0 - 1):
                if ins_len <= max_indel_len:
                    anchor = r_seq[tpos0 - 1]
                    if anchor in _VALID_BASES and all(c in _VALID_BASES for c in q_frag):
                        pos_n, ref_a, alt_a = _left_normalize_indel(r_seq, tpos0, anchor, anchor + q_frag)
                        key = (tname, pos_n, ref_a, alt_a)
                        if key not in variants_map:
                            variants_map[key] = {
                                "chrom": tname,
                                "pos": pos_n,
                                "ref": ref_a,
                                "alt": alt_a,
                                "qchrom": qname,
                                "qpos": _to_qpos1(q_start + j1),
                                "qstrand": strand,
                                "mapq": 60,
                                "svlen": ins_len,
                            }
                else:
                    sv_records.append({
                        "chrom": tname,
                        "start": tpos0,
                        "end": tpos0,
                        "sv_type": "SV_INS",
                        "sv_len": ins_len,
                        "ref_span_bp": 0,
                        "query_span_bp": ins_len,
                        "net_len_diff": ins_len,
                        "qchrom": qname,
                        "qpos": _to_qpos1(q_start + j1),
                        "qstrand": strand,
                        "mapq": 60,
                    })
        elif tag == "delete":
            del_len = i2 - i1
            aligned += del_len
            tpos0 = r_start + i1
            if tpos0 >= 1 and not _pos_in_intervals(prior_intervals, tpos0):
                if del_len <= max_indel_len:
                    anchor = r_seq[tpos0 - 1]
                    if anchor in _VALID_BASES and all(c in _VALID_BASES for c in r_frag):
                        pos_n, ref_a, alt_a = _left_normalize_indel(r_seq, tpos0, anchor + r_frag, anchor)
                        key = (tname, pos_n, ref_a, alt_a)
                        if key not in variants_map:
                            variants_map[key] = {
                                "chrom": tname,
                                "pos": pos_n,
                                "ref": ref_a,
                                "alt": alt_a,
                                "qchrom": qname,
                                "qpos": _to_qpos1(q_start + j1),
                                "qstrand": strand,
                                "mapq": 60,
                                "svlen": -del_len,
                            }
                else:
                    sv_records.append({
                        "chrom": tname,
                        "start": tpos0 + 1,
                        "end": tpos0 + del_len,
                        "sv_type": "SV_DEL",
                        "sv_len": -del_len,
                        "ref_span_bp": del_len,
                        "query_span_bp": 0,
                        "net_len_diff": -del_len,
                        "qchrom": qname,
                        "qpos": _to_qpos1(q_start + j1),
                        "qstrand": strand,
                        "mapq": 60,
                    })
    return aligned, matched


def _align_genomes_python_native(
    ref_fasta: str,
    query_fasta: str,
    preset: str = "asm5",
    max_indel_len: int = 1000,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    """纯 Python + NumPy 原生双基因组比对与差异检出引擎（零外部依赖，兼容不同染色体名与反向互补）。"""
    ref_order, ref_seqs = _read_fasta_contigs(ref_fasta)
    qry_order, qry_seqs = _read_fasta_contigs(query_fasta)
    ref_lengths = {c: len(ref_seqs[c]) for c in ref_order}
    ref_total_bp = sum(ref_lengths.values())
    qry_total_bp = sum(len(s) for s in qry_seqs.values())

    # 大型基因组：若 ≥1 Mb 主染色体已占全基因组 ≥70%，则自动跳过碎片 scaffold，避免上万条未挂载碎片拖慢全库
    min_contig_len = 1000 if ref_total_bp > 10_000_000 else 30
    active_ref_order = [rc for rc in ref_order if len(ref_seqs[rc]) >= min_contig_len] or ref_order
    active_qry_order = [qc for qc in qry_order if len(qry_seqs[qc]) >= min_contig_len] or qry_order
    if max(ref_total_bp, qry_total_bp) > 50_000_000:
        ref_big_bp = sum(len(ref_seqs[c]) for c in ref_order if len(ref_seqs[c]) >= 1_000_000)
        if ref_big_bp >= 0.70 * ref_total_bp:
            active_ref_order = [rc for rc in ref_order if len(ref_seqs[rc]) >= 500_000] or active_ref_order
        qry_big_bp = sum(len(qry_seqs[c]) for c in qry_order if len(qry_seqs[c]) >= 1_000_000)
        if qry_big_bp >= 0.70 * qry_total_bp:
            skipped_scaffolds = len(active_qry_order) - sum(1 for qc in qry_order if len(qry_seqs[qc]) >= 500_000)
            active_qry_order = [qc for qc in qry_order if len(qry_seqs[qc]) >= 500_000] or active_qry_order
            if skipped_scaffolds > 0:
                print(
                    f"[双基因组比对] 主染色体已覆盖 ≥70% 组装长度，自动聚焦 {len(active_qry_order)} 条主染色体"
                    f"（跳过 {skipped_scaffolds:,} 条 < 500 kb 未挂载碎片）。",
                    flush=True,
                )

    # 按长度降序比对，确保主染色体优先完成配对与覆盖区间锁定
    active_qry_order = sorted(active_qry_order, key=lambda qc: len(qry_seqs[qc]), reverse=True)

    max_contig_len = max(
        [len(ref_seqs[rc]) for rc in active_ref_order]
        + [len(qry_seqs[qc]) for qc in active_qry_order]
        + [0]
    )
    if max_contig_len >= 1_000_000:
        k_global, mask_global = 21, 0x7F
    elif max_contig_len >= 50_000:
        k_global, mask_global = 19, 0x07
    else:
        k_global, mask_global = (15 if max_contig_len >= 400 else 11), 0

    def _build_ref_idx(rc: str) -> tuple[str, np.ndarray, np.ndarray]:
        h, p = _sampled_unique_kmers_numpy(ref_seqs[rc], k=k_global, mask=mask_global)
        return rc, h, p

    ref_index: dict[str, tuple[np.ndarray, np.ndarray]] = {}
    ref_sketches: dict[str, set[int]] = {}
    # 超大染色体（>=10 Mb）采用串行建索引，避免多线程并发分配导致 OOM
    if len(active_ref_order) > 1 and 100_000 <= max_contig_len < 10_000_000:
        with ThreadPoolExecutor(max_workers=min(2, len(active_ref_order))) as pool:
            for rc, h, p in pool.map(_build_ref_idx, active_ref_order):
                ref_index[rc] = (h, p)
                # h 已按哈希升序排列，取前 2500 个作为精准 MinHash 草图（避免步长切片导致长度差异错位）
                ref_sketches[rc] = set(h[:2500].tolist()) if len(h) else set()
    else:
        for rc in active_ref_order:
            _, h, p = _build_ref_idx(rc)
            ref_index[rc] = (h, p)
            ref_sketches[rc] = set(h[:2500].tolist()) if len(h) else set()

    variants_map: dict[tuple[str, int, str, str], dict[str, Any]] = {}
    sv_records: list[dict[str, Any]] = []
    covered_ref: dict[str, list[tuple[int, int]]] = defaultdict(list)
    total_aligned_bp = 0
    total_matched_bp = 0
    n_blocks = 0
    chrom_pairs: list[dict[str, Any]] = []

    for qc in active_qry_order:
        q_seq_fwd = qry_seqs[qc]
        if len(q_seq_fwd) < 30:
            continue
        q_h_fwd, q_p_fwd = _sampled_unique_kmers_numpy(q_seq_fwd, k=k_global, mask=mask_global)
        q_sk_fwd = set(q_h_fwd[:2500].tolist()) if len(q_h_fwd) else set()

        best_rc: Optional[str] = None
        best_strand = "+"
        best_hits = 0

        if q_sk_fwd:
            for rc in active_ref_order:
                r_sk = ref_sketches.get(rc)
                if not r_sk:
                    continue
                h_fwd = len(q_sk_fwd & r_sk)
                if h_fwd > best_hits:
                    best_hits = h_fwd
                    best_rc = rc
                    best_strand = "+"

        q_seq_rev = ""
        q_h_rev = np.empty(0, dtype=np.uint64)
        q_p_rev = np.empty(0, dtype=np.int32)
        if best_hits < max(10, int(0.10 * len(q_sk_fwd))):
            q_seq_rev = _revcomp(q_seq_fwd)
            q_h_rev, q_p_rev = _sampled_unique_kmers_numpy(q_seq_rev, k=k_global, mask=mask_global)
            q_sk_rev = set(q_h_rev[:2500].tolist()) if len(q_h_rev) else set()
            if q_sk_rev:
                for rc in active_ref_order:
                    r_sk = ref_sketches.get(rc)
                    if not r_sk:
                        continue
                    h_rev = len(q_sk_rev & r_sk)
                    if h_rev > best_hits:
                        best_hits = h_rev
                        best_rc = rc
                        best_strand = "-"

        if best_rc is None:
            if len(ref_order) == 1:
                best_rc = ref_order[0]
                best_strand = "+"
            else:
                continue

        r_seq = ref_seqs[best_rc]
        q_seq = q_seq_fwd if best_strand == "+" else (q_seq_rev or _revcomp(q_seq_fwd))
        r_len = len(r_seq)
        q_len = len(q_seq)

        if max(r_len, q_len) < 50_000 and mask_global > 0:
            k_anchor = 19 if min(r_len, q_len) >= 2000 else (15 if min(r_len, q_len) >= 400 else 11)
            r_h, r_p = _sampled_unique_kmers_numpy(r_seq, k=k_anchor, mask=0)
            q_h, q_p = _sampled_unique_kmers_numpy(q_seq, k=k_anchor, mask=0)
        else:
            k_anchor = k_global
            r_h, r_p = ref_index[best_rc]
            q_h, q_p = (q_h_fwd, q_p_fwd) if best_strand == "+" else (q_h_rev, q_p_rev)

        if len(r_h) > 0 and len(q_h) > 0:
            _, idx_r, idx_q = np.intersect1d(r_h, q_h, assume_unique=True, return_indices=True)
            raw_pairs = list(zip(r_p[idx_r].tolist(), q_p[idx_q].tolist()))
        else:
            raw_pairs = []

        lis_chain = _lis_anchor_chain(raw_pairs)
        # 过滤为互不重叠的严格共线性锚点，避免插入/缺失边界处 k-mer 重叠导致跳过真实 InDel
        chain: list[tuple[int, int]] = []
        for rp, qp in lis_chain:
            if not chain or (rp >= chain[-1][0] + k_anchor and qp >= chain[-1][1] + k_anchor):
                chain.append((rp, qp))

        if not chain:
            # 若无精确锚点且序列较短，直接整段比对
            if r_len <= 8000 and q_len <= 8000:
                prior_ivs = list(covered_ref[best_rc])
                aln, mat = _emit_span_diffs(
                    r_seq, q_seq, 0, r_len, 0, q_len,
                    best_rc, qc, best_strand, q_len, max_indel_len,
                    prior_ivs, variants_map, sv_records,
                )
                if aln > 0:
                    _add_covered_interval(covered_ref[best_rc], 0, r_len)
                    total_aligned_bp += aln
                    total_matched_bp += mat
                    n_blocks += 1
                    chrom_pairs.append({"ref_chrom": best_rc, "query_chrom": qc, "strand": best_strand, "aligned_bp": aln})
            continue

        # 合并紧邻锚点成为比对段落，并在需要时包含短前/后缀
        spans: list[tuple[int, int, int, int]] = []
        r_first, q_first = chain[0]
        if r_first <= 2000 and q_first <= 2000 and (r_first > 0 or q_first > 0):
            spans.append((0, r_first, 0, q_first))

        for i in range(len(chain)):
            rp, qp = chain[i]
            # 锚点本身是长度为 k_anchor 的完全匹配段
            spans.append((rp, rp + k_anchor, qp, qp + k_anchor))
            if i + 1 < len(chain):
                nrp, nqp = chain[i + 1]
                gap_r_s = rp + k_anchor
                gap_q_s = qp + k_anchor
                if gap_r_s < nrp or gap_q_s < nqp:
                    if gap_r_s > nrp or gap_q_s > nqp:
                        continue
                    spans.append((gap_r_s, nrp, gap_q_s, nqp))

        r_last, q_last = chain[-1]
        r_tail_s = r_last + k_anchor
        q_tail_s = q_last + k_anchor
        if (r_len - r_tail_s) <= 2000 and (q_len - q_tail_s) <= 2000 and (r_tail_s < r_len or q_tail_s < q_len):
            spans.append((r_tail_s, r_len, q_tail_s, q_len))

        prior_ivs = list(covered_ref[best_rc])
        pair_aln = 0
        pair_mat = 0
        min_r_cov = chain[0][0]
        max_r_cov = chain[-1][0] + k_anchor
        prev_var_count = len(variants_map)

        for rs, re_pos, qs, qe_pos in spans:
            if rs > re_pos or qs > qe_pos:
                continue
            aln, mat = _emit_span_diffs(
                r_seq, q_seq, rs, re_pos, qs, qe_pos,
                best_rc, qc, best_strand, q_len, max_indel_len,
                prior_ivs, variants_map, sv_records,
            )
            pair_aln += aln
            pair_mat += mat

        if r_first <= 2000 and q_first <= 2000:
            min_r_cov = 0
        if (r_len - r_tail_s) <= 2000 and (q_len - q_tail_s) <= 2000:
            max_r_cov = r_len
        _add_covered_interval(covered_ref[best_rc], min_r_cov, max_r_cov)
        total_aligned_bp += pair_aln
        total_matched_bp += pair_mat
        n_blocks += 1
        chrom_pairs.append({"ref_chrom": best_rc, "query_chrom": qc, "strand": best_strand, "aligned_bp": pair_aln})
        if max(r_len, q_len) >= 100_000:
            delta_var = len(variants_map) - prev_var_count
            print(
                f"[双基因组比对] {qc} -> {best_rc} ({best_strand}) · 锚点 {len(chain):,} · 检出变异 +{delta_var:,}",
                flush=True,
            )

    ref_order_map = {cid: idx for idx, cid in enumerate(ref_order)}
    variants = sorted(
        variants_map.values(),
        key=lambda v: (ref_order_map.get(v["chrom"], 999999), v["pos"], v["ref"], v["alt"]),
    )
    sv_records.sort(key=lambda s: (ref_order_map.get(s["chrom"], 999999), s["start"]))

    ref_total_bp = sum(ref_lengths.values())
    cov_bases = sum(_merged_span(ivs) for ivs in covered_ref.values())
    outer_span_coverage_pct = round((cov_bases / ref_total_bp * 100.0), 2) if ref_total_bp > 0 else 0.0
    # v3.2.0: coverage_pct 使用真实已比对参考碱基占比（不再将跳过的未解析/倒位跨度误计入覆盖率）
    effective_aligned_ref_bp = min(ref_total_bp, total_aligned_bp)
    coverage_pct = round((effective_aligned_ref_bp / ref_total_bp * 100.0), 2) if ref_total_bp > 0 else 0.0
    identity_pct = round((total_matched_bp / total_aligned_bp * 100.0), 2) if total_aligned_bp > 0 else 0.0
    n_snps = sum(1 for v in variants if len(v["ref"]) == 1 and len(v["alt"]) == 1)
    n_svs_gt1kb = sum(1 for s in sv_records if s.get("sv_type") in ("SV_INS", "SV_DEL") and abs(int(s.get("sv_len") or 0)) > max_indel_len)
    n_sv_inversions = sum(1 for s in sv_records if s.get("sv_type") == "SV_INV")
    unresolved_recs = [s for s in sv_records if s.get("sv_type") == "UNRESOLVED_COMPLEX"]
    unresolved_ref_bp = sum(int(s.get("ref_span_bp") or max(0, int(s.get("end", 0)) - int(s.get("start", 0)) + 1)) for s in unresolved_recs)

    stats = {
        "engine": "python_native",
        "preset": preset,
        "ref_total_bp": ref_total_bp,
        "query_total_bp": sum(len(s) for s in qry_seqs.values()),
        "aligned_bp": total_aligned_bp,
        "matched_bp": total_matched_bp,
        "covered_ref_bp": effective_aligned_ref_bp,
        "outer_span_ref_bp": cov_bases,
        "coverage_pct": coverage_pct,
        "outer_span_coverage_pct": outer_span_coverage_pct,
        "unresolved_ref_bp": unresolved_ref_bp,
        "identity_pct": identity_pct,
        "n_blocks": n_blocks,
        "n_snps": n_snps,
        "n_indels": len(variants) - n_snps,
        "n_svs": len(sv_records),
        "n_svs_gt1kb": n_svs_gt1kb,
        "n_sv_inversions": n_sv_inversions,
        "n_unresolved_complex": len(unresolved_recs),
        "chrom_pairs": chrom_pairs[:40],
    }
    return variants, sv_records, stats


# ==================== WSL2 minimap2 高速全基因组比对引擎 ====================


def _align_genomes_wsl_minimap2(
    ref_fasta: str,
    query_fasta: str,
    paf_out_path: str,
    ref_summary: dict[str, Any],
    query_summary: dict[str, Any],
    preset: str = "asm5",
    min_mapq: int = 20,
    min_block_len: int = 1000,
    max_indel_len: int = 1000,
    conda_env: str = "mutmap",
    distro: str = "",
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    """通过本机 WSL2 调用 minimap2 -cx asm5/asm10/asm20 --cs=long 执行全基因组比对并解析差异。"""
    from app.upstream_pipeline import _decode_wsl_output, win_to_wsl_path
    from app.wsl_transport import bash_command, bash_input

    ref_wsl = win_to_wsl_path(ref_fasta)
    qry_wsl = win_to_wsl_path(query_fasta)
    paf_wsl = win_to_wsl_path(paf_out_path)
    env_q = shlex.quote(conda_env or "mutmap")
    preset_q = shlex.quote(preset if preset in ("asm5", "asm10", "asm20") else "asm5")

    script = f"""set -euo pipefail
export PATH="/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
export LC_ALL="${{LC_ALL:-C.UTF-8}}"
ENV_NAME={env_q}
for b in "$HOME/miniforge3/envs/$ENV_NAME/bin" "$HOME/miniconda3/envs/$ENV_NAME/bin" "$HOME/mambaforge/envs/$ENV_NAME/bin" "$HOME/anaconda3/envs/$ENV_NAME/bin" "$HOME/miniforge3/bin" "$HOME/miniconda3/bin"; do
  [ -d "$b" ] && export PATH="$b:$PATH"
done
if ! command -v minimap2 >/dev/null 2>&1; then
  echo "[WSL2 minimap2] 未检测到 minimap2，正在自动轻量化安装..."
  if command -v mamba >/dev/null 2>&1; then
    mamba install -y -n "$ENV_NAME" -c bioconda -c conda-forge minimap2
  elif command -v conda >/dev/null 2>&1; then
    conda install -y -n "$ENV_NAME" -c bioconda -c conda-forge minimap2
  else
    echo "[ERROR] 未找到 mamba/conda，无法自动安装 minimap2。" >&2
    exit 127
  fi
fi
command -v minimap2 >/dev/null 2>&1 || {{ echo "[ERROR] minimap2 安装后仍不可用。" >&2; exit 127; }}
MAX_T=$(nproc 2>/dev/null || sysctl -n hw.ncpu 2>/dev/null || echo 4)
AVAIL_MB=$(awk '/MemAvailable/ {{print int($2/1024)}}' /proc/meminfo 2>/dev/null || echo 6144)
MEM_T=$(( AVAIL_MB / 2200 ))
[ "$MEM_T" -lt 1 ] && MEM_T=1
[ "$MEM_T" -gt 8 ] && MEM_T=8
THREADS=$MAX_T
[ "$THREADS" -gt "$MEM_T" ] && THREADS=$MEM_T
mkdir -p "$(dirname {shlex.quote(paf_wsl)})"
echo "[WSL2 minimap2] 开始全基因组共线性比对 (preset={preset}, threads=$THREADS, avail_ram=${{AVAIL_MB}}MB)..."
set +e
minimap2 -cx {preset_q} --cs=long -t "$THREADS" -K 50M --secondary=no {shlex.quote(ref_wsl)} {shlex.quote(qry_wsl)} > {shlex.quote(paf_wsl)}
MM_RC=$?
if [ "$MM_RC" -eq 137 ] || [ "$MM_RC" -eq 9 ]; then
  echo "[WSL2 minimap2] 检测到 WSL2 内存紧张（退出码 $MM_RC），自动切换低内存分片模式 (-t 2 -K 20M -I 200M) 重试..."
  rm -f {shlex.quote(paf_wsl)}
  minimap2 -cx {preset_q} --cs=long -t 2 -K 20M -I 200M --secondary=no {shlex.quote(ref_wsl)} {shlex.quote(qry_wsl)} > {shlex.quote(paf_wsl)}
  MM_RC=$?
fi
set -e
[ "$MM_RC" -eq 0 ] || exit "$MM_RC"
echo "@@UPSTAGE:done@@"
"""

    payload = bash_input(script)
    cmd = bash_command(distro, "wsl")
    proc = subprocess.Popen(
        cmd,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        bufsize=-1,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if proc.stdin is None or proc.stdout is None:
        proc.kill()
        raise RuntimeError("无法建立 WSL2 minimap2 执行管道。")

    finished = False

    def _feed() -> None:
        try:
            proc.stdin.write(payload)
            proc.stdin.flush()
        except OSError:
            pass
        finally:
            try:
                proc.stdin.close()
            except OSError:
                pass

    writer = threading.Thread(target=_feed, name="phenobsa-minimap2-stdin", daemon=True)
    writer.start()
    try:
        for raw_line in iter(proc.stdout.readline, b""):
            line = _decode_wsl_output(raw_line).rstrip("\r\n")
            if line.startswith("@@UPSTAGE:done@@"):
                finished = True
            else:
                print(line, flush=True)
    finally:
        try:
            proc.stdout.close()
        except OSError:
            pass
        rc = proc.wait()
        writer.join(timeout=15)

    if rc != 0 or not finished or not os.path.isfile(paf_out_path):
        raise RuntimeError(f"WSL2 minimap2 双基因组比对失败（退出码 {rc}），请检查上方日志或切换至纯 Python 引擎。")

    variants, sv_records, stats = parse_paf_cs_to_variants(
        paf_path=paf_out_path,
        ref_lengths=ref_summary["contig_lengths"],
        min_mapq=min_mapq,
        min_block_len=min_block_len,
        max_indel_len=max_indel_len,
    )
    stats["engine"] = "minimap2_wsl"
    stats["preset"] = preset
    stats["query_total_bp"] = query_summary["total_bp"]
    return variants, sv_records, stats


def _find_local_minimap2(conda_env: str = "mutmap") -> Optional[str]:
    """在 macOS / Linux 本机环境（含 Conda/Miniforge 与 Homebrew PATH）查找 minimap2。"""
    import shutil
    from app.upstream_pipeline import _build_posix_tool_search_path

    search_path = _build_posix_tool_search_path(conda_env)
    return shutil.which("minimap2", path=search_path)


def _align_genomes_local_minimap2(
    ref_fasta: str,
    query_fasta: str,
    paf_out_path: str,
    ref_summary: dict[str, Any],
    query_summary: dict[str, Any],
    preset: str = "asm5",
    min_mapq: int = 20,
    min_block_len: int = 1000,
    max_indel_len: int = 1000,
    conda_env: str = "mutmap",
    minimap2_bin: Optional[str] = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    """在 macOS / Linux 本机直接调用 minimap2 执行全基因组共线性比对并解析差异。"""
    mm_bin = minimap2_bin or _find_local_minimap2(conda_env)
    if not mm_bin:
        raise RuntimeError(
            "本机未检测到 minimap2，请先运行「安装上游生信工具_macOS.command」或通过 brew/conda 安装 minimap2，或切换至纯 Python 引擎。"
        )
    eff_preset = preset if preset in ("asm5", "asm10", "asm20") else "asm5"
    threads = max(1, min(8, os.cpu_count() or 4))
    os.makedirs(os.path.dirname(os.path.abspath(paf_out_path)), exist_ok=True)
    cmd = [
        mm_bin,
        "-cx",
        eff_preset,
        "--cs=long",
        "-t",
        str(threads),
        "-K",
        "50M",
        "--secondary=no",
        ref_fasta,
        query_fasta,
    ]
    print(f"[本机 minimap2] 开始全基因组共线性比对 (preset={eff_preset}, threads={threads})...", flush=True)
    def _run_mm(mm_cmd: list[str]) -> int:
        with open(paf_out_path, "wb") as paf_fh:
            proc = subprocess.Popen(
                mm_cmd,
                stdin=subprocess.DEVNULL,
                stdout=paf_fh,
                stderr=subprocess.PIPE,
            )
            assert proc.stderr is not None
            for raw_line in iter(proc.stderr.readline, b""):
                print(raw_line.decode("utf-8", errors="replace").rstrip("\r\n"), flush=True)
            proc.stderr.close()
            return proc.wait()

    rc = _run_mm(cmd)
    if rc in (137, 9, -9):
        print(f"[本机 minimap2] 检测到内存紧张（退出码 {rc}），自动切换低内存分片模式 (-t 2 -K 20M -I 200M) 重试...", flush=True)
        low_cmd = [mm_bin, "-cx", eff_preset, "--cs=long", "-t", "2", "-K", "20M", "-I", "200M", "--secondary=no", ref_fasta, query_fasta]
        rc = _run_mm(low_cmd)

    if rc != 0 or not os.path.isfile(paf_out_path):
        raise RuntimeError(f"本机 minimap2 双基因组比对失败（退出码 {rc}），请检查上方日志或切换至纯 Python 引擎。")

    variants, sv_records, stats = parse_paf_cs_to_variants(
        paf_path=paf_out_path,
        ref_lengths=ref_summary["contig_lengths"],
        min_mapq=min_mapq,
        min_block_len=min_block_len,
        max_indel_len=max_indel_len,
    )
    stats["engine"] = "minimap2_local"
    stats["preset"] = eff_preset
    stats["query_total_bp"] = query_summary["total_bp"]
    return variants, sv_records, stats


# ==================== 标准 VCF 与 SV 输出 ====================


def write_genome_diff_vcf(
    vcf_gz_path: str,
    variants: list[dict[str, Any]],
    ref_lengths: dict[str, int],
    ref_sample_name: str,
    query_sample_name: str,
) -> str:
    """将双基因组差异位点写入标准双样本 VCF 4.2（.vcf.gz）。"""
    os.makedirs(os.path.dirname(os.path.abspath(vcf_gz_path)), exist_ok=True)
    s1 = (ref_sample_name or "Reference_A").replace("\t", "_").replace(" ", "_")
    s2 = (query_sample_name or "Query_B").replace("\t", "_").replace(" ", "_")
    if s1 == s2:
        s2 = f"{s2}_2"

    tmp_path = vcf_gz_path + ".tmp"
    with gzip.open(tmp_path, "wt", encoding="utf-8", newline="\n") as fh:
        fh.write("##fileformat=VCFv4.2\n")
        fh.write("##source=SeqFree_TwoGenomeCompare\n")
        for cid, clen in ref_lengths.items():
            fh.write(f"##contig=<ID={cid},length={clen}>\n")
        fh.write('##INFO=<ID=QCHROM,Number=1,Type=String,Description="Aligned query contig">\n')
        fh.write('##INFO=<ID=QPOS,Number=1,Type=Integer,Description="1-based query coordinate">\n')
        fh.write('##INFO=<ID=QSTRAND,Number=1,Type=String,Description="Alignment strand">\n')
        fh.write('##INFO=<ID=MAPQ,Number=1,Type=Integer,Description="Alignment mapping quality">\n')
        fh.write('##INFO=<ID=SVLEN,Number=1,Type=Integer,Description="Difference in length">\n')
        fh.write('##FORMAT=<ID=GT,Number=1,Type=String,Description="Genotype">\n')
        fh.write('##FORMAT=<ID=DP,Number=1,Type=Integer,Description="Assembly synthetic depth">\n')
        fh.write('##FORMAT=<ID=AD,Number=R,Type=Integer,Description="Assembly allelic depth">\n')
        fh.write(f"#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\tFORMAT\t{s1}\t{s2}\n")

        for v in variants:
            qual = int(v.get("mapq", 60) or 60)
            info = (
                f"QCHROM={v.get('qchrom', '.')};"
                f"QPOS={v.get('qpos', 0)};"
                f"QSTRAND={v.get('qstrand', '+')};"
                f"MAPQ={qual};"
                f"SVLEN={v.get('svlen', 0)}"
            )
            fh.write(
                f"{v['chrom']}\t{v['pos']}\t.\t{v['ref']}\t{v['alt']}\t{qual}\tPASS\t"
                f"{info}\tGT:DP:AD\t0/0:30:30,0\t1/1:30:0,30\n"
            )
    os.replace(tmp_path, vcf_gz_path)
    return vcf_gz_path


def write_sv_tsv(sv_tsv_path: str, sv_records: list[dict[str, Any]]) -> str:
    os.makedirs(os.path.dirname(os.path.abspath(sv_tsv_path)), exist_ok=True)
    with open(sv_tsv_path, "w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh, delimiter="\t")
        writer.writerow([
            "chrom", "start", "end", "sv_type", "sv_len",
            "query_chrom", "query_pos", "strand", "mapq",
            "ref_span_bp", "query_span_bp", "net_len_diff",
        ])
        for sv in sv_records:
            sv_len = int(sv.get("sv_len", 0) or 0)
            ref_sp = sv.get("ref_span_bp")
            if ref_sp is None:
                ref_sp = max(0, int(sv.get("end", 0)) - int(sv.get("start", 0)) + 1) if sv.get("sv_type") != "SV_INS" else 0
            qry_sp = sv.get("query_span_bp")
            if qry_sp is None:
                qry_sp = abs(sv_len) if sv.get("sv_type") == "SV_INS" else 0
            writer.writerow([
                sv.get("chrom", ""),
                sv.get("start", 0),
                sv.get("end", 0),
                sv.get("sv_type", ""),
                sv_len,
                sv.get("qchrom", ""),
                sv.get("qpos", 0),
                sv.get("qstrand", "+"),
                sv.get("mapq", 0),
                int(ref_sp),
                int(qry_sp),
                int(sv.get("net_len_diff", sv_len)),
            ])
    return sv_tsv_path


def run_genome_pair_alignment(
    cfg: dict[str, Any],
    out_dir: str,
    job_dir: Optional[str] = None,
    stage_cb: Optional[Callable[[str, str], None]] = None,
) -> dict[str, Any]:
    """执行双组装基因组序列比对，产出 genome_diff.vcf.gz、比对统计及大片段 SV 表。"""
    def _emit(stage: str, msg: str) -> None:
        if stage_cb:
            stage_cb(stage, msg)
        else:
            print(f"[{stage}] {msg}", flush=True)

    ref_fa = os.path.abspath(str(cfg.get("ref_genome_path") or cfg.get("ref_path") or "").strip())
    qry_fa = os.path.abspath(str(cfg.get("query_genome_path") or "").strip())
    if not ref_fa or not os.path.isfile(ref_fa):
        raise FileNotFoundError(f"找不到基准品种基因组 FASTA：{ref_fa}")
    if not qry_fa or not os.path.isfile(qry_fa):
        raise FileNotFoundError(f"找不到对比品种基因组 FASTA：{qry_fa}")
    if os.path.normcase(ref_fa) == os.path.normcase(qry_fa):
        raise ValueError("基准品种基因组与对比品种基因组不能选择同一份文件。")

    preset = str(cfg.get("genome_align_preset") or "asm5").lower()
    if preset not in ("asm5", "asm10", "asm20"):
        preset = "asm5"
    min_mapq = max(0, int(cfg.get("genome_min_mapq", 20)))
    min_block_len = max(0, int(cfg.get("genome_min_block_len", 1000)))
    max_indel_len = max(1, int(cfg.get("genome_max_indel_len", 1000)))
    engine_pref = str(cfg.get("genome_engine") or "auto").lower()

    compare_dir = os.path.join(out_dir, "compare")
    os.makedirs(compare_dir, exist_ok=True)

    _emit("genome_align", "正在扫描双基因组 FASTA 序列规模与染色体信息...")
    ref_summary = inspect_fasta_summary(ref_fa)
    qry_summary = inspect_fasta_summary(qry_fa)
    max_bp = max(ref_summary["total_bp"], qry_summary["total_bp"])

    use_wsl = False
    if sys.platform == "win32":
        if engine_pref == "minimap2_wsl":
            use_wsl = True
        elif engine_pref == "python_native":
            use_wsl = False
        else:
            if max_bp > 5_000_000:
                from app.upstream_pipeline import detect_upstream_env
                env_info = detect_upstream_env()
                if env_info.get("wsl_ready"):
                    use_wsl = True
                else:
                    _emit("genome_align", "WSL2 暂不可用，自动切换为 Windows 原生 NumPy 共线性引擎（无需 WSL2）...")
                    use_wsl = False

    paf_path = os.path.join(compare_dir, "_tmp_genome_align.paf")
    conda_env = str(cfg.get("conda_env") or "mutmap").strip() or "mutmap"
    try:
        if sys.platform != "win32":
            local_mm = _find_local_minimap2(conda_env) if engine_pref != "python_native" else None
            use_local_mm = (engine_pref == "minimap2_wsl") or (engine_pref == "auto" and max_bp > 5_000_000 and local_mm is not None)
            if use_local_mm:
                if not local_mm:
                    raise RuntimeError(
                        "本机未检测到 minimap2，请先运行「安装上游生信工具_macOS.command」或 brew/conda 安装 minimap2，或切换至纯 Python 引擎。"
                    )
                _emit("genome_align", f"正在通过本机 minimap2 ({preset}) 比对两个品种基因组...")
                try:
                    variants, sv_records, stats = _align_genomes_local_minimap2(
                        ref_fasta=ref_fa,
                        query_fasta=qry_fa,
                        paf_out_path=paf_path,
                        ref_summary=ref_summary,
                        query_summary=qry_summary,
                        preset=preset,
                        min_mapq=min_mapq,
                        min_block_len=min_block_len,
                        max_indel_len=max_indel_len,
                        conda_env=conda_env,
                        minimap2_bin=local_mm,
                    )
                except Exception as mm_exc:
                    if engine_pref == "minimap2_wsl":
                        raise
                    _emit("genome_align", f"本机 minimap2 执行受阻（{mm_exc}），自动回退为原生 NumPy 共线性引擎...")
                    variants, sv_records, stats = _align_genomes_python_native(
                        ref_fasta=ref_fa,
                        query_fasta=qry_fa,
                        preset=preset,
                        max_indel_len=max_indel_len,
                    )
            else:
                if engine_pref == "auto" and max_bp > 5_000_000:
                    _emit("genome_align", "本机未检测到 minimap2，自动切换为原生 NumPy 共线性引擎...")
                else:
                    _emit("genome_align", "正在使用原生 NumPy 共线性引擎比对两个品种基因组...")
                variants, sv_records, stats = _align_genomes_python_native(
                    ref_fasta=ref_fa,
                    query_fasta=qry_fa,
                    preset=preset,
                    max_indel_len=max_indel_len,
                )
        elif use_wsl:
            _emit("genome_align", f"正在通过 WSL2 minimap2 ({preset}) 比对两个品种基因组...")
            try:
                variants, sv_records, stats = _align_genomes_wsl_minimap2(
                    ref_fasta=ref_fa,
                    query_fasta=qry_fa,
                    paf_out_path=paf_path,
                    ref_summary=ref_summary,
                    query_summary=qry_summary,
                    preset=preset,
                    min_mapq=min_mapq,
                    min_block_len=min_block_len,
                    max_indel_len=max_indel_len,
                )
            except Exception as wsl_exc:
                if engine_pref == "minimap2_wsl":
                    raise
                _emit("genome_align", f"WSL2 minimap2 执行受阻（{wsl_exc}），自动回退为 Windows 原生 NumPy 共线性引擎...")
                variants, sv_records, stats = _align_genomes_python_native(
                    ref_fasta=ref_fa,
                    query_fasta=qry_fa,
                    preset=preset,
                    max_indel_len=max_indel_len,
                )
        else:
            _emit("genome_align", "正在使用 Windows 原生 NumPy 共线性引擎比对两个品种基因组...")
            variants, sv_records, stats = _align_genomes_python_native(
                ref_fasta=ref_fa,
                query_fasta=qry_fa,
                preset=preset,
                max_indel_len=max_indel_len,
            )
    finally:
        if os.path.isfile(paf_path):
            try:
                os.remove(paf_path)
            except OSError:
                pass

    ref_name = (cfg.get("sample1_name") or "").strip() or os.path.basename(ref_fa)
    qry_name = (cfg.get("sample2_name") or "").strip() or os.path.basename(qry_fa)

    diff_vcf_path = os.path.join(compare_dir, "genome_diff.vcf.gz")
    write_genome_diff_vcf(diff_vcf_path, variants, ref_summary["contig_lengths"], ref_name, qry_name)

    sv_tsv_path = os.path.join(compare_dir, "structural_variants.tsv")
    write_sv_tsv(sv_tsv_path, sv_records)

    stats["ref_name"] = ref_name
    stats["query_name"] = qry_name
    stats["ref_contigs"] = ref_summary["n_contigs"]
    stats["query_contigs"] = qry_summary["n_contigs"]
    stats_path = os.path.join(compare_dir, "genome_alignment_stats.json")
    with open(stats_path, "w", encoding="utf-8") as fh:
        json.dump(stats, fh, ensure_ascii=False, indent=2)

    print(
        f"[双基因组比对] 引擎={stats['engine']} · 覆盖率={stats['coverage_pct']}% · "
        f"一致性={stats['identity_pct']}% · 检出 SNP {stats['n_snps']:,} / InDel {stats['n_indels']:,} / 大片段 SV {stats['n_svs']:,}",
        flush=True,
    )

    return {
        "vcf_path": diff_vcf_path,
        "sv_tsv_path": sv_tsv_path,
        "stats_path": stats_path,
        "stats": stats,
    }
