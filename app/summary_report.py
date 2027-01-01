"""Self-contained offline Cloning Summary HTML report generator matching SeqFree's Summary UI."""

from __future__ import annotations

import base64
import html
import json
import os
import shutil
import tempfile
import re
from typing import Any, Optional
from urllib.parse import quote

from app import __version__ as STUDIO_VERSION
from app.compare_analyzer import (
    _load_compare_editing_targets,
    _load_compare_pheno_lookup,
    _lookup_pheno_for_gene,
    _pheno_search_text,
    _strip_tx_suffix,
    query_compare_genes,
)
from app.phenotype_linker import query_phenotype_correlations
from app.protein_annotator import annotate_gene_protein, extract_gff_gene_meta

CLONING_REPORT_MARKER = "<!-- PHENOBSA_CLONING_SUMMARY_REPORT -->"
REPORT_LAYOUT_MARKER = "<!-- PHENOBSA_REPORT_LAYOUT_8 -->"
# Keep the offline single-file report convenient for ordinary runs, but avoid
# copying a potentially hundreds-of-MB interactive viewer into every summary.
INLINE_VIEWER_MAX_BYTES = 8 * 1024 * 1024


def has_current_report_layout(filepath: str) -> bool:
    try:
        with open(filepath, "r", encoding="utf-8", errors="ignore") as fh:
            return REPORT_LAYOUT_MARKER in fh.read(1024)
    except OSError:
        return False


def _inline_viewer_markup(out_dir: str, server_url: str, lang: str) -> str:
    """Reuse the original SNPindexViewer, without changing any plot data."""
    path = os.path.join(out_dir, "interactive_viewer.html")
    if not os.path.isfile(path):
        path = os.path.join(out_dir, "report.html")
        if is_cloning_summary_html(path) or not os.path.isfile(path):
            return ""
    title = _t(lang, "染色体交互定位图谱", "Interactive chromosome explorer")
    embedded = False
    attrs = ""
    try:
        if os.path.getsize(path) <= INLINE_VIEWER_MAX_BYTES:
            with open(path, "r", encoding="utf-8") as fh:
                viewer = fh.read(INLINE_VIEWER_MAX_BYTES + 1)
            if 'snpindex-embedded-data' in viewer:
                # The original viewer assumes localStorage is accessible. An
                # offline sandboxed frame can deny it; theme persistence is optional.
                viewer = viewer.replace('const savedTheme = localStorage.getItem("snpindex-viewer-theme");',
                    'let savedTheme = null; try { savedTheme = localStorage.getItem("snpindex-viewer-theme"); } catch (_) {}')
                viewer = viewer.replace('localStorage.setItem("snpindex-viewer-theme", next);',
                    'try { localStorage.setItem("snpindex-viewer-theme", next); } catch (_) {}')
                attrs = f' sandbox="allow-scripts allow-downloads allow-popups allow-popups-to-escape-sandbox" srcdoc="{_esc(viewer)}"'
                embedded = True
    except (OSError, UnicodeError):
        pass
    if not embedded:
        # Load large reports from the same companion file as the existing
        # full-screen viewer. Resolve the API route or 00_核心结果直达 flat name before assigning src.
        attrs = f' data-relative-viewer="interactive_viewer.html" data-flat-viewer="02_交互式缩放图谱.html" data-server-viewer-url="{_esc(server_url)}"'
    hint = _t(lang, "默认全基因组；点击染色体进入同一区域的局部图，使用滚轮、拖选或 + / − 缩放；下拉选择 All chromosomes 返回总览。", "Genome overview first. Click a chromosome to inspect it in the same pane; zoom by wheel, drag or + / −. Select All chromosomes to return.")
    note = "" if embedded else _t(lang, "大型图谱单独保存，请将 interactive_viewer.html 与本报告放在同一文件夹。", "Large viewer: keep interactive_viewer.html beside this report for offline use.")
    return (f'<div class="home-viewer" id="home-viewer"><div class="viewer-heading"><strong>{_esc(title)}</strong>'
            f'<span class="muted small">{_esc(hint)}</span></div>'
            f'<iframe id="home-chromosome-viewer" title="{_esc(title)}"{attrs}></iframe>'
            f'<div id="home-viewer-note" class="muted small">{_esc(note)}</div></div>')


def is_cloning_summary_html(filepath: str) -> bool:
    """判断 HTML 文件是否为 PhenoBSA 统一样式克隆总结报告（而非底层 MutMap 纯交互图）。"""
    if not filepath or not os.path.isfile(filepath):
        return False
    try:
        with open(filepath, "r", encoding="utf-8", errors="ignore") as fh:
            head = fh.read(1024)
        return CLONING_REPORT_MARKER in head
    except OSError:
        return False


def migrate_legacy_interactive_report(out_dir: str) -> Optional[str]:
    """将底层 MutMap 生成的纯交互图 report.html 迁移为 interactive_viewer.html，保留原交互视图。"""
    if not out_dir or not os.path.isdir(out_dir):
        return None
    iv_path = os.path.join(out_dir, "interactive_viewer.html")
    if os.path.isfile(iv_path):
        return iv_path
    raw_path = os.path.join(out_dir, "report.html")
    if os.path.isfile(raw_path) and not is_cloning_summary_html(raw_path):
        try:
            os.replace(raw_path, iv_path)
            return iv_path
        except OSError:
            try:
                shutil.copy2(raw_path, iv_path)
                return iv_path
            except OSError:
                return None
    return None

_TRAIT_EN: dict[str, str] = {
    "yield_grain": "Yield, Grain & Fruit Size",
    "plant_arch": "Plant Architecture & Growth",
    "heading_flower": "Heading, Flowering & Maturity",
    "grain_quality": "Quality, Ripening & Metabolism",
    "biotic_stress": "Disease & Pest Resistance",
    "abiotic_stress": "Abiotic Stress Tolerance",
    "fertility_repro": "Fertility & Reproduction",
    "leaf_pigment": "Leaf, Chloroplast & Senescence",
    "leaf_chloroplast": "Leaf, Chloroplast & Senescence",
    "root_nutrient": "Nutrient Use, Nodulation & Hormones",
    "nutrient_hormone": "Nutrient Use, Nodulation & Hormones",
    "other_cloned": "Other Cloned Genes",
}

_SPECIES_EN: dict[str, str] = {
    "rice": "Rice",
    "arabidopsis": "Arabidopsis",
    "maize": "Maize",
    "tomato": "Tomato",
    "soybean": "Soybean",
    "wheat": "Wheat",
    "rapeseed": "Rapeseed",
    "cotton": "Cotton",
    "barley": "Barley",
    "sorghum": "Sorghum",
    "potato": "Potato",
    "pepper": "Pepper",
    "cucumber": "Cucumber",
    "watermelon": "Watermelon",
    "custom": "Custom Crop",
    "crop": "General Crop",
    "水稻": "Rice",
    "拟南芥": "Arabidopsis",
    "玉米": "Maize",
    "番茄": "Tomato",
    "大豆": "Soybean",
    "小麦": "Wheat",
    "油菜": "Rapeseed",
    "棉花": "Cotton",
}

_TRAIT_GROUP_MAP: dict[str, str] = {
    "plant_arch": "plant_arch",
    "yield_grain": "yield_grain",
    "leaf_pigment": "leaf_pigment",
    "leaf_chloroplast": "leaf_pigment",
    "fertility_repro": "fertility_repro",
    "heading_flower": "fertility_repro",
    "biotic_stress": "biotic_stress",
    "abiotic_stress": "biotic_stress",
}

_FUNNEL_LABELS: dict[str, tuple[str, str]] = {
    "total_vcf_records": ("输入 VCF 变异总数", "Raw VCF records"),
    "kept_variants": ("通过全部过滤（保留有效位点）", "Retained variants"),
    "kept_snps": ("  └ 保留 SNP", "  └ Retained SNPs"),
    "kept_indels": ("  └ 保留 INDEL", "  └ Retained INDELs"),
    "discard_low_qual": ("丢弃：低于最小变异质量 (QUAL)", "Discarded: low QUAL"),
    "discard_missing_gt": ("丢弃：基因型缺失 (./.)", "Discarded: missing GT"),
    "discard_low_depth": ("丢弃：低于最小测序深度 (DP)", "Discarded: low depth"),
    "discard_same_genotype": ("剔除：与野生型基因型相同", "Discarded: same genotype as WT"),
    "discard_wt_only_scope": ("剔除：野生型独有位点", "Discarded: WT-only site"),
    "discard_zygosity": ("过滤：不满足纯合/杂合限定", "Filtered: zygosity"),
    "discard_indel": ("过滤：未启用 INDEL 纳入", "Filtered: INDEL excluded"),
    "discard_low_af": ("过滤：ALT 等位基因支持率不足", "Filtered: low ALT AF"),
    "discard_non_ems": ("过滤：非经典 EMS 转换", "Filtered: non-EMS"),
    "discard_non_biallelic": ("丢弃：非双等位 / 多等位", "Discarded: non-biallelic"),
    "discard_missing_ad": ("丢弃：缺少 AD 深度字段", "Discarded: missing AD"),
    "discard_not_homozygous": ("丢弃：亲本非纯合", "Discarded: parent not homozygous"),
    "discard_monomorphic": ("丢弃：单态位点", "Discarded: monomorphic"),
    "discard_fixed_alt": ("丢弃：双池固定 ALT", "Discarded: fixed ALT"),
    "discard_depth": ("丢弃：测序深度越界 (-d/-D)", "Discarded: depth out of range"),
    "discard_min_snpindex": ("丢弃：低于最小 SNP-index (-m)", "Discarded: below min SNP-index"),
    "discard_strand_bias": ("丢弃：链偏好性过滤 (-S)", "Discarded: strand bias"),
}


def _t(lang: str, zh: str, en: str) -> str:
    return en if lang == "en" else zh


def _esc(val: Any) -> str:
    return html.escape("" if val is None else str(val), quote=True)


def _embed_image_data_uri(fpath: str) -> str:
    if not fpath or not os.path.isfile(fpath):
        return ""
    try:
        if os.path.getsize(fpath) > 15 * 1024 * 1024:
            return ""
        low = fpath.lower()
        if low.endswith(".svg"):
            mime = "image/svg+xml"
        elif low.endswith((".jpg", ".jpeg")):
            mime = "image/jpeg"
        elif low.endswith(".png"):
            mime = "image/png"
        else:
            return ""
        with open(fpath, "rb") as fh:
            b64 = base64.b64encode(fh.read()).decode("ascii")
        return f"data:{mime};base64,{b64}"
    except OSError:
        return ""


def _load_pheno_map(res: dict[str, Any], out_dir: str) -> dict[str, dict[str, Any]]:
    pheno_map: dict[str, dict[str, Any]] = {}

    if out_dir and os.path.isdir(out_dir):
        try:
            pheno_map.update(_load_compare_pheno_lookup(out_dir))
        except Exception:
            pass

    def _put(item: dict[str, Any]) -> None:
        for key in ("symbol", "gene_id", "locus_id", "msu_id", "rap_id"):
            val = item.get(key)
            if val:
                low = str(val).strip().lower()
                for cand in (low, _strip_tx_suffix(low)):
                    if cand and cand not in pheno_map:
                        pheno_map[cand] = item

    ph = res.get("phenotype") or {}
    for h in ph.get("top_highlights") or []:
        if isinstance(h, dict):
            _put(h)
    return pheno_map


def _trait_groups_for_hit(hit: Optional[dict[str, Any]]) -> list[str]:
    if not isinstance(hit, dict):
        return []
    groups: list[str] = []
    raw_cats = [hit.get("primary_category_id"), hit.get("primary_category"), *(hit.get("trait_categories") or [])]
    for cid in raw_cats:
        g = _TRAIT_GROUP_MAP.get(str(cid or "").strip().lower(), "")
        if g and g not in groups:
            groups.append(g)
    return groups


def _trait_label(hit: dict[str, Any], lang: str) -> str:
    cid = str(hit.get("primary_category_id") or hit.get("primary_category") or "")
    czh = str(hit.get("primary_category_zh") or cid or "")
    if lang == "en":
        return _TRAIT_EN.get(cid, _TRAIT_EN.get(czh, czh or cid))
    return czh or _TRAIT_EN.get(cid, cid)


def _species_label(hit: dict[str, Any], lang: str) -> str:
    sp = str(hit.get("species") or "").strip()
    sp_zh = str(hit.get("species_zh") or sp or "").strip()
    if lang == "en":
        return _SPECIES_EN.get(sp.lower(), _SPECIES_EN.get(sp_zh, sp or "Crop"))
    return sp_zh or sp or "作物"


def _resolve_gff_path(res: dict[str, Any]) -> str:
    job = res.get("job") or {}
    cfg = job.get("config") or {}
    summary = res.get("summary") or {}
    params = summary.get("parameters") or {}
    for cand in (cfg.get("gff_path"), params.get("gff"), summary.get("gff")):
        if cand and os.path.isfile(str(cand)):
            return str(cand)
    return ""


