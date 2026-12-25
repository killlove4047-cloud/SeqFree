"""离线蛋白功能、Pfam/InterPro 结构域注释、突变命中判定与 SVG 结构域图渲染模块。"""

from __future__ import annotations

import gzip
import html
import json
import os
import re
import sqlite3
import threading
from functools import lru_cache
from typing import Any, Optional
from urllib.parse import quote, unquote

_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_DOMAINS_KB_PATH = os.path.join(_PROJECT_ROOT, "app", "data", "protein_domains_kb.json.gz")
_CLONED_KB_PATH = os.path.join(_PROJECT_ROOT, "app", "data", "cloned_genes_kb.json.gz")


def _resolve_sqlite_cache_path(runs_dir: Optional[str] = None) -> str:
    """选择可写的 SQLite 缓存目录：优先跟随有效 runs 目录，只读安装目录自动回退到用户目录或临时目录。"""
    base_runs = (runs_dir or "").strip()
    if not base_runs:
        try:
            from app.result_organizer import resolve_runs_dir

            base_runs = str(resolve_runs_dir(_PROJECT_ROOT).get("effective_dir") or "").strip()
        except Exception:
            base_runs = ""
    candidates = [
        os.path.join(base_runs, "pheno_kb") if base_runs else "",
        os.path.join(_PROJECT_ROOT, "runs", "pheno_kb"),
        os.path.join(os.path.expanduser("~"), ".seqfree", "pheno_kb"),
    ]
    for cand in candidates:
        if not cand:
            continue
        try:
            os.makedirs(cand, exist_ok=True)
            probe = os.path.join(cand, f".write_test_{os.getpid()}")
            with open(probe, "wb") as fh:
                fh.write(b"1")
            os.remove(probe)
            return os.path.join(cand, "protein_domains_v2.sqlite3")
        except OSError:
            continue
    import tempfile

    return os.path.join(tempfile.gettempdir(), "seqfree_protein_domains_v2.sqlite3")


_SQLITE_CACHE_PATH = _resolve_sqlite_cache_path()
_SQLITE_SCHEMA_VER = 4


def rebind_protein_cache_dir(new_runs_dir: str) -> str:
    """在动态切换工作结果目录时同步更新蛋白结构域 SQLite 缓存路径并清空查询缓存。"""
    global _SQLITE_CACHE_PATH, _LOADED, _USE_SQLITE
    new_path = _resolve_sqlite_cache_path(new_runs_dir)
    with _LOAD_LOCK:
        if os.path.normcase(os.path.abspath(new_path)) != os.path.normcase(os.path.abspath(_SQLITE_CACHE_PATH)):
            _SQLITE_CACHE_PATH = new_path
            _LOADED = False
            _USE_SQLITE = False
            try:
                _query_sqlite_domain.cache_clear()
                _search_protein_kb_keys_cached.cache_clear()
            except Exception:
                pass
    return _SQLITE_CACHE_PATH

_LOAD_LOCK = threading.Lock()
_LOADED = False
_USE_SQLITE = False
_PROT_KB: dict[str, dict[str, Any]] = {}
_NORM_KEY_TO_RAW: dict[str, str] = {}
_RAP_TO_MSU: dict[str, str] = {}
_MSU_TO_RAP: dict[str, str] = {}
_ALIAS_TO_CANON: dict[str, str] = {}
_SYM_TO_ID: dict[str, str] = {}
_SYM_TO_ID_BY_SP: dict[tuple[str, str], str] = {}

_PREFIX_RE = re.compile(r"^(?:gene|transcript|mrna|cds|exon)[-_:]", re.IGNORECASE)
_PHYTO_PREFIX_RE = re.compile(
    r"^(?:glyma\.Wm82\.gnm\d+\.ann\d+\.|arahy\.Tifrunner\.gnm\d+\.ann\d+\.|soltu\.DM\.v\d+\.)",
    re.IGNORECASE,
)
_TX_SUFFIX_RE = re.compile(r"(?:-mRNA-\d+|\.\d+|_T\d+|_P\d+|-\d+)$", re.IGNORECASE)
_SOURCE_TAG_RE = re.compile(r"\s*\[Source:[^\]]+\]", re.IGNORECASE)
_SOBIC_RE = re.compile(r"^SOBIC\.(\d{3})G(\d{6})$", re.IGNORECASE)
_SORBI_RE = re.compile(r"^SORBI_3(\d{3})G(\d{6})$", re.IGNORECASE)

_SPECIES_ZH_MAP: dict[str, str] = {
    "rice": "水稻",
    "arabidopsis": "拟南芥",
    "maize": "玉米",
    "tomato": "番茄",
    "soybean": "大豆",
    "wheat": "小麦",
    "barley": "大麦",
    "sorghum": "高粱",
    "foxtail": "谷子",
    "rapeseed": "油菜",
    "cabbage": "白菜",
    "cucumber": "黄瓜",
    "potato": "马铃薯",
    "pepper": "辣椒",
    "peanut": "花生",
    "cotton": "棉花",
}

_AA3_TO_1: dict[str, str] = {
    "ALA": "A", "ARG": "R", "ASN": "N", "ASP": "D", "CYS": "C",
    "GLN": "Q", "GLU": "E", "GLY": "G", "HIS": "H", "ILE": "I",
    "LEU": "L", "LYS": "K", "MET": "M", "PHE": "F", "PRO": "P",
    "SER": "S", "THR": "T", "TRP": "W", "TYR": "Y", "VAL": "V",
    "TER": "*", "STP": "*",
}

# Grantham (1974) Science 185:862-864 氨基酸理化替换距离矩阵（上三角压缩表）
_GRANTHAM_ROWS: dict[str, dict[str, int]] = {
    "S": {"R": 110, "L": 145, "P": 74, "T": 58, "A": 99, "V": 124, "G": 56, "I": 142, "F": 155, "Y": 144, "C": 112, "H": 89, "Q": 68, "N": 46, "K": 121, "D": 65, "E": 80, "M": 135, "W": 177},
    "R": {"L": 102, "P": 103, "T": 71, "A": 112, "V": 96, "G": 125, "I": 97, "F": 97, "Y": 77, "C": 180, "H": 29, "Q": 43, "N": 86, "K": 26, "D": 96, "E": 54, "M": 91, "W": 101},
    "L": {"P": 98, "T": 92, "A": 96, "V": 32, "G": 138, "I": 5, "F": 22, "Y": 36, "C": 198, "H": 99, "Q": 113, "N": 153, "K": 107, "D": 172, "E": 138, "M": 15, "W": 61},
    "P": {"T": 38, "A": 27, "V": 68, "G": 42, "I": 95, "F": 114, "Y": 110, "C": 169, "H": 77, "Q": 76, "N": 91, "K": 103, "D": 108, "E": 93, "M": 87, "W": 147},
    "T": {"A": 58, "V": 69, "G": 59, "I": 89, "F": 103, "Y": 92, "C": 149, "H": 47, "Q": 42, "N": 65, "K": 78, "D": 85, "E": 65, "M": 81, "W": 128},
    "A": {"V": 64, "G": 60, "I": 94, "F": 113, "Y": 112, "C": 195, "H": 86, "Q": 91, "N": 111, "K": 106, "D": 126, "E": 107, "M": 84, "W": 148},
    "V": {"G": 109, "I": 29, "F": 50, "Y": 55, "C": 192, "H": 84, "Q": 96, "N": 133, "K": 97, "D": 152, "E": 121, "M": 21, "W": 88},
    "G": {"I": 135, "F": 153, "Y": 147, "C": 159, "H": 98, "Q": 87, "N": 80, "K": 127, "D": 94, "E": 98, "M": 127, "W": 184},
    "I": {"F": 21, "Y": 33, "C": 198, "H": 94, "Q": 109, "N": 149, "K": 102, "D": 168, "E": 134, "M": 10, "W": 61},
    "F": {"Y": 22, "C": 205, "H": 100, "Q": 116, "N": 158, "K": 102, "D": 177, "E": 140, "M": 28, "W": 40},
    "Y": {"C": 194, "H": 83, "Q": 99, "N": 143, "K": 85, "D": 160, "E": 122, "M": 36, "W": 37},
    "C": {"H": 174, "Q": 154, "N": 139, "K": 202, "D": 154, "E": 170, "M": 196, "W": 215},
    "H": {"Q": 24, "N": 68, "K": 32, "D": 81, "E": 40, "M": 87, "W": 115},
    "Q": {"N": 46, "K": 53, "D": 61, "E": 29, "M": 101, "W": 130},
    "N": {"K": 94, "D": 23, "E": 42, "M": 142, "W": 174},
    "K": {"D": 101, "E": 56, "M": 95, "W": 110},
    "D": {"E": 45, "M": 160, "W": 181},
    "E": {"M": 126, "W": 152},
    "M": {"W": 67},
}

_DOMAIN_PALETTE = ("#0f766e", "#2563eb", "#7c3aed", "#d97706", "#059669", "#db2777", "#0284c7", "#65a30d")


def _clean_display_gene_id(raw: str) -> str:
    """剥离常见前缀与转录本后缀，但保留基因 ID 原始大小写（供 Ensembl Plants 等大小写敏感外链使用）。"""
    s = _PREFIX_RE.sub("", (raw or "").strip())
    s = _PHYTO_PREFIX_RE.sub("", s)
    s = _TX_SUFFIX_RE.sub("", s)
    return s.strip()


