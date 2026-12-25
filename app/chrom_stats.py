"""按染色体统计 SNP-index / ΔSNP-index 汇总表、全位点明细解析与 Excel 友好导出引擎。"""

from __future__ import annotations

import csv
import gzip
from functools import lru_cache
from itertools import islice
import io
import json
import os
import re
import threading
from collections import OrderedDict
from typing import Any, Optional

import numpy as np

from app.result_cache import get as _cache_get, put as _cache_put
from app.result_export import csv_chunks


def _natural_chrom_key(name: str) -> tuple:
    parts = re.split(r"(\d+)", str(name))
    return tuple(int(p) if p.isdigit() else p.lower() for p in parts)


def _open_maybe_gz(path: str):
    if path.lower().endswith((".gz", ".bgz")):
        return gzip.open(path, "rt", encoding="utf-8", errors="replace")
    return open(path, "r", encoding="utf-8", errors="replace")


def _extract_vcf_site_meta(
    vcf_path: Optional[str],
    target_keys: Optional[set[tuple[str, int]]] = None,
) -> dict[tuple[str, int], dict[str, str]]:
    """流式扫描 VCF，仅提取目标保留位点的 REF/ALT 以及 ANN/EFF 基因注释信息（避免全量 VCF 常驻内存）。"""
    meta: dict[tuple[str, int], dict[str, str]] = {}
    if target_keys is not None and not target_keys:
        return meta
    if not vcf_path or not os.path.isfile(vcf_path):
        return meta
    ambiguous = set()
    try:
        with _open_maybe_gz(vcf_path) as fh:
            for line in fh:
                if not line or line.startswith("#"):
                    continue
                head = line.split("\t", 2)
                if len(head) < 2:
                    continue
                chrom = head[0]
                try:
                    pos = int(head[1])
                except ValueError:
                    continue
                key = (chrom, pos)
                if (target_keys is not None and key not in target_keys) or key in ambiguous:
                    continue
                parts = line.rstrip("\r\n").split("\t", 8)
                if len(parts) < 8:
                    continue
                ref = parts[3]
                alt = parts[4].split(",")[0]
                info = parts[7]
                gene = ""
                effect = ""
                impact = ""
                hgvs_p = ""
                # 解析 SnpEff / MutMap 内置 GFF3 的 ANN= 字段
                for item in info.split(";"):
                    if item.startswith("ANN="):
                        ann_first = item[4:].split(",")[0]
                        fields = ann_first.split("|")
                        if len(fields) >= 4:
                            effect = fields[1]
                            impact = fields[2]
                            gene = fields[3]
                            if len(fields) >= 11:
                                hgvs_p = fields[10]
                        break
                if key in meta:
                    # Legacy SNP-index rows lack alleles; never attach a guessed record.
                    ambiguous.add(key)
                    meta.pop(key, None)
                elif "," in parts[4]:
                    ambiguous.add(key)
                else:
                    meta[key] = {
                        "ref": ref,
                        "alt": alt,
                        "gene": gene,
                        "effect": effect,
                        "impact": impact,
                        "hgvs_p": hgvs_p,
                    }
    except (OSError, EOFError) as exc:
        raise ValueError(f"Cannot read VCF annotations: {vcf_path}") from exc
    if ambiguous:
        print(f"[染色体统计 / Chromosome statistics] {len(ambiguous):,} ambiguous coordinates: allele annotation omitted (legacy fallback).", flush=True)
    return meta


