"""基于 SantaLucia (1998) 热力学模型的侧翼序列提取、Sanger/KASP 引物设计与 CAPS 酶切扫描引擎。

纯 Python 实现，零外部二进制依赖，原生支持 Windows：
1. 参考基因组 FASTA 快速索引与侧翼序列提取（兼容未压缩 FASTA 与 .gz）；
2. SantaLucia (1998) Unified Nearest-Neighbor Tm 计算 + 盐离子浓度修正；
3. Sanger PCR 测序验证引物对设计（含 3' GC-clamp、发夹、二聚体与测序安全距校验）；
4. KASP 高通量等位基因特异性引物设计（自动拼接 FAM / HEX 通用荧光接头）；
5. CAPS 限制性内切酶切位点增益/缺失（GAIN/LOSS）自动扫描与虚拟电泳片段预测。
"""

from __future__ import annotations

import csv
import gzip
import io
import math
import os
import re
import threading
from collections import OrderedDict
from typing import Any, Optional

_COMP = str.maketrans("ACGTNacgtn", "TGCANtgcan")
_GZ_CHROM_CACHE_LOCK = threading.Lock()
_GZ_CHROM_CACHE: OrderedDict[tuple[str, int, int, str], str] = OrderedDict()
_GZ_CHROM_CACHE_MAX = 2

# SantaLucia (1998) PNAS 95:1460-1465 Unified Nearest-Neighbor parameters: (dH kcal/mol, dS cal/(mol·K))
_NN_PARAMS: dict[str, tuple[float, float]] = {
    "AA": (-7.9, -22.2), "TT": (-7.9, -22.2),
    "AT": (-7.2, -20.4), "TA": (-7.2, -21.3),
    "CA": (-8.5, -22.7), "TG": (-8.5, -22.7),
    "GT": (-8.4, -22.4), "AC": (-8.4, -22.4),
    "CT": (-7.8, -21.0), "AG": (-7.8, -21.0),
    "GA": (-8.2, -22.2), "TC": (-8.2, -22.2),
    "CG": (-10.6, -27.2), "GC": (-9.8, -24.4),
    "GG": (-8.0, -19.9), "CC": (-8.0, -19.9),
}

# 标准 KASP 通用荧光尾部接头序列（LGC Biosearch）
KASP_FAM_TAIL = "GAAGGTGACCAAGTTCATGCT"
KASP_HEX_TAIL = "GAAGGTCGGAGTCAACGGATT"

# 分子遗传与育种实验室常用限制性内切酶（识别序列及 5' 切割偏移）
RESTRICTION_ENZYMES: dict[str, tuple[str, int]] = {
    "EcoRI": ("GAATTC", 1),
    "BamHI": ("GGATCC", 1),
    "HindIII": ("AAGCTT", 1),
    "PstI": ("CTGCAG", 5),
    "SalI": ("GTCGAC", 1),
    "XbaI": ("TCTAGA", 1),
    "KpnI": ("GGTACC", 5),
    "SacI": ("GAGCTC", 5),
    "SmaI": ("CCCGGG", 3),
    "BglII": ("AGATCT", 1),
    "NcoI": ("CCATGG", 1),
    "NdeI": ("CATATG", 2),
    "XhoI": ("CTCGAG", 1),
    "NotI": ("GCGGCCGC", 2),
    "ApaI": ("GGGCCC", 5),
    "ClaI": ("ATCGAT", 2),
    "EcoRV": ("GATATC", 3),
    "SpeI": ("ACTAGT", 1),
    "NheI": ("GCTAGC", 1),
    "MluI": ("ACGCGT", 1),
    "SphI": ("GCATGC", 5),
    "StuI": ("AGGCCT", 3),
    "DraI": ("TTTAAA", 3),
    "HaeIII": ("GGCC", 2),
    "AluI": ("AGCT", 2),
    "TaqI": ("TCGA", 1),
    "MspI": ("CCGG", 1),
    "RsaI": ("GTAC", 2),
    "MboI": ("GATC", 0),
    "HhaI": ("GCGC", 3),
    "HinfI": ("GA[ACGT]TC", 1),
    "BstNI": ("CC[AT]GG", 2),
}

# 简单内存缓存：fasta_path -> {chrom: (length, offset, line_bases, line_width)}
_FAI_CACHE: dict[tuple, dict[str, tuple[int, int, int, int]]] = {}
# 特异性 15-mer 扫描缓存：(abs_path, mtime, kmers_tuple) -> {kmer: count}
_SPEC_CACHE: dict[tuple[str, float, tuple[str, ...]], dict[str, int]] = {}


def revcomp(seq: str) -> str:
    return seq.translate(_COMP)[::-1]


def gc_percent(seq: str) -> float:
    s = seq.upper()
    if not s:
        return 0.0
    gc = sum(1 for c in s if c in ("G", "C"))
    return 100.0 * gc / len(s)


def calc_tm_nn(
    seq: str,
    na_mM: float = 50.0,
    primer_nM: float = 50.0,
    mg_mM: float = 1.5,
    dntp_mM: float = 0.6,
) -> float:
    """SantaLucia (1998) Nearest-Neighbor Tm（°C），含单价阳离子与 Owczarzy (2008) Mg2+ 修正（对齐 Primer3 默认口径）。"""
    s = seq.upper()
    n = len(s)
    if n < 2:
        return 0.0
    if any(ch not in "ACGT" for ch in s):
        # 含简并碱基 N 时退回 Wallace/GC 估算
        gc = sum(1 for c in s if c in ("G", "C"))
        return round(64.9 + 41.0 * (gc - 16.4) / n, 2)

    # 起始热力学参数（SantaLucia 1998 Table 2）
    dh = 0.0
    ds = 0.0
    for term in (s[0], s[-1]):
        if term in ("G", "C"):
            dh += 0.1
            ds += -2.8
        else:
            dh += 2.3
            ds += 4.1

    for i in range(n - 1):
        pair = s[i : i + 2]
        h_i, s_i = _NN_PARAMS[pair]
        dh += h_i
        ds += s_i

    r_const = 1.9872  # cal/(mol·K)
    ct_M = max(primer_nM, 1.0) * 1e-9
    mon_M = max(na_mM, 1.0) / 1000.0
    free_mg_M = max(0.0, mg_mM - dntp_mM) / 1000.0

    # Owczarzy et al. (2008) Biochemistry 47:5336-5353 Mg2+ / monovalent 混合盐修正
    if free_mg_M > 1e-6:
        f_gc = sum(1 for c in s if c in ("G", "C")) / n
        ratio = math.sqrt(free_mg_M) / mon_M
        if ratio < 0.22:
            ds_salt = ds + 0.368 * (n - 1) * math.log(mon_M)
            tm_k = (dh * 1000.0) / (ds_salt + r_const * math.log(ct_M / 4.0))
        else:
            tm_1m = (dh * 1000.0) / (ds + r_const * math.log(ct_M / 4.0))
            a, b, c, d = 3.92e-5, -9.11e-6, 6.26e-5, 1.42e-5
            e, f, g = -4.82e-4, 5.25e-4, 8.31e-5
            if ratio < 6.0:
                # Owczarzy et al. (2008) Biochemistry 47:5336-5353 Eq. 22 精确三项系数
                ln_mon = math.log(mon_M)
                a *= 0.843 - 0.352 * math.sqrt(mon_M) * ln_mon
                d *= 1.279 - 4.03e-3 * ln_mon - 8.03e-3 * (ln_mon ** 2)
                g *= 0.486 - 0.258 * ln_mon + 5.25e-3 * (ln_mon ** 3)
            ln_mg = math.log(free_mg_M)
            inv_tm = (
                1.0 / tm_1m
                + a
                + b * ln_mg
                + f_gc * (c + d * ln_mg)
                + (1.0 / (2.0 * (n - 1))) * (e + f * ln_mg + g * ln_mg * ln_mg)
            )
            tm_k = 1.0 / inv_tm
    else:
        ds_salt = ds + 0.368 * (n - 1) * math.log(mon_M)
        tm_k = (dh * 1000.0) / (ds_salt + r_const * math.log(ct_M / 4.0))
    return round(tm_k - 273.15, 2)