def normalize_gene_key(raw: str) -> str:
    return _clean_display_gene_id(raw).upper()


def _canonical_variants(norm_key: str) -> list[str]:
    """为同一基因生成兼容不同注释源与版本的规范化候选键。"""
    if not norm_key:
        return []
    out = [norm_key]
    if norm_key.startswith("GLYMA."):
        out.append("GLYMA_" + norm_key[6:])
    elif norm_key.startswith("GLYMA_"):
        out.append("GLYMA." + norm_key[6:])
    m_sobic = _SOBIC_RE.match(norm_key)
    if m_sobic:
        out.append(f"SORBI_3{m_sobic.group(1)}G{m_sobic.group(2)}")
    m_sorbi = _SORBI_RE.match(norm_key)
    if m_sorbi:
        out.append(f"SOBIC.{m_sorbi.group(1)}G{m_sorbi.group(2)}")
    if norm_key.startswith("SOLYC") or norm_key.startswith("RPS") or norm_key.startswith("RPL"):
        out.append("GENE-" + norm_key)
    elif norm_key.startswith("GENE-SOLYC"):
        out.append(norm_key[5:])
    canon = _ALIAS_TO_CANON.get(norm_key)
    if canon and canon not in out:
        out.append(canon)
    return out


def _infer_species_from_id(gene_id: str, pheno_hit: Optional[dict[str, Any]] = None) -> str:
    sp = str((pheno_hit or {}).get("species") or "").strip().lower()
    if sp:
        return sp
    k = normalize_gene_key(gene_id)
    if (
        k.startswith("LOC_OS")
        or k.startswith("BGIOSGA")
        or re.match(r"^OS\d{2}G", k)
        or re.match(r"^OS(?:ZH11|9311|R498|ZS97|MH63|KY131|NIP|IR64|N22|AZU|AZUCENA)[G_0-9]", k)
    ):
        return "rice"
    if re.match(r"^AT[\dCM]G", k):
        return "arabidopsis"
    if k.startswith("ZM0000") or k.startswith("GRMZM"):
        return "maize"
    if k.startswith("SOLYC") or k.startswith("GENE-SOLYC"):
        return "tomato"
    if k.startswith("GLYMA") or k.startswith("SOYZH13_"):
        return "soybean"
    if k.startswith("TRAESCS") or k.startswith("TRAES"):
        return "wheat"
    if k.startswith("HORVU"):
        return "barley"
    if k.startswith("SORBI_") or k.startswith("SOBIC."):
        return "sorghum"
    if k.startswith("SETIT_") or k.startswith("SEITA."):
        return "foxtail"
    if re.match(r"^BNA[AC]\d{2}G", k) or re.match(r"^BNA[AC]NNG", k):
        return "rapeseed"
    if re.match(r"^BRA\d{6}", k) or re.match(r"^BRAA\d{2}G", k):
        return "cabbage"
    if k.startswith("CSA"):
        return "cucumber"
    if k.startswith("PGSC0003DMG") or k.startswith("SOLTU."):
        return "potato"
    if re.match(r"^CA\d{2}G", k) or k.startswith("CAPANA") or k.startswith("T459_"):
        return "pepper"
    if k.startswith("ARAHY."):
        return "peanut"
    if k.startswith("GHIR_") or re.match(r"^GH_[AD]", k) or k.startswith("GORAI."):
        return "cotton"
    return ""


def _sqlite_cache_valid(db_path: str) -> bool:
    if not (os.path.isfile(db_path) and os.path.isfile(_DOMAINS_KB_PATH)):
        return False
    try:
        st = os.stat(_DOMAINS_KB_PATH)
        conn = sqlite3.connect(db_path, timeout=5)
        try:
            row = conn.execute("SELECT schema_ver, src_size, src_mtime_ns FROM meta LIMIT 1").fetchone()
            return bool(row and row[0] == _SQLITE_SCHEMA_VER and row[1] == st.st_size and row[2] == st.st_mtime_ns)
        finally:
            conn.close()
    except Exception:
        return False


def _ensure_loaded() -> None:
    global _LOADED, _USE_SQLITE, _PROT_KB, _NORM_KEY_TO_RAW, _RAP_TO_MSU, _MSU_TO_RAP, _ALIAS_TO_CANON, _SYM_TO_ID, _SYM_TO_ID_BY_SP
    if _LOADED:
        return
    with _LOAD_LOCK:
        if _LOADED:
            return

        sym_species_map: dict[str, set[str]] = {}

        if os.path.isfile(_CLONED_KB_PATH):
            try:
                with gzip.open(_CLONED_KB_PATH, "rt", encoding="utf-8") as fh:
                    ckb = json.load(fh)
                for rap, msu in (ckb.get("rap_to_msu") or {}).items():
                    r_u = str(rap).strip().upper()
                    m_u = str(msu).strip().upper()
                    if r_u and m_u:
                        _RAP_TO_MSU[r_u] = m_u
                        _MSU_TO_RAP.setdefault(m_u, r_u)
                for g in ckb.get("genes") or []:
                    sym = str(g.get("s") or "").strip().upper()
                    gid = normalize_gene_key(str(g.get("id") or ""))
                    sp = str(g.get("sp") or "").strip().lower()
                    # 提取玉米/大豆等跨版本别名映射（如 Zm00001d... / GRMZM2G... -> Zm00001eb...）
                    if gid and sp in ("maize", "soybean"):
                        for al in (g.get("a") or []):
                            al_k = normalize_gene_key(str(al or ""))
                            if al_k and al_k != gid and al_k.startswith(("ZM00001D", "GRMZM", "GLYMA")):
                                _ALIAS_TO_CANON.setdefault(al_k, gid)
                    if sym and gid:
                        if sp:
                            _SYM_TO_ID_BY_SP.setdefault((sp, sym), gid)
                            sym_species_map.setdefault(sym, set()).add(sp)
                        else:
                            _SYM_TO_ID.setdefault(sym, gid)
            except Exception:
                pass

        # 优先使用轻量 SQLite 缓存，避免主进程常驻 ~300 MB 对象
        if _sqlite_cache_valid(_SQLITE_CACHE_PATH):
            try:
                conn = sqlite3.connect(_SQLITE_CACHE_PATH, timeout=5)
                try:
                    for sp, sym, norm_k in conn.execute("SELECT sp, sym, norm_key FROM syms"):
                        if sp and sym and norm_k:
                            _SYM_TO_ID_BY_SP.setdefault((sp, sym), norm_k)
                            sym_species_map.setdefault(sym, set()).add(sp)
                finally:
                    conn.close()
                for sym, sps in sym_species_map.items():
                    if len(sps) == 1:
                        sp_only = next(iter(sps))
                        _SYM_TO_ID.setdefault(sym, _SYM_TO_ID_BY_SP[(sp_only, sym)])
                    else:
                        _SYM_TO_ID.pop(sym, None)
                _USE_SQLITE = True
                _LOADED = True
                return
            except Exception:
                pass

        if os.path.isfile(_DOMAINS_KB_PATH):
            try:
                with gzip.open(_DOMAINS_KB_PATH, "rt", encoding="utf-8") as fh:
                    pkb = json.load(fh)
                raw = pkb.get("genes") if isinstance(pkb, dict) else None
                dom_dict = pkb.get("dom_dict") if (isinstance(pkb, dict) and pkb.get("format") == "v2_dict") else None

                def _expand_record(rec_in: dict[str, Any]) -> dict[str, Any]:
                    if not dom_dict or not rec_in.get("dom"):
                        return rec_in
                    expanded_doms = []
                    for d in rec_in["dom"]:
                        if isinstance(d, list) and len(d) == 3 and isinstance(d[0], int) and 0 <= d[0] < len(dom_dict):
                            meta_d = dom_dict[d[0]]
                            expanded_doms.append([meta_d[0], meta_d[1], meta_d[2], d[1], d[2]])
                        elif isinstance(d, list) and len(d) >= 5:
                            expanded_doms.append(d)
                    if expanded_doms:
                        rec_out = dict(rec_in)
                        rec_out["dom"] = expanded_doms
                        return rec_out
                    return rec_in

                if isinstance(raw, dict):
                    # 尝试写入归一化两表 SQLite 缓存（每条记录 payload 仅存 1 份，体积约减半），并按 PID 隔离临时文件
                    wrote_sqlite = False
                    tmp_db = f"{_SQLITE_CACHE_PATH}.{os.getpid()}.tmp"
                    try:
                        os.makedirs(os.path.dirname(_SQLITE_CACHE_PATH), exist_ok=True)
                        if os.path.exists(tmp_db):
                            os.remove(tmp_db)
                        st = os.stat(_DOMAINS_KB_PATH)
                        conn = sqlite3.connect(tmp_db, timeout=10)
                        try:
                            conn.execute("PRAGMA journal_mode=OFF")
                            conn.execute("PRAGMA synchronous=OFF")
                            conn.execute("CREATE TABLE meta (schema_ver INTEGER, src_size INTEGER, src_mtime_ns INTEGER)")
                            conn.execute("CREATE TABLE records (id INTEGER PRIMARY KEY, sp TEXT, payload TEXT)")
                            conn.execute("CREATE TABLE aliases (norm_key TEXT PRIMARY KEY, rec_id INTEGER)")
                            conn.execute("CREATE TABLE syms (sp TEXT, sym TEXT, norm_key TEXT)")
                            conn.execute("INSERT INTO meta VALUES (?, ?, ?)", (_SQLITE_SCHEMA_VER, st.st_size, st.st_mtime_ns))

                            rec_rows: list[tuple[int, str, str]] = []
                            alias_rows: list[tuple[str, int]] = []
                            sym_rows: list[tuple[str, str, str]] = []
                            seen_norm: set[str] = set()
                            for rec_id, (gid, rec_raw) in enumerate(raw.items(), 1):
                                rec = _expand_record(rec_raw)
                                sp = str(rec.get("sp") or "").strip().lower()
                                sym = str(rec.get("sym") or "").strip().upper()
                                nk = normalize_gene_key(gid)
                                payload_s = json.dumps(rec, ensure_ascii=False, separators=(",", ":"))
                                rec_rows.append((rec_id, sp, payload_s))
                                for cand_k in {gid.upper(), nk, *_canonical_variants(nk)}:
                                    if cand_k and cand_k not in seen_norm:
                                        seen_norm.add(cand_k)
                                        alias_rows.append((cand_k, rec_id))
                                if sym and nk:
                                    if sp:
                                        _SYM_TO_ID_BY_SP.setdefault((sp, sym), nk)
                                        sym_species_map.setdefault(sym, set()).add(sp)
                                        sym_rows.append((sp, sym, nk))
                                    else:
                                        _SYM_TO_ID.setdefault(sym, nk)

                            conn.executemany("INSERT INTO records VALUES (?, ?, ?)", rec_rows)
                            conn.executemany("INSERT OR IGNORE INTO aliases VALUES (?, ?)", alias_rows)
                            conn.executemany("INSERT INTO syms VALUES (?, ?, ?)", sym_rows)
                            conn.execute("CREATE INDEX idx_syms ON syms(sp, sym)")
                            conn.commit()
                        finally:
                            conn.close()
                        os.replace(tmp_db, _SQLITE_CACHE_PATH)
                        wrote_sqlite = True
                    except Exception:
                        if os.path.exists(tmp_db):
                            try:
                                os.remove(tmp_db)
                            except OSError:
                                pass
                        wrote_sqlite = _sqlite_cache_valid(_SQLITE_CACHE_PATH)

                    if wrote_sqlite:
                        _USE_SQLITE = True
                    else:
                        _PROT_KB = {gid: _expand_record(rec_raw) for gid, rec_raw in raw.items()}
                        for gid, rec in _PROT_KB.items():
                            nk = normalize_gene_key(gid)
                            for cand_k in {gid.upper(), nk, *_canonical_variants(nk)}:
                                if cand_k:
                                    _NORM_KEY_TO_RAW.setdefault(cand_k, gid)
                            sym = str(rec.get("sym") or "").strip().upper()
                            sp = str(rec.get("sp") or "").strip().lower()
                            if sym and nk:
                                if sp:
                                    _SYM_TO_ID_BY_SP.setdefault((sp, sym), nk)
                                    sym_species_map.setdefault(sym, set()).add(sp)
                                else:
                                    _SYM_TO_ID.setdefault(sym, nk)
            except Exception:
                pass

        for sym, sps in sym_species_map.items():
            if len(sps) == 1:
                sp_only = next(iter(sps))
                _SYM_TO_ID.setdefault(sym, _SYM_TO_ID_BY_SP[(sp_only, sym)])
            else:
                _SYM_TO_ID.pop(sym, None)
        _LOADED = True


