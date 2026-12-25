"""常用作物参考基因组与 GFF3 注释库管理：覆盖水稻、玉米、小麦、大豆、番茄、油菜、棉花、花生、拟南芥等 23 套官方参考库。"""

from __future__ import annotations

import gzip
import json
import os
import shutil
import subprocess
import tarfile
import threading
import time
from typing import Any, Optional


# 作物大类定义（供前端标签页筛选展示）
CROP_CATEGORIES: list[dict[str, str]] = [
    {"id": "ALL", "label": "全部作物"},
    {"id": "ready", "label": "本机已就绪"},
    {"id": "rice", "label": "水稻 Rice"},
    {"id": "cereal", "label": "玉米/小麦/禾谷"},
    {"id": "oilseed", "label": "大豆/油菜/棉/花生"},
    {"id": "vegetable", "label": "番茄/黄瓜/茄科蔬菜"},
    {"id": "model", "label": "拟南芥模式植物"},
]

# 精选 23 套常用农作物与模式植物 SeqFree 官方参考基因组与 GFF3 注释（全部直链均已实测 HTTP 200 可用）
GENOME_CATALOG: list[dict[str, Any]] = [
    # ==================== 1. 水稻 Rice (8 套) ====================
    {
        "id": "nip_msu7",
        "crop": "rice",
        "crop_label": "水稻 · 粳稻",
        "species": "Oryza sativa (Japonica)",
        "name": "NIP 日本晴 · MSU RGAP v7.0",
        "short_name": "水稻 NIP (MSU7)",
        "subspecies": "japonica",
        "subspecies_label": "粳稻 Japonica",
        "recommended_tag": "国内最常用",
        "chrom_style": "Chr1 ~ Chr12",
        "gene_id_style": "LOC_Os01g...",
        "source": "四川农大 RiceRC / MSU RGAP v7.0",
        "size_hint": "下载 124 MB / 解压 441 MB",
        "summary": "国内水稻功能基因组与论文最常用版本（LOC_Os 编号），12 条主染色体序列与 IRGSP-1.0 完全一致（优先从四川农大 RiceRC 高速下载）。",
        "folder": "NIP_MSU7",
        "fasta_filename": "NIP_MSU7.fa",
        "gff_filename": "NIP_MSU7.gff3",
        "fasta_url": "https://ricerc.sicau.edu.cn/RiceRC/download/downloadFile?name=MSU.genome.tar.gz",
        "fasta_archive": "tar.gz:MSU.fa",
        "fasta_est_bytes": 115443263,
        "fasta_fallbacks": [
            {"url": "https://rice.uga.edu/pub/data/Eukaryotic_Projects/o_sativa/annotation_dbs/pseudomolecules/version_7.0/all.dir/all.chrs.con", "archive": "plain"},
        ],
        "gff_url": "https://ricerc.sicau.edu.cn/RiceRC/download/downloadFile?name=MSU.IGDBv1.Allset.gff.tar.gz",
        "gff_archive": "tar.gz:.gff",
        "gff_est_bytes": 8896613,
        "gff_fallbacks": [
            {"url": "https://rice.uga.edu/pub/data/Eukaryotic_Projects/o_sativa/annotation_dbs/pseudomolecules/version_7.0/all.dir/all.gff3", "archive": "plain"},
        ],
        "portal_url": "https://rice.uga.edu/",
    },
    {
        "id": "nip_rapdb",
        "crop": "rice",
        "crop_label": "水稻 · 粳稻",
        "species": "Oryza sativa (Japonica)",
        "name": "NIP 日本晴 · RAP-DB IRGSP-1.0",
        "short_name": "水稻 NIP (RAP-DB)",
        "subspecies": "japonica",
        "subspecies_label": "粳稻 Japonica",
        "recommended_tag": "国际金标准",
        "chrom_style": "chr01 ~ chr12",
        "gene_id_style": "Os01g...",
        "source": "RAP-DB (2025-03-19)",
        "size_hint": "下载 131 MB / 解压 404 MB",
        "summary": "国际水稻基因组标准参考版本（Os01g 编号），内置 2025 年最新代表转录本含完整 CDS 注释。",
        "folder": "NIP_IRGSP1.0_RAPDB",
        "fasta_filename": "IRGSP-1.0.fa",
        "gff_filename": "IRGSP-1.0_representative.gff3",
        "fasta_url": "https://rapdb.dna.naro.go.jp/download/archive/irgsp1/IRGSP-1.0_genome.fasta.gz",
        "fasta_archive": "gz",
        "fasta_est_bytes": 121184922,
        "gff_url": "https://rapdb.dna.naro.go.jp/download/archive/irgsp1/IRGSP-1.0_representative_2025-03-19.tar.gz",
        "gff_archive": "tar.gz:transcripts.gff",
        "gff_est_bytes": 16279411,
        "portal_url": "https://rapdb.dna.naro.go.jp/download/irgsp1.html",
    },
    {
        "id": "r498",
        "crop": "rice",
        "crop_label": "水稻 · 籼稻",
        "species": "Oryza sativa (Indica)",
        "name": "R498 蜀恢 498 · MBKbase IGDBv3",
        "short_name": "水稻 R498",
        "subspecies": "indica",
        "subspecies_label": "籼稻 Indica",
        "recommended_tag": "籼稻首选",
        "chrom_style": "Chr1 ~ Chr12",
        "gene_id_style": "OsR498G...",
        "source": "MBKbase / 四川农大 & 遗传发育所",
        "size_hint": "下载 256 MB / 解压 525 MB",
        "summary": "高质量籼稻参考基因组与 IGDBv3 注释，西南杂交稻恢复系及籼稻 EMS 突变体定位首选。",
        "folder": "R498",
        "fasta_filename": "R498_Chr.fa",
        "gff_filename": "R498_IGDBv3.gff3",
        "fasta_url": "https://www.mbkbase.org/download/mbkbase/R498_Chr.fasta.gz",
        "fasta_archive": "gz",
        "fasta_est_bytes": 109189343,
        "fasta_fallbacks": [
            {"url": "https://ricerc.sicau.edu.cn/RiceRC/download/downloadFile?name=R498.genome.tar.gz", "archive": "tar.gz:.genome"},
        ],
        "gff_url": "https://www.mbkbase.org/download/mbkbase/R498_IGDBv3_allset.gff",
        "gff_archive": "plain",
        "gff_est_bytes": 160042234,
        "gff_fallbacks": [
            {"url": "https://ricerc.sicau.edu.cn/RiceRC/download/downloadFile?name=R498.IGDBv1.Allset.gff.tar.gz", "archive": "tar.gz:.gff"},
        ],
        "portal_url": "https://www.mbkbase.org/download/mbkbase/",
    },
    {
        "id": "mh63rs3",
        "crop": "rice",
        "crop_label": "水稻 · 籼稻",
        "species": "Oryza sativa (Indica)",
        "name": "MH63RS3 明恢 63 · Gap-free T2T",
        "short_name": "水稻 MH63RS3",
        "subspecies": "indica",
        "subspecies_label": "籼稻 Indica",
        "recommended_tag": "无缺口 T2T",
        "chrom_style": "Chr01 ~ Chr12",
        "gene_id_style": "MH01t...",
        "source": "华中农大 Riceome / RIGW v3.0",
        "size_hint": "下载约 131 MB",
        "summary": "华中农业大学发布的明恢 63 无缺口参考基因组，适合杂交稻恢复系背景材料高精度比对（优先从 Riceome HTTPS 下载，含 Ensembl 回退源）。",
        "folder": "MH63RS3",
        "fasta_filename": "MH63RS3.fa",
        "gff_filename": "MH63RS3.gff3",
        "fasta_url": "https://riceome.hzau.edu.cn/download/MH63RS3.fasta.gz",
        "fasta_archive": "gz",
        "fasta_est_bytes": 117839153,
        "fasta_fallbacks": [
            {"url": "https://ftp.ensemblgenomes.ebi.ac.uk/pub/plants/release-60/fasta/oryza_sativa_mh63/dna/Oryza_sativa_mh63.MH63RS2.dna.toplevel.fa.gz", "archive": "gz"},
        ],
        "gff_url": "https://riceome.hzau.edu.cn/download/MH63RS3.gff",
        "gff_archive": "gz",
        "gff_est_bytes": 13450633,
        "gff_fallbacks": [
            {"url": "https://ftp.ensemblgenomes.ebi.ac.uk/pub/plants/release-60/gff3/oryza_sativa_mh63/Oryza_sativa_mh63.MH63RS2.60.gff3.gz", "archive": "gz"},
        ],
        "portal_url": "https://riceome.hzau.edu.cn/",
    },
    {
        "id": "zs97rs3",
        "crop": "rice",
        "crop_label": "水稻 · 籼稻",
        "species": "Oryza sativa (Indica)",
        "name": "ZS97RS3 珍汕 97 · Gap-free T2T",
        "short_name": "水稻 ZS97RS3",
        "subspecies": "indica",
        "subspecies_label": "籼稻 Indica",
        "recommended_tag": "无缺口 T2T",
        "chrom_style": "Chr01 ~ Chr12",
        "gene_id_style": "ZS01t...",
        "source": "华中农大 Riceome / RIGW v3.0",
        "size_hint": "下载约 131 MB",
        "summary": "华中农业大学发布的珍汕 97 无缺口参考基因组，适合籼稻保持系与传统杂交稻母本背景（优先从 Riceome HTTPS 下载，含 Ensembl 回退源）。",
        "folder": "ZS97RS3",
        "fasta_filename": "ZS97RS3.fa",
        "gff_filename": "ZS97RS3.gff3",
        "fasta_url": "https://riceome.hzau.edu.cn/download/ZS97RS3.fasta",
        "fasta_archive": "gz",
        "fasta_est_bytes": 117007531,
        "fasta_fallbacks": [
            {"url": "https://ftp.ensemblgenomes.ebi.ac.uk/pub/plants/release-60/fasta/oryza_sativa_zs97/dna/Oryza_sativa_zs97.ZS97RS3.dna.toplevel.fa.gz", "archive": "gz"},
        ],
        "gff_url": "https://riceome.hzau.edu.cn/download/ZS97RS3.gff",
        "gff_archive": "gz",
        "gff_est_bytes": 13952060,
        "gff_fallbacks": [
            {"url": "https://ftp.ensemblgenomes.ebi.ac.uk/pub/plants/release-60/gff3/oryza_sativa_zs97/Oryza_sativa_zs97.ZS97RS3.60.gff3.gz", "archive": "gz"},
        ],
        "portal_url": "https://riceome.hzau.edu.cn/",
    },
    {
        "id": "zh11",
        "crop": "rice",
        "crop_label": "水稻 · 粳稻",
        "species": "Oryza sativa (Japonica)",
        "name": "ZH11 中花 11 · 粳稻常用背景",
        "short_name": "水稻 ZH11",
        "subspecies": "japonica",
        "subspecies_label": "粳稻 Japonica",
        "recommended_tag": "转基因/突变体库",
        "chrom_style": "Chr1 ~ Chr12",
        "gene_id_style": "OsZH11G...",
        "source": "四川农大 RiceRC / IGDBv1",
        "size_hint": "下载 120 MB / 解压 430 MB",
        "summary": "国内高频使用的粳稻转基因、CRISPR 与 EMS 突变体背景基因组（自动从四川农大 RiceRC 官方镜像下载，含完整 IGDBv1 注释）。",
        "folder": "ZH11",
        "fasta_filename": "ZH11.fa",
        "gff_filename": "ZH11.gff3",
        "fasta_url": "https://ricerc.sicau.edu.cn/RiceRC/download/downloadFile?name=ZH11.genome.tar.gz",
        "fasta_archive": "tar.gz:ZH11.genome",
        "fasta_est_bytes": 112141827,
        "fasta_fallbacks": [
            {"url": "https://www.mbkbase.org/ZH11/ZH11.genome.fasta.gz", "archive": "gz"},
        ],
        "gff_url": "https://ricerc.sicau.edu.cn/RiceRC/download/downloadFile?name=ZH11.IGDBv1.Allset.gff.tar.gz",
        "gff_archive": "tar.gz:.gff",
        "gff_est_bytes": 13784645,
        "portal_url": "https://ricerc.sicau.edu.cn/RiceRC/download/downloadBefore",
    },
    {
        "id": "9311_ricerc",
        "crop": "rice",
        "crop_label": "水稻 · 籼稻",
        "species": "Oryza sativa (Indica)",
        "name": "93-11 扬稻 6 号 · 四川农大 RiceRC 高质量组装",
        "short_name": "水稻 93-11 (RiceRC)",
        "subspecies": "indica",
        "subspecies_label": "籼稻 Indica",
        "recommended_tag": "端粒级三代组装",
        "chrom_style": "Chr1 ~ Chr12",
        "gene_id_style": "Os9311G...",
        "source": "四川农大 RiceRC / IGDBv1",
        "size_hint": "下载 126 MB / 解压 551 MB",
        "summary": "四川农业大学水稻资源中心（RiceRC）发布的 93-11 高质量三代长读长染色体级参考基因组（含完整端粒与 12 条主染色体 Chr1~Chr12，替代旧版碎片草图）。",
        "folder": "9311_RiceRC",
        "fasta_filename": "9311_RiceRC.fa",
        "gff_filename": "9311_RiceRC.gff3",
        "fasta_url": "https://ricerc.sicau.edu.cn/RiceRC/download/downloadFile?name=9311.genome.tar.gz",
        "fasta_archive": "tar.gz:.genome",
        "fasta_est_bytes": 116733766,
        "gff_url": "https://ricerc.sicau.edu.cn/RiceRC/download/downloadFile?name=9311.IGDBv1.Allset.gff.tar.gz",
        "gff_archive": "tar.gz:.gff",
        "gff_est_bytes": 14764504,
        "portal_url": "https://ricerc.sicau.edu.cn/RiceRC/download/downloadBefore",
    },
    {
        "id": "nip_ensembl",
        "crop": "rice",
        "crop_label": "水稻 · 粳稻",
        "species": "Oryza sativa (Japonica)",
        "name": "NIP 日本晴 · Ensembl Plants r60",
        "short_name": "水稻 NIP (1~12)",
        "subspecies": "japonica",
        "subspecies_label": "粳稻 Japonica",
        "recommended_tag": "纯数字染色体",
        "chrom_style": "1 ~ 12",
        "gene_id_style": "Os01g...",
        "source": "Ensembl Plants Release 60",
        "size_hint": "下载约 122 MB",
        "summary": "若测序公司交付的日本晴 VCF 染色体名为 1、2、3…（不带 chr 前缀），请直接选用本套版本。",
        "folder": "NIP_Ensembl",
        "fasta_filename": "NIP_IRGSP1.0_Ensembl.fa",
        "gff_filename": "NIP_IRGSP1.0_Ensembl.gff3",
        "fasta_url": "https://ftp.ensemblgenomes.ebi.ac.uk/pub/plants/release-60/fasta/oryza_sativa/dna/Oryza_sativa.IRGSP-1.0.dna.toplevel.fa.gz",
        "fasta_archive": "gz",
        "fasta_est_bytes": 114731629,
        "gff_url": "https://ftp.ensemblgenomes.ebi.ac.uk/pub/plants/release-60/gff3/oryza_sativa/Oryza_sativa.IRGSP-1.0.60.gff3.gz",
        "gff_archive": "gz",
        "gff_est_bytes": 7299962,
        "portal_url": "https://plants.ensembl.org/Oryza_sativa/Info/Index",
    },

    # ==================== 2. 玉米 / 小麦 / 禾谷粮食 Cereals (5 套) ====================
    {
        "id": "maize_b73",
        "crop": "cereal",
        "crop_label": "玉米 Maize",
        "species": "Zea mays",
        "name": "玉米 B73 · Zm-B73-NAM-5.0 (v5)",
        "short_name": "玉米 B73 v5",
        "subspecies": "cereal",
        "subspecies_label": "禾谷类 · 玉米",
        "recommended_tag": "玉米最新金标准",
        "chrom_style": "1 ~ 10",
        "gene_id_style": "Zm00001eb...",
        "source": "Ensembl Plants Release 60",
        "size_hint": "下载 628 MB / 解压 2.2 GB",
        "summary": "玉米最权威 B73 RefGen_v5 参考基因组（约 2.18 Gb，10 条染色体），广泛用于玉米 EMS 与 BSA 定位。",
        "folder": "Maize_B73_v5",
        "fasta_filename": "Zea_mays_B73_v5.fa",
        "gff_filename": "Zea_mays_B73_v5.gff3",
        "fasta_url": "https://ftp.ensemblgenomes.ebi.ac.uk/pub/plants/release-60/fasta/zea_mays/dna/Zea_mays.Zm-B73-REFERENCE-NAM-5.0.dna.toplevel.fa.gz",
        "fasta_archive": "gz",
        "fasta_est_bytes": 645391865,
        "gff_url": "https://ftp.ensemblgenomes.ebi.ac.uk/pub/plants/release-60/gff3/zea_mays/Zea_mays.Zm-B73-REFERENCE-NAM-5.0.60.gff3.gz",
        "gff_archive": "gz",
        "gff_est_bytes": 12727562,
        "portal_url": "https://plants.ensembl.org/Zea_mays/Info/Index",
    },
    {
        "id": "wheat_iwgsc",
        "crop": "cereal",
        "crop_label": "小麦 Wheat",
        "species": "Triticum aestivum",
        "name": "普通小麦 · 中国春 IWGSC RefSeq",
        "short_name": "小麦 IWGSC",
        "subspecies": "cereal",
        "subspecies_label": "禾谷类 · 六倍体小麦",
        "recommended_tag": "大基因组注意磁盘",
        "chrom_style": "1A ~ 7D",
        "gene_id_style": "TraesCS...",
        "source": "Ensembl Plants Release 60",
        "size_hint": "下载 4.0 GB / 解压 14.5 GB",
        "summary": "六倍体普通小麦中国春标准参考基因组（A/B/D 共 21 条染色体），下载解压前请确保磁盘剩余 ≥ 20 GB。",
        "folder": "Wheat_IWGSC",
        "fasta_filename": "Triticum_aestivum_IWGSC.fa",
        "gff_filename": "Triticum_aestivum_IWGSC.gff3",
        "fasta_url": "https://ftp.ensemblgenomes.ebi.ac.uk/pub/plants/release-60/fasta/triticum_aestivum/dna/Triticum_aestivum.IWGSC.dna.toplevel.fa.gz",
        "fasta_archive": "gz",
        "fasta_est_bytes": 4294990673,
        "gff_url": "https://ftp.ensemblgenomes.ebi.ac.uk/pub/plants/release-60/gff3/triticum_aestivum/Triticum_aestivum.IWGSC.60.gff3.gz",
        "gff_archive": "gz",
        "gff_est_bytes": 24463854,
        "portal_url": "https://plants.ensembl.org/Triticum_aestivum/Info/Index",
    },
    {
        "id": "sorghum_v3",
        "crop": "cereal",
        "crop_label": "高粱 Sorghum",
        "species": "Sorghum bicolor",
        "name": "高粱 BTx623 · Sorghum_bicolor_NCBIv3",
        "short_name": "高粱 NCBIv3",
        "subspecies": "cereal",
        "subspecies_label": "禾谷类 · 高粱",
        "recommended_tag": "C4 禾谷标准",
        "chrom_style": "1 ~ 10",
        "gene_id_style": "SORBI_3...",
        "source": "Ensembl Plants Release 60",
        "size_hint": "下载 201 MB / 解压 709 MB",
        "summary": "高粱 BTx623 标准参考基因组与 GFF3 注释，适用于高粱抗旱、株高、粒型等性状 MutMap / QTL-seq。",
        "folder": "Sorghum_NCBIv3",
        "fasta_filename": "Sorghum_bicolor_NCBIv3.fa",
        "gff_filename": "Sorghum_bicolor_NCBIv3.gff3",
        "fasta_url": "https://ftp.ensemblgenomes.ebi.ac.uk/pub/plants/release-60/fasta/sorghum_bicolor/dna/Sorghum_bicolor.Sorghum_bicolor_NCBIv3.dna.toplevel.fa.gz",
        "fasta_archive": "gz",
        "fasta_est_bytes": 203131834,
        "gff_url": "https://ftp.ensemblgenomes.ebi.ac.uk/pub/plants/release-60/gff3/sorghum_bicolor/Sorghum_bicolor.Sorghum_bicolor_NCBIv3.60.gff3.gz",
        "gff_archive": "gz",
        "gff_est_bytes": 7583199,
        "portal_url": "https://plants.ensembl.org/Sorghum_bicolor/Info/Index",
    },
    {
        "id": "barley_morex3",
        "crop": "cereal",
        "crop_label": "大麦 Barley",
        "species": "Hordeum vulgare",
        "name": "大麦 Morex · MorexV3 最新组装",
        "short_name": "大麦 MorexV3",
        "subspecies": "cereal",
        "subspecies_label": "禾谷类 · 大麦",
        "recommended_tag": "新版 MorexV3",
        "chrom_style": "1H ~ 7H",
        "gene_id_style": "HORVU.MOREX...",
        "source": "Ensembl Plants Release 60",
        "size_hint": "下载 1.18 GB / 解压 4.2 GB",
        "summary": "二倍体大麦高质量 MorexV3 参考基因组（7 条染色体），下载解压前请确保磁盘剩余 ≥ 8 GB。",
        "folder": "Barley_MorexV3",
        "fasta_filename": "Hordeum_vulgare_MorexV3.fa",
        "gff_filename": "Hordeum_vulgare_MorexV3.gff3",
        "fasta_url": "https://ftp.ensemblgenomes.ebi.ac.uk/pub/plants/release-60/fasta/hordeum_vulgare/dna/Hordeum_vulgare.MorexV3_pseudomolecules_assembly.dna.toplevel.fa.gz",
        "fasta_archive": "gz",
        "fasta_est_bytes": 1258897143,
        "gff_url": "https://ftp.ensemblgenomes.ebi.ac.uk/pub/plants/release-60/gff3/hordeum_vulgare/Hordeum_vulgare.MorexV3_pseudomolecules_assembly.60.gff3.gz",
        "gff_archive": "gz",
        "gff_est_bytes": 6128374,
        "portal_url": "https://plants.ensembl.org/Hordeum_vulgare/Info/Index",
    },
    {
        "id": "foxtail_v2",
        "crop": "cereal",
        "crop_label": "谷子 Foxtail Millet",
        "species": "Setaria italica",
        "name": "谷子 / 小米 · Yugu1 v2.0",
        "short_name": "谷子 Yugu1 v2",
        "subspecies": "cereal",
        "subspecies_label": "禾谷类 · 谷子",
        "recommended_tag": "紧凑 C4 模式",
        "chrom_style": "I ~ IX",
        "gene_id_style": "SETIT_...",
        "source": "Ensembl Plants Release 60",
        "size_hint": "下载 124 MB / 解压 406 MB",
        "summary": "谷子（豫谷 1 号）紧凑二倍体参考基因组（约 400 Mb），非常适合 EMS 突变体高效 MutMap 克隆。",
        "folder": "Foxtail_Setaria_v2",
        "fasta_filename": "Setaria_italica_v2.fa",
        "gff_filename": "Setaria_italica_v2.gff3",
        "fasta_url": "https://ftp.ensemblgenomes.ebi.ac.uk/pub/plants/release-60/fasta/setaria_italica/dna/Setaria_italica.Setaria_italica_v2.0.dna.toplevel.fa.gz",
        "fasta_archive": "gz",
        "fasta_est_bytes": 123772935,
        "gff_url": "https://ftp.ensemblgenomes.ebi.ac.uk/pub/plants/release-60/gff3/setaria_italica/Setaria_italica.Setaria_italica_v2.0.60.gff3.gz",
        "gff_archive": "gz",
        "gff_est_bytes": 6490356,
        "portal_url": "https://plants.ensembl.org/Setaria_italica/Info/Index",
    },

    # ==================== 3. 大豆 / 油菜 / 棉花 / 花生 Oilseed & Cash Crops (4 套) ====================
    {
        "id": "soybean_w82",
        "crop": "oilseed",
        "crop_label": "大豆 Soybean",
        "species": "Glycine max",
        "name": "大豆 Williams 82 · Wm82.a6.v1 (T2T 无缺口)",
        "short_name": "大豆 Wm82.a6 T2T",
        "subspecies": "oilseed",
        "subspecies_label": "豆科 · 大豆",
        "recommended_tag": "T2T 无缺口",
        "chrom_style": "Gm01 ~ Gm20",
        "gene_id_style": "Glyma.01G...",
        "source": "SoyBase / LegumeInfo (Wm82.a6.v1)",
        "size_hint": "下载 260 MB / 解压 1.05 GB",
        "summary": "大豆 Williams 82 最新 T2T 无缺口高质量参考基因组（Wm82.a6.v1，20 条端粒到端粒染色体，Glyma 编号），支持直连 SoyBase 克隆基因库。",
        "folder": "Soybean_Wm82_a6_T2T",
        "fasta_filename": "Glycine_max_Wm82_a6.fa",
        "gff_filename": "Glycine_max_Wm82_a6.gff3",
        "fasta_url": "https://data.legumeinfo.org/Glycine/max/genomes/Wm82.gnm6.S97D/glyma.Wm82.gnm6.S97D.genome_main.fna.gz",
        "fasta_archive": "gz",
        "fasta_est_bytes": 255107209,
        "gff_url": "https://data.legumeinfo.org/Glycine/max/annotations/Wm82.gnm6.ann1.PKSW/glyma.Wm82.gnm6.ann1.PKSW.gene_models_main.gff3.gz",
        "gff_archive": "gz",
        "gff_est_bytes": 16995691,
        "portal_url": "https://www.soybase.org/",
    },
    {
        "id": "rapeseed_bnapus",
        "crop": "oilseed",
        "crop_label": "油菜 Rapeseed",
        "species": "Brassica napus",
        "name": "甘蓝型油菜 · Darmor-bzh (AST_v1)",
        "short_name": "油菜 B. napus",
        "subspecies": "oilseed",
        "subspecies_label": "油料 · 甘蓝型油菜",
        "recommended_tag": "油菜通用标准",
        "chrom_style": "A01~A10 / C01~C09",
        "gene_id_style": "BnaA01g...",
        "source": "Ensembl Plants Release 60",
        "size_hint": "下载 235 MB / 解压 850 MB",
        "summary": "异源四倍体甘蓝型油菜（A/C 共 19 条染色体）标准参考库，广泛用于油菜株型、花期、含油量 BSA 定位。",
        "folder": "Rapeseed_Bnapus",
        "fasta_filename": "Brassica_napus.fa",
        "gff_filename": "Brassica_napus.gff3",
        "fasta_url": "https://ftp.ensemblgenomes.ebi.ac.uk/pub/plants/release-60/fasta/brassica_napus/dna/Brassica_napus.AST_PRJEB5043_v1.dna.toplevel.fa.gz",
        "fasta_archive": "gz",
        "fasta_est_bytes": 226156055,
        "gff_url": "https://ftp.ensemblgenomes.ebi.ac.uk/pub/plants/release-60/gff3/brassica_napus/Brassica_napus.AST_PRJEB5043_v1.60.gff3.gz",
        "gff_archive": "gz",
        "gff_est_bytes": 20319991,
        "portal_url": "https://plants.ensembl.org/Brassica_napus/Info/Index",
    },
    {
        "id": "cotton_tm1",
        "crop": "oilseed",
        "crop_label": "陆地棉 Cotton",
        "species": "Gossypium hirsutum",
        "name": "陆地棉 TM-1 · NCBI RefSeq v2.1",
        "short_name": "陆地棉 TM-1",
        "subspecies": "oilseed",
        "subspecies_label": "纤维 · 四倍体陆地棉",
        "recommended_tag": "NCBI RefSeq",
        "chrom_style": "NC_053424.1...",
        "gene_id_style": "LOC107...",
        "source": "NCBI RefSeq (GCF_007990345.1)",
        "size_hint": "下载 704 MB / 解压 2.3 GB",
        "summary": "四倍体陆地棉 TM-1（A/D 亚组 26 条染色体）NCBI RefSeq 官方基因组与完整基因注释。",
        "folder": "Cotton_Ghirsutum_TM1",
        "fasta_filename": "Gossypium_hirsutum_TM1.fa",
        "gff_filename": "Gossypium_hirsutum_TM1.gff3",
        "fasta_url": "https://ftp.ncbi.nlm.nih.gov/genomes/all/GCF/007/990/345/GCF_007990345.1_Gossypium_hirsutum_v2.1/GCF_007990345.1_Gossypium_hirsutum_v2.1_genomic.fna.gz",
        "fasta_archive": "gz",
        "fasta_est_bytes": 708607260,
        "gff_url": "https://ftp.ncbi.nlm.nih.gov/genomes/all/GCF/007/990/345/GCF_007990345.1_Gossypium_hirsutum_v2.1/GCF_007990345.1_Gossypium_hirsutum_v2.1_genomic.gff.gz",
        "gff_archive": "gz",
        "gff_est_bytes": 29652802,
        "portal_url": "https://www.ncbi.nlm.nih.gov/datasets/genome/GCF_007990345.1/",
    },
    {
        "id": "peanut_tifrunner",
        "crop": "oilseed",
        "crop_label": "花生 Peanut",
        "species": "Arachis hypogaea",
        "name": "栽培花生 Tifrunner · NCBI RefSeq",
        "short_name": "花生 Tifrunner",
        "subspecies": "oilseed",
        "subspecies_label": "油料 · 四倍体花生",
        "recommended_tag": "NCBI RefSeq",
        "chrom_style": "NC_041849.1...",
        "gene_id_style": "LOC112...",
        "source": "NCBI RefSeq (GCF_003086295.2)",
        "size_hint": "下载 755 MB / 解压 2.5 GB",
        "summary": "栽培四倍体花生 Tifrunner（20 条染色体）NCBI 官方参考基因组与 GFF3 注释，适合花生基因定位与变异分析。",
        "folder": "Peanut_Tifrunner",
        "fasta_filename": "Arachis_hypogaea_Tifrunner.fa",
        "gff_filename": "Arachis_hypogaea_Tifrunner.gff3",
        "fasta_url": "https://ftp.ncbi.nlm.nih.gov/genomes/all/GCF/003/086/295/GCF_003086295.2_arahy.Tifrunner.gnm1.KYV3/GCF_003086295.2_arahy.Tifrunner.gnm1.KYV3_genomic.fna.gz",
        "fasta_archive": "gz",
        "fasta_est_bytes": 765639204,
        "fasta_fallbacks": [
            {"url": "https://data.legumeinfo.org/Arachis/hypogaea/genomes/Tifrunner.gnm1.KYV3/arahy.Tifrunner.gnm1.KYV3.genome_main.fna.gz", "archive": "gz"},
        ],
        "gff_url": "https://ftp.ncbi.nlm.nih.gov/genomes/all/GCF/003/086/295/GCF_003086295.2_arahy.Tifrunner.gnm1.KYV3/GCF_003086295.2_arahy.Tifrunner.gnm1.KYV3_genomic.gff.gz",
        "gff_archive": "gz",
        "gff_est_bytes": 26217958,
        "gff_fallbacks": [
            {"url": "https://data.legumeinfo.org/Arachis/hypogaea/annotations/Tifrunner.gnm1.ann1.CCJH/arahy.Tifrunner.gnm1.ann1.CCJH.gene_models_main.gff3.gz", "archive": "gz"},
        ],
        "portal_url": "https://www.ncbi.nlm.nih.gov/datasets/genome/GCF_003086295.2/",
    },

    # ==================== 4. 蔬菜园艺与茄科 Vegetables & Horticulture (5 套) ====================
    {
        "id": "tomato_sl3",
        "crop": "vegetable",
        "crop_label": "番茄 Tomato",
        "species": "Solanum lycopersicum",
        "name": "番茄 Heinz 1706 · SL4.0 (ITAG4.0 高质量)",
        "short_name": "番茄 SL4.0",
        "subspecies": "vegetable",
        "subspecies_label": "茄科 · 番茄",
        "recommended_tag": "PacBio 高质量版",
        "chrom_style": "SL4.0ch01 ~ SL4.0ch12",
        "gene_id_style": "Solyc01g...",
        "source": "Sol Genomics Network (SL4.0 / ITAG4.0)",
        "size_hint": "下载 276 MB / 解压 830 MB",
        "summary": "番茄 Heinz 1706 三代长读长高质量参考基因组（SL4.0 + ITAG4.0 注释，12 条染色体，Solyc 编号），显著减少旧版 SL3.0 组装缺口。",
        "folder": "Tomato_SL4",
        "fasta_filename": "Solanum_lycopersicum_SL4.fa",
        "gff_filename": "Solanum_lycopersicum_ITAG4.gff3",
        "fasta_url": "https://solgenomics.net/ftp/tomato_genome/assembly/build_4.00/S_lycopersicum_chromosomes.4.00.fa.gz",
        "fasta_archive": "gz",
        "fasta_est_bytes": 235901169,
        "gff_url": "https://solgenomics.net/ftp/tomato_genome/annotation/ITAG4.0_release/ITAG4.0_gene_models.gff",
        "gff_archive": "plain",
        "gff_est_bytes": 53605921,
        "portal_url": "https://solgenomics.net/organism/Solanum_lycopersicum/genome",
    },
    {
        "id": "cucumber_v2",
        "crop": "vegetable",
        "crop_label": "黄瓜 Cucumber",
        "species": "Cucumis sativus",
        "name": "黄瓜 9930 · ChineseLong (ASM407v2)",
        "short_name": "黄瓜 9930",
        "subspecies": "vegetable",
        "subspecies_label": "葫芦科 · 黄瓜",
        "recommended_tag": "轻量小基因组",
        "chrom_style": "1 ~ 7",
        "gene_id_style": "Csa_...",
        "source": "Ensembl Plants Release 60",
        "size_hint": "下载 60 MB / 解压 203 MB",
        "summary": "华北型黄瓜 9930 紧凑二倍体参考基因组（仅约 200 Mb，7 条染色体），非常适合黄瓜瓜型、苦味、抗病 MutMap。",
        "folder": "Cucumber_9930",
        "fasta_filename": "Cucumis_sativus_ASM407v2.fa",
        "gff_filename": "Cucumis_sativus_ASM407v2.gff3",
        "fasta_url": "https://ftp.ensemblgenomes.ebi.ac.uk/pub/plants/release-60/fasta/cucumis_sativus/dna/Cucumis_sativus.ASM407v2.dna.toplevel.fa.gz",
        "fasta_archive": "gz",
        "fasta_est_bytes": 58315578,
        "gff_url": "https://ftp.ensemblgenomes.ebi.ac.uk/pub/plants/release-60/gff3/cucumis_sativus/Cucumis_sativus.ASM407v2.60.gff3.gz",
        "gff_archive": "gz",
        "gff_est_bytes": 4104071,
        "portal_url": "https://plants.ensembl.org/Cucumis_sativus/Info/Index",
    },
    {
        "id": "cabbage_brapa",
        "crop": "vegetable",
        "crop_label": "大白菜 Cabbage",
        "species": "Brassica rapa",
        "name": "大白菜 Chiifu · Brapa_1.0",
        "short_name": "大白菜 Brapa",
        "subspecies": "vegetable",
        "subspecies_label": "十字花科 · 大白菜",
        "recommended_tag": "十字花科蔬菜",
        "chrom_style": "A01 ~ A10",
        "gene_id_style": "Bra00...",
        "source": "Ensembl Plants Release 60",
        "size_hint": "下载 88 MB / 解压 284 MB",
        "summary": "二倍体白菜/油菜 A 基因组标准参考（10 条染色体，约 284 Mb），适用于叶球、抽薹、雄性不育突变定位。",
        "folder": "Cabbage_Brapa",
        "fasta_filename": "Brassica_rapa_v1.fa",
        "gff_filename": "Brassica_rapa_v1.gff3",
        "fasta_url": "https://ftp.ensemblgenomes.ebi.ac.uk/pub/plants/release-60/fasta/brassica_rapa/dna/Brassica_rapa.Brapa_1.0.dna.toplevel.fa.gz",
        "fasta_archive": "gz",
        "fasta_est_bytes": 83867451,
        "gff_url": "https://ftp.ensemblgenomes.ebi.ac.uk/pub/plants/release-60/gff3/brassica_rapa/Brassica_rapa.Brapa_1.0.60.gff3.gz",
        "gff_archive": "gz",
        "gff_est_bytes": 8655851,
        "portal_url": "https://plants.ensembl.org/Brassica_rapa/Info/Index",
    },
    {
        "id": "potato_v3",
        "crop": "vegetable",
        "crop_label": "马铃薯 Potato",
        "species": "Solanum tuberosum",
        "name": "马铃薯 DM1-3 · SolTub_3.0",
        "short_name": "马铃薯 SolTub3",
        "subspecies": "vegetable",
        "subspecies_label": "茄科 · 马铃薯",
        "recommended_tag": "薯类主粮",
        "chrom_style": "1 ~ 12",
        "gene_id_style": "PGSC0003...",
        "source": "Ensembl Plants Release 60",
        "size_hint": "下载 207 MB / 解压 727 MB",
        "summary": "马铃薯单倍体 DM1-3 参考基因组（12 条染色体），广泛用于薯块发育、抗晚疫病与自交亲和性定位。",
        "folder": "Potato_SolTub3",
        "fasta_filename": "Solanum_tuberosum_SolTub3.fa",
        "gff_filename": "Solanum_tuberosum_SolTub3.gff3",
        "fasta_url": "https://ftp.ensemblgenomes.ebi.ac.uk/pub/plants/release-60/fasta/solanum_tuberosum/dna/Solanum_tuberosum.SolTub_3.0.dna.toplevel.fa.gz",
        "fasta_archive": "gz",
        "fasta_est_bytes": 208606011,
        "gff_url": "https://ftp.ensemblgenomes.ebi.ac.uk/pub/plants/release-60/gff3/solanum_tuberosum/Solanum_tuberosum.SolTub_3.0.60.gff3.gz",
        "gff_archive": "gz",
        "gff_est_bytes": 8461323,
        "portal_url": "https://plants.ensembl.org/Solanum_tuberosum/Info/Index",
    },
    {
        "id": "pepper_v2",
        "crop": "vegetable",
        "crop_label": "辣椒 Pepper",
        "species": "Capsicum annuum",
        "name": "辣椒 遵辣 1 号 · ASM51225v2",
        "short_name": "辣椒 遵辣1号",
        "subspecies": "vegetable",
        "subspecies_label": "茄科 · 辣椒",
        "recommended_tag": "遵辣 1 号参考",
        "chrom_style": "1 ~ 12",
        "gene_id_style": "T459_...",
        "source": "Ensembl Plants Release 60",
        "size_hint": "下载 869 MB / 解压 3.2 GB",
        "summary": "辣椒遵辣 1 号染色体级参考基因组（约 3.2 Gb，12 条染色体），适用于辣度、果色与抗病 BSA 定位。",
        "folder": "Pepper_Zunla1",
        "fasta_filename": "Capsicum_annuum_Zunla1.fa",
        "gff_filename": "Capsicum_annuum_Zunla1.gff3",
        "fasta_url": "https://ftp.ensemblgenomes.ebi.ac.uk/pub/plants/release-60/fasta/capsicum_annuum/dna/Capsicum_annuum.ASM51225v2.dna.toplevel.fa.gz",
        "fasta_archive": "gz",
        "fasta_est_bytes": 902780048,
        "gff_url": "https://ftp.ensemblgenomes.ebi.ac.uk/pub/plants/release-60/gff3/capsicum_annuum/Capsicum_annuum.ASM51225v2.60.gff3.gz",
        "gff_archive": "gz",
        "gff_est_bytes": 8422061,
        "portal_url": "https://plants.ensembl.org/Capsicum_annuum/Info/Index",
    },

    # ==================== 5. 模式植物 Model Plant (1 套) ====================
    {
        "id": "arabidopsis_tair10",
        "crop": "model",
        "crop_label": "拟南芥 Arabidopsis",
        "species": "Arabidopsis thaliana",
        "name": "拟南芥 Col-0 · TAIR10 标准参考",
        "short_name": "拟南芥 TAIR10",
        "subspecies": "model",
        "subspecies_label": "模式植物 · 拟南芥",
        "recommended_tag": "EMS 经典模式",
        "chrom_style": "1 ~ 5",
        "gene_id_style": "AT1G01010...",
        "source": "Ensembl Plants Release 60 (TAIR10)",
        "size_hint": "下载 44 MB / 解压 119 MB",
        "summary": "植物遗传学核心模式物种 Col-0（5 条染色体，仅 119 Mb），下载极快，最适合 EMS MutMap 快速克隆。",
        "folder": "Arabidopsis_TAIR10",
        "fasta_filename": "Arabidopsis_TAIR10.fa",
        "gff_filename": "Arabidopsis_TAIR10.gff3",
        "fasta_url": "https://ftp.ensemblgenomes.ebi.ac.uk/pub/plants/release-60/fasta/arabidopsis_thaliana/dna/Arabidopsis_thaliana.TAIR10.dna.toplevel.fa.gz",
        "fasta_archive": "gz",
        "fasta_est_bytes": 36462703,
        "gff_url": "https://ftp.ensemblgenomes.ebi.ac.uk/pub/plants/release-60/gff3/arabidopsis_thaliana/Arabidopsis_thaliana.TAIR10.60.gff3.gz",
        "gff_archive": "gz",
        "gff_est_bytes": 9560902,
        "portal_url": "https://plants.ensembl.org/Arabidopsis_thaliana/Info/Index",
    },
]