def _iter_snp_index(snp_path: str):
    """解析 MutMap v3.0.0 输出的无表头 tables/snp_index.tsv（自动兼容 7 列无注释与 8 列有注释）。"""
    if not os.path.isfile(snp_path):
        return

    with open(snp_path, "r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            s = line.strip()
            if not s:
                continue
            parts = s.split("\t")
            # 跳过可能的表头行
            if parts[0].upper() in ("CHROM", "#CHROM"):
                continue
            if len(parts) >= 8:
                chrom = parts[0]
                try:
                    pos = int(float(parts[1]))
                    depth = int(float(parts[4]))
                    p99 = float(parts[5])
                    p95 = float(parts[6])
                    idx_val = float(parts[7])
                except ValueError:
                    continue
                vtype = parts[2].lower()
                impact = parts[3].upper()
            elif len(parts) == 7:
                chrom = parts[0]
                try:
                    pos = int(float(parts[1]))
                    depth = int(float(parts[3]))
                    p99 = float(parts[4])
                    p95 = float(parts[5])
                    idx_val = float(parts[6])
                except ValueError:
                    continue
                vtype = parts[2].lower()
                impact = ""
            else:
                continue

            yield {
                "chrom": chrom,
                "pos": pos,
                "variant": vtype,
                "impact": impact,
                "depth": depth,
                "p99": round(p99, 4),
                "p95": round(p95, 4),
                "snp_index": round(idx_val, 4),
            }


def _parse_peak_windows(win_path: str, is_plus: bool = False) -> dict[str, tuple[int, float]]:
    """从 tables/sliding_window.tsv 提取每条染色体的最高滑窗峰值位置与均值（MutMap+ 按 |ΔSNP-index| 取峰并保留正负号）。"""
    peaks: dict[str, tuple[int, float]] = {}
    if not os.path.isfile(win_path):
        return peaks
    with open(win_path, "r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            s = line.strip()
            if not s:
                continue
            parts = s.split("\t")
            if len(parts) < 5 or parts[0].upper() in ("CHROM", "#CHROM"):
                continue
            try:
                chrom = parts[0]
                pos = int(float(parts[1]))
                val = float(parts[4])
                if np.isnan(val):
                    continue
            except ValueError:
                continue
            cur = peaks.get(chrom)
            if cur is None:
                peaks[chrom] = (pos, round(val, 4))
            else:
                new_score = abs(val) if is_plus else val
                cur_score = abs(cur[1]) if is_plus else cur[1]
                if new_score > cur_score:
                    peaks[chrom] = (pos, round(val, 4))
    return peaks


def _parse_candidate_region_counts(reg_path: str) -> dict[str, int]:
    counts: dict[str, int] = {}
    if not os.path.isfile(reg_path):
        return counts
    try:
        with open(reg_path, "r", encoding="utf-8", errors="replace") as fh:
            reader = csv.DictReader(fh, delimiter="\t")
            for row in reader:
                c = (row.get("CHROM") or "").strip()
                if c:
                    counts[c] = counts.get(c, 0) + 1
    except Exception:
        pass
    return counts


def _bin_labels(is_plus: bool) -> list[dict[str, str]]:
    if is_plus:
        return [
            {"key": "b0", "label": "≤ -0.5"},
            {"key": "b1", "label": "-0.5 ~ -0.2"},
            {"key": "b2", "label": "-0.2 ~ 0.2"},
            {"key": "b3", "label": "0.2 ~ 0.5"},
            {"key": "b4", "label": "≥ 0.5"},
        ]
    return [
        {"key": "b0", "label": "< 0.3"},
        {"key": "b1", "label": "0.3 ~ 0.5"},
        {"key": "b2", "label": "0.5 ~ 0.7"},
        {"key": "b3", "label": "0.7 ~ 0.9"},
        {"key": "b4", "label": "≥ 0.9"},
    ]


def _compute_bins(vals: np.ndarray, is_plus: bool) -> dict[str, int]:
    if vals.size == 0:
        return {"b0": 0, "b1": 0, "b2": 0, "b3": 0, "b4": 0}
    if is_plus:
        return {
            "b0": int(np.sum(vals <= -0.5)),
            "b1": int(np.sum((vals > -0.5) & (vals <= -0.2))),
            "b2": int(np.sum((vals > -0.2) & (vals < 0.2))),
            "b3": int(np.sum((vals >= 0.2) & (vals < 0.5))),
            "b4": int(np.sum(vals >= 0.5)),
        }
    return {
        "b0": int(np.sum(vals < 0.3)),
        "b1": int(np.sum((vals >= 0.3) & (vals < 0.5))),
        "b2": int(np.sum((vals >= 0.5) & (vals < 0.7))),
        "b3": int(np.sum((vals >= 0.7) & (vals < 0.9))),
        "b4": int(np.sum(vals >= 0.9)),
    }


class _Group:
    def __init__(self):
        from array import array
        self.depths = array("d")
        self.values = array("d")
        self.snps = self.p95 = self.p99 = self.high = self.high_mod = 0

    def add(self, depth, value, variant, sig, impact):
        self.depths.append(depth)
        self.values.append(value)
        self.snps += variant == "snp"
        self.p99 += sig == "p99"
        self.p95 += sig != "ns"
        self.high += impact == "HIGH"
        self.high_mod += impact in ("HIGH", "MODERATE")

    def extend(self, other):
        self.depths.extend(other.depths)
        self.values.extend(other.values)
        for attr in ("snps", "p95", "p99", "high", "high_mod"):
            setattr(self, attr, getattr(self, attr) + getattr(other, attr))


def _summarize_group(chrom_label, group, is_plus, peak_win, n_regions):
    depths = np.frombuffer(group.depths, dtype=np.float64)
    vals = np.frombuffer(group.values, dtype=np.float64)
    n_sites, n_snps = len(vals), group.snps
    n_indels = n_sites - n_snps
    n_p99, n_p95_total = group.p99, group.p95
    n_high_mod, n_high = group.high_mod, group.high
    bins = _compute_bins(vals, is_plus)
    return {
        "chrom": chrom_label,
        "n_sites": n_sites,
        "n_snps": n_snps,
        "n_indels": n_indels,
        "mean_depth": round(float(np.mean(depths)), 1) if n_sites else 0.0,
        "median_depth": round(float(np.median(depths)), 1) if n_sites else 0.0,
        "mean_index": round(float(np.mean(vals)), 4) if n_sites else 0.0,
        "median_index": round(float(np.median(vals)), 4) if n_sites else 0.0,
        "min_index": round(float(np.min(vals)), 4) if n_sites else 0.0,
        "max_index": round(float(np.max(vals)), 4) if n_sites else 0.0,
        "n_p95": n_p95_total,
        "pct_p95": round(100.0 * n_p95_total / n_sites, 2) if n_sites else 0.0,
        "n_p99": n_p99,
        "pct_p99": round(100.0 * n_p99 / n_sites, 2) if n_sites else 0.0,
        "bins": bins,
        "peak_win_pos": peak_win[0] if peak_win else None,
        "peak_win_index": peak_win[1] if peak_win else None,
        "n_candidate_regions": n_regions,
        "n_high_mod": n_high_mod,
        "n_high": n_high,
    }


def build_chrom_snp_index_stats(
    out_dir: str,
    mode: str = "mutmap",
    vcf_path: Optional[str] = None,
    kept_sites=None,
) -> dict[str, Any]:
    """
    从 MutMap 输出目录计算按染色体 SNP-index / ΔSNP-index 统计汇总表与全位点明细表，
    并自动持久化为 Excel 友好的 UTF-8 BOM CSV、TSV 与 JSON 文件。
    """
    is_plus = mode == "mutmap_plus"
    tables_dir = os.path.join(out_dir, "tables")
    os.makedirs(tables_dir, exist_ok=True)

    snp_path = os.path.join(tables_dir, "snp_index.tsv")
    win_path = os.path.join(tables_dir, "sliding_window.tsv")
    reg_path = os.path.join(out_dir, "candidates", "candidate_regions.tsv")

    # 优先使用注释后的 VCF，其次回退到显式传入的 VCF 或上级目录中的 prepared_input.vcf.gz
    cand_vcfs = [
        os.path.join(out_dir, "vcf", "mutmap.annotated.vcf.gz"),
        vcf_path or "",
        os.path.join(os.path.dirname(out_dir), "prepared_input.vcf.gz"),
    ]
    active_vcf = next((p for p in cand_vcfs if p and os.path.isfile(p)), None)

    peak_windows = _parse_peak_windows(win_path, is_plus=is_plus)
    region_counts = _parse_candidate_region_counts(reg_path)
    bin_defs = _bin_labels(is_plus)
    metric_name = "ΔSNP-index" if is_plus else "SNP-index"
    grouped = {}
    use_buffer = kept_sites is not None and kept_sites.enabled
    # The engine emits ordered rows. Older, possibly unsorted files retain the
    # compatibility path. Avoid multiple full-size lists of dictionaries.
    if use_buffer:
        rows_iter = list(_iter_snp_index(snp_path))
        # 若检测到 contig 未按自然序排列，分组自然排序后再写 CSV，保持快慢分页路径一致
        prev_key = None
        need_sort = False
        for r in rows_iter:
            ck = (_natural_chrom_key(r["chrom"]), r["pos"])
            if prev_key is not None and ck < prev_key:
                need_sort = True
                break
            prev_key = ck
        if need_sort:
            rows_iter.sort(key=lambda x: (_natural_chrom_key(x["chrom"]), x["pos"]))
        rows = rows_iter
    else:
        rows = list(_iter_snp_index(snp_path))
        rows.sort(key=lambda x: (_natural_chrom_key(x["chrom"]), x["pos"]))
        vcf_meta = _extract_vcf_site_meta(active_vcf, {(r["chrom"], r["pos"]) for r in rows})

    # 2. 导出全基因组（按染色体排序）所有 SNP 系数位点明细表（UTF-8 BOM CSV）
    sites_csv_path = os.path.join(tables_dir, "snp_index_sites_by_chrom.csv")
    site_headers = [
        "CHROM",
        "POS",
        "REF",
        "ALT",
        "VARIANT",
        "DEPTH",
        metric_name,
        "P95",
        "P99",
        "SIGNIFICANCE",
        "IMPACT",
        "GENE",
        "EFFECT",
        "HGVS_P",
    ]
    with open(sites_csv_path, "w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(site_headers)
        for i, r in enumerate(rows, 1):
            chrom, pos = r["chrom"], r["pos"]
            if chrom not in grouped:
                grouped[chrom] = _Group()
            group = grouped[chrom]
            value, p95, p99 = r["snp_index"], r["p95"], r["p99"]
            score = abs(value) if is_plus else value
            sig = "p99" if score > abs(p99) + 1e-12 else ("p95" if score > abs(p95) + 1e-12 else "ns")
            if use_buffer:
                ref, alt, _, info = kept_sites.row(chrom, len(group.values), pos, r["variant"])
                gene = effect = hgvs_p = ""
                impact = r["impact"]
                if info:
                    ann = next((t[4:] for t in info.split(";") if t.startswith("ANN=")), "")
                    fields = ann.split(",", 1)[0].split("|")
                    if len(fields) >= 4:
                        effect, gene = fields[1], fields[3]
                        impact = impact or fields[2]
                        hgvs_p = fields[10] if len(fields) > 10 else ""
            else:
                m = vcf_meta.get((chrom, pos), {})
                ref, alt = m.get("ref", ""), m.get("alt", "")
                gene, effect, hgvs_p = m.get("gene", ""), m.get("effect", ""), m.get("hgvs_p", "")
                impact = r["impact"] or m.get("impact", "")
            group.add(r["depth"], value, r["variant"], sig, impact)
            writer.writerow([chrom, pos, ref, alt, r["variant"], r["depth"], value, p95, p99,
                             sig, impact, gene, effect, hgvs_p])
            if i % 100000 == 0:
                print(f"[染色体统计] 已导出 {i:,} 个位点", flush=True)

    chrom_rows = []
    combined = _Group()
    for c in sorted(grouped, key=_natural_chrom_key):
        group = grouped[c]
        chrom_rows.append(_summarize_group(c, group, is_plus, peak_windows.get(c), region_counts.get(c, 0)))
        combined.extend(group)
    global_peak = max(peak_windows.values(), key=lambda x: abs(x[1]) if is_plus else x[1], default=None)
    total_row = _summarize_group("全基因组总计", combined, is_plus, global_peak, sum(region_counts.values()))

    # 1. 导出按染色体汇总表（UTF-8 BOM CSV + TSV，Excel 双击打开不乱码）
    summary_headers = [
        "CHROM",
        "Total_Sites",
        "SNPs",
        "INDELs",
        "Mean_Depth",
        "Median_Depth",
        f"Mean_{metric_name}",
        f"Median_{metric_name}",
        f"Min_{metric_name}",
        f"Max_{metric_name}",
        "Sig_p95_Sites",
        "Sig_p95_Pct(%)",
        "Sig_p99_Sites",
        "Sig_p99_Pct(%)",
        *[f"Bin_{b['label']}" for b in bin_defs],
        "Peak_Window_Pos",
        f"Peak_Window_{metric_name}",
        "Candidate_Regions",
        "HIGH_MOD_Variants",
    ]

    def _row_to_export_vals(r: dict[str, Any]) -> list[Any]:
        return [
            r["chrom"],
            r["n_sites"],
            r["n_snps"],
            r["n_indels"],
            r["mean_depth"],
            r["median_depth"],
            r["mean_index"],
            r["median_index"],
            r["min_index"],
            r["max_index"],
            r["n_p95"],
            r["pct_p95"],
            r["n_p99"],
            r["pct_p99"],
            r["bins"]["b0"],
            r["bins"]["b1"],
            r["bins"]["b2"],
            r["bins"]["b3"],
            r["bins"]["b4"],
            r["peak_win_pos"] if r["peak_win_pos"] is not None else "",
            r["peak_win_index"] if r["peak_win_index"] is not None else "",
            r["n_candidate_regions"],
            r["n_high_mod"],
        ]

    summary_csv_path = os.path.join(tables_dir, "chrom_snp_index_summary.csv")
    export_rows = [*chrom_rows, total_row] if chrom_rows else []

    with open(summary_csv_path, "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(summary_headers)
        for r in export_rows:
            w.writerow(_row_to_export_vals(r))

    payload = {
        "enabled": bool(chrom_rows),
        "mode": mode,
        "metric_name": metric_name,
        "bin_defs": bin_defs,
        "chroms": chrom_rows,
        "total": total_row,
        "summary_csv_rel": "tables/chrom_snp_index_summary.csv",
        "summary_tsv_rel": None,
        "sites_csv_rel": "tables/snp_index_sites_by_chrom.csv",
    }

    stats_json_path = os.path.join(tables_dir, "chrom_snp_index_stats.json")
    with open(stats_json_path, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=2)

    return payload


def load_or_build_chrom_stats(out_dir: str, mode: str = "mutmap") -> Optional[dict[str, Any]]:
    """读取缓存的染色体 SNP 系数统计；如为历史旧任务尚未生成，则按需即时补算。"""
    stats_json = os.path.join(out_dir, "tables", "chrom_snp_index_stats.json")
    sites_csv = os.path.join(out_dir, "tables", "snp_index_sites_by_chrom.csv")
    snp_tsv = os.path.join(out_dir, "tables", "snp_index.tsv")
    if os.path.isfile(stats_json) and os.path.isfile(sites_csv):
        try:
            with open(stats_json, "r", encoding="utf-8") as fh:
                return json.load(fh)
        except Exception:
            pass
    if os.path.isfile(snp_tsv):
        try:
            return build_chrom_snp_index_stats(out_dir, mode=mode)
        except Exception:
            return None
    return None


@lru_cache(maxsize=32)
def _scan_impacts(path, modified_ns, changed_ns, size):
    total = high = moderate = 0
    with open(path, encoding="utf-8-sig", errors="replace", newline="") as fh:
        reader = csv.reader(fh, delimiter="\t")
        header = [field.upper() for field in next(reader, [])]
        ix = header.index("IMPACT") if "IMPACT" in header else len(header)
        for values in reader:
            if not values:
                continue
            total += 1
            label = values[ix].strip().upper() if ix < len(values) else ""
            high += label == "HIGH"
            moderate += label == "MODERATE"
    return total, high, moderate


def candidate_counts(path):
    try:
        st = os.stat(path)
    except FileNotFoundError:
        return dict(total=0, high=0, moderate=0)
    total, high, moderate = _scan_impacts(os.path.abspath(path), st.st_mtime_ns, st.st_ctime_ns, st.st_size)
    return dict(total=total, high=high, moderate=moderate)


def _load_cached_chrom_sites(sites_csv: str) -> list[dict[str, Any]]:
    if not os.path.isfile(sites_csv):
        return []
    st = os.stat(sites_csv)
    cache_key = ("chrom_sites", os.path.abspath(sites_csv), st.st_mtime_ns, st.st_ctime_ns, st.st_size)
    cached = _cache_get(cache_key)
    if cached is not None:
        return cached
    rows = list(_iter_chrom_sites(sites_csv))
    _cache_put(cache_key, rows)
    return rows


def _iter_chrom_sites(sites_csv):
    with open(sites_csv, "r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.reader(fh)
        header = next(reader, None)
        if not header:
            return []
        for row in reader:
            if len(row) < 14:
                continue
            try:
                r_pos = int(row[1])
                r_depth = int(row[5])
                r_idx = float(row[6])
                r_p95 = float(row[7])
                r_p99 = float(row[8])
            except ValueError:
                continue
            r_chrom = row[0]
            r_sig = row[9].lower()
            yield {
                "chrom": r_chrom,
                "pos": r_pos,
                "ref": row[2],
                "alt": row[3],
                "variant": row[4],
                "depth": r_depth,
                "snp_index": r_idx,
                "p95": r_p95,
                "p99": r_p99,
                "sig": r_sig,
                "impact": row[10],
                "gene": row[11],
                "effect": row[12],
                "hgvs_p": row[13],
                "_hay": f"{r_chrom} {r_pos} {row[11]} {row[12]} {row[13]} {row[10]}".lower(),
                "_raw": row[:14],
            }


def _strip_tx_suffix(token: str) -> str:
    return re.sub(r"\.\d+$", "", str(token or "").strip())


def _load_out_pheno_lookup(out_dir: str) -> dict[str, dict[str, Any]]:
    try:
        from app.compare_analyzer import _load_compare_pheno_lookup

        return _load_compare_pheno_lookup(out_dir)
    except Exception:
        return {}


def _lookup_pheno_hit(ph_map: dict[str, dict[str, Any]], *names: Any) -> Optional[dict[str, Any]]:
    if not ph_map:
        return None
    for raw in names:
        low = str(raw or "").strip().lower()
        if not low:
            continue
        hit = ph_map.get(low) or ph_map.get(_strip_tx_suffix(low))
        if hit is not None:
            return hit
    return None


def _matching_gene_ids_from_out_pheno(out_dir: str, kw: str) -> set[str]:
    if not kw:
        return set()
    try:
        from app.compare_analyzer import _load_compare_pheno_lookup, _matching_gene_ids_from_pheno

        return _matching_gene_ids_from_pheno(_load_compare_pheno_lookup(out_dir), kw)
    except Exception:
        return set()


def _gene_in_extra_ids(extra_gids: set[str], *names: Any) -> bool:
    if not extra_gids:
        return False
    for raw in names:
        low = str(raw or "").strip().lower()
        if not low:
            continue
        if low in extra_gids or _strip_tx_suffix(low) in extra_gids:
            return True
    return False


def query_chrom_sites(
    out_dir: str,
    mode: str = "mutmap",
    chrom: str = "ALL",
    sig: str = "ALL",
    min_index: Optional[float] = None,
    search: str = "",
    sort_by: str = "pos",
    sort_dir: str = "asc",
    page: int = 1,
    page_size: int = 100,
) -> dict[str, Any]:
    """按染色体、显著性、最小 SNP 系数阈值、关键词与排序方式快速分页检索位点明细。"""
    stats = load_or_build_chrom_stats(out_dir, mode=mode)
    sites_csv = os.path.join(out_dir, "tables", "snp_index_sites_by_chrom.csv")
    if not stats or not os.path.isfile(sites_csv):
        return {"total": 0, "page": 1, "page_size": page_size, "total_pages": 1, "items": []}

    is_plus = mode == "mutmap_plus"
    chrom_f = (chrom or "ALL").strip()
    sig_f = (sig or "ALL").strip().lower()
    q = (search or "").strip().lower()
    ph_lookup = _load_out_pheno_lookup(out_dir)

    def _enrich_site_items(rows_page: list[dict[str, Any]]) -> list[dict[str, Any]]:
        if not rows_page or not ph_lookup:
            return rows_page
        out_items = []
        for it in rows_page:
            ph = _lookup_pheno_hit(ph_lookup, it.get("gene"))
            if ph and ph.get("symbol"):
                nit = dict(it)
                nit["pheno_symbol"] = str(ph.get("symbol") or "")
                out_items.append(nit)
            else:
                out_items.append(it)
        return out_items

    # The generated CSV is in natural chromosome / ascending position order.
    # For this common view, the summary already has the exact row count.
    if (sort_by or "pos").lower() == "pos" and (sort_dir or "asc").lower() == "asc" and not q and min_index is None:
        summary = (stats.get("total") if chrom_f.upper() in ("", "ALL") else
                   next((r for r in stats.get("chroms", []) if r.get("chrom") == chrom_f), {})) or {}
        count_field = {"p95": "n_p95", "p99": "n_p99"}.get(sig_f, "n_sites")
        if count_field in summary:
            total = int(summary[count_field])
            ps = max(10, min(500, int(page_size)))
            total_pages = max(1, (total + ps - 1) // ps)
            pg = max(1, min(total_pages, int(page)))
            def matching():
                for item in _iter_chrom_sites(sites_csv):
                    if chrom_f.upper() not in ("", "ALL") and item["chrom"] != chrom_f:
                        continue
                    if sig_f == "p95" and item["sig"] not in ("p95", "p99"):
                        continue
                    if sig_f == "p99" and item["sig"] != "p99":
                        continue
                    yield item
            items = [{k:v for k, v in r.items() if not k.startswith("_")}
                     for r in islice(matching(), (pg-1)*ps, min(total, pg*ps))]
            return dict(total=total, page=pg, page_size=ps, total_pages=total_pages,
                        metric_name=stats.get("metric_name", "SNP-index"), items=_enrich_site_items(items))

    extra_gids = _matching_gene_ids_from_out_pheno(out_dir, q) if q else set()
    all_rows = (_iter_chrom_sites(sites_csv) if os.path.getsize(sites_csv) > 4 * 1024**2 else _load_cached_chrom_sites(sites_csv))
    matched: list[dict[str, Any]] = []
    for r in all_rows:
        if chrom_f and chrom_f.upper() != "ALL" and r["chrom"] != chrom_f:
            continue
        r_sig = r["sig"]
        if sig_f == "p99" and r_sig != "p99":
            continue
        if sig_f == "p95" and r_sig not in ("p95", "p99"):
            continue
        if min_index is not None:
            cmp_val = abs(r["snp_index"]) if is_plus else r["snp_index"]
            if cmp_val < min_index:
                continue
        if q and (q not in r["_hay"]) and not _gene_in_extra_ids(extra_gids, r.get("gene")):
            continue
        matched.append({k: v for k, v in r.items() if not k.startswith("_")})

    reverse = (sort_dir or "asc").lower() == "desc"
    sb = (sort_by or "pos").lower()
    if sb == "snp_index":
        matched.sort(
            key=lambda x: (abs(x["snp_index"]) if is_plus else x["snp_index"], x["depth"]),
            reverse=reverse,
        )
    elif sb == "depth":
        matched.sort(key=lambda x: (x["depth"], abs(x["snp_index"]) if is_plus else x["snp_index"]), reverse=reverse)
    elif sb == "sig":
        rank = {"p99": 0, "p95": 1, "ns": 2}
        matched.sort(
            key=lambda x: (rank.get(x["sig"], 9), -(abs(x["snp_index"]) if is_plus else x["snp_index"])),
            reverse=reverse,
        )
    else:
        matched.sort(key=lambda x: (_natural_chrom_key(x["chrom"]), x["pos"]), reverse=reverse)

    total = len(matched)
    ps = max(10, min(500, int(page_size)))
    total_pages = max(1, (total + ps - 1) // ps)
    pg = max(1, min(total_pages, int(page)))
    start = (pg - 1) * ps
    end = start + ps

    return {
        "total": total,
        "page": pg,
        "page_size": ps,
        "total_pages": total_pages,
        "metric_name": stats.get("metric_name", "SNP-index"),
        "items": _enrich_site_items(matched[start:end]),
    }


def stream_filtered_chrom_sites_csv(
    out_dir: str,
    mode: str = "mutmap",
    chrom: str = "ALL",
    sig: str = "ALL",
    min_index: Optional[float] = None,
    search: str = "",
):
    """按当前筛选条件（如单条染色体或全部染色体）生成 UTF-8 BOM CSV 字节流供下载。"""
    stats = load_or_build_chrom_stats(out_dir, mode=mode)
    sites_csv = os.path.join(out_dir, "tables", "snp_index_sites_by_chrom.csv")
    metric_name = (stats or {}).get("metric_name", "SNP-index")
    is_plus = mode == "mutmap_plus"
    chrom_f = (chrom or "ALL").strip()
    sig_f = (sig or "ALL").strip().lower()
    q = (search or "").strip().lower()
    extra_gids = _matching_gene_ids_from_out_pheno(out_dir, q) if q else set()

    headers = [
        "CHROM", "POS", "REF", "ALT", "VARIANT", "DEPTH",
        metric_name, "P95", "P99", "SIGNIFICANCE", "IMPACT", "GENE", "EFFECT", "HGVS_P",
    ]
    def rows():
        for r in (_iter_chrom_sites(sites_csv) if os.path.isfile(sites_csv) else ()):
            if chrom_f and chrom_f.upper() != "ALL" and r["chrom"] != chrom_f:
                continue
            r_sig = r["sig"]
            if sig_f == "p99" and r_sig != "p99":
                continue
            if sig_f == "p95" and r_sig not in ("p95", "p99"):
                continue
            if min_index is not None:
                cmp_val = abs(r["snp_index"]) if is_plus else r["snp_index"]
                if cmp_val < min_index:
                    continue
            if q and (q not in r["_hay"]) and not _gene_in_extra_ids(extra_gids, r.get("gene")):
                continue
            yield r["_raw"]

    tag = chrom_f if (chrom_f and chrom_f.upper() != "ALL") else "all_chroms"
    filename = f"snp_index_sites_{tag}.csv"
    return filename, csv_chunks(headers, rows())


def export_filtered_chrom_sites_csv(*args, **kwargs):
    filename, chunks = stream_filtered_chrom_sites_csv(*args, **kwargs)
    return filename, b"".join(chunks)


def _load_window_params(out_dir: str) -> tuple[Optional[float], Optional[float]]:
    """从 summary.json 读取解析后的滑窗大小 (kb) 与步长 (kb)。"""
    summary_path = os.path.join(out_dir, "summary.json")
    if not os.path.isfile(summary_path):
        return None, None
    try:
        with open(summary_path, "r", encoding="utf-8") as fh:
            summary = json.load(fh)
        resolved = summary.get("parameters_resolved") or {}
        requested = summary.get("parameters_requested") or {}
        w = resolved.get("window", requested.get("window"))
        s = resolved.get("step", requested.get("step"))
        w_kb = float(w) if w is not None and str(w).lower() != "auto" else None
        s_kb = float(s) if s is not None and str(s).lower() != "auto" else None
        return w_kb, s_kb
    except Exception:
        return None, None


def _parse_sliding_windows(
    out_dir: str,
    mode: str = "mutmap",
) -> tuple[list[dict[str, Any]], str, Optional[float], Optional[float]]:
    """读取 tables/sliding_window.tsv 并判定每个窗口的显著性等级。"""
    is_plus = mode == "mutmap_plus"
    metric_name = "ΔSNP-index" if is_plus else "SNP-index"
    win_path = os.path.join(out_dir, "tables", "sliding_window.tsv")
    window_kb, step_kb = _load_window_params(out_dir)
    half_bp = int(round(window_kb * 500)) if window_kb and window_kb > 0 else None

    rows: list[dict[str, Any]] = []
    if not os.path.isfile(win_path):
        return rows, metric_name, window_kb, step_kb

    st = os.stat(win_path)
    cache_key = ("sliding_windows", os.path.abspath(win_path), st.st_mtime_ns, st.st_ctime_ns, st.st_size, mode, window_kb, step_kb)
    cached = _cache_get(cache_key)
    if cached is not None:
        return cached

    with open(win_path, "r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            s = line.strip()
            if not s:
                continue
            parts = s.split("\t")
            if len(parts) < 5 or parts[0].upper() in ("CHROM", "#CHROM"):
                continue
            try:
                chrom = parts[0]
                pos = int(float(parts[1]))
                p99 = float(parts[2])
                p95 = float(parts[3])
                val = float(parts[4])
                if np.isnan(val) or np.isnan(p95) or np.isnan(p99):
                    continue
            except ValueError:
                continue

            cmp_val = abs(val) if is_plus else val
            if cmp_val > (abs(p99) + 1e-12):
                sig = "p99"
            elif cmp_val > (abs(p95) + 1e-12):
                sig = "p95"
            else:
                sig = "ns"

            start_bp = max(1, pos - half_bp) if half_bp is not None else pos
            end_bp = (pos + half_bp) if half_bp is not None else pos
            rows.append({
                "chrom": chrom,
                "pos": pos,
                "start": start_bp,
                "end": end_bp,
                "snp_index": round(val, 4),
                "p95": round(p95, 4),
                "p99": round(p99, 4),
                "sig": sig,
            })

    res = (rows, metric_name, window_kb, step_kb)
    if st.st_size <= 4 * 1024**2:
        _cache_put(cache_key, res)
    return res


def _filter_sliding_windows(
    rows: list[dict[str, Any]],
    is_plus: bool,
    chrom: str = "ALL",
    sig: str = "ALL",
    min_index: Optional[float] = None,
    search: str = "",
) -> list[dict[str, Any]]:
    chrom_f = (chrom or "ALL").strip()
    sig_f = (sig or "ALL").strip().lower()
    q = (search or "").strip().lower()

    matched: list[dict[str, Any]] = []
    for r in rows:
        if chrom_f and chrom_f.upper() != "ALL" and r["chrom"] != chrom_f:
            continue
        r_sig = r["sig"]
        if sig_f == "p99" and r_sig != "p99":
            continue
        if sig_f == "p95" and r_sig not in ("p95", "p99"):
            continue
        if min_index is not None:
            cmp_val = abs(r["snp_index"]) if is_plus else r["snp_index"]
            if cmp_val < min_index:
                continue
        if q:
            hay = f"{r['chrom']} {r['pos']} {r['start']} {r['end']} {r_sig}".lower()
            if q not in hay:
                continue
        matched.append(r)
    return matched


def query_sliding_windows(
    out_dir: str,
    mode: str = "mutmap",
    chrom: str = "ALL",
    sig: str = "ALL",
    min_index: Optional[float] = None,
    search: str = "",
    sort_by: str = "snp_index",
    sort_dir: str = "desc",
    page: int = 1,
    page_size: int = 100,
) -> dict[str, Any]:
    """按染色体、显著性、最小窗口均值、关键词与排序方式分页检索滑动窗口明细。"""
    is_plus = mode == "mutmap_plus"
    all_rows, metric_name, window_kb, step_kb = _parse_sliding_windows(out_dir, mode=mode)

    chrom_map: dict[str, dict[str, Any]] = {}
    n_p95 = 0
    n_p99 = 0
    for r in all_rows:
        c = r["chrom"]
        entry = chrom_map.setdefault(c, {"chrom": c, "n_windows": 0, "n_p95": 0, "n_p99": 0})
        entry["n_windows"] += 1
        if r["sig"] in ("p95", "p99"):
            entry["n_p95"] += 1
            n_p95 += 1
        if r["sig"] == "p99":
            entry["n_p99"] += 1
            n_p99 += 1

    chroms = sorted(chrom_map.values(), key=lambda x: _natural_chrom_key(x["chrom"]))
    matched = _filter_sliding_windows(
        all_rows, is_plus=is_plus, chrom=chrom, sig=sig, min_index=min_index, search=search
    )

    reverse = (sort_dir or "desc").lower() == "desc"
    sb = (sort_by or "snp_index").lower()
    if sb == "snp_index":
        matched.sort(
            key=lambda x: (abs(x["snp_index"]) if is_plus else x["snp_index"], x["pos"]),
            reverse=reverse,
        )
    elif sb == "sig":
        rank = {"p99": 0, "p95": 1, "ns": 2}
        matched.sort(
            key=lambda x: (rank.get(x["sig"], 9), -(abs(x["snp_index"]) if is_plus else x["snp_index"])),
            reverse=reverse,
        )
    else:
        matched.sort(key=lambda x: (_natural_chrom_key(x["chrom"]), x["pos"]), reverse=reverse)

    total = len(matched)
    ps = max(10, min(500, int(page_size)))
    total_pages = max(1, (total + ps - 1) // ps)
    pg = max(1, min(total_pages, int(page)))
    start = (pg - 1) * ps
    end = start + ps

    return {
        "total": total,
        "total_all": len(all_rows),
        "n_p95": n_p95,
        "n_p99": n_p99,
        "chroms": chroms,
        "page": pg,
        "page_size": ps,
        "total_pages": total_pages,
        "metric_name": metric_name,
        "window_kb": window_kb,
        "step_kb": step_kb,
        "items": matched[start:end],
    }


def stream_filtered_sliding_windows_csv(
    out_dir: str,
    mode: str = "mutmap",
    chrom: str = "ALL",
    sig: str = "ALL",
    min_index: Optional[float] = None,
    search: str = "",
):
    """按当前筛选条件生成 UTF-8 BOM 滑动窗口 CSV 字节流供下载。"""
    is_plus = mode == "mutmap_plus"
    all_rows, metric_name, _, _ = _parse_sliding_windows(out_dir, mode=mode)
    matched = _filter_sliding_windows(
        all_rows, is_plus=is_plus, chrom=chrom, sig=sig, min_index=min_index, search=search
    )

    headers = ["CHROM", "POS", "WINDOW_START", "WINDOW_END", metric_name, "P95", "P99", "SIGNIFICANCE"]
    def rows():
        for r in matched:
            yield [
            r["chrom"],
            r["pos"],
            r["start"],
            r["end"],
            r["snp_index"],
            r["p95"],
            r["p99"],
            r["sig"],
            ]

    chrom_f = (chrom or "ALL").strip()
    tag = chrom_f if (chrom_f and chrom_f.upper() != "ALL") else "all_chroms"
    filename = f"sliding_windows_{tag}.csv"
    return filename, csv_chunks(headers, rows())


def export_filtered_sliding_windows_csv(*args, **kwargs):
    filename, chunks = stream_filtered_sliding_windows_csv(*args, **kwargs)
    return filename, b"".join(chunks)


def _load_cached_candidate_variants(out_dir: str) -> tuple[list[str], list[dict[str, str]]]:
    cand_path = os.path.join(out_dir, "candidates", "candidate_variants.tsv")
    if not os.path.isfile(cand_path):
        return [], []
    st = os.stat(cand_path)
    cache_key = ("candidate_variants", os.path.abspath(cand_path), st.st_mtime_ns, st.st_ctime_ns, st.st_size)
    cached = _cache_get(cache_key)
    if cached is not None:
        return cached
    rows: list[dict[str, str]] = []
    cols: list[str] = []
    with open(cand_path, "r", encoding="utf-8-sig", errors="replace", newline="") as fh:
        reader = csv.DictReader(fh, delimiter="\t")
        cols = list(reader.fieldnames or [])
        for row in reader:
            rows.append(dict(row))
    res = (cols, rows)
    if st.st_size <= 4 * 1024**2:
        _cache_put(cache_key, res)
    return res


def _candidate_matches(row, impact, chrom, start, end, search, extra_gene_ids=None):
    if impact not in ("", "ALL") and (row.get("IMPACT") or row.get("impact") or "").strip().upper() != impact:
        return False
    if chrom and chrom.upper() != "ALL" and str(row.get("CHROM") or row.get("chrom") or "") != chrom:
        return False
    if start is not None or end is not None:
        try:
            pos = int(float(row.get("POSI") or row.get("POS") or ""))
        except (ValueError, OverflowError):
            return False
        if (start is not None and pos < start) or (end is not None and pos > end):
            return False
    if not search:
        return True
    if extra_gene_ids and _gene_in_extra_ids(
        extra_gene_ids,
        row.get("GENE"),
        row.get("GENE_ID"),
        row.get("gene"),
        row.get("gene_id"),
    ):
        return True
    return search in " ".join(str(v or "") for v in row.values()).lower()


def _filter_candidate_variants(rows, impact="ALL", chrom="", start=None, end=None, search="", extra_gene_ids=None):
    args = ((impact or "ALL").strip().upper(), (chrom or "").strip(), start, end, (search or "").strip().lower(), extra_gene_ids)
    return [r for r in rows if _candidate_matches(r, *args)]


def _annotate_cand_variant_items(items: list[dict[str, Any]], ph_lookup: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    if not items or not ph_lookup:
        return items
    out: list[dict[str, Any]] = []
    for row in items:
        ph = _lookup_pheno_hit(ph_lookup, row.get("GENE"), row.get("GENE_ID"), row.get("gene"), row.get("gene_id"))
        if ph and ph.get("symbol"):
            nrow = dict(row)
            nrow["PHENO_SYMBOL"] = str(ph.get("symbol") or "")
            out.append(nrow)
        else:
            out.append(row)
    return out


def query_candidate_variants(
    out_dir: str,
    impact: str = "ALL",
    chrom: str = "",
    start: Optional[int] = None,
    end: Optional[int] = None,
    search: str = "",
    page: int = 1,
    page_size: int = 100,
) -> dict[str, Any]:
    """服务端全量检索并分页返回 candidates/candidate_variants.tsv（突破 2000 条截断限制）。"""
    path = os.path.join(out_dir, "candidates", "candidate_variants.tsv")
    imp = (impact or "ALL").strip().upper()
    q_low = (search or "").strip().lower()
    ph_lookup = _load_out_pheno_lookup(out_dir)
    if not chrom and not q_low and start is None and end is None and imp in ("ALL", "HIGH", "MODERATE") and os.path.isfile(path):
        counts = candidate_counts(path)
        total = counts["total" if imp == "ALL" else imp.lower()]
        ps = max(10, min(500, int(page_size)))
        pages = max(1, (total + ps - 1) // ps)
        pg = max(1, min(pages, int(page)))
        with open(path, encoding="utf-8-sig", errors="replace", newline="") as fh:
            reader = csv.DictReader(fh, delimiter="\t")
            columns = reader.fieldnames or []
            rows = (row for row in reader if imp == "ALL" or
                    (row.get("IMPACT") or row.get("impact") or "").strip().upper() == imp)
            items = list(islice(rows, (pg-1)*ps, min(total, pg*ps))) if total else []
        return dict(total=total, total_unfiltered=counts["total"], page=pg, page_size=ps,
                    total_pages=pages, columns=columns, items=_annotate_cand_variant_items(items, ph_lookup))
    extra_gids = _matching_gene_ids_from_out_pheno(out_dir, q_low) if q_low else set()
    # Stream large filtered tables. Only the requested page and the last page
    # are retained; the latter supports clamping a stale page after filtering.
    if os.path.isfile(path) and os.path.getsize(path) > 4 * 1024**2:
        from collections import deque
        ps = max(10, min(500, int(page_size)))
        pg = max(1, int(page))
        offset = (pg - 1) * ps
        args = (imp, (chrom or "").strip(), start, end, q_low, extra_gids)
        total = total_all = 0
        items = []
        tail = deque(maxlen=ps)
        with open(path, encoding="utf-8-sig", errors="replace", newline="") as fh:
            reader = csv.DictReader(fh, delimiter="\t")
            cols = reader.fieldnames or []
            for row in reader:
                total_all += 1
                if not _candidate_matches(row, *args):
                    continue
                if offset <= total < offset + ps:
                    items.append(row)
                tail.append(row)
                total += 1
        pages = max(1, (total + ps - 1) // ps)
        if pg > pages:
            pg = pages
            last_count = total - (pg - 1) * ps
            items = list(tail)[-last_count:] if last_count else []
        return dict(total=total, total_unfiltered=total_all, page=pg, page_size=ps,
                    total_pages=pages, columns=cols, items=_annotate_cand_variant_items(items, ph_lookup))
    cols, all_rows = _load_cached_candidate_variants(out_dir)
    matched = _filter_candidate_variants(all_rows, impact, chrom, start, end, search, extra_gene_ids=extra_gids)
    total = len(matched)
    ps = max(10, min(500, int(page_size)))
    pages = max(1, (total + ps - 1) // ps)
    pg = max(1, min(pages, int(page)))
    return dict(total=total, total_unfiltered=len(all_rows), page=pg, page_size=ps,
                total_pages=pages, columns=cols, items=_annotate_cand_variant_items(matched[(pg-1)*ps:pg*ps], ph_lookup))


def stream_filtered_candidate_variants_csv(out_dir, impact="ALL", chrom="", start=None, end=None, search=""):
    """UTF-8 BOM CSV, streamed in bounded chunks without loading the table."""
    path = os.path.join(out_dir, "candidates", "candidate_variants.tsv")
    q_low = (search or "").strip().lower()
    extra_gids = _matching_gene_ids_from_out_pheno(out_dir, q_low) if q_low else set()
    args = ((impact or "ALL").strip().upper(), (chrom or "").strip(), start, end, q_low, extra_gids)
    tag = re.sub(r"[^A-Z0-9_-]", "_", args[0])[:32] or "ALL"
    def chunks():
        yield b"\xef\xbb\xbf"
        if not os.path.isfile(path):
            return
        buf = io.StringIO()
        writer = csv.writer(buf)
        with open(path, encoding="utf-8-sig", errors="replace", newline="") as fh:
            reader = csv.DictReader(fh, delimiter="\t")
            cols = reader.fieldnames or []
            if cols:
                writer.writerow(cols)
            for row in reader:
                if _candidate_matches(row, *args):
                    writer.writerow([row.get(c, "") for c in cols])
                    if buf.tell() >= 64 * 1024:
                        yield buf.getvalue().encode("utf-8")
                        buf.seek(0); buf.truncate(0)
            if buf.tell():
                yield buf.getvalue().encode("utf-8")
    return f"mutmap_candidate_variants_{tag}.csv", chunks()


def export_filtered_candidate_variants_csv(out_dir, impact="ALL", chrom="", start=None, end=None, search=""):
    # Compatibility API for scripts/tests; HTTP uses the streaming form.
    filename, chunks = stream_filtered_candidate_variants_csv(out_dir, impact, chrom, start, end, search)
    return filename, b"".join(chunks)


def _safe_int(val: Any, default: int = 0) -> int:
    try:
        return int(float(val))
    except (TypeError, ValueError):
        return default


def _safe_float(val: Any, default: Optional[float] = None) -> Optional[float]:
    try:
        v = float(val)
        return v if v == v else default
    except (TypeError, ValueError):
        return default


def _load_region_intervals(out_dir: str) -> list[tuple[str, int, int]]:
    reg_path = os.path.join(out_dir, "candidates", "candidate_regions.tsv")
    out: list[tuple[str, int, int]] = []
    if not os.path.isfile(reg_path):
        return out
    try:
        with open(reg_path, encoding="utf-8-sig", errors="replace", newline="") as fh:
            for row in csv.DictReader(fh, delimiter="\t"):
                c = str(row.get("CHROM") or row.get("chrom") or "").strip()
                st = _safe_int(row.get("START") or row.get("start"), 0)
                ed = _safe_int(row.get("END") or row.get("end"), 0)
                if c and ed >= st:
                    out.append((c, st, ed))
    except OSError:
        pass
    return out


def _aggregate_candidate_genes(
    out_dir: str,
    chrom: str = "",
    start: Optional[int] = None,
    end: Optional[int] = None,
    search: str = "",
    phenotype_kb: Any = None,
) -> tuple[list[dict[str, Any]], int]:
    """流式扫描全量 candidates/candidate_variants.tsv 按基因聚合（突破 2000 行前端截断）。"""
    path = os.path.join(out_dir, "candidates", "candidate_variants.tsv")
    if not os.path.isfile(path):
        return [], 0

    imp_order = {"HIGH": 0, "MODERATE": 1, "LOW": 2, "MODIFIER": 3}
    regions = _load_region_intervals(out_dir)

    def _in_mapped(c: str, p: int) -> bool:
        return any(rc == c and rst <= p <= red for rc, rst, red in regions)

    f_chrom = (chrom or "").strip()
    f_q = (search or "").strip().lower()
    by_gene: dict[str, dict[str, Any]] = {}
    total_variants = 0

    with open(path, encoding="utf-8-sig", errors="replace", newline="") as fh:
        reader = csv.DictReader(fh, delimiter="\t")
        for v in reader:
            vc = str(v.get("CHROM") or v.get("chrom") or "").strip()
            vp = _safe_int(v.get("POSI") or v.get("POS"), 0)
            if f_chrom and vc != f_chrom:
                continue
            if start is not None and vp < start:
                continue
            if end is not None and vp > end:
                continue
            total_variants += 1
            raw_g = str(v.get("GENE") or v.get("GENE_ID") or "").strip()
            if not raw_g or raw_g in (".", "-") or "intergenic" in raw_g.lower():
                continue
            imp = str(v.get("IMPACT") or v.get("impact") or "MODIFIER").strip().upper() or "MODIFIER"
            idx_val = _safe_float(
                v.get("SNPINDEX") or v.get("DELTA_SNPINDEX") or v.get("SNP_INDEX") or v.get("DELTA_SNP_INDEX") or v.get("snp_index"),
                0.0,
            ) or 0.0
            eff = str(v.get("EFFECT") or v.get("effect") or "—").strip() or "—"
            ref_b = str(v.get("REF") or "")
            alt_b = str(v.get("ALT") or "")
            hgvs = str(v.get("HGVS_P") or v.get("HGVS_C") or f"{ref_b}>{alt_b}")
            sig = str(v.get("SIGNIFICANCE") or v.get("significance") or "").strip()

            cur = by_gene.get(raw_g)
            if cur is None:
                by_gene[raw_g] = {
                    "gene_label": raw_g,
                    "gene_symbol": raw_g,
                    "gene_id": str(v.get("GENE_ID") or raw_g).strip(),
                    "chrom": vc,
                    "top_pos": vp,
                    "top_ref": ref_b,
                    "top_alt": alt_b,
                    "max_impact": imp,
                    "top_effect": eff,
                    "hgvs": hgvs,
                    "max_idx": idx_val,
                    "sig": sig,
                    "in_region": _in_mapped(vc, vp),
                    "n_variants": 1,
                }
            else:
                cur["n_variants"] += 1
                if _in_mapped(vc, vp):
                    cur["in_region"] = True
                cur_rank = imp_order.get(cur["max_impact"], 9)
                new_rank = imp_order.get(imp, 9)
                if new_rank < cur_rank or (new_rank == cur_rank and abs(idx_val) > abs(cur["max_idx"])):
                    cur.update({
                        "max_impact": imp,
                        "top_effect": eff,
                        "hgvs": hgvs,
                        "top_pos": vp,
                        "top_ref": ref_b,
                        "top_alt": alt_b,
                        "max_idx": idx_val,
                        "sig": sig or cur["sig"],
                    })

    rows = list(by_gene.values())
    total_unfiltered = len(rows)
    out_ph_lookup = _load_out_pheno_lookup(out_dir)
    if out_ph_lookup and rows:
        for r in rows:
            oh = _lookup_pheno_hit(out_ph_lookup, r.get("gene_id"), r.get("gene_symbol"))
            if oh:
                r["pheno_hit"] = oh
    if phenotype_kb is not None and rows:
        try:
            if hasattr(phenotype_kb, "lookup"):
                from app.protein_annotator import lookup_gene_ortholog

                batch_ctx = phenotype_kb.batch_session() if hasattr(phenotype_kb, "batch_session") else None
                if batch_ctx is not None:
                    batch_ctx.__enter__()
                try:
                    for r in rows:
                        if r.get("pheno_hit"):
                            continue
                        gid = str(r.get("gene_id") or r.get("gene_symbol") or "")
                        gsym = str(r.get("gene_symbol") or gid)
                        h = phenotype_kb.lookup(gid, gsym)
                        if not h:
                            xo = lookup_gene_ortholog(gid, gsym)
                            if xo and xo.get("ortholog_id"):
                                oh = phenotype_kb.lookup(xo["ortholog_id"])
                                if oh:
                                    h = {
                                        **oh,
                                        "via_ortholog": True,
                                        "ortholog_id": xo["ortholog_id"],
                                        "ortholog_species": xo.get("ortholog_species") or oh.get("species") or "",
                                        "ortholog_match_pct": float(xo.get("match_pct") or 0.0),
                                    }
                        if h:
                            r["pheno_hit"] = h
                finally:
                    if batch_ctx is not None:
                        batch_ctx.__exit__(None, None, None)
            elif hasattr(phenotype_kb, "lookup_batch"):
                missing_syms = [r["gene_symbol"] for r in rows if not r.get("pheno_hit")]
                if missing_syms:
                    hits = phenotype_kb.lookup_batch(missing_syms)
                    for r in rows:
                        if not r.get("pheno_hit"):
                            h = hits.get(r["gene_symbol"].lower())
                            if h:
                                r["pheno_hit"] = h
        except Exception:
            pass

    if f_q:
        kb_matched_keys: frozenset[str] = frozenset()
        norm_key_fn = None
        rice_lookup_fn = None
        if len(f_q) >= 2:
            try:
                from app.protein_annotator import normalize_gene_key, search_protein_kb_keys

                norm_key_fn = normalize_gene_key
                kb_matched_keys = search_protein_kb_keys(
                    f_q, [str(r.get("gene_id") or r.get("gene_symbol") or "") for r in rows[:60]]
                )
            except Exception:
                kb_matched_keys = frozenset()
            try:
                from app.rice_ortholog_kb import lookup_rice_ortholog as _lro

                rice_lookup_fn = _lro
            except Exception:
                rice_lookup_fn = None

        def _matches_q(r: dict[str, Any]) -> bool:
            gid_s = str(r.get("gene_id") or "")
            gsym_s = str(r.get("gene_symbol") or "")
            parts = [
                str(r.get("gene_label") or ""),
                gsym_s,
                gid_s,
                str(r.get("top_effect") or ""),
                str(r.get("chrom") or ""),
                str(r.get("hgvs") or ""),
            ]
            ph = r.get("pheno_hit")
            if isinstance(ph, dict):
                aliases = ph.get("aliases")
                alias_str = " ".join(str(x) for x in aliases) if isinstance(aliases, list) else str(aliases or "")
                kws = ph.get("keywords")
                kw_str = " ".join(str(x) for x in kws) if isinstance(kws, list) else str(kws or "")
                parts.extend([
                    str(ph.get("symbol") or ""),
                    alias_str,
                    str(ph.get("full_name") or ""),
                    str(ph.get("locus_id") or ""),
                    str(ph.get("msu_id") or ""),
                    str(ph.get("rap_id") or ""),
                    str(ph.get("ortholog_id") or ""),
                    kw_str,
                    str(ph.get("trait_class") or ""),
                    str(ph.get("phenotype_summary") or ""),
                    str(ph.get("primary_category_zh") or ""),
                ])
            if f_q in " ".join(parts).lower():
                return True
            if kb_matched_keys and norm_key_fn is not None:
                if norm_key_fn(gid_s) in kb_matched_keys or norm_key_fn(gsym_s) in kb_matched_keys:
                    return True
            if rice_lookup_fn is not None:
                oid, odesc = rice_lookup_fn(gid_s, gsym_s)
                if oid and (f_q in oid.lower() or (odesc and f_q in odesc.lower())):
                    return True
            return False

        rows = [r for r in rows if _matches_q(r)]

    rows.sort(
        key=lambda g: (
            0 if g["in_region"] else 1,
            0 if g.get("pheno_hit") else 1,
            imp_order.get(g["max_impact"], 9),
            -abs(float(g["max_idx"])),
            -g["n_variants"],
        )
    )
    for r in rows:
        r["_total_unfiltered"] = total_unfiltered
    return rows, total_variants


def _match_candidate_trait(r: dict[str, Any], trait: str) -> bool:
    tr = (trait or "all").strip().lower()
    if not tr or tr == "all":
        return True
    ph = r.get("pheno_hit")
    if not isinstance(ph, dict):
        return False
    cat = str(ph.get("primary_category_id") or ph.get("primary_category") or "").strip().lower()
    cats = [str(c).strip().lower() for c in (ph.get("trait_categories") or ph.get("c") or [])]
    if tr == "stress":
        return ("stress" in cat) or any("stress" in c for c in cats)
    if tr == "fertility_repro":
        accepted = {"fertility_repro", "heading_flower"}
        return (cat in accepted) or any(c in accepted for c in cats)
    if tr in ("leaf_chloroplast", "leaf_pigment"):
        accepted = {"leaf_chloroplast", "leaf_pigment"}
        return (cat in accepted) or any(c in accepted for c in cats)
    return (cat == tr) or (tr in cats)


def _filter_candidate_rows_by_trait(
    rows: list[dict[str, Any]],
    trait: str,
    domain_scan_limit: int = 600,
) -> tuple[list[dict[str, Any]], bool]:
    """按表型分类或蛋白结构域命中筛选候选基因，返回 (过滤后列表, 是否触及结构域扫描上限)。"""
    tr = (trait or "all").strip().lower()
    if not tr or tr == "all":
        return rows, False
    if tr == "domain_hit":
        from app.protein_annotator import annotate_gene_protein, lookup_gene_ortholog

        capped = len(rows) > domain_scan_limit
        filtered_dom = []
        for r in rows[:domain_scan_limit]:
            try:
                gid_s = str(r.get("gene_id") or r.get("gene_symbol") or "")
                gsym_s = str(r.get("gene_symbol") or gid_s)
                oinfo = None
                xo = lookup_gene_ortholog(gid_s, gsym_s)
                if xo and xo.get("ortholog_id") and xo.get("ortholog_species") == "rice":
                    oinfo = {
                        "msu_id": xo["ortholog_id"],
                        "match_pct": xo.get("match_pct", 100.0),
                        "msu_desc": xo.get("desc", ""),
                    }
                pinfo = annotate_gene_protein(
                    gsym_s or gid_s,
                    hgvs_p=str(r.get("hgvs") or ""),
                    impact=str(r.get("max_impact") or ""),
                    pheno_hit=r.get("pheno_hit"),
                    ortholog_info=oinfo,
                )
                if pinfo.get("has_domain_hit"):
                    filtered_dom.append(r)
            except Exception:
                continue
        return filtered_dom, capped
    return [r for r in rows if _match_candidate_trait(r, tr)], False


def query_candidate_genes(
    out_dir: str,
    chrom: str = "",
    start: Optional[int] = None,
    end: Optional[int] = None,
    search: str = "",
    limit: int = 60,
    phenotype_kb: Any = None,
    page: int = 1,
    page_size: Optional[int] = None,
    trait: str = "all",
) -> dict[str, Any]:
    rows, total_variants = _aggregate_candidate_genes(
        out_dir, chrom=chrom, start=start, end=end, search=search, phenotype_kb=phenotype_kb
    )
    total_all = rows[0].pop("_total_unfiltered", len(rows)) if rows else 0
    for r in rows[1:]:
        r.pop("_total_unfiltered", None)

    domain_scan_limit = 600
    rows, domain_scan_capped = _filter_candidate_rows_by_trait(rows, trait, domain_scan_limit=domain_scan_limit)

    total_genes = len(rows)
    if page_size is not None:
        ps = max(10, min(200, int(page_size)))
        total_pages = max(1, (total_genes + ps - 1) // ps)
        pg = max(1, min(total_pages, int(page)))
        st = (pg - 1) * ps
        sliced = [{**r, "rank": st + i + 1} for i, r in enumerate(rows[st : st + ps])]
        return {
            "total_genes": total_genes,
            "total_all": total_all or total_genes,
            "total_variants": total_variants,
            "page": pg,
            "page_size": ps,
            "total_pages": total_pages,
            "limit": ps,
            "truncated": total_genes > st + len(sliced),
            "domain_scan_limit": domain_scan_limit if (trait or "").strip().lower() == "domain_hit" else None,
            "domain_scan_capped": domain_scan_capped,
            "items": sliced,
        }

    lim = max(1, min(500, int(limit)))
    sliced = [{**r, "rank": i + 1} for i, r in enumerate(rows[:lim])]
    return {
        "total_genes": total_genes,
        "total_all": total_all or total_genes,
        "total_variants": total_variants,
        "page": 1,
        "page_size": lim,
        "total_pages": max(1, (total_genes + lim - 1) // lim),
        "limit": lim,
        "truncated": total_genes > lim,
        "domain_scan_limit": domain_scan_limit if (trait or "").strip().lower() == "domain_hit" else None,
        "domain_scan_capped": domain_scan_capped,
        "items": sliced,
    }


def stream_candidate_genes_csv(
    out_dir: str,
    chrom: str = "",
    start: Optional[int] = None,
    end: Optional[int] = None,
    search: str = "",
    trait: str = "all",
    phenotype_kb: Any = None,
):
    rows, _ = _aggregate_candidate_genes(
        out_dir, chrom=chrom, start=start, end=end, search=search, phenotype_kb=phenotype_kb
    )
    rows, _ = _filter_candidate_rows_by_trait(rows, trait)
    tag = re.sub(r"[^A-Za-z0-9_-]", "_", chrom.strip())[:32] if chrom.strip() else "all"
    headers = [
        "Rank", "Gene", "Chrom", "Top_Pos", "Max_Impact", "Top_Effect", "HGVS",
        "Max_SNPindex", "Significance", "In_Mapped_Region", "Variants_In_Gene",
        "Cloned_Gene_Symbol", "Phenotype_Summary",
    ]

    def _safe_cell(val: Any) -> str:
        s = str(val if val is not None else "")
        return "'" + s if s.startswith(("=", "+", "-", "@")) else s

    def chunks():
        yield b"\xef\xbb\xbf"
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(headers)
        for i, g in enumerate(rows, 1):
            ph = g.get("pheno_hit") if isinstance(g.get("pheno_hit"), dict) else {}
            writer.writerow([
                i,
                _safe_cell(g["gene_label"]),
                _safe_cell(g["chrom"]),
                g["top_pos"],
                _safe_cell(g["max_impact"]),
                _safe_cell(g["top_effect"]),
                _safe_cell(g["hgvs"]),
                round(float(g["max_idx"]), 4),
                _safe_cell(g["sig"]),
                "YES" if g["in_region"] else "NO",
                g["n_variants"],
                _safe_cell(ph.get("symbol") or ""),
                _safe_cell(ph.get("phenotype_summary") or ""),
            ])
            if buf.tell() >= 64 * 1024:
                yield buf.getvalue().encode("utf-8")
                buf.seek(0)
                buf.truncate(0)
        if buf.tell():
            yield buf.getvalue().encode("utf-8")

    return f"mutmap_candidate_genes_{tag}.csv", chunks()