@lru_cache(maxsize=2048)
def _query_sqlite_domain(key: str) -> Optional[dict[str, Any]]:
    try:
        conn = sqlite3.connect(_SQLITE_CACHE_PATH, timeout=5)
        try:
            row = conn.execute(
                "SELECT r.payload FROM aliases a JOIN records r ON a.rec_id = r.id WHERE a.norm_key = ? LIMIT 1",
                (key,),
            ).fetchone()
            return json.loads(row[0]) if row else None
        finally:
            conn.close()
    except Exception:
        return None


def _get_domain_record(key: str) -> Optional[dict[str, Any]]:
    if _USE_SQLITE:
        return _query_sqlite_domain(key)
    rec = _PROT_KB.get(key)
    if rec is not None:
        return rec
    raw_k = _NORM_KEY_TO_RAW.get(key)
    return _PROT_KB.get(raw_k) if raw_k else None


def lookup_protein_kb(gene_id: str, pheno_hit: Optional[dict[str, Any]] = None) -> Optional[dict[str, Any]]:
    """按基因 ID、MSU/RAP 互转 ID、表型命中 ID 或同物种基因符号查询离线蛋白结构域记录。"""
    _ensure_loaded()
    inferred_sp = _infer_species_from_id(gene_id, pheno_hit)
    cands: list[str] = []
    seen: set[str] = set()

    def _add_cand(val: str) -> None:
        if val and val not in seen:
            seen.add(val)
            cands.append(val)

    for idx, raw in enumerate((
        gene_id,
        (pheno_hit or {}).get("rap_id"),
        (pheno_hit or {}).get("locus_id"),
        (pheno_hit or {}).get("msu_id"),
        (pheno_hit or {}).get("gene_id"),
        (pheno_hit or {}).get("symbol"),
    )):
        if not raw:
            continue
        raw_u = str(raw).strip().upper()
        k = normalize_gene_key(raw_u)
        if not k:
            continue
        # 优先按精确 ID 及其格式变体查询
        _add_cand(raw_u)
        for v in _canonical_variants(k):
            _add_cand(v)
        if k in _MSU_TO_RAP:
            _add_cand(_MSU_TO_RAP[k])
        if k in _RAP_TO_MSU:
            _add_cand(_RAP_TO_MSU[k])
        # 符号兜底：优先限定在推断物种内；仅无冲突单物种符号才允许全局兜底
        sym_id = _SYM_TO_ID_BY_SP.get((inferred_sp, k)) if inferred_sp else None
        if not sym_id and not inferred_sp:
            sym_id = _SYM_TO_ID.get(k)
        elif not sym_id and idx == 5 and inferred_sp:
            sym_id = _SYM_TO_ID_BY_SP.get((inferred_sp, k))
        if sym_id:
            for v in _canonical_variants(sym_id):
                _add_cand(v)
            if sym_id in _MSU_TO_RAP:
                _add_cand(_MSU_TO_RAP[sym_id])

    for k in cands:
        rec = _get_domain_record(k)
        if rec is not None:
            rec_sp = str(rec.get("sp") or "").strip().lower()
            if inferred_sp and rec_sp and inferred_sp != rec_sp:
                continue
            return rec
    return None


@lru_cache(maxsize=64)
def _search_protein_kb_keys_cached(kw_low: str, species_tuple: tuple[str, ...]) -> frozenset[str]:
    """按关键词（蛋白功能、基因符号、结构域、直系同源 ID 或克隆符号）批量反查离线蛋白库匹配键集合。"""
    _ensure_loaded()
    kw = (kw_low or "").strip().lower()
    if len(kw) < 2:
        return frozenset()

    # 扩展搜索词：若关键词命中克隆/蛋白符号或 MSU/RAP 编号，自动补入对应的规范 ID 以便匹配跨物种同源字段 "o"
    terms: list[str] = [kw]
    kw_u = kw.upper()
    norm_kw = normalize_gene_key(kw_u)
    for cand_u in (kw_u, norm_kw):
        if not cand_u:
            continue
        if cand_u in _MSU_TO_RAP:
            t_rap = _MSU_TO_RAP[cand_u].lower()
            if t_rap not in terms:
                terms.append(t_rap)
        if cand_u in _RAP_TO_MSU:
            t_msu = _RAP_TO_MSU[cand_u].lower()
            if t_msu not in terms:
                terms.append(t_msu)
        if cand_u in _SYM_TO_ID:
            sid = _SYM_TO_ID[cand_u]
            for extra in (sid, _MSU_TO_RAP.get(sid, ""), _RAP_TO_MSU.get(sid, "")):
                el = extra.lower()
                if el and el not in terms:
                    terms.append(el)
        for (_sp, _sym), sid in _SYM_TO_ID_BY_SP.items():
            if _sym == cand_u:
                for extra in (sid, _MSU_TO_RAP.get(sid, ""), _RAP_TO_MSU.get(sid, "")):
                    el = extra.lower()
                    if el and el not in terms:
                        terms.append(el)
                if len(terms) >= 8:
                    break

    terms = terms[:8]
    matched_keys: set[str] = set()

    if _USE_SQLITE:
        try:
            conn = sqlite3.connect(_SQLITE_CACHE_PATH, timeout=5)
            try:
                like_clauses = " OR ".join("payload LIKE ?" for _ in terms)
                params: list[Any] = [f"%{t}%" for t in terms]
                if species_tuple:
                    sp_ph = ",".join("?" for _ in species_tuple)
                    sql = f"SELECT id FROM records WHERE sp IN ({sp_ph}) AND ({like_clauses}) LIMIT 15000"
                    rec_ids = [r[0] for r in conn.execute(sql, [*species_tuple, *params]).fetchall()]
                else:
                    sql = f"SELECT id FROM records WHERE ({like_clauses}) LIMIT 15000"
                    rec_ids = [r[0] for r in conn.execute(sql, params).fetchall()]
                if rec_ids:
                    id_set = set(rec_ids)
                    for nk, rid in conn.execute("SELECT norm_key, rec_id FROM aliases"):
                        if rid in id_set:
                            matched_keys.add(nk)
            finally:
                conn.close()
        except Exception:
            return frozenset()
        return frozenset(matched_keys)

    # 内存回退模式
    sp_filter = set(species_tuple) if species_tuple else None
    for gid, rec in _PROT_KB.items():
        if sp_filter and str(rec.get("sp") or "").strip().lower() not in sp_filter:
            continue
        blob = json.dumps(rec, ensure_ascii=False).lower()
        if any(t in blob for t in terms):
            nk = normalize_gene_key(gid)
            if nk:
                matched_keys.add(nk)
                for v in _canonical_variants(nk):
                    matched_keys.add(v)
            if len(matched_keys) >= 20000:
                break
    return frozenset(matched_keys)