EXTERNAL_PORTALS: list[dict[str, str]] = [
    {
        "name": "RiceRC 四川农大水稻资源中心（100+ 品种）",
        "desc": "涵盖 NIP-T2T、ZH11-T2T、R498、Kasalath、IR64 等百余水稻高质量参考库",
        "url": "https://ricerc.sicau.edu.cn/",
    },
    {
        "name": "Ensembl Plants 全植物基因组门户",
        "desc": "涵盖 150+ 农作物与植物物种统一标准的 FASTA 与 GFF3 下载库",
        "url": "https://plants.ensembl.org/index.html",
    },
    {
        "name": "MaizeGDB（玉米多自交系基因组库）",
        "desc": "B73 / Mo17 / NAM 26 个玉米自交系及最新基因注释官方库",
        "url": "https://www.maizegdb.org/",
    },
    {
        "name": "Sol Genomics Network（茄科作物库）",
        "desc": "番茄 SL4.0 / ITAG4.0、马铃薯、辣椒、烟草、茄子最新参考基因组",
        "url": "https://solgenomics.net/",
    },
    {
        "name": "SoyBase（大豆多版本参考库）",
        "desc": "Williams 82 v4/v6、中黄 13 (ZH13) 等大豆基因与 QTL 综合库",
        "url": "https://www.soybase.org/",
    },
    {
        "name": "Kitaake 水稻极早熟库（NCBI Datasets）",
        "desc": "NCBI GCA_009797565.1，快速传代 MutMap 突变体库一键下载",
        "url": "https://www.ncbi.nlm.nih.gov/datasets/genome/GCA_009797565.1/",
    },
]


