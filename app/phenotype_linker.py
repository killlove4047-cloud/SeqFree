"""基因型-表型关联分析引擎与五物种克隆基因功能知识库管理器。

核心能力：
1. 内置离线五大物种权威克隆/经典基因知识库（共 41,000+ 官方功能基因）：
   - 水稻 Rice: FunRiceGenes + Oryzabase + RAP-DB 2025 双向编号映射 (LOC_Os / Os01g / Os01t)
   - 拟南芥 Arabidopsis: TAIR / Araport11 (AT1G...)
   - 玉米 Maize: MaizeGDB B73 NAM-5.0 + NCBI Maize + Ensembl v5/v4/v3 跨版本映射 (Zm00001eb / Zm00001d / GRMZM2G)
   - 番茄 Tomato: Sol Genomics Network SGN Curated Loci (SolycXXgXXXXXX)
   - 大豆 Soybean: SoyBase Curated Gene Functions + Wm82/Ensembl/ZH13 跨编号映射 (Glyma.XXG / GLYMA_XXG / GlymaXXg)
2. 支持「在线一键同步官方五物种克隆基因库」以及「导入任意作物/实验室自定义克隆基因表 (CSV/TSV)」；
3. 同时兼容 MutMap / MutMap+ BSA-seq 与「材料 vs 野生型对比」两类任务，输出：
   - 基因型-表型分析结果总览（9 大农艺表型大类富集、S/A/B/C 四级关联评分、Top 靶点亮点、200 DPI 出版图）；
   - 详细变异表型-基因相关性列表（支持后端分页、物种/数据库多维组合筛选、直达官方外链、Excel CSV 导出）。
"""

from __future__ import annotations

from collections import Counter, defaultdict
from contextlib import contextmanager
import csv
from datetime import datetime
import gzip
import io
import json
import math
import os
import re
import shutil
import sqlite3
import subprocess
import tempfile
import threading
from typing import Any, Optional
from urllib.parse import quote

from app.kb_builder import (
    SPECIES_LABELS,
    TRAIT_CATEGORY_RULES,
    build_kb_from_raw,
    classify_trait_categories,
)
from app.trait_constants import TRAIT_CATEGORIES, TRAIT_CAT_MAP

_SPECIES_EN_MAP = {
    "rice": "Rice",
    "arabidopsis": "Arabidopsis",
    "maize": "Maize",
    "tomato": "Tomato",
    "soybean": "Soybean",
    "wheat": "Wheat",
    "rapeseed": "Rapeseed",
    "cabbage": "Chinese Cabbage",
    "cotton": "Cotton",
    "barley": "Barley",
    "sorghum": "Sorghum",
    "foxtail": "Foxtail Millet",
    "peanut": "Peanut",
    "potato": "Potato",
    "pepper": "Pepper",
    "cucumber": "Cucumber",
    "watermelon": "Watermelon",
    "custom": "Custom Crop",
    "crop": "General Crop",
}


def _species_label_en(sp: str) -> str:
    low = (sp or "").strip().lower()
    return _SPECIES_EN_MAP.get(low, sp.title() if sp else "Crop")


# TRAIT_CATEGORIES 与 TRAIT_CAT_MAP 已统一定义于 app.trait_constants（顶部已导入 re-export）

BUILTIN_SOURCES = {
    "FunRiceGenes",
    "Oryzabase",
    "TAIR/Araport11",
    "MaizeGDB",
    "NCBI Maize",
    "SGN Tomato",
    "SoyBase",
}
VERIFIED_CLONED_SOURCES = {
    "FunRiceGenes",
    "TAIR/Araport11",
    "MaizeGDB",
    "SGN Tomato",
    "SoyBase",
}

SPECIES_ORDER = ("rice", "arabidopsis", "maize", "tomato", "soybean")

TIER_ORDER = {"S": 0, "A": 1, "B": 2, "C": 3}
TIER_LABELS = {
    "S": "S 级 · 极强关联",
    "A": "A 级 · 强关联",
    "B": "B 级 · 中等关联",
    "C": "C 级 · 参考关联",
}

IMPACT_SCORE = {"HIGH": 40, "MODERATE": 28, "LOW": 10, "MODIFIER": 5}
IMPACT_RANK = {"HIGH": 0, "MODERATE": 1, "LOW": 2, "MODIFIER": 3, "": 4}

CUSTOM_TEMPLATE_CSV = (
    "\ufeffgene_id,symbol,species,trait_category,phenotype,reference\n"
    "TraesCS4B02G043100,Rht-B1,wheat,plant_arch,绿色革命小麦矮秆基因（DELLA蛋白），调控赤霉素信号与株高,Peng et al. Nature 1999\n"
    "TraesCS5A02G473800,Vrn-A1,wheat,heading_flower,小麦春化作用核心基因，决定冬春性与抽穗开花期,Yan et al. PNAS 2003\n"
    "BnaA09g55980D,ARF18,rapeseed,yield_grain,油菜角果长度与千粒重主效 QTL 基因,Liu et al. PNAS 2015\n"
    "CA02g19260,Pun1,pepper,grain_quality,控制辣椒素合成与辛辣品质的关键酰基转移酶基因,Stewart et al. Plant J 2005\n"
)

_RAP_TX_RE = re.compile(r"^(Os\d{2})[tTgG](\d{7})(?:[-.]\d+)?$", re.IGNORECASE)
_MSU_RE = re.compile(r"^(LOC_Os\d{2}g\d{5})(?:\.\d+)?$", re.IGNORECASE)
_EMBEDDED_MSU_RE = re.compile(r"(LOC_Os\d{2}g\d{5})(?:\.\d+)?", re.IGNORECASE)
_EMBEDDED_RAP_RE = re.compile(r"(?:^|[^A-Za-z0-9_])(Os\d{2})[tTgG](\d{7})(?:[-.]\d+)?(?:$|[^A-Za-z0-9_])", re.IGNORECASE)
_AT_RE = re.compile(r"^(AT[1-5CM]G\d{5})(?:\.\d+)?$", re.IGNORECASE)
_ZM_EB_RE = re.compile(r"^(Zm00001eb\d+)(?:_[TtPp]\d+)?$", re.IGNORECASE)
_ZM_V4_RE = re.compile(r"^(?:ZEAMMB73_)?(Zm00001d\d+)(?:_[TtPp]\d+)?$", re.IGNORECASE)
_ZM_V3_RE = re.compile(r"^(GRMZM[0-9A-Z]+)(?:_[TtPp]\d+)?$", re.IGNORECASE)
_SOLYC_RE = re.compile(r"^(Solyc\d{2}g\d{6})(?:\.\d+)*$", re.IGNORECASE)
_GLYMA_DOT_RE = re.compile(r"^(?:glyma\.Wm82\.gnm\d+\.ann\d+\.)?Glyma[._](\d{2}G\d{6})(?:\.\d+)*$", re.IGNORECASE)
_GLYMA_V1_RE = re.compile(r"^(Glyma\d{2}g\d{4,6})(?:\.\d+)*$", re.IGNORECASE)
_SOYZH_RE = re.compile(r"^(SoyZH13_\d{2}G\d{6})(?:\.\d+)*$", re.IGNORECASE)
_ARAHY_PREFIX_RE = re.compile(r"^arahy\.Tifrunner\.gnm\d+\.ann\d+\.", re.IGNORECASE)
_SOLTU_PREFIX_RE = re.compile(r"^soltu\.DM\.v\d+\.", re.IGNORECASE)
_SOBIC_RE = re.compile(r"^Sobic\.(\d{3})G(\d{6})(?:\.\d+)*$", re.IGNORECASE)
_NATURAL_RE = re.compile(r"(\d+)")


def _chrom_sort_key(chrom: str) -> tuple[Any, ...]:
    parts = _NATURAL_RE.split(str(chrom))
    return tuple((0, int(p)) if p.isdigit() else (1, p.lower()) for p in parts)


def _species_label_zh(species: str) -> str:
    sp = (species or "").strip().lower()
    if sp in SPECIES_LABELS:
        return SPECIES_LABELS[sp]["zh"]
    extra = {
        "wheat": "小麦",
        "rapeseed": "油菜",
        "cabbage": "白菜",
        "cotton": "棉花",
        "barley": "大麦",
        "sorghum": "高粱",
        "foxtail": "谷子",
        "peanut": "花生",
        "potato": "马铃薯",
        "pepper": "辣椒",
        "cucumber": "黄瓜",
        "watermelon": "西瓜",
        "custom": "自定义作物",
        "crop": "通用作物",
    }
    return extra.get(sp, sp or "通用作物")


def _infer_species_from_id(token: str) -> str:
    """根据标准基因组编号前缀推断物种，防止跨物种短符号碰撞。"""
    t = (token or "").strip()
    if not t:
        return ""
    t = _ARAHY_PREFIX_RE.sub("", t)
    t = _SOLTU_PREFIX_RE.sub("", t)
    if (
        _MSU_RE.match(t)
        or _RAP_TX_RE.match(t)
        or re.match(r"^BGIOSGA", t, re.IGNORECASE)
        or re.match(r"^OS(?:ZH11|9311|R498|ZS97|MH63|KY131|NIP|IR64|N22|AZU|AZUCENA)[G_0-9]", t, re.IGNORECASE)
    ):
        return "rice"
    if _AT_RE.match(t):
        return "arabidopsis"
    if _ZM_EB_RE.match(t) or _ZM_V4_RE.match(t) or _ZM_V3_RE.match(t):
        return "maize"
    if _SOLYC_RE.match(t):
        return "tomato"
    if _GLYMA_DOT_RE.match(t) or _GLYMA_V1_RE.match(t) or _SOYZH_RE.match(t):
        return "soybean"
    tu = t.upper()
    if tu.startswith(("TRAESCS", "TRAES")):
        return "wheat"
    if tu.startswith("HORVU"):
        return "barley"
    if tu.startswith(("SORBI_", "SOBIC.")):
        return "sorghum"
    if tu.startswith(("SETIT_", "SEITA.")):
        return "foxtail"
    if re.match(r"^BNA[AC]\d{2}G", tu) or re.match(r"^BNA[AC]NNG", tu):
        return "rapeseed"
    if re.match(r"^BRA\d{6}", tu) or re.match(r"^BRAA\d{2}G", tu):
        return "cabbage"
    if tu.startswith("CSA"):
        return "cucumber"
    if tu.startswith(("PGSC0003DMG", "SOLTU.")):
        return "potato"
    if re.match(r"^CA\d{2}G", tu) or tu.startswith(("CAPANA", "T459_")):
        return "pepper"
    if tu.startswith("ARAHY."):
        return "peanut"
    if tu.startswith(("GHIR_", "GORAI.")) or re.match(r"^GH_[AD]", tu):
        return "cotton"
    return ""


def _normalize_gene_token(raw: str) -> tuple[str, str, str]:
    """将五大物种及通用基因/转录本 ID 归一化，返回 (clean_upper, msu_upper, rap_upper)。"""
    s = (raw or "").strip()
    if not s or s in (".", "-", "intergenic", "intergenic_region"):
        return "", "", ""
    # 剥离 Ensembl / GFF 常见前缀 gene: / transcript: / mRNA:
    if ":" in s and s.split(":", 1)[0].lower() in ("gene", "transcript", "mrna", "cds", "tair", "araport", "ensembl"):
        s = s.split(":", 1)[1].strip()
    # 兼容逗号/分号拼接多基因场景，取首个主基因
    s = re.split(r"[,;\s]+", s)[0].strip()

    m_msu = _MSU_RE.match(s)
    if m_msu:
        msu = m_msu.group(1)
        return msu.upper(), msu.upper(), ""

    m_rap = _RAP_TX_RE.match(s)
    if m_rap:
        rap = f"{m_rap.group(1).capitalize()}g{m_rap.group(2)}"
        return rap.upper(), "", rap.upper()

    m_at = _AT_RE.match(s)
    if m_at:
        return m_at.group(1).upper(), "", ""

    m_zm_eb = _ZM_EB_RE.match(s)
    if m_zm_eb:
        return m_zm_eb.group(1).upper(), "", ""

    m_zm_v4 = _ZM_V4_RE.match(s)
    if m_zm_v4:
        return m_zm_v4.group(1).upper(), "", ""

    m_zm_v3 = _ZM_V3_RE.match(s)
    if m_zm_v3:
        return m_zm_v3.group(1).upper(), "", ""

    m_solyc = _SOLYC_RE.match(s)
    if m_solyc:
        return m_solyc.group(1).upper(), "", ""

    # 大豆：将 Ensembl GLYMA_18G273600 与 Phytozome/SoyBase Glyma.18G273600 统一归一化为 GLYMA.18G273600
    m_glyma = _GLYMA_DOT_RE.match(s)
    if m_glyma:
        return f"GLYMA.{m_glyma.group(1).upper()}", "", ""

    m_g1 = _GLYMA_V1_RE.match(s)
    if m_g1:
        return m_g1.group(1).upper(), "", ""

    m_sz = _SOYZH_RE.match(s)
    if m_sz:
        return m_sz.group(1).upper(), "", ""

    s = _ARAHY_PREFIX_RE.sub("", s)
    s = _SOLTU_PREFIX_RE.sub("", s)
    m_sobic = _SOBIC_RE.match(s)
    if m_sobic:
        return f"SORBI_3{m_sobic.group(1)}G{m_sobic.group(2)}", "", ""

    # 通用转录本版本号剥离（如 TraesCS4B02G043100.1 / gene-1）
    base = re.sub(r"(-mRNA-\d+|_[TtPp]\d+|(?:\.\d+)+|-\d+)$", "", s)
    return base.upper(), "", ""


def _clean_link_gene_id(raw: str) -> str:
    """剥离 GFF 前缀与转录本版本号但保留基因 ID 原始大小写（供大小写敏感外链使用）。"""
    s = (raw or "").strip()
    if not s:
        return ""
    if ":" in s and s.split(":", 1)[0].lower() in ("gene", "transcript", "mrna", "cds", "tair", "araport", "ensembl"):
        s = s.split(":", 1)[1].strip()
    s = re.split(r"[,;\s]+", s)[0].strip()
    s = re.sub(r"(-mRNA-\d+|_[TtPp]\d+|\.\d+|-\d+)$", "", s, flags=re.IGNORECASE)
    return s.strip()