def search_protein_kb_keys(keyword: str, sample_gene_ids: Optional[list[str]] = None) -> frozenset[str]:
    """根据搜索词与样本基因列表推断物种并反查离线蛋白/同源库命中的归一化基因键集合。"""
    kw = (keyword or "").strip().lower()
    if len(kw) < 2:
        return frozenset()
    sp_set: set[str] = set()
    if sample_gene_ids:
        for gid in sample_gene_ids[:60]:
            sp = _infer_species_from_id(str(gid or ""))
            if sp:
                sp_set.add(sp)
    return _search_protein_kb_keys_cached(kw, tuple(sorted(sp_set)))


def _clean_desc(text: str) -> str:
    s = unquote((text or "").strip())
    s = _SOURCE_TAG_RE.sub("", s)
    s = re.sub(r"\s+", " ", s).strip(" ;,")
    return s


def _is_generic_desc(desc: str) -> bool:
    low = (desc or "").strip().lower()
    return not low or low in {"expressed protein", "hypothetical protein", "uncharacterized protein", "unknown protein"} or re.fullmatch(r"zm\d+[a-z0-9_]*", low) is not None


def _open_text_auto(path: str):
    if str(path).lower().endswith((".gz", ".bgz")):
        return gzip.open(path, "rt", encoding="utf-8", errors="replace")
    return open(path, "r", encoding="utf-8", errors="replace")