def _read_fasta_contigs_fast(fasta_path: str, max_contigs: int = 5000, time_limit_sec: float = 1.5) -> set[str]:
    """快速读取 FASTA 的染色体/contig 名称集合（优先 .fai，其次流式扫 > 头行）。"""
    contigs: set[str] = set()
    fai_path = fasta_path + ".fai"
    if os.path.isfile(fai_path):
        try:
            with open(fai_path, "r", encoding="utf-8", errors="ignore") as fh:
                for line in fh:
                    if not line.strip():
                        continue
                    name = line.split("\t", 1)[0].strip()
                    if name:
                        contigs.add(name)
                        if len(contigs) >= max_contigs:
                            break
            if contigs:
                return contigs
        except OSError:
            pass

    low = fasta_path.lower()
    is_gz = low.endswith((".gz", ".bgz"))
    t0 = time.monotonic()
    try:
        if is_gz:
            if os.path.getsize(fasta_path) > 250 * 1024 * 1024:
                return set()
            with gzip.open(fasta_path, "rb") as fh:
                while len(contigs) < max_contigs and (time.monotonic() - t0) < time_limit_sec:
                    raw = fh.readline()
                    if not raw:
                        break
                    if raw.startswith(b">"):
                        parts = raw[1:].strip().split()
                        if parts:
                            contigs.add(parts[0].decode("utf-8", errors="ignore"))
        else:
            with open(fasta_path, "rb") as fh:
                carry = b""
                while len(contigs) < max_contigs and (time.monotonic() - t0) < time_limit_sec:
                    chunk = fh.read(4 * 1024 * 1024)
                    if not chunk:
                        break
                    data = carry + chunk
                    if data.startswith(b">"):
                        nl = data.find(b"\n")
                        if nl != -1:
                            hdr = data[1:nl].strip().split()
                            if hdr:
                                contigs.add(hdr[0].decode("utf-8", errors="ignore"))
                    pos = 0
                    while True:
                        idx = data.find(b"\n>", pos)
                        if idx == -1:
                            break
                        nl = data.find(b"\n", idx + 2)
                        if nl == -1:
                            carry = data[idx:]
                            break
                        hdr = data[idx + 2 : nl].strip().split()
                        if hdr:
                            contigs.add(hdr[0].decode("utf-8", errors="ignore"))
                            if len(contigs) >= max_contigs:
                                break
                        pos = nl
                    else:
                        carry = b"\n>" if data.endswith(b"\n>") else (b"\n" if data.endswith(b"\n") else b"")
    except (OSError, EOFError, gzip.BadGzipFile):
        return set()
    return contigs


