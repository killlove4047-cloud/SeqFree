"""内置水稻多品种同源编号与功能摘要查询模块（ZH11 / R498 / MH63RS3 / ZS97RS3 / 93-11 → LOC_Os）。"""

from __future__ import annotations

import gzip
import json
import os
import re
import threading
from typing import Any

_KB_LOCK = threading.Lock()
_KB_CACHE: dict[str, Any] | None = None

_PREFIX_RE = re.compile(r"^(?:gene|transcript|mrna|cds):", re.IGNORECASE)
_ISOFORM_RE = re.compile(r"(?:\.T\d+|\.P\d+|\.\d+|-mRNA-\d+|-T[A-Z0-9]+|-P[A-Z0-9]+)$", re.IGNORECASE)
_MH_ZS_T_RE = re.compile(r"^(OS(?:MH63|ZS97)_\d{2})T(\d+)$", re.IGNORECASE)
_RICE_ID_HINT_RE = re.compile(
    r"^(?:LOC_OS\d{2}G|OS\d{2}G|OSZH11G|OSR498G|OS9311G|OSMH63_|OSZS97_|OSIR64_|OSN22_|OSAZU_|MH\d{2}[GT]|ZS\d{2}[GT]|BGIOSGA)",
    re.IGNORECASE,
)


def _kb_path() -> str:
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "rice_cultivar_orthologs_kb.json.gz")


def _load_rice_ortholog_kb() -> dict[str, Any]:
    global _KB_CACHE
    with _KB_LOCK:
        if _KB_CACHE is None:
            path = _kb_path()
            if not os.path.isfile(path):
                _KB_CACHE = {"msu_ids": [], "msu_descs": {}, "gene_to_msu": {}, "cultivar_counts": {}}
            else:
                with gzip.open(path, "rt", encoding="utf-8") as fh:
                    raw = json.load(fh)
                _KB_CACHE = raw if isinstance(raw, dict) else {"msu_ids": [], "msu_descs": {}, "gene_to_msu": {}, "cultivar_counts": {}}
        return _KB_CACHE


def get_rice_ortholog_kb_stats() -> dict[str, Any]:
    """返回内置水稻多品种同源库统计摘要。"""
    kb = _load_rice_ortholog_kb()
    return {
        "version": kb.get("version", ""),
        "reference": kb.get("reference", "NIP_MSU7"),
        "cultivar_counts": dict(kb.get("cultivar_counts") or {}),
        "total_mapped_genes": len(kb.get("gene_to_msu") or {}),
        "total_msu_descs": len(kb.get("msu_descs") or {}),
    }


def normalize_rice_gene_id(raw: str) -> list[str]:
    """将水稻基因/转录本 ID 归一化为按优先级排列的候选查询键列表。"""
    s = (raw or "").strip()
    if not s:
        return []
    s = _PREFIX_RE.sub("", s)
    if "," in s:
        s = s.split(",", 1)[0].strip()
    up = s.upper()
    cands: list[str] = []

    def _add(k: str) -> None:
        if k and k not in cands:
            cands.append(k)

    _add(up)
    stripped = _ISOFORM_RE.sub("", up)
    if stripped != up:
        _add(stripped)
        stripped2 = _ISOFORM_RE.sub("", stripped)
        if stripped2 != stripped:
            _add(stripped2)

    for key in list(cands):
        m = _MH_ZS_T_RE.match(key)
        if m:
            _add(f"{m.group(1)}G{m.group(2)}")
        # Strip .01 in OsZH11G0100000100.01 / OsR498G...
        if key.endswith(".01"):
            _add(key[:-3])

    return cands


def _resolve_msu_id(raw_val: Any, msu_ids: list[str]) -> str:
    if isinstance(raw_val, int):
        if 0 <= raw_val < len(msu_ids):
            return str(msu_ids[raw_val])
        return ""
    if isinstance(raw_val, str):
        return raw_val
    return ""


def lookup_rice_ortholog(gene_id: str, gene_name: str = "") -> tuple[str, str]:
    """查询水稻品种基因对应的 (LOC_Os ID, MSU 功能描述)；未命中返回 ('', '')。"""
    keys = normalize_rice_gene_id(gene_id)
    if gene_name and gene_name != gene_id:
        for k in normalize_rice_gene_id(gene_name):
            if k not in keys:
                keys.append(k)
    if not keys:
        return "", ""
    if not any(_RICE_ID_HINT_RE.match(k) for k in keys):
        return "", ""

    kb = _load_rice_ortholog_kb()
    msu_descs: dict[str, str] = kb.get("msu_descs") or {}
    gene_to_msu: dict[str, Any] = kb.get("gene_to_msu") or {}
    msu_ids: list[str] = kb.get("msu_ids") or []

    # 若本身已是 LOC_Os ID，直接查功能描述
    for k in keys:
        if k.startswith("LOC_OS"):
            canonical = "LOC_Os" + k[6:].lower()
            desc = msu_descs.get(canonical) or msu_descs.get(k) or ""
            if desc:
                return canonical, desc
            return canonical, ""

    for k in keys:
        raw_val = gene_to_msu.get(k)
        if raw_val is not None:
            msu_id = _resolve_msu_id(raw_val, msu_ids)
            if msu_id:
                desc = msu_descs.get(msu_id, "")
                return msu_id, desc
    return "", ""


def format_rice_fallback_desc(gene_id: str, gene_name: str = "") -> str:
    """格式化用于 GFF3 缺失 Note= 时的回退基因功能描述字符串。"""
    msu_id, desc = lookup_rice_ortholog(gene_id, gene_name)
    if not msu_id:
        return ""
    if desc:
        return f"{desc} ({msu_id})"
    return f"MSU 同源基因 ({msu_id})"