def extract_gff_gene_meta(
    gff_path: Optional[str],
    target_genes: Optional[set[str]] = None,
) -> dict[str, dict[str, Any]]:
    """流式解析 GFF3/GTF，提取蛋白功能描述与 CDS 推算蛋白长度（不依赖外网）。"""
    if not gff_path or not os.path.isfile(gff_path):
        return {}
    targets = {normalize_gene_key(g) for g in target_genes if g} if target_genes else None
    meta: dict[str, dict[str, Any]] = {}
    tx_to_gene: dict[str, str] = {}
    tx_cds_bp: dict[str, int] = {}

    try:
        with _open_text_auto(gff_path) as fh:
            for line in fh:
                if line.startswith("##FASTA"):
                    break
                if not line or line.startswith("#"):
                    continue
                cols = line.rstrip("\r\n").split("\t")
                if len(cols) != 9:
                    continue
                ftype = cols[2].strip().lower()
                attrs = cols[8]
                if ftype in ("gene", "protein_coding_gene", "ncrna_gene", "pseudogene", "mrna", "transcript"):
                    kv: dict[str, str] = {}
                    for part in attrs.split(";"):
                        if "=" in part:
                            k, v = part.split("=", 1)
                            kv[k.strip()] = unquote(v.strip())
                    raw_id = kv.get("ID") or kv.get("gene_id") or ""
                    raw_parent = kv.get("Parent") or ""
                    raw_locus = kv.get("Locus_id") or kv.get("gene_id") or kv.get("Name") or ""
                    gkey = normalize_gene_key(raw_parent.split(",")[0] if ftype in ("mrna", "transcript") and raw_parent else (raw_locus or raw_id))
                    if ftype in ("mrna", "transcript") and raw_id and gkey:
                        tx_to_gene[_PREFIX_RE.sub("", raw_id).strip()] = gkey
                    if targets is not None and gkey not in targets:
                        continue
                    desc = ""
                    for dk in ("Note", "description", "product", "RAP-DB Gene Name Synonym(s)", "CGSNL Gene Name", "Oryzabase Gene Name Synonym(s)", "biotype"):
                        val = _clean_desc(kv.get(dk) or "")
                        if val and val.lower() != "protein_coding":
                            desc = val
                            break
                    sym = _clean_desc(kv.get("CGSNL Gene Symbol") or kv.get("Name") or "")
                    if gkey:
                        cur = meta.setdefault(gkey, {})
                        if desc and (not cur.get("desc") or (_is_generic_desc(cur["desc"]) and not _is_generic_desc(desc))):
                            cur["desc"] = desc
                        if sym and sym.upper() != gkey and not cur.get("sym"):
                            cur["sym"] = sym
                elif ftype == "cds":
                    m_par = re.search(r"(?:^|;)Parent=([^;]+)", attrs)
                    if not m_par:
                        continue
                    for p in m_par.group(1).split(","):
                        tx_id = _PREFIX_RE.sub("", unquote(p.strip())).strip()
                        gkey = tx_to_gene.get(tx_id) or normalize_gene_key(tx_id)
                        if targets is not None and gkey not in targets:
                            continue
                        try:
                            bp = max(0, int(cols[4]) - int(cols[3]) + 1)
                        except ValueError:
                            bp = 0
                        tx_cds_bp[tx_id] = tx_cds_bp.get(tx_id, 0) + bp
                        tx_to_gene.setdefault(tx_id, gkey)
    except OSError:
        return meta

    for tx_id, bp in tx_cds_bp.items():
        gkey = tx_to_gene.get(tx_id)
        if not gkey or bp < 3:
            continue
        aa = max(1, (bp // 3) - 1)
        cur = meta.setdefault(gkey, {})
        if aa > int(cur.get("cds_aa_len") or 0):
            cur["cds_aa_len"] = aa
    return meta


def parse_hgvs_protein_change(hgvs_p: str, impact: str = "") -> dict[str, Any]:
    """解析 p.Ala331Val 等蛋白变更字符串并计算 Grantham (1974) 理化距离分级。"""
    s = (hgvs_p or "").strip()
    imp = (impact or "").strip().upper()
    out: dict[str, Any] = {
        "hgvs_p": s,
        "pos_aa": None,
        "ref_aa": "",
        "alt_aa": "",
        "grantham_score": None,
        "grantham_tier": "",
        "label_zh": "",
        "label_en": "",
    }
    if not s:
        return out

    # 匹配 p.Ala331Val / p.Gln45* / p.Arg12fs / p.Asp12_Glu14del
    m_sub = re.search(r"p\.([A-Za-z*]{1,3})(\d+)([A-Za-z*?]+)", s)
    if m_sub:
        r_raw, pos_s, a_raw = m_sub.group(1).upper(), m_sub.group(2), m_sub.group(3).upper()
        pos_aa = int(pos_s)
        r1 = _AA3_TO_1.get(r_raw, r_raw if len(r_raw) == 1 else "")
        a1 = "*" if a_raw.startswith(("*", "TER", "STP")) else ("fs" if a_raw.startswith("FS") else _AA3_TO_1.get(a_raw[:3], a_raw if len(a_raw) == 1 else ""))
        out.update({"pos_aa": pos_aa, "ref_aa": r1, "alt_aa": a1})

        if a1 in ("*", "fs") or imp == "HIGH":
            out.update({"grantham_tier": "truncating", "label_zh": "蛋白截短/移码 (高破坏)", "label_en": "Truncating / frameshift"})
            return out
        if r1 and a1 and r1 == a1:
            out.update({"grantham_score": 0, "grantham_tier": "synonymous", "label_zh": "同义替换 (Grantham 0)", "label_en": "Synonymous (Grantham 0)"})
            return out
        if r1 in _AA3_TO_1.values() and a1 in _AA3_TO_1.values():
            score = _GRANTHAM_ROWS.get(r1, {}).get(a1) or _GRANTHAM_ROWS.get(a1, {}).get(r1)
            if score is not None:
                out["grantham_score"] = score
                if score > 150:
                    tier, zh, en = "radical", f"激进替换 (Grantham {score})", f"Radical (Grantham {score})"
                elif score > 100:
                    tier, zh, en = "moderately_radical", f"较大理化改变 (Grantham {score})", f"Mod. radical (Grantham {score})"
                elif score > 50:
                    tier, zh, en = "moderately_conservative", f"中等替换 (Grantham {score})", f"Mod. conservative (Grantham {score})"
                else:
                    tier, zh, en = "conservative", f"保守替换 (Grantham {score})", f"Conservative (Grantham {score})"
                out.update({"grantham_tier": tier, "label_zh": zh, "label_en": en})
                return out

    m_pos = re.search(r"(\d+)", s)
    if m_pos:
        out["pos_aa"] = int(m_pos.group(1))
    if imp == "HIGH":
        out.update({"grantham_tier": "truncating", "label_zh": "高影响编码破坏", "label_en": "High-impact coding change"})
    return out


def _infer_species(gene_id: str, kb_rec: Optional[dict[str, Any]], pheno_hit: Optional[dict[str, Any]], species_hint: str) -> str:
    if kb_rec and kb_rec.get("sp"):
        return str(kb_rec["sp"]).lower()
    if pheno_hit and pheno_hit.get("species"):
        return str(pheno_hit["species"]).lower()
    inferred = _infer_species_from_id(gene_id)
    if inferred:
        return inferred
    return (species_hint or "").lower()


def _build_external_links(gene_id: str, species: str, uniprot_id: str, domains: list[dict[str, Any]], kb_rec: Optional[dict[str, Any]]) -> list[dict[str, str]]:
    _ensure_loaded()
    links: list[dict[str, str]] = []
    k = normalize_gene_key(gene_id)
    raw_q = _clean_display_gene_id(gene_id) or k
    if raw_q == k:
        raw_from_kb = _NORM_KEY_TO_RAW.get(k)
        if raw_from_kb:
            raw_q = _clean_display_gene_id(raw_from_kb) or raw_q
    q_sym = str((kb_rec or {}).get("sym") or raw_q or k)

    if uniprot_id:
        links.append({"label": "UniProt", "url": f"https://www.uniprot.org/uniprotkb/{quote(uniprot_id)}"})
        links.append({"label": "AlphaFold 3D", "url": f"https://alphafold.ebi.ac.uk/entry/{quote(uniprot_id)}"})
    else:
        links.append({"label": "UniProt", "url": f"https://www.uniprot.org/uniprotkb?query={quote(q_sym)}"})

    hit_ipr = next((d["ipr"] for d in domains if d.get("hit") and d.get("ipr")), None) or next((d["ipr"] for d in domains if d.get("ipr")), None)
    hit_pf = next((d["pfam"] for d in domains if d.get("hit") and d.get("pfam")), None) or next((d["pfam"] for d in domains if d.get("pfam")), None)
    if hit_ipr:
        links.append({"label": f"InterPro ({hit_ipr})", "url": f"https://www.ebi.ac.uk/interpro/entry/InterPro/{quote(hit_ipr)}/"})
    elif hit_pf:
        links.append({"label": f"Pfam ({hit_pf})", "url": f"https://www.ebi.ac.uk/interpro/entry/pfam/{quote(hit_pf)}/"})

    if species == "rice":
        if k.startswith("LOC_OS"):
            links.append({"label": "RiceData", "url": "http://www.ricedata.cn/gene/"})
        elif k.startswith("OS"):
            msu = _RAP_TO_MSU.get(k)
            if msu:
                links.append({"label": "RiceData", "url": "http://www.ricedata.cn/gene/"})
            else:
                links.append({"label": "RAP-DB", "url": f"https://rapdb.dna.naro.go.jp/locus/?name={quote(raw_q)}"})
    elif species == "maize":
        links.append({"label": "MaizeGDB", "url": f"https://www.maizegdb.org/gene_center/gene/{quote(raw_q)}"})
    elif species == "arabidopsis":
        links.append({"label": "TAIR", "url": f"https://www.arabidopsis.org/locus?name={quote(raw_q)}"})
    elif species == "tomato":
        links.append({"label": "SolGenomics", "url": f"https://solgenomics.net/search/quick?term={quote(raw_q)}"})
    elif species == "soybean":
        links.append({"label": "SoyBase", "url": "https://www.soybase.org/tools/search/gene.html"})
    elif species == "wheat":
        links.append({"label": "Ensembl Plants", "url": f"https://plants.ensembl.org/Triticum_aestivum/Gene/Summary?g={quote(raw_q)}"})
    elif species == "barley":
        links.append({"label": "Ensembl Plants", "url": f"https://plants.ensembl.org/Hordeum_vulgare/Gene/Summary?g={quote(raw_q)}"})
    elif species == "sorghum":
        links.append({"label": "Ensembl Plants", "url": f"https://plants.ensembl.org/Sorghum_bicolor/Gene/Summary?g={quote(raw_q)}"})
    elif species == "foxtail":
        links.append({"label": "Ensembl Plants", "url": f"https://plants.ensembl.org/Setaria_italica/Gene/Summary?g={quote(raw_q)}"})
    elif species == "rapeseed":
        links.append({"label": "Ensembl Plants", "url": f"https://plants.ensembl.org/Brassica_napus/Gene/Summary?g={quote(raw_q)}"})
    elif species == "cabbage":
        links.append({"label": "Ensembl Plants", "url": f"https://plants.ensembl.org/Brassica_rapa/Gene/Summary?g={quote(raw_q)}"})
    elif species == "cucumber":
        links.append({"label": "Ensembl Plants", "url": f"https://plants.ensembl.org/Multi/Search/Results?q={quote(raw_q)};species=Cucumis_sativus"})
        links.append({"label": "CuGenDB", "url": "http://cucurbitgenomics.org/v2/"})
    elif species == "potato":
        links.append({"label": "SolGenomics", "url": f"https://solgenomics.net/search/quick?term={quote(raw_q)}"})
    elif species == "pepper":
        links.append({"label": "SolGenomics", "url": f"https://solgenomics.net/search/quick?term={quote(raw_q)}"})
    elif species == "peanut":
        links.append({"label": "PeanutBase", "url": f"https://peanutbase.org/search/gene?q={quote(raw_q)}"})
    elif species == "cotton":
        links.append({"label": "CottonFGD", "url": f"https://cottonfgd.net/search/result/?gene={quote(raw_q)}"})
    return links[:4]


def render_domain_lollipop_svg(
    protein_len: int,
    domains: list[dict[str, Any]],
    pos_aa: Optional[int] = None,
    hgvs_p: str = "",
    width: int = 248,
    height: int = 34,
) -> str:
    """生成纯离线内联 SVG 蛋白结构域分布与突变棒棒糖（Lollipop）定位图。"""
    if protein_len <= 0:
        return ""
    pad_l, pad_r = 6, 8
    bar_w = max(80, width - pad_l - pad_r)
    bar_y, bar_h = 15, 9

    def _x(aa: int) -> float:
        frac = max(0.0, min(1.0, aa / max(1, protein_len)))
        return pad_l + frac * bar_w

    parts: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}" class="domain-svg" role="img" aria-label="Protein domain architecture">',
        f'<rect x="{pad_l}" y="{bar_y + 2}" width="{bar_w}" height="5" rx="2.5" fill="#e2e8f0"/>',
    ]
    for idx, d in enumerate(domains[:8]):
        x1 = _x(max(1, int(d["start"])))
        x2 = _x(min(protein_len, int(d["end"])))
        dw = max(4.0, x2 - x1)
        col = "#dc2626" if d.get("hit") else _DOMAIN_PALETTE[idx % len(_DOMAIN_PALETTE)]
        stroke = ' stroke="#991b1b" stroke-width="1.2"' if d.get("hit") else ""
        tip = f"{d.get('name', '')} ({d.get('pfam') or d.get('ipr') or 'Domain'}: {d['start']}–{d['end']} aa)"
        parts.append(
            f'<rect x="{x1:.1f}" y="{bar_y}" width="{dw:.1f}" height="{bar_h}" rx="2.5" fill="{col}" opacity="0.88"{stroke}><title>{html.escape(tip)}</title></rect>'
        )

    if pos_aa and pos_aa >= 1:
        mx = _x(min(protein_len, pos_aa))
        mtip = f"{hgvs_p or f'aa {pos_aa}'} / {protein_len} aa"
        parts.append(f'<line x1="{mx:.1f}" y1="6" x2="{mx:.1f}" y2="{bar_y + bar_h + 2}" stroke="#dc2626" stroke-width="1.5"/>')
        parts.append(f'<circle cx="{mx:.1f}" cy="5" r="3.4" fill="#dc2626" stroke="#ffffff" stroke-width="1"><title>{html.escape(mtip)}</title></circle>')

    parts.append(f'<text x="{pad_l}" y="{height - 1}" font-size="8.5" fill="#64748b">1</text>')
    parts.append(f'<text x="{pad_l + bar_w}" y="{height - 1}" text-anchor="end" font-size="8.5" fill="#64748b">{protein_len} aa</text>')
    parts.append("</svg>")
    return "".join(parts)


_ORTHOLOG_CACHE_PATH = os.path.join(_PROJECT_ROOT, "runs", "pheno_kb", "nip_msu7_cds_ortholog_v1.sqlite3")
_ORTHOLOG_SCHEMA_VER = 1
_CLONED_BRIEF_CACHE: dict[str, dict[str, Any]] | None = None
_CLONED_BRIEF_LOCK = threading.Lock()


def _revcomp_dna(seq: str) -> str:
    return (seq or "").upper().translate(str.maketrans("ACGTNacgtn", "TGCANtgcan"))[::-1]


def _normalize_rice_chrom(chrom: str) -> str:
    c = (chrom or "").strip()
    m = re.match(r"^(?:chr|os)?0?(\d+)$", c, re.IGNORECASE)
    if m:
        num = int(m.group(1))
        if 1 <= num <= 12:
            return f"Chr{num}"
    return c


