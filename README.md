# SeqFree v3.2.0

<p align="center">
  <strong>English</strong> | <a href="README.zh-CN.md">简体中文</a>
</p>

[![License: GPL v3](https://img.shields.io/badge/License-GPLv3-blue.svg)](LICENSE)
[![Platform: Windows 10/11 & macOS](https://img.shields.io/badge/Platform-Windows%2010%2F11%20%26%20macOS-0078D6.svg)](#quick-start)
[![UI: English / 中文](https://img.shields.io/badge/UI-English%20%2F%20%E7%AE%80%E4%BD%93%E4%B8%AD%E6%96%87-0F6D7A.svg)](#language-selection)
[![Python 3.10–3.12](https://img.shields.io/badge/Python-3.10%E2%80%933.12-3776AB.svg)](pyproject.toml)
[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.25012994.svg)](https://doi.org/10.5281/zenodo.25012994)

> **SeqFree: Code-free, HPC-free, Fee-free — A Zero-Code Desktop Workbench for Routine Plant Resequencing** *(evolved from PhenoBSA v1.x)*

**SeqFree** is an open-source, cross-platform desktop workbench (**Windows 10/11 Portable** & **macOS Apple Silicon / Intel**) engineered to run routine plant whole-genome resequencing workflows directly on ordinary personal computers — with zero command-line scripting, no external HPC cluster, and no third-party outsourcing fees.

See [CHANGELOG_3.2.0.md](CHANGELOG_3.2.0.md) for detailed release notes and [Releases](https://github.com/killlove4047-cloud/SeqFree/releases/latest) to download pre-built packages.

---

## Four Core Workflows

1. **Gene Cloning (MutMap / MutMap+ / WT-Free BSA)**
   - Runs **MutMap v3.0.0** exact analytical PMF `SNP-index`, **Magwene $G'$-statistic** (left-tail MAD log-normal null with $\hat{\sigma} = \max(1.4826 \times \mathrm{MAD}_{\text{left}}, 0.12)$ and Benjamini–Hochberg FDR; theoretical Bonferroni display-line fallback only when zero genome-wide windows pass BH-FDR $\le 0.05$), and **Hill $\mathrm{ED}^4$** ($\mathrm{median}(\mathrm{ED}^4) + 3 \times 1.4826 \times \mathrm{MAD}(\mathrm{ED}^4)$) on identical filtered variants with unified per-window `N_VARIANTS >= 3` filtering (`min_window_variants = 3` when total sites $\ge 20$) matching standard `candidate_regions.tsv`.
   - Integrates pure-Python GFF3 functional annotation (zero Java/SnpEff dependency), 5-species offline curated functional/cloned gene phenotype linking (with explicit `kb_version` + `kb_origin` provenance), 16-species protein domain annotation, and one-click *in-silico* molecular marker design (**Sanger**, **natural CAPS** [32 enzymes], **1-bp mismatch dCAPS**, and **FAM/HEX KASP** via SantaLucia nearest-neighbor thermodynamics).
2. **Transgene & T-DNA Screening**
   - Screens paired-end FASTQ or BAM/SAM files against the host genome plus a built-in **46-element NCBI-verified plant transgene & plasmid backbone panel** (or custom FASTA/GenBank `.gb/.gbk` vectors) with explicit intra-panel overlap reporting (`overlapping_pairs` & `unique_region_reads`).
   - Performs automatic **21-mer host endogenous homology self-masking** ($\ge 50\%$ auto-exclusion), optional **own-WT negative-control subtraction** (with full `wt_panel_hits` audit), full preservation of nonzero `subthreshold_elements` (`covered_bp_1x`, `coverage_pct_1x`, `max_contiguous_bp` at $\ge 2\times$), and automated downgrading of internal host-promoter/intron or cross-line recurrent non-border junctions (`LOW_INTERNAL`).
3. **Cultivar / Material Comparison & CRISPR Target-Site Assessment**
   - Unified differential variant and gene comparison (Line vs. own-WT or single line vs. reference) with SQLite-backed full-table pagination and streamed CSV exports without Top-*N* truncation.
   - Dual-track CRISPR target-site assessment isolates strict genome-wide `DP >= 5` tables from a hardened target-window rescue channel (`alt_ad >= 2`, non-missing `QUAL`/`DP`/`AD`), prevents unphased multi-site `EDITED_HOM` promotion, separates padding-window SNPs (`FLANKING_SNP_ONLY`), and verifies target BAM depth (`NO_COVERAGE` / `LOW_COVERAGE`).
4. **Two-Genome Assembly Comparison**
   - Performs whole-genome synteny alignment, Tan *et al.* (2015) left-normalized SNP/InDel calling, explicit separation of `>1 kb` `SV_INS`/`SV_DEL`, local inversions (`SV_INV`), and `UNRESOLVED_COMPLEX` intervals, true base-level `coverage_pct`, and gene/phenotype impact profiling via WSL2/local `minimap2` (`asm5`/`asm10`/`asm20`) or the built-in zero-dependency pure-NumPy native synteny engine.

---

## Key Features

- **Zero-Code Bilingual Desktop UI (EN/ZH):** Native OS file pickers read large FASTQ/BAM/VCF files in place without copying onto the system drive; switch between English and Simplified Chinese anytime without resetting form inputs or analysis results.
- **Desktop-Scale Upstream Pipeline (`FASTQ → VCF`):** Runs locally via WSL2 (Windows: `20.6 MiB` offline bioinformatics toolkit + `16.3 MiB` `wsl_update_x64.msi` bundled in the `120.3 MiB` Full edition, or downloaded on demand by the `53.3 MiB` Lite edition) or native macOS (`fastp`, `minibwa`, `bwa-mem2`, `bwa`, `minimap2`, `samtools`, `bcftools`). Features adaptive thread/sort-memory budgeting, 16 GB low-RAM protection, USB I/O protection, dynamic 2–10 Mb BED-chunk parallel calling, reusable WT BAM auto-discovery, automatic WSL2 page-cache reclamation, and hot-restart / checkpoint resumption.
- **Built-in Multi-Crop Offline Knowledgebases:**
  - **41,791 curated cloned and functionally annotated genes** across 5 species: Rice (4,554 FunRiceGenes cloned genes + Oryzabase + 33,663 RAP–MSU pairs + **309,072 cultivar-to-NIP_MSU7 ortholog bridges** across 10 rice assemblies), *Arabidopsis* (TAIR/Araport11), Maize (MaizeGDB B73 v5), Tomato (SGN), and Soybean (SoyBase), plus custom CSV/TSV import for any species.
  - **762,257 genes** with **Pfam / InterPro / UniProt** protein domain annotations spanning **16 plant species** (Ensembl Plants BioMart; bundled in Full/macOS packages and available as an optional add-on for Lite editions).
  - **23 official paired reference genome + GFF3 entries** covering 16 plant species in the built-in Crop Genome Hub with one-click resumable downloads.
- **Publication-Ready Outputs & Reproducibility:** Generates a single-layer `00_核心结果直达/` deliverable view, standalone zero-CDN offline HTML reports, interactive chromosome zoom viewers, and one-click **SCI Submission Bundles (`.zip`)** containing 300 DPI PNG, TrueType-embedded PDF/SVG vector plots, formula-injection-safe CSV tables, and a pre-filled `Methods_and_Legends_Template.md`.
- **Portable Project Recovery:** Copied or migrated result folders placed into `runs/` are automatically scanned and re-indexed upon startup, directory switch, or refresh.

---

## Quick Start

### Option A · Windows Portable (Windows 10/11 x64, Bundled Python 3.12)

1. Download **`SeqFree-Windows-Portable-3.2.0-Lite.zip`** (`53.3 MiB`, recommended compact download) or **`SeqFree-Windows-Portable-3.2.0.zip`** (`120.3 MiB`, Full offline edition bundling the 16-species protein-domain KB, `20.6 MiB` offline WSL2 bioinformatics toolkit, and `16.3 MiB` `wsl_update_x64.msi`) from the [latest release](https://github.com/killlove4047-cloud/SeqFree/releases/latest) and extract it to a writable non-system directory with sufficient free disk space (e.g., `D:\SeqFree-3.2.0`).
2. Close any older running instance from the system tray and double-click **`Start_in_English.cmd`** (English UI) or **`SeqFree.exe`** (default).
3. Offline VCF/BAM/SAM analysis and all built-in 5-minute demos work immediately without WSL2. For local FASTQ alignment, follow the one-click WSL2 environment setup inside the workbench (offline cache included in Full; downloaded on demand in Lite).
4. *(Optional for Lite)* Extract **`SeqFree-ProteinDomains-Addon-3.2.0.zip`** (`26.3 MiB`) into `app/data/` to add offline 16-species protein-domain annotation.

### Option B · macOS (Apple Silicon M1–M4 & Intel)

1. Download **`SeqFree-macOS-3.2.0.zip`** (`36.2 MiB`, recommended Full edition) or **`SeqFree-macOS-3.2.0-Lite.zip`** (`9.6 MiB`) from the [latest release](https://github.com/killlove4047-cloud/SeqFree/releases/latest) and extract it to a writable folder.
2. Double-click **`Start_SeqFree_EN.command`** (English UI) or **`启动_SeqFree.command`**. On first launch, the launcher verifies Python 3.10–3.13, creates a reusable shared virtual environment at `~/.seqfree/venv-3.1` (~1–3 min once; subsequent launches and version upgrades open in seconds), and starts the local web UI.
3. Offline VCF analysis, cultivar comparison, transgene BAM/SAM screening, and pure-NumPy two-genome diff work out of the box. For local FASTQ alignment and `minimap2` assembly comparison, run **`安装上游生信工具_macOS.command`** (or install `fastp`, `minibwa`/`bwa`, `minimap2`, `samtools`, `bcftools` via Homebrew/Conda).

### Option C · Run from Source & Test Suite

```bash
git clone https://github.com/killlove4047-cloud/SeqFree.git
cd SeqFree
pip install -e . -e vendor/MutMap-master
python -m unittest discover -s tests -v    # Cross-platform unit & regression suite
python -m app.main                         # Starts local workbench at http://127.0.0.1:18765
```

---

## Language Selection

- Launch directly in English using **`Start_in_English.cmd`** (Windows) or **`Start_SeqFree_EN.command`** (macOS), or click **EN / ZH** in the top-right navigation bar at any time.
- Language preference is stored locally; switching languages preserves active forms, filters, and open reports without re-running jobs or modifying output files.

---

## Cross-Platform Validation Benchmarks (24 Cross-OS Runs + 12-Line Stratified W2 Cohort + Full v3.2.0 Regressions, 0 OOM)

All benchmarks were executed locally on two consumer machines — a **Windows 10 x64 desktop** (Intel Core i5-12400, 12 threads, 31.8 GB RAM, 24 GB WSL2) and a **fanless Apple MacBook Air M4** (10 cores, 16.0 GB unified memory) — using four publicly archived, peer-reviewed datasets spanning an 18-fold genome-size range (`120 Mb–2.18 Gb`), with full regression verification on **SeqFree v3.2.0**:

| Workflow | Published Dataset & Genome | Windows i5-12400 | MacBook Air M4 (16 GB) | Key Verified Biological Output & v3.2.0 Scientific Hardening |
| :--- | :--- | :---: | :---: | :--- |
| **W1 · Rice MutMap** | *OsLHY*/*lem1* (`PRJCA084682`, ~18 Gb clean, NIP_MSU7; Sun *et al.*, 2021, *PBJ*) | 22.1 min (SSD)<br>36.9 min (USB) | 15.5 min | **100% Win/Mac parity** · 583 kept variants; v3.2.0 unified `N_VARIANTS >= 3` cuts multi-method 2-metric regions from 7 → **2** (top Chr8 peak at `2.40 Mb`, `SI = 0.967`, `3 SNPs`, unified with `candidate_regions.tsv`); **Rank #1 *OsLHY*/*OsCCA1*** (`LOC_Os08g06110`, `p.Arg15Lys`, `DP = 16×`; sole `HIGH/MODERATE` `SI ≥ 0.90`, **#1/21 even under No-KB**) |
| **W1 · *Arabidopsis* MutMap** | *dii365.3*/*CYP83A1* (`PRJNA646686`, 11.6 Gb clean, TAIR10; Casanova-Sáez *et al.*, 2025, *Physiol. Plant.*) | 15.9 min | 12.8 min | **100% Win/Mac parity** · 1,084 variants → **Chr4 3/3 consensus peak** (`8.05 Mb`, `G' = 76.51`, `FDR = 2.02 × 10⁻⁴`, reproducing Easymap); recovers both *CYP83A1* EMS hits (`p.Thr178Met`, `p.Arg401Cys`) at both `N = 20` and published `N = 35` |
| **W1 · 2.18 Gb Maize MutMap** | *gt1*;*ra3-rzl4* WT-free (`PRJNA656888` / `SRR12442711`, 30.0 Gb, B73 v5; Klein *et al.*, 2022, *PNAS*) | 7.54 h<br>(225 chunks: 7.9 min, 0 OOM) | 6.41 h<br>(225 chunks: 6.2 min, 0 OOM) | **99.985% raw-VCF parity** (`913,373` vs `913,356` kept) · v3.2.0 `N_VARIANTS >= 3` cuts noisy unplaced-scaffold 3/3 hits from 8 → **1** (`scaf_88`) at `N = 20`, leaving clean Chr1 (`gt1`/A619) & Chr7:167.00–183.50 Mb (*RA3*, `G' = 27.18`, `FDR = 7.56 × 10⁻¹¹`; retained at `N = 238`); causal `Chr7:175,983,580 C>T` (`p.Ala335Thr`) confirmed at 12× / 100% T without `-C 50` |
| **W2 · 12-Line Stratified Transgene Audit** | Rice TKC2 (`PRJNA1254482`, 3.0 Gb raw/line ± 4.0 Gb raw ZH11 WT `SRR34298246`, ZH11; Zhu *et al.*, 2025, *PBJ*) | 52.3 min (12L +WT, 4.4 min/line)<br>12.7 / 19.8 min (3L ±WT) | 3.4–3.5 min (1L no-WT)<br>8.7 min (1L +WT) | **12/12 WGS concordance (±WT)**: **100% sensitivity** (`7/7`, 95% CI 59.0–100.0%, incl. 3 green escapes) & **100% specificity** (`5/5`, 95% CI 47.8–100.0%, resolving PCR+/WGS− `4-SE5-3-17` as `PASS`) across **41 evaluable** elements (5/46 host-excluded). v3.2.0 preserves all nonzero `subthreshold_elements` (Cat3 `CaMV_35S`: 2 reads, `252 bp` [32.3% ≥1×; `52 bp` ≥2×]), logs all 5 `wt_panel_hits`, and auto-downgrades recurrent internal `OsUbi-intron` & `P-OsNFYB1` junctions to `LOW_INTERNAL` |
| **W3 · Own-WT Target-Site Assessment** | Rice *SE5* 3-line ±own-WT ablation (`PRJNA1254482`, 3.0 Gb raw/line, ZH11; Zhu *et al.*, 2025, *PBJ*) | 5.9–7.1 min (no-WT)<br>12.3–14.0 min (+WT) | 8.8 min (Cat1 +WT) | **100% Win/Mac parity (Cat1)** · Matched-WT pairing reduces retained `DP ≥ 5` records by **91.9%** (Cat1: `8,934 → 726`), **91.4%** (Cat2: `8,905 → 770`), and **91.0%** (Cat3: `8,108 → 731`); hardened v3.2.0 (`alt_ad ≥ 2` + BAM depth) flags candidate *SE5* edits across all 3 lines (Cat1 main `DP ≥ 5`, Cat2 `4×` & Cat3 `3×` via isolated rescue channel) |
| **W4 · Two-Genome Diff** | NIP_MSU7 (ref) → ZH11 (query), ~375 Mb (Kawahara *et al.*, 2013; Qin *et al.*, 2021) | 9.3 min (`minimap2`)<br>**2.18 min** (`pure-NumPy` v3.2.0, no WSL2) | 4.5 min (`minimap2`)<br>1.4 min (`pure-NumPy`) | **v3.2.0 Pure-NumPy breakthroughs**: built-in Tan *et al.* (2015) left-normalization lifts raw InDel Jaccard vs `minimap2` **3.3× (`16.1% → 53.5%`)** and genes sharing ≥1 exact small variant **`72.1% → 98.5%` (`27,234 / 27,636`)**; true base coverage **`95.46%`**; detects **18 local `SV_INV`** (`1,763` >1 kb INS/DEL + `677 UNRESOLVED_COMPLEX`); **100.0% strict `≤5 bp` SV F1 (40/40)** on synthetic Chr1 & **3/3** on 400 kb local inversion controls |

---

## Citation & License

- **License:** GNU General Public License v3.0 or later ([LICENSE](LICENSE)).
- **Zenodo Concept DOI:** [10.5281/zenodo.25012994](https://doi.org/10.5281/zenodo.25012994)
- **Citation Metadata:** See [CITATION.cff](CITATION.cff) (or click GitHub's **"Cite this repository"** button) and [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md) for full upstream tool and database citations (including academic non-commercial terms for Oryzabase/RAP-DB vs. CC BY 4.0 for FunRiceGenes/SGN).

If you use SeqFree in your research, please cite SeqFree together with the underlying MutMap framework (Sugihara *et al.*, 2022, *PeerJ* 10:e13170; Abe *et al.*, 2012, *Nature Biotechnology* 30:174–178) and any upstream tools/databases employed in your workflow.

---

## Contact & Feedback

- **Institution:** Rice Research Institute, Sichuan Agricultural University
- **Maintainer:** Changhui Sun
- **Email:** [sunhui0307@163.com](mailto:sunhui0307@163.com) — Bug reports, feature requests, and academic collaborations are welcome.