def _sample_gff_contigs(gff_path: str, max_records: int = 300, time_limit_sec: float = 1.0) -> set[str]:
    """采样 GFF3/GTF 前 max_records 条有效记录的第 1 列 seqid。"""
    contigs: set[str] = set()
    low = gff_path.lower()
    is_gz = low.endswith((".gz", ".bgz"))
    t0 = time.monotonic()
    count = 0
    try:
        opener = (lambda p: gzip.open(p, "rt", encoding="utf-8", errors="ignore")) if is_gz else (lambda p: open(p, "r", encoding="utf-8", errors="ignore"))
        with opener(gff_path) as fh:
            for line in fh:
                if (time.monotonic() - t0) >= time_limit_sec:
                    break
                if line.startswith("##FASTA"):
                    break
                if not line or line.startswith("#") or not line.strip():
                    continue
                cols = line.split("\t")
                if len(cols) >= 9 and cols[0].strip():
                    contigs.add(cols[0].strip())
                    count += 1
                    if count >= max_records:
                        break
    except (OSError, EOFError, gzip.BadGzipFile):
        return set()
    return contigs


_STEM_STRIP_PATTERNS = (
    ".dna.toplevel",
    ".dna.primary_assembly",
    ".softmasked",
    ".hardmasked",
    ".annotation",
    ".toplevel",
    ".primary_assembly",
    ".genome",
    ".genomic",
    ".assembly",
    ".genes",
    ".gene",
    ".dna",
    "_representative",
    "_annotation",
    "_genomic",
    "_genome",
    "_assembly",
    "_chrom",
    "_genes",
    "_gene",
    "_chr",
    "_asm",
    "_ann",
)