def _max_homopolymer(seq: str) -> int:
    best = cur = 1
    for i in range(1, len(seq)):
        if seq[i] == seq[i - 1]:
            cur += 1
            if cur > best:
                best = cur
        else:
            cur = 1
    return best


def _gc_clamp_3prime(seq: str, tail_len: int = 5) -> int:
    tail = seq[-tail_len:].upper()
    return sum(1 for c in tail if c in ("G", "C"))


def _max_3prime_complement(seq1: str, seq2: str, window: int = 8) -> int:
    """检查 seq1 3' 端与 seq2 任意区段的最长连续互补碱基数（评估二聚体/发夹风险）。"""
    tail = revcomp(seq1[-window:].upper())
    target = seq2.upper()
    best = 0
    for k in range(len(tail), 2, -1):
        sub = tail[:k]
        if sub in target:
            best = k
            break
    return best


def _has_hairpin_risk(seq: str, min_stem: int = 5, min_loop: int = 3) -> bool:
    s = seq.upper()
    n = len(s)
    for i in range(n - 2 * min_stem - min_loop + 1):
        stem = revcomp(s[i : i + min_stem])
        if stem in s[i + min_stem + min_loop :]:
            return True
    return False


def _get_fasta_index(fasta_path: str) -> dict[str, tuple[int, int, int, int]]:
    abs_p = os.path.abspath(fasta_path)
    st = os.stat(abs_p)
    fai_path = abs_p + ".fai"
    fs = os.stat(fai_path) if os.path.isfile(fai_path) else None
    cache_key = (abs_p, st.st_size, st.st_mtime_ns, fs.st_size if fs else None, fs.st_mtime_ns if fs else None)
    if cache_key in _FAI_CACHE:
        return _FAI_CACHE[cache_key]
    if len(_FAI_CACHE) >= 16:
        _FAI_CACHE.clear()
    index: dict[str, tuple[int, int, int, int]] = {}
    if fs and fs.st_size > 0 and fs.st_mtime_ns >= st.st_mtime_ns:
        with open(fai_path, "r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                cols = line.rstrip("\r\n").split("\t")
                if len(cols) >= 5:
                    index[cols[0]] = (int(cols[1]), int(cols[2]), int(cols[3]), int(cols[4]))
        _FAI_CACHE[cache_key] = index
        return index

    cur_name = None
    cur_offset = 0
    cur_len = 0
    line_bases = 0
    line_width = 0
    with open(abs_p, "rb") as fh:
        while True:
            raw = fh.readline()
            if not raw:
                break
            if raw.startswith(b">"):
                if cur_name is not None:
                    index[cur_name] = (cur_len, cur_offset, line_bases, line_width)
                cur_name = raw[1:].decode("utf-8", errors="replace").strip().split()[0]
                cur_offset = fh.tell()
                cur_len = 0
                line_bases = 0
                line_width = 0
            elif cur_name is not None:
                stripped = raw.rstrip(b"\r\n")
                if line_bases == 0 and len(stripped) > 0:
                    line_bases = len(stripped)
                    line_width = len(raw)
                cur_len += len(stripped)
        if cur_name is not None:
            index[cur_name] = (cur_len, cur_offset, line_bases, line_width)

    _FAI_CACHE[cache_key] = index
    return index


def extract_fasta_region(fasta_path: str, chrom: str, start_1: int, end_1: int) -> tuple[str, int, int, int]:
    """
    提取参考基因组 1-based 闭区间 [start_1, end_1] 序列。
    返回: (sequence, actual_start_1, actual_end_1, chrom_length)
    """
    if not fasta_path or not os.path.isfile(fasta_path):
        raise FileNotFoundError(f"找不到参考基因组 FASTA 文件：{fasta_path}")

    if fasta_path.lower().endswith((".gz", ".bgz")):
        # 压缩 FASTA 流式扫描目标染色体并缓存最近 2 条染色体序列，避免同染色体多引物位点重复全盘解压
        st = os.stat(fasta_path)
        cache_key = (os.path.abspath(fasta_path), st.st_mtime_ns, st.st_size, chrom)
        with _GZ_CHROM_CACHE_LOCK:
            full_seq = _GZ_CHROM_CACHE.get(cache_key)
            if full_seq is not None:
                _GZ_CHROM_CACHE.move_to_end(cache_key)
        if full_seq is None:
            seq_chunks = []
            in_target = False
            with gzip.open(fasta_path, "rt", encoding="utf-8", errors="replace") as fh:
                for line in fh:
                    if line.startswith(">"):
                        if in_target:
                            break
                        cname = line[1:].strip().split()[0]
                        if cname == chrom:
                            in_target = True
                    elif in_target:
                        seq_chunks.append(line.strip().upper())
            if not in_target:
                raise ValueError(f"参考基因组中未找到染色体/Contig：{chrom}")
            full_seq = "".join(seq_chunks)
            with _GZ_CHROM_CACHE_LOCK:
                _GZ_CHROM_CACHE[cache_key] = full_seq
                _GZ_CHROM_CACHE.move_to_end(cache_key)
                while len(_GZ_CHROM_CACHE) > _GZ_CHROM_CACHE_MAX:
                    _GZ_CHROM_CACHE.popitem(last=False)
        clen = len(full_seq)
        s = max(1, int(start_1))
        e = min(clen, int(end_1))
        return full_seq[s - 1 : e], s, e, clen

    fai = _get_fasta_index(fasta_path)
    if chrom not in fai:
        raise ValueError(f"参考基因组中未找到染色体/Contig：{chrom}")
    clen, offset, line_bases, line_width = fai[chrom]
    s = max(1, int(start_1))
    e = min(clen, int(end_1))
    if e < s or line_bases <= 0:
        return "", s, e, clen

    pos0 = s - 1
    length = e - s + 1
    byte_start = offset + (pos0 // line_bases) * line_width + (pos0 % line_bases)
    end0 = pos0 + length - 1
    byte_end = offset + (end0 // line_bases) * line_width + (end0 % line_bases) + 1

    with open(fasta_path, "rb") as fh:
        fh.seek(byte_start)
        raw = fh.read(byte_end - byte_start)
    seq = raw.replace(b"\r", b"").replace(b"\n", b"").decode("ascii", errors="replace").upper()
    return seq[:length], s, e, clen


def _score_single_primer(
    seq: str,
    opt_len: int,
    opt_tm: float,
    min_tm: float,
    max_tm: float,
    min_gc: float,
    max_gc: float,
) -> Optional[dict[str, Any]]:
    if "N" in seq:
        return None
    gc = gc_percent(seq)
    if not (min_gc <= gc <= max_gc):
        return None
    if _max_homopolymer(seq) > 4:
        return None
    tm = calc_tm_nn(seq)
    if not (min_tm <= tm <= max_tm):
        return None
    clamp = _gc_clamp_3prime(seq, 5)
    if clamp == 0 or clamp > 4:
        return None
    self_dimer = _max_3prime_complement(seq, seq, 8)
    if self_dimer >= 6:
        return None
    hairpin = _has_hairpin_risk(seq, 5, 3)

    penalty = (
        abs(tm - opt_tm) * 2.2
        + abs(gc - 50.0) * 0.12
        + abs(len(seq) - opt_len) * 0.45
        + (0.0 if 1 <= clamp <= 3 else 1.5)
        + ((self_dimer - 3) * 0.9 if self_dimer > 3 else 0.0)
    )
    if hairpin:
        penalty += 3.0

    return {
        "seq": seq,
        "length": len(seq),
        "tm": tm,
        "gc": round(gc, 1),
        "gc_clamp_3p": clamp,
        "self_dimer_3p": self_dimer,
        "hairpin_risk": hairpin,
        "penalty": round(penalty, 2),
    }


def _design_sanger_pairs(
    full_seq: str,
    region_start_1: int,
    var_rel_start: int,
    var_rel_end: int,
    min_prod: int = 150,
    max_prod: int = 450,
    min_len: int = 18,
    max_len: int = 24,
    opt_len: int = 20,
    min_tm: float = 57.0,
    max_tm: float = 63.0,
    opt_tm: float = 60.0,
    min_gc: float = 40.0,
    max_gc: float = 60.0,
    top_k: int = 3,
) -> list[dict[str, Any]]:
    """在突变位点两侧设计用于 Sanger 测序验证的优选 PCR 引物对。"""
    seq_len = len(full_seq)
    safe_margin = 45  # Sanger 测序前 45 bp 易质量偏低，引物需距突变点至少 45 bp

    left_cands = []
    left_max_start = var_rel_start - safe_margin - min_len
    for pos in range(0, max(0, left_max_start + 1), 2):
        for plen in (opt_len, opt_len - 1, opt_len + 1, min_len, max_len):
            if plen < min_len or plen > max_len or pos + plen > var_rel_start - safe_margin:
                continue
            cand = _score_single_primer(
                full_seq[pos : pos + plen], opt_len, opt_tm, min_tm, max_tm, min_gc, max_gc
            )
            if cand:
                cand["rel_start"] = pos
                cand["rel_end"] = pos + plen
                cand["genomic_start"] = region_start_1 + pos
                cand["genomic_end"] = region_start_1 + pos + plen - 1
                left_cands.append(cand)
                break  # 每个位点保留最优长度

    right_cands = []
    right_min_start = var_rel_end + safe_margin
    for pos in range(right_min_start, max(right_min_start, seq_len - min_len + 1), 2):
        for plen in (opt_len, opt_len - 1, opt_len + 1, min_len, max_len):
            if plen < min_len or plen > max_len or pos + plen > seq_len:
                continue
            rc_seq = revcomp(full_seq[pos : pos + plen])
            cand = _score_single_primer(
                rc_seq, opt_len, opt_tm, min_tm, max_tm, min_gc, max_gc
            )
            if cand:
                cand["rel_start"] = pos
                cand["rel_end"] = pos + plen
                cand["genomic_start"] = region_start_1 + pos
                cand["genomic_end"] = region_start_1 + pos + plen - 1
                right_cands.append(cand)
                break

    left_cands.sort(key=lambda c: c["penalty"])
    right_cands.sort(key=lambda c: c["penalty"])
    left_top = left_cands[:35]
    right_top = right_cands[:35]

    opt_prod = 0.5 * (min_prod + max_prod)
    pairs = []
    for lp in left_top:
        for rp in right_top:
            prod_len = rp["rel_end"] - lp["rel_start"]
            if not (min_prod <= prod_len <= max_prod):
                continue
            tm_diff = abs(lp["tm"] - rp["tm"])
            if tm_diff > 3.5:
                continue
            cross_d = max(
                _max_3prime_complement(lp["seq"], rp["seq"], 8),
                _max_3prime_complement(rp["seq"], lp["seq"], 8),
            )
            if cross_d >= 6:
                continue
            pair_penalty = (
                lp["penalty"]
                + rp["penalty"]
                + tm_diff * 1.8
                + abs(prod_len - opt_prod) * 0.01
                + ((cross_d - 3) * 1.1 if cross_d > 3 else 0.0)
            )
            pairs.append({
                "forward": lp,
                "reverse": rp,
                "product_size": int(prod_len),
                "tm_diff": round(tm_diff, 2),
                "cross_dimer_3p": int(cross_d),
                "var_offset_in_product": int(var_rel_start - lp["rel_start"] + 1),
                "pair_penalty": round(pair_penalty, 2),
            })

    pairs.sort(key=lambda p: p["pair_penalty"])

    # 去重：避免返回的 Top 3 引物位置过于重叠
    selected = []
    for p in pairs:
        if all(
            abs(p["forward"]["rel_start"] - s["forward"]["rel_start"]) >= 12
            or abs(p["reverse"]["rel_end"] - s["reverse"]["rel_end"]) >= 12
            for s in selected
        ):
            selected.append(p)
            if len(selected) >= top_k:
                break
    return selected


def _design_kasp_set(
    upstream_seq: str,
    downstream_seq: str,
    ref_allele: str,
    alt_allele: str,
    region_start_1: int,
    var_rel_end: int,
    min_tm: float = 57.0,
    max_tm: float = 64.0,
    opt_tm: float = 60.0,
) -> Optional[dict[str, Any]]:
    """
    设计 KASP 竞争性等位基因特异性分型引物套装（FAM-Allele1 + HEX-Allele2 + Common Reverse）。
    适用于 SNP 及短 INDEL（<= 6 bp）。
    """
    if len(ref_allele) > 12 or len(alt_allele) > 12 or len(upstream_seq) < 25 or len(downstream_seq) < 65:
        return None

    # 裁剪 VCF 锚定公共前缀与公共后缀，避免 INDEL 等位引物 3' 端落回相同锚定碱基而失去分型能力
    r_trim, a_trim = ref_allele, alt_allele
    up_ext, dn_ext = upstream_seq, downstream_seq
    while len(r_trim) > 0 and len(a_trim) > 0 and r_trim[0] == a_trim[0]:
        up_ext = up_ext + r_trim[0]
        r_trim = r_trim[1:]
        a_trim = a_trim[1:]
    suffix_len = 0
    while len(r_trim) > 0 and len(a_trim) > 0 and r_trim[-1] == a_trim[-1]:
        dn_ext = r_trim[-1] + dn_ext
        r_trim = r_trim[:-1]
        a_trim = a_trim[:-1]
        suffix_len += 1

    # 若为纯插入/缺失（某侧为空），缺失/插入侧以首差异碱基作 3' 末端，空侧以紧邻下游第 1 个碱基作 3' 末端
    ref_extra_bp = 0
    alt_extra_bp = 0
    if not r_trim and not a_trim:
        return None
    if not a_trim:
        if not dn_ext:
            return None
        r_eff = r_trim[0]
        a_eff = dn_ext[0]
        dn_kasp = dn_ext[1:]
        dn_offset_shift = 1
        ref_extra_bp = len(r_trim)
    elif not r_trim:
        if not dn_ext:
            return None
        r_eff = dn_ext[0]
        a_eff = a_trim[0]
        dn_kasp = dn_ext[1:]
        dn_offset_shift = 1
        alt_extra_bp = len(a_trim)
    else:
        r_eff, a_eff = r_trim, a_trim
        dn_kasp = dn_ext
        dn_offset_shift = 0

    if not r_eff or not a_eff or r_eff[-1] == a_eff[-1] or len(r_eff) > 6 or len(a_eff) > 6 or len(dn_kasp) < 60:
        return None

    def _pick_allele_primer(allele: str) -> Optional[dict[str, Any]]:
        best = None
        fallback = None
        for body_len in range(18, 28):
            up_need = body_len - len(allele)
            if up_need < 12 or up_need > len(up_ext):
                continue
            core = up_ext[-up_need:] + allele
            if any(ch not in "ACGT" for ch in core):
                continue
            tm = calc_tm_nn(core)
            gc = gc_percent(core)
            homo = _max_homopolymer(core)
            self3 = _max_3prime_complement(core, core, window=8)
            hairpin = _has_hairpin_risk(core)
            pen = abs(tm - opt_tm) * 2.5 + abs(gc - 50.0) * 0.1 + abs(len(core) - 21) * 0.25
            if homo >= 5:
                pen += 8.0
            if self3 >= 5 or hairpin:
                pen += 6.0
            cand = {
                "core_seq": core,
                "length": len(core),
                "tm": tm,
                "gc": round(gc, 1),
                "penalty": round(pen, 2),
            }
            if fallback is None or cand["penalty"] < fallback["penalty"]:
                fallback = cand
            if (min_tm - 3.0) <= tm <= (max_tm + 3.0) and homo < 5 and self3 < 5 and not hairpin:
                if best is None or cand["penalty"] < best["penalty"]:
                    best = cand
        return best or fallback

    a1 = _pick_allele_primer(r_eff)
    a2 = _pick_allele_primer(a_eff)
    if a1 is None or a2 is None:
        return None
    a1["full_seq_with_tail"] = KASP_FAM_TAIL + a1["core_seq"]
    a1["tail_name"] = "FAM"
    a1["allele"] = ref_allele
    a2["full_seq_with_tail"] = KASP_HEX_TAIL + a2["core_seq"]
    a2["tail_name"] = "HEX"
    a2["allele"] = alt_allele

    target_tm = 0.5 * (a1["tm"] + a2["tm"])
    # 在下游 35–130 bp 内搜索最佳 Common Reverse 引物（保证总扩增产物 60–155 bp）
    best_rev = None
    max_off = min(len(dn_kasp) - 18, 130)
    for off in range(32, max(32, max_off + 1)):
        for plen in (20, 19, 21, 18, 22, 23, 24):
            if off + plen > len(dn_kasp):
                continue
            rseq = revcomp(dn_kasp[off : off + plen])
            scored = _score_single_primer(rseq, 20, target_tm, min_tm - 1.5, max_tm + 1.5, 35.0, 65.0)
            if not scored:
                continue
            prod_ref = a1["length"] + ref_extra_bp + off + plen
            if not (58 <= prod_ref <= 165):
                continue
            pen = scored["penalty"] + abs(scored["tm"] - target_tm) * 2.0 + abs(prod_ref - 95) * 0.03
            if best_rev is None or pen < best_rev["total_pen"]:
                scored["total_pen"] = pen
                scored["genomic_start"] = region_start_1 + var_rel_end - suffix_len + dn_offset_shift + off
                scored["genomic_end"] = region_start_1 + var_rel_end - suffix_len + dn_offset_shift + off + plen - 1
                scored["product_size_ref"] = int(prod_ref)
                scored["product_size_alt"] = int(a2["length"] + alt_extra_bp + off + plen)
                best_rev = scored

    if best_rev is None:
        return None

    return {
        "allele1_ref": a1,
        "allele2_alt": a2,
        "common_reverse": best_rev,
        "product_size_ref": best_rev["product_size_ref"],
        "product_size_alt": best_rev["product_size_alt"],
        "note": "Allele-1 已拼接 FAM 通用接头，Allele-2 已拼接 HEX 通用接头，可直接用于 KASP 荧光分型合成下单。",
    }


def _simulate_digest(amplicon_seq: str, pattern: str, cut_off: int) -> list[int]:
    """在整条扩增子上模拟限制性内切酶全部切点，返回降序排列的酶切条带长度（bp）。"""
    n = len(amplicon_seq)
    if n <= 0:
        return []
    rx = re.compile(f"(?=({pattern}))")
    cuts: list[int] = []
    for m in rx.finditer(amplicon_seq):
        cpos = m.start() + cut_off
        if 0 < cpos < n:
            cuts.append(cpos)
    cuts = sorted(set(cuts))
    if not cuts:
        return [n]
    bounds = [0] + cuts + [n]
    frags = [bounds[i + 1] - bounds[i] for i in range(len(bounds) - 1) if bounds[i + 1] > bounds[i]]
    return sorted(frags, reverse=True)


def _scan_caps_enzymes(
    upstream_seq: str,
    downstream_seq: str,
    ref_allele: str,
    alt_allele: str,
    top_sanger_pair: Optional[dict[str, Any]] = None,
) -> list[dict[str, Any]]:
    """扫描突变位点附近是否天然产生或破坏常见限制性内切酶识别位点（CAPS 标记），并对全长扩增子做真实酶切模拟。"""
    pad = 12
    u_win = upstream_seq[-pad:]
    d_win = downstream_seq[:pad]
    ref_win = u_win + ref_allele + d_win
    alt_win = u_win + alt_allele + d_win

    var_l = len(u_win)
    ref_r = var_l + len(ref_allele)
    alt_r = var_l + len(alt_allele)

    ref_amp = alt_amp = ""
    if top_sanger_pair:
        prod = int(top_sanger_pair["product_size"])
        var_off = int(top_sanger_pair["var_offset_in_product"])
        amp_u = upstream_seq[-var_off:] if var_off > 0 else ""
        dn_need = max(0, prod - len(amp_u) - len(ref_allele))
        amp_d = downstream_seq[:dn_need]
        if len(amp_u) + len(ref_allele) + len(amp_d) == prod:
            ref_amp = amp_u + ref_allele + amp_d
            alt_amp = amp_u + alt_allele + amp_d

    hits: list[dict[str, Any]] = []
    for ename, (pattern, cut_off) in RESTRICTION_ENZYMES.items():
        rx = re.compile(f"(?=({pattern}))")
        ref_matches = [m for m in rx.finditer(ref_win) if m.start() < ref_r and (m.start() + len(m.group(1))) > var_l]
        alt_matches = [m for m in rx.finditer(alt_win) if m.start() < alt_r and (m.start() + len(m.group(1))) > var_l]

        if bool(ref_matches) == bool(alt_matches):
            continue

        change = "LOSS (野生型可切，突变型不可切)" if ref_matches else "GAIN (突变型新增切点，野生型不可切)"
        clean_site = pattern.replace("[ACGT]", "N").replace("[AT]", "W")
        entry: dict[str, Any] = {
            "enzyme": ename,
            "recognition_site": clean_site,
            "change_type": "LOSS" if ref_matches else "GAIN",
            "change_label": change,
        }
        extra_cuts = 0
        if ref_amp and alt_amp:
            ref_frags = _simulate_digest(ref_amp, pattern, cut_off)
            alt_frags = _simulate_digest(alt_amp, pattern, cut_off)
            cut_frags = ref_frags if ref_matches else alt_frags
            uncut_frags = alt_frags if ref_matches else ref_frags
            extra_cuts = max(0, len(uncut_frags) - 1)
            entry["sanger_product_bp"] = len(ref_amp)
            entry["digested_fragments_bp"] = cut_frags
            entry["ref_fragments_bp"] = ref_frags
            entry["alt_fragments_bp"] = alt_frags
            entry["extra_cut_sites"] = extra_cuts
            if extra_cuts > 0:
                entry["change_label"] = change + f"（产物含 {extra_cuts} 个背景切点）"
        elif top_sanger_pair:
            prod = top_sanger_pair["product_size"]
            cut_pos = top_sanger_pair["var_offset_in_product"]
            entry["sanger_product_bp"] = prod
            entry["digested_fragments_bp"] = sorted([max(1, cut_pos), max(1, prod - cut_pos)], reverse=True)
            entry["extra_cut_sites"] = 0
        entry["_sort"] = (0 if extra_cuts == 0 else 1, -len(clean_site), ename)
        hits.append(entry)

    hits.sort(key=lambda h: h.pop("_sort"))
    return hits


def _specificity_badge(hits: Optional[int]) -> tuple[str, str]:
    if hits is None:
        return "skipped", "超大基因组已跳过"
    if hits <= 1:
        return "unique", f"唯一特异 ({hits})"
    if hits <= 5:
        return "low_repeat", f"轻度重复 ({hits})"
    return "multi_copy", f"多拷贝风险 ({hits})"


def _check_primer_specificity(
    fasta_path: str,
    primer_seqs: list[str],
    k: int = 15,
    max_genome_bytes: int = 650_000_000,
) -> tuple[bool, dict[str, int]]:
    """
    单遍流式扫描参考基因组，统计每条引物 3' 端 15-mer（正链+反向互补）在全基因组中的出现次数。
    文件体积超过 max_genome_bytes（默认 650 MB）时自动跳过以保障响应速度。
    """
    clean_kmers: list[str] = []
    seen: set[str] = set()
    for seq in primer_seqs:
        s = (seq or "").strip().upper()
        if len(s) < k:
            continue
        tail = s[-k:]
        if any(ch not in "ACGT" for ch in tail):
            continue
        if tail not in seen:
            seen.add(tail)
            clean_kmers.append(tail)
    if not clean_kmers or not fasta_path or not os.path.isfile(fasta_path):
        return False, {}

    abs_p = os.path.abspath(fasta_path)
    try:
        st = os.stat(abs_p)
    except OSError:
        return False, {}

    # 压缩 FASTA 按 ~3.5x 估算解压后体积，避免对多 GB 小麦基因组阻塞前端
    is_gz = abs_p.lower().endswith((".gz", ".bgz"))
    est_size = st.st_size * 4 if is_gz else st.st_size
    if est_size > max_genome_bytes:
        return False, {}

    cache_bucket = (abs_p, st.st_mtime)
    bucket = _SPEC_CACHE.setdefault(cache_bucket, {})
    if len(_SPEC_CACHE) > 8:
        _SPEC_CACHE.clear()
        bucket = _SPEC_CACHE.setdefault(cache_bucket, {})

    missing_kmers = [km for km in clean_kmers if km not in bucket]
    if not missing_kmers:
        return True, {km: bucket[km] for km in clean_kmers}

    # 仅对未缓存的 15-mer 及其反向互补链流式扫描一次基因组
    rc_map = {km: revcomp(km) for km in missing_kmers}
    query_tokens = sorted(set(missing_kmers) | set(rc_map.values()))
    token_counts = {tok: 0 for tok in query_tokens}

    chunk_limit = 16 * 1024 * 1024
    overlap = k - 1

    def _flush_buf(buf_str: str) -> None:
        if len(buf_str) < k:
            return
        for tok in query_tokens:
            if tok in buf_str:
                token_counts[tok] += buf_str.count(tok)

    opener = (lambda p: gzip.open(p, "rt", encoding="ascii", errors="ignore")) if is_gz else (lambda p: open(p, "r", encoding="ascii", errors="ignore"))
    with opener(abs_p) as fh:
        pieces: list[str] = []
        piece_len = 0
        carry = ""
        for raw_line in fh:
            if raw_line.startswith(">"):
                if pieces:
                    _flush_buf(carry + "".join(pieces))
                    pieces.clear()
                    piece_len = 0
                carry = ""
                continue
            cleaned = raw_line.strip().upper()
            if not cleaned:
                continue
            pieces.append(cleaned)
            piece_len += len(cleaned)
            if piece_len >= chunk_limit:
                joined = carry + "".join(pieces)
                _flush_buf(joined)
                carry = joined[-overlap:] if len(joined) >= overlap else joined
                pieces.clear()
                piece_len = 0
        if pieces:
            _flush_buf(carry + "".join(pieces))

    for km in missing_kmers:
        rc_km = rc_map[km]
        bucket[km] = token_counts[km] if rc_km == km else (token_counts[km] + token_counts[rc_km])

    return True, {km: bucket[km] for km in clean_kmers}


def _annotate_specificity(
    sanger_pairs: list[dict[str, Any]],
    kasp_set: Optional[dict[str, Any]],
    dcaps_hits: list[dict[str, Any]],
    checked: bool,
    kmer_counts: dict[str, int],
    k: int = 15,
) -> None:
    def _tag(obj: dict[str, Any], seq_key: str) -> None:
        seq = (obj.get(seq_key) or "").upper()
        km = seq[-k:] if len(seq) >= k else ""
        hits = kmer_counts.get(km) if (checked and km in kmer_counts) else None
        status, label = _specificity_badge(hits)
        obj["genome_hits_15bp"] = hits
        obj["specificity_status"] = status
        obj["specificity_label"] = label

    for pair in sanger_pairs:
        _tag(pair["forward"], "seq")
        _tag(pair["reverse"], "seq")
    if kasp_set:
        _tag(kasp_set["allele1_ref"], "core_seq")
        _tag(kasp_set["allele2_alt"], "core_seq")
        _tag(kasp_set["common_reverse"], "seq")
    for item in dcaps_hits:
        _tag(item, "paired_primer")


def _design_dcaps_primers(
    upstream_seq: str,
    downstream_seq: str,
    ref_allele: str,
    alt_allele: str,
    region_start_1: int,
    var_rel_start: int,
    opt_tm: float = 60.0,
    top_k: int = 3,
) -> list[dict[str, Any]]:
    """
    1-bp 错配 dCAPS 引物设计：在距引物 3' 端 2–5 bp 处引入单个错配（不改动 3' 末端碱基），
    使目标 SNP 在 REF 或 ALT 之一形成差异限制性内切酶切位点，并配对 120–300 bp 扩增引物。
    """
    if len(ref_allele) != 1 or len(alt_allele) != 1 or ref_allele == alt_allele:
        return []
    if len(upstream_seq) < 30 or len(downstream_seq) < 30:
        return []

    compiled_enzymes = [
        (ename, pattern, cut_off, re.compile(f"(?=({pattern}))"), pattern.replace("[ACGT]", "N").replace("[AT]", "W"))
        for ename, (pattern, cut_off) in RESTRICTION_ENZYMES.items()
    ]
    candidates: list[dict[str, Any]] = []
    seen_keys: set[tuple[str, str]] = set()
    var_rel_end = var_rel_start + 1

    # 方向 A：Forward dCAPS（引物 3' 端紧邻 SNP 上游，错配在 SNP 上游 2–5 bp 处）
    if len(upstream_seq) >= 26 and len(downstream_seq) >= 95:
        for mm_from_3p in (2, 3, 4, 5):
            # 取引物长度使 Tm 尽量贴近 opt_tm
            best_len = min(
                (20, 22, 24, 26),
                key=lambda ln: abs(calc_tm_nn(upstream_seq[-ln:]) - opt_tm),
            )
            orig_primer = upstream_seq[-best_len:]
            mm_idx = best_len - mm_from_3p
            orig_base = orig_primer[mm_idx]
            if orig_base not in "ACGT":
                continue
            for alt_base in "ACGT":
                if alt_base == orig_base:
                    continue
                mut_primer = orig_primer[:mm_idx] + alt_base + orig_primer[mm_idx + 1 :]
                pad = 12
                u_win = mut_primer[-pad:]
                d_win = downstream_seq[:pad]
                ref_win = u_win + ref_allele + d_win
                alt_win = u_win + alt_allele + d_win
                snp_pos = len(u_win)
                mm_pos_in_win = snp_pos - mm_from_3p

                for ename, pat, cut_off, rx, clean_site in compiled_enzymes:
                    if (ename, "F") in seen_keys:
                        continue
                    ref_m = [
                        m for m in rx.finditer(ref_win)
                        if m.start() <= mm_pos_in_win and m.start() <= snp_pos and (m.start() + len(m.group(1))) > snp_pos
                    ]
                    alt_m = [
                        m for m in rx.finditer(alt_win)
                        if m.start() <= mm_pos_in_win and m.start() <= snp_pos and (m.start() + len(m.group(1))) > snp_pos
                    ]
                    if bool(ref_m) == bool(alt_m):
                        continue
                    # 匹配下游反向引物（产物 120–280 bp，切掉 ~22 bp 便于电泳分辨）
                    tm_mm = calc_tm_nn(mut_primer)
                    best_rev = None
                    for off in range(95, min(len(downstream_seq) - 18, 255)):
                        for plen in (20, 19, 21, 22, 18):
                            if off + plen > len(downstream_seq):
                                continue
                            rseq = revcomp(downstream_seq[off : off + plen])
                            sc = _score_single_primer(rseq, 20, tm_mm, tm_mm - 5.0, tm_mm + 5.0, 35.0, 65.0)
                            if not sc:
                                continue
                            prod = best_len + 1 + off + plen
                            if not (120 <= prod <= 285):
                                continue
                            pen = sc["penalty"] + abs(sc["tm"] - tm_mm) * 1.5 + abs(prod - 170) * 0.02
                            if best_rev is None or pen < best_rev["pen"]:
                                best_rev = {**sc, "pen": pen, "prod": prod, "dn_len": off + plen}
                    if not best_rev:
                        continue
                    seen_keys.add((ename, "F"))
                    change_type = "LOSS" if ref_m else "GAIN"
                    dn_amp = downstream_seq[: best_rev["dn_len"]]
                    ref_amp = mut_primer + ref_allele + dn_amp
                    alt_amp = mut_primer + alt_allele + dn_amp
                    ref_frags = _simulate_digest(ref_amp, pat, cut_off)
                    alt_frags = _simulate_digest(alt_amp, pat, cut_off)
                    cut_frags = ref_frags if ref_m else alt_frags
                    uncut_frags = alt_frags if ref_m else ref_frags
                    extra_cuts = max(0, len(uncut_frags) - 1)
                    lbl = "LOSS (野生型可切，突变型不可切)" if ref_m else "GAIN (突变型可切，野生型不可切)"
                    if extra_cuts > 0:
                        lbl += f"（产物含 {extra_cuts} 个背景切点）"
                    candidates.append({
                        "direction": "Forward",
                        "enzyme": ename,
                        "recognition_site": clean_site,
                        "change_type": change_type,
                        "change_label": lbl,
                        "mismatch_primer": mut_primer,
                        "mismatch_primer_marked": mut_primer[:mm_idx] + f"[{alt_base.lower()}]" + mut_primer[mm_idx + 1 :],
                        "mismatch_pos_from_3p": mm_from_3p,
                        "paired_primer": best_rev["seq"],
                        "tm_mismatch": tm_mm,
                        "tm_pair": best_rev["tm"],
                        "product_size": best_rev["prod"],
                        "digested_fragments_bp": cut_frags,
                        "ref_fragments_bp": ref_frags,
                        "alt_fragments_bp": alt_frags,
                        "extra_cut_sites": extra_cuts,
                        "rank_key": (0 if extra_cuts == 0 else 1, -len(clean_site), mm_from_3p, best_rev["pen"]),
                    })

    # 方向 B：Reverse dCAPS（反向引物 3' 端紧邻 SNP 下游）
    if len(downstream_seq) >= 26 and len(upstream_seq) >= 95:
        for mm_from_3p in (2, 3, 4, 5):
            best_len = min(
                (20, 22, 24, 26),
                key=lambda ln: abs(calc_tm_nn(revcomp(downstream_seq[:ln])) - opt_tm),
            )
            dn_orig = downstream_seq[:best_len]
            mm_dn_idx = mm_from_3p - 1  # 反链 3' 端第 2–5 位对应正链下游下标 1–4
            orig_base = dn_orig[mm_dn_idx]
            if orig_base not in "ACGT":
                continue
            for alt_base in "ACGT":
                if alt_base == orig_base:
                    continue
                dn_mut = dn_orig[:mm_dn_idx] + alt_base + dn_orig[mm_dn_idx + 1 :]
                mut_rev_primer = revcomp(dn_mut)
                rev_mm_idx = best_len - mm_from_3p
                pad = 12
                u_win = upstream_seq[-pad:]
                d_win = dn_mut[:pad]
                ref_win = u_win + ref_allele + d_win
                alt_win = u_win + alt_allele + d_win
                snp_pos = len(u_win)
                mm_pos_in_win = snp_pos + 1 + mm_dn_idx

                for ename, pat, cut_off, rx, clean_site in compiled_enzymes:
                    if (ename, "R") in seen_keys:
                        continue
                    ref_m = [
                        m for m in rx.finditer(ref_win)
                        if m.start() <= snp_pos and (m.start() + len(m.group(1))) > mm_pos_in_win
                    ]
                    alt_m = [
                        m for m in rx.finditer(alt_win)
                        if m.start() <= snp_pos and (m.start() + len(m.group(1))) > mm_pos_in_win
                    ]
                    if bool(ref_m) == bool(alt_m):
                        continue
                    tm_mm = calc_tm_nn(mut_rev_primer)
                    best_fwd = None
                    for dist in range(95, min(len(upstream_seq), 255)):
                        start_idx = len(upstream_seq) - dist
                        for plen in (20, 19, 21, 22, 18):
                            if start_idx + plen > len(upstream_seq) - 20:
                                continue
                            fseq = upstream_seq[start_idx : start_idx + plen]
                            sc = _score_single_primer(fseq, 20, tm_mm, tm_mm - 5.0, tm_mm + 5.0, 35.0, 65.0)
                            if not sc:
                                continue
                            prod = dist + 1 + best_len
                            if not (120 <= prod <= 285):
                                continue
                            pen = sc["penalty"] + abs(sc["tm"] - tm_mm) * 1.5 + abs(prod - 170) * 0.02
                            if best_fwd is None or pen < best_fwd["pen"]:
                                best_fwd = {**sc, "pen": pen, "prod": prod, "up_dist": dist}
                    if not best_fwd:
                        continue
                    seen_keys.add((ename, "R"))
                    change_type = "LOSS" if ref_m else "GAIN"
                    rev_alt_base = revcomp(alt_base)
                    up_amp = upstream_seq[-best_fwd["up_dist"] :]
                    ref_amp = up_amp + ref_allele + dn_mut
                    alt_amp = up_amp + alt_allele + dn_mut
                    ref_frags = _simulate_digest(ref_amp, pat, cut_off)
                    alt_frags = _simulate_digest(alt_amp, pat, cut_off)
                    cut_frags = ref_frags if ref_m else alt_frags
                    uncut_frags = alt_frags if ref_m else ref_frags
                    extra_cuts = max(0, len(uncut_frags) - 1)
                    lbl = "LOSS (野生型可切，突变型不可切)" if ref_m else "GAIN (突变型可切，野生型不可切)"
                    if extra_cuts > 0:
                        lbl += f"（产物含 {extra_cuts} 个背景切点）"
                    candidates.append({
                        "direction": "Reverse",
                        "enzyme": ename,
                        "recognition_site": clean_site,
                        "change_type": change_type,
                        "change_label": lbl,
                        "mismatch_primer": mut_rev_primer,
                        "mismatch_primer_marked": mut_rev_primer[:rev_mm_idx] + f"[{rev_alt_base.lower()}]" + mut_rev_primer[rev_mm_idx + 1 :],
                        "mismatch_pos_from_3p": mm_from_3p,
                        "paired_primer": best_fwd["seq"],
                        "tm_mismatch": tm_mm,
                        "tm_pair": best_fwd["tm"],
                        "product_size": best_fwd["prod"],
                        "digested_fragments_bp": cut_frags,
                        "ref_fragments_bp": ref_frags,
                        "alt_fragments_bp": alt_frags,
                        "extra_cut_sites": extra_cuts,
                        "rank_key": (0 if extra_cuts == 0 else 1, -len(clean_site), mm_from_3p, best_fwd["pen"]),
                    })

    candidates.sort(key=lambda c: c["rank_key"])
    for c in candidates:
        c.pop("rank_key", None)
    return candidates[:top_k]


def design_variant_markers(
    fasta_path: str,
    chrom: str,
    pos_1: int,
    ref_allele: str,
    alt_allele: str,
    flank_bp: int = 250,
    min_prod: int = 150,
    max_prod: int = 450,
    opt_tm: float = 60.0,
    gene_name: Optional[str] = None,
    effect: Optional[str] = None,
    check_specificity: bool = True,
    known_snp_positions: Optional[set[int]] = None,
) -> dict[str, Any]:
    """端到端提取侧翼序列并生成 Sanger、KASP、CAPS、dCAPS 四合一实验验证标记方案及全基因组特异性校验。"""
    ref_u = ref_allele.strip().upper()
    alt_u = alt_allele.strip().upper()
    flank = max(100, min(int(flank_bp), 1000))

    req_start = max(1, int(pos_1) - flank)
    req_end = int(pos_1) + len(ref_u) - 1 + flank
    full_seq, actual_start, actual_end, chrom_len = extract_fasta_region(fasta_path, chrom, req_start, req_end)

    var_rel_start = int(pos_1) - actual_start
    var_rel_end = var_rel_start + len(ref_u)
    extracted_ref = full_seq[var_rel_start:var_rel_end]
    ref_match = (extracted_ref == ref_u)
    if not ref_u or not alt_u or ref_u == alt_u or any(b not in "ACGT" for b in ref_u + alt_u):
        raise ValueError("REF/ALT 必须是不同的明确 A/C/G/T 序列；不支持符号等位基因。 REF/ALT must be distinct explicit DNA alleles.")
    if not ref_match or var_rel_start < 0 or var_rel_end > len(full_seq):
        raise ValueError(f"REF 与 FASTA 不一致 / REF-FASTA mismatch: {chrom}:{pos_1}, VCF={ref_u}, FASTA={extracted_ref or 'outside contig'}; verify assembly and coordinate.")

    upstream = full_seq[:var_rel_start]
    downstream = full_seq[var_rel_end:]
    bracketed_seq = f"{upstream}[{ref_u}/{alt_u}]{downstream}"

    sanger_pairs = _design_sanger_pairs(
        full_seq=full_seq,
        region_start_1=actual_start,
        var_rel_start=var_rel_start,
        var_rel_end=var_rel_end,
        min_prod=min_prod,
        max_prod=max_prod,
        opt_tm=opt_tm,
        min_tm=opt_tm - 3.5,
        max_tm=opt_tm + 3.5,
    )

    kasp_set = _design_kasp_set(
        upstream_seq=upstream,
        downstream_seq=downstream,
        ref_allele=ref_u,
        alt_allele=alt_u,
        region_start_1=actual_start,
        var_rel_end=var_rel_end,
        opt_tm=opt_tm,
    )

    caps_hits = _scan_caps_enzymes(
        upstream_seq=upstream,
        downstream_seq=downstream,
        ref_allele=ref_u,
        alt_allele=alt_u,
        top_sanger_pair=sanger_pairs[0] if sanger_pairs else None,
    )

    dcaps_hits = _design_dcaps_primers(
        upstream_seq=upstream,
        downstream_seq=downstream,
        ref_allele=ref_u,
        alt_allele=alt_u,
        region_start_1=actual_start,
        var_rel_start=var_rel_start,
        opt_tm=opt_tm,
    )

    spec_checked = False
    if check_specificity:
        seqs_to_check: list[str] = []
        for p in sanger_pairs:
            seqs_to_check.append(p["forward"]["seq"])
            seqs_to_check.append(p["reverse"]["seq"])
        if kasp_set:
            seqs_to_check.extend([
                kasp_set["allele1_ref"]["core_seq"],
                kasp_set["allele2_alt"]["core_seq"],
                kasp_set["common_reverse"]["seq"],
            ])
        for d in dcaps_hits:
            seqs_to_check.append(d["paired_primer"])
        spec_checked, kmer_counts = _check_primer_specificity(fasta_path, seqs_to_check)
        _annotate_specificity(sanger_pairs, kasp_set, dcaps_hits, spec_checked, kmer_counts)

    if known_snp_positions:
        var_pos = int(pos_1)
        def _hits_known(st: int, ed: int) -> bool:
            return any(p != var_pos and st <= p <= ed for p in known_snp_positions)

        for pair in sanger_pairs:
            pair["forward"]["overlaps_known_snp"] = _hits_known(pair["forward"]["genomic_start"], pair["forward"]["genomic_end"])
            pair["reverse"]["overlaps_known_snp"] = _hits_known(pair["reverse"]["genomic_start"], pair["reverse"]["genomic_end"])
            pair["overlaps_known_snp"] = pair["forward"]["overlaps_known_snp"] or pair["reverse"]["overlaps_known_snp"]
        sanger_pairs.sort(key=lambda p: (1 if p.get("overlaps_known_snp") else 0, p["pair_penalty"]))
        if kasp_set and kasp_set.get("common_reverse"):
            cr = kasp_set["common_reverse"]
            cr["overlaps_known_snp"] = _hits_known(cr["genomic_start"], cr["genomic_end"])

    locus_tag = f"{chrom}_{pos_1}_{ref_u}_{alt_u}"
    if gene_name:
        locus_tag = f"{gene_name}_{locus_tag}"

    fasta_export = (
        f">{locus_tag} region={chrom}:{actual_start}-{actual_end} "
        f"variant={chrom}:{pos_1}:{ref_u}>{alt_u}"
        + (f" effect={effect}" if effect else "")
        + "\n"
        + bracketed_seq
    )

    return {
        "variant": {
            "chrom": chrom,
            "pos": int(pos_1),
            "ref": ref_u,
            "alt": alt_u,
            "gene": gene_name or "",
            "effect": effect or "",
            "locus_tag": locus_tag,
        },
        "context": {
            "fasta_name": os.path.basename(fasta_path),
            "region_start": actual_start,
            "region_end": actual_end,
            "chrom_length": chrom_len,
            "extracted_ref": extracted_ref,
            "ref_matches_fasta": ref_match,
            "upstream": upstream,
            "downstream": downstream,
            "bracketed_seq": bracketed_seq,
            "fasta_export": fasta_export,
            "gc_context": round(gc_percent(full_seq), 1),
        },
        "sanger_primers": sanger_pairs,
        "kasp_primers": kasp_set,
        "caps_enzymes": caps_hits,
        "dcaps_primers": dcaps_hits,
        "specificity_checked": spec_checked,
    }


def design_batch_variant_markers(
    fasta_path: str,
    variants: list[dict[str, Any]],
    flank_bp: int = 250,
    min_prod: int = 150,
    max_prod: int = 450,
    opt_tm: float = 60.0,
) -> dict[str, Any]:
    """批量设计最多 20 个候选位点引物，共享单次全基因组 15-mer 特异性扫描，并生成汇总合成单 CSV。"""
    results: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    all_seqs: list[str] = []

    for item in variants[:20]:
        try:
            res = design_variant_markers(
                fasta_path=fasta_path,
                chrom=str(item["chrom"]),
                pos_1=int(item["pos"]),
                ref_allele=str(item["ref"]),
                alt_allele=str(item["alt"]),
                flank_bp=flank_bp,
                min_prod=min_prod,
                max_prod=max_prod,
                opt_tm=opt_tm,
                gene_name=item.get("gene"),
                effect=item.get("effect"),
                check_specificity=False,
            )
            results.append(res)
            for p in res["sanger_primers"]:
                all_seqs.extend([p["forward"]["seq"], p["reverse"]["seq"]])
            if res["kasp_primers"]:
                kp = res["kasp_primers"]
                all_seqs.extend([kp["allele1_ref"]["core_seq"], kp["allele2_alt"]["core_seq"], kp["common_reverse"]["seq"]])
            for d in res["dcaps_primers"]:
                all_seqs.append(d["paired_primer"])
        except Exception as exc:
            errors.append({"variant": item, "error": str(exc)})

    spec_checked, kmer_counts = _check_primer_specificity(fasta_path, all_seqs)
    for res in results:
        _annotate_specificity(
            res["sanger_primers"], res["kasp_primers"], res["dcaps_primers"], spec_checked, kmer_counts
        )
        res["specificity_checked"] = spec_checked

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([
        "Locus_Tag", "Chrom", "Pos", "Ref_Alt", "Gene", "Marker_Type",
        "Primer_Name", "Sequence_5_to_3", "Length_bp", "Tm_C", "GC_pct",
        "Product_bp", "Genome_15mer_Hits", "Note",
    ])
    for res in results:
        v = res["variant"]
        tag = v["locus_tag"]
        ra = f"{v['ref']}>{v['alt']}"
        if res["sanger_primers"]:
            p = res["sanger_primers"][0]
            writer.writerow([
                tag, v["chrom"], v["pos"], ra, v["gene"], "Sanger",
                f"{tag}_Sanger_F", p["forward"]["seq"], p["forward"]["length"], p["forward"]["tm"],
                p["forward"]["gc"], p["product_size"], p["forward"].get("genome_hits_15bp", ""),
                p["forward"].get("specificity_label", ""),
            ])
            writer.writerow([
                tag, v["chrom"], v["pos"], ra, v["gene"], "Sanger",
                f"{tag}_Sanger_R", p["reverse"]["seq"], p["reverse"]["length"], p["reverse"]["tm"],
                p["reverse"]["gc"], p["product_size"], p["reverse"].get("genome_hits_15bp", ""),
                p["reverse"].get("specificity_label", ""),
            ])
        if res["kasp_primers"]:
            kp = res["kasp_primers"]
            for name, obj, seq_k, note in [
                (f"{tag}_KASP_A1_FAM", kp["allele1_ref"], "full_seq_with_tail", f"FAM({v['ref']})"),
                (f"{tag}_KASP_A2_HEX", kp["allele2_alt"], "full_seq_with_tail", f"HEX({v['alt']})"),
                (f"{tag}_KASP_CommonR", kp["common_reverse"], "seq", "Common Reverse"),
            ]:
                writer.writerow([
                    tag, v["chrom"], v["pos"], ra, v["gene"], "KASP",
                    name, obj[seq_k], len(obj[seq_k]), obj["tm"], obj["gc"],
                    kp["product_size_ref"], obj.get("genome_hits_15bp", ""), note,
                ])
        if res["caps_enzymes"]:
            c0 = res["caps_enzymes"][0]
            writer.writerow([
                tag, v["chrom"], v["pos"], ra, v["gene"], "CAPS",
                c0["enzyme"], c0["recognition_site"], len(c0["recognition_site"]), "", "",
                c0.get("sanger_product_bp", ""), "", c0["change_label"],
            ])
        elif res["dcaps_primers"]:
            d0 = res["dcaps_primers"][0]
            writer.writerow([
                tag, v["chrom"], v["pos"], ra, v["gene"], "dCAPS",
                f"{tag}_dCAPS_{d0['enzyme']}_{d0['direction'][0]}", d0["mismatch_primer"],
                len(d0["mismatch_primer"]), d0["tm_mismatch"], "", d0["product_size"], "",
                f"{d0['enzyme']}({d0['recognition_site']}) {d0['change_type']} · 3'第{d0['mismatch_pos_from_3p']}位错配",
            ])
            writer.writerow([
                tag, v["chrom"], v["pos"], ra, v["gene"], "dCAPS",
                f"{tag}_dCAPS_{d0['enzyme']}_Pair", d0["paired_primer"],
                len(d0["paired_primer"]), d0["tm_pair"], "", d0["product_size"],
                d0.get("genome_hits_15bp", ""), d0.get("specificity_label", ""),
            ])

    return {
        "count": len(results),
        "errors": errors,
        "specificity_checked": spec_checked,
        "results": results,
        "csv_text": "\ufeff" + buf.getvalue(),
    }