def _find_local_nip_msu7(ref_path: str = "") -> tuple[str, str]:
    """查找本机已安装的 NIP_MSU7 参考基因组与 GFF3，供水稻品种基因同源映射使用。"""
    cands: list[str] = []
    if ref_path:
        ref_abs = os.path.abspath(ref_path)
        parent = os.path.dirname(os.path.dirname(ref_abs))
        cands.append(os.path.join(parent, "NIP_MSU7"))
    cands.extend([
        os.path.join(_PROJECT_ROOT, "runs", "genome_hub", "NIP_MSU7"),
        os.path.join(_PROJECT_ROOT, "genomes", "NIP_MSU7"),
        r"D:\genome\NIP_MSU7",
        r"D:\genomes\NIP_MSU7",
        r"C:\genome\NIP_MSU7",
    ])
    seen: set[str] = set()
    for d in cands:
        nd = os.path.normcase(os.path.abspath(d))
        if nd in seen or not os.path.isdir(d):
            continue
        seen.add(nd)
        fa = os.path.join(d, "NIP_MSU7.fa")
        gff = os.path.join(d, "NIP_MSU7.gff3")
        if os.path.isfile(fa) and os.path.isfile(gff):
            return fa, gff
    return "", ""


def _parse_longest_cds_by_gene(
    gff_path: str,
    target_genes: Optional[set[str]] = None,
) -> tuple[dict[str, tuple[str, str, list[tuple[int, int]]]], dict[str, str]]:
    """流式扫描 GFF3，返回 {norm_gene_id: (norm_chrom, strand, sorted_cds_exons)} 与 {norm_gene_id: desc}。"""
    targets = {normalize_gene_key(g) for g in target_genes if g} if target_genes else None
    gene_desc: dict[str, str] = {}
    tx_to_gene: dict[str, str] = {}
    tx_meta: dict[str, tuple[str, str, list[tuple[int, int]]]] = {}

    with _open_text_auto(gff_path) as fh:
        for line in fh:
            if line.startswith("##FASTA"):
                break
            if not line or line.startswith("#"):
                continue
            cols = line.rstrip("\r\n").split("\t")
            if len(cols) < 9:
                continue
            ftype = cols[2].lower()
            if ftype not in ("gene", "mrna", "transcript", "cds"):
                continue
            attrs: dict[str, str] = {}
            for seg in cols[8].split(";"):
                if "=" in seg:
                    ak, av = seg.split("=", 1)
                    attrs[ak.strip()] = av.strip()
            if ftype == "gene":
                gid = normalize_gene_key(attrs.get("ID") or attrs.get("Name") or attrs.get("gene_id") or "")
                if not gid or (targets is not None and gid not in targets):
                    continue
                for dk in ("Note", "description", "product", "Description"):
                    if attrs.get(dk):
                        d = _clean_desc(attrs[dk])
                        if d:
                            gene_desc[gid] = d
                            break
            elif ftype in ("mrna", "transcript"):
                tid = (attrs.get("ID") or attrs.get("transcript_id") or "").strip()
                parent = normalize_gene_key((attrs.get("Parent") or attrs.get("gene_id") or "").split(",")[0])
                if not tid or not parent:
                    continue
                if targets is not None and parent not in targets:
                    continue
                tx_to_gene[tid] = parent
            elif ftype == "cds":
                parents = [p.strip() for p in (attrs.get("Parent") or attrs.get("transcript_id") or "").split(",") if p.strip()]
                if not parents:
                    continue
                try:
                    s1, e1 = int(cols[3]), int(cols[4])
                except ValueError:
                    continue
                ch = cols[0].strip()
                st = cols[6].strip() or "+"
                for p in parents:
                    gid = tx_to_gene.get(p)
                    if gid is None:
                        cand = normalize_gene_key(p)
                        if targets is None or cand in targets:
                            gid = cand
                            tx_to_gene[p] = gid
                        else:
                            continue
                    if p not in tx_meta:
                        tx_meta[p] = (ch, st, [])
                    tx_meta[p][2].append((s1, e1))

    best_cds: dict[str, tuple[str, str, list[tuple[int, int]]]] = {}
    best_len: dict[str, int] = {}
    for tid, (ch, st, exons) in tx_meta.items():
        gid = tx_to_gene.get(tid)
        if not gid or not exons:
            continue
        tot = sum(e - s + 1 for s, e in exons)
        if tot > best_len.get(gid, 0):
            best_len[gid] = tot
            ex_sorted = sorted(exons)
            best_cds[gid] = (ch, st, ex_sorted)
    return best_cds, gene_desc


def _extract_cds_seqs(
    fa_path: str,
    cds_by_gene: dict[str, tuple[str, str, list[tuple[int, int]]]],
) -> dict[str, str]:
    """按需读取 FASTA 中涉及的染色体并拼接基因 5'->3' CDS 序列。"""
    needed_chroms = {ch for ch, _, _ in cds_by_gene.values()}
    if not needed_chroms:
        return {}
    by_chrom: dict[str, list[tuple[str, str, list[tuple[int, int]]]]] = {}
    for gid, (ch, st, exons) in cds_by_gene.items():
        by_chrom.setdefault(ch, []).append((gid, st, exons))

    out: dict[str, str] = {}
    cur_chrom = ""
    buf: list[str] = []

    def _flush() -> None:
        if not cur_chrom or cur_chrom not in by_chrom:
            return
        cseq = "".join(buf).upper()
        clen = len(cseq)
        for gid, st, exons in by_chrom[cur_chrom]:
            parts = [cseq[max(0, s1 - 1) : min(clen, e1)] for s1, e1 in exons]
            joined = "".join(parts)
            if st == "-":
                joined = _revcomp_dna(joined)
            if joined:
                out[gid] = joined

    with _open_text_auto(fa_path) as fh:
        for raw in fh:
            line = raw.strip()
            if not line:
                continue
            if line.startswith(">"):
                _flush()
                cur_chrom = line[1:].strip().split()[0]
                buf = []
            elif cur_chrom in needed_chroms:
                buf.append(line)
    _flush()
    return out