def _normalize_assembly_stem(stem: str) -> str:
    """去除常见组装/注释文件名尾缀，便于识别如 ZH11_genome.fa ↔ ZH11_genes.gff3。"""
    norm = (stem or "").strip().casefold()
    changed = True
    while changed and norm:
        changed = False
        for suf in _STEM_STRIP_PATTERNS:
            if norm.endswith(suf) and len(norm) > len(suf) + 1:
                norm = norm[: -len(suf)].rstrip("._-")
                changed = True
                break
    return norm


def _is_gff_contig_compatible(fasta_contigs: set[str], gff_contigs: set[str]) -> bool:
    """核验 GFF 采样染色体名是否与 FASTA 高度兼容（>=80% 命中且交集非空）。"""
    if not fasta_contigs or not gff_contigs:
        return False
    hits = len(gff_contigs & fasta_contigs)
    if hits == 0:
        return False
    return (hits / len(gff_contigs)) >= 0.8


def _guess_sibling_gff(fasta_path: str) -> Optional[str]:
    """在 FASTA 同级目录自动探测同名前缀或染色体兼容的 GFF3/GTF；不猜测不同组装版本。"""
    result = guess_sibling_annotation(fasta_path)
    return result.get("gff_path") if result.get("matched") else None


def guess_sibling_annotation(
    fasta_path: str,
    genome_hub: Optional["GenomeHubManager"] = None,
) -> dict[str, Any]:
    """根据 FASTA 文件名及染色体名，安全识别配套 GFF3/GTF。

    优先级：
    1. GenomeHub 已知配对（同一 FASTA 路径直接复用已登记 GFF3）；
    2. 同目录完全同名前缀（same_basename）；
    3. 同目录唯一注释文件且经染色体名兼容性实锤校验（single_contig_verified）；
    4. 同目录多个注释文件时，按去词缀同名或唯一染色体兼容精确匹配；
    其余情况仍只返回建议或歧义列表，避免误用其他组装版本。
    """
    clean = os.path.abspath((fasta_path or "").strip().strip('"').strip("'"))
    if not clean or not os.path.isfile(clean):
        return {"matched": False, "reason": "FASTA 文件不存在或未指定。"}

    # 优先级 1：反查 GenomeHub 已知 (fasta_path -> gff_path) 配对
    if genome_hub is not None:
        norm_clean = os.path.normcase(clean)
        try:
            hub_data = genome_hub.list_genomes()
            for g in hub_data.get("genomes") or []:
                g_fa = g.get("fasta_path")
                g_gff = g.get("gff_path")
                if g_fa and g_gff and os.path.normcase(os.path.abspath(g_fa)) == norm_clean and os.path.isfile(g_gff):
                    return {
                        "matched": True,
                        "match_type": "genome_hub",
                        "fasta_path": clean,
                        "gff_path": os.path.abspath(g_gff),
                        "gff_name": os.path.basename(g_gff),
                        "format": os.path.splitext(g_gff)[1].lstrip(".").lower() or "gff3",
                        "message": f"已从基因组库自动关联配套注释：{os.path.basename(g_gff)}",
                    }
        except Exception:
            pass

    parent = os.path.dirname(clean)
    basename = os.path.basename(clean)
    fa_suffixes = (".fasta.gz", ".fna.gz", ".fa.gz", ".fas.gz",
                   ".fasta", ".fna", ".fa", ".fas")
    stem = basename
    for suffix in fa_suffixes:
        if stem.lower().endswith(suffix):
            stem = stem[:-len(suffix)]
            break

    gff_suffixes = (".gff3", ".gff", ".gtf", ".gff3.gz", ".gff.gz",
                    ".gtf.gz", ".gff3.bgz", ".gff.bgz", ".gtf.bgz")
    try:
        with os.scandir(parent) as scan:
            entries = [entry.name for entry in scan if entry.is_file()]
    except OSError as exc:
        return {"matched": False, "reason": f"无法读取 FASTA 所在目录：{exc}"}

    def _gff_stem_and_suffix(fname: str) -> tuple[str, Optional[str]]:
        low_n = fname.lower()
        suf = next((ext for ext in gff_suffixes if low_n.endswith(ext)), None)
        if not suf:
            return "", None
        return fname[:-len(suf)], suf

    exact = []
    for name in entries:
        g_stem, suffix = _gff_stem_and_suffix(name)
        if suffix and g_stem.casefold() == stem.casefold():
            full = os.path.join(parent, name)
            try:
                if os.path.getsize(full) > 0:
                    exact.append((name, full, suffix))
            except OSError:
                continue

    # 同名时优先 GFF3，其次 GFF，再次 GTF；同类型优先未压缩文件。
    ext_rank = {
        ".gff3": 0, ".gff": 1, ".gtf": 2,
        ".gff3.gz": 3, ".gff.gz": 4, ".gtf.gz": 5,
        ".gff3.bgz": 6, ".gff.bgz": 7, ".gtf.bgz": 8,
    }
    if exact:
        exact.sort(key=lambda item: (ext_rank.get(item[2], 99), item[0].casefold()))
        best_rank = ext_rank.get(exact[0][2], 99)
        best = [item for item in exact if ext_rank.get(item[2], 99) == best_rank]
        if len(best) == 1:
            name, path, suffix = best[0]
            return {
                "matched": True,
                "match_type": "same_basename",
                "fasta_path": clean,
                "gff_path": os.path.abspath(path),
                "gff_name": name,
                "format": suffix.lstrip("."),
                "message": f"已按相同文件名前缀自动关联注释：{name}",
            }
        return {
            "matched": False,
            "ambiguous": True,
            "candidates": [os.path.abspath(item[1]) for item in best],
            "reason": "同名前缀存在多个同优先级注释文件，请手动选择。",
        }

    all_gff_items = []
    for name in sorted(entries, key=str.casefold):
        g_stem, suffix = _gff_stem_and_suffix(name)
        if suffix:
            full = os.path.join(parent, name)
            try:
                if os.path.getsize(full) > 0:
                    all_gff_items.append((name, os.path.abspath(full), suffix, g_stem))
            except OSError:
                continue

    all_gff = [item[1] for item in all_gff_items]
    if len(all_gff_items) == 1:
        name, path, suffix, _g_stem = all_gff_items[0]
        fa_contigs = _read_fasta_contigs_fast(clean)
        gff_contigs = _sample_gff_contigs(path)
        if _is_gff_contig_compatible(fa_contigs, gff_contigs):
            return {
                "matched": True,
                "match_type": "single_contig_verified",
                "fasta_path": clean,
                "gff_path": path,
                "gff_name": name,
                "format": suffix.lstrip("."),
                "message": f"已通过染色体名校验自动关联同目录注释：{name}",
            }
        return {
            "matched": False,
            "suggested_path": path,
            "needs_confirmation": True,
            "reason": "目录中只有一个注释文件，但文件名前缀与 FASTA 不一致；请确认组装版本后再关联。",
        }

    if len(all_gff_items) > 1:
        fa_contigs = _read_fasta_contigs_fast(clean)
        norm_fa = _normalize_assembly_stem(stem)
        compatible = []
        prefix_compatible = []
        for item in all_gff_items:
            name, path, suffix, g_stem = item
            gff_contigs = _sample_gff_contigs(path)
            if _is_gff_contig_compatible(fa_contigs, gff_contigs):
                compatible.append(item)
                if norm_fa and _normalize_assembly_stem(g_stem) == norm_fa:
                    prefix_compatible.append(item)
        if prefix_compatible:
            prefix_compatible.sort(key=lambda item: (ext_rank.get(item[2], 99), item[0].casefold()))
            best_rank = ext_rank.get(prefix_compatible[0][2], 99)
            best_pref = [item for item in prefix_compatible if ext_rank.get(item[2], 99) == best_rank]
            if len(best_pref) == 1:
                name, path, suffix, _g_stem = best_pref[0]
                return {
                    "matched": True,
                    "match_type": "prefix_contig_verified",
                    "fasta_path": clean,
                    "gff_path": path,
                    "gff_name": name,
                    "format": suffix.lstrip("."),
                    "message": f"已按组装前缀与染色体校验自动关联注释：{name}",
                }
        if len(compatible) == 1:
            name, path, suffix, _g_stem = compatible[0]
            return {
                "matched": True,
                "match_type": "unique_contig_verified",
                "fasta_path": clean,
                "gff_path": path,
                "gff_name": name,
                "format": suffix.lstrip("."),
                "message": f"已通过唯一染色体名兼容校验自动关联注释：{name}",
            }
        return {
            "matched": False,
            "ambiguous": True,
            "candidates": all_gff[:20],
            "reason": "目录中存在多个不同名称的注释文件，无法安全自动判断对应关系。",
        }
    return {"matched": False, "reason": "FASTA 同目录未发现同名前缀的 GFF3/GTF 注释文件。"}