def _build_external_links(
    gene_id: str,
    symbol: str,
    msu_id: str,
    rap_id: str,
    species: str = "rice",
    locus_id: str = "",
) -> list[dict[str, str]]:
    """根据物种与标准基因编号生成权威克隆基因数据库直达外链。"""
    links: list[dict[str, str]] = []
    gid = _clean_link_gene_id(locus_id or gene_id)
    sym = (symbol or "").strip()
    sp = (species or "").strip().lower()
    if not sp or sp == "crop":
        sp = _infer_species_from_id(gid) or ("rice" if (msu_id or rap_id) else "crop")

    if sp == "rice" or bool(msu_id or rap_id):
        if rap_id:
            links.append({"name": "RAP-DB", "url": f"https://rapdb.dna.naro.go.jp/locus/?name={quote(rap_id)}"})
        if msu_id:
            links.append({"name": "MSU RGAP", "url": f"https://rice.uga.edu/cgi-bin/ORF_infopage.cgi?orf={quote(msu_id)}"})
        q_rice = sym or msu_id or rap_id or gid
        if q_rice:
            links.append({"name": "Oryzabase", "url": f"https://shigen.nig.ac.jp/rice/oryzabase/gene/list?keyword={quote(q_rice)}"})
            links.append({"name": "FunRiceGenes", "url": "https://venyao.xyz/funRiceGenes/"})
            links.append({"name": "Ricedata", "url": "http://www.ricedata.cn/gene/"})
            links.append({"name": "PubMed", "url": f"https://pubmed.ncbi.nlm.nih.gov/?term={quote(q_rice + ' rice')}"})
        return links

    if sp == "arabidopsis":
        q_id = gid or sym
        if q_id:
            links.append({"name": "TAIR", "url": f"https://www.arabidopsis.org/locus?name={quote(q_id)}"})
            links.append({"name": "Ensembl Plants", "url": f"https://plants.ensembl.org/Arabidopsis_thaliana/Gene/Summary?g={quote(q_id)}"})
        q_pub = sym or gid
        if q_pub:
            links.append({"name": "PubMed", "url": f"https://pubmed.ncbi.nlm.nih.gov/?term={quote(q_pub + ' arabidopsis')}"})
        return links

    if sp == "maize":
        q_id = gid or sym
        if q_id:
            links.append({"name": "MaizeGDB", "url": f"https://www.maizegdb.org/gene_center/gene/{quote(q_id)}"})
            links.append({"name": "Ensembl Plants", "url": f"https://plants.ensembl.org/Zea_mays/Gene/Summary?g={quote(q_id)}"})
        q_pub = sym or gid
        if q_pub:
            links.append({"name": "PubMed", "url": f"https://pubmed.ncbi.nlm.nih.gov/?term={quote(q_pub + ' maize')}"})
        return links

    if sp == "tomato":
        q_id = gid or sym
        if q_id:
            links.append({"name": "Sol Genomics", "url": f"https://solgenomics.net/search/quick?term={quote(q_id)}"})
            links.append({"name": "Ensembl Plants", "url": f"https://plants.ensembl.org/Multi/Search/Results?q={quote(q_id)};species=Solanum_lycopersicum"})
        q_pub = sym or gid
        if q_pub:
            links.append({"name": "PubMed", "url": f"https://pubmed.ncbi.nlm.nih.gov/?term={quote(q_pub + ' tomato')}"})
        return links

    if sp == "soybean":
        q_id = gid or sym
        if q_id:
            links.append({"name": "SoyBase", "url": "https://www.soybase.org/tools/search/gene.html"})
            ens_q = ("GLYMA_" + q_id.split(".", 1)[1]) if q_id.upper().startswith("GLYMA.") else q_id
            links.append({"name": "Ensembl Plants", "url": f"https://plants.ensembl.org/Glycine_max/Gene/Summary?g={quote(ens_q)}"})
        q_pub = sym or gid
        if q_pub:
            links.append({"name": "PubMed", "url": f"https://pubmed.ncbi.nlm.nih.gov/?term={quote(q_pub + ' soybean')}"})
        return links

    if sp == "wheat":
        q_id = gid or sym
        if q_id:
            links.append({"name": "Ensembl Plants", "url": f"https://plants.ensembl.org/Triticum_aestivum/Gene/Summary?g={quote(q_id)}"})
        if sym or gid:
            links.append({"name": "PubMed", "url": f"https://pubmed.ncbi.nlm.nih.gov/?term={quote((sym or gid) + ' wheat')}"})
        return links

    if sp == "barley":
        q_id = gid or sym
        if q_id:
            links.append({"name": "Ensembl Plants", "url": f"https://plants.ensembl.org/Hordeum_vulgare/Gene/Summary?g={quote(q_id)}"})
        if sym or gid:
            links.append({"name": "PubMed", "url": f"https://pubmed.ncbi.nlm.nih.gov/?term={quote((sym or gid) + ' barley')}"})
        return links

    if sp == "sorghum":
        q_id = gid or sym
        if q_id:
            links.append({"name": "Ensembl Plants", "url": f"https://plants.ensembl.org/Sorghum_bicolor/Gene/Summary?g={quote(q_id)}"})
        if sym or gid:
            links.append({"name": "PubMed", "url": f"https://pubmed.ncbi.nlm.nih.gov/?term={quote((sym or gid) + ' sorghum')}"})
        return links

    if sp == "foxtail":
        q_id = gid or sym
        if q_id:
            links.append({"name": "Ensembl Plants", "url": f"https://plants.ensembl.org/Setaria_italica/Gene/Summary?g={quote(q_id)}"})
        if sym or gid:
            links.append({"name": "PubMed", "url": f"https://pubmed.ncbi.nlm.nih.gov/?term={quote((sym or gid) + ' setaria')}"})
        return links

    if sp == "rapeseed":
        q_id = gid or sym
        if q_id:
            links.append({"name": "Ensembl Plants", "url": f"https://plants.ensembl.org/Brassica_napus/Gene/Summary?g={quote(q_id)}"})
        if sym or gid:
            links.append({"name": "PubMed", "url": f"https://pubmed.ncbi.nlm.nih.gov/?term={quote((sym or gid) + ' brassica napus')}"})
        return links

    if sp == "cabbage":
        q_id = gid or sym
        if q_id:
            links.append({"name": "Ensembl Plants", "url": f"https://plants.ensembl.org/Brassica_rapa/Gene/Summary?g={quote(q_id)}"})
        if sym or gid:
            links.append({"name": "PubMed", "url": f"https://pubmed.ncbi.nlm.nih.gov/?term={quote((sym or gid) + ' brassica rapa')}"})
        return links

    if sp == "cucumber":
        q_id = gid or sym
        if q_id:
            links.append({"name": "Ensembl Plants", "url": f"https://plants.ensembl.org/Multi/Search/Results?q={quote(q_id)};species=Cucumis_sativus"})
            links.append({"name": "CuGenDB", "url": "http://cucurbitgenomics.org/v2/"})
        if sym or gid:
            links.append({"name": "PubMed", "url": f"https://pubmed.ncbi.nlm.nih.gov/?term={quote((sym or gid) + ' cucumber')}"})
        return links

    if sp in ("potato", "pepper"):
        q_id = gid or sym
        if q_id:
            links.append({"name": "Sol Genomics", "url": f"https://solgenomics.net/search/quick?term={quote(q_id)}"})
        if sym or gid:
            links.append({"name": "PubMed", "url": f"https://pubmed.ncbi.nlm.nih.gov/?term={quote((sym or gid) + ' ' + sp)}"})
        return links

    if sp == "peanut":
        q_id = gid or sym
        if q_id:
            links.append({"name": "PeanutBase", "url": f"https://peanutbase.org/search/gene?q={quote(q_id)}"})
            links.append({"name": "Ensembl Plants", "url": f"https://plants.ensembl.org/Arachis_hypogaea/Gene/Summary?g={quote(q_id)}"})
        if sym or gid:
            links.append({"name": "PubMed", "url": f"https://pubmed.ncbi.nlm.nih.gov/?term={quote((sym or gid) + ' peanut')}"})
        return links

    if sp == "cotton":
        q_id = gid or sym
        if q_id:
            links.append({"name": "CottonFGD", "url": f"https://cottonfgd.net/search/result/?gene={quote(q_id)}"})
        if sym or gid:
            links.append({"name": "PubMed", "url": f"https://pubmed.ncbi.nlm.nih.gov/?term={quote((sym or gid) + ' cotton')}"})
        return links

    links.append({"name": "Ensembl Plants", "url": f"https://plants.ensembl.org/Multi/Search/Results?q={quote(gid or sym)}"})
    q_pub = sym or gid
    if q_pub:
        links.append({"name": "PubMed", "url": f"https://pubmed.ncbi.nlm.nih.gov/?term={quote(q_pub + ' plant')}"})
    return links