def _build_candidate_gene_rows(
    res: dict[str, Any],
    out_dir: str,
    lang: str,
) -> list[dict[str, Any]]:
    job = res.get("job") or {}
    is_cmp = job.get("mode") == "compare"
    regions = res.get("candidate_regions") or []
    variants = res.get("candidate_variants") or []
    pheno_map = _load_pheno_map(res, out_dir)
    gff_path = _resolve_gff_path(res)
    imp_order = {"HIGH": 0, "MODERATE": 1, "LOW": 2, "MODIFIER": 3, "": 4}
    rows: list[dict[str, Any]] = []

    if is_cmp:
        try:
            g_data = query_compare_genes(out_dir=out_dir, page=1, page_size=150, sort_by="impact")
            items = g_data.get("items") or []
        except Exception:
            items = []
        ed_targets = _load_compare_editing_targets(out_dir) if out_dir else []
        cmp_ids = {str(g.get("gene_id") or "") for g in items if g.get("gene_id")} | {str(g.get("gene_name") or "") for g in items if g.get("gene_name")}
        gff_meta = extract_gff_gene_meta(gff_path, target_genes=cmp_ids) if (gff_path and cmp_ids) else {}
        for g in items:
            gname = str(g.get("gene_name") or "")
            gid = str(g.get("gene_id") or "")
            hit = g.get("pheno_hit") or _lookup_pheno_for_gene(pheno_map, gid, gname)
            cat_lbl = _trait_label(hit, lang) if hit else ""
            trait_groups = _trait_groups_for_hit(hit)
            trait_group = trait_groups[0] if trait_groups else ""
            base_label = f"{gname} ({gid})" if (gname and gid and gname != gid) else (gid or gname or "—")
            ph_sym = str((hit or {}).get("symbol") or "").strip()
            label = f"{base_label} ({ph_sym})" if (ph_sym and ph_sym.lower() not in base_label.lower()) else base_label
            n_tot = g.get("n_total", 0)
            n_hom = g.get("n_hom", 0)
            eff = g.get("top_effect") or g.get("top_effect_zh") or "—" if lang == "en" else (g.get("top_effect_zh") or g.get("top_effect") or "—")
            hgvs_s = str(g.get("top_hgvs") or f"{g.get('top_ref', '')}>{g.get('top_alt', '')}")
            max_imp = str(g.get("max_impact") or "MODIFIER").upper()
            from app.protein_annotator import normalize_gene_key
            gm = gff_meta.get(normalize_gene_key(gid)) or gff_meta.get(normalize_gene_key(gname))
            pinfo = annotate_gene_protein(gid or gname, hgvs_p=hgvs_s, impact=max_imp, gff_meta_entry=gm, pheno_hit=hit)
            extra_tokens: list[str] = []
            if hit:
                extra_tokens.append(_pheno_search_text(hit))
            g_chr = str(g.get("chrom") or "")
            g_s = int(g.get("gene_start") or 0)
            g_e = int(g.get("gene_end") or 0)
            g_tp = int(g.get("top_pos") or 0)
            for tgt in ed_targets:
                if str(tgt.get("chrom") or "") != g_chr:
                    continue
                ts = int(tgt.get("start") or 0)
                te = int(tgt.get("end") or ts)
                if (g_s and g_e and ts <= g_e + 2000 and te >= g_s - 2000) or (g_tp and abs(g_tp - ts) <= 2000):
                    extra_tokens.append(str(tgt.get("name") or ""))
                    extra_tokens.append(str(tgt.get("sgrna") or ""))
            rows.append({
                "gene_label": label,
                "gene_symbol": gname or gid,
                "chrom": g_chr,
                "top_pos": g_tp,
                "max_impact": max_imp,
                "top_effect": str(eff),
                "hgvs": hgvs_s,
                "signal_text": _t(lang, f"总 {n_tot} 突变 · 纯合 {n_hom}", f"{n_tot} mut · {n_hom} hom"),
                "pheno_hit": hit,
                "cat_label": cat_lbl,
                "species_label": _species_label(hit, lang) if hit else "",
                "pheno_text": str((hit or {}).get("phenotype_summary") or g.get("description") or g.get("gene_desc") or ""),
                "trait_group": trait_group,
                "trait_groups": trait_groups,
                "search_extra": " ".join(extra_tokens),
                "in_region": True,
                "protein_info": pinfo,
            })
        return rows

    def _in_mapped_region(chrom: str, pos: int) -> bool:
        for r in regions:
            rc = str(r.get("CHROM") or r.get("chrom") or "")
            st = int(float(r.get("START") or r.get("start") or 0))
            ed = int(float(r.get("END") or r.get("end") or 0))
            if rc == str(chrom) and st <= pos <= ed:
                return True
        return False

    by_gene: dict[str, dict[str, Any]] = {}
    for v in variants:
        raw_g = str(v.get("GENE") or v.get("GENE_ID") or "").strip()
        if not raw_g or raw_g in (".", "-") or "intergenic" in raw_g.lower():
            continue
        imp = str(v.get("IMPACT") or v.get("impact") or "MODIFIER").upper()
        raw_idx = v.get("SNPINDEX") or v.get("DELTA_SNPINDEX") or v.get("SNP_INDEX") or v.get("DELTA_SNP_INDEX") or v.get("snp_index") or 0
        try:
            idx_val = float(raw_idx)
        except (TypeError, ValueError):
            idx_val = 0.0
        eff = str(v.get("EFFECT") or v.get("effect") or "—")
        hgvs = str(v.get("HGVS_P") or v.get("HGVS_C") or f"{v.get('REF', '')}>{v.get('ALT', '')}")
        v_chr = str(v.get("CHROM") or v.get("chrom") or "")
        v_pos = int(float(v.get("POSI") or v.get("POS") or 0))
        sig = str(v.get("SIGNIFICANCE") or v.get("significance") or "")

        cur = by_gene.get(raw_g)
        if not cur:
            by_gene[raw_g] = {
                "gene_symbol": raw_g,
                "chrom": v_chr,
                "top_pos": v_pos,
                "max_impact": imp,
                "top_effect": eff,
                "hgvs": hgvs,
                "max_idx": idx_val,
                "sig": sig,
                "in_region": _in_mapped_region(v_chr, v_pos),
                "n_variants": 1,
            }
        else:
            cur["n_variants"] += 1
            if _in_mapped_region(v_chr, v_pos):
                cur["in_region"] = True
            better = (imp_order.get(imp, 9) < imp_order.get(cur["max_impact"], 9)) or (
                imp_order.get(imp, 9) == imp_order.get(cur["max_impact"], 9) and abs(idx_val) > abs(cur["max_idx"])
            )
            if better:
                cur.update({
                    "max_impact": imp,
                    "top_effect": eff,
                    "hgvs": hgvs,
                    "top_pos": v_pos,
                    "max_idx": idx_val,
                    "sig": sig or cur["sig"],
                })

    gff_meta = extract_gff_gene_meta(gff_path, target_genes=set(by_gene.keys())) if (gff_path and by_gene) else {}
    from app.protein_annotator import normalize_gene_key

    enriched: list[dict[str, Any]] = []
    for g in by_gene.values():
        hit = _lookup_pheno_for_gene(pheno_map, g["gene_symbol"], g["gene_symbol"])
        ph_score = float((hit or {}).get("best_score") or (hit or {}).get("correlation_score") or 0)
        sym = str((hit or {}).get("symbol") or "")
        sym_extra = f" ({sym})" if sym and sym.lower() != g["gene_symbol"].lower() else ""
        cat_lbl = _trait_label(hit, lang) if hit else ""
        trait_groups = _trait_groups_for_hit(hit)
        is_plus = str(job.get("mode") or "") == "mutmap_plus"
        metric_lbl = "ΔSNP-index" if is_plus else "SNP-index"
        sig_pfx = f"{g['sig']} · " if g["sig"] else ""
        n_v = g["n_variants"]
        val_txt = f"{g['max_idx']:+.3f}" if is_plus else f"{g['max_idx']:.3f}"
        sig_txt = _t(
            lang,
            f"{sig_pfx}{metric_lbl} {val_txt}（共 {n_v} 个位点）",
            f"{sig_pfx}{metric_lbl} {val_txt} ({n_v} {'site' if n_v == 1 else 'sites'})",
        )
        ph_desc = str((hit or {}).get("phenotype_summary") or "")
        if lang == "en":
            ph_desc = re.sub(r"性状关键词[：:]", "Keywords:", ph_desc)
        gm = gff_meta.get(normalize_gene_key(g["gene_symbol"]))
        pinfo = annotate_gene_protein(
            g["gene_symbol"],
            hgvs_p=g["hgvs"],
            impact=g["max_impact"],
            gff_meta_entry=gm,
            pheno_hit=hit,
        )
        enriched.append({
            **g,
            "gene_label": f"{g['gene_symbol']}{sym_extra}",
            "ph_score": ph_score,
            "pheno_hit": hit,
            "cat_label": cat_lbl,
            "species_label": _species_label(hit, lang) if hit else "",
            "signal_text": sig_txt,
            "pheno_text": ph_desc,
            "trait_group": trait_groups[0] if trait_groups else "",
            "trait_groups": trait_groups,
            "search_extra": _pheno_search_text(hit) if hit else "",
            "protein_info": pinfo,
        })

    enriched.sort(
        key=lambda x: (
            0 if x["in_region"] else 1,
            0 if x["max_impact"] in ("HIGH", "MODERATE") else 1,
            -x["ph_score"],
            0 if x.get("protein_info", {}).get("has_domain_hit") else 1,
            imp_order.get(x["max_impact"], 9),
            -abs(x["max_idx"]),
        )
    )
    return enriched[:150]


_PLOT_TITLE_EN = {
    "全基因组曼哈顿图": "Genome-wide Manhattan Plot",
    "分染色体 SNP-index 分布图": "Per-Chromosome SNP-index Plot",
    "多算法三轨交叉验证图 (SNP-index · G' · ED⁴)": "Multi-Method Cross-Validation (SNP-index · G'-value · ED⁴)",
    "基因型-表型农艺性状富集与高优先靶点总览图": "Genotype-Phenotype Agronomic Trait Enrichment & Top Targets",
}


def _collect_plots(res: dict[str, Any], out_dir: str, is_cmp: bool, lang: str = "zh") -> list[dict[str, str]]:
    plots_dir = os.path.join(out_dir, "plots") if out_dir else ""
    raw_plots = res.get("plots") or []
    candidates: list[tuple[str, str, str]] = []

    if plots_dir and os.path.isdir(plots_dir):
        def _is_mutmap_plot_name(fn_low: str) -> bool:
            return any(tok in fn_low for tok in ("snp_index", "mutmap", "multi_method"))

        for p in raw_plots:
            fn = str(p.get("filename") or "")
            if not fn or not fn.lower().endswith((".png", ".jpg", ".jpeg", ".svg")):
                continue
            if is_cmp and _is_mutmap_plot_name(fn.lower()):
                continue
            fp = os.path.join(plots_dir, fn)
            if os.path.isfile(fp):
                raw_t = str(p.get("title") or fn)
                t_disp = _PLOT_TITLE_EN.get(raw_t, raw_t) if lang == "en" else raw_t
                candidates.append((fn, t_disp, fp))
        if not candidates:
            for fn in sorted(os.listdir(plots_dir)):
                if fn.lower().endswith((".png", ".jpg", ".jpeg", ".svg")):
                    if is_cmp and _is_mutmap_plot_name(fn.lower()):
                        continue
                    candidates.append((fn, fn, os.path.join(plots_dir, fn)))

    def _priority(item: tuple[str, str, str]) -> tuple[int, str]:
        low = item[0].lower()
        if is_cmp:
            if "compare_chrom" in low or "compare_overview" in low:
                return (0, low)
            if "genotype_phenotype" in low:
                return (1, low)
            if "compare_spectrum" in low:
                return (2, low)
            return (3, low)
        if "snp_index_manhattan" in low:
            return (0, low)
        if ("snp_index" in low or "mutmap" in low) and "multi_method" not in low:
            return (1, low)
        if "multi_method" in low:
            return (2, low)
        if "genotype_phenotype" in low:
            return (3, low)
        return (4, low)

    candidates.sort(key=_priority)
    out: list[dict[str, str]] = []
    for fn, title, fp in candidates:
        uri = _embed_image_data_uri(fp)
        if uri:
            out.append({"filename": fn, "title": title, "data_uri": uri})
    return out


def _format_runtime(sec: Any) -> str:
    try:
        s = float(sec)
    except (TypeError, ValueError):
        return ""
    if s >= 3600:
        return f"{s / 3600:.2f} h"
    if s >= 60:
        return f"{s / 60:.1f} min"
    return f"{s:.2f} s"


