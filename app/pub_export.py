"""SCI 出版级图包与附表一键打包导出模块（6 类图 + 7 类附表 + Methods/Legends 模板）。"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import re
import tempfile
import zipfile
from typing import Any

from app import __version__

_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def sanitize_csv_cell(val: Any) -> str:
    """防止 Excel 公式注入（以 = + - @ 等开头的文本前置单引号）。"""
    if val is None:
        return ""
    s = str(val)
    if s and s[0] in _FORMULA_PREFIXES:
        # 保留纯数字负数（如 -0.45 或 -12）
        if s[0] == "-" and re.fullmatch(r"-\d+(?:\.\d+)?(?:[eE][+-]?\d+)?", s):
            return s
        return "'" + s
    return s


def _write_sanitized_tsv_to_csv_bytes(tsv_path: str) -> bytes:
    """将 TSV（或 CSV）文件清洗后转为带 UTF-8 BOM 的防注入 CSV 字节流。"""
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\r\n")
    with open(tsv_path, "r", encoding="utf-8", errors="replace", newline="") as fh:
        first = fh.readline()
        if not first:
            return b""
        sep = "\t" if "\t" in first else ","
        fh.seek(0)
        reader = csv.reader(fh, delimiter=sep)
        for row in reader:
            writer.writerow([sanitize_csv_cell(c) for c in row])
    return ("\ufeff" + buf.getvalue()).encode("utf-8")


def _write_rows_to_csv_bytes(headers: list[str], rows: list[list[Any]]) -> bytes:
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\r\n")
    writer.writerow([sanitize_csv_cell(h) for h in headers])
    for row in rows:
        writer.writerow([sanitize_csv_cell(c) for c in row])
    return ("\ufeff" + buf.getvalue()).encode("utf-8")


def _aggregate_candidate_genes_table(variants_tsv: str) -> bytes:
    """从 candidate_variants.tsv 全量按基因聚合为 Table_S2_Candidate_Genes.csv。"""
    if not os.path.isfile(variants_tsv) or os.path.getsize(variants_tsv) == 0:
        return b""
    genes: dict[str, dict[str, Any]] = {}
    impact_rank = {"HIGH": 4, "MODERATE": 3, "LOW": 2, "MODIFIER": 1}
    with open(variants_tsv, "r", encoding="utf-8", errors="replace", newline="") as fh:
        reader = csv.DictReader(fh, delimiter="\t")
        for row in reader:
            raw_gid = (row.get("GENE_ID") or row.get("gene_id") or "").strip()
            raw_gname = (row.get("GENE") or row.get("gene_name") or row.get("gene") or "").strip()
            gid = raw_gid or raw_gname
            if not gid or gid in (".", "-") or "intergenic" in gid.lower():
                continue
            gname = raw_gname or gid
            imp = (row.get("IMPACT") or row.get("impact") or "MODIFIER").strip().upper() or "MODIFIER"
            try:
                pos = int(float(row.get("POSI") or row.get("POS") or row.get("pos") or 0))
            except (TypeError, ValueError):
                pos = 0
            snp_idx = (
                row.get("SNPINDEX")
                or row.get("DELTA_SNPINDEX")
                or row.get("SNP_INDEX")
                or row.get("DELTA_SNP_INDEX")
                or row.get("snp_index")
                or ""
            )
            eff = (row.get("EFFECT") or row.get("effect") or "").strip()
            hgvs_p = (row.get("HGVS_P") or row.get("hgvs_p") or row.get("HGVS_C") or row.get("hgvs_c") or "").strip()
            chrom = (row.get("CHROM") or row.get("chrom") or "").strip()
            g = genes.get(gid)
            if g is None:
                genes[gid] = {
                    "gene_id": gid,
                    "gene_name": gname,
                    "chrom": chrom,
                    "min_pos": pos,
                    "max_pos": pos,
                    "n_variants": 1,
                    "max_impact": imp,
                    "best_effect": eff,
                    "best_hgvs_p": hgvs_p,
                    "max_snp_index": snp_idx,
                }
            else:
                g["n_variants"] += 1
                if pos > 0:
                    g["min_pos"] = pos if g["min_pos"] <= 0 else min(g["min_pos"], pos)
                    g["max_pos"] = max(g["max_pos"], pos)
                if impact_rank.get(imp, 0) > impact_rank.get(g["max_impact"], 0):
                    g["max_impact"] = imp
                    g["best_effect"] = eff
                    g["best_hgvs_p"] = hgvs_p
                    if snp_idx != "":
                        g["max_snp_index"] = snp_idx
    if not genes:
        return b""
    sorted_genes = sorted(
        genes.values(),
        key=lambda x: (impact_rank.get(x["max_impact"], 0), x["n_variants"]),
        reverse=True,
    )
    headers = [
        "Gene_ID",
        "Gene_Symbol",
        "Chromosome",
        "Start_Pos",
        "End_Pos",
        "Variant_Count",
        "Max_Impact",
        "Primary_Effect",
        "HGVS_p",
        "Representative_SNP_Index",
    ]
    rows = [
        [
            g["gene_id"],
            g["gene_name"],
            g["chrom"],
            g["min_pos"],
            g["max_pos"],
            g["n_variants"],
            g["max_impact"],
            g["best_effect"],
            g["best_hgvs_p"],
            g["max_snp_index"],
        ]
        for g in sorted_genes
    ]
    return _write_rows_to_csv_bytes(headers, rows)


def _phenotype_json_to_csv_bytes(pheno_json: str) -> bytes:
    try:
        with open(pheno_json, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except Exception:
        return b""
    items = data.get("cloned_gene_summary") or data.get("top_highlights") or []
    if not items:
        return b""
    headers = ["Gene_ID", "Symbol", "Species", "Tier", "Score", "Max_Impact", "Trait_Category", "Phenotype_Summary"]
    rows = [
        [
            it.get("gene_id", ""),
            it.get("symbol", ""),
            it.get("species", ""),
            it.get("best_tier") or it.get("correlation_tier") or "",
            it.get("best_score") if it.get("best_score") is not None else it.get("correlation_score", ""),
            it.get("max_impact") or it.get("impact") or "",
            it.get("trait_category") or it.get("primary_category_zh") or it.get("primary_category") or "",
            it.get("phenotype_summary", ""),
        ]
        for it in items
    ]
    return _write_rows_to_csv_bytes(headers, rows)


def _build_methods_template(
    job: dict[str, Any],
    summary: dict[str, Any],
    included_figures: list[str],
    included_tables: list[str],
) -> str:
    cfg = job.get("config") or {}
    params = summary.get("parameters") or {}
    mode = str(job.get("mode") or cfg.get("mode") or "mutmap")
    name = str(job.get("name") or job.get("id") or "SeqFree_Job")
    win_kb = params.get("window", cfg.get("window", 2000))
    step_kb = params.get("step", cfg.get("step", 100))
    min_depth = params.get("min_depth", cfg.get("min_depth", 8))
    n_kept = summary.get("n_variants_kept", "N/A")
    n_regions = len(summary.get("candidate_regions") or [])

    fig_list = "\n".join(f"- `{f}`" for f in included_figures) if included_figures else "- (None generated)"
    tbl_list = "\n".join(f"- `{t}`" for t in included_tables) if included_tables else "- (None generated)"

    if mode == "transgene":
        n_samples = summary.get("n_samples", cfg.get("n_samples", "N/A"))
        n_tf = summary.get("n_transgene_free", "N/A")
        n_fail = summary.get("n_transgene_present", "N/A")
        n_ins = summary.get("n_insertion_loci", "N/A")
        return f"""# SeqFree SCI Submission Bundle — Methods & Legends Template