class PhenotypeKnowledgeBase:
    """线程安全的五物种克隆基因功能知识库管理器（内置离线库 + 在线同步 + 自定义表导入）。"""

    def __init__(self, project_root: str, runs_dir: str):
        self.project_root = project_root
        self.runs_dir = runs_dir
        self.builtin_kb_path = os.path.join(project_root, "app", "data", "cloned_genes_kb.json.gz")
        self.user_kb_dir = os.path.join(runs_dir, "pheno_kb")
        self.live_kb_path = os.path.join(self.user_kb_dir, "cloned_genes_kb_live.json.gz")
        self.custom_kb_path = os.path.join(self.user_kb_dir, "custom_cloned_genes.json")
        self.sqlite_cache_path = os.path.join(self.user_kb_dir, "kb_index.sqlite3")

        self._lock = threading.Lock()
        self._loaded = False
        self._syncing = False
        self._sync_status: dict[str, Any] = {"state": "idle", "message": "", "error": None}
        self._sqlite_conn: Optional[sqlite3.Connection] = None
        self._sqlite_batch_depth = 0
        self._use_sqlite = False
        self._sqlite_rap_count = 0

        self._meta: dict[str, Any] = {}
        self._rap_to_msu: dict[str, str] = {}
        self._msu_to_rap: dict[str, str] = {}
        self._by_locus: dict[str, dict[str, Any]] = {}
        self._by_msu: dict[str, dict[str, Any]] = {}
        self._by_rap: dict[str, dict[str, Any]] = {}
        self._by_species_symbol: dict[tuple[str, str], dict[str, Any]] = {}
        self._by_symbol_any: dict[str, dict[str, Any]] = {}
        self._by_custom_id: dict[str, dict[str, Any]] = {}
        self._custom_records: list[dict[str, Any]] = []

    def rebind_runs_dir(self, new_runs_dir: str) -> None:
        """在动态切换默认结果目录时安全迁移用户知识库与 SQLite 索引路径，并按需重新加载。"""
        with self._lock:
            if self._sqlite_conn is not None:
                try:
                    self._sqlite_conn.close()
                except Exception:
                    pass
                self._sqlite_conn = None
            self._sqlite_batch_depth = 0
            self.runs_dir = new_runs_dir
            self.user_kb_dir = os.path.join(new_runs_dir, "pheno_kb")
            self.live_kb_path = os.path.join(self.user_kb_dir, "cloned_genes_kb_live.json.gz")
            self.custom_kb_path = os.path.join(self.user_kb_dir, "custom_cloned_genes.json")
            self.sqlite_cache_path = os.path.join(self.user_kb_dir, "kb_index.sqlite3")
            self._loaded = False

    def _ensure_loaded(self) -> None:
        if self._loaded:
            return
        with self._lock:
            if not self._loaded:
                self._reload_unlocked()

    @staticmethod
    def _record_priority(rec: dict[str, Any]) -> int:
        srcs = set(rec.get("src") or [])
        if "FunRiceGenes" in srcs:
            return 5
        if "SoyBase" in srcs:
            return 5
        if "SGN Tomato" in srcs:
            return 4
        if "TAIR/Araport11" in srcs:
            return 4
        if "MaizeGDB" in srcs:
            return 4
        if "Oryzabase" in srcs:
            return 2
        return 1

    @contextmanager
    def batch_session(self):
        """在批量关联循环期间复用单个 SQLite 连接，结束后自动关闭以释放文件锁。"""
        with self._lock:
            self._sqlite_batch_depth += 1
        try:
            yield
        finally:
            with self._lock:
                self._sqlite_batch_depth = max(0, self._sqlite_batch_depth - 1)
                if self._sqlite_batch_depth == 0 and self._sqlite_conn is not None:
                    try:
                        self._sqlite_conn.close()
                    except Exception:
                        pass
                    self._sqlite_conn = None

    def close(self) -> None:
        """安全关闭 SQLite 缓存连接，释放文件句柄。"""
        with self._lock:
            self._sqlite_batch_depth = 0
            if self._sqlite_conn is not None:
                try:
                    self._sqlite_conn.close()
                except Exception:
                    pass
                self._sqlite_conn = None
            self._use_sqlite = False

    @staticmethod
    def _kb_source_sig(kb_path: str) -> str:
        if not kb_path or not os.path.isfile(kb_path):
            return "none"
        st = os.stat(kb_path)
        return f"{os.path.abspath(kb_path)}|{st.st_size}|{st.st_mtime_ns}"

    def _try_open_sqlite_cache_unlocked(self, kb_path: str) -> bool:
        if not os.path.isfile(self.sqlite_cache_path) or os.path.getsize(self.sqlite_cache_path) < 4096:
            return False
        sig = self._kb_source_sig(kb_path)
        conn: Optional[sqlite3.Connection] = None
        try:
            conn = sqlite3.connect(self.sqlite_cache_path, check_same_thread=False)
            meta_rows = dict(conn.execute("SELECT k, v FROM kb_meta").fetchall())
            if meta_rows.get("schema_ver") != "1" or meta_rows.get("source_sig") != sig:
                return False
            self._meta = json.loads(meta_rows.get("meta_json") or "{}")
            self._sqlite_rap_count = int(meta_rows.get("rap_count") or "0")
            self._use_sqlite = True
            return True
        except Exception:
            return False
        finally:
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass

    def _build_sqlite_cache_unlocked(self, kb_path: str, genes_list: list[dict[str, Any]]) -> None:
        if not genes_list:
            return
        tmp_db = f"{self.sqlite_cache_path}.{os.getpid()}.tmp"
        try:
            os.makedirs(self.user_kb_dir, exist_ok=True)
            if os.path.isfile(tmp_db):
                os.remove(tmp_db)
            conn = sqlite3.connect(tmp_db)
            conn.execute("PRAGMA journal_mode=OFF")
            conn.execute("PRAGMA synchronous=OFF")
            conn.execute("CREATE TABLE kb_meta (k TEXT PRIMARY KEY, v TEXT)")
            conn.execute("CREATE TABLE kb_genes (gid INTEGER PRIMARY KEY, rec_json TEXT)")
            conn.execute("CREATE TABLE kb_index (ns TEXT, k TEXT, gid INTEGER, PRIMARY KEY (ns, k)) WITHOUT ROWID")
            conn.execute("CREATE TABLE kb_idmap (ns TEXT, k TEXT, v TEXT, PRIMARY KEY (ns, k)) WITHOUT ROWID")

            obj_to_gid: dict[int, int] = {}
            gene_rows: list[tuple[int, str]] = []
            for gid, rec in enumerate(genes_list, 1):
                obj_to_gid[id(rec)] = gid
                gene_rows.append((gid, json.dumps(rec, ensure_ascii=False, separators=(",", ":"))))
            conn.executemany("INSERT INTO kb_genes (gid, rec_json) VALUES (?, ?)", gene_rows)

            idx_rows: list[tuple[str, str, int]] = []
            for ns, mapping in (
                ("loc", self._by_locus),
                ("msu", self._by_msu),
                ("rap", self._by_rap),
                ("sym_any", self._by_symbol_any),
            ):
                for k, rec in mapping.items():
                    gid = obj_to_gid.get(id(rec))
                    if gid is not None:
                        idx_rows.append((ns, k, gid))
            for (sp, su), rec in self._by_species_symbol.items():
                gid = obj_to_gid.get(id(rec))
                if gid is not None:
                    idx_rows.append((f"sym:{sp}", su, gid))
            conn.executemany("INSERT OR IGNORE INTO kb_index (ns, k, gid) VALUES (?, ?, ?)", idx_rows)

            idmap_rows: list[tuple[str, str, str]] = []
            for k, v in self._rap_to_msu.items():
                idmap_rows.append(("r2m", k, v))
            for k, v in self._msu_to_rap.items():
                idmap_rows.append(("m2r", k, v))
            conn.executemany("INSERT OR IGNORE INTO kb_idmap (ns, k, v) VALUES (?, ?, ?)", idmap_rows)

            conn.executemany(
                "INSERT INTO kb_meta (k, v) VALUES (?, ?)",
                [
                    ("schema_ver", "1"),
                    ("source_sig", self._kb_source_sig(kb_path)),
                    ("meta_json", json.dumps(self._meta, ensure_ascii=False)),
                    ("rap_count", str(len(self._rap_to_msu))),
                ],
            )
            conn.commit()
            conn.close()
            os.replace(tmp_db, self.sqlite_cache_path)
            self._try_open_sqlite_cache_unlocked(kb_path)
        except Exception:
            try:
                if os.path.isfile(tmp_db):
                    os.remove(tmp_db)
            except Exception:
                pass

    def _sqlite_lookup_gene(self, ns: str, key: str) -> Optional[dict[str, Any]]:
        if not key:
            return None
        with self._lock:
            if self._sqlite_batch_depth > 0:
                if self._sqlite_conn is None:
                    self._sqlite_conn = sqlite3.connect(self.sqlite_cache_path, check_same_thread=False)
                row = self._sqlite_conn.execute(
                    "SELECT g.rec_json FROM kb_index i JOIN kb_genes g ON i.gid = g.gid WHERE i.ns = ? AND i.k = ? LIMIT 1",
                    (ns, key),
                ).fetchone()
                return json.loads(row[0]) if row else None
            conn = sqlite3.connect(self.sqlite_cache_path, check_same_thread=False)
            try:
                row = conn.execute(
                    "SELECT g.rec_json FROM kb_index i JOIN kb_genes g ON i.gid = g.gid WHERE i.ns = ? AND i.k = ? LIMIT 1",
                    (ns, key),
                ).fetchone()
                return json.loads(row[0]) if row else None
            finally:
                conn.close()

    def _sqlite_lookup_idmap(self, ns: str, key: str) -> Optional[str]:
        if not key:
            return None
        with self._lock:
            if self._sqlite_batch_depth > 0:
                if self._sqlite_conn is None:
                    self._sqlite_conn = sqlite3.connect(self.sqlite_cache_path, check_same_thread=False)
                row = self._sqlite_conn.execute(
                    "SELECT v FROM kb_idmap WHERE ns = ? AND k = ? LIMIT 1",
                    (ns, key),
                ).fetchone()
                return str(row[0]) if row else None
            conn = sqlite3.connect(self.sqlite_cache_path, check_same_thread=False)
            try:
                row = conn.execute(
                    "SELECT v FROM kb_idmap WHERE ns = ? AND k = ? LIMIT 1",
                    (ns, key),
                ).fetchone()
                return str(row[0]) if row else None
            finally:
                conn.close()

    def _reload_unlocked(self) -> None:
        if self._sqlite_conn is not None:
            try:
                self._sqlite_conn.close()
            except Exception:
                pass
            self._sqlite_conn = None
        self._use_sqlite = False
        self._sqlite_rap_count = 0

        self._rap_to_msu.clear()
        self._msu_to_rap.clear()
        self._by_locus.clear()
        self._by_msu.clear()
        self._by_rap.clear()
        self._by_species_symbol.clear()
        self._by_symbol_any.clear()
        self._by_custom_id.clear()
        self._custom_records = []

        kb_path = self.live_kb_path if os.path.isfile(self.live_kb_path) else self.builtin_kb_path
        kb_origin = "online_synced" if kb_path == self.live_kb_path else "builtin_offline"

        if os.path.isfile(kb_path) and self._try_open_sqlite_cache_unlocked(kb_path):
            pass
        elif os.path.isfile(kb_path):
            with gzip.open(kb_path, "rt", encoding="utf-8") as fh:
                payload = json.load(fh)
            genes_list = payload.get("genes") or []
            sp_counts = payload.get("species_counts")
            if not isinstance(sp_counts, dict) or not sp_counts:
                sp_counts = dict(Counter(g.get("sp", "rice") for g in genes_list))
            self._meta = {
                "version": payload.get("version", "2026"),
                "origin": kb_origin,
                "sources": payload.get("sources", []),
                "species_counts": sp_counts,
                "total_builtin_genes": int(payload.get("total_genes", len(genes_list))),
                "category_counts": payload.get("category_counts", {}),
            }
            for rap, msu in (payload.get("rap_to_msu") or {}).items():
                ru = rap.upper()
                mu = msu.upper()
                self._rap_to_msu[ru] = msu
                self._msu_to_rap.setdefault(mu, rap)

            for g in genes_list:
                sp = g.get("sp") or "rice"
                msu = g.get("m") or ""
                rap = g.get("r") or ""
                prim_id = g.get("id") or ""
                if msu:
                    mu = msu.upper()
                    self._by_msu[mu] = g
                    self._by_locus[mu] = g
                if rap:
                    ru = rap.upper()
                    self._by_rap[ru] = g
                    self._by_locus[ru] = g
                if prim_id:
                    cu, _, _ = _normalize_gene_token(prim_id)
                    if cu:
                        self._by_locus[cu] = g
                    self._by_locus[prim_id.upper()] = g
                for alt_id in g.get("x") or []:
                    if not alt_id:
                        continue
                    acu, _, _ = _normalize_gene_token(alt_id)
                    if acu:
                        self._by_locus.setdefault(acu, g)
                    self._by_locus.setdefault(str(alt_id).upper(), g)

                prio = self._record_priority(g)
                sym = (g.get("s") or "").strip()
                if sym and len(sym) >= 2 and not _infer_species_from_id(sym):
                    su = sym.upper()
                    sk = (sp, su)
                    prev_sp = self._by_species_symbol.get(sk)
                    if prev_sp is None or prio > self._record_priority(prev_sp):
                        self._by_species_symbol[sk] = g
                    prev_any = self._by_symbol_any.get(su)
                    if prev_any is None or prio > self._record_priority(prev_any):
                        self._by_symbol_any[su] = g

            # 第二遍索引别名，保证同物种内主基因符号永远优先于别名
            for g in genes_list:
                sp = g.get("sp") or "rice"
                for alias in g.get("a") or []:
                    al = alias.strip()
                    if al and 2 <= len(al) <= 24 and " " not in al and not _infer_species_from_id(al):
                        au = al.upper()
                        self._by_species_symbol.setdefault((sp, au), g)
                        self._by_symbol_any.setdefault(au, g)
            self._build_sqlite_cache_unlocked(kb_path, genes_list)
        else:
            self._meta = {
                "version": "empty",
                "origin": "none",
                "sources": [],
                "species_counts": {},
                "total_builtin_genes": 0,
                "category_counts": {},
            }

        # 加载用户自定义克隆基因表（支持任意作物或实验室私有库，优先级高于内置默认）
        if os.path.isfile(self.custom_kb_path):
            try:
                with open(self.custom_kb_path, "r", encoding="utf-8") as fh:
                    custom_list = json.load(fh)
                if isinstance(custom_list, list):
                    self._custom_records = custom_list
                    for rec in custom_list:
                        self._index_custom_record(rec)
            except Exception:
                self._custom_records = []

        self._loaded = True

    def _index_custom_record(self, rec: dict[str, Any]) -> None:
        gid = (rec.get("gene_id") or "").strip()
        sym = (rec.get("symbol") or "").strip()
        if gid:
            clean_u, msu_u, rap_u = _normalize_gene_token(gid)
            if clean_u:
                self._by_custom_id[clean_u] = rec
            if msu_u:
                self._by_custom_id[msu_u] = rec
            if rap_u:
                self._by_custom_id[rap_u] = rec
            self._by_custom_id[gid.upper()] = rec
        if sym and len(sym) >= 2:
            self._by_custom_id[f"SYM:{sym.upper()}"] = rec

    def get_status(self) -> dict[str, Any]:
        self._ensure_loaded()
        with self._lock:
            sp_counts = dict(self._meta.get("species_counts") or {})
            species_breakdown = [
                {
                    "id": sp,
                    "label_zh": SPECIES_LABELS[sp]["zh"],
                    "label_en": SPECIES_LABELS[sp]["en"],
                    "count": int(sp_counts.get(sp, 0)),
                }
                for sp in SPECIES_ORDER
                if int(sp_counts.get(sp, 0)) > 0
            ]
            return {
                "version": self._meta.get("version", "unknown"),
                "origin": self._meta.get("origin", "builtin_offline"),
                "sources": self._meta.get("sources", []),
                "species_counts": sp_counts,
                "species_breakdown": species_breakdown,
                "total_builtin_genes": self._meta.get("total_builtin_genes", 0),
                "custom_genes_count": len(self._custom_records),
                "total_indexed_genes": self._meta.get("total_builtin_genes", 0) + len(self._custom_records),
                "rap_msu_pairs": self._sqlite_rap_count if self._use_sqlite else len(self._rap_to_msu),
                "trait_categories": TRAIT_CATEGORIES,
                "sync_status": dict(self._sync_status),
            }

    def lookup(
        self,
        gene_id: str,
        gene_name: str = "",
        gene_desc: str = "",
        preferred_species: str = "",
    ) -> Optional[dict[str, Any]]:
        """多层精准匹配五物种克隆基因库：自定义库 → 五物种标准/跨版本位点编号 → 物种安全基因符号 → GFF3 功能推断。"""
        self._ensure_loaded()
        raw_id_up = (gene_id or "").strip().upper()
        clean_id, msu_u, rap_u = _normalize_gene_token(gene_id)
        clean_nm, nm_msu, nm_rap = _normalize_gene_token(gene_name)
        pref_sp = (preferred_species or "").strip().lower()
        inferred_sp = _infer_species_from_id(clean_id) or _infer_species_from_id(clean_nm) or pref_sp
        if not msu_u or not rap_u:
            desc_msu, desc_rap = _extract_embedded_rice_orthologs(gene_desc)
            if not msu_u and desc_msu:
                msu_u = desc_msu
                if not inferred_sp:
                    inferred_sp = "rice"
            if not rap_u and desc_rap:
                rap_u = desc_rap
                if not inferred_sp:
                    inferred_sp = "rice"

        # 1. 优先查用户自定义克隆基因库
        custom_hit = None
        for probe in (
            raw_id_up,
            clean_id,
            msu_u,
            rap_u,
            clean_nm,
            f"SYM:{clean_nm}" if clean_nm else "",
            f"SYM:{clean_id}" if clean_id else "",
        ):
            if probe and probe in self._by_custom_id:
                custom_hit = self._by_custom_id[probe]
                break

        # 2. 查内置五大物种精确位点编号索引（优先走 SQLite B-tree 索引，无需每次子进程解压 20 MB JSON）
        builtin_hit = None
        if self._use_sqlite:
            for loc_probe in (clean_id, raw_id_up, msu_u, rap_u, clean_nm, nm_msu, nm_rap):
                if loc_probe:
                    builtin_hit = self._sqlite_lookup_gene("loc", loc_probe)
                    if builtin_hit is not None:
                        break
            if builtin_hit is None and rap_u:
                mapped_msu = self._sqlite_lookup_idmap("r2m", rap_u)
                if mapped_msu:
                    builtin_hit = self._sqlite_lookup_gene("msu", mapped_msu.upper())
            if builtin_hit is None and msu_u:
                mapped_rap = self._sqlite_lookup_idmap("m2r", msu_u)
                if mapped_rap:
                    builtin_hit = self._sqlite_lookup_gene("rap", mapped_rap.upper())
            if builtin_hit is None:
                sym_probes = [p for p in (clean_nm, clean_id) if p and len(p) >= 2 and not _infer_species_from_id(p)]
                for sp_probe in sym_probes:
                    cand = (
                        self._sqlite_lookup_gene(f"sym:{inferred_sp}", sp_probe)
                        if inferred_sp
                        else self._sqlite_lookup_gene("sym_any", sp_probe)
                    )
                    if cand is not None:
                        builtin_hit = cand
                        break
        else:
            for loc_probe in (clean_id, raw_id_up, msu_u, rap_u, clean_nm, nm_msu, nm_rap):
                if loc_probe and loc_probe in self._by_locus:
                    builtin_hit = self._by_locus[loc_probe]
                    break

            # 2b. 若水稻未直接命中，经官方 RAP-MSU 2025 表跨编号体系桥接再查
            if builtin_hit is None and rap_u and rap_u in self._rap_to_msu:
                mapped_msu = self._rap_to_msu[rap_u].upper()
                builtin_hit = self._by_msu.get(mapped_msu)
            if builtin_hit is None and msu_u and msu_u in self._msu_to_rap:
                mapped_rap = self._msu_to_rap[msu_u].upper()
                builtin_hit = self._by_rap.get(mapped_rap)

            # 2c. 物种安全基因符号匹配（若带有明确物种前缀，仅在同物种内查符号，避免跨物种重名误连）
            if builtin_hit is None:
                sym_probes = [p for p in (clean_nm, clean_id) if p and len(p) >= 2 and not _infer_species_from_id(p)]
                for sp_probe in sym_probes:
                    if inferred_sp:
                        cand = self._by_species_symbol.get((inferred_sp, sp_probe))
                        if cand is not None:
                            builtin_hit = cand
                            break
                    else:
                        cand = self._by_symbol_any.get(sp_probe)
                        if cand is not None:
                            builtin_hit = cand
                            break

        if custom_hit or builtin_hit:
            sources: list[str] = []
            cats: list[str] = []
            keywords: list[str] = []
            symbol = ""
            full_name = ""
            trait_class = ""
            phenotype = ""
            paper_title = ""
            msu_id = ""
            rap_id = ""
            locus_id = ""
            species = inferred_sp or "rice"

            if builtin_hit:
                sources.extend(builtin_hit.get("src") or [])
                cats.extend(builtin_hit.get("c") or [])
                keywords.extend(builtin_hit.get("k") or [])
                symbol = builtin_hit.get("s") or ""
                full_name = builtin_hit.get("n") or ""
                trait_class = builtin_hit.get("tc") or ""
                phenotype = builtin_hit.get("p") or ""
                paper_title = builtin_hit.get("ref") or ""
                msu_id = builtin_hit.get("m") or ""
                rap_id = builtin_hit.get("r") or ""
                locus_id = builtin_hit.get("id") or msu_id or rap_id or ""
                species = builtin_hit.get("sp") or "rice"

            if custom_hit:
                db_lbl = custom_hit.get("db_name") or "自定义克隆库"
                if db_lbl not in sources:
                    sources.insert(0, db_lbl)
                if custom_hit.get("symbol"):
                    symbol = custom_hit["symbol"]
                if custom_hit.get("phenotype"):
                    phenotype = custom_hit["phenotype"]
                if custom_hit.get("reference"):
                    paper_title = custom_hit["reference"]
                if custom_hit.get("species"):
                    species = custom_hit["species"]
                if not locus_id and custom_hit.get("gene_id"):
                    locus_id = custom_hit["gene_id"]
                for cc in custom_hit.get("categories") or []:
                    if cc not in cats:
                        cats.insert(0, cc)

            if not cats:
                cats = ["other_cloned"]

            is_cloned_verified = bool(custom_hit) or any(s in VERIFIED_CLONED_SOURCES for s in sources)
            match_type = "cloned_verified" if is_cloned_verified else "oryzabase_trait"

            # 组合简洁直观的表型摘要
            summary_parts = []
            if keywords:
                summary_parts.append("性状关键词: " + ", ".join(keywords[:4]))
            if trait_class:
                summary_parts.append(trait_class)
            if phenotype:
                summary_parts.append(phenotype)
            elif full_name:
                summary_parts.append(full_name)
            pheno_summary = " | ".join(summary_parts)[:240]

            return {
                "matched": True,
                "match_type": match_type,
                "symbol": symbol or gene_name or gene_id,
                "aliases": (builtin_hit.get("a") or [])[:4] if builtin_hit else [],
                "msu_id": msu_id,
                "rap_id": rap_id,
                "locus_id": locus_id or gene_id,
                "species": species,
                "species_zh": _species_label_zh(species),
                "full_name": full_name,
                "trait_categories": cats[:3],
                "primary_category": cats[0],
                "primary_category_zh": TRAIT_CAT_MAP.get(cats[0], {}).get("label_zh", "其他已克隆功能基因"),
                "keywords": keywords[:5],
                "trait_class": trait_class,
                "phenotype_summary": pheno_summary or gene_desc or "已收录克隆功能基因",
                "paper_title": paper_title,
                "sources": sources,
                "external_links": _build_external_links(gene_id, symbol, msu_id, rap_id, species, locus_id=locus_id),
            }

        # 3. 回退层：若未命中克隆基因库，但 GFF3 带有明确功能描述，做透明的「功能注释推断」归类
        desc_clean = (gene_desc or "").strip()
        if desc_clean and len(desc_clean) >= 4:
            low_d = desc_clean.lower()
            if not any(x in low_d for x in ("hypothetical protein", "expressed protein", "unknown protein", "uncharacterized protein")):
                inferred_cats = classify_trait_categories(desc_clean)
                if inferred_cats and inferred_cats[0] != "other_cloned":
                    sp = inferred_sp or "crop"
                    return {
                        "matched": True,
                        "match_type": "gff_inferred",
                        "symbol": gene_name or gene_id,
                        "aliases": [],
                        "msu_id": msu_u if msu_u else "",
                        "rap_id": rap_u if rap_u else "",
                        "locus_id": gene_id,
                        "species": sp,
                        "species_zh": _species_label_zh(sp),
                        "full_name": desc_clean[:120],
                        "trait_categories": inferred_cats[:2],
                        "primary_category": inferred_cats[0],
                        "primary_category_zh": TRAIT_CAT_MAP.get(inferred_cats[0], {}).get("label_zh", "其他功能基因"),
                        "keywords": [],
                        "trait_class": "GFF3 功能注释推断",
                        "phenotype_summary": desc_clean[:200],
                        "paper_title": "",
                        "sources": ["GFF3注释推断"],
                        "external_links": _build_external_links(gene_id, gene_name, "", "", sp, locus_id=gene_id),
                    }
        return None

    def import_custom_csv(self, file_path: Optional[str] = None, csv_text: Optional[str] = None, db_name: str = "自定义克隆库", replace: bool = False) -> dict[str, Any]:
        """导入用户自定义克隆基因表（支持 CSV / TSV，UTF-8 或 GBK，兼容任意作物）。"""
        self._ensure_loaded()
        if file_path:
            if not os.path.isfile(file_path):
                raise FileNotFoundError(f"找不到自定义克隆基因表：{file_path}")
            raw_bytes = open(file_path, "rb").read()
            try:
                text = raw_bytes.decode("utf-8-sig")
            except UnicodeDecodeError:
                text = raw_bytes.decode("gb18030", errors="replace")
        elif csv_text:
            text = csv_text.lstrip("\ufeff")
        else:
            raise ValueError("请提供 CSV/TSV 文件路径或文本内容。")

        lines = [ln for ln in text.splitlines() if ln.strip()]
        if len(lines) < 2:
            raise ValueError("表格至少需要包含 1 行表头与 1 行基因数据。")

        delimiter = "\t" if lines[0].count("\t") >= lines[0].count(",") else ","
        reader = csv.DictReader(io.StringIO("\n".join(lines)), delimiter=delimiter)

        def _pick(row: dict[str, Any], candidates: tuple[str, ...]) -> str:
            lower_map = {str(k or "").strip().lower(): str(v or "").strip() for k, v in row.items()}
            for c in candidates:
                if c.lower() in lower_map and lower_map[c.lower()]:
                    return lower_map[c.lower()]
            return ""

        imported: list[dict[str, Any]] = []
        valid_cat_ids = set(TRAIT_CAT_MAP.keys())
        zh_to_cat = {v["label_zh"]: k for k, v in TRAIT_CAT_MAP.items()}

        for row in reader:
            gid = _pick(row, ("gene_id", "geneid", "locus", "id", "msu", "rap", "基因编号", "基因id"))
            sym = _pick(row, ("symbol", "gene_name", "name", "基因名", "基因符号"))
            pheno = _pick(row, ("phenotype", "trait", "description", "function", "note", "表型描述", "功能描述", "表型"))
            raw_cat = _pick(row, ("trait_category", "category", "trait_class", "表型大类", "性状分类"))
            ref = _pick(row, ("reference", "paper", "pmid", "doi", "title", "参考文献", "文献"))
            sp = _pick(row, ("species", "crop", "物种", "作物")) or _infer_species_from_id(gid) or "custom"
            if not gid and not sym:
                continue

            cats: list[str] = []
            if raw_cat in valid_cat_ids:
                cats = [raw_cat]
            elif raw_cat in zh_to_cat:
                cats = [zh_to_cat[raw_cat]]
            else:
                cats = classify_trait_categories(f"{raw_cat} {pheno} {ref}")

            imported.append({
                "gene_id": gid,
                "symbol": sym or gid,
                "species": sp.lower(),
                "categories": cats,
                "phenotype": pheno or raw_cat or "自定义克隆基因",
                "reference": ref,
                "db_name": (db_name or "自定义克隆库").strip(),
            })

        if not imported:
            raise ValueError("未能解析出有效基因记录，请确认表头包含 gene_id（或 symbol）与 phenotype 列。")

        os.makedirs(self.user_kb_dir, exist_ok=True)
        with self._lock:
            if replace:
                merged = imported
            else:
                existing = {f"{r.get('gene_id','')}|{r.get('symbol','')}".upper(): r for r in self._custom_records}
                for rec in imported:
                    existing[f"{rec.get('gene_id','')}|{rec.get('symbol','')}".upper()] = rec
                merged = list(existing.values())
            with open(self.custom_kb_path, "w", encoding="utf-8") as fh:
                json.dump(merged, fh, ensure_ascii=False, indent=2)
            self._reload_unlocked()

        return {
            "imported_count": len(imported),
            "total_custom_count": len(self._custom_records),
            "status": self.get_status(),
        }

    def clear_custom_db(self) -> dict[str, Any]:
        with self._lock:
            if os.path.isfile(self.custom_kb_path):
                os.remove(self.custom_kb_path)
            self._reload_unlocked()
        return self.get_status()

    def start_online_sync(self) -> dict[str, Any]:
        """后台异步从水稻/拟南芥/玉米/番茄/大豆官方数据源同步最新克隆基因库。"""
        with self._lock:
            if self._syncing:
                return dict(self._sync_status)
            self._syncing = True
            self._sync_status = {"state": "running", "message": "正在连接五大物种官方数据库（FunRiceGenes / TAIR / MaizeGDB / SGN / SoyBase）…", "error": None}

        t = threading.Thread(target=self._sync_worker, daemon=True)
        t.start()
        return dict(self._sync_status)

    def _sync_worker(self) -> None:
        curl_exe = shutil.which("curl.exe") or shutil.which("curl")
        if not curl_exe:
            with self._lock:
                self._syncing = False
                self._sync_status = {"state": "error", "message": "系统缺少 curl.exe，无法在线同步。", "error": "curl not found"}
            return

        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        targets = [
            # 水稻
            ("水稻 FunRiceGenes 基因列表", "https://funricegenes.github.io/geneInfo.table.txt", "funrice_geneInfo.txt"),
            ("水稻 FunRiceGenes 性状文献", "https://funricegenes.github.io/geneKeyword.table.txt", "funrice_geneKeyword.txt"),
            ("水稻 RAP-MSU 双向映射", "https://rapdb.dna.naro.go.jp/download/archive/RAP-MSU_2025-03-19.txt.gz", "RAP-MSU_2025-03-19.txt.gz"),
            ("水稻 Oryzabase 表型基因", "https://shigen.nig.ac.jp/rice/oryzabase/gene/download?classtag=GENE_EN_LIST", "oryzabase_genes.txt"),
            # 拟南芥
            ("拟南芥 TAIR / Araport11", "https://ftp.ncbi.nih.gov/gene/DATA/GENE_INFO/Plants/Arabidopsis_thaliana.gene_info.gz", "tair_ncbi_gene_info.gz"),
            # 玉米
            ("玉米 MaizeGDB B73 v5 经典基因", "https://download.maizegdb.org/Zm-B73-REFERENCE-NAM-5.0/Zm-B73-REFERENCE-NAM-5.0_Zm00001eb.1.genemodel_locus.txt.gz", "maize_b73_locus.txt.gz"),
            ("玉米 NCBI Gene (v4/v3 编号)", "https://ftp.ncbi.nih.gov/gene/DATA/GENE_INFO/Plants/Zea_mays.gene_info.gz", "maize_ncbi_gene_info.gz"),
            ("玉米 Ensembl Entrez 映射", "https://ftp.ebi.ac.uk/ensemblgenomes/pub/release-60/plants/tsv/zea_mays/Zea_mays.Zm-B73-REFERENCE-NAM-5.0.60.entrez.tsv.gz", "maize_ensembl_entrez.tsv.gz"),
            # 番茄
            ("番茄 Sol Genomics (SGN)", "https://solgenomics.net/ftp/loci/sgn_tomato_loci.txt", "sgn_tomato_loci.txt"),
            # 大豆
            ("大豆 SoyBase 审校性状表", "https://data.soybase.org/Glycine/max/gene_functions/glyma.traits.yml", "soybase_traits.yml"),
            ("大豆 SoyBase 参考文献库", "https://data.soybase.org/Glycine/max/gene_functions/glyma.citations.txt", "soybase_citations.txt"),
            ("大豆 Wm82 同义编号映射", "https://data.soybase.org/Glycine/max/annotations/Wm82.gnm2.ann1.RVB6/glyma.Wm82.gnm2.ann1.RVB6.synonym.txt.gz", "soy_wm82a2_syn.txt.gz"),
        ]
        failed_sources: list[str] = []
        ok_count = 0
        try:
            with tempfile.TemporaryDirectory() as tmp:
                for idx, (lbl, url, fname) in enumerate(targets, start=1):
                    with self._lock:
                        self._sync_status = {"state": "running", "message": f"[{idx}/{len(targets)}] 正在同步 {lbl}…", "error": None}
                    out_fp = os.path.join(tmp, fname)
                    res = subprocess.run(
                        [curl_exe, "-fL", "--retry", "2", "--connect-timeout", "20", "--max-time", "90", "-sS", url, "-o", out_fp],
                        capture_output=True,
                        timeout=120,
                        creationflags=creationflags,
                    )
                    if res.returncode == 0 and os.path.isfile(out_fp) and os.path.getsize(out_fp) > 100:
                        ok_count += 1
                    else:
                        if os.path.isfile(out_fp):
                            try:
                                os.remove(out_fp)
                            except OSError:
                                pass
                        failed_sources.append(lbl)

                if ok_count == 0:
                    raise RuntimeError("所有官方数据源均未能连通，请检查网络环境或稍后重试。")

                with self._lock:
                    self._sync_status = {"state": "running", "message": "正在编译并热加载最新五物种克隆基因知识库…", "error": None}
                os.makedirs(self.user_kb_dir, exist_ok=True)
                tmp_out = self.live_kb_path + ".tmp"
                kb_data = build_kb_from_raw(tmp, tmp_out)
                preserved_species: list[str] = []
                if os.path.isfile(self.builtin_kb_path):
                    try:
                        with gzip.open(self.builtin_kb_path, "rt", encoding="utf-8") as bfh:
                            builtin_kb = json.load(bfh)
                        new_genes = list(kb_data.get("genes") or [])
                        by_sp_new: dict[str, list[dict[str, Any]]] = {}
                        for g in new_genes:
                            sp = str(g.get("sp") or "").strip().lower()
                            by_sp_new.setdefault(sp, []).append(g)
                        by_sp_old: dict[str, list[dict[str, Any]]] = {}
                        for g in (builtin_kb.get("genes") or []):
                            sp = str(g.get("sp") or "").strip().lower()
                            by_sp_old.setdefault(sp, []).append(g)
                        merged_genes = list(new_genes)
                        for sp, old_list in by_sp_old.items():
                            new_list = by_sp_new.get(sp, [])
                            if len(old_list) >= 20 and len(new_list) < max(50, int(len(old_list) * 0.5)):
                                existing_ids = {str(x.get("id") or "").upper() for x in new_list}
                                for og in old_list:
                                    if str(og.get("id") or "").upper() not in existing_ids:
                                        merged_genes.append(og)
                                preserved_species.append(sp)
                        if preserved_species:
                            from collections import Counter as _Counter
                            kb_data["genes"] = merged_genes
                            kb_data["total_genes"] = len(merged_genes)
                            kb_data["species_counts"] = dict(_Counter(str(g.get("sp") or "rice") for g in merged_genes))
                            cat_c: _Counter = _Counter()
                            for g in merged_genes:
                                for c in (g.get("c") or []):
                                    cat_c[c] += 1
                            kb_data["category_counts"] = dict(cat_c)
                            merged_rap = dict(builtin_kb.get("rap_to_msu") or {})
                            merged_rap.update(kb_data.get("rap_to_msu") or {})
                            kb_data["rap_to_msu"] = merged_rap
                            with gzip.open(tmp_out, "wt", encoding="utf-8") as wfh:
                                json.dump(kb_data, wfh, ensure_ascii=False, separators=(",", ":"))
                    except Exception:
                        pass
                if kb_data.get("total_genes", 0) < 5000:
                    raise RuntimeError("同步后编译基因数异常偏少，已自动保留原离线知识库。")
                os.replace(tmp_out, self.live_kb_path)

            warn_tail = f"（{len(failed_sources)} 项镜像超时已跳过）" if failed_sources else ""
            if preserved_species:
                warn_tail += f"，已自动保留内置 {', '.join(preserved_species)} 数据"
            with self._lock:
                self._reload_unlocked()
                self._syncing = False
                self._sync_status = {
                    "state": "done",
                    "message": f"在线同步完成（{kb_data.get('version')}），已收录 {kb_data.get('total_genes', 0):,} 个五大物种克隆/经典基因{warn_tail}！",
                    "error": None,
                }
        except Exception as exc:
            with self._lock:
                self._syncing = False
                self._sync_status = {"state": "error", "message": f"在线同步失败：{exc}", "error": str(exc)}