def _shared_report_css() -> str:
    """返回与 SeqFree 结果中心视觉一致的统一样式表（供克隆/对比与编辑全检离线报告共用）。"""
    return """  :root {
    --bg: #f5f6f8;
    --surface: #ffffff;
    --text: #1d1d1f;
    --muted: #6e6e73;
    --border: rgba(15, 23, 42, 0.08);
    --primary: #0f6d7a;
    --teal: #0f766e;
    --purple: #6d28d9;
    --blue: #007aff;
    --red: #dc2626;
    --amber: #d97706;
    --green: #15803d;
    --shadow: 0 2px 10px rgba(15, 23, 42, 0.04);
    --mono: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  }
  * { box-sizing: border-box; }
  body {
    margin: 0;
    background: var(--bg);
    color: var(--text);
    font-family: -apple-system, BlinkMacSystemFont, "SF Pro Text", "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif;
    font-size: 14px;
    line-height: 1.5;
    -webkit-font-smoothing: antialiased;
  }
  .page { max-width: 1400px; margin: 0 auto; padding: 20px 28px 44px; }
  .results-header {
    display: flex; align-items: center; justify-content: space-between;
    flex-wrap: wrap; gap: 12px; margin-bottom: 12px;
  }
  .results-title-info h1 {
    margin: 0 0 5px; font-size: 21px; font-weight: 700; letter-spacing: -0.02em; color: var(--text);
  }
  .results-meta-tags {
    display: flex; align-items: center; flex-wrap: wrap; gap: 8px; font-size: 12.5px; color: var(--muted);
  }
  .brand-chip {
    display: inline-flex; align-items: center; padding: 2px 8px; border-radius: 999px;
    background: var(--primary); color: #fff; font-size: 11px; font-weight: 700; letter-spacing: 0.02em;
  }
  .mode-pill {
    display: inline-flex; align-items: center; padding: 2px 9px; border-radius: 999px;
    font-size: 11.5px; font-weight: 600;
  }
  .mode-pill.teal { background: rgba(15, 109, 122, 0.12); color: var(--primary); }
  .mode-pill.purple { background: rgba(124, 58, 237, 0.11); color: var(--purple); }
  .top-actions { display: flex; gap: 8px; flex-wrap: wrap; align-items: center; }
  .btn {
    border: 1px solid var(--border); background: var(--surface); color: var(--text);
    padding: 7px 14px; border-radius: 999px; font-size: 12.5px; font-weight: 600;
    cursor: pointer; transition: all 0.15s ease;
    text-decoration: none; display: inline-flex; align-items: center; gap: 5px;
  }
  .btn:hover { border-color: rgba(15, 23, 42, 0.22); transform: translateY(-1px); }
  .btn-primary { background: var(--primary); color: #fff; border-color: var(--primary); }
  .btn-primary:hover { background: #0c5a65; border-color: #0c5a65; }
  .btn-tinted { background: #e6f4f1; color: var(--teal); border-color: rgba(15, 118, 110, 0.22); }
  .btn-tinted:hover { background: #d5ece7; }
  .btn-secondary { background: var(--surface); color: var(--text); border-color: rgba(15, 23, 42, 0.12); }
  .btn-xs { padding: 4px 10px; font-size: 11.5px; }
  .output-dir-banner {
    display: flex; align-items: center; flex-wrap: wrap; gap: 8px 10px;
    padding: 9px 14px; margin-bottom: 14px; border-radius: 12px;
    background: linear-gradient(135deg, rgba(15, 118, 110, 0.06) 0%, rgba(255, 255, 255, 0.92) 100%);
    border: 1px solid rgba(15, 118, 110, 0.22); font-size: 12.5px;
  }
  .output-dir-label { font-weight: 600; color: var(--text); white-space: nowrap; }
  .output-dir-path {
    font-family: var(--mono); font-size: 12px; color: var(--primary);
    background: rgba(15, 109, 122, 0.07); padding: 3px 8px; border-radius: 7px;
    word-break: break-all; user-select: all; flex: 1 1 260px;
  }
  .output-dir-extra { font-size: 11.5px; color: var(--muted); font-family: var(--mono); }
  .output-dir-actions { display: inline-flex; align-items: center; gap: 6px; margin-left: auto; }
  .compute-env-banner {
    display: flex; align-items: center; flex-wrap: wrap; gap: 6px 10px;
    padding: 8px 14px; margin-bottom: 14px; border-radius: 12px;
    background: linear-gradient(135deg, rgba(15, 23, 42, 0.03) 0%, rgba(255, 255, 255, 0.96) 100%);
    border: 1px solid rgba(15, 23, 42, 0.09); font-size: 12px; color: var(--text);
  }
  .compute-env-label { font-weight: 600; color: var(--text); white-space: nowrap; }
  .compute-chip {
    display: inline-flex; align-items: center; gap: 5px;
    padding: 2px 8px; border-radius: 7px; background: #fff;
    border: 1px solid rgba(15, 23, 42, 0.08); line-height: 1.45;
  }
  .compute-chip-k { color: var(--muted); font-size: 11.2px; }
  .compute-chip-v { color: var(--text); font-weight: 600; font-family: var(--mono); font-size: 11.5px; }
  .kpi-grid {
    display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 10px; margin-bottom: 12px;
  }
  .kpi-card {
    display: block; text-decoration: none; color: inherit;
    background: var(--surface); border: 1px solid rgba(15, 23, 42, 0.06); border-radius: 14px;
    padding: 11px 16px; box-shadow: var(--shadow); transition: transform 0.16s ease, border-color 0.16s ease;
  }
  .kpi-card:hover { transform: translateY(-2px); border-color: rgba(15, 109, 122, 0.35); }
  .kpi-label { font-size: 12px; color: var(--muted); font-weight: 500; }
  .kpi-value { font-size: 22px; font-weight: 700; letter-spacing: -0.025em; margin: 2px 0; font-variant-numeric: tabular-nums; }
  .kpi-value.teal { color: var(--teal); }
  .kpi-value.red { color: var(--red); }
  .kpi-sub { font-size: 11.5px; color: var(--muted); }
  .verdict-banner {
    display: flex; align-items: center; gap: 14px; padding: 13px 18px; border-radius: 16px;
    background: radial-gradient(420px 180px at 95% 15%, rgba(245, 158, 11, 0.14), transparent 70%),
                linear-gradient(135deg, #f3fafb 0%, #ffffff 55%, #fefcf6 100%);
    border: 1px solid rgba(15, 109, 122, 0.22); margin-bottom: 14px; box-shadow: var(--shadow);
  }
  .verdict-icon {
    width: 40px; height: 40px; border-radius: 11px; flex-shrink: 0;
    background: rgba(15, 109, 122, 0.10); color: var(--primary);
    display: flex; align-items: center; justify-content: center; font-size: 19px;
  }
  .verdict-title { font-size: 15px; font-weight: 700; color: #134e4a; }
  .verdict-sub { font-size: 12.5px; color: var(--muted); margin-top: 2px; }
  .two-genome-strip {
    display: flex; flex-wrap: wrap; align-items: center; gap: 8px 14px;
    padding: 10px 14px; margin-bottom: 14px; border-radius: 12px;
    background: #faf5ff; border: 1px solid rgba(124, 58, 237, 0.2); font-size: 12.5px;
  }
  .tg-pill {
    display: inline-flex; align-items: center; gap: 5px;
    background: rgba(255, 255, 255, 0.85); border: 1px solid rgba(124, 58, 237, 0.18);
    border-radius: 8px; padding: 3px 9px; font-size: 12px;
  }
  .tg-pill strong { color: #5b21b6; }
  .warn-banner {
    background: #fffbeb; border: 1px solid #fcd34d; color: #92400e;
    border-radius: 12px; padding: 12px 16px; margin-bottom: 14px; font-size: 12.5px;
  }
  .card {
    background: var(--surface); border: 1px solid var(--border); border-radius: 16px;
    padding: 18px 20px; box-shadow: var(--shadow); margin-bottom: 16px;
  }
  .card-head {
    display: flex; align-items: flex-start; justify-content: space-between; gap: 12px;
    flex-wrap: wrap; margin-bottom: 12px;
  }
  .card-head h2 { margin: 0; font-size: 16px; font-weight: 700; }
  .muted { color: var(--muted); }
  .small { font-size: 12px; }
  .tabular { font-variant-numeric: tabular-nums; }
  .plot-tabs {
    display: inline-flex; gap: 4px; flex-wrap: wrap;
    background: rgba(15, 23, 42, 0.05); padding: 3px; border-radius: 999px;
  }
  .pill-btn {
    border: 1px solid transparent; background: transparent; color: var(--text);
    padding: 5px 12px; border-radius: 999px; font-size: 12px; font-weight: 500; cursor: pointer;
    transition: all 0.15s ease;
  }
  .pill-btn:hover { background: rgba(255, 255, 255, 0.7); }
  .pill-btn.active { background: var(--primary); color: #fff; border-color: var(--primary); }
  .trait-pills .pill-btn { border-color: var(--border); background: #f3f4f6; }
  .trait-pills .pill-btn.active { background: var(--primary); color: #fff; border-color: var(--primary); }
  .plot-stage {
    border: 1px solid var(--border); border-radius: 12px; overflow: hidden; background: #fff; text-align: center;
  }
  .home-viewer { display: none; }
  .showing-interactive .home-viewer { display: block; }
  .showing-interactive .static-plot-panel { display: none; }
  .static-plot-panel #hero-sub { margin-bottom: 6px; }
  .viewer-heading { display: flex; gap: 10px; flex-wrap: wrap; align-items: baseline; margin: 0 0 8px; }
  #home-chromosome-viewer { display: block; width: 100%; height: clamp(740px, 86vh, 1100px); border: 1px solid var(--border); border-radius: 10px; background: #fff; }
  #home-chromosome-viewer.is-genome-overview { height: clamp(520px, 58vh, 650px); }
  @media (max-width: 1050px) { #home-chromosome-viewer.is-genome-overview { height: clamp(740px, 86vh, 1100px); } }
  .plot-stage img { display: block; width: 100%; height: auto; max-height: 540px; object-fit: contain; cursor: zoom-in; }
  .region-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(290px, 1fr)); gap: 10px; }
  .region-card {
    text-align: left; background: #fff; border: 1px solid var(--border); border-radius: 12px;
    padding: 12px 14px; cursor: pointer; transition: all 0.15s ease;
  }
  .region-card.p99 { border-color: rgba(220, 38, 38, 0.25); background: linear-gradient(180deg, #fffafa 0%, #fff 60%); }
  .region-card.selected { border-color: var(--blue); box-shadow: 0 0 0 2px rgba(0, 122, 255, 0.18); }
  .region-head { display: flex; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 6px; }
  .region-coord { font-weight: 700; font-size: 13.5px; }
  .region-metrics { display: flex; flex-wrap: wrap; gap: 10px; font-size: 12px; color: var(--muted); }
  .region-metrics strong { color: var(--text); }
  .filter-bar {
    display: flex; align-items: center; justify-content: space-between; gap: 10px;
    flex-wrap: wrap; margin-bottom: 12px;
  }
  .trait-pills { display: flex; gap: 6px; flex-wrap: wrap; }
  .search-input {
    min-width: 240px; flex: 1; max-width: 340px; padding: 7px 12px;
    border-radius: 999px; border: 1px solid var(--border); font-size: 12.5px; outline: none;
  }
  .search-input:focus { border-color: var(--blue); }
  .table-wrap { overflow-x: auto; }
  table { width: 100%; border-collapse: collapse; font-size: 12.8px; }
  th {
    text-align: left; padding: 10px 10px; font-size: 11.5px; color: var(--muted);
    border-bottom: 1px solid var(--border); background: #fafafa; white-space: nowrap;
  }
  td { padding: 11px 10px; border-bottom: 1px solid rgba(15, 23, 42, 0.05); vertical-align: top; }
  tr:hover td { background: #f9fafb; }
  .rank-cell { font-weight: 700; color: var(--amber); white-space: nowrap; }
  .gene-main { font-weight: 700; color: var(--text); }
  .hgvs { background: #f3f4f6; padding: 2px 6px; border-radius: 6px; font-size: 11.5px; }
  .badge {
    display: inline-block; padding: 2px 8px; border-radius: 999px; font-size: 11px; font-weight: 700;
  }
  .badge.high { background: #fee2e2; color: #b91c1c; }
  .badge.moderate { background: #fef3c7; color: #b45309; }
  .badge.low { background: #e0f2fe; color: #0369a1; }
  .badge.muted-badge { background: #f3f4f6; color: #4b5563; }
  .badge.ok { background: #dcfce7; color: #15803d; }
  .badge.tier-s { background: #fef3c7; color: #92400e; }
  .badge.tier-a { background: #dbeafe; color: #1d4ed8; }
  .badge.tier-b { background: #f3f4f6; color: #374151; }
  .badge.sp { background: #e6f4f1; color: #0f766e; }
  .badge.cat { background: #f3e8ff; color: #6b21a8; }
  .badge.domain-hit { background: #fef2f2; color: #b91c1c; border: 1px solid #fecaca; }
  .kb-badges { margin-bottom: 4px; display: flex; flex-wrap: wrap; gap: 4px; }
  .kb-desc { font-size: 12px; color: #374151; max-width: 460px; margin-top: 3px; }
  .prot-desc { font-size: 12.2px; color: #1e293b; max-width: 460px; line-height: 1.42; margin-bottom: 4px; }
  .prot-dom-box { margin: 4px 0 5px; }
  .prot-svg-wrap { margin-bottom: 3px; line-height: 0; }
  .domain-svg { max-width: 100%; height: auto; display: block; }
  .dom-chips { display: flex; flex-wrap: wrap; gap: 4px; }
  .dom-chip {
    display: inline-block; padding: 1px 6px; border-radius: 5px; font-size: 10.8px;
    background: #f1f5f9; color: #334155; border: 1px solid #e2e8f0;
  }
  .dom-chip.is-hit { background: #fff1f2; color: #be123c; border-color: #fda4af; font-weight: 600; }
  .dom-chip.more { background: #f8fafc; color: #64748b; }
  .ext-links { display: flex; flex-wrap: wrap; gap: 5px; margin-top: 5px; }
  .ext-chip {
    display: inline-flex; align-items: center; padding: 1px 7px; border-radius: 999px;
    font-size: 10.8px; font-weight: 600; text-decoration: none;
    background: #eff6ff; color: #1d4ed8; border: 1px solid #bfdbfe;
  }
  .ext-chip:hover { background: #dbeafe; }
  .empty-note { padding: 20px; text-align: center; color: var(--muted); }
  details.qc-details summary { cursor: pointer; font-weight: 700; font-size: 14.5px; }
  .qc-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(320px, 1fr)); gap: 16px; margin-top: 14px; }
  .funnel-row { display: grid; grid-template-columns: 180px 1fr 110px; gap: 8px; align-items: center; margin-bottom: 6px; font-size: 12px; }
  .funnel-track { height: 8px; background: #f1f5f9; border-radius: 999px; overflow: hidden; }
  .funnel-fill { height: 100%; border-radius: 999px; background: #94a3b8; }
  .funnel-fill.kept { background: #0f766e; }
  .funnel-fill.total { background: #007aff; }
  .funnel-num { text-align: right; font-variant-numeric: tabular-nums; color: var(--muted); }
  .param-grid { display: flex; flex-wrap: wrap; gap: 8px; }
  .param-pill { background: #f8fafc; border: 1px solid var(--border); border-radius: 8px; padding: 5px 9px; font-size: 12px; display: flex; gap: 6px; }
  .cmd-box pre { background: #0f172a; color: #e2e8f0; padding: 10px 12px; border-radius: 10px; overflow-x: auto; font-size: 11.5px; }
  .footer { text-align: center; color: var(--muted); font-size: 12px; margin-top: 20px; }
  .lightbox {
    position: fixed; inset: 0; background: rgba(15, 23, 42, 0.85); display: none;
    align-items: center; justify-content: center; padding: 20px; z-index: 9999; cursor: zoom-out;
  }
  .lightbox.open { display: flex; }
  .lightbox img { max-width: 96vw; max-height: 92vh; border-radius: 10px; background: #fff; }
  @media (max-width: 900px) { .page { padding: 16px 14px 36px; } .edit-two-col { grid-template-columns: 1fr; } }
  @media (max-width: 820px) { .kpi-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
  @media print {
    body { background: #fff; }
    .top-actions, .output-dir-actions, .plot-tabs, .filter-bar, .home-viewer { display: none !important; }
    .showing-interactive .static-plot-panel { display: block !important; }
    .card, .kpi-card, .verdict-banner, .output-dir-banner, .compute-env-banner { box-shadow: none; break-inside: avoid; }
  }"""


def _resolve_display_dir(out_dir: str) -> str:
    if not out_dir:
        return ""
    core_dir = os.path.join(os.path.dirname(out_dir), "00_核心结果直达")
    if os.path.isdir(core_dir):
        try:
            if os.listdir(core_dir):
                return core_dir
        except OSError:
            pass
    return out_dir


def _collect_compute_info(res: dict[str, Any], out_dir: str) -> dict[str, Any]:
    """收集运行电脑硬件信息与实际使用的线程/内存/调度参数（兼容新旧任务目录）。"""
    job = res.get("job") or {}
    job_dir = os.path.dirname(os.path.normpath(out_dir)) if out_dir else ""
    payload_data: dict[str, Any] = {}
    if job_dir:
        p_path = os.path.join(job_dir, "payload.json")
        if os.path.isfile(p_path):
            try:
                with open(p_path, "r", encoding="utf-8", errors="replace") as fh:
                    obj = json.load(fh)
                    if isinstance(obj, dict):
                        payload_data = obj
            except Exception:
                payload_data = {}

    cfg: dict[str, Any] = {}
    if isinstance(payload_data.get("config"), dict):
        cfg.update(payload_data["config"])
    if isinstance(job.get("config"), dict):
        cfg.update(job["config"])

    # 1. 主机硬件快照：job > payload.json > 实时轻量采集兜底
    host: dict[str, Any] = {}
    if isinstance(job.get("compute_env"), dict) and job["compute_env"]:
        host = dict(job["compute_env"])
    elif isinstance(payload_data.get("compute_env"), dict) and payload_data["compute_env"]:
        host = dict(payload_data["compute_env"])
    else:
        try:
            from app.hardware_check import capture_compute_snapshot

            host = capture_compute_snapshot()
        except Exception:
            host = {}

    # 2. WSL 运行时信息
    wsl_meta: dict[str, Any] = {}
    if job_dir:
        w_path = os.path.join(job_dir, "wsl_runtime.json")
        if os.path.isfile(w_path):
            try:
                with open(w_path, "r", encoding="utf-8", errors="replace") as fh:
                    obj = json.load(fh)
                    if isinstance(obj, dict):
                        wsl_meta = obj
            except Exception:
                wsl_meta = {}

    # 3. 上游实测性能表 upstream/work/qc/performance.tsv
    perf: dict[str, str] = {}
    if job_dir:
        perf_path = os.path.join(job_dir, "upstream", "work", "qc", "performance.tsv")
        if os.path.isfile(perf_path):
            try:
                with open(perf_path, "r", encoding="utf-8", errors="replace") as fh:
                    lines = [ln.strip() for ln in fh if ln.strip()]
                if len(lines) >= 2:
                    hdr = lines[0].split("\t")
                    vals = lines[1].split("\t")
                    perf = {hdr[i]: vals[i] for i in range(min(len(hdr), len(vals)))}
            except Exception:
                perf = {}

    # 4. 解析 job.log 中的实际调度行（前 256 KB 足够）
    sched_cpu_used: Optional[int] = None
    sched_cpu_total: Optional[int] = None
    avail_ram_mib: Optional[int] = None
    log_samples_parallel: Optional[int] = None
    log_map_threads_each: Optional[int] = None
    log_sort_mem_spec: str = ""
    call_parallel: Optional[int] = None
    log_aligner: str = ""
    if job_dir:
        log_path = os.path.join(job_dir, "job.log")
        if os.path.isfile(log_path):
            try:
                with open(log_path, "r", encoding="utf-8", errors="replace") as fh:
                    log_head = fh.read(262144)
                m_sched = re.search(r"\[调度\]\s*([^\r\n]+)", log_head)
                if m_sched:
                    s_line = m_sched.group(1)
                    m_cpu = re.search(r"CPU\s+(\d+)/(\d+)", s_line)
                    if m_cpu:
                        sched_cpu_used = int(m_cpu.group(1))
                        sched_cpu_total = int(m_cpu.group(2))
                    m_mem = re.search(r"可用\s+(\d+)\s*MiB", s_line)
                    if m_mem:
                        avail_ram_mib = int(m_mem.group(1))
                    m_par = re.search(r"(\d+)\s*路样本", s_line)
                    if m_par:
                        log_samples_parallel = int(m_par.group(1))
                    m_mt = re.search(r"每路比对\s+(\d+)\s*线程", s_line)
                    if m_mt:
                        log_map_threads_each = int(m_mt.group(1))
                    m_sm = re.search(r"排序\s+([0-9]+×[0-9A-Za-z]+|[0-9A-Za-z]+)", s_line)
                    if m_sm:
                        log_sort_mem_spec = m_sm.group(1)
                m_call = re.search(r"\[变异检测\][^\r\n]*?(\d+)\s*路并行", log_head)
                if m_call:
                    call_parallel = int(m_call.group(1))
                m_tg = re.search(
                    r"\[tg_align\]\s*调度：比对器=([^\s·]+)\s*·\s*映射\s+(\d+)\s*线程\s*·\s*排序\s+([^\s·]+)\s*·\s*可用内存\s+(\d+)\s*MiB",
                    log_head,
                )
                if m_tg:
                    log_aligner = m_tg.group(1).strip()
                    if log_map_threads_each is None:
                        log_map_threads_each = int(m_tg.group(2))
                    if not log_sort_mem_spec:
                        log_sort_mem_spec = m_tg.group(3).strip()
                    if avail_ram_mib is None:
                        avail_ram_mib = int(m_tg.group(4))
            except Exception:
                pass

    def _to_int(val: Any) -> Optional[int]:
        try:
            v = int(str(val).strip())
            return v if v > 0 else None
        except Exception:
            return None

    samples_parallel = _to_int(perf.get("samples_parallel")) or log_samples_parallel
    map_threads_each = _to_int(perf.get("map_threads_each")) or log_map_threads_each
    perf_cpu = _to_int(perf.get("cpu"))
    cfg_threads = _to_int(cfg.get("threads"))

    used_threads: Optional[int] = perf_cpu or sched_cpu_used
    if used_threads is None and samples_parallel and map_threads_each:
        used_threads = samples_parallel * map_threads_each
    elif used_threads is None and map_threads_each:
        used_threads = map_threads_each
    elif used_threads is None and cfg_threads:
        used_threads = cfg_threads

    sort_mem_spec = log_sort_mem_spec
    if not sort_mem_spec and perf.get("sort_mem_each"):
        s_each = str(perf["sort_mem_each"]).strip()
        if s_each and s_each.lower() != "auto":
            sort_mem_spec = f"{samples_parallel}×{s_each}" if (samples_parallel and samples_parallel > 1) else s_each
    if not sort_mem_spec and cfg.get("sort_mem") and str(cfg.get("sort_mem")).lower() != "auto":
        sort_mem_spec = str(cfg.get("sort_mem")).strip()

    aligner = log_aligner or (str(cfg.get("aligner") or "").strip() if (perf or wsl_meta or cfg.get("job_type") == "fastq_wsl") else "")
    is_wsl = bool(
        wsl_meta.get("execution_mode") == "wsl"
        or str(cfg.get("job_type") or "") == "fastq_wsl"
        or (str(cfg.get("target_env") or "") == "wsl" and bool(perf))
    )
    distro = str(wsl_meta.get("distro") or cfg.get("wsl_distro") or "").strip()
    exec_env = f"WSL2 ({distro})" if (is_wsl and distro) else ("WSL2" if is_wsl else "")

    runtime_avail_ram_gb = round(avail_ram_mib / 1024.0, 1) if (avail_ram_mib and avail_ram_mib > 0) else None
    upstream_timing: dict[str, int] = {}
    for tk in ("index_sec", "qc_align_sec", "call_sec", "total_sec"):
        raw_t = perf.get(tk)
        if raw_t is not None and str(raw_t).strip().isdigit():
            upstream_timing[tk] = int(str(raw_t).strip())

    cpu_cores = _to_int(host.get("cpu_cores")) or sched_cpu_total
    ram_total_gb: Optional[float] = None
    try:
        if float(host.get("ram_total_gb") or 0) > 0:
            ram_total_gb = round(float(host["ram_total_gb"]), 1)
    except Exception:
        ram_total_gb = None
    wsl_ram_gb: Optional[float] = None
    try:
        if host.get("wsl_ram_gb") is not None and float(host["wsl_ram_gb"]) > 0:
            wsl_ram_gb = round(float(host["wsl_ram_gb"]), 1)
    except Exception:
        wsl_ram_gb = None
    ram_avail_gb: Optional[float] = None
    try:
        if float(host.get("ram_avail_gb") or 0) > 0:
            ram_avail_gb = round(float(host["ram_avail_gb"]), 1)
    except Exception:
        ram_avail_gb = None

    return {
        "os": str(host.get("os") or "").strip(),
        "cpu_model": str(host.get("cpu_model") or "").strip(),
        "cpu_cores": cpu_cores,
        "ram_total_gb": ram_total_gb,
        "ram_avail_gb": ram_avail_gb,
        "wsl_ram_gb": wsl_ram_gb,
        "runtime_avail_ram_gb": runtime_avail_ram_gb,
        "used_threads": used_threads,
        "used_threads_from_schedule": bool(perf_cpu or sched_cpu_used or map_threads_each),
        "used_threads_manual": bool(cfg_threads and not (perf_cpu or sched_cpu_used or map_threads_each)),
        "samples_parallel": samples_parallel,
        "map_threads_each": map_threads_each,
        "sort_mem_spec": sort_mem_spec,
        "call_parallel": call_parallel,
        "aligner": aligner,
        "exec_env": exec_env,
        "is_wsl": is_wsl,
        "upstream_timing": upstream_timing,
        "software_version": str(job.get("software_version") or STUDIO_VERSION).strip(),
        "python_version": str(host.get("python_version") or "").strip(),
    }


