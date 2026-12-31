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
   - Runs **MutMap v3.0.0** exact analytical PMF `SNP-index`, **Magwene $G'$-statistic** (left-tail MAD log-normal null with $\hat{\sigma} = \max(1.4826 \times \mathrm{MAD}_{\text{left}}, 0.12)$ and Benjamini–Hochberg FDR; theoretical Bonferroni display-line fallback only when zero genome-wide windows pass BH-FDR $\le 0.05$), and **Hill $\mathrm{ED}^4$** ($\mathrm{median}(\mathrm{ED}^4) + 3 \times 1.4826 \times \mathrm{MAD}(\mathrm{ED}^4)$) on identical filtered variants for three-algorithm consensus cross-validation.
   - Integrates pure-Python GFF3 functional annotation (zero Java/SnpEff dependency), 5-species offline curated functional/cloned gene phenotype linking, 16-species protein domain annotation, and one-click *in-silico* molecular marker design (**Sanger**, **natural CAPS** [32 enzymes], **1-bp mismatch dCAPS**, and **FAM/HEX KASP** via SantaLucia nearest-neighbor thermodynamics).
2. **Transgene & T-DNA Screening**
   - Screens paired-end FASTQ or BAM/SAM files against the host genome plus a built-in **46-element NCBI-verified plant transgene & plasmid backbone panel** (or custom FASTA/GenBank `.gb/.gbk` vectors).
   - Performs automatic **21-mer host endogenous homology self-masking**, optional **own-WT negative-control subtraction**, and discordant/split-read plant genome insertion-site mapping with GFF3 gene annotation.
3. **Cultivar / Material Comparison & CRISPR Target Verification**
   - Unified differential variant and gene comparison (Line vs. own-WT or single line vs. reference) with SQLite-backed full-table pagination and streamed CSV exports without Top-*N* truncation.
   - Supports CRISPR target/PAM verification with zygosity-agnostic rescue of heterozygous, `0/0→1/2` compound-heterozygous, and low-depth edits.
4. **Two-Genome Assembly Comparison**
   - Performs whole-genome synteny alignment, SNP/InDel/SV calling, and gene/phenotype impact profiling via WSL2/local `minimap2` (`asm5`/`asm10`/`asm20`) or the built-in zero-dependency pure-NumPy native synteny engine.

---

## Key Features

- **Zero-Code Bilingual Desktop UI (EN/ZH):** Native OS file pickers read large FASTQ/BAM/VCF files in place without copying onto the system drive; switch between English and Simplified Chinese anytime without resetting form inputs or analysis results.
- **Desktop-Scale Upstream Pipeline (`FASTQ → VCF`):** Runs locally via WSL2 (Windows: `20.6 MB` offline bioinformatics toolkit + `16.3 MB` `wsl_update_x64.msi` bundled in the `120.6 MB` Full edition, or downloaded on demand by the `53.3 MB` Lite edition) or native macOS (`fastp`, `minibwa`, `bwa-mem2`, `bwa`, `minimap2`, `samtools`, `bcftools`). Features adaptive thread/sort-memory budgeting, 16 GB low-RAM protection, USB I/O protection, dynamic 2–10 Mb BED-chunk parallel calling, reusable WT BAM auto-discovery, automatic WSL2 page-cache reclamation, and hot-restart / checkpoint resumption.
- **Built-in Multi-Crop Offline Knowledgebases:**
  - **41,791 curated cloned and functionally annotated genes** across 5 species: Rice (4,554 FunRiceGenes cloned genes + Oryzabase + 33,663 RAP–MSU pairs + **309,072 cultivar-to-NIP_MSU7 ortholog bridges** across 10 rice assemblies), *Arabidopsis* (TAIR/Araport11), Maize (MaizeGDB B73 v5), Tomato (SGN), and Soybean (SoyBase), plus custom CSV/TSV import for any species.
  - **762,257 genes** with **Pfam / InterPro / UniProt** protein domain annotations spanning **16 plant species** (Ensembl Plants BioMart; bundled in Full/macOS packages and available as an optional add-on for Lite editions).
  - **23 official paired reference genome + GFF3 entries** covering 16 plant species in the built-in Crop Genome Hub with one-click resumable downloads.