# ==================== 基因型-表型关联计算、打分、可视化与导出 ====================

def _score_correlation(
    impact: str,
    mode: str,
    genetic_ctx: dict[str, Any],
    match_type: str,
    sources: list[str],
) -> tuple[int, str, str]:
    """计算透明可解释的基因型-表型综合关联分（0–100）与 S/A/B/C 分级。"""
    imp = (impact or "MODIFIER").upper()
    s_imp = IMPACT_SCORE.get(imp, 5)
    reasons: list[str] = []

    if imp == "HIGH":
        reasons.append("HIGH 级破坏性突变")
    elif imp == "MODERATE":
        reasons.append("MODERATE 错义/框内变异")
    elif imp == "LOW":
        reasons.append("LOW 同义/剪接区变异")
    else:
        reasons.append("非编码/调控区变异")

    # 2. 遗传学信号得分 (0–30)
    if mode == "compare":
        dt = genetic_ctx.get("diff_type") or ""
        zyg = genetic_ctx.get("mat_zyg") or ""
        if dt in ("hom_novel", "het_to_hom") or zyg == "hom":
            s_gen = 30
            reasons.append("纯合突变基因型")
        elif dt == "alt_switch":
            s_gen = 22
            reasons.append("多等位基因型切换")
        elif dt == "het_novel" or zyg == "het":
            s_gen = 16
            reasons.append("杂合新突变")
        else:
            s_gen = 8
            reasons.append("对照差异位点")
    else:
        sig = str(genetic_ctx.get("significance") or "").lower()
        idx_val = genetic_ctx.get("snp_index")
        if "99" in sig:
            s_gen = 30
            reasons.append("BSA p99 极显著峰区")
        elif "95" in sig:
            s_gen = 22
            reasons.append("BSA p95 显著峰区")
        elif idx_val is not None and abs(float(idx_val)) >= 0.75:
            s_gen = 16
            reasons.append(f"高 SNP-index ({idx_val})")
        else:
            s_gen = 10
            reasons.append("BSA 候选变异")

    # 3. 克隆基因数据库实证得分 (0–30)
    src_set = set(sources)
    real_dbs = [s for s in sources if s != "GFF3注释推断"]
    has_verified = any(s in VERIFIED_CLONED_SOURCES for s in src_set)
    has_custom = any(s not in BUILTIN_SOURCES and s != "GFF3注释推断" for s in src_set)

    if len(real_dbs) >= 2 and (has_verified or has_custom):
        s_db = 30
        reasons.append("双权威克隆库实证")
    elif has_verified or has_custom:
        s_db = 26
        reasons.append("权威克隆/功能基因库实证")
    elif match_type == "oryzabase_trait":
        s_db = 20
        reasons.append("Oryzabase 性状基因库匹配")
    else:
        s_db = 10
        reasons.append("GFF3 功能注释推断")

    total = min(100, s_imp + s_gen + s_db)
    # 生物学合理性约束：同义突变 (LOW) 与非编码区 (MODIFIER) 不直接改变蛋白序列，评级上限分别设为 B/C 级
    if imp == "LOW":
        total = min(total, 55)
    elif imp == "MODIFIER":
        total = min(total, 45)

    if total >= 85:
        tier = "S"
    elif total >= 65:
        tier = "A"
    elif total >= 40:
        tier = "B"
    else:
        tier = "C"

    return total, tier, " + ".join(reasons)