def _render_compute_banner(compute: dict[str, Any], lang: str) -> str:
    """渲染报告顶部的紧凑运行环境信息条（电脑、内存、实际线程、排序内存）。"""
    if not compute:
        return ""
    chips: list[tuple[str, str]] = []

    cpu_parts: list[str] = []
    if compute.get("cpu_model"):
        cpu_parts.append(str(compute["cpu_model"]))
    if compute.get("cpu_cores"):
        cpu_parts.append(_t(lang, f"{compute['cpu_cores']} 核", f"{compute['cpu_cores']} cores"))
    host_str = " · ".join(p for p in [" ".join(cpu_parts).strip(), compute.get("os") or ""] if p)
    if host_str:
        chips.append((_t(lang, "电脑", "Host"), host_str))

    ram_total = compute.get("ram_total_gb")
    rt_avail = compute.get("runtime_avail_ram_gb")
    wsl_cap = compute.get("wsl_ram_gb")
    if ram_total:
        if compute.get("is_wsl") and rt_avail:
            ram_str = _t(lang, f"{ram_total:.1f} GB（WSL2 可用 {rt_avail:.1f} GB）", f"{ram_total:.1f} GB (WSL2 avail {rt_avail:.1f} GB)")
        elif compute.get("is_wsl") and wsl_cap:
            ram_str = _t(lang, f"{ram_total:.1f} GB（WSL2 限额 {wsl_cap:.1f} GB）", f"{ram_total:.1f} GB (WSL2 cap {wsl_cap:.1f} GB)")
        else:
            ram_str = f"{ram_total:.1f} GB"
        chips.append((_t(lang, "内存", "RAM"), ram_str))
    elif rt_avail:
        chips.append((_t(lang, "WSL2 可用内存", "WSL2 Avail RAM"), f"{rt_avail:.1f} GB"))

    used_t = compute.get("used_threads")
    sp = compute.get("samples_parallel")
    mt = compute.get("map_threads_each")
    if used_t and compute.get("used_threads_from_schedule"):
        if sp and sp > 1 and mt:
            t_str = _t(lang, f"实际 {used_t} 线程（{sp} 路并行 × {mt} 线程比对）", f"{used_t} used ({sp}×{mt} map)")
        elif mt and mt != used_t:
            t_str = _t(lang, f"实际 {used_t} 线程（比对 {mt} 线程）", f"{used_t} used ({mt} map)")
        else:
            t_str = _t(lang, f"实际 {used_t} 线程", f"{used_t} threads")
        chips.append((_t(lang, "线程", "Threads"), t_str))
    elif used_t and compute.get("used_threads_manual"):
        chips.append((_t(lang, "线程", "Threads"), _t(lang, f"指定 {used_t} 线程", f"{used_t} requested")))
    else:
        chips.append((_t(lang, "线程", "Threads"), _t(lang, "本机自动调度", "Local auto")))

    if compute.get("sort_mem_spec"):
        chips.append((_t(lang, "排序内存", "Sort Mem"), str(compute["sort_mem_spec"])))

    env_parts = [p for p in (compute.get("exec_env"), compute.get("aligner")) if p]
    if env_parts:
        chips.append((_t(lang, "环境", "Runtime"), " · ".join(env_parts)))

    if not chips:
        return ""
    chips_html = "".join(
        f'<span class="compute-chip"><span class="compute-chip-k">{_esc(k)}</span>'
        f'<span class="compute-chip-v">{_esc(v)}</span></span>'
        for k, v in chips
    )
    return (
        f'<div class="compute-env-banner">'
        f'<span class="compute-env-label">💻 {_esc(_t(lang, "运行环境：", "Compute:"))}</span>'
        f'{chips_html}</div>'
    )


def _render_compute_details_box(compute: dict[str, Any], lang: str) -> str:
    """渲染折叠详情区中的运行电脑与计算资源键值卡片。"""
    if not compute:
        return ""
    items: list[tuple[str, str]] = []
    if compute.get("os"):
        items.append((_t(lang, "操作系统", "OS"), str(compute["os"])))
    if compute.get("cpu_model"):
        items.append((_t(lang, "CPU 型号", "CPU"), str(compute["cpu_model"])))
    if compute.get("cpu_cores"):
        items.append((_t(lang, "逻辑核心", "Logical Cores"), str(compute["cpu_cores"])))
    if compute.get("ram_total_gb"):
        items.append((_t(lang, "物理内存总量", "Total RAM"), f"{compute['ram_total_gb']:.1f} GB"))
    if compute.get("runtime_avail_ram_gb"):
        items.append((_t(lang, "运行期可用内存", "Runtime Avail RAM"), f"{compute['runtime_avail_ram_gb']:.1f} GB"))
    elif compute.get("is_wsl") and compute.get("wsl_ram_gb"):
        items.append((_t(lang, "WSL2 内存限额", "WSL2 RAM Cap"), f"{compute['wsl_ram_gb']:.1f} GB"))
    if compute.get("used_threads"):
        items.append((_t(lang, "实际/指定线程", "Threads Used"), str(compute["used_threads"])))
    if compute.get("samples_parallel"):
        items.append((_t(lang, "样本并行数", "Parallel Samples"), str(compute["samples_parallel"])))
    if compute.get("map_threads_each"):
        items.append((_t(lang, "每路比对线程", "Map Threads/Sample"), str(compute["map_threads_each"])))
    if compute.get("sort_mem_spec"):
        items.append((_t(lang, "排序内存", "Sort Memory"), str(compute["sort_mem_spec"])))
    if compute.get("call_parallel"):
        items.append((_t(lang, "变异检测并行路数", "Calling Parallelism"), str(compute["call_parallel"])))
    if compute.get("exec_env"):
        items.append((_t(lang, "上游执行环境", "Upstream Runtime"), str(compute["exec_env"])))
    if compute.get("aligner"):
        items.append((_t(lang, "比对器", "Aligner"), str(compute["aligner"])))
    tm = compute.get("upstream_timing") or {}
    if tm:
        t_parts = []
        if "index_sec" in tm:
            t_parts.append(_t(lang, f"索引 {tm['index_sec']}s", f"index {tm['index_sec']}s"))
        if "qc_align_sec" in tm:
            t_parts.append(_t(lang, f"质控比对 {tm['qc_align_sec']}s", f"align {tm['qc_align_sec']}s"))
        if "call_sec" in tm:
            t_parts.append(_t(lang, f"变异检测 {tm['call_sec']}s", f"call {tm['call_sec']}s"))
        if "total_sec" in tm:
            t_parts.append(_t(lang, f"总计 {tm['total_sec']}s", f"total {tm['total_sec']}s"))
        if t_parts:
            items.append((_t(lang, "上游耗时拆解", "Upstream Timing"), " · ".join(t_parts)))
    if compute.get("software_version"):
        items.append((_t(lang, "SeqFree 版本", "SeqFree Version"), f"v{compute['software_version']}"))
    if compute.get("python_version"):
        items.append((_t(lang, "Python 版本", "Python Version"), str(compute["python_version"])))
    if not items:
        return ""
    kv = "".join(
        f'<div class="param-pill"><span>{_esc(k)}</span><code>{_esc(v)}</code></div>'
        for k, v in items
    )
    return f'<div class="params-box"><h4>{_esc(_t(lang, "运行电脑与计算资源", "Compute Host & Resources"))}</h4><div class="param-grid">{kv}</div></div>'


def _render_unified_header(
    job_name: str,
    mode_badge: str,
    mode_pill_cls: str,
    created_at: str,
    runtime_str: str,
    out_dir: str,
    actions_html: str,
    lang: str,
    extra_dir_text: str = "",
    compute_banner_html: str = "",
) -> str:
    """渲染与结果中心一致的顶部标题栏、结果保存目录条与运行环境条。"""
    time_line = created_at
    if runtime_str:
        time_line = f"{created_at} · {_t(lang, '耗时 ', 'Runtime ')}{runtime_str}" if created_at else f"{_t(lang, '耗时 ', 'Runtime ')}{runtime_str}"
    disp_dir = _resolve_display_dir(out_dir)
    extra_span = f'<span class="output-dir-extra">{_esc(extra_dir_text)}</span>' if extra_dir_text else ""
    dir_bar = (
        f'<div class="output-dir-banner">'
        f'<span class="output-dir-label">📁 {_esc(_t(lang, "结果保存文件夹：", "Results folder:"))}</span>'
        f'<code class="output-dir-path" id="rep-output-dir-path">{_esc(disp_dir)}</code>'
        f'{extra_span}'
        f'<div class="output-dir-actions">'
        f'<button type="button" class="btn btn-secondary btn-xs" id="btn-copy-dir" data-copy-dir="{_esc(disp_dir)}">{_esc(_t(lang, "复制路径", "Copy Path"))}</button>'
        f'</div></div>'
    ) if disp_dir else ""
    return (
        f'<header class="results-header">'
        f'<div class="results-title-info">'
        f'<h1>{_esc(job_name)}</h1>'
        f'<div class="results-meta-tags">'
        f'<span class="brand-chip">SeqFree</span>'
        f'<span class="mode-pill {_esc(mode_pill_cls)}">{_esc(mode_badge)}</span>'
        f'{f"<span>{_esc(time_line)}</span>" if time_line else ""}'
        f'</div></div>'
        f'<div class="top-actions">{actions_html}</div>'
        f'</header>{dir_bar}{compute_banner_html}'
    )