- **Software**: SeqFree `v{__version__}` (GPL-3.0-or-later; evolved from PhenoBSA v1.x; concept DOI: `10.5281/zenodo.25012994`)
- **Job Name**: `{name}`
- **Analysis Mode**: `transgene` (Transgene / T-DNA Residual & Insertion-Site Screening)
- **Plant Lines Analyzed**: `{n_samples}`
- **Transgene-Free Lines (PASS)**: `{n_tf}`
- **Residual Detected (FAIL)**: `{n_fail}`
- **Mapped Host Insertion Loci**: `{n_ins}`

---

## Included Figures
{fig_list}

## Included Supplementary Tables
{tbl_list}

---

## Methods Paragraph (Ready for Manuscript)

Transgene/T-DNA residual screening and host insertion-site mapping were performed using **SeqFree v{__version__}** (evolved from PhenoBSA v1.x; https://github.com/killlove4047-cloud/PhenoBSA; concept DOI: 10.5281/zenodo.25012994). Sequencing reads from `{n_samples}` plant line(s) were aligned against a merged reference comprising the host genome, optional transformation vector sequence, and the built-in 46-element canonical plant transgene/backbone panel. Residual elements (`PRESENT` / `FRAGMENT`), vector backbone contamination, and discordant/split-read host insertion breakpoints were quantified with wild-type endogenous homology masking when provided.

---

## Figure Legends Template

- **Figure (`Fig_Transgene_Coverage_Summary`)**: Vector and transgene element coverage (%) and mean depth across analyzed plant lines (`PASS` / `WARNING` / `FAIL`).
- **Figure (`Fig_Transgene_Elements_Heatmap`)**: Per-line coverage profile across detected transgene and vector backbone elements.
"""

    return f"""# SeqFree SCI Submission Bundle — Methods & Legends Template

- **Software**: SeqFree `v{__version__}` (GPL-3.0-or-later; evolved from PhenoBSA v1.x; concept DOI: `10.5281/zenodo.25012994`)
- **Job Name**: `{name}`
- **Analysis Mode**: `{mode}`
- **Sliding Window / Step**: `{win_kb} kb` / `{step_kb} kb`
- **Minimum Depth Filter**: `{min_depth}x`
- **Variants Retained**: `{n_kept}`
- **Candidate Regions Identified**: `{n_regions}`

---

## Included Figures
{fig_list}

## Included Supplementary Tables
{tbl_list}

---

## Methods Paragraph (Ready for Manuscript)

Bulked segregant analysis and comparative variant mapping were performed using **SeqFree v{__version__}** (evolved from PhenoBSA v1.x; https://github.com/killlove4047-cloud/PhenoBSA; concept DOI: 10.5281/zenodo.25012994), built upon the MutMap v3.0.0 framework (Sugihara et al., 2022, *PeerJ* 10:e13170; Abe et al., 2012, *Nature Biotechnology* 30:174-178). For this dataset (`{name}`, mode `{mode}`), variants were filtered with a minimum read depth of `{min_depth}x` and analyzed using a `{win_kb} kb` sliding window with a `{step_kb} kb` step size, retaining `{n_kept}` variants and identifying `{n_regions}` candidate region(s). Multi-algorithm cross-validation (`SNP-index`, $G'$-value with Benjamini-Hochberg FDR, and $\\mathrm{{ED}}^4$), five-species offline phenotype linking, and Pfam/InterPro domain annotation were executed within SeqFree. Publication figures were exported at 300 DPI (`PNG`) alongside TrueType-embedded vector formats (`PDF` and `SVG`).

---

## Figure Legends Template

- **Figure 1 (`Fig1_GenomeWide_SNPindex`)**: Genome-wide distribution of smoothed `SNP-index` (or `$\\Delta$SNP-index`) across chromosomes. Dashed orange and solid red curves represent the `p95` and `p99` simulation confidence thresholds, respectively.
- **Figure 2 (`Fig2_Chromosomes_SNPindex`)**: Per-chromosome `SNP-index` profiles highlighting candidate peak intervals.
- **Figure 3 (`Fig3_MultiMethod_Consensus`)**: Three-track consensus validation comparing `SNP-index` / `$\\Delta$SNP-index`, tricube-smoothed `$G'`-value`, and Euclidean Distance (`$\\mathrm{{ED}}^4$`) across identical genomic windows.
- **Figure 4 (`Fig4_Genotype_Phenotype_Overview`)**: Summary of cloned trait categories and top-ranked genotype-phenotype candidate genes.
- **Figure 5 & Figure 6 (`Fig5_Compare_Chrom_Distribution` / `Fig6_Compare_Effect_Spectrum`)**: Chromosome-wise differential variant distribution, mutated gene counts, functional consequences, and base-substitution spectrum.
"""


def build_sci_submission_bundle(
    job: dict[str, Any],
    out_dir: str,
    formats: tuple[str, ...] = ("png", "pdf", "svg"),
    dpi: int = 300,
) -> bytes:
    """将 6 类 SCI 出版图 + 7 类附表 + Methods 模板打包为带缓存的 ZIP 字节流。"""
    clean_fmts = tuple(dict.fromkeys(f.lower() for f in formats if f.lower() in ("png", "pdf", "svg"))) or ("png", "pdf", "svg")
    dpi = max(72, min(600, int(dpi or 300)))

    dep_files = [
        os.path.join(out_dir, "summary.json"),
        os.path.join(out_dir, "tables", "snp_index.tsv"),
        os.path.join(out_dir, "tables", "sliding_window.tsv"),
        os.path.join(out_dir, "multi_method", "multi_method_summary.json"),
        os.path.join(out_dir, "multi_method", "multi_method_windows.tsv"),
        os.path.join(out_dir, "phenotype", "phenotype_summary.json"),
        os.path.join(out_dir, "compare", "compare_summary.json"),
        os.path.join(out_dir, "candidates", "candidate_variants.tsv"),
    ]
    sig_parts = [__version__, ",".join(clean_fmts), str(dpi)]
    for df_path in dep_files:
        if os.path.isfile(df_path):
            st = os.stat(df_path)
            sig_parts.append(f"{os.path.basename(df_path)}:{st.st_mtime_ns}:{st.st_size}")
    sig_hash = hashlib.sha1("|".join(sig_parts).encode("utf-8")).hexdigest()[:12]

    cache_dir = os.path.join(out_dir, "plots", "_export")
    cache_zip = os.path.join(cache_dir, f"sci_bundle_{sig_hash}.zip")
    if os.path.isfile(cache_zip) and os.path.getsize(cache_zip) > 0:
        with open(cache_zip, "rb") as cfh:
            return cfh.read()

    cfg = job.get("config") or {}
    summary: dict[str, Any] = {}
    sum_path = os.path.join(out_dir, "summary.json")
    if os.path.isfile(sum_path):
        try:
            with open(sum_path, "r", encoding="utf-8") as fh:
                summary = json.load(fh)
        except Exception:
            summary = {}
    params = summary.get("parameters") or {}

    included_figures: list[str] = []
    included_tables: list[str] = []
    mem = io.BytesIO()

    with zipfile.ZipFile(mem, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf, tempfile.TemporaryDirectory() as tmpdir:
        # ---- Fig 1 & Fig 2: Genome-wide & Per-chromosome SNP-index ----
        tables_dir = os.path.join(out_dir, "tables")
        snp_path = os.path.join(tables_dir, "snp_index.tsv")
        win_path = os.path.join(tables_dir, "sliding_window.tsv")
        if os.path.isfile(snp_path) and os.path.getsize(snp_path) > 0 and os.path.isfile(win_path) and os.path.getsize(win_path) > 0:
            vcf_path = ""
            for cand in (params.get("vcf"), cfg.get("vcf_path"), job.get("vcf_path")):
                if cand and os.path.isfile(str(cand)):
                    vcf_path = str(cand)
                    break
            with open(snp_path, "r", encoding="utf-8", errors="ignore") as fh:
                first = next((ln for ln in fh if ln.strip()), "")
            has_annotation = len(first.rstrip("\r\n").split("\t")) >= 8
            raw_chroms = params.get("chroms") if params.get("chroms") is not None else cfg.get("chroms")
            chroms = str(raw_chroms or "").strip() or None
            try:
                min_contig_len = int((params.get("min_contig_len") if params.get("min_contig_len") is not None else cfg.get("min_contig_len")) or 0)
            except (TypeError, ValueError):
                min_contig_len = 0
            try:
                max_contigs = int((params.get("max_contigs") if params.get("max_contigs") is not None else cfg.get("max_contigs")) or 50)
            except (TypeError, ValueError):
                max_contigs = 50
            include_indel = bool(params.get("include_indel")) if "include_indel" in params else bool(cfg.get("include_indel", False))

            from mutmap.plotting import export_single_plot
            from mutmap.window import load_tables

            snp_df, win_df = load_tables(tables_dir, has_annotation=has_annotation)
            for kind, fig_name in (("manhattan", "Fig1_GenomeWide_SNPindex"), ("chromosomes", "Fig2_Chromosomes_SNPindex")):
                for fmt in clean_fmts:
                    try:
                        p = export_single_plot(
                            tmpdir, kind, vcf_path, snp_df, win_df,
                            str(cfg.get("line_colors") or "#007AFF,#FF9500,#FF3B30"),
                            str(cfg.get("dot_color") or "#8E9AAF"),
                            out_format=fmt, dpi=dpi,
                            mutmap_plus=(job.get("mode") == "mutmap_plus"),
                            has_annotation=has_annotation,
                            include_indel=include_indel,
                            chroms=chroms,
                            min_contig_len=min_contig_len,
                            max_contigs=max_contigs,
                        )
                        if os.path.isfile(p):
                            arc = f"figures/{fig_name}.{fmt}"
                            zf.write(p, arc)
                            included_figures.append(arc)
                    except Exception:
                        pass

        # ---- Fig 3: Multi-method 3-track consensus ----
        mm_sum = os.path.join(out_dir, "multi_method", "multi_method_summary.json")
        mm_win = os.path.join(out_dir, "multi_method", "multi_method_windows.tsv")
        fig3_added = False
        if os.path.isfile(mm_sum) and os.path.isfile(mm_win):
            try:
                import pandas as pd
                from app.bsa_algorithms import _render_multi_method_plot

                with open(mm_sum, "r", encoding="utf-8") as fh:
                    mm_data = json.load(fh)
                mm_df = pd.read_csv(mm_win, sep="\t")
                th = mm_data.get("thresholds") or {}
                cons = mm_data.get("consensus_regions") or []
                g05 = th.get("g_prime_fdr05") if th.get("g_prime_fdr05") is not None else th.get("g_prime_fdr_05")
                g01 = th.get("g_prime_fdr01") if th.get("g_prime_fdr01") is not None else th.get("g_prime_fdr_01")
                ed4_th = th.get("ed4_cutoff") if th.get("ed4_cutoff") is not None else th.get("ed4_threshold")
                is_bonf = th.get("g_prime_bonferroni_fallback")
                if is_bonf is None:
                    is_bonf = th.get("g_prime_is_bonferroni", False)
                for fmt in clean_fmts:
                    out_f3 = os.path.join(tmpdir, f"Fig3_MultiMethod_Consensus.{fmt}")
                    _render_multi_method_plot(
                        out_f3,
                        mm_df,
                        cons,
                        float(g05 or 0.0),
                        float(g01 or 0.0),
                        float(ed4_th or 0.0),
                        bool(mm_data.get("mutmap_plus", job.get("mode") == "mutmap_plus")),
                        dpi=dpi,
                        g_thresh_is_bonferroni=bool(is_bonf),
                    )
                    if os.path.isfile(out_f3):
                        arc = f"figures/Fig3_MultiMethod_Consensus.{fmt}"
                        zf.write(out_f3, arc)
                        included_figures.append(arc)
                        fig3_added = True
            except Exception:
                pass
        if not fig3_added:
            fallback_mm = os.path.join(out_dir, "plots", "multi_method_comparison.png")
            if os.path.isfile(fallback_mm):
                arc = "figures/Fig3_MultiMethod_Consensus.png"
                zf.write(fallback_mm, arc)
                included_figures.append(arc)

        # ---- Fig 4: Genotype-Phenotype Overview ----
        ph_sum = os.path.join(out_dir, "phenotype", "phenotype_summary.json")
        fig4_added = False
        if os.path.isfile(ph_sum):
            try:
                from app.phenotype_linker import _generate_phenotype_plot

                with open(ph_sum, "r", encoding="utf-8") as fh:
                    ph_data = json.load(fh)
                ph_tmp = os.path.join(tmpdir, "ph_plot")
                for fmt in clean_fmts:
                    p4 = _generate_phenotype_plot(
                        ph_tmp,
                        ph_data.get("trait_overview") or [],
                        ph_data.get("cloned_gene_summary") or [],
                        out_format=fmt,
                        dpi=dpi,
                    )
                    if p4 and os.path.isfile(p4):
                        arc = f"figures/Fig4_Genotype_Phenotype_Overview.{fmt}"
                        zf.write(p4, arc)
                        included_figures.append(arc)
                        fig4_added = True
            except Exception as exc:
                import logging
                logging.getLogger(__name__).warning("Fig4 export failed: %s", exc)
        if not fig4_added:
            fallback_ph = os.path.join(out_dir, "plots", "genotype_phenotype_overview.png")
            if os.path.isfile(fallback_ph):
                arc = "figures/Fig4_Genotype_Phenotype_Overview.png"
                zf.write(fallback_ph, arc)
                included_figures.append(arc)

        # ---- Fig 5 & Fig 6: Compare Plots ----
        for src_name, fig_stem in (
            ("compare_chrom_distribution", "Fig5_Compare_Chrom_Distribution"),
            ("compare_effect_spectrum", "Fig6_Compare_Effect_Spectrum"),
        ):
            for fmt in clean_fmts:
                cand_p = os.path.join(out_dir, "plots", f"{src_name}.{fmt}")
                if os.path.isfile(cand_p):
                    arc = f"figures/{fig_stem}.{fmt}"
                    zf.write(cand_p, arc)
                    included_figures.append(arc)

        # ---- Transgene Plots & Tables ----
        tg_sum_p = os.path.join(out_dir, "transgene", "transgene_summary.json")
        if os.path.isfile(tg_sum_p):
            try:
                from app.transgene_analyzer import generate_transgene_plots

                with open(tg_sum_p, "r", encoding="utf-8") as tfh:
                    tg_sum = json.load(tfh)
                tg_tmp = os.path.join(tmpdir, "transgene_plots")
                for fmt in clean_fmts:
                    for tp in generate_transgene_plots(tg_sum, tg_tmp, out_format=fmt, dpi=dpi):
                        stem = os.path.splitext(os.path.basename(tp))[0]
                        label_map = {
                            "transgene_coverage_summary": "Fig_Transgene_Coverage_Summary",
                            "transgene_elements_heatmap": "Fig_Transgene_Elements_Heatmap",
                        }
                        arc = f"figures/{label_map.get(stem, stem)}.{fmt}"
                        zf.write(tp, arc)
                        included_figures.append(arc)
            except Exception as exc:
                import logging
                logging.getLogger(__name__).warning("Transgene plot export failed: %s", exc)

            for rel_src, arc_tbl in (
                ("transgene/transgene_summary.csv", "tables/Table_Transgene_Summary.csv"),
                ("transgene/transgene_elements_detail.csv", "tables/Table_Transgene_Elements_Detail.csv"),
                ("transgene/transgene_insertions.csv", "tables/Table_Transgene_Insertions.csv"),
            ):
                src_p = os.path.join(out_dir, *rel_src.split("/"))
                if os.path.isfile(src_p) and os.path.getsize(src_p) > 0:
                    data_b = _write_sanitized_tsv_to_csv_bytes(src_p)
                    if data_b:
                        zf.writestr(arc_tbl, data_b)
                        included_tables.append(arc_tbl)

        # ---- 7 Supplementary Tables ----
        table_specs = [
            ("candidates/candidate_regions.tsv", "tables/Table_S1_Candidate_Regions.csv"),
            ("candidates/candidate_variants.tsv", "tables/Table_S3_Candidate_Variants.csv"),
            ("tables/chrom_snp_index_summary.csv", "tables/Table_S4_Chrom_SNPindex_Summary.csv"),
            ("multi_method/consensus_regions.tsv", "tables/Table_S5_MultiMethod_Consensus.csv"),
        ]
        for rel_src, arc_tbl in table_specs:
            src_p = os.path.join(out_dir, *rel_src.split("/"))
            if os.path.isfile(src_p) and os.path.getsize(src_p) > 0:
                data_b = _write_sanitized_tsv_to_csv_bytes(src_p)
                if data_b:
                    zf.writestr(arc_tbl, data_b)
                    included_tables.append(arc_tbl)

        # Table S2: aggregated candidate genes
        cand_var_p = os.path.join(out_dir, "candidates", "candidate_variants.tsv")
        t2_b = _aggregate_candidate_genes_table(cand_var_p)
        if t2_b:
            zf.writestr("tables/Table_S2_Candidate_Genes.csv", t2_b)
            included_tables.append("tables/Table_S2_Candidate_Genes.csv")

        # Table S6: phenotype correlations (优先读取完整 CSV 关联表，兼容旧 TSV 与 JSON 摘要回退)
        ph_csv = os.path.join(out_dir, "phenotype", "genotype_phenotype_correlations.csv")
        ph_tsv = os.path.join(out_dir, "phenotype", "phenotype_correlations.tsv")
        if os.path.isfile(ph_csv) and os.path.getsize(ph_csv) > 0:
            with open(ph_csv, "rb") as _pfh:
                t6_b = _pfh.read()
        elif os.path.isfile(ph_tsv) and os.path.getsize(ph_tsv) > 0:
            t6_b = _write_sanitized_tsv_to_csv_bytes(ph_tsv)
        elif os.path.isfile(ph_sum):
            t6_b = _phenotype_json_to_csv_bytes(ph_sum)
        else:
            t6_b = b""
        if t6_b:
            zf.writestr("tables/Table_S6_Phenotype_Correlations.csv", t6_b)
            included_tables.append("tables/Table_S6_Phenotype_Correlations.csv")

        ph_gene_csv = os.path.join(out_dir, "phenotype", "cloned_gene_phenotype_summary.csv")
        if os.path.isfile(ph_gene_csv) and os.path.getsize(ph_gene_csv) > 0:
            with open(ph_gene_csv, "rb") as _pgfh:
                zf.writestr("tables/Table_S6b_Cloned_Gene_Phenotype_Summary.csv", _pgfh.read())
            included_tables.append("tables/Table_S6b_Cloned_Gene_Phenotype_Summary.csv")

        # Table S7: compare summary / mutated genes (兼容 chrom_compare_summary.csv 与旧 chrom_summary.tsv)
        t7_src = os.path.join(out_dir, "compare", "mutated_genes.tsv")
        t7_csv_fb = os.path.join(out_dir, "compare", "chrom_compare_summary.csv")
        if os.path.isfile(t7_src) and os.path.getsize(t7_src) > 0:
            t7_b = _write_sanitized_tsv_to_csv_bytes(t7_src)
        elif os.path.isfile(t7_csv_fb) and os.path.getsize(t7_csv_fb) > 0:
            with open(t7_csv_fb, "rb") as _cfh:
                t7_b = _cfh.read()
        else:
            t7_old = os.path.join(out_dir, "compare", "chrom_summary.tsv")
            t7_b = _write_sanitized_tsv_to_csv_bytes(t7_old) if (os.path.isfile(t7_old) and os.path.getsize(t7_old) > 0) else b""
        if t7_b:
            zf.writestr("tables/Table_S7_Compare_Summary.csv", t7_b)
            included_tables.append("tables/Table_S7_Compare_Summary.csv")

        # Table S8: 基因编辑靶点验证表 (优先读取实际产物 editing_targets_summary.csv，向后兼容旧名)
        ed_csv = os.path.join(out_dir, "compare", "editing_targets_summary.csv")
        if not (os.path.isfile(ed_csv) and os.path.getsize(ed_csv) > 0):
            ed_csv = os.path.join(out_dir, "compare", "editing_targets_validation.csv")
        if os.path.isfile(ed_csv) and os.path.getsize(ed_csv) > 0:
            with open(ed_csv, "rb") as _efh:
                zf.writestr("tables/Table_S8_Editing_Targets_Validation.csv", _efh.read())
            included_tables.append("tables/Table_S8_Editing_Targets_Validation.csv")

        # Table S9: 双基因组结构变异表 (若存在)
        sv_tsv = os.path.join(out_dir, "compare", "structural_variants.tsv")
        if os.path.isfile(sv_tsv) and os.path.getsize(sv_tsv) > 0:
            sv_b = _write_sanitized_tsv_to_csv_bytes(sv_tsv)
            if sv_b:
                zf.writestr("tables/Table_S9_Structural_Variants.csv", sv_b)
                included_tables.append("tables/Table_S9_Structural_Variants.csv")

        # ---- Methods & Legends Template ----
        tpl_md = _build_methods_template(job, summary, included_figures, included_tables)
        zf.writestr("Methods_and_Legends_Template.md", tpl_md.encode("utf-8"))

    bundle_bytes = mem.getvalue()
    try:
        os.makedirs(cache_dir, exist_ok=True)
        tmp_c = cache_zip + ".tmp"
        with open(tmp_c, "wb") as wfh:
            wfh.write(bundle_bytes)
        os.replace(tmp_c, cache_zip)
    except OSError:
        pass
    return bundle_bytes