def _load_variants_for_phenotype(out_dir: str, mode: str) -> list[dict[str, Any]]:
    """统一读取 Compare 或 MutMap / MutMap+ 任务产出变异，标准化为一致记录结构。"""
    records: list[dict[str, Any]] = []
    if mode == "compare":
        vpath = os.path.join(out_dir, "compare", "differential_variants.json")
        if not os.path.isfile(vpath):
            return []
        with open(vpath, "r", encoding="utf-8") as fh:
            raw_list = json.load(fh)
        for v in raw_list:
            wt_dp = v.get("wt_dp")
            mat_dp = v.get("mat_dp")
            mat_af = v.get("mat_af")
            geno_txt = f"WT {v.get('wt_gt', '0/0')} → 材料 {v.get('mat_gt', './.')}"
            if mat_dp not in ("", None):
                geno_txt += f" ({mat_dp}×"
                if mat_af not in ("", None):
                    geno_txt += f", AF {float(mat_af) * 100:.0f}%"
                geno_txt += ")"
            records.append({
                "chrom": v.get("chrom", ""),
                "pos": int(v.get("pos", 0)),
                "ref": v.get("ref", ""),
                "alt": v.get("alt", ""),
                "var_type": v.get("var_type", "SNP"),
                "impact": (v.get("impact") or "MODIFIER").upper(),
                "effect": v.get("effect", ""),
                "effect_zh": v.get("effect_zh") or v.get("effect", ""),
                "gene_id": v.get("gene_id", ""),
                "gene_name": v.get("gene_name", ""),
                "hgvs_c": v.get("hgvs_c", ""),
                "hgvs_p": v.get("hgvs_p", ""),
                "gene_desc": v.get("gene_desc", ""),
                "genotype_summary": geno_txt,
                "genetic_tag": v.get("diff_label") or v.get("diff_type") or "",
                "genetic_ctx": {
                    "diff_type": v.get("diff_type", ""),
                    "mat_zyg": v.get("mat_zyg", ""),
                    "wt_gt": v.get("wt_gt", ""),
                    "mat_gt": v.get("mat_gt", ""),
                    "wt_dp": wt_dp,
                    "mat_dp": mat_dp,
                    "mat_af": mat_af,
                },
            })
        return records

    # MutMap / MutMap+ 模式：优先读取 candidate_variants.tsv，并补充 chrom_snp_index_sites.json 中全部带基因注释的位点
    seen_keys: set[tuple[str, int, str, str]] = set()
    cand_tsv = os.path.join(out_dir, "candidates", "candidate_variants.tsv")
    if os.path.isfile(cand_tsv):
        with open(cand_tsv, "r", encoding="utf-8", errors="replace") as fh:
            for row in csv.DictReader(fh, delimiter="\t"):
                chrom = row.get("CHROM") or row.get("chrom") or ""
                pos = int(float(row.get("POSI") or row.get("POS") or 0))
                ref = row.get("REF") or ""
                alt = row.get("ALT") or ""
                sig = row.get("SIGNIFICANCE") or row.get("significance") or ""
                idx_s = row.get("SNPINDEX") or row.get("SNP_INDEX") or row.get("DELTA_SNP_INDEX") or row.get("snp_index") or ""
                idx_val = None
                try:
                    idx_val = round(float(idx_s), 3) if idx_s not in ("", ".") else None
                except ValueError:
                    idx_val = None
                dp_s = row.get("DEPTH") or row.get("DP") or ""
                geno_txt = f"SNP-index {idx_val}" if idx_val is not None else "BSA 候选位点"
                if dp_s:
                    geno_txt += f" · DP {dp_s}×"
                gid = row.get("GENE_ID") or row.get("GENE") or ""
                gname = row.get("GENE") or gid
                k = (chrom, pos, ref, alt)
                seen_keys.add(k)
                records.append({
                    "chrom": chrom,
                    "pos": pos,
                    "ref": ref,
                    "alt": alt,
                    "var_type": "SNP" if len(ref) == 1 and len(alt) == 1 else "INDEL",
                    "impact": (row.get("IMPACT") or row.get("impact") or "MODIFIER").upper(),
                    "effect": row.get("EFFECT") or row.get("effect") or "",
                    "effect_zh": row.get("EFFECT") or row.get("effect") or "",
                    "gene_id": gid,
                    "gene_name": gname,
                    "hgvs_c": row.get("HGVS_C") or "",
                    "hgvs_p": row.get("HGVS_P") or "",
                    "gene_desc": "",
                    "genotype_summary": geno_txt,
                    "genetic_tag": sig or "BSA 显著区",
                    "genetic_ctx": {
                        "significance": sig,
                        "snp_index": idx_val,
                    },
                })

    # 若 candidate_variants 较少，补充全基因组 chrom_snp_index_sites.json 中命中基因的位点
    sites_json = os.path.join(out_dir, "tables", "chrom_snp_index_sites.json")
    if os.path.isfile(sites_json):
        try:
            with open(sites_json, "r", encoding="utf-8") as fh:
                sites = json.load(fh)
            for s in sites:
                gene = (s.get("gene") or "").strip()
                if not gene:
                    continue
                k = (s.get("chrom", ""), int(s.get("pos", 0)), s.get("ref", ""), s.get("alt", ""))
                if k in seen_keys:
                    continue
                seen_keys.add(k)
                idx_val = s.get("snp_index")
                sig = s.get("sig") or ""
                records.append({
                    "chrom": s.get("chrom", ""),
                    "pos": int(s.get("pos", 0)),
                    "ref": s.get("ref", ""),
                    "alt": s.get("alt", ""),
                    "var_type": s.get("var_type") or ("SNP" if len(s.get("ref", "")) == 1 and len(s.get("alt", "")) == 1 else "INDEL"),
                    "impact": (s.get("impact") or "MODIFIER").upper(),
                    "effect": s.get("effect") or "",
                    "effect_zh": s.get("effect") or "",
                    "gene_id": gene,
                    "gene_name": gene,
                    "hgvs_c": "",
                    "hgvs_p": "",
                    "gene_desc": "",
                    "genotype_summary": f"SNP-index {idx_val} · DP {s.get('depth', '—')}×",
                    "genetic_tag": sig or "全基因组位点",
                    "genetic_ctx": {
                        "significance": sig,
                        "snp_index": idx_val,
                    },
                })
        except Exception:
            pass

    return records


