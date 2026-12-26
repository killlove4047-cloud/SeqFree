# SeqFree v3.1.1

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

See [CHANGELOG_3.1.1.md](CHANGELOG_3.1.1.md) for detailed release notes and [Releases](https://github.com/killlove4047-cloud/SeqFree/releases/latest) to download pre-built packages.

---

## Four Core Workflows

1. **Gene Cloning (MutMap / MutMap+ / WT-Free BSA)**
   - Runs **MutMap v3.0.0** exact analytical PMF `SNP-index`, **Magwene $G'$-statistic** (left-tail MAD log-normal null + Benjamini–Hochberg FDR), and **Hill $\mathrm{ED}^4$** (`median + 3×MAD`) on identical filtered variants for three-algorithm consensus cross-validation.
   - Integrates pure-Python GFF3 functional annotation (zero Java/SnpEff dependency), 5-species offline cloned-gene phenotype linking, 16-species protein domain annotation, and one-click *in-silico* molecular marker design (**Sanger**, **natural CAPS**, **1-bp mismatch dCAPS**, and **FAM/HEX KASP**).
2. **Transgene & T-DNA Screening**
   - Screens paired-end FASTQ or BAM/SAM files against the host genome plus a built-in **46-element NCBI-verified plant transgene & plasmid backbone panel** (or custom FASTA/GenBank `.gb/.gbk` vectors).
   - Performs automatic **21-mer host endogenous homology masking**, optional **wild-type (WT) negative-control subtraction**, and discordant/split-read plant genome insertion-site mapping with GFF3 gene annotation.
3. **Cultivar / Material Comparison & CRISPR Target Verification**
   - Unified differential variant and gene comparison (Line vs. WT or single line vs. reference) with SQLite-backed full-table pagination and streamed CSV exports.
   - Supports CRISPR target/PAM verification with independent rescue of heterozygous, `0/0→1/2` compound-heterozygous, and low-frequency chimeric edits.
4. **Two-Genome Assembly Comparison**
   - Performs whole-genome synteny alignment, SNP/InDel/SV calling, and gene/phenotype impact profiling via WSL2/local `minimap2` or the built-in pure-NumPy native synteny engine.

---

## Key Features

- **Zero-Code Bilingual Desktop UI (EN/ZH):** Native OS file pickers read large FASTQ/BAM/VCF files in place without copying onto the system drive; switch between English and Simplified Chinese anytime without resetting form inputs or analysis results.
- **Desktop-Scale Upstream Pipeline (`FASTQ → VCF`):** Runs locally via WSL2 (Windows, bundled ~21 MB offline bioinformatics toolkit + `wsl_update_x64.msi`) or native macOS (`fastp`, `minibwa`, `bwa-mem2`, `bwa`, `minimap2`, `samtools`, `bcftools`). Features adaptive thread/sort-memory budgeting, dynamic 2–10 Mb BED-chunk parallel calling, reusable WT BAM auto-discovery, automatic WSL2 page-cache reclamation, and hot-restart / checkpoint resumption.
- **Built-in Multi-Crop Offline Knowledgebases:**
  - **41,791 cloned/functional genes** across 5 species: Rice (FunRiceGenes + Oryzabase + 33,663 RAP–MSU pairs + **309,072 cultivar ortholog mappings** across 10 rice assemblies), *Arabidopsis* (NCBI/TAIR), Maize (MaizeGDB B73 v5), Tomato (SGN), and Soybean (SoyBase), plus custom CSV/TSV import for any species.
  - **762,257 genes** with **Pfam / InterPro / UniProt** protein domain annotations spanning **16 plant species** (Ensembl Plants BioMart).
  - **23 official paired reference genome + GFF3 entries** covering 16 plant species in the built-in Genome Hub with one-click resumable downloads.
- **Publication-Ready Outputs & Reproducibility:** Generates a single-layer `00_核心结果直达/` deliverable view, standalone zero-CDN offline HTML reports, interactive chromosome zoom viewers, and one-click **SCI Submission Bundles (`.zip`)** containing 300 DPI PNG, TrueType-embedded PDF/SVG vector plots, formula-injection-safe CSV tables, and a pre-filled `Methods_and_Legends_Template.md`.
- **Portable Project Recovery:** Copied or migrated result folders placed into `runs/` are automatically scanned and re-indexed upon startup, directory switch, or refresh.

---

## Quick Start

### Option A · Windows Portable (Windows 10/11 x64, Bundled Python 3.12)

1. Download **`SeqFree-Windows-Portable-3.1.1.zip`** from the [latest release](https://github.com/killlove4047-cloud/SeqFree/releases/latest) and extract it to a writable non-system directory with sufficient free disk space (e.g., `D:\SeqFree-3.1.1`).
2. Close any older running instance from the system tray and double-click **`Start_in_English.cmd`** (English UI) or **`SeqFree.exe`** (default).
3. Offline VCF/BAM/SAM analysis and all built-in demos work immediately without WSL2. For local FASTQ alignment, follow the one-click WSL2 environment setup inside the workbench.

### Option B · macOS (Apple Silicon M1–M4 & Intel)

1. Download **`SeqFree-macOS-3.1.1.zip`** from the [latest release](https://github.com/killlove4047-cloud/SeqFree/releases/latest) and extract it to a writable folder.
2. Double-click **`Start_SeqFree_EN.command`** (English UI) or **`启动_SeqFree.command`**. On first launch, the launcher verifies Python 3.10–3.13, creates a reusable shared virtual environment at `~/.seqfree/venv-3.1` (~1–3 min once; subsequent launches and version upgrades open in seconds), and launches the local web UI.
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

## Validation Benchmarks

### 1. Rice *Hd16* / *EL1* Gene Cloning (45.0 GB Paired-End Clean Data)

Measured on a standard Windows desktop (12 logical CPU cores, 31.8 GB RAM, 15.9 GB WSL2 quota) using **45.0 GB** paired-end rice Clean Data (`10079` WT [26.0 GB, 85.98M reads] + `SC247` EMS F2 bulk [19.0 GB, 64.63M reads]) aligned to Nipponbare MSU7 (373 Mb):

| Stage | Observed Output / Accuracy | Runtime (Multi-Core + `/tmp` Cache) |
| :--- | :--- | :---: |
| Shared Reference Index (`NIP_MSU7.fa`) | Persistent reuse (`36.5 s` initial build, `3.97 GB` peak RSS) | **0.0 s** (reused) |
| WT Alignment + Sort + Dedup (`10079`, 26.0 GB) | 85.98M → 82.46M properly paired reads (`2.29 GB` peak RSS) | **34.25 min** |
| F2 Bulk Alignment + Sort + Dedup (`SC247`, 19.0 GB) | 64.63M → 61.81M properly paired reads (`2.40 GB` peak RSS) | **25.63 min** |
| Parallel 12-Chr `bcftools` Calling | 24,580 biallelic variants (`1.30 MB` VCF.GZ, median MQ = 49.04) | **6.12 min** |
| MutMap + GFF3 + 3-Alg + Phenotype + HTML | 2,044 kept variants → **1 unique 3/3 consensus peak (`Chr3: 27.50–36.30 Mb`)** | **14 s** |
| Causal Gene & Marker Design | **Rank #1 S-tier *Hd16* / *EL1* (`LOC_Os03g57940`, `p.Ala331Val`, SI = 1.00)** + Sanger, *NheI* CAPS & KASP | **< 1 s** |
| **Total End-to-End (`FASTQ → Primers`)** | **Zero OOM & zero system-drive overflow** | **66.2 min** (~32.0 min w/ WT-BAM reuse) |

### 2. Cross-Species Validation: *Arabidopsis* *son1* / *BIG* (`SRP119118`, 12.05 GB Raw Reads)

Processed end-to-end on Windows/WSL2 against TAIR10 (119.7 Mb): SeqFree pinpointed the published causal *son1*/*BIG* splice-acceptor mutation (`AT3G02260`, `Chr3:433,767 C>T`, `SNP-index = 1.00`, Hearn *et al.*, 2018) within the dominant `Chr3: 0.00–4.70 Mb` consensus peak, with ready-to-order Sanger, dCAPS (*TaqI*), and KASP assays.

### 3. Transgene Screening & CRISPR Validation: Rice TKC2 *SE5* (`PRJNA1254482`)

Validated on published rice TKC2 whole-genome sequencing lines (Zhu *et al.*, 2025, *Plant Biotechnology Journal*): automatically separated transgene-present (`RUBY+` / escaped green) from transgene-free lines with 21-mer endogenous masking, mapped host T-DNA insertion breakpoints, and recovered heterozygous/chimeric frameshift edits at the *SE5* (`LOC_Os06g40080`) CRISPR target locus.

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