def _format_file_size_hint(nbytes: int) -> str:
    if nbytes >= 1024 ** 3:
        return f"本地 {nbytes / (1024 ** 3):.2f} GB"
    if nbytes >= 1024 ** 2:
        return f"本地 {nbytes / (1024 ** 2):.0f} MB"
    return f"本地 {max(1, nbytes // 1024)} KB"


def _safe_file_size(path: Optional[str]) -> int:
    """安全读取文件字节数，对断连外置盘/无权限路径静默返回 0，防止拖垮整个 /api/genomes 接口。"""
    if not path:
        return 0
    try:
        return int(os.path.getsize(path)) if os.path.isfile(path) else 0
    except OSError:
        return 0


def _safe_is_file(path: Optional[str]) -> bool:
    if not path:
        return False
    try:
        return os.path.isfile(path)
    except OSError:
        return False


def _safe_is_dir(path: Optional[str]) -> bool:
    if not path:
        return False
    try:
        return os.path.isdir(path)
    except OSError:
        return False


def _ensure_writable_dir(path: Optional[str]) -> bool:
    """确保目录存在且真正可写（自动校验盘符存在性与只读安装目录，写探针后清理）。"""
    clean = str(path or "").strip()
    if not clean:
        return False
    try:
        target = os.path.abspath(clean)
        drive, _ = os.path.splitdrive(target)
        if drive and not os.path.exists(drive + os.sep):
            return False
        os.makedirs(target, exist_ok=True)
        probe = os.path.join(target, f".seqfree_write_probe_{os.getpid()}_{threading.get_ident()}.tmp")
        with open(probe, "wb") as fh:
            fh.write(b"1")
        try:
            os.remove(probe)
        except OSError:
            pass
        return True
    except OSError:
        return False