def _generate_phenotype_plot(
    out_dir: str,
    trait_overview: list[dict[str, Any]],
    cloned_gene_summary: list[dict[str, Any]],
    out_format: str = "png",
    dpi: int = 300,
) -> Optional[str]:
    """生成 200 DPI Apple 出版级基因型-表型总览双联图。"""
    if not trait_overview and not cloned_gene_summary:
        return None
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np

    plt.rcParams.update({
        "font.family": "sans-serif",
        "font.sans-serif": ["PingFang SC", "Hiragino Sans GB", "STHeiti", "Arial Unicode MS", "Segoe UI", "Microsoft YaHei", "DejaVu Sans", "Arial"],
        "axes.edgecolor": "#CBD5E1",
        "axes.linewidth": 0.85,
        "axes.grid": True,
        "grid.color": "#E2E8F0",
        "grid.linestyle": "--",
        "grid.linewidth": 0.65,
        "axes.axisbelow": True,
        "xtick.color": "#334155",
        "ytick.color": "#334155",
        "text.color": "#0F172A",
        "pdf.fonttype": 42,
        "svg.fonttype": "none",
    })

    plots_dir = os.path.join(out_dir, "plots")
    os.makedirs(plots_dir, exist_ok=True)
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12.6, 5.0))
    fig.patch.set_facecolor("#FFFFFF")

    # 左图：农艺表型大类命中的克隆基因数 vs S/A 高优先级基因数
    active_traits = [t for t in trait_overview if t["n_genes"] > 0][:10]
    if active_traits:
        y = np.arange(len(active_traits))
        labels = [t["label_en"] for t in reversed(active_traits)]
        g_tot = np.array([t["n_genes"] for t in reversed(active_traits)], dtype=float)
        g_sa = np.array([t["n_sa_genes"] for t in reversed(active_traits)], dtype=float)
        ax1.barh(y, g_tot, height=0.56, color="#0F6D7A", alpha=0.85, label="All Linked Genes")
        ax1.barh(y, g_sa, height=0.56, color="#FF3B30", alpha=0.92, label="S/A High-Priority Cloned")
        for yi, tv, sv in zip(y, g_tot, g_sa):
            txt = f"{int(tv)} ({int(sv)} S/A)" if sv > 0 else f"{int(tv)}"
            ax1.text(tv + max(1.0, float(np.max(g_tot))) * 0.025, yi, txt, va="center", ha="left", fontsize=8.5, color="#334155")
        ax1.set_yticks(y)
        ax1.set_yticklabels(labels, fontsize=8.8)
        ax1.set_xlim(0, max(1.0, float(np.max(g_tot)) * 1.28))
        ax1.set_xlabel("Linked Functional Genes", fontsize=9.5)
        ax1.legend(frameon=True, facecolor="#FFFFFF", edgecolor="#E2E8F0", fontsize=8.3, loc="lower right")
    else:
        ax1.text(0.5, 0.5, "No matched trait categories", ha="center", va="center", color="#64748B")
    ax1.set_title("Agronomic Trait Enrichment of Mutated Genes", fontsize=11.8, fontweight="bold", pad=10, loc="left")
    ax1.spines["top"].set_visible(False)
    ax1.spines["right"].set_visible(False)

    # 右图：Top 12 基因型-表型关联靶点综合评分榜（按等级着色）
    top_g = cloned_gene_summary[:12]
    if top_g:
        y2 = np.arange(len(top_g))
        g_labels = [f"{g['symbol']} ({g['max_impact']})" for g in reversed(top_g)]
        scores = [g["best_score"] for g in reversed(top_g)]
        tier_colors = {"S": "#FF3B30", "A": "#FF9500", "B": "#007AFF", "C": "#94A3B8"}
        cols = [tier_colors.get(g["best_tier"], "#94A3B8") for g in reversed(top_g)]
        ax2.barh(y2, scores, height=0.56, color=cols, alpha=0.92)
        for yi, sc, g in zip(y2, scores, reversed(top_g)):
            ax2.text(sc + 1.5, yi, f"{sc} [{g['best_tier']}]", va="center", ha="left", fontsize=8.5, fontweight="bold", color="#334155")
        ax2.set_yticks(y2)
        ax2.set_yticklabels(g_labels, fontsize=8.8)
        ax2.set_xlim(0, 115)
        ax2.set_xlabel("Genotype-Phenotype Correlation Score (0-100)", fontsize=9.5)
    else:
        ax2.text(0.5, 0.5, "No linked cloned genes", ha="center", va="center", color="#64748B")
    ax2.set_title("Top Ranked Genotype-Phenotype Cloned Targets", fontsize=11.8, fontweight="bold", pad=10, loc="left")
    ax2.spines["top"].set_visible(False)
    ax2.spines["right"].set_visible(False)

    fig.tight_layout(pad=1.8)
    out_img = os.path.join(plots_dir, f"genotype_phenotype_overview.{out_format}")
    fig.savefig(out_img, dpi=dpi, facecolor="#FFFFFF")
    plt.close(fig)
    return out_img


def _infer_species_from_path_hint(path_text: str) -> str:
    """根据参考基因组或 GFF3 文件名关键词辅助推断目标物种。"""
    low = (path_text or "").lower()
    if not low:
        return ""
    rules = (
        ("arabidopsis", ("arabidopsis", "tair10", "tair", "araport")),
        ("maize", ("maize", "zea_mays", "zm-b73", "b73", "nam-5")),
        ("tomato", ("tomato", "solanum_lycopersicum", "sl3.0", "sl3_", "itag")),
        ("soybean", ("soybean", "glycine_max", "wm82", "w82", "soyzh13")),
        ("rice", ("oryza", "rice", "nip_msu", "nip_rap", "nipponbare", "msu7", "rapdb", "r498", "mh63", "zs97", "zh11", "9311", "93-11")),
    )
    for sp, kws in rules:
        if any(kw in low for kw in kws):
            return sp
    return ""


def _infer_run_species(out_dir: str, variants: list[dict[str, Any]]) -> str:
    """结合任务变异基因编号分布与参考基因组/GFF3 文件名推断当前分析所属物种，防止跨物种短符号串台。"""
    sp_votes: Counter = Counter()
    for v in variants:
        sp = _infer_species_from_id(v.get("gene_id") or "") or _infer_species_from_id(v.get("gene_name") or "")
        if sp:
            sp_votes[sp] += 1
    if sp_votes:
        top_sp, top_cnt = sp_votes.most_common(1)[0]
        total_votes = sum(sp_votes.values())
        if len(sp_votes) == 1 or (top_cnt / total_votes) >= 0.6:
            return top_sp

    for meta_rel in ("summary.json", os.path.join("compare", "compare_summary.json")):
        mp = os.path.join(out_dir, meta_rel)
        if not os.path.isfile(mp):
            continue
        try:
            with open(mp, "r", encoding="utf-8") as fh:
                meta = json.load(fh)
            params = meta.get("parameters") or meta
            for key in ("gff", "gff_path", "ref", "ref_path", "genome", "species"):
                val = params.get(key)
                if isinstance(val, str) and val.strip():
                    sp = _infer_species_from_path_hint(val)
                    if sp:
                        return sp
        except Exception:
            pass
    return ""


def _extract_embedded_rice_orthologs(text: str) -> tuple[str, str]:
    """从 GFF3 Note / 注释表文本中提取嵌套的 MSU (LOC_Os...) 或 RAP-DB (Os01g...) 同源基因编号。"""
    s = (text or "").strip()
    if not s:
        return "", ""
    msu_m = _EMBEDDED_MSU_RE.search(s)
    msu_u = msu_m.group(1).upper() if msu_m else ""
    rap_m = _EMBEDDED_RAP_RE.search(s)
    rap_u = f"{rap_m.group(1).upper()}G{rap_m.group(2)}" if rap_m else ""
    return msu_u, rap_u


def _load_run_ortholog_map(out_dir: str) -> dict[str, tuple[str, str]]:
    """从任务参考基因组的同目录 MSU/RAP 同源注释表及 GFF3 属性中加载跨品种编号映射。"""
    from urllib.parse import unquote
    from app.vcf_utils import open_text_auto

    ortholog_map: dict[str, tuple[str, str]] = {}
    gff_candidates: list[str] = []
    dir_candidates: list[str] = []

    job_dir = os.path.dirname(os.path.abspath(out_dir))
    payload_p = os.path.join(job_dir, "payload.json")
    if os.path.isfile(payload_p):
        try:
            with open(payload_p, encoding="utf-8") as fh:
                cfg = (json.load(fh).get("config") or {})
            for key in ("gff_path", "ref_path", "ref_genome_path"):
                val = str(cfg.get(key) or "").strip()
                if val:
                    if key == "gff_path" and os.path.isfile(val):
                        gff_candidates.append(val)
                    parent = os.path.dirname(val)
                    if os.path.isdir(parent) and parent not in dir_candidates:
                        dir_candidates.append(parent)
        except Exception:
            pass

    sum_p = os.path.join(out_dir, "summary.json")
    if os.path.isfile(sum_p):
        try:
            sd = json.load(open(sum_p, encoding="utf-8"))
            params = sd.get("params") or {}
            for key in ("gff", "gff_path", "ref", "ref_path"):
                val = str(params.get(key) or "").strip()
                if val:
                    if "gff" in key and os.path.isfile(val) and val not in gff_candidates:
                        gff_candidates.append(val)
                    parent = os.path.dirname(val)
                    if os.path.isdir(parent) and parent not in dir_candidates:
                        dir_candidates.append(parent)
        except Exception:
            pass

    def _register(gid: str, ortho_id: str, desc: str) -> None:
        g = (gid or "").strip().upper()
        if not g or not ortho_id:
            return
        ortholog_map.setdefault(g, (ortho_id, desc))
        base = g.split(".", 1)[0]
        if base and base != g:
            ortholog_map.setdefault(base, (ortho_id, desc))

    for d in dir_candidates:
        try:
            entries = sorted(os.listdir(d))
        except OSError:
            continue
        for fn in entries:
            low = fn.lower()
            if not low.endswith((".anno", ".tsv", ".txt", ".tab", ".csv")):
                continue
            if not any(tok in low for tok in ("msu", "rap", "ortholog", "ortho", ".anno")):
                continue
            fp = os.path.join(d, fn)
            try:
                if not os.path.isfile(fp) or os.path.getsize(fp) > 50 * 1024 * 1024:
                    continue
                with open(fp, "r", encoding="utf-8", errors="ignore") as fh:
                    for raw in fh:
                        line = raw.strip()
                        if not line or line.startswith("#"):
                            continue
                        cols = line.split("\t") if "\t" in line else line.split(",")
                        if len(cols) < 2:
                            continue
                        gid = cols[0].strip()
                        rest = " ".join(c.strip() for c in cols[1:] if c.strip() and c.strip() != ".")
                        if not gid or not rest:
                            continue
                        msu_u, rap_u = _extract_embedded_rice_orthologs(rest)
                        oid = msu_u or rap_u
                        if oid:
                            _register(gid, oid, rest[:200])
            except Exception:
                continue

    for gff_p in gff_candidates[:1]:
        try:
            with open_text_auto(gff_p, "rt") as fh:
                for raw in fh:
                    if not raw or raw[0] == "#" or "\tgene\t" not in raw:
                        continue
                    cols = raw.rstrip("\r\n").split("\t")
                    if len(cols) < 9 or cols[2] != "gene":
                        continue
                    attr_dec = unquote(cols[8])
                    msu_u, rap_u = _extract_embedded_rice_orthologs(attr_dec)
                    oid = msu_u or rap_u
                    if not oid:
                        continue
                    gid = ""
                    gname = ""
                    for part in attr_dec.split(";"):
                        if "=" not in part:
                            continue
                        k, v = part.split("=", 1)
                        kl = k.strip().lower()
                        if kl == "id" and not gid:
                            gid = v.strip()
                        elif kl == "name" and not gname:
                            gname = v.strip()
                    if gid:
                        _register(gid, oid, "")
                    if gname and gname != gid:
                        _register(gname, oid, "")
        except Exception:
            continue

    return ortholog_map