def _build_transgene_summary_html(res: dict[str, Any], out_dir: str, lang: str) -> str:
    """生成 SeqFree 转基因与 T-DNA 残留检测独立离线 HTML 报告（与结果中心同源排版）。"""
    job = res.get("job") or {}
    tg = res.get("transgene") or {}
    if not tg and out_dir:
        tg_path = os.path.join(out_dir, "transgene", "transgene_summary.json")
        if os.path.isfile(tg_path):
            try:
                with open(tg_path, "r", encoding="utf-8") as fh:
                    tg = json.load(fh)
            except Exception:
                tg = {}
    job_name = str(job.get("name") or job.get("id") or "SeqFree Transgene Audit")
    created_at = str(job.get("finished_at") or job.get("created_at") or "").replace("T", " ")[:19]
    runtime_str = _format_runtime(job.get("duration_sec"))
    tdna_rows = tg.get("tdna_screening") or []
    ins_rows = tg.get("insertion_loci") or []
    elem_rows = tg.get("detected_elements") or []
    n_samples = int(tg.get("n_samples") or len(tdna_rows))
    n_tf = int(tg.get("n_transgene_free") or 0)
    n_fail = int(tg.get("n_transgene_present") or 0)
    n_elems = int(tg.get("n_detected_elements") or len(elem_rows))
    n_ins = int(tg.get("n_insertion_loci") or len(ins_rows))

    kpis = [
        (_t(lang, "待检株系", "Lines Screened"), f"{n_samples:,}",
         _t(lang, "WT 阴性对照已扣除内源同源", "WT homology masked") if tg.get("wt_subtracted") else _t(lang, "内置 46 元件库 + 自定义载体", "46-element panel + custom vector"),
         "", "#sec-tg-summary"),
        (_t(lang, "无转基因株系 (PASS)", "Transgene-Free (PASS)"), f"{n_tf:,}",
         _t(lang, "覆盖度 < 5% 且平均深度 < 0.5×", "Coverage < 5% & depth < 0.5x"), "teal", "#sec-tg-summary"),
        (_t(lang, "植物基因组插入位点", "Host Insertion Loci"), f"{n_ins:,}",
         _t(lang, "跨界/分裂读段聚类定位", "Discordant & split-read clusters"), "amber" if n_ins > 0 else "", "#sec-tg-insertions"),
        (_t(lang, "检出残留元件", "Detected Elements"), f"{n_elems:,}",
         _t(lang, f"检出残留株系 {n_fail} 株", f"{n_fail} residual-positive line(s)"), "red" if n_elems > 0 else "", "#sec-tg-elements"),
    ]
    kpi_html = '<section class="kpi-grid">' + "".join(
        f'<a class="kpi-card {cls}" href="{href}"><div class="kpi-label">{_esc(lbl)}</div>'
        f'<div class="kpi-val">{_esc(val)}</div><div class="kpi-sub">{_esc(sub)}</div></a>'
        for lbl, val, sub, cls, href in kpis
    ) + "</section>"

    verdict_title = _t(
        lang,
        f"转基因检测完成：共 {n_samples} 株，无转基因 (PASS) {n_tf} 株，检出残留 {n_fail} 株，定位插入位点 {n_ins} 处",
        f"Screened {n_samples} line(s) · {n_tf} transgene-free (PASS) · {n_fail} residual-positive · {n_ins} insertion locus/loci",
    )
    verdict_sub = _t(
        lang,
        "已自动筛查外源转基因片段与载体骨架，并结合宿主参考基因组与 GFF3 注释定位插入染色体坐标。",
        "Screened exogenous transgene/backbone fragments and mapped host insertion breakpoints against the reference genome.",
    )
    compute_info = _collect_compute_info(res, out_dir)
    compute_banner_html = _render_compute_banner(compute_info, lang)
    compute_details_html = _render_compute_details_box(compute_info, lang)
    header_html = _render_unified_header(
        job_name=job_name,
        mode_badge=_t(lang, "转基因与 T-DNA 检测", "Transgene & T-DNA Audit"),
        mode_pill_cls="teal",
        created_at=created_at,
        runtime_str=runtime_str,
        out_dir=out_dir,
        actions_html=(
            f'<button type="button" class="btn btn-primary" id="btn-export-tg-csv">{_esc(_t(lang, "⬇ 导出总表 (CSV)", "⬇ Export Summary (CSV)"))}</button>'
            f'<button type="button" class="btn btn-secondary" onclick="window.print()">{_esc(_t(lang, "🖨 打印 / 存为 PDF", "🖨 Print / Save PDF"))}</button>'
        ),
        lang=lang,
        compute_banner_html=compute_banner_html,
    )

    def _tdna_cls(v: str) -> str:
        return "badge pass" if v == "PASS" else ("badge warn" if v == "WARNING" else ("badge fail" if v == "FAIL" else "badge"))

    sum_rows_html = "".join(
        "<tr>"
        f"<td><strong>{_esc(r.get('sample'))}</strong></td>"
        f"<td><span class='{_tdna_cls(str(r.get('verdict') or 'N/A'))}'>{_esc(r.get('verdict'))}</span></td>"
        f"<td>{_esc(r.get('status_label'))}</td>"
        f"<td class='tabular'>{_esc(r.get('coverage_pct'))}%</td>"
        f"<td class='tabular'>{_esc(r.get('mean_depth'))}×</td>"
        f"<td class='tabular'>{_esc(r.get('copy_number_est'))}</td>"
        f"<td>{'<span class=\"badge warn\">YES</span>' if r.get('has_backbone_residual') else 'NO'}</td>"
        f"<td>{_esc(r.get('detected_elements_summary') or '-')}</td>"
        "</tr>"
        for r in tdna_rows
    ) or f'<tr><td colspan="8" class="muted">{_esc(_t(lang, "暂无检测结果。", "No screening rows."))}</td></tr>'

    ins_rows_html = "".join(
        "<tr>"
        f"<td><strong>{_esc(x.get('sample'))}</strong></td>"
        f"<td class='mono'>{_esc(x.get('chrom'))}:{_esc(x.get('pos'))}</td>"
        f"<td class='tabular'>{_esc(x.get('reads'))}</td>"
        f"<td><strong>{_esc(x.get('gene') or '-')}</strong></td>"
        f"<td>{_esc(x.get('locus_note') or 'Intergenic')}</td>"
        "</tr>"
        for x in ins_rows[:300]
    ) or f'<tr><td colspan="5" class="muted">{_esc(_t(lang, "未检测到支持跨界插入位点的分裂/配对读段。", "No discordant or split-read insertion breakpoints detected."))}</td></tr>'

    elem_rows_html = "".join(
        "<tr>"
        f"<td><strong>{_esc(el.get('sample'))}</strong></td>"
        f"<td><strong>{_esc(el.get('name_en') if lang == 'en' else el.get('name_zh'))}</strong><div class='muted small mono'>{_esc(el.get('element_id'))}</div></td>"
        f"<td>{_esc(el.get('region_type_en') if lang == 'en' else el.get('region_type_zh'))}</td>"
        f"<td><span class='badge {'fail' if el.get('status') == 'PRESENT' else 'warn'}'>{_esc(el.get('status'))}</span></td>"
        f"<td class='tabular'>{_esc(el.get('coverage_pct'))}%</td>"
        f"<td class='tabular mono'>{_esc(el.get('covered_start'))}-{_esc(el.get('covered_end'))} / {_esc(el.get('element_len'))} bp</td>"
        f"<td class='tabular'>{_esc(el.get('mean_depth'))}× ({_esc(el.get('mapped_reads'))} reads)</td>"
        f"<td class='small'>{_esc(el.get('annotation_en') if lang == 'en' else el.get('annotation_zh'))}</td>"
        "</tr>"
        for el in elem_rows[:400]
    ) or f'<tr><td colspan="8" class="muted">{_esc(_t(lang, "未检出外源转基因或载体骨架元件残留。", "No exogenous transgene or backbone elements detected."))}</td></tr>'

    plots_html = ""
    plots = _collect_plots(res, out_dir, False, lang=lang)
    if plots:
        tiles = []
        for idx, p in enumerate(plots):
            title = p.get("title") or p["filename"]
            tiles.append(
                f'<div class="edit-plot-tile" onclick="openLightbox({idx})">'
                f'<img src="{p["data_uri"]}" alt="{_esc(title)}" />'
                f'<span>{_esc(title)}</span></div>'
            )
        plots_html = (
            f'<section id="sec-tg-plots" class="card"><div class="card-head"><h2>{_esc(_t(lang, "4. 转基因覆盖度与元件残留分布图", "4. Transgene Coverage & Residual Plots"))}</h2></div>'
            f'<div class="edit-plots-grid">{"".join(tiles)}</div></section>'
        )

    csv_headers = ["Sample", "Verdict", "Status", "Coverage_Pct", "Mean_Depth", "Copy_Est", "Backbone_Residual", "Detected_Elements"]
    csv_rows = [
        [r.get("sample", ""), r.get("verdict", ""), r.get("status_label", ""), r.get("coverage_pct", ""), r.get("mean_depth", ""),
         r.get("copy_number_est", ""), "YES" if r.get("has_backbone_residual") else "NO", r.get("detected_elements_summary", "-")]
        for r in tdna_rows
    ]

    return f"""<!DOCTYPE html>
<!-- {CLONING_REPORT_MARKER} -->
<!-- {REPORT_LAYOUT_MARKER} -->
<html lang="{ 'en' if lang == 'en' else 'zh-CN' }">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>{_esc(job_name)} · SeqFree Transgene Report</title>
<style>{_shared_report_css()}
  .badge.pass {{ background:#DCFCE7; color:#166534; }}
  .badge.warn {{ background:#FEF3C7; color:#B45309; }}
  .badge.fail {{ background:#FEE2E2; color:#B91C1C; }}
  .edit-plots-grid {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(320px,1fr)); gap:14px; }}
  .edit-plot-tile {{ border:1px solid var(--border); border-radius:12px; padding:10px; background:#fafafa; cursor:zoom-in; }}
  .edit-plot-tile img {{ width:100%; height:auto; border-radius:8px; display:block; background:#fff; }}
  .edit-plot-tile span {{ display:block; margin-top:8px; font-size:12px; font-weight:600; color:var(--muted); text-align:center; }}
</style>
</head>
<body>
<div class="wrap">
  {header_html}
  {kpi_html}
  <section class="verdict-banner">
    <div class="verdict-icon" aria-hidden="true">🧬</div>
    <div class="verdict-body">
      <strong>{_esc(verdict_title)}</strong>
      <p>{_esc(verdict_sub)}</p>
    </div>
  </section>
  <section id="sec-tg-summary" class="card">
    <div class="card-head"><h2>{_esc(_t(lang, "1. 多株转基因与无转基因（T-DNA）判定总表", "1. Transgene & T-DNA Screening Summary"))}</h2></div>
    <div class="table-wrap"><table>
      <thead><tr><th>{_esc(_t(lang, "株系", "Sample"))}</th><th>{_esc(_t(lang, "判定", "Verdict"))}</th><th>{_esc(_t(lang, "状态说明", "Status"))}</th><th>{_esc(_t(lang, "覆盖度", "Coverage"))}</th><th>{_esc(_t(lang, "平均深度", "Depth"))}</th><th>{_esc(_t(lang, "拷贝数估算", "Copy Est"))}</th><th>{_esc(_t(lang, "骨架残留", "Backbone"))}</th><th>{_esc(_t(lang, "检出元件", "Detected Elements"))}</th></tr></thead>
      <tbody>{sum_rows_html}</tbody>
    </table></div>
  </section>
  <section id="sec-tg-insertions" class="card">
    <div class="card-head"><h2>{_esc(_t(lang, "2. 植物基因组插入位点与基因定位", "2. Plant Genome Insertion Loci & Host Gene Mapping"))}</h2></div>
    <div class="table-wrap"><table>
      <thead><tr><th>{_esc(_t(lang, "株系", "Sample"))}</th><th>{_esc(_t(lang, "染色体断点", "Breakpoint"))}</th><th>{_esc(_t(lang, "支持读段", "Reads"))}</th><th>{_esc(_t(lang, "所在/邻近基因", "Host Gene"))}</th><th>{_esc(_t(lang, "位置关系", "Context"))}</th></tr></thead>
      <tbody>{ins_rows_html}</tbody>
    </table></div>
  </section>
  <section id="sec-tg-elements" class="card">
    <div class="card-head"><h2>{_esc(_t(lang, "3. 残留转基因元件明细与生物学注释", "3. Detected Transgene Elements & Biological Annotations"))}</h2></div>
    <div class="table-wrap"><table>
      <thead><tr><th>{_esc(_t(lang, "株系", "Sample"))}</th><th>{_esc(_t(lang, "元件名称", "Element"))}</th><th>{_esc(_t(lang, "区域", "Region"))}</th><th>{_esc(_t(lang, "状态", "Status"))}</th><th>{_esc(_t(lang, "覆盖度", "Cov%"))}</th><th>{_esc(_t(lang, "覆盖区间", "Covered Span"))}</th><th>{_esc(_t(lang, "深度与读段", "Depth / Reads"))}</th><th>{_esc(_t(lang, "生物学注释", "Annotation"))}</th></tr></thead>
      <tbody>{elem_rows_html}</tbody>
    </table></div>
  </section>
  {plots_html}
  <section id="sec-tg-compute" class="card">
    <details class="qc-details">
      <summary>{_esc(_t(lang, "运行电脑、线程内存与可复现信息（点击展开）", "Compute Host, Threads, Memory & Reproducibility (click to expand)"))}</summary>
      <div class="qc-grid">{compute_details_html}</div>
    </details>
  </section>
  <div class="footer">{_esc(_t(lang, f"由 SeqFree v{STUDIO_VERSION} 自动生成 · 转基因与 T-DNA 检测模块", f"Generated by SeqFree v{STUDIO_VERSION} · Transgene & T-DNA Audit"))}</div>
</div>
<div class="lightbox" id="lightbox" onclick="if(event.target===this)this.classList.remove('open')">
  <button type="button" onclick="document.getElementById('lightbox').classList.remove('open')" style="position:fixed;top:16px;right:18px;background:#fff;border:0;border-radius:999px;width:36px;height:36px;font-size:18px;cursor:pointer;">✕</button>
  <img id="lb-img" alt="Plot preview" />
</div>
<script>
const TG_HEADERS = {json.dumps(csv_headers, ensure_ascii=False)};
const TG_ROWS = {json.dumps(csv_rows, ensure_ascii=False)};
const PLOT_SRCS = {json.dumps([p["data_uri"] for p in plots], ensure_ascii=False)};
function openLightbox(idx) {{
  const lb = document.getElementById('lightbox');
  const img = document.getElementById('lb-img');
  if (PLOT_SRCS[idx]) {{ img.src = PLOT_SRCS[idx]; lb.classList.add('open'); }}
}}
document.getElementById('btn-export-tg-csv')?.addEventListener('click', () => {{
  const esc = v => '"' + String(v ?? '').replace(/"/g, '""') + '"';
  const csv = '\\ufeff' + [TG_HEADERS.map(esc).join(','), ...TG_ROWS.map(r => r.map(esc).join(','))].join('\\r\\n');
  const a = document.createElement('a');
  a.href = URL.createObjectURL(new Blob([csv], {{ type: 'text/csv;charset=utf-8' }}));
  a.download = 'seqfree_transgene_summary.csv';
  a.click();
}});
document.getElementById('btn-copy-dir')?.addEventListener('click', async () => {{
  const btn = document.getElementById('btn-copy-dir');
  try {{ await navigator.clipboard.writeText(btn.dataset.copyDir || ''); btn.textContent = '✓'; }} catch {{}}
}});
</script>
</body>
</html>"""