- **Publication-Ready Outputs & Reproducibility:** Generates a single-layer `00_核心结果直达/` deliverable view, standalone zero-CDN offline HTML reports, interactive chromosome zoom viewers, and one-click **SCI Submission Bundles (`.zip`)** containing 300 DPI PNG, TrueType-embedded PDF/SVG vector plots, formula-injection-safe CSV tables, and a pre-filled `Methods_and_Legends_Template.md`.
- **Portable Project Recovery:** Copied or migrated result folders placed into `runs/` are automatically scanned and re-indexed upon startup, directory switch, or refresh.

---

## Quick Start

### Option A · Windows Portable (Windows 10/11 x64, Bundled Python 3.12)

1. Download **`SeqFree-Windows-Portable-3.1.1-Lite.zip`** (`53.3 MB`, recommended compact download) or **`SeqFree-Windows-Portable-3.1.1.zip`** (`120.6 MB`, Full offline edition bundling the 16-species protein-domain KB, `20.6 MB` offline WSL2 bioinformatics toolkit, and `16.3 MB` `wsl_update_x64.msi`) from the [latest release](https://github.com/killlove4047-cloud/SeqFree/releases/latest) and extract it to a writable non-system directory with sufficient free disk space (e.g., `D:\SeqFree-3.1.1`).
2. Close any older running instance from the system tray and double-click **`Start_in_English.cmd`** (English UI) or **`SeqFree.exe`** (default).
3. Offline VCF/BAM/SAM analysis and all built-in 5-minute demos work immediately without WSL2. For local FASTQ alignment, follow the one-click WSL2 environment setup inside the workbench (offline cache included in Full; downloaded on demand in Lite).
4. *(Optional for Lite)* Extract **`SeqFree-ProteinDomains-Addon-3.1.1.zip`** (`26.3 MB`) into `app/data/` to add offline 16-species protein-domain annotation.

### Option B · macOS (Apple Silicon M1–M4 & Intel)

1. Download **`SeqFree-macOS-3.1.1.zip`** (`36.2 MB`, recommended Full edition) or **`SeqFree-macOS-3.1.1-Lite.zip`** (`9.7 MB`) from the [latest release](https://github.com/killlove4047-cloud/SeqFree/releases/latest) and extract it to a writable folder.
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

## Cross-Platform Validation Benchmarks (24 Completed Runs + 4 Formal v3.1.1 Regression Runs, 0 OOM)

All 24 archived benchmark runs (22 v3.1.0 + 2 supplemental v3.1.1) plus 4 formal v3.1.1 cross-workflow regression runs (W1–W4, 100% byte-identical variant tables vs. v3.1.0) were executed locally on two consumer machines — a **Windows 10 x64 desktop** (Intel Core i5-12400, 12 threads, 31.8 GB RAM, 24 GB WSL2) and a **fanless Apple MacBook Air M4** (10 cores, 16.0 GB unified memory) — using four publicly archived, peer-reviewed datasets spanning an 18-fold genome-size range (`120 Mb–2.18 Gb`):

| Workflow | Published Dataset & Genome | Windows i5-12400 | MacBook Air M4 (16 GB) | Key Verified Biological Output & Cross-OS Parity |
| :--- | :--- | :---: | :---: | :--- |
| **W1 · Rice MutMap** | *OsLHY*/*lem1* (`PRJCA084682`, ~18 Gb clean, NIP_MSU7; Sun *et al.*, 2021, *PBJ*) | 22.1 min (SSD)<br>36.9 min (USB) | 15.5 min | **100% identical outputs** · 583 variants → top Chr8:0.00–8.60 Mb peak (`SI = 1.00`, `G' = 69.46`, `ED⁴ = 4.00`; 12 `ED⁴`-only peaks suppressed); **Rank #1 *OsLHY*/*OsCCA1*** (`LOC_Os08g06110`, `Chr8:3,366,674 G>A`, `p.Arg15Lys`, `DP = 16×`; sole `HIGH/MODERATE` variant with `SI ≥ 0.90`, **#1/21 even with curated KBs disabled**) |
| **W1 · *Arabidopsis* MutMap** | *dii365.3*/*CYP83A1* (`PRJNA646686`, 11.6 Gb clean, TAIR10; Casanova-Sáez *et al.*, 2025, *Physiol. Plant.*) | 15.9 min | 12.8 min | **100% identical outputs** · 1,084 variants → **six three-metric (3/3) Chr4 segments** (0.50–14.95 Mb; `G' = 76.51`, `FDR = 2.02 × 10⁻⁴`, `ED⁴ = 3.50`; reproducing the original Easymap locus); recovers both published *CYP83A1* EMS missense hits (`p.Thr178Met`, `p.Arg401Cys`; unique dual-hit gene, No-KB `#4/52`) |
| **W1 · 2.18 Gb Maize MutMap** | *gt1*;*ra3-rzl4* WT-free (`PRJNA656888` / `SRR12442711`, 30.0 Gb, B73 v5; Klein *et al.*, 2022, *PNAS*) | 7.54 h<br>(225 chunks: 7.9 min, 0 OOM) | 6.41 h<br>(225 chunks: 6.2 min, 0 OOM) | **99.985% raw-VCF parity** (`913,373` vs `913,356` kept) · Interval-level & 16 GB scalability validation: identical main-chrom 3/3 spans on Chr1 (`gt1`/A619) & Chr7:167.00–183.50 Mb (*RA3*, `G' = 27.18`, `FDR = 7.56 × 10⁻¹¹`; 8 short unplaced scaffolds also met 3/3 before `--min-contig-len 10 Mb`; causal `Chr7:175,983,580 C>T` [B73 v5 `p.Ala335Thr` = v3 `Ala337Thr`] is present at 12× / 100% T but dropped by default `bcftools -C 50` across flanking A619 indels) |
| **W2 · 3-Line Transgene Audit** | Rice TKC2 (`PRJNA1254482`, 3.0 Gb raw/line [2.98 Gb post-QC] ± 4.0 Gb raw own-WT `SRR34298246`, ZH11; Zhu *et al.*, 2025, *PBJ*) | 12.7 min (no-WT, 3L)<br>19.8 min (+WT, 3L)<br>13.0 min (+WT, 1L) | 3.4–3.5 min (no-WT, 1L)<br>8.7 min (+WT, 1L) | **3/3 case-level verdict agreement (±WT)** · 5/46 elements host-excluded (≥50% 21-mer homology: 4 at 100% + *ZmAA1* 67.4%, leaving **41 evaluable**): Cat1 RUBY+ (`FAIL: 16/41` incl. *HvLTP2*, 2 HIGH loci), visually green escape Cat2 (`FAIL: 15/41` incl. 100% RUBY & 99.6% zCas9, 3 HIGH loci), Cat3 control (`PASS: 0/41` reportable; 2 reads / 52 bp [6.7%] sub-threshold on `CaMV_35S_Promoter`, 0 loci) |
| **W3 · Own-WT Target-Site Diff** | Rice *SE5* 3-line ±own-WT ablation (`PRJNA1254482`, 3.0 Gb raw/line, ZH11; Zhu *et al.*, 2025, *PBJ*) | 5.9–7.1 min (no-WT)<br>12.3–14.0 min (+WT) | 8.8 min (Cat1 +WT) | **100% byte-identical parity (Cat1)** · Matched-WT pairing reduces retained variant records by **91.9% in Cat1** (`8,934 → 726`), **91.4% in Cat2** (`8,905 → 770`), and **91.0% in Cat3** (`8,108 → 731`); at *SE5*, Cat1 (`Chr6:24,520,686 GA>GAA`, `0/1`, `AF = 0.43`, `DP = 7×`) passes default `DP ≥ 5` (`n_rescued = 0`, not distinguishing het vs. mosaic), while Cat2 (`4×`) and Cat3 (`−3 bp, 3×`) appear in unfiltered VCFs only |
| **W4 · Two-Genome Diff** | NIP_MSU7 (ref) → ZH11 (query), ~375 Mb (Kawahara *et al.*, 2013; Qin *et al.*, 2021) | 9.3 min (`minimap2`)<br>2.4 min (`pure-NumPy`, no WSL2) | 4.5 min (`minimap2`)<br>1.4 min (`pure-NumPy`) | **100% Win/Mac parity per engine** · `minimap2` v2.31 (`342,202` small variants, `1,124` SVs >1 kb, `28,849` genes); zero-dependency `pure-NumPy` (3.2–3.9× faster, `335,248` small variants, `1,747` SVs >1 kb + `668` complex intervals ≤1 kb) shares `27,564` genes (`99.0% / 95.5%`; `19,874 [72.1%]` sharing ≥1 exact small variant), `7,913` `HIGH/MODERATE` genes (`97.7% / 88.2%`), and `162,346` exact SNPs (Jaccard `54.2%`; `Chr6:12–18 Mb` accounts for `90.8%` of `minimap2`-only Chr6 SNPs) |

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