def build_genotype_phenotype_analysis(
    out_dir: str,
    mode: str,
    kb: PhenotypeKnowledgeBase,
    out_format: str = "png",
    dpi: int = 300,
    stage_cb: Any = None,
) -> dict[str, Any]:
    """对任务变异位点执行克隆基因功能库关联，生成基因型-表型总览与相关性明细表。"""
    pheno_dir = os.path.join(out_dir, "phenotype")
    os.makedirs(pheno_dir, exist_ok=True)

    variants = _load_variants_for_phenotype(out_dir, mode)
    run_species = _infer_run_species(out_dir, variants)
    ortholog_map = _load_run_ortholog_map(out_dir) if run_species in ("rice", "") else {}
    if ortholog_map:
        print(
            f"[克隆库关联] 已加载品种同源编号映射 {len(ortholog_map):,} 条（支持 R498/93-11/ZH11/MH63 等跨编号关联 MSU/RAP 克隆库）",
            flush=True,
        )
    correlations: list[dict[str, Any]] = []
    gene_lookup_cache: dict[tuple[str, str, str, str], Optional[dict[str, Any]]] = {}

    total_v = len(variants)
    report_step = max(500, total_v // 15) if total_v >= 200 else max(total_v, 1)
    with kb.batch_session():
        for idx, v in enumerate(variants, 1):
            if idx % report_step == 0 or idx == total_v:
                print(f"[克隆库关联] 正在关联候选变异：{idx} / {total_v}", flush=True)
            gid = (v.get("gene_id") or "").strip()
            gname = (v.get("gene_name") or "").strip()
            gdesc = (v.get("gene_desc") or "").strip()
            if not gid and not gname:
                continue
            eff_desc = gdesc
            ortho_hit = None
            if ortholog_map:
                for probe in (gid.upper(), gid.split(".", 1)[0].upper(), gname.upper(), gname.split(".", 1)[0].upper()):
                    if probe and probe in ortholog_map:
                        ortho_hit = ortholog_map[probe]
                        break
            if not ortho_hit and run_species in ("rice", ""):
                from app.rice_ortholog_kb import lookup_rice_ortholog

                fb_oid, fb_odesc = lookup_rice_ortholog(gid, gname)
                if fb_oid:
                    ortho_hit = (fb_oid, fb_odesc)
            if ortho_hit:
                oid, odesc = ortho_hit
                if oid and oid.upper() not in eff_desc.upper():
                    eff_desc = f"{eff_desc} ({oid}) {odesc}".strip()
            ck = (gid, gname, eff_desc, run_species)
            if ck not in gene_lookup_cache:
                direct_hit = kb.lookup(gid, gname, eff_desc, preferred_species=run_species)
                if direct_hit is None and not ortho_hit:
                    try:
                        from app.protein_annotator import lookup_gene_ortholog

                        x_ortho = lookup_gene_ortholog(gid, gname)
                        if x_ortho and x_ortho.get("ortholog_id"):
                            x_oid = str(x_ortho["ortholog_id"])
                            x_sp = str(x_ortho.get("ortholog_species") or "")
                            x_pct = float(x_ortho.get("match_pct") or 0.0)
                            x_hit = kb.lookup(x_oid, "", "", preferred_species=x_sp)
                            if x_hit is not None:
                                direct_hit = {
                                    **x_hit,
                                    "match_source": "cross_species_ortholog",
                                    "ortholog_ref_id": x_oid,
                                    "ortholog_match_pct": x_pct,
                                    "phenotype_summary": f"[同源参考 {x_oid}] {x_hit.get('phenotype_summary') or ''}".strip(),
                                }
                    except Exception:
                        pass
                gene_lookup_cache[ck] = direct_hit
            hit = gene_lookup_cache[ck]
            if not hit:
                continue

            score, tier, evidence_note = _score_correlation(
                impact=v["impact"],
                mode=mode,
                genetic_ctx=v["genetic_ctx"],
                match_type=hit["match_type"],
                sources=hit["sources"],
            )

            correlations.append({
                "correlation_score": score,
                "correlation_tier": tier,
                "tier_label": TIER_LABELS[tier],
                "evidence_note": evidence_note,
                "chrom": v["chrom"],
                "pos": v["pos"],
                "ref": v["ref"],
                "alt": v["alt"],
                "var_type": v["var_type"],
                "genotype_summary": v["genotype_summary"],
                "genetic_tag": v["genetic_tag"],
                "impact": v["impact"],
                "effect": v["effect"],
                "effect_zh": v["effect_zh"],
                "hgvs_c": v["hgvs_c"],
                "hgvs_p": v["hgvs_p"],
                "gene_id": gid or gname,
                "locus_id": hit.get("locus_id") or gid or gname,
                "species": hit.get("species") or "rice",
                "species_zh": hit.get("species_zh") or _species_label_zh(hit.get("species") or "rice"),
                "species_en": _species_label_en(hit.get("species") or "rice"),
                "symbol": hit["symbol"],
                "aliases": ", ".join(hit["aliases"]),
                "msu_id": hit["msu_id"],
                "rap_id": hit["rap_id"],
                "match_type": hit["match_type"],
                "sources": hit["sources"],
                "sources_text": " + ".join(hit["sources"]),
                "trait_categories": hit["trait_categories"],
                "primary_category": hit["primary_category"],
                "primary_category_zh": hit["primary_category_zh"],
                "primary_category_en": TRAIT_CAT_MAP.get(hit["primary_category"], {}).get("label_en", "Other Cloned Genes"),
                "keywords": ", ".join(hit["keywords"]),
                "trait_class": hit["trait_class"],
                "phenotype_summary": hit["phenotype_summary"],
                "paper_title": hit["paper_title"],
                "external_links": hit["external_links"],
            })

    # 按相关性评分降序 -> 变异影响严重度 -> 染色体位置排序
    correlations.sort(
        key=lambda r: (
            -r["correlation_score"],
            TIER_ORDER.get(r["correlation_tier"], 9),
            IMPACT_RANK.get(r["impact"], 9),
            _chrom_sort_key(r["chrom"]),
            r["pos"],
        )
    )

    # 按基因去重汇总克隆基因表型总表
    by_gene: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in correlations:
        gkey = f"{r['species']}:{r['msu_id'] or r['rap_id'] or r['locus_id'] or r['gene_id'] or r['symbol']}"
        by_gene[gkey].append(r)

    cloned_gene_summary: list[dict[str, Any]] = []
    for gkey, rows in by_gene.items():
        top = rows[0]
        n_hi = sum(1 for x in rows if x["impact"] == "HIGH")
        n_md = sum(1 for x in rows if x["impact"] == "MODERATE")
        cloned_gene_summary.append({
            "gene_key": gkey,
            "gene_id": top["gene_id"],
            "locus_id": top["locus_id"],
            "species": top["species"],
            "species_zh": top["species_zh"],
            "species_en": top.get("species_en") or _species_label_en(top["species"]),
            "symbol": top["symbol"],
            "aliases": top["aliases"],
            "msu_id": top["msu_id"],
            "rap_id": top["rap_id"],
            "chrom": top["chrom"],
            "top_pos": top["pos"],
            "top_ref": top["ref"],
            "top_alt": top["alt"],
            "top_effect": top["effect"],
            "top_hgvs": top["hgvs_p"] or top["hgvs_c"] or f"{top['ref']}>{top['alt']}",
            "top_genotype": top["genotype_summary"],
            "max_impact": top["impact"],
            "best_score": top["correlation_score"],
            "best_tier": top["correlation_tier"],
            "tier_label": top["tier_label"],
            "evidence_note": top["evidence_note"],
            "match_type": top["match_type"],
            "sources": top["sources"],
            "sources_text": top["sources_text"],
            "trait_categories": top["trait_categories"],
            "primary_category": top["primary_category"],
            "primary_category_zh": top["primary_category_zh"],
            "primary_category_en": top.get("primary_category_en") or TRAIT_CAT_MAP.get(top["primary_category"], {}).get("label_en", "Other Cloned Genes"),
            "keywords": top["keywords"],
            "phenotype_summary": top["phenotype_summary"],
            "paper_title": top["paper_title"],
            "external_links": top["external_links"],
            "n_variants": len(rows),
            "n_high": n_hi,
            "n_moderate": n_md,
        })

    cloned_gene_summary.sort(
        key=lambda g: (-g["best_score"], -g["n_high"], -g["n_moderate"], _chrom_sort_key(g["chrom"]), g["top_pos"])
    )

    # 汇总 9+ 农艺表型大类富集统计
    cat_genes: dict[str, set[str]] = defaultdict(set)
    cat_sa_genes: dict[str, set[str]] = defaultdict(set)
    cat_vars: Counter = Counter()
    cat_high_mod: Counter = Counter()
    cat_symbols: dict[str, list[str]] = defaultdict(list)

    for g in cloned_gene_summary:
        for cid in g["trait_categories"]:
            cat_genes[cid].add(g["gene_key"])
            if g["best_tier"] in ("S", "A"):
                cat_sa_genes[cid].add(g["gene_key"])
            if g["symbol"] not in cat_symbols[cid] and len(cat_symbols[cid]) < 6:
                cat_symbols[cid].append(g["symbol"])

    for r in correlations:
        for cid in r["trait_categories"]:
            cat_vars[cid] += 1
            if r["impact"] in ("HIGH", "MODERATE"):
                cat_high_mod[cid] += 1

    trait_overview: list[dict[str, Any]] = []
    for cat in TRAIT_CATEGORIES:
        cid = cat["id"]
        ng = len(cat_genes.get(cid, set()))
        nsa = len(cat_sa_genes.get(cid, set()))
        nv = int(cat_vars.get(cid, 0))
        nhm = int(cat_high_mod.get(cid, 0))
        trait_overview.append({
            "cat_id": cid,
            "label_zh": cat["label_zh"],
            "label_en": cat["label_en"],
            "n_genes": ng,
            "n_sa_genes": nsa,
            "n_variants": nv,
            "n_high_mod": nhm,
            "top_symbols": cat_symbols.get(cid, []),
        })
    trait_overview.sort(key=lambda t: (-t["n_sa_genes"], -t["n_genes"], -t["n_variants"]))

    # 统计表型总览 KPI
    tier_cnt = Counter(r["correlation_tier"] for r in correlations)
    cloned_only_genes = [g for g in cloned_gene_summary if g["match_type"] in ("cloned_verified", "oryzabase_trait")]
    sa_genes = [g for g in cloned_gene_summary if g["best_tier"] in ("S", "A")]
    top_cand = cloned_gene_summary[0] if cloned_gene_summary else None

    if callable(stage_cb):
        stage_cb("phenotype_plot", "正在生成基因型-表型统计表与 200 DPI 总览图...")

    # 导出 Excel 友好 UTF-8 BOM CSV 文件
    corr_headers = [
        "correlation_tier", "correlation_score", "evidence_note",
        "species_zh", "species_en", "symbol", "locus_id", "msu_id", "rap_id", "gene_id",
        "primary_category_zh", "primary_category_en", "keywords", "phenotype_summary", "paper_title", "sources_text",
        "chrom", "pos", "ref", "alt", "var_type", "genotype_summary", "genetic_tag",
        "impact", "effect", "effect_zh", "hgvs_c", "hgvs_p",
    ]
    gene_headers = [
        "best_tier", "best_score", "species_zh", "species_en", "symbol", "aliases", "locus_id", "msu_id", "rap_id", "gene_id",
        "primary_category_zh", "primary_category_en", "keywords", "phenotype_summary", "paper_title", "sources_text",
        "chrom", "top_pos", "max_impact", "top_effect", "top_hgvs", "top_genotype",
        "n_variants", "n_high", "n_moderate", "evidence_note",
    ]

    corr_csv_rel = "phenotype/genotype_phenotype_correlations.csv"
    gene_csv_rel = "phenotype/cloned_gene_phenotype_summary.csv"

    with open(os.path.join(out_dir, corr_csv_rel), "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=corr_headers, extrasaction="ignore")
        w.writeheader()
        for r in correlations:
            w.writerow(r)

    with open(os.path.join(out_dir, gene_csv_rel), "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=gene_headers, extrasaction="ignore")
        w.writeheader()
        for g in cloned_gene_summary:
            w.writerow(g)

    # 保存完整相关性明细供后端毫秒级分页查询
    corr_json_path = os.path.join(pheno_dir, "correlations.json")
    with open(corr_json_path, "w", encoding="utf-8") as fh:
        json.dump(correlations, fh, ensure_ascii=False)
    try:
        st_c = os.stat(corr_json_path)
        if len(correlations) >= 2000 or st_c.st_size >= CORR_SQLITE_THRESHOLD_BYTES:
            _write_correlations_sqlite(
                os.path.join(pheno_dir, "correlations.sqlite3"),
                iter(correlations),
                f"v2:{st_c.st_size}:{st_c.st_mtime_ns}",
            )
    except Exception:
        pass

    # 生成 200 DPI 基因型-表型统计图
    plot_rel = None
    try:
        img_path = _generate_phenotype_plot(out_dir, trait_overview, cloned_gene_summary, out_format=out_format, dpi=dpi)
        if img_path and os.path.isfile(img_path):
            plot_rel = os.path.relpath(img_path, out_dir).replace("\\", "/")
    except Exception as exc:
        print(f"[基因型-表型绘图] 非致命警告：{exc}", flush=True)

    kb_stat = kb.get_status()
    chroms_present = sorted({r["chrom"] for r in correlations if r.get("chrom")}, key=_chrom_sort_key)

    summary_payload = {
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "mode": mode,
        "detected_species": run_species,
        "kb_version": kb_stat.get("version"),
        "kb_origin": kb_stat.get("origin"),
        "kb_total_genes": kb_stat.get("total_indexed_genes", 0),
        "kb_custom_count": kb_stat.get("custom_genes_count", 0),
        "kb_species_breakdown": kb_stat.get("species_breakdown", []),
        "kpi": {
            "n_input_variants": len(variants),
            "n_correlated_variants": len(correlations),
            "n_cloned_variants": sum(1 for r in correlations if r["match_type"] in ("cloned_verified", "oryzabase_trait")),
            "n_linked_genes": len(cloned_gene_summary),
            "n_cloned_genes": len(cloned_only_genes),
            "n_sa_genes": len(sa_genes),
            "n_s_tier": int(tier_cnt.get("S", 0)),
            "n_a_tier": int(tier_cnt.get("A", 0)),
            "n_b_tier": int(tier_cnt.get("B", 0)),
            "n_c_tier": int(tier_cnt.get("C", 0)),
            "n_trait_categories_hit": sum(1 for t in trait_overview if t["n_genes"] > 0),
        },
        "top_candidate": top_cand,
        "top_highlights": cloned_gene_summary[:6],
        "trait_overview": trait_overview,
        "chroms": chroms_present,
        "corr_csv_rel": corr_csv_rel,
        "gene_csv_rel": gene_csv_rel,
        "plot_rel": plot_rel,
    }

    with open(os.path.join(pheno_dir, "phenotype_summary.json"), "w", encoding="utf-8") as fh:
        json.dump(summary_payload, fh, ensure_ascii=False, indent=2)

    return summary_payload


def load_or_build_phenotype_analysis(out_dir: str, mode: str, kb: PhenotypeKnowledgeBase) -> Optional[dict[str, Any]]:
    summary_path = os.path.join(out_dir, "phenotype", "phenotype_summary.json")
    if os.path.isfile(summary_path):
        try:
            with open(summary_path, "r", encoding="utf-8") as fh:
                return json.load(fh)
        except Exception:
            pass
    try:
        return build_genotype_phenotype_analysis(out_dir=out_dir, mode=mode, kb=kb)
    except Exception:
        return None


def _corr_search_blob(r: dict[str, Any]) -> str:
    aliases = r.get("aliases")
    alias_str = " ".join(str(x) for x in aliases) if isinstance(aliases, list) else str(aliases or "")
    kws = r.get("keywords")
    kw_str = " ".join(str(x) for x in kws) if isinstance(kws, list) else str(kws or "")
    gid = str(r.get("gene_id") or "")
    gid_base = re.sub(r"\.\d+$", "", gid)
    return " ".join([
        str(r.get("symbol") or ""),
        alias_str,
        str(r.get("full_name") or ""),
        gid,
        gid_base if gid_base != gid else "",
        str(r.get("locus_id") or ""),
        str(r.get("msu_id") or ""),
        str(r.get("rap_id") or ""),
        str(r.get("ortholog_id") or r.get("ortholog_ref_id") or ""),
        str(r.get("species_zh") or ""),
        str(r.get("species_en") or ""),
        str(r.get("sources_text") or ""),
        str(r.get("primary_category_zh") or ""),
        str(r.get("primary_category_en") or ""),
        str(r.get("trait_class") or ""),
        kw_str,
        str(r.get("phenotype_summary") or ""),
        str(r.get("paper_title") or ""),
        str(r.get("effect") or ""),
        str(r.get("effect_zh") or ""),
        str(r.get("hgvs_p") or ""),
        str(r.get("chrom") or ""),
    ]).lower()


def _iter_filtered_correlations(
    rows: list[dict[str, Any]],
    tier: str = "ALL",
    trait_cat: str = "ALL",
    source_scope: str = "ALL",
    impact: str = "ALL",
    chrom: str = "ALL",
    search: str = "",
    species: str = "ALL",
):
    t = (tier or "ALL").upper()
    tc = trait_cat or "ALL"
    if tc == "leaf_pigment":
        tc = "leaf_chloroplast"
    ss = source_scope or "ALL"
    imp = (impact or "ALL").upper()
    sp = (species or "ALL").lower()
    kw = (search or "").strip().lower()

    for r in rows:
        if t == "SA":
            if r.get("correlation_tier") not in ("S", "A"):
                continue
        elif t in ("S", "A", "B", "C"):
            if r.get("correlation_tier") != t:
                continue
        if tc != "ALL":
            r_cats = r.get("trait_categories") or []
            if tc == "stress":
                if not any("stress" in str(c).lower() for c in r_cats):
                    continue
            elif tc not in r_cats:
                continue
        if sp != "all" and (r.get("species") or "").lower() != sp:
            continue

        r_srcs = r.get("sources") or []
        if ss == "cloned_only" and r.get("match_type") not in ("cloned_verified", "oryzabase_trait"):
            continue
        elif ss == "funrice" and "FunRiceGenes" not in r_srcs:
            continue
        elif ss == "oryzabase" and "Oryzabase" not in r_srcs:
            continue
        elif ss == "tair" and "TAIR/Araport11" not in r_srcs:
            continue
        elif ss == "maizegdb" and not any(x in r_srcs for x in ("MaizeGDB", "NCBI Maize")):
            continue
        elif ss == "sgn" and "SGN Tomato" not in r_srcs:
            continue
        elif ss == "soybase" and "SoyBase" not in r_srcs:
            continue
        elif ss == "custom" and not any(s not in BUILTIN_SOURCES and s != "GFF3注释推断" for s in r_srcs):
            continue

        if imp == "CODING":
            if r.get("impact") not in ("HIGH", "MODERATE"):
                continue
        elif imp in ("HIGH", "MODERATE", "LOW", "MODIFIER"):
            if r.get("impact") != imp:
                continue
        if chrom and chrom != "ALL" and r.get("chrom") != chrom:
            continue
        if kw and kw not in _corr_search_blob(r):
            continue
        yield r


from app.result_cache import load_json
from app.result_export import csv_chunks

CORR_SQLITE_THRESHOLD_BYTES = 8 * 1024 * 1024
_CORR_SQLITE_LOCKS: dict[str, threading.Lock] = {}
_CORR_SQLITE_LOCK_GUARD = threading.Lock()


def _get_corr_sqlite_lock(db_path: str) -> threading.Lock:
    key = os.path.abspath(db_path)
    with _CORR_SQLITE_LOCK_GUARD:
        lk = _CORR_SQLITE_LOCKS.get(key)
        if lk is None:
            lk = threading.Lock()
            _CORR_SQLITE_LOCKS[key] = lk
        return lk


def _chrom_sort_str(chrom: str) -> str:
    return "".join(
        f"0{int(p):012d}" if p.isdigit() else f"1{p.lower()}"
        for p in _NATURAL_RE.split(str(chrom or ""))
    )


def _iter_json_array_objects(path: str, chunk_size: int = 262144):
    """Stream top-level objects from a JSON array file in constant memory."""
    from app.json_stream import iter_json_array_objects

    yield from iter_json_array_objects(path, chunk_size=chunk_size)


def _write_correlations_sqlite(db_path: str, rows_iter, src_sig: str) -> int:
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
            """CREATE TABLE correlations (
                id INTEGER PRIMARY KEY,
                tier TEXT,
                score REAL,
                impact TEXT,
                impact_rank INTEGER,
                chrom TEXT,
                chrom_ord TEXT,
                pos INTEGER,
                match_type TEXT,
                species_low TEXT,
                trait_cats TEXT,
                sources_pipe TEXT,
                has_custom INTEGER,
                search_blob TEXT,
                raw_json TEXT
            )"""
        )
        conn.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, val TEXT)")

        batch: list[tuple[Any, ...]] = []
        for idx, r in enumerate(rows_iter):
            tier = str(r.get("correlation_tier") or "")
            try:
                score = float(r.get("correlation_score") or 0)
            except (TypeError, ValueError):
                score = 0.0
            imp = str(r.get("impact") or "")
            chrom = str(r.get("chrom") or "")
            try:
                pos = int(r.get("pos") or 0)
            except (TypeError, ValueError):
                pos = 0
            srcs = r.get("sources") or []
            cats = r.get("trait_categories") or []
            has_custom = 1 if any(s not in BUILTIN_SOURCES and s != "GFF3注释推断" for s in srcs) else 0
            search_blob = _corr_search_blob(r)
            batch.append((
                idx,
                tier,
                score,
                imp,
                IMPACT_RANK.get(imp, 9),
                chrom,
                _chrom_sort_str(chrom),
                pos,
                str(r.get("match_type") or ""),
                str(r.get("species") or "").lower(),
                f"|{'|'.join(str(x) for x in cats)}|",
                f"|{'|'.join(str(x) for x in srcs)}|",
                has_custom,
                search_blob,
                json.dumps(r, ensure_ascii=False),
            ))
            total += 1
            if len(batch) >= 5000:
                conn.executemany(
                    "INSERT INTO correlations VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    batch,
                )
                batch.clear()
        if batch:
            conn.executemany(
                "INSERT INTO correlations VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                batch,
            )
            batch.clear()

        conn.execute("CREATE INDEX idx_ph_score ON correlations(score DESC, id ASC)")
        conn.execute("CREATE INDEX idx_ph_impact ON correlations(impact_rank, score DESC, id ASC)")
        conn.execute("CREATE INDEX idx_ph_pos ON correlations(chrom_ord, pos, id)")
        conn.execute("CREATE INDEX idx_ph_tier ON correlations(tier)")
        conn.execute("CREATE INDEX idx_ph_species ON correlations(species_low)")
        conn.execute("CREATE INDEX idx_ph_chrom ON correlations(chrom)")
        conn.execute("INSERT INTO meta VALUES ('src_sig', ?)", (src_sig,))
        conn.execute("INSERT INTO meta VALUES ('total_all', ?)", (str(total),))
        conn.commit()
    finally:
        conn.close()
    os.replace(tmp_path, db_path)
    return total


def _ensure_correlations_sqlite(json_path: str) -> Optional[str]:
    db_path = os.path.join(os.path.dirname(json_path), "correlations.sqlite3")
    try:
        st = os.stat(json_path)
    except OSError:
        return None
    src_sig = f"v2:{st.st_size}:{st.st_mtime_ns}"
    with _get_corr_sqlite_lock(db_path):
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
        _write_correlations_sqlite(db_path, _iter_json_array_objects(json_path), src_sig)
        return db_path


def _build_corr_sql_where(
    tier: str = "ALL",
    trait_cat: str = "ALL",
    source_scope: str = "ALL",
    impact: str = "ALL",
    chrom: str = "ALL",
    search: str = "",
    species: str = "ALL",
) -> tuple[str, list[Any]]:
    t = (tier or "ALL").upper()
    tc = trait_cat or "ALL"
    if tc == "leaf_pigment":
        tc = "leaf_chloroplast"
    ss = (source_scope or "ALL").lower()
    imp = (impact or "ALL").upper()
    sp = (species or "ALL").lower()
    kw = (search or "").strip().lower()

    clauses: list[str] = []
    params: list[Any] = []
    if t == "SA":
        clauses.append("tier IN ('S', 'A')")
    elif t in ("S", "A", "B", "C"):
        clauses.append("tier = ?")
        params.append(t)
    if tc != "ALL":
        if tc == "stress":
            clauses.append("(INSTR(trait_cats, '|biotic_stress|') > 0 OR INSTR(trait_cats, '|abiotic_stress|') > 0)")
        else:
            clauses.append("INSTR(trait_cats, ?) > 0")
            params.append(f"|{tc}|")
    if sp != "all":
        clauses.append("species_low = ?")
        params.append(sp)

    if ss == "cloned_only":
        clauses.append("match_type IN ('cloned_verified', 'oryzabase_trait')")
    elif ss == "funrice":
        clauses.append("INSTR(sources_pipe, '|FunRiceGenes|') > 0")
    elif ss == "oryzabase":
        clauses.append("INSTR(sources_pipe, '|Oryzabase|') > 0")
    elif ss == "tair":
        clauses.append("INSTR(sources_pipe, '|TAIR/Araport11|') > 0")
    elif ss == "maizegdb":
        clauses.append("(INSTR(sources_pipe, '|MaizeGDB|') > 0 OR INSTR(sources_pipe, '|NCBI Maize|') > 0)")
    elif ss == "sgn":
        clauses.append("INSTR(sources_pipe, '|SGN Tomato|') > 0")
    elif ss == "soybase":
        clauses.append("INSTR(sources_pipe, '|SoyBase|') > 0")
    elif ss == "custom":
        clauses.append("has_custom = 1")

    if imp == "CODING":
        clauses.append("impact IN ('HIGH', 'MODERATE')")
    elif imp in ("HIGH", "MODERATE", "LOW", "MODIFIER"):
        clauses.append("impact = ?")
        params.append(imp)
    if chrom and chrom != "ALL":
        clauses.append("chrom = ?")
        params.append(chrom)
    if kw:
        clauses.append("INSTR(search_blob, ?) > 0")
        params.append(kw)

    where_sql = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    return where_sql, params


def _query_correlations_sqlite(
    db_path: str,
    tier: str,
    trait_cat: str,
    source_scope: str,
    impact: str,
    chrom: str,
    search: str,
    sort_by: str,
    page: int,
    page_size: int,
    species: str,
) -> dict[str, Any]:
    where_sql, params = _build_corr_sql_where(tier, trait_cat, source_scope, impact, chrom, search, species)
    if sort_by == "pos":
        order_sql = "ORDER BY chrom_ord ASC, pos ASC, id ASC"
    elif sort_by == "impact":
        order_sql = "ORDER BY impact_rank ASC, score DESC, id ASC"
    else:
        order_sql = "ORDER BY id ASC"

    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=15)
    try:
        meta_row = conn.execute("SELECT val FROM meta WHERE key='total_all'").fetchone()
        total_all = int(meta_row[0]) if meta_row else 0
        if where_sql:
            total = int(conn.execute(f"SELECT COUNT(*) FROM correlations {where_sql}", params).fetchone()[0])
        else:
            total = total_all
        page_size = max(10, min(200, int(page_size)))
        total_pages = max(1, math.ceil(total / page_size))
        page = max(1, min(total_pages, int(page)))
        offset = (page - 1) * page_size
        raw_rows = conn.execute(
            f"SELECT raw_json FROM correlations {where_sql} {order_sql} LIMIT ? OFFSET ?",
            [*params, page_size, offset],
        ).fetchall()
        items = [json.loads(r[0]) for r in raw_rows]
    finally:
        conn.close()

    return {
        "total": total,
        "total_all": total_all,
        "page": page,
        "page_size": page_size,
        "total_pages": total_pages,
        "items": items,
    }