def build_cloning_summary_report_html(
    res: dict[str, Any],
    out_dir: str,
    lang: str = "zh",
) -> str:
    """生成与 SeqFree「一站式克隆结论」视觉一致的独立离线 HTML 报告。"""
    lang = "en" if str(lang).lower() == "en" else "zh"
    job = res.get("job") or {}
    if str(job.get("mode") or "") == "transgene" or res.get("transgene"):
        return _build_transgene_summary_html(res, out_dir, lang)
    summary = res.get("summary") or {}
    qc = res.get("qc") or {}
    fs = res.get("filter_summary") or {}
    regions = res.get("candidate_regions") or []
    variants = res.get("candidate_variants") or []
    n_candidates = res.get("candidate_variants_total", len(variants))
    extra = []
    if job.get("mode") != "compare" and n_candidates > len(variants):
        extra.append(_t(lang, f"候选变异共 {n_candidates:,} 条。影响等级按全表统计，基因概览仅使用前 {len(variants):,} 条。完整记录见 candidate_variants.tsv。",
                        f"Impact counts cover all {n_candidates:,} variants. Gene preview uses the first {len(variants):,}. See candidate_variants.tsv for all records."))
    if job.get("mode") == "mutmap_plus":
        extra.append(_t(lang, "新版本 MutMap+ 使用双侧 |ΔSNP-index| 阈值并保留符号。旧任务须重新运行以获得双向候选区。", "New MutMap+ runs use two-sided |ΔSNP-index| thresholds and preserve signs. Re-run older jobs."))
    if job.get("warnings"):
        extra.append(_t(lang, "有分析步骤发出警告，请核对任务日志。", "Some steps returned warnings. Check the task log."))
    extra_html = "".join('<p class="muted small">' + _esc(note) + '</p>' for note in extra)
    mm = res.get("multi_method") or {}
    ph = res.get("phenotype") or {}
    mode = str(job.get("mode") or "mutmap")
    is_cmp = mode == "compare"
    cfg = job.get("config") or {}
    cmp_obj = res.get("compare") or {}
    g_align = cmp_obj.get("genome_alignment") or {}
    if is_cmp and not g_align and out_dir:
        ga_path = os.path.join(out_dir, "compare", "genome_alignment_stats.json")
        if os.path.isfile(ga_path):
            try:
                with open(ga_path, "r", encoding="utf-8") as fh:
                    g_align = json.load(fh)
            except Exception:
                g_align = {}
    is_two_genomes = is_cmp and (
        str(cfg.get("compare_input_mode") or "") == "two_genomes"
        or str(cmp_obj.get("input_mode") or "") == "two_genomes"
        or bool(g_align)
    )
    is_single_bulk = mode == "mutmap_single" or bool(cfg.get("single_bulk_vs_ref"))

    job_name = str(job.get("name") or job.get("id") or "SeqFree Analysis")
    created_at = str(job.get("finished_at") or job.get("created_at") or "").replace("T", " ")[:19]
    runtime_str = _format_runtime(job.get("duration_sec") or summary.get("runtime_sec"))
    mode_badge = (
        _t(lang, "双基因组序列对比", "Two-Genome Comparison")
        if is_two_genomes
        else (
            _t(lang, "材料 vs 野生型比较", "Sample vs. Wild Type")
            if is_cmp
            else (
                _t(lang, "MutMap+ 双混池", "MutMap+ (ΔSNP-index)")
                if mode == "mutmap_plus"
                else (
                    _t(lang, "无亲本单混池 (MutMap)", "WT-Free Single Bulk (MutMap)")
                    if is_single_bulk
                    else _t(lang, "标准 MutMap", "Standard MutMap")
                )
            )
        )
    )
    mode_pill_cls = "purple" if is_cmp else "teal"

    gene_rows = _build_candidate_gene_rows(res, out_dir, lang)
    plots = _collect_plots(res, out_dir, is_cmp, lang=lang)

    # 1. KPI cards
    ev_obj = (cmp_obj.get("editing_verification") or {}) if is_cmp else {}
    has_editing = bool(is_cmp and ev_obj.get("enabled") and (ev_obj.get("targets") or []))
    if is_cmp:
        ck = cmp_obj.get("kpi") or {}
        sv_sub = f" · SV {int(g_align.get('n_svs') or 0):,}" if (is_two_genomes and int(g_align.get("n_svs") or 0) > 0) else ""
        if has_editing:
            n_t = int(ev_obj.get("n_targets") or len(ev_obj.get("targets") or []))
            n_ed = int(ev_obj.get("n_edited") or 0)
            n_eh = int(ev_obj.get("n_edited_hom") or 0)
            n_ehet = int(ev_obj.get("n_edited_het") or 0)
            n_eun = int(ev_obj.get("n_unedited") or 0)
            first_kpi = (
                _t(lang, "基因编辑靶点成功", "Editing Targets Verified"),
                f"{n_ed} / {n_t}",
                _t(lang, f"纯合 {n_eh} · 杂合 {n_ehet} · 未编辑 {n_eun}", f"Hom {n_eh} · Het {n_ehet} · Unedited {n_eun}"),
                "teal",
                "#sec-editing-targets",
            )
        else:
            first_kpi = (
                _t(lang, "差异突变总位点" if is_two_genomes else "差异突变位点", "Differential Variants"),
                f"{int(ck.get('n_variants') or 0):,}",
                f"SNP {int(ck.get('n_snps') or 0):,} · INDEL {int(ck.get('n_indels') or 0):,}{sv_sub}",
                "",
                "#sec-genes",
            )
        kpis = [
            first_kpi,
            (_t(lang, "存在突变的基因", "Mutated Genes"), f"{int(ck.get('n_mutated_genes') or 0):,}",
             _t(lang, f"含 HIGH/MODERATE 编码基因 {int(ck.get('n_coding_genes') or 0):,} 个", f"{int(ck.get('n_coding_genes') or 0):,} coding genes"), "teal", "#sec-genes"),
            (_t(lang, "高影响破坏性突变 (HIGH)", "High-Impact Variants (HIGH)"), f"{int(ck.get('n_high_variants') or 0):,}",
             _t(lang, f"涉及 {int(ck.get('n_high_genes') or 0):,} 个基因", f"{int(ck.get('n_high_genes') or 0):,} genes"), "red", "#sec-genes"),
            (_t(lang, "中等影响错义突变 (MODERATE)", "Moderate Missense (MODERATE)"), f"{int(ck.get('n_moderate_variants') or 0):,}",
             _t(lang, f"纯合 {int(ck.get('n_hom') or 0):,} · 杂合 {int(ck.get('n_het') or 0):,}", f"Hom {int(ck.get('n_hom') or 0):,} · Het {int(ck.get('n_het') or 0):,}"), "", "#sec-qc"),
        ]
    else:
        kept = int(summary.get("n_variants_kept") or (fs.get("kept_variants") if isinstance(fs, dict) else 0) or 0)
        snps = int((fs.get("kept_snps") if isinstance(fs, dict) else 0) or 0)
        indels = int((fs.get("kept_indels") if isinstance(fs, dict) else 0) or 0)
        total_raw = int((fs.get("total_vcf_records") if isinstance(fs, dict) else 0) or 0)
        if isinstance(fs, list):
            for r in fs:
                if r.get("stage") == "kept_variants":
                    kept = kept or int(r.get("count") or 0)
                elif r.get("stage") == "kept_snps":
                    snps = int(r.get("count") or 0)
                elif r.get("stage") == "kept_indels":
                    indels = int(r.get("count") or 0)
                elif r.get("stage") == "total_vcf_records":
                    total_raw = int(r.get("count") or 0)
        p99_cnt = sum(1 for r in regions if "99" in str(r.get("SIGNIFICANCE") or r.get("significance") or ""))
        high_cnt = sum(1 for v in variants if str(v.get("IMPACT") or v.get("impact") or "").upper() == "HIGH")
        mod_cnt = sum(1 for v in variants if str(v.get("IMPACT") or v.get("impact") or "").upper() == "MODERATE")
        counts = res.get("candidate_counts") or {}
        high_cnt = counts.get("high", high_cnt)
        mod_cnt = counts.get("moderate", mod_cnt)
        n_win = int(summary.get("n_windows") or 0)
        kpis = [
            (_t(lang, "保留有效变异", "Retained variants"), f"{kept:,}", f"SNP {snps:,} · INDEL {indels:,}", "", "#sec-qc"),
            (_t(lang, "显著候选区间", "Candidate intervals"), f"{len(regions):,}",
             _t(lang, f"其中 {p99_cnt} 个达 p99 极显著", f"{p99_cnt} above the 99th percentile") if p99_cnt else _t(lang, "超过 p95 / p99 阈值区间", "Intervals exceeding p95 / p99"),
             "teal", "#sec-intervals"),
            (_t(lang, "高影响候选变异 (HIGH)", "High-Impact Variants (HIGH)"), f"{high_cnt:,}",
             _t(lang, f"MODERATE 中等影响 {mod_cnt} 个", f"{mod_cnt} MODERATE missense variants"), "red", "#sec-genes"),
            (_t(lang, "滑动窗口数", "Sliding Windows"), f"{n_win:,}",
             _t(lang, f"输入总记录 {total_raw:,} 条", f"{total_raw:,} raw VCF records"), "", "#sec-plot"),
        ]

    kpi_html = "\n".join(
        f'<a class="kpi-card" href="{_esc(href)}">'
        f'<div class="kpi-label">{_esc(lbl)}</div>'
        f'<div class="kpi-value {cls}">{_esc(val)}</div>'
        f'<div class="kpi-sub">{_esc(sub)}</div></a>'
        for lbl, val, sub, cls, href in kpis
    )

    # 2. Verdict banner
    two_genome_strip_html = ""
    editing_section_html = ""
    if is_cmp:
        ck = cmp_obj.get("kpi") or {}
        top_ph = ph.get("top_candidate") or {}
        if has_editing:
            n_t = int(ev_obj.get("n_targets") or len(ev_obj.get("targets") or []))
            n_ed = int(ev_obj.get("n_edited") or 0)
            n_eh = int(ev_obj.get("n_edited_hom") or 0)
            n_ehet = int(ev_obj.get("n_edited_het") or 0)
            n_eun = int(ev_obj.get("n_unedited") or 0)
            verdict_title = _t(
                lang,
                f"基因编辑靶点验证完成：共 {n_t} 个靶点，{n_ed} 个编辑成功（纯合/双等位 {n_eh} · 杂合/嵌合 {n_ehet}），{n_eun} 个未编辑",
                f"Gene-editing verification: {n_ed} / {n_t} targets edited (Hom {n_eh} · Het {n_ehet} · Unedited {n_eun})",
            )
            verdict_sub = _t(
                lang,
                f"全基因组共检出 {int(ck.get('n_variants') or 0):,} 个差异位点、{int(ck.get('n_mutated_genes') or 0):,} 个突变基因；各靶点编辑判定详见下方首屏明细表。",
                f"Genome-wide: {int(ck.get('n_variants') or 0):,} differential variants across {int(ck.get('n_mutated_genes') or 0):,} mutated genes; per-target status below.",
            )
            ed_rows_html = []
            for tg in ev_obj.get("targets") or []:
                st = str(tg.get("status") or "")
                badge_bg = (
                    "#CCFBF1;color:#0F766E" if st == "EDITED_HOM"
                    else "#FEF3C7;color:#B45309" if st == "EDITED_HET"
                    else "#E0E7FF;color:#3730A3" if st == "FLANKING_SNP_ONLY"
                    else "#FFEDD5;color:#9A3412" if st in ("NO_COVERAGE", "LOW_COVERAGE")
                    else "#FEE2E2;color:#B91C1C" if st in ("TARGET_NOT_FOUND", "NO_REF_FASTA")
                    else "#F1F5F9;color:#475569"
                )
                pos_txt = f"{tg.get('chrom')}:{tg.get('start')}-{tg.get('end')} ({tg.get('strand')})" if tg.get("chrom") and tg.get("chrom") != "-" else (tg.get("locus_input") or "-")
                pam_tag = f" <code>{_esc(tg.get('pam'))}</code>" if tg.get("pam") else ""
                note_sub = f"<div style='font-size:11px;color:#64748B;margin-top:2px;'>{_esc(tg.get('phasing_note'))}</div>" if tg.get("phasing_note") else ""
                ed_rows_html.append(
                    f"<tr>"
                    f"<td><strong>{_esc(tg.get('name'))}</strong></td>"
                    f"<td><code>{_esc(tg.get('sgrna') or '-')}</code>{pam_tag}</td>"
                    f"<td><span class='badge' style='background:{badge_bg};'>{_esc(tg.get('status_label') or st)}</span></td>"
                    f"<td><code>{_esc(pos_txt)}</code></td>"
                    f"<td>{int(tg.get('n_variants') or 0)}</td>"
                    f"<td>{_esc(tg.get('variants_summary') or '-')}{note_sub}</td>"
                    f"</tr>"
                )
            editing_section_html = (
                f'<section id="sec-editing-targets" class="card">'
                f'<div class="card-head"><div><h2>{_esc(_t(lang, "🧬 基因编辑靶点 / PAM 验证结果（优先展示）", "🧬 Gene-Editing Target / PAM Verification"))}</h2>'
                f'<div class="muted small">{_esc(_t(lang, f"纯合编辑 {n_eh} · 杂合/嵌合 {n_ehet} · 未编辑 {n_eun}", f"Hom Edited {n_eh} · Het/Chimeric {n_ehet} · Unedited {n_eun}"))}</div></div></div>'
                f'<div class="table-wrap"><table><thead><tr>'
                f'<th>{_esc(_t(lang, "靶点名称", "Target"))}</th>'
                f'<th>{_esc(_t(lang, "sgRNA / PAM", "sgRNA / PAM"))}</th>'
                f'<th>{_esc(_t(lang, "编辑状态", "Status"))}</th>'
                f'<th>{_esc(_t(lang, "基因组定位", "Genomic Locus"))}</th>'
                f'<th>{_esc(_t(lang, "窗口变异数", "Variants"))}</th>'
                f'<th>{_esc(_t(lang, "突变详情", "Variant Detail"))}</th>'
                f'</tr></thead><tbody>{"".join(ed_rows_html)}</tbody></table></div></section>'
            )
            if is_two_genomes and g_align:
                ref_name = str(cmp_obj.get("wt_sample_name") or cfg.get("genome_a_name") or "Genome A")
                qry_name = str(cmp_obj.get("target_sample_name") or cfg.get("genome_b_name") or "Genome B")
                two_genome_strip_html = (
                    f'<section class="two-genome-strip">'
                    f'<span class="tg-pill"><strong>{_esc(ref_name)}</strong> vs <strong>{_esc(qry_name)}</strong></span>'
                    f'<span class="tg-pill">{_esc(_t(lang, "引擎", "Engine"))}: <code>{_esc(g_align.get("engine") or "auto")}</code></span>'
                    f'<span class="tg-pill">{_esc(_t(lang, "预设", "Preset"))}: <code>{_esc(g_align.get("preset") or "asm5")}</code></span>'
                    f'<span class="tg-pill">{_esc(_t(lang, "参考覆盖率", "Coverage"))}: <strong>{g_align.get("coverage_pct", 0)}%</strong></span>'
                    f'<span class="tg-pill">{_esc(_t(lang, "序列一致性", "Identity"))}: <strong>{g_align.get("identity_pct", 0)}%</strong></span>'
                    f'<span class="tg-pill">{_esc(_t(lang, "共线性区块", "Blocks"))}: <strong>{int(g_align.get("n_blocks") or 0):,}</strong></span>'
                    f'<span class="tg-pill">{_esc(_t(lang, "大片段结构变异 SV", "Large SVs"))}: <strong>{int(g_align.get("n_svs") or 0):,}</strong></span>'
                    f'</section>'
                )
        elif is_two_genomes:
            ref_name = str(cmp_obj.get("wt_sample_name") or cfg.get("genome_a_name") or "Genome A")
            qry_name = str(cmp_obj.get("target_sample_name") or cfg.get("genome_b_name") or "Genome B")
            verdict_title = _t(
                lang,
                f"已完成双基因组共线性对比（{ref_name} vs {qry_name}）：共发现 {int(ck.get('n_mutated_genes') or 0):,} 个差异突变基因（含 {int(ck.get('n_coding_genes') or 0):,} 个 HIGH/MODERATE 编码基因）",
                f"Two-genome synteny diff ({ref_name} vs {qry_name}) · {int(ck.get('n_mutated_genes') or 0):,} mutated genes ({int(ck.get('n_coding_genes') or 0):,} HIGH/MODERATE)",
            )
            if g_align:
                two_genome_strip_html = (
                    f'<section class="two-genome-strip">'
                    f'<span class="tg-pill"><strong>{_esc(ref_name)}</strong> vs <strong>{_esc(qry_name)}</strong></span>'
                    f'<span class="tg-pill">{_esc(_t(lang, "引擎", "Engine"))}: <code>{_esc(g_align.get("engine") or "auto")}</code></span>'
                    f'<span class="tg-pill">{_esc(_t(lang, "预设", "Preset"))}: <code>{_esc(g_align.get("preset") or "asm5")}</code></span>'
                    f'<span class="tg-pill">{_esc(_t(lang, "参考覆盖率", "Coverage"))}: <strong>{g_align.get("coverage_pct", 0)}%</strong></span>'
                    f'<span class="tg-pill">{_esc(_t(lang, "序列一致性", "Identity"))}: <strong>{g_align.get("identity_pct", 0)}%</strong></span>'
                    f'<span class="tg-pill">{_esc(_t(lang, "共线性区块", "Blocks"))}: <strong>{int(g_align.get("n_blocks") or 0):,}</strong></span>'
                    f'<span class="tg-pill">{_esc(_t(lang, "大片段结构变异 SV", "Large SVs"))}: <strong>{int(g_align.get("n_svs") or 0):,}</strong></span>'
                    f'</section>'
                )
        else:
            verdict_title = _t(
                lang,
                f"已完成全基因组差异分析：共发现 {int(ck.get('n_mutated_genes') or 0):,} 个突变基因（其中 {int(ck.get('n_coding_genes') or 0):,} 个含编码区 HIGH/MODERATE 突变）",
                f"Genome-wide comparison · {int(ck.get('n_mutated_genes') or 0):,} genes with variants ({int(ck.get('n_coding_genes') or 0):,} with HIGH/MODERATE coding mutations)",
            )
        verdict_sub = verdict_sub if has_editing else (
            _t(
                lang,
                f"克隆基因与跨物种同源表型库命中 {ph.get('kpi', {}).get('n_cloned_genes', 0)} 个已克隆功能基因；最高优先靶点为 {top_ph.get('symbol')}。",
                f"Matched {ph.get('kpi', {}).get('n_cloned_genes', 0)} characterized genes; top candidate · {top_ph.get('symbol')}.",
            )
            if top_ph.get("symbol")
            else _t(lang, f"共检出 {int(ck.get('n_variants') or 0):,} 个差异位点，详见下方优先候选突变基因清单。", f"{int(ck.get('n_variants') or 0):,} differential variants called; prioritized genes listed below.")
        )
    elif regions:
        r0 = regions[0]
        chr0 = r0.get("CHROM") or r0.get("chrom") or ""
        st0 = float(r0.get("START") or r0.get("start") or 0) / 1e6
        ed0 = float(r0.get("END") or r0.get("end") or 0) / 1e6
        pk0 = r0.get("PEAK_SNPINDEX") or r0.get("PEAK_DELTA_SNPINDEX") or r0.get("PEAK_VALUE") or "—"
        sig0 = r0.get("SIGNIFICANCE") or r0.get("significance") or "p95"
        coding_genes = [g for g in gene_rows if g["max_impact"] in ("HIGH", "MODERATE")]
        top_names = (", " if lang == "en" else "、").join(g["gene_label"] for g in (coding_genes or gene_rows)[:4])
        verdict_title = _t(
            lang,
            f"已锁定 {len(regions)} 个显著定位区间（首选 {chr0}: {st0:.2f}–{ed0:.2f} Mb，峰值 {pk0}，{sig0}）",
            f"Identified {len(regions)} significant mapping {'interval' if len(regions) == 1 else 'intervals'} (leading interval · {chr0}: {st0:.2f}–{ed0:.2f} Mb, peak {pk0}, {sig0})",
        )
        verdict_sub = (
            _t(
                lang,
                f"定位区间内共梳理出 {len(gene_rows)} 个候选基因（含 {len(coding_genes)} 个 HIGH/MODERATE 编码突变基因{('：' + top_names) if top_names else ''}）。",
                f"Prioritized {len(gene_rows)} candidate genes inside mapped intervals ({len(coding_genes)} with HIGH/MODERATE coding mutations{(': ' + top_names) if top_names else ''}).",
            )
            if gene_rows
            else _t(lang, f"共检出 {n_candidates} 个区间候选位点（未附带 GFF3 注释或均为基因间区）。", f"{n_candidates} interval candidate sites called (no GFF3 annotation or intergenic only).")
        )
    else:
        verdict_title = _t(lang, "全基因组 SNP-index 图谱与统计表已生成（未检出超过 p95 的尖锐峰区）", "Genome-wide SNP-index plot & statistics generated (no sharp peak above p95)")
        verdict_sub = _t(lang, "请结合下方全基因组分布图与质控详情检查峰值趋势。", "Inspect genome-wide peak trends and QC details below.")

    sba = qc.get("single_bulk_audit") or {}
    bg_warn_html = ""
    if sba.get("high_background_warning"):
        wtxt = sba.get("warning_en") if lang == "en" else sba.get("warning_zh")
        bg_warn_html = f'<div class="warn-banner"><strong>{_esc(_t(lang, "无亲本单混池背景失配预警", "WT-Free Single-Bulk Background Warning"))}</strong><div>{_esc(wtxt or "")}</div></div>'

    # 3. Plot section
    has_interactive_viewer = (not is_cmp) and (
        bool(out_dir and os.path.isfile(os.path.join(out_dir, "interactive_viewer.html")))
        or bool(
            out_dir
            and os.path.isfile(os.path.join(out_dir, "report.html"))
            and not is_cloning_summary_html(os.path.join(out_dir, "report.html"))
        )
        or bool(res.get("report_url"))
    )
    raw_rep_url = str(res.get("report_url") or "")
    if raw_rep_url.endswith("/interactive_viewer.html"):
        server_viewer_url = raw_rep_url
    elif job.get("id"):
        server_viewer_url = f"/runs/{quote(str(job['id']), safe='-._~')}/out/interactive_viewer.html"
    else:
        server_viewer_url = ""

    home_viewer_html = _inline_viewer_markup(out_dir, server_viewer_url, lang) if has_interactive_viewer and out_dir else ""
    default_interactive = bool(home_viewer_html)
    plot_labels = {
        "snp_index_manhattan.png": _t(lang, "全基因组静态图", "Genome-wide plot"),
        "snp_index.png": _t(lang, "SNP-index 静态图", "SNP-index plot"),
        "multi_method_comparison.png": _t(lang, "多算法对比", "Multi-method comparison"),
        "genotype_phenotype_overview.png": _t(lang, "基因型–表型", "Genotype–phenotype"),
        "compare_chrom_distribution.png": _t(lang, "全染色体差异分布图", "Chromosome Distribution"),
        "compare_spectrum_and_impact.png": _t(lang, "碱基替换谱与影响分布", "Substitution & Impact"),
    }
    plot_buttons = []
    if default_interactive and plots:
        plot_buttons.append(f'<button type="button" class="pill-btn active" id="btn-plot-interactive" aria-pressed="true">{_esc(_t(lang, "交互定位图谱", "Interactive explorer"))}</button>')
    if default_interactive or len(plots) > 1:
        for i, p in enumerate(plots):
            active = not default_interactive and i == 0
            label = plot_labels.get(p["filename"], p["title"] or p["filename"])
            plot_buttons.append(f'<button type="button" class="pill-btn{" active" if active else ""}" data-plot-idx="{i}" aria-pressed="{str(active).lower()}" title="{_esc(p["filename"])}">{_esc(label)}</button>')
    plot_head_right_html = '<div class="plot-tabs" aria-label="' + _esc(_t(lang, "图谱显示方式", "Plot display")) + '">' + "".join(plot_buttons) + '</div>' if plot_buttons else ""
    hero_plot_html = (
        f'<img id="hero-img" src="{plots[0]["data_uri"]}" alt="{_esc(plots[0]["filename"])}" title="{_esc(_t(lang, "点击放大查看原图", "Click to zoom"))}" />'
        if plots
        else f'<div class="empty-note">{_esc(_t(lang, "未生成静态图预览。", "No static plot generated."))}</div>'
    )
    hero_sub = plots[0]["filename"] if plots else ""
    plot_view_class = " showing-interactive" if default_interactive else ""

    # 4. Intervals section (BSA only)
    intervals_html = ""
    if not is_cmp:
        cons_list = mm.get("consensus_regions") or []
        cards = []
        for idx, r in enumerate(regions[:12]):
            chr_n = str(r.get("CHROM") or r.get("chrom") or "")
            st = int(float(r.get("START") or r.get("start") or 0))
            ed = int(float(r.get("END") or r.get("end") or 0))
            span_kb = max(1, round((ed - st + 1) / 1000))
            span_txt = f"{span_kb / 1000:.2f} Mb" if span_kb >= 1000 else f"{span_kb} kb"
            sig = str(r.get("SIGNIFICANCE") or r.get("significance") or "p95")
            is99 = "99" in sig
            peak = r.get("PEAK_SNPINDEX") or r.get("PEAK_DELTA_SNPINDEX") or r.get("PEAK_VALUE") or "—"
            n_var = r.get("N_P95_SNPS") or r.get("N_P99_SNPS") or r.get("N_VARIANTS") or r.get("N_SNPS") or "—"
            hit3 = any(
                int(c.get("N_METHODS") or c.get("n_methods") or 3) >= 3
                and str(c.get("CHROM") or c.get("chrom") or "") == chr_n
                and any(not (seg["end"] < st or seg["start"] > ed) for seg in (c.get("CORE_SEGMENTS") or [{"start": int(float(c.get("START") or 0)), "end": int(float(c.get("END") or 0))}]))
                for c in cons_list
            )
            cons_badge = f'<span class="badge ok">{_esc(_t(lang, "✓ 与3/3核心窗口重叠", "✓ Overlaps 3/3 core"))}</span>' if hit3 else ""
            cards.append(
                f'<button type="button" class="region-card{" p99" if is99 else ""}" data-chr="{_esc(chr_n)}" data-st="{st}" data-ed="{ed}">'
                f'<div class="region-head"><span class="region-coord">{_esc(chr_n)}: {st / 1e6:.2f}–{ed / 1e6:.2f} Mb</span>'
                f'<span class="badge {"high" if is99 else "moderate"}">{_esc(sig)}</span></div>'
                f'<div class="region-metrics">'
                f'<span>{_esc(_t(lang, "宽度", "Span"))} <strong>{_esc(span_txt)}</strong></span>'
                f'<span>{_esc(_t(lang, "峰值", "Peak"))} <strong>{_esc(peak)}</strong></span>'
                f'<span>{_esc(_t(lang, "显著位点", "Sig. Sites"))} <strong>{_esc(n_var)}</strong></span>'
                f'{cons_badge}</div></button>'
            )
        cards_body = "\n".join(cards) if cards else f'<div class="empty-note">{_esc(_t(lang, "未检出超过 p95 阈值的显著区间。", "No significant intervals exceeded p95."))}</div>'
        intervals_html = (
            f'<section id="sec-intervals" class="card">'
            f'<div class="card-head"><div><h2>{_esc(_t(lang, "2. 预测定位区间（显著峰区）", "2. Predicted Mapping Intervals (Significant Peaks)"))}</h2>'
            f'<div class="muted">{_esc(_t(lang, "点击区间卡片可筛选下方候选基因表（再次点击取消）", "Click any interval card to filter candidate genes below"))}</div></div>'
            f'<span class="muted">{_esc(_t(lang, "含 G\'-value & ED⁴ 三算法共识标记", "Includes G\'-value & ED⁴ consensus badges"))}</span></div>'
            f'<div class="region-grid">{cards_body}</div></section>'
        )

    # 5. Candidate genes table
    table_rows_html = []
    export_rows_data: list[dict[str, Any]] = []
    for idx, g in enumerate(gene_rows, start=1):
        imp = g["max_impact"]
        imp_cls = "high" if imp == "HIGH" else ("moderate" if imp == "MODERATE" else ("low" if imp == "LOW" else "muted-badge"))
        hit = g.get("pheno_hit")
        pinfo = g.get("protein_info") or {}
        aa_chg = pinfo.get("aa_change") or {}
        prot_len = int(pinfo.get("protein_len") or 0)
        prot_desc = str(pinfo.get("desc") or "")
        domains = pinfo.get("domains") or []
        dom_hits = pinfo.get("domain_hits") or []
        has_dom_hit = bool(pinfo.get("has_domain_hit"))
        dom_svg = str(pinfo.get("domain_svg") or "")
        ext_links = pinfo.get("external_links") or []

        badge_parts: list[str] = []
        if hit:
            tier = str(hit.get("best_tier") or hit.get("correlation_tier") or "B").upper()
            tier_cls = "tier-s" if tier == "S" else ("tier-a" if tier == "A" else "tier-b")
            badge_parts.append(
                f'<span class="badge {tier_cls}">Tier {_esc(tier)}</span> '
                f'<span class="badge sp">{_esc(g["species_label"])}</span> '
                f'<span class="badge cat">{_esc(g["cat_label"])}</span>'
            )
        if has_dom_hit:
            d0 = dom_hits[0]
            did = d0.get("pfam") or d0.get("ipr") or ""
            d_tag = f"{d0.get('name', '')} ({did})" if did else str(d0.get("name", ""))
            badge_parts.append(
                f'<span class="badge domain-hit">⚡ {_esc(_t(lang, "命中结构域", "Domain Hit"))}: {_esc(d_tag)}</span>'
            )
        badges_html = f'<div class="kb-badges">{" ".join(badge_parts)}</div>' if badge_parts else ""

        prot_desc_html = (
            f'<div class="prot-desc"><strong>{_esc(_t(lang, "蛋白功能", "Protein"))}：</strong>{_esc(prot_desc)}</div>'
            if prot_desc else ""
        )
        dom_tags = []
        for d in domains[:4]:
            did = d.get("pfam") or d.get("ipr") or ""
            d_cls = "dom-chip is-hit" if d.get("hit") else "dom-chip"
            lbl = f"{d.get('name', '')} ({did}: {d['start']}–{d['end']})" if did else f"{d.get('name', '')} ({d['start']}–{d['end']})"
            dom_tags.append(f'<span class="{d_cls}" title="{_esc(d.get("ipr") or "")}">{_esc(lbl)}</span>')
        if len(domains) > 4:
            dom_tags.append(f'<span class="dom-chip more">+{len(domains) - 4}</span>')
        dom_block_html = ""
        if dom_svg or dom_tags:
            dom_block_html = (
                f'<div class="prot-dom-box">'
                f'{f"<div class=\"prot-svg-wrap\">{dom_svg}</div>" if dom_svg else ""}'
                f'{f"<div class=\"dom-chips\">{"".join(dom_tags)}</div>" if dom_tags else ""}'
                f'</div>'
            )

        pheno_fallback = _t(
            lang,
            "未命中内置克隆库（可在表型页查看或导入自定义库）",
            "Not in built-in cloned-gene KB (import custom CSV in Phenotype tab)",
        )
        ph_text_clean = g["pheno_text"] if (hit and g["pheno_text"]) else ("" if (prot_desc or domains) else pheno_fallback)
        ph_desc_html = f'<div class="kb-desc">{_esc(ph_text_clean)}</div>' if ph_text_clean else ""

        links_html = ""
        if ext_links:
            links_html = '<div class="ext-links">' + "".join(
                f'<a class="ext-chip" href="{_esc(lk["url"])}" target="_blank" rel="noopener noreferrer">{_esc(lk["label"])} ↗</a>'
                for lk in ext_links
            ) + "</div>"

        kb_html = f"{badges_html}{prot_desc_html}{dom_block_html}{ph_desc_html}{links_html}" or f'<div class="muted">{_esc(pheno_fallback)}</div>'

        gr_lbl = aa_chg.get("label_en") if lang == "en" else aa_chg.get("label_zh")
        pos_aa = aa_chg.get("pos_aa")
        aa_meta_parts = []
        if pos_aa and prot_len:
            aa_meta_parts.append(f"{pos_aa} / {prot_len} aa")
        elif prot_len:
            aa_meta_parts.append(f"{prot_len} aa")
        if gr_lbl:
            aa_meta_parts.append(gr_lbl)
        aa_meta_html = f'<div class="muted small" style="margin-top:3px;">{_esc(" · ".join(aa_meta_parts))}</div>' if aa_meta_parts else ""

        loc_str = f"{g['chrom']}:{g['top_pos']:,}" if g["top_pos"] else g["chrom"]
        dom_search = " ".join(f"{d.get('name', '')} {d.get('pfam', '')} {d.get('ipr', '')}" for d in domains)
        search_blob = " ".join([
            g["gene_label"], str(g.get("gene_symbol") or ""), loc_str, imp, g["top_effect"], g["hgvs"],
            g["cat_label"], g["pheno_text"], str(g.get("search_extra") or ""), prot_desc, dom_search,
            str(pinfo.get("uniprot_id") or ""), str(pinfo.get("ortholog_id") or ""),
        ]).lower()
        traits_attr = " ".join(g.get("trait_groups") or ([g["trait_group"]] if g.get("trait_group") else []))
        table_rows_html.append(
            f'<tr data-trait="{_esc(g["trait_group"])}" data-traits="{_esc(traits_attr)}" data-domain-hit="{"1" if has_dom_hit else "0"}" data-chr="{_esc(g["chrom"])}" data-pos="{g["top_pos"]}" data-search="{_esc(search_blob)}">'
            f'<td class="rank-cell">#{idx}</td>'
            f'<td><div class="gene-main">{_esc(g["gene_label"])}</div><div class="muted small">{_esc(loc_str)}</div></td>'
            f'<td><span class="badge {imp_cls}">{_esc(imp)}</span><div class="muted small" style="margin-top:3px;">{_esc(g["top_effect"])}</div></td>'
            f'<td><code class="hgvs">{_esc(g["hgvs"])}</code>{aa_meta_html}</td>'
            f'<td class="small">{_esc(g["signal_text"])}</td>'
            f'<td class="kb-cell">{kb_html}</td></tr>'
        )
        dom_export = "; ".join(f"{d.get('name', '')}({d.get('pfam') or d.get('ipr')}:{d['start']}-{d['end']})" for d in domains)
        export_rows_data.append({
            "rank": idx,
            "gene": g["gene_label"],
            "locus": loc_str,
            "impact": imp,
            "effect": g["top_effect"],
            "hgvs": g["hgvs"],
            "protein_length_aa": prot_len or "",
            "grantham": aa_chg.get("grantham_score") if aa_chg.get("grantham_score") is not None else "",
            "signal": g["signal_text"],
            "protein_function": prot_desc,
            "domains": dom_export,
            "domain_hit": "YES" if has_dom_hit else "NO",
            "uniprot_id": pinfo.get("uniprot_id") or "",
            "phenotype": g["pheno_text"],
        })

    genes_body = (
        "\n".join(table_rows_html)
        if table_rows_html
        else f'<tr><td colspan="6" class="empty-note">{_esc(_t(lang, "暂无编码区候选基因记录。", "No candidate gene rows available."))}</td></tr>'
    )

    # 6. QC & Filter Funnel collapsible section
    funnel_items = fs if isinstance(fs, list) else []
    total_rec = max([int(r.get("count") or 0) for r in funnel_items if r.get("stage") == "total_vcf_records"] or [1])
    funnel_html = ""
    if funnel_items:
        bars = []
        for r in funnel_items:
            cnt = int(r.get("count") or 0)
            if cnt <= 0 and r.get("stage") not in ("kept_variants", "total_vcf_records"):
                continue
            pct = float(r.get("percent") or 0)
            zh_l, en_l = _FUNNEL_LABELS.get(str(r.get("stage")), (str(r.get("stage")), str(r.get("stage"))))
            w = min(100.0, max(0.8, (cnt / max(1, total_rec)) * 100.0))
            cls = "kept" if "kept" in str(r.get("stage")) else ("total" if r.get("stage") == "total_vcf_records" else "discard")
            bars.append(
                f'<div class="funnel-row"><div class="funnel-lbl">{_esc(_t(lang, zh_l, en_l))}</div>'
                f'<div class="funnel-track"><div class="funnel-fill {cls}" style="width:{w:.1f}%"></div></div>'
                f'<div class="funnel-num">{cnt:,} ({pct:.1f}%)</div></div>'
            )
        funnel_html = f'<div class="funnel-box"><h4>{_esc(_t(lang, "变异过滤漏斗统计", "Variant Filter Funnel"))}</h4>' + "\n".join(bars) + "</div>"

    res_p = summary.get("parameters_resolved") or ((res.get("compare") or {}).get("filters") if is_cmp else {}) or {}
    params_html = ""
    if res_p:
        kv = "".join(
            f'<div class="param-pill"><span>{_esc(k)}</span><code>{_esc(v)}</code></div>'
            for k, v in list(res_p.items())[:12]
        )
        params_html = f'<div class="params-box"><h4>{_esc(_t(lang, "运行参数快照", "Resolved Parameters"))}</h4><div class="param-grid">{kv}</div></div>'

    repro_cmd = str(summary.get("reproducible_command") or "")
    cmd_html = f'<div class="cmd-box"><h4>{_esc(_t(lang, "可复现命令", "Reproducible Command"))}</h4><pre>{_esc(repro_cmd)}</pre></div>' if repro_cmd else ""

    safe_plots_json = json.dumps(plots, ensure_ascii=False).replace("</", "<\\/")
    safe_csv_json = json.dumps(export_rows_data, ensure_ascii=False).replace("</", "<\\/")

    sec_genes_title = _t(
        lang,
        "2. 优先受累突变基因列表" if is_cmp else "3. 定位区间核心候选突变基因列表",
        "2. Prioritized Mutated Genes" if is_cmp else "3. Candidate genes in mapped intervals",
    )
    sec_plot_title = _t(
        lang,
        "1. 双基因组全染色体差异分布与替换谱总览图" if is_two_genomes else ("1. 全染色体差异突变与碱基替换谱总览图" if is_cmp else ("1. 全基因组 ΔSNP-index 定位图（MutMap+）" if mode == "mutmap_plus" else "1. 全基因组 SNP-index 定位图（MutMap）")),
        "1. Two-Genome Whole-Chromosome Diff & Substitution Profile" if is_two_genomes else ("1. Genome-wide variant and substitution profiles" if is_cmp else ("1. Genome-wide ΔSNP-index (MutMap+)" if mode == "mutmap_plus" else "1. Genome-wide SNP-index (MutMap)")),
    )

    trait_chips = [
        ("ALL", _t(lang, "全部基因", "All")),
        ("domain_hit", _t(lang, "⚡ 命中结构域", "⚡ Domain Hit")),
        ("plant_arch", _t(lang, "株型/矮化", "Plant Arch / Dwarf")),
        ("yield_grain", _t(lang, "产量/粒型", "Yield / Grain")),
        ("leaf_pigment", _t(lang, "叶色/叶绿体", "Leaf / Chlorophyll")),
        ("fertility_repro", _t(lang, "育性/抽穗", "Fertility / Heading")),
        ("biotic_stress", _t(lang, "抗病/抗逆", "Stress / Disease")),
    ]
    trait_chips_html = "".join(
        f'<button type="button" class="pill-btn{" active" if k == "ALL" else ""}" data-trait-filter="{_esc(k)}">{_esc(lbl)}</button>'
        for k, lbl in trait_chips
    )
    actions_html = (
        (f'<a id="btn-open-interactive-viewer" class="btn btn-tinted" href="interactive_viewer.html" data-flat-viewer="02_交互式缩放图谱.html" data-server-viewer-url="{_esc(server_viewer_url)}" target="_blank" rel="noopener" title="{_esc(_t(lang, "打开可缩放交互图谱 (interactive_viewer.html)", "Open zoomable interactive viewer (interactive_viewer.html)"))}">{_esc(_t(lang, "🔍 交互缩放图谱 ↗", "🔍 Interactive Zoom Viewer ↗"))}</a>' if has_interactive_viewer else '')
        + f'<button type="button" class="btn btn-primary" id="btn-export-csv">⬇ {_esc(_t(lang, "导出候选基因 (CSV)", "Export Candidate Genes (CSV)"))}</button>'
        + f'<button type="button" class="btn btn-secondary" onclick="window.print()">🖨 {_esc(_t(lang, "打印 / 另存为 PDF", "Print / Save PDF"))}</button>'
    )
    compute_info = _collect_compute_info(res, out_dir)
    compute_banner_html = _render_compute_banner(compute_info, lang)
    compute_details_html = _render_compute_details_box(compute_info, lang)
    header_html = _render_unified_header(
        job_name=job_name,
        mode_badge=mode_badge,
        mode_pill_cls=mode_pill_cls,
        created_at=created_at,
        runtime_str=runtime_str,
        out_dir=out_dir,
        actions_html=actions_html,
        lang=lang,
        compute_banner_html=compute_banner_html,
    )
    shared_css = _shared_report_css()

    report_doc_title = f"{_esc(job_name)} · {'SeqFree Comparison Report' if is_cmp else 'SeqFree Cloning Summary'}"
    plot_section_html = (
        ""
        if (is_cmp and not plots and not home_viewer_html)
        else (
            f'<section id="sec-plot" class="card{plot_view_class}">'
            f'<div class="card-head"><div><h2>{_esc(sec_plot_title)}</h2></div>{plot_head_right_html}</div>'
            f'{home_viewer_html}'
            f'<div class="static-plot-panel"><div id="hero-sub" class="muted small">{_esc(hero_sub)}</div><div class="plot-stage">{hero_plot_html}</div></div>'
            f'</section>'
        )
    )

    return f"""<!DOCTYPE html>
{CLONING_REPORT_MARKER}
{REPORT_LAYOUT_MARKER}
<html lang="{"en" if lang == "en" else "zh-CN"}">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>{report_doc_title}</title>
<style>
{shared_css}
</style>
</head>
<body>
<div class="page">
  {header_html}
  {extra_html}

  <section class="kpi-grid">{kpi_html}</section>

  <section class="verdict-banner">
    <div class="verdict-icon">🎯</div>
    <div>
      <div class="verdict-title">{_esc(verdict_title)}</div>
      <div class="verdict-sub">{_esc(verdict_sub)}</div>
    </div>
  </section>
  {two_genome_strip_html}
  {bg_warn_html}
  {editing_section_html}

  {plot_section_html}

  {intervals_html}

  <section id="sec-genes" class="card">
    <div class="card-head">
      <div>
        <h2>{_esc(sec_genes_title)}</h2>
        <div class="muted small">{_esc(_t(lang, "按变异影响程度 (HIGH → MODERATE) 与克隆基因/多作物离线蛋白注释证据综合排序", "Ranked by predicted functional severity (HIGH → MODERATE) and multi-crop cloned-gene & protein-domain evidence"))}</div>
      </div>
      <span id="genes-shown-count" class="muted small"></span>
    </div>
    <div class="filter-bar">
      <div class="trait-pills">{trait_chips_html}</div>
      <input id="gene-search" class="search-input" type="search" placeholder="{_esc(_t(lang, "按性状、基因名或位点关键词筛选…", "Filter by trait or gene keyword…"))}" />
    </div>
    <div class="table-wrap">
      <table id="genes-table">
        <thead>
          <tr>
            <th>{_esc(_t(lang, "排名", "Rank"))}</th>
            <th>{_esc(_t(lang, "候选基因与位置", "Candidate Gene & Locus"))}</th>
            <th>{_esc(_t(lang, "影响与效应", "Impact & Consequence"))}</th>
            <th>{_esc(_t(lang, "编码改变", "HGVS / Coding Change"))}</th>
            <th>{_esc(_t(lang, "变异统计", "Variant Stats") if is_cmp else _t(lang, "遗传信号", "Genetic Signal"))}</th>
            <th>{_esc(_t(lang, "蛋白功能 · 结构域 · 已克隆表型", "Protein Function · Domains · Cloned Phenotype"))}</th>
          </tr>
        </thead>
        <tbody>{genes_body}</tbody>
      </table>
    </div>
  </section>

  <section id="sec-qc" class="card">
    <details class="qc-details">
      <summary>{_esc(_t(lang, "质控过滤漏斗、运行参数与可复现信息（点击展开）", "QC Filter Funnel, Resolved Parameters & Reproducibility (click to expand)"))}</summary>
      <div class="qc-grid">
        {funnel_html}
        {params_html}
        {compute_details_html}
      </div>
      {cmd_html}
    </details>
  </section>

  <footer class="footer">
    SeqFree · {_esc(_t(lang, "开发单位：四川农业大学水稻研究所 · 联系人：孙昌辉 (sunhui0307@163.com)", "Developed by Rice Research Institute, Sichuan Agricultural University · Contact: Changhui Sun (sunhui0307@163.com)"))}
  </footer>
</div>

<div id="lightbox" class="lightbox" onclick="this.classList.remove('open')">
  <img id="lightbox-img" src="" alt="" />
</div>

<script>
(function() {{
  var PLOTS = {safe_plots_json};
  var CSV_ROWS = {safe_csv_json};
  var activeTrait = "ALL";
  var activeRegion = null;

  var onApi = window.location.protocol !== "file:" && window.location.pathname.indexOf("/api/jobs/") !== -1;
  var decodedPath = "";
  try {{ decodedPath = decodeURIComponent(window.location.pathname || ""); }} catch (_) {{ decodedPath = window.location.pathname || ""; }}
  var isFlatReport = !onApi && (/(?:^|[\\\\/])01_[^\\\\/]*_Report\\.html$/i.test(decodedPath) || decodedPath.indexOf("00_核心结果直达") !== -1);
  document.querySelectorAll("a[data-server-viewer-url]").forEach(function(a) {{
    if (onApi) {{
      var su = a.getAttribute("data-server-viewer-url");
      if (su) a.setAttribute("href", su);
    }} else if (isFlatReport) {{
      var fv = a.getAttribute("data-flat-viewer");
      if (fv) {{
        a.setAttribute("href", encodeURI(fv));
        if (a.title) a.title = a.title.replace("interactive_viewer.html", fv);
      }}
    }}
  }});

  var homeViewer = document.getElementById("home-chromosome-viewer");
  if (homeViewer) {{
    window.addEventListener("message", function(ev) {{
      if (ev.source !== homeViewer.contentWindow || !ev.data || ev.data.type !== "phenobsa-plot-scope") return;
      if (ev.data.scope === "genome" || ev.data.scope === "detail") {{
        homeViewer.classList.toggle("is-genome-overview", ev.data.scope === "genome");
      }}
    }});
  }}
  if (homeViewer && homeViewer.dataset.relativeViewer) {{
    var relViewer = (isFlatReport && homeViewer.dataset.flatViewer)
      ? encodeURI(homeViewer.dataset.flatViewer)
      : homeViewer.dataset.relativeViewer;
    homeViewer.src = (onApi && homeViewer.dataset.serverViewerUrl) || relViewer;
    if (isFlatReport && homeViewer.dataset.flatViewer) {{
      var vNote = document.getElementById("home-viewer-note");
      if (vNote && vNote.textContent) {{
        vNote.textContent = vNote.textContent.replace("interactive_viewer.html", homeViewer.dataset.flatViewer);
      }}
    }}
  }}
  // Single-file offline reports also retain the full-screen viewer action.
  if (homeViewer && homeViewer.hasAttribute("srcdoc") && window.location.protocol === "file:") {{
    document.querySelectorAll("a[data-server-viewer-url]").forEach(function(a) {{
      a.addEventListener("click", function(ev) {{
        ev.preventDefault();
        var url = URL.createObjectURL(new Blob([homeViewer.getAttribute("srcdoc")], {{type: "text/html;charset=utf-8"}}));
        window.open(url, "_blank", "noopener");
        setTimeout(function() {{ URL.revokeObjectURL(url); }}, 60000);
      }});
    }});
  }}
  var heroImg = document.getElementById("hero-img");
  var heroSub = document.getElementById("hero-sub");
  if (heroImg) {{
    heroImg.addEventListener("click", function() {{
      var lb = document.getElementById("lightbox");
      var lbi = document.getElementById("lightbox-img");
      lbi.src = heroImg.src;
      lb.classList.add("open");
    }});
  }}
  var plotSection = document.getElementById("sec-plot");
  var interactiveBtn = document.getElementById("btn-plot-interactive");
  function selectPlotButton(btn) {{
    document.querySelectorAll("#sec-plot [data-plot-idx], #btn-plot-interactive").forEach(function(b) {{
      b.classList.toggle("active", b === btn);
      b.setAttribute("aria-pressed", b === btn ? "true" : "false");
    }});
  }}
  if (interactiveBtn) {{
    interactiveBtn.addEventListener("click", function() {{
      plotSection.classList.add("showing-interactive");
      selectPlotButton(interactiveBtn);
    }});
  }}
  document.querySelectorAll("[data-plot-idx]").forEach(function(btn) {{
    btn.addEventListener("click", function() {{
      var p = PLOTS[parseInt(btn.dataset.plotIdx, 10)];
      if (!p || !heroImg) return;
      heroImg.src = p.data_uri;
      heroImg.alt = p.filename;
      if (heroSub) heroSub.textContent = p.filename;
      plotSection.classList.remove("showing-interactive");
      selectPlotButton(btn);
    }});
  }});

  function applyGeneFilters() {{
    var q = (document.getElementById("gene-search").value || "").trim().toLowerCase();
    var rows = document.querySelectorAll("#genes-table tbody tr[data-trait]");
    var shown = 0;
    rows.forEach(function(tr) {{
      var traitList = (" " + (tr.dataset.traits || tr.dataset.trait || "") + " ");
      var okTrait = activeTrait === "ALL" || (activeTrait === "domain_hit" ? tr.dataset.domainHit === "1" : traitList.indexOf(" " + activeTrait + " ") !== -1);
      var okReg = true;
      if (activeRegion) {{
        var p = parseInt(tr.dataset.pos || "0", 10);
        okReg = tr.dataset.chr === activeRegion.chr && p >= activeRegion.st && p <= activeRegion.ed;
      }}
      var okQ = !q || (tr.dataset.search || "").indexOf(q) !== -1;
      var show = okTrait && okReg && okQ;
      tr.style.display = show ? "" : "none";
      if (show) shown++;
    }});
    var cntEl = document.getElementById("genes-shown-count");
    if (cntEl && rows.length) cntEl.textContent = shown + " / " + rows.length;
  }}

  document.querySelectorAll("[data-trait-filter]").forEach(function(btn) {{
    btn.addEventListener("click", function() {{
      activeTrait = btn.dataset.traitFilter || "ALL";
      document.querySelectorAll("[data-trait-filter]").forEach(function(b) {{
        b.classList.toggle("active", b === btn);
      }});
      applyGeneFilters();
    }});
  }});

  document.querySelectorAll(".region-card").forEach(function(card) {{
    card.addEventListener("click", function() {{
      var chr = card.dataset.chr;
      var st = parseInt(card.dataset.st || "0", 10);
      var ed = parseInt(card.dataset.ed || "0", 10);
      if (activeRegion && activeRegion.chr === chr && activeRegion.st === st && activeRegion.ed === ed) {{
        activeRegion = null;
        card.classList.remove("selected");
      }} else {{
        activeRegion = {{ chr: chr, st: st, ed: ed }};
        document.querySelectorAll(".region-card").forEach(function(c) {{
          c.classList.toggle("selected", c === card);
        }});
      }}
      applyGeneFilters();
    }});
  }});

  var searchEl = document.getElementById("gene-search");
  if (searchEl) searchEl.addEventListener("input", applyGeneFilters);
  applyGeneFilters();

  var copyBtn = document.getElementById("btn-copy-dir");
  if (copyBtn && navigator.clipboard) {{
    copyBtn.addEventListener("click", function() {{
      var p = copyBtn.getAttribute("data-copy-dir") || "";
      navigator.clipboard.writeText(p).then(function() {{
        var old = copyBtn.textContent;
        copyBtn.textContent = "✓";
        setTimeout(function() {{ copyBtn.textContent = old; }}, 1200);
      }}).catch(function() {{}});
    }});
  }}

  var csvBtn = document.getElementById("btn-export-csv");
  if (csvBtn) {{
    csvBtn.addEventListener("click", function() {{
      var cols = ["rank", "gene", "locus", "impact", "effect", "hgvs", "protein_length_aa", "grantham", "signal", "protein_function", "domains", "domain_hit", "uniprot_id", "phenotype"];
      var esc = function(v) {{ return '"' + String(v == null ? "" : v).replace(/"/g, '""') + '"'; }};
      var lines = [cols.join(",")];
      CSV_ROWS.forEach(function(r) {{
        lines.push(cols.map(function(c) {{ return esc(r[c]); }}).join(","));
      }});
      var blob = new Blob(["\\uFEFF" + lines.join("\\n")], {{ type: "text/csv;charset=utf-8;" }});
      var url = URL.createObjectURL(blob);
      var a = document.createElement("a");
      a.href = url;
      a.download = "seqfree_candidate_genes.csv";
      a.click();
      URL.revokeObjectURL(url);
    }});
  }}
}})();
</script>
</body>
</html>"""