class GenomeHubManager:
    """管理本地多作物参考基因组存储目录、已下载识别、本机自选关联与后台断点续传下载任务。"""

    def __init__(self, project_root: str, runs_dir: str):
        self.project_root = project_root
        self.runs_dir = runs_dir
        self._cfg_path = os.path.join(runs_dir, "genome_hub_config.json")
        self._lock = threading.Lock()
        self._tasks: dict[str, dict[str, Any]] = {}
        self._local_overrides: dict[str, dict[str, str]] = {}
        self._custom_genomes: list[dict[str, Any]] = []
        self._storage_dir = self._resolve_initial_storage_dir()
        self._load_local_bindings()

    def _load_config_dict(self) -> dict[str, Any]:
        if os.path.isfile(self._cfg_path):
            try:
                with open(self._cfg_path, "r", encoding="utf-8") as fh:
                    data = json.load(fh)
                if isinstance(data, dict):
                    return data
            except Exception:
                pass
        return {}

    def _save_config_unlocked(self) -> None:
        os.makedirs(self.runs_dir, exist_ok=True)
        payload = {
            "storage_dir": self._storage_dir,
            "local_overrides": self._local_overrides,
            "custom_genomes": self._custom_genomes,
        }
        tmp = self._cfg_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=2)
        os.replace(tmp, self._cfg_path)

    def _load_local_bindings(self) -> None:
        data = self._load_config_dict()
        ov = data.get("local_overrides")
        if isinstance(ov, dict):
            self._local_overrides = {
                str(k): dict(v)
                for k, v in ov.items()
                if isinstance(v, dict) and v.get("fasta_path")
            }
        cg = data.get("custom_genomes")
        if isinstance(cg, list):
            self._custom_genomes = [dict(x) for x in cg if isinstance(x, dict) and x.get("fasta_path")]

    def rebind_runs_dir(self, new_runs_dir: str) -> None:
        """在线切换默认结果目录时同步更新配置文件路径并重载本地基因组绑定与存储目录。"""
        with self._lock:
            self.runs_dir = new_runs_dir
            self._cfg_path = os.path.join(new_runs_dir, "genome_hub_config.json")
            self._local_overrides = {}
            self._custom_genomes = []
            self._storage_dir = self._resolve_initial_storage_dir()
            self._load_local_bindings()

    def _resolve_initial_storage_dir(self) -> str:
        # 1. 优先读取用户自定义保存目录（若目录被误删但所在盘符可用，自动重建）
        if _safe_is_file(self._cfg_path):
            try:
                with open(self._cfg_path, "r", encoding="utf-8") as fh:
                    data = json.load(fh)
                saved = (data.get("storage_dir") or "").strip()
                if saved and (_safe_is_dir(saved) or _ensure_writable_dir(saved)):
                    return saved
            except Exception:
                pass
        # 2. 若 D:\genome 已存在则直接识别并复用
        if _safe_is_dir(r"D:\genome"):
            return r"D:\genome"
        # 3. 若 D 盘存在且剩余空间充裕（>= 5 GB），默认提前自动新建 D:\genome 保护 C 盘
        if _safe_is_dir("D:\\"):
            try:
                usage = shutil.disk_usage("D:\\")
                if usage.free >= 5 * 1024 * 1024 * 1024 and _ensure_writable_dir(r"D:\genome"):
                    return r"D:\genome"
            except Exception:
                pass
        # 4. 单盘电脑或 macOS 默认自动新建工作台同级 genomes 目录
        proj_genomes = os.path.join(self.project_root, "genomes")
        if _ensure_writable_dir(proj_genomes):
            return proj_genomes
        # 5. 若安装目录只读（如 Program Files / /Applications），安全回退到 runs_dir/genomes
        runs_genomes = os.path.join(self.runs_dir, "genomes")
        _ensure_writable_dir(runs_genomes)
        return runs_genomes

    def ensure_storage_dir_exists(self) -> str:
        """确保当前基因组保存目录真实存在（若被用户手动删除且盘符可用则自动重建，否则回退可写默认目录）。"""
        with self._lock:
            cur = self._storage_dir
        if cur and (_safe_is_dir(cur) or _ensure_writable_dir(cur)):
            return cur
        fallback = self._resolve_initial_storage_dir()
        with self._lock:
            self._storage_dir = fallback
        return fallback

    def get_storage_dir(self) -> str:
        with self._lock:
            return self._storage_dir

    def set_storage_dir(self, new_dir: str) -> str:
        clean = os.path.abspath((new_dir or "").strip().strip('"').strip("'"))
        if not clean:
            raise ValueError("存储目录路径不能为空。")
        os.makedirs(clean, exist_ok=True)
        with self._lock:
            self._storage_dir = clean
            self._save_config_unlocked()
        return clean

    def _search_roots(self) -> list[str]:
        roots = [self.get_storage_dir(), os.path.join(self.project_root, "genomes")]
        if _safe_is_dir(r"D:\genome"):
            roots.append(r"D:\genome")
        seen: list[str] = []
        for r in roots:
            norm = os.path.normcase(os.path.abspath(r))
            if norm not in [os.path.normcase(x) for x in seen]:
                seen.append(os.path.abspath(r))
        return seen

    def _locate_local_files(self, item: dict[str, Any]) -> tuple[Optional[str], Optional[str], str]:
        """在本地关联记录与当前存储目录中探测该物种参考库是否已在本地就绪。"""
        with self._lock:
            ov = dict(self._local_overrides.get(item["id"]) or {})
        ov_fa = (ov.get("fasta_path") or "").strip()
        ov_gff = (ov.get("gff_path") or "").strip()
        if ov_fa and _safe_file_size(ov_fa) > 0:
            gff_ok = os.path.abspath(ov_gff) if (ov_gff and _safe_file_size(ov_gff) > 0) else None
            if not gff_ok:
                try:
                    guessed = _guess_sibling_gff(ov_fa)
                    if guessed and _safe_file_size(guessed) > 0:
                        gff_ok = os.path.abspath(guessed)
                except OSError:
                    pass
            return os.path.abspath(ov_fa), gff_ok, "local_link"

        for root in self._search_roots():
            sub = os.path.join(root, item["folder"])
            fa = os.path.join(sub, item["fasta_filename"])
            gff = os.path.join(sub, item["gff_filename"])
            if (
                _safe_file_size(fa) > 5_000_000
                and _safe_file_size(gff) > 100_000
            ):
                return os.path.abspath(fa), os.path.abspath(gff), "downloaded"

            # 兜底扫描同文件夹下非临时的最大有效 FASTA（兼容同目录手动放入的非标准命名参考序列或仅 FASTA）
            if _safe_is_dir(sub):
                best_fa: Optional[str] = None
                best_fa_sz = 0
                best_gff: Optional[str] = None
                best_gff_sz = 0
                try:
                    for entry in os.scandir(sub):
                        if not entry.is_file():
                            continue
                        low = entry.name.lower()
                        if any(tok in low for tok in (".part", ".download", ".tmp", ".err", ".unpacking")):
                            continue
                        sz = entry.stat().st_size
                        if low.endswith((".fa", ".fasta", ".fna", ".fa.gz", ".fasta.gz", ".fna.gz")) and sz > 5_000_000:
                            if sz > best_fa_sz:
                                best_fa_sz = sz
                                best_fa = entry.path
                        elif low.endswith((".gff3", ".gff", ".gtf", ".gff3.gz", ".gff.gz")) and sz > 100_000:
                            if sz > best_gff_sz:
                                best_gff_sz = sz
                                best_gff = entry.path
                except OSError:
                    pass
                if best_fa:
                    return os.path.abspath(best_fa), (os.path.abspath(best_gff) if best_gff else None), "downloaded"
        return None, None, "none"

    def bind_local_genome(
        self,
        genome_id: str,
        fasta_path: str,
        gff_path: Optional[str] = None,
        name: Optional[str] = None,
    ) -> dict[str, Any]:
        """将本机已有的参考基因组 FASTA（及可选 GFF3）零复制关联到目录或自定义条目。"""
        clean_fa = os.path.abspath((fasta_path or "").strip().strip('"').strip("'"))
        if not clean_fa or not os.path.isfile(clean_fa):
            raise FileNotFoundError(f"找不到本地参考基因组 FASTA：{clean_fa or '未指定'}")
        clean_gff = (gff_path or "").strip().strip('"').strip("'")
        if clean_gff:
            clean_gff = os.path.abspath(clean_gff)
            if not os.path.isfile(clean_gff):
                raise FileNotFoundError(f"找不到本地基因注释文件：{clean_gff}")
        else:
            clean_gff = _guess_sibling_gff(clean_fa) or ""

        gid = (genome_id or "").strip() or "custom"
        catalog_item = next((g for g in GENOME_CATALOG if g["id"] == gid), None)
        with self._lock:
            if catalog_item is not None:
                self._local_overrides[gid] = {
                    "fasta_path": clean_fa,
                    "gff_path": clean_gff,
                }
                target_id = gid
            else:
                fa_stem = os.path.basename(clean_fa)
                for ext in (".fasta.gz", ".fna.gz", ".fa.gz", ".fasta", ".fna", ".fa"):
                    if fa_stem.lower().endswith(ext):
                        fa_stem = fa_stem[: -len(ext)]
                        break
                disp_name = (name or "").strip() or fa_stem
                if gid == "custom":
                    import re as _re
                    slug = _re.sub(r"[^A-Za-z0-9_.-]+", "_", disp_name).strip("_")[:40] or "local"
                    target_id = f"local_{slug}"
                else:
                    target_id = gid
                rec = {
                    "id": target_id,
                    "name": disp_name,
                    "short_name": disp_name[:28],
                    "fasta_path": clean_fa,
                    "gff_path": clean_gff,
                }
                self._custom_genomes = [
                    x for x in self._custom_genomes
                    if x.get("id") != target_id and os.path.normcase(x.get("fasta_path", "")) != os.path.normcase(clean_fa)
                ]
                self._custom_genomes.insert(0, rec)
            self._save_config_unlocked()

        hub = self.list_genomes()
        entry = next((g for g in hub["genomes"] if g["id"] == target_id), None)
        return {"entry": entry, "hub": hub}

    def unbind_local_genome(self, genome_id: str) -> dict[str, Any]:
        """取消本机参考基因组的本地路径关联或移除自定义条目（不删除磁盘原文件）。"""
        gid = (genome_id or "").strip()
        with self._lock:
            self._local_overrides.pop(gid, None)
            self._custom_genomes = [x for x in self._custom_genomes if x.get("id") != gid]
            self._save_config_unlocked()
        return self.list_genomes()

    def list_genomes(self) -> dict[str, Any]:
        storage_dir = self.get_storage_dir()
        entries: list[dict[str, Any]] = []
        ready_count = 0

        with self._lock:
            task_snapshot = {k: dict(v) for k, v in self._tasks.items()}
            custom_snapshot = [dict(x) for x in self._custom_genomes]
            ov_snapshot = {k: dict(v) for k, v in self._local_overrides.items()}

        for item in GENOME_CATALOG:
            gid = item["id"]
            fa_path, gff_path, src_type = self._locate_local_files(item)
            is_ready = bool(fa_path)
            if is_ready:
                ready_count += 1
            tinfo = task_snapshot.get(gid) or {}
            status = tinfo.get("status")
            if is_ready and status not in ("downloading", "extracting"):
                status = "ready"
            elif not status:
                status = "not_downloaded"

            ov_fa_cfg = str((ov_snapshot.get(gid) or {}).get("fasta_path") or "").strip()
            local_missing_path = ov_fa_cfg if (not is_ready and ov_fa_cfg and not _safe_is_file(ov_fa_cfg)) else ""
            if local_missing_path and status == "not_downloaded":
                status = "error"

            ready_msg = "已关联本机文件（零复制），点击即可一键选用" if src_type == "local_link" else "本地已就绪，点击即可一键选用"
            missing_msg = (
                f"原关联的本地文件当前不可访问（{local_missing_path}，请检查外置硬盘是否连接）"
                if local_missing_path else ""
            )
            entries.append({
                "id": gid,
                "crop": item["crop"],
                "crop_label": item["crop_label"],
                "species": item["species"],
                "name": item["name"],
                "short_name": item["short_name"],
                "subspecies": item["subspecies"],
                "subspecies_label": item["subspecies_label"],
                "recommended_tag": item["recommended_tag"],
                "chrom_style": item["chrom_style"],
                "gene_id_style": item["gene_id_style"],
                "source": item["source"],
                "source_type": src_type,
                "local_missing_path": local_missing_path,
                "size_hint": item["size_hint"],
                "summary": item["summary"],
                "fasta_url": item["fasta_url"],
                "gff_url": item["gff_url"],
                "portal_url": item["portal_url"],
                "status": status,
                "is_ready": is_ready,
                "fasta_path": fa_path,
                "gff_path": gff_path,
                "fasta_size_bytes": _safe_file_size(fa_path),
                "gff_size_bytes": _safe_file_size(gff_path),
                "progress": 100 if is_ready else int(tinfo.get("progress", 0)),
                "message": ready_msg if is_ready else (missing_msg or tinfo.get("message") or ""),
                "error": missing_msg or tinfo.get("error"),
            })

        for cg in custom_snapshot:
            fa_path = (cg.get("fasta_path") or "").strip()
            if not fa_path or not _safe_is_file(fa_path):
                continue
            gff_path = (cg.get("gff_path") or "").strip()
            if gff_path and not _safe_is_file(gff_path):
                gff_path = ""
            fa_sz = _safe_file_size(fa_path)
            gff_sz = _safe_file_size(gff_path)
            ready_count += 1
            entries.append({
                "id": cg["id"],
                "crop": "custom",
                "crop_label": "本机自选",
                "species": "Custom Local Assembly",
                "name": cg.get("name") or os.path.basename(fa_path),
                "short_name": cg.get("short_name") or os.path.basename(fa_path)[:28],
                "subspecies": "custom",
                "subspecies_label": "本机文件",
                "recommended_tag": "本机零复制",
                "chrom_style": "自定义 / Local",
                "gene_id_style": "已配 GFF3" if gff_path else "仅 FASTA",
                "source": "本机关联（零复制）",
                "source_type": "custom_local",
                "size_hint": _format_file_size_hint(fa_sz),
                "summary": f"本机参考基因组：{fa_path}" + (f"；注释：{gff_path}" if gff_path else "（未关联 GFF3，可直接比对或点击补选）"),
                "fasta_url": "",
                "gff_url": "",
                "portal_url": "",
                "status": "ready",
                "is_ready": True,
                "fasta_path": os.path.abspath(fa_path),
                "gff_path": os.path.abspath(gff_path) if gff_path else None,
                "fasta_size_bytes": fa_sz,
                "gff_size_bytes": gff_sz,
                "progress": 100,
                "message": "已关联本机文件（零复制），点击即可一键选用",
                "error": None,
            })

        return {
            "storage_dir": storage_dir,
            "ready_count": ready_count,
            "total_count": len(entries),
            "categories": CROP_CATEGORIES,
            "genomes": entries,
            "portals": EXTERNAL_PORTALS,
        }

    def start_download(self, genome_id: str) -> dict[str, Any]:
        item = next((g for g in GENOME_CATALOG if g["id"] == genome_id), None)
        if not item:
            raise KeyError(f"未找到参考基因组配置：{genome_id}")

        fa_path, gff_path, _src_type = self._locate_local_files(item)
        if fa_path and gff_path:
            return {"status": "ready", "id": genome_id, "fasta_path": fa_path, "gff_path": gff_path}

        with self._lock:
            cur = self._tasks.get(genome_id)
            if cur and cur.get("status") in ("downloading", "extracting"):
                return dict(cur)
            task = {
                "id": genome_id,
                "status": "downloading",
                "progress": 1,
                "message": "正在连接官方服务器准备下载…",
                "error": None,
            }
            self._tasks[genome_id] = task

        storage_dir = self.ensure_storage_dir_exists()
        thread = threading.Thread(
            target=self._download_worker,
            args=(item, storage_dir),
            daemon=True,
        )
        thread.start()
        return dict(task)

    def _update_task(self, gid: str, **kwargs: Any) -> None:
        with self._lock:
            t = self._tasks.setdefault(gid, {"id": gid})
            t.update(kwargs)

    def _curl_download(
        self,
        url: str,
        dst_path: str,
        gid: str,
        label: str,
        base_pct: int,
        span_pct: int,
        est_bytes: int,
    ) -> None:
        """使用 Windows 系统自带 curl.exe 断点续传下载（原生走系统 TLS 证书库，兼容性最好）。"""
        curl_exe = shutil.which("curl.exe") or shutil.which("curl")
        if not curl_exe:
            raise RuntimeError("系统未找到 curl.exe，请点击卡片上的官方直链使用浏览器手动下载。")

        os.makedirs(os.path.dirname(dst_path), exist_ok=True)
        part_path = dst_path + ".part"
        err_path = dst_path + ".curl.err"
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        if os.path.isfile(part_path) and os.path.getsize(part_path) == 0:
            try:
                os.remove(part_path)
            except OSError:
                pass

        def _run_curl(resume: bool) -> tuple[int, str]:
            cmd = [
                curl_exe, "-fL",
                *(["-C", "-"] if resume else []),
                "--retry", "3", "--retry-delay", "2", "--connect-timeout", "20",
                "-A", "Mozilla/5.0", "-sS", url, "-o", part_path,
            ]
            try:
                with open(err_path, "wb") as err_fh:
                    proc = subprocess.Popen(
                        cmd,
                        stdin=subprocess.DEVNULL,
                        stdout=subprocess.DEVNULL,
                        stderr=err_fh,
                        creationflags=creationflags,
                    )

                    # 实时监测文件大小变化推算下载进度
                    while proc.poll() is None:
                        cur_sz = os.path.getsize(part_path) if os.path.isfile(part_path) else 0
                        frac = min(0.98, cur_sz / max(1, est_bytes))
                        pct = min(99, int(base_pct + frac * span_pct))
                        mb = cur_sz / (1024 * 1024)
                        est_mb = est_bytes / (1024 * 1024)
                        self._update_task(
                            gid,
                            status="downloading",
                            progress=max(1, pct),
                            message=f"正在下载 {label}：{mb:.1f} MB / 约 {est_mb:.0f} MB…",
                        )
                        time.sleep(0.7)

                err_txt = ""
                if os.path.isfile(err_path):
                    with open(err_path, "rb") as err_read_fh:
                        err_txt = err_read_fh.read(4096).decode("utf-8", errors="replace").strip()
                return proc.returncode, err_txt
            finally:
                if os.path.isfile(err_path):
                    try:
                        os.remove(err_path)
                    except OSError:
                        pass

        had_part = os.path.isfile(part_path) and os.path.getsize(part_path) > 0
        rc, err_txt = _run_curl(resume=had_part)
        if rc != 0 and had_part and (rc == 33 or "range" in err_txt.lower() or "416" in err_txt):
            try:
                os.remove(part_path)
            except OSError:
                pass
            rc, err_txt = _run_curl(resume=False)

        if rc != 0:
            extra_hint = ""
            if "rice.hzau.edu.cn" in url and rc in (7, 28, 35, 56):
                extra_hint = "（华中农大 RIGW 服务器当前可能维护中或连接受限，可稍后重试，或点击「选本机文件」关联本地基因组）"
            elif "rapdb.dna.naro.go.jp" in url and (rc in (22, 28) or "502" in err_txt or "503" in err_txt):
                extra_hint = "（日本 RAP-DB 官方服务器当前临时 502/超时，建议直接下载同为日本晴 IRGSP-1.0 的「NIP 日本晴 · MSU RGAP v7.0」或「NIP 日本晴 · Ensembl Plants r60」）"
            raise RuntimeError(f"下载 {label} 失败（退出码 {rc}）：{err_txt or '网络中断，可重试续传'}{extra_hint}")

        if not os.path.isfile(part_path) or os.path.getsize(part_path) < 1024:
            raise RuntimeError(f"下载的 {label} 文件异常偏小或为空，请稍后重试。")

        os.replace(part_path, dst_path)

    def _unpack_file(self, src_path: str, archive_mode: str, final_path: str) -> None:
        if archive_mode == "plain":
            if os.path.abspath(src_path) != os.path.abspath(final_path):
                os.replace(src_path, final_path)
            return

        tmp_out = final_path + ".unpacking"
        try:
            if archive_mode == "gz":
                with open(src_path, "rb") as magic_fh:
                    magic = magic_fh.read(2)
                if magic == b"\x1f\x8b":
                    with gzip.open(src_path, "rb") as fin, open(tmp_out, "wb") as fout:
                        shutil.copyfileobj(fin, fout, length=1024 * 1024)
                    os.replace(tmp_out, final_path)
                    os.remove(src_path)
                else:
                    os.replace(src_path, final_path)
                return

            if archive_mode.startswith("tar.gz:"):
                target_suffix = archive_mode.split(":", 1)[1].lower()
                extracted = False
                with tarfile.open(src_path, "r:gz") as tf:
                    members = [m for m in tf.getmembers() if m.isfile()]
                    chosen = next(
                        (
                            m for m in members
                            if m.name.lower().endswith(target_suffix)
                            or os.path.basename(m.name).lower() == target_suffix
                        ),
                        None,
                    )
                    if chosen is None and len(members) == 1:
                        chosen = members[0]
                    if chosen is not None:
                        src_fh = tf.extractfile(chosen)
                        if src_fh is not None:
                            with src_fh, open(tmp_out, "wb") as fout:
                                shutil.copyfileobj(src_fh, fout, length=1024 * 1024)
                            extracted = True
                if not extracted:
                    raise RuntimeError(f"压缩包中未找到目标注释文件：{target_suffix}")
                os.replace(tmp_out, final_path)
                os.remove(src_path)
                return
        except Exception:
            if os.path.exists(tmp_out):
                try:
                    os.remove(tmp_out)
                except OSError:
                    pass
            raise

        raise ValueError(f"不支持的压缩格式：{archive_mode}")

    def _download_worker(self, item: dict[str, Any], storage_dir: str) -> None:
        gid = item["id"]
        try:
            target_dir = os.path.join(storage_dir, item["folder"])
            try:
                os.makedirs(target_dir, exist_ok=True)
            except OSError as mk_exc:
                raise RuntimeError(
                    f"无法创建基因组保存目录（{target_dir}）：{mk_exc}。请检查磁盘是否只读或已断开，并点击「更改目录」重新选择保存位置。"
                ) from mk_exc
            final_fa = os.path.join(target_dir, item["fasta_filename"])
            final_gff = os.path.join(target_dir, item["gff_filename"])

            # 1. 下载基因组 FASTA（0% -> 62%）
            if not (os.path.isfile(final_fa) and os.path.getsize(final_fa) > 5_000_000):
                raw_fa = final_fa if item["fasta_archive"] == "plain" else final_fa + ".download"
                reused_fa = False
                if item["fasta_archive"] != "plain" and os.path.isfile(raw_fa) and os.path.getsize(raw_fa) > 1_000_000:
                    try:
                        self._update_task(gid, status="extracting", progress=64, message="检测到已缓存 FASTA 压缩包，尝试直接解压…")
                        self._unpack_file(raw_fa, item["fasta_archive"], final_fa)
                        reused_fa = True
                    except Exception:
                        reused_fa = False
                if not reused_fa:
                    fa_sources = [{"url": item["fasta_url"], "archive": item["fasta_archive"]}] + list(item.get("fasta_fallbacks") or [])
                    last_fa_exc: Optional[Exception] = None
                    for idx_s, src in enumerate(fa_sources):
                        s_arch = src["archive"]
                        s_raw = final_fa if s_arch == "plain" else f"{final_fa}.download.{idx_s}"
                        try:
                            self._curl_download(
                                src["url"], s_raw, gid, "基因组 FASTA", 2, 58, item["fasta_est_bytes"]
                            )
                            if s_arch != "plain":
                                self._update_task(gid, status="extracting", progress=64, message="正在解压基因组 FASTA…")
                                self._unpack_file(s_raw, s_arch, final_fa)
                            last_fa_exc = None
                            break
                        except Exception as exc:
                            last_fa_exc = exc
                    if last_fa_exc is not None:
                        raise last_fa_exc

            # 2. 下载基因注释 GFF3（66% -> 94%）
            if not (os.path.isfile(final_gff) and os.path.getsize(final_gff) > 100_000):
                raw_gff = final_gff if item["gff_archive"] == "plain" else final_gff + ".download"
                reused_gff = False
                if item["gff_archive"] != "plain" and os.path.isfile(raw_gff) and os.path.getsize(raw_gff) > 50_000:
                    try:
                        self._update_task(gid, status="extracting", progress=96, message="检测到已缓存 GFF3 压缩包，尝试直接解压…")
                        self._unpack_file(raw_gff, item["gff_archive"], final_gff)
                        reused_gff = True
                    except Exception:
                        reused_gff = False
                if not reused_gff:
                    gff_sources = [{"url": item["gff_url"], "archive": item["gff_archive"]}] + list(item.get("gff_fallbacks") or [])
                    last_gff_exc: Optional[Exception] = None
                    for idx_s, src in enumerate(gff_sources):
                        s_arch = src["archive"]
                        s_raw = final_gff if s_arch == "plain" else f"{final_gff}.download.{idx_s}"
                        try:
                            self._curl_download(
                                src["url"], s_raw, gid, "基因注释 GFF3", 66, 28, item["gff_est_bytes"]
                            )
                            if s_arch != "plain":
                                self._update_task(gid, status="extracting", progress=96, message="正在解压基因注释 GFF3…")
                                self._unpack_file(s_raw, s_arch, final_gff)
                            last_gff_exc = None
                            break
                        except Exception as exc:
                            last_gff_exc = exc
                    if last_gff_exc is not None:
                        raise last_gff_exc

            self._update_task(
                gid,
                status="ready",
                progress=100,
                message="下载并解压完成，已就绪！",
                error=None,
            )
        except Exception as exc:
            err_msg = str(exc)
            if "ftp.ncbi.nlm.nih.gov" in (item.get("fasta_url") or "") and ("28" in err_msg or "timed out" in err_msg.lower() or "56" in err_msg):
                err_msg = f"{err_msg}（NCBI 官方节点受当前网络环境限制超时，可点击「选本机文件」直接关联本地基因组，或通过直链浏览器下载后导入）"
            self._update_task(
                gid,
                status="error",
                message="下载中断，可点击重试（支持断点续传）",
                error=err_msg,
            )