def _iter_correlations_sqlite(
    db_path: str,
    tier: str,
    trait_cat: str,
    source_scope: str,
    impact: str,
    chrom: str,
    search: str,
    species: str,
):
    where_sql, params = _build_corr_sql_where(tier, trait_cat, source_scope, impact, chrom, search, species)
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=30)
    try:
        cur = conn.execute(f"SELECT raw_json FROM correlations {where_sql} ORDER BY id ASC", params)
        while True:
            rows = cur.fetchmany(1000)
            if not rows:
                break
            for (raw,) in rows:
                yield json.loads(raw)
    finally:
        conn.close()


def _filter_correlations(*args, **kwargs):
    return list(_iter_filtered_correlations(*args, **kwargs))


def query_phenotype_correlations(
    out_dir: str,
    tier: str = "ALL",
    trait_cat: str = "ALL",
    source_scope: str = "ALL",
    impact: str = "ALL",
    chrom: str = "ALL",
    search: str = "",
    sort_by: str = "score",
    page: int = 1,
    page_size: int = 60,
    species: str = "ALL",
) -> dict[str, Any]:
    path = os.path.join(out_dir, "phenotype", "correlations.json")
    if not os.path.isfile(path):
        return {"total": 0, "total_all": 0, "page": 1, "page_size": page_size, "total_pages": 1, "items": []}

    db_path = os.path.join(out_dir, "phenotype", "correlations.sqlite3")
    if os.path.isfile(db_path) or os.path.getsize(path) >= CORR_SQLITE_THRESHOLD_BYTES:
        ensured = _ensure_correlations_sqlite(path)
        if ensured:
            return _query_correlations_sqlite(
                ensured, tier, trait_cat, source_scope, impact, chrom, search, sort_by, page, page_size, species
            )

    rows = load_json(path)
    filtered = _filter_correlations(rows, tier, trait_cat, source_scope, impact, chrom, search, species=species)
    if sort_by == "pos":
        filtered.sort(key=lambda r: (_chrom_sort_key(r.get("chrom", "")), r.get("pos", 0)))
    elif sort_by == "impact":
        filtered.sort(key=lambda r: (IMPACT_RANK.get(r.get("impact", ""), 9), -r.get("correlation_score", 0)))

    total = len(filtered)
    page_size = max(10, min(200, int(page_size)))
    total_pages = max(1, math.ceil(total / page_size))
    page = max(1, min(total_pages, int(page)))
    start = (page - 1) * page_size
    return {
        "total": total,
        "total_all": len(rows),
        "page": page,
        "page_size": page_size,
        "total_pages": total_pages,
        "items": filtered[start:start + page_size],
    }


def stream_phenotype_correlations_csv(
    out_dir: str,
    tier: str = "ALL",
    trait_cat: str = "ALL",
    source_scope: str = "ALL",
    impact: str = "ALL",
    chrom: str = "ALL",
    search: str = "",
    species: str = "ALL",
):
    path = os.path.join(out_dir, "phenotype", "correlations.json")
    db_path = os.path.join(out_dir, "phenotype", "correlations.sqlite3")
    if os.path.isfile(path) and (os.path.isfile(db_path) or os.path.getsize(path) >= CORR_SQLITE_THRESHOLD_BYTES):
        ensured = _ensure_correlations_sqlite(path)
        if ensured:
            filtered = _iter_correlations_sqlite(ensured, tier, trait_cat, source_scope, impact, chrom, search, species)
        else:
            filtered = _iter_filtered_correlations(load_json(path), tier, trait_cat, source_scope, impact, chrom, search, species=species)
    else:
        rows = load_json(path) if os.path.isfile(path) else []
        filtered = _iter_filtered_correlations(rows, tier, trait_cat, source_scope, impact, chrom, search, species=species)
    headers = [
        "correlation_tier", "correlation_score", "evidence_note",
        "species_zh", "symbol", "locus_id", "msu_id", "rap_id", "gene_id",
        "primary_category_zh", "keywords", "phenotype_summary", "paper_title", "sources_text",
        "chrom", "pos", "ref", "alt", "var_type", "genotype_summary", "genetic_tag",
        "impact", "effect", "effect_zh", "hgvs_c", "hgvs_p",
    ]
    tag = f"{trait_cat}_{tier}".replace("/", "_")
    return f"genotype_phenotype_{tag}.csv", csv_chunks(headers, filtered, dict_rows=True)


def export_phenotype_correlations_csv(*args, **kwargs):
    filename, chunks = stream_phenotype_correlations_csv(*args, **kwargs)
    return filename, b"".join(chunks)