def write_cloning_summary_report(
    res: dict[str, Any],
    out_dir: str,
    lang: str = "zh",
    html_text: Optional[str] = None,
) -> str:
    """将克隆总结 HTML 报告精简落盘：中文只写 report.html，英文按需缓存 cloning_report.en.html。"""
    os.makedirs(out_dir, exist_ok=True)
    migrate_legacy_interactive_report(out_dir)
    rep_path = os.path.join(out_dir, "report.html")
    legacy_clone = os.path.join(out_dir, "cloning_report.html")
    legacy_zh = os.path.join(out_dir, "cloning_report.zh.html")
    lang_norm = "en" if str(lang).lower() == "en" else "zh"
    lang_path = os.path.join(out_dir, f"cloning_report.{lang_norm}.html")
    text = html_text if html_text is not None else build_cloning_summary_report_html(res, out_dir, lang=lang_norm)

    def _atomic_write(dest: str) -> None:
        tmp = tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=out_dir, delete=False)
        try:
            with tmp:
                tmp.write(text)
            os.replace(tmp.name, dest)
        finally:
            if os.path.exists(tmp.name):
                os.remove(tmp.name)

    if lang_norm == "zh":
        _atomic_write(rep_path)
        for dup in (legacy_clone, legacy_zh):
            if os.path.isfile(dup):
                try:
                    os.remove(dup)
                except OSError:
                    pass
        return rep_path

    _atomic_write(lang_path)
    if not os.path.isfile(rep_path) or not is_cloning_summary_html(rep_path):
        _atomic_write(rep_path)
    return lang_path
