"""跨模块共享的农艺表型大类常量（消除 protein_annotator 与 phenotype_linker 循环导入）。"""

from __future__ import annotations

from app.kb_builder import TRAIT_CATEGORY_RULES

TRAIT_CATEGORIES: list[dict[str, str]] = [
    {"id": cid, "label_zh": zh, "label_en": en}
    for cid, zh, en, _kws in TRAIT_CATEGORY_RULES
] + [
    {"id": "other_cloned", "label_zh": "其他已克隆功能基因", "label_en": "Other Cloned Genes"},
]

TRAIT_CAT_MAP: dict[str, dict[str, str]] = {c["id"]: c for c in TRAIT_CATEGORIES}