def _sample_kmers(seq: str, k: int = 21, max_kmers: int = 12) -> list[str]:
    n = len(seq)
    if n < k:
        return []
    limit = n - k + 1
    if limit <= max_kmers:
        step = 1
    else:
        step = max(1, limit // max_kmers)
    kms: list[str] = []
    seen: set[str] = set()
    for pos in range(0, limit, step):
        km = seq[pos : pos + k]
        if "N" in km or km in seen:
            continue
        seen.add(km)
        kms.append(km)
        if len(kms) >= max_kmers:
            break
    return kms


def _ensure_nip_msu7_ortholog_db(nip_fa: str, nip_gff: str) -> str:
    """构建或校验 NIP_MSU7 CDS 21-mer 离线同源检索 SQLite 缓存。"""
    db_path = _ORTHOLOG_CACHE_PATH
    try:
        st_fa = os.stat(nip_fa)
        st_gf = os.stat(nip_gff)
    except OSError:
        return ""
    if os.path.isfile(db_path):
        try:
            conn = sqlite3.connect(db_path, timeout=5)
            try:
                row = conn.execute(
                    "SELECT schema_ver, fa_size, fa_mtime, gf_size, gf_mtime FROM meta LIMIT 1"
                ).fetchone()
                if row and row == (
                    _ORTHOLOG_SCHEMA_VER,
                    int(st_fa.st_size),
                    int(getattr(st_fa, "st_mtime_ns", int(st_fa.st_mtime * 1e9))),
                    int(st_gf.st_size),
                    int(getattr(st_gf, "st_mtime_ns", int(st_gf.st_mtime * 1e9))),
                ):
                    return db_path
            finally:
                conn.close()
        except Exception:
            pass

    cds_by_gene, gene_desc = _parse_longest_cds_by_gene(nip_gff)
    cds_by_gene = {
        gid: (_normalize_rice_chrom(ch), st, ex)
        for gid, (ch, st, ex) in cds_by_gene.items()
        if _normalize_rice_chrom(ch).startswith("Chr")
    }
    # 按原始染色体名提取序列，再以归一化 Chr1..12 入库
    raw_cds_map, _ = _parse_longest_cds_by_gene(nip_gff)
    raw_cds_map = {gid: v for gid, v in raw_cds_map.items() if gid in cds_by_gene}
    cds_seqs = _extract_cds_seqs(nip_fa, raw_cds_map)

    os.makedirs(os.path.dirname(db_path), exist_ok=True)
    tmp_db = db_path + ".tmp"
    if os.path.exists(tmp_db):
        os.remove(tmp_db)
    conn = sqlite3.connect(tmp_db)
    try:
        conn.execute("PRAGMA journal_mode=OFF")
        conn.execute("PRAGMA synchronous=OFF")
        conn.execute(
            "CREATE TABLE meta (schema_ver INTEGER, fa_size INTEGER, fa_mtime INTEGER, gf_size INTEGER, gf_mtime INTEGER)"
        )
        conn.execute(
            "CREATE TABLE genes (msu_id TEXT PRIMARY KEY, chrom TEXT, desc TEXT, n_kmers INTEGER)"
        )
        conn.execute("CREATE TABLE kmers (chrom TEXT, kmer TEXT, msu_id TEXT)")
        gene_rows = []
        kmer_rows = []
        for gid, seq in cds_seqs.items():
            ch = cds_by_gene[gid][0]
            kms = _sample_kmers(seq, k=21, max_kmers=12)
            if not kms:
                continue
            gene_rows.append((gid, ch, gene_desc.get(gid, ""), len(kms)))
            for km in kms:
                kmer_rows.append((ch, km, gid))
        conn.executemany("INSERT INTO genes VALUES (?, ?, ?, ?)", gene_rows)
        conn.executemany("INSERT INTO kmers VALUES (?, ?, ?)", kmer_rows)
        conn.execute("CREATE INDEX idx_kmers_ck ON kmers(chrom, kmer)")
        conn.execute(
            "INSERT INTO meta VALUES (?, ?, ?, ?, ?)",
            (
                _ORTHOLOG_SCHEMA_VER,
                int(st_fa.st_size),
                int(getattr(st_fa, "st_mtime_ns", int(st_fa.st_mtime * 1e9))),
                int(st_gf.st_size),
                int(getattr(st_gf, "st_mtime_ns", int(st_gf.st_mtime * 1e9))),
            ),
        )
        conn.commit()
    finally:
        conn.close()
    os.replace(tmp_db, db_path)
    return db_path


def resolve_rice_cultivar_orthologs(
    ref_path: str,
    gff_path: str,
    gene_ids: set[str],
) -> dict[str, dict[str, Any]]:
    """将水稻品种基因组 ID（如 OsZH11G/Os9311G/OsR498G/OsZS97_/OsMH63_）离线映射至 NIP_MSU7 (LOC_Os)。"""
    if not gene_ids:
        return {}

    from app.rice_ortholog_kb import lookup_rice_ortholog

    results: dict[str, dict[str, Any]] = {}
    unresolved: set[str] = set()
    for g in gene_ids:
        if not g:
            continue
        ng = normalize_gene_key(g)
        if _infer_species_from_id(g) != "rice" or ng.startswith("LOC_OS"):
            continue
        oid, odesc = lookup_rice_ortholog(g)
        if oid and oid.upper().startswith("LOC_OS"):
            results[ng] = {
                "msu_id": oid,
                "match_pct": 100.0,
                "msu_desc": odesc,
                "source": "builtin_ortholog_kb",
            }
        else:
            unresolved.add(ng)

    if not unresolved:
        return results
    if not (ref_path and gff_path and os.path.isfile(ref_path) and os.path.isfile(gff_path)):
        return results
    nip_fa, nip_gff = _find_local_nip_msu7(ref_path)
    if not nip_fa or not nip_gff:
        return results

    norm_targets = unresolved
    if not norm_targets:
        return results

    db_path = _ensure_nip_msu7_ortholog_db(nip_fa, nip_gff)
    if not db_path:
        return results

    cds_map, _ = _parse_longest_cds_by_gene(gff_path, target_genes=norm_targets)
    if not cds_map:
        return results
    cds_seqs = _extract_cds_seqs(ref_path, cds_map)
    if not cds_seqs:
        return results

    conn = sqlite3.connect(db_path, timeout=5)
    try:
        for gid, seq in cds_seqs.items():
            if len(seq) < 21:
                continue
            ch = _normalize_rice_chrom(cds_map[gid][0])
            kms = list({seq[i : i + 21] for i in range(0, len(seq) - 20, 3) if "N" not in seq[i : i + 21]})
            if not kms:
                continue
            counts: dict[str, int] = {}
            for off in range(0, len(kms), 400):
                chunk = kms[off : off + 400]
                placeholders = ",".join("?" for _ in chunk)
                sql = (
                    f"SELECT msu_id, COUNT(*) AS cnt FROM kmers "
                    f"WHERE chrom = ? AND kmer IN ({placeholders}) "
                    f"GROUP BY msu_id"
                )
                for m_id, cnt in conn.execute(sql, [ch, *chunk]):
                    counts[str(m_id)] = counts.get(str(m_id), 0) + int(cnt)
            if not counts:
                continue
            msu_id, hits = max(counts.items(), key=lambda x: x[1])
            g_row = conn.execute("SELECT desc, n_kmers FROM genes WHERE msu_id = ?", (msu_id,)).fetchone()
            denom = max(1, int(g_row[1]) if g_row and g_row[1] else 12)
            if hits < 3 or (hits / denom) < 0.25:
                continue
            msu_desc = str(g_row[0]) if g_row and g_row[0] else ""
            match_pct = round(min(100.0, 100.0 * hits / denom), 1)
            results[gid] = {
                "msu_id": msu_id,
                "match_pct": match_pct,
                "msu_desc": msu_desc,
            }
    finally:
        conn.close()
    return results


def lookup_cloned_gene_brief(gene_id: str) -> Optional[dict[str, Any]]:
    """按标准化基因 ID 查询内置克隆基因表型简报（兼容跨格式变体与 RAP↔MSU 互转）。"""
    global _CLONED_BRIEF_CACHE
    _ensure_loaded()
    with _CLONED_BRIEF_LOCK:
        if _CLONED_BRIEF_CACHE is None:
            cache: dict[str, dict[str, Any]] = {}
            if os.path.isfile(_CLONED_KB_PATH):
                try:
                    with gzip.open(_CLONED_KB_PATH, "rt", encoding="utf-8") as fh:
                        raw = json.load(fh)
                    for item in raw.get("genes") or raw.get("entries") or []:
                        if not isinstance(item, dict):
                            continue
                        for kfield in ("m", "r", "id", "msu_id", "rap_id", "locus_id", "gene_id"):
                            kv = normalize_gene_key(str(item.get(kfield) or ""))
                            if kv and kv not in cache:
                                cache[kv] = item
                except Exception:
                    pass
            _CLONED_BRIEF_CACHE = cache

    k = normalize_gene_key(gene_id)
    if not k:
        return None
    item = None
    cands: list[str] = list(_canonical_variants(k))
    if k in _RAP_TO_MSU:
        cands.append(_RAP_TO_MSU[k])
    if k in _MSU_TO_RAP:
        cands.append(_MSU_TO_RAP[k])
    for ck in cands:
        item = _CLONED_BRIEF_CACHE.get(ck)
        if item:
            break
    if not item:
        return None

    sp = str(item.get("species") or item.get("sp") or "rice").lower()
    sp_zh = _SPECIES_ZH_MAP.get(sp, sp)
    symbol = str(item.get("symbol") or item.get("s") or "")
    cats = item.get("c") if isinstance(item.get("c"), list) else []
    primary_cat = str(item.get("primary_category_id") or item.get("primary_category") or (cats[0] if cats else "") or "")
    primary_cat_zh = str(item.get("primary_category_zh") or "")
    if not primary_cat_zh and primary_cat:
        try:
            from app.trait_constants import TRAIT_CAT_MAP

            cat_info = TRAIT_CAT_MAP.get(primary_cat) or {}
            primary_cat_zh = str(cat_info.get("label_zh") or "")
        except Exception:
            primary_cat_zh = ""
    if not primary_cat_zh:
        primary_cat_zh = "已克隆功能基因"

    summary = str(item.get("phenotype_summary") or "").strip()
    if not summary:
        parts: list[str] = []
        full_name = str(item.get("n") or "").strip()
        trait_cls = str(item.get("tc") or "").strip()
        pheno_txt = str(item.get("p") or "").strip()
        if symbol:
            parts.append(symbol)
        if full_name:
            parts.append(full_name)
        if pheno_txt:
            parts.append(pheno_txt[:140])
        elif trait_cls:
            parts.append(trait_cls[:120])
        summary = " · ".join(parts)

    return {
        "symbol": symbol,
        "species": sp,
        "species_zh": str(item.get("species_zh") or sp_zh),
        "best_tier": str(item.get("best_tier") or item.get("correlation_tier") or "A").upper(),
        "primary_category": primary_cat,
        "primary_category_id": primary_cat,
        "primary_category_zh": primary_cat_zh,
        "phenotype_summary": summary,
        "msu_id": str(item.get("msu_id") or item.get("m") or ""),
        "rap_id": str(item.get("rap_id") or item.get("r") or ""),
    }


def lookup_gene_ortholog(gene_id: str, gene_name: str = "") -> Optional[dict[str, Any]]:
    """通用查询基因的同物种品种或跨物种直系同源参考基因信息。"""
    if not gene_id:
        return None
    sp = _infer_species_from_id(gene_id)
    if sp == "rice" and not normalize_gene_key(gene_id).startswith("LOC_OS"):
        from app.rice_ortholog_kb import lookup_rice_ortholog

        oid, odesc = lookup_rice_ortholog(gene_id, gene_name)
        if oid:
            return {
                "ortholog_id": oid,
                "ortholog_species": "rice",
                "match_pct": 100.0,
                "desc": odesc,
                "source": "rice_cultivar_kb",
            }
    kb = lookup_protein_kb(gene_id)
    if kb and kb.get("o"):
        oid = str(kb["o"]).strip()
        if oid:
            osp = _infer_species_from_id(oid)
            return {
                "ortholog_id": oid,
                "ortholog_species": osp,
                "match_pct": float(kb.get("op") or 0.0),
                "desc": str(kb.get("d") or ""),
                "source": "biomart_compara",
            }
    return None


def format_gene_fallback_desc(gene_id: str, gene_name: str = "") -> str:
    """当 GFF3 缺失 Note= 时，为所有常用作物与水稻品种生成回退基因功能描述。"""
    from app.rice_ortholog_kb import format_rice_fallback_desc

    rice_fb = format_rice_fallback_desc(gene_id, gene_name)
    if rice_fb:
        return rice_fb
    kb = lookup_protein_kb(gene_id)
    if not kb:
        return ""
    desc = str(kb.get("d") or "").strip()
    sym = str(kb.get("sym") or "").strip()
    oid = str(kb.get("o") or "").strip()
    if desc and not _is_generic_desc(desc):
        if sym and sym.upper() not in desc.upper() and sym.upper() != normalize_gene_key(gene_id):
            return f"{desc} ({sym})"
        if oid:
            return f"{desc} (同源: {oid})"
        return desc
    if oid:
        cloned = lookup_cloned_gene_brief(oid)
        if cloned and cloned.get("phenotype_summary"):
            return f"{cloned['phenotype_summary'][:100]} (同源: {oid})"
        return f"直系同源基因 ({oid})"
    if sym and sym.upper() != normalize_gene_key(gene_id):
        return sym
    doms = kb.get("dom") or []
    if doms:
        dom_names: list[str] = []
        for d in doms:
            if len(d) >= 3:
                dn = str(d[2] or d[1] or d[0] or "").strip()
                if dn and dn not in dom_names:
                    dom_names.append(dn)
            if len(dom_names) >= 2:
                break
        if dom_names:
            return f"结构域: {' / '.join(dom_names)}"
    return ""


def annotate_gene_protein(
    gene_id: str,
    hgvs_p: str = "",
    impact: str = "",
    gff_meta_entry: Optional[dict[str, Any]] = None,
    species_hint: str = "",
    pheno_hit: Optional[dict[str, Any]] = None,
    ortholog_info: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """融合离线 Pfam/InterPro 结构域库、GFF3 功能描述、多作物同源映射、Grantham 距离与外链。"""
    eff_pheno = pheno_hit or (ortholog_info or {}).get("cloned_hit")
    kb = lookup_protein_kb(gene_id, pheno_hit=eff_pheno)
    ortho_id = ""
    ortho_sp = ""
    ortho_pct = 0.0
    if ortholog_info and ortholog_info.get("msu_id") and not normalize_gene_key(gene_id).startswith("LOC_OS"):
        ortho_id = str(ortholog_info["msu_id"])
        ortho_sp = str(ortholog_info.get("ortholog_species") or "rice")
        ortho_pct = float(ortholog_info.get("match_pct") or 0.0)
        if kb is None:
            kb = lookup_protein_kb(ortho_id, pheno_hit=eff_pheno)
    elif kb and kb.get("o"):
        ortho_id = str(kb["o"]).strip()
        ortho_sp = _infer_species_from_id(ortho_id)
        ortho_pct = float(kb.get("op") or 0.0)

    gff_desc = str((gff_meta_entry or {}).get("desc") or "")
    kb_desc = str((kb or {}).get("d") or "")
    ortho_desc = str((ortholog_info or {}).get("msu_desc") or "")
    desc = kb_desc if (kb_desc and not _is_generic_desc(kb_desc)) else (gff_desc or kb_desc or ortho_desc)
    if _is_generic_desc(desc) and gff_desc and len(gff_desc) > len(desc):
        desc = gff_desc
    if _is_generic_desc(desc) and ortho_desc:
        desc = ortho_desc

    aa_change = parse_hgvs_protein_change(hgvs_p, impact=impact)
    pos_aa = aa_change.get("pos_aa")
    is_trunc = aa_change.get("grantham_tier") == "truncating"

    raw_doms = (kb or {}).get("dom") or []
    prot_len = int((kb or {}).get("l") or (gff_meta_entry or {}).get("cds_aa_len") or 0)
    max_dom_end = max([int(d[4]) for d in raw_doms if len(d) >= 5] + [0])
    if max_dom_end > prot_len:
        prot_len = max_dom_end
    if pos_aa and pos_aa > prot_len:
        prot_len = pos_aa

    domains: list[dict[str, Any]] = []
    domain_hits: list[dict[str, Any]] = []
    for d in raw_doms:
        if len(d) < 5:
            continue
        ipr, pf, name, st, ed = str(d[0]), str(d[1]), str(d[2]), int(d[3]), int(d[4])
        hit = False
        if pos_aa:
            if st <= pos_aa <= ed:
                hit = True
            elif is_trunc and pos_aa <= ed:
                hit = True
        item = {"ipr": ipr, "pfam": pf, "name": name or pf or ipr, "start": st, "end": ed, "hit": hit}
        domains.append(item)
        if hit:
            domain_hits.append(item)

    uniprot_id = str((kb or {}).get("u") or "")
    species = _infer_species(gene_id, kb, eff_pheno, species_hint)
    if ortho_id and not ortho_sp:
        ortho_sp = _infer_species_from_id(ortho_id)
    svg = render_domain_lollipop_svg(prot_len, domains, pos_aa=pos_aa, hgvs_p=hgvs_p) if (prot_len > 0 and (domains or pos_aa)) else ""
    link_gene = ortho_id if (ortho_id and ortho_sp == species) else gene_id
    links = _build_external_links(link_gene, species, uniprot_id, domains, kb)

    cloned_hit = (ortholog_info or {}).get("cloned_hit")
    if cloned_hit is None and not pheno_hit:
        direct_cloned = lookup_cloned_gene_brief(gene_id)
        if direct_cloned:
            cloned_hit = direct_cloned
        elif ortho_id:
            ortho_cloned = lookup_cloned_gene_brief(ortho_id)
            if ortho_cloned:
                ortho_sp_zh = _SPECIES_ZH_MAP.get(ortho_sp, ortho_sp)
                cloned_hit = {
                    **ortho_cloned,
                    "via_ortholog": True,
                    "ortholog_id": ortho_id,
                    "ortholog_species": ortho_sp,
                    "ortholog_species_zh": ortho_sp_zh,
                }
                if _is_generic_desc(desc) and ortho_cloned.get("phenotype_summary"):
                    desc = f"{ortho_cloned['phenotype_summary'][:100]}"

    return {
        "desc": desc,
        "protein_len": prot_len,
        "uniprot_id": uniprot_id,
        "species": species,
        "aa_change": aa_change,
        "domains": domains,
        "domain_hits": domain_hits,
        "has_domain_hit": bool(domain_hits),
        "domain_svg": svg,
        "external_links": links,
        "ortholog_id": ortho_id,
        "ortholog_species": ortho_sp,
        "ortholog_match_pct": ortho_pct,
        "cloned_hit": cloned_hit,
    }


def build_viewer_gene_meta(
    gene_ids: list[str] | set[str],
    gff_path: Optional[str] = None,
    pheno_map: Optional[dict[str, dict[str, Any]]] = None,
) -> dict[str, dict[str, Any]]:
    """为 SNPindexViewer 生成轻量级基因蛋白功能与结构域字典（键为标准化大写基因 ID）。"""
    clean_ids = [g for g in gene_ids if g and str(g).strip() not in (".", "-")]
    if not clean_ids:
        return {}
    gff_meta = extract_gff_gene_meta(gff_path, target_genes=set(clean_ids)) if gff_path else {}
    rice_unresolved = {
        str(raw)
        for raw in clean_ids
        if _infer_species_from_id(str(raw)) == "rice"
        and not normalize_gene_key(str(raw)).startswith("LOC_OS")
    }
    orthologs = resolve_rice_cultivar_orthologs("", "", rice_unresolved) if rice_unresolved else {}
    out: dict[str, dict[str, Any]] = {}
    for raw in clean_ids:
        k = normalize_gene_key(str(raw))
        if not k or k in out:
            continue
        oinfo = orthologs.get(k)
        ph = (pheno_map or {}).get(k.lower())
        if not ph and oinfo and oinfo.get("msu_id"):
            ph = (pheno_map or {}).get(str(oinfo["msu_id"]).lower())
        info = annotate_gene_protein(k, gff_meta_entry=gff_meta.get(k), pheno_hit=ph, ortholog_info=oinfo)
        if not (info["desc"] or info["domains"] or info["protein_len"] or info["uniprot_id"] or ph):
            continue
        entry: dict[str, Any] = {}
        if info["desc"]:
            entry["desc"] = info["desc"]
        if info["protein_len"]:
            entry["len"] = info["protein_len"]
        if info["uniprot_id"]:
            entry["u"] = info["uniprot_id"]
        if info["species"]:
            entry["sp"] = info["species"]
        if info["domains"]:
            entry["dom"] = [
                [d["ipr"], d["pfam"], d["name"], d["start"], d["end"]]
                for d in info["domains"]
            ]
        if ph:
            entry["cloned"] = {
                "sym": str(ph.get("symbol") or ""),
                "tier": str(ph.get("best_tier") or ph.get("correlation_tier") or "B").upper(),
                "cat": str(ph.get("primary_category_zh") or ""),
                "sum": str(ph.get("phenotype_summary") or "")[:160],
            }
        out[k] = entry
    return out
