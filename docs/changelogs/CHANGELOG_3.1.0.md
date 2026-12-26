# Changelog — SeqFree v3.1.0

Release date: 2026-12-25

## Highlights

1. **Streamlined Zero-Setup Architecture (Windows Package Reduced by ~80%)**
   - Removed oversized static Ubuntu rootfs archives; first-time WSL2 setup now downloads Ubuntu automatically with resumable transfers, live speed/ETA display, and automatic mirror fallback.
   - Minimized the bundled offline Linux bioinformatics toolkit (`seqfree-bioenv-linux-x86_64.tar.gz`) from `204.8 MB` to `~21 MB` via minimal ELF shared-library closure (`fastp`, `minibwa`, `bwa-mem2`, `bwa`, `minimap2`, `samtools`, `bcftools`, `tabix`, `bgzip`), ready in 2–5 seconds offline.
   - Retained the bundled official Microsoft WSL2 kernel update (`wsl_update_x64.msi`, `16.3 MB`) and added automatic detection/recovery for damaged WSLg `rdclientax.dll` components.
   - Optimized the macOS launcher (`启动_SeqFree.command` / `Start_SeqFree_EN.command`) to reuse a shared virtual environment (`~/.seqfree/venv-3.1`), skip `/usr/bin/python3` Xcode stubs, and use multi-mirror binary wheel fallbacks.

2. **16 GB RAM Stability & Automatic Resource Reclamation**
   - Low-memory WSL2 systems automatically disable `dd` FIFO pre-read and tighten sorting memory caps (`256 MB`), preventing `Cannot allocate memory` / `SIGPIPE (141)` errors on uncompressed FASTQ inputs.
   - Automatically reclaims WSL2 Linux page cache (`drop_caches`), persisted log buffers, and intermediate Clean Data FASTQ files after each run completes.

3. **Expanded Transgene Screening & Multi-Crop Offline Knowledgebases**
   - Expanded the built-in plant transgene/backbone panel to **46 NCBI-verified elements** (including TKC2 suicide/RUBY cassettes and GFP/YFP/mCherry/LUC/GUS/FLAG/HA/Myc/His6/GST tags) with 21-mer host endogenous masking and WT negative-control subtraction.
   - Expanded offline protein domain annotations to **16 plant species (762,257 genes)** and rice cross-cultivar ortholog mapping to **10 rice assemblies (309,072 mappings)**.
   - Added automatic GFF3 sibling auto-linking upon genome selection across both Quick Analysis and Expert Setup modes.

4. **CRISPR Target Rescue, Full-Table Search & Portable Recovery**
   - Rescues heterozygous, `0/0→1/2` compound-heterozygous, and low-frequency chimeric mutations independently at user-specified CRISPR target/PAM sites.
   - Removed the Top-25 truncation on the overview variant/gene tables in favor of full-dataset pagination, phenotype filtering, and synchronized CSV/SCI bundle exports.
   - Fixed relative interactive viewer links in flat `00_核心结果直达/01_*_Report.html` deliverables for oversized chromosomes/genomes (>8 MB).
   - Added automatic `runs/` folder discovery & re-indexing for copied/migrated results, persistent failed/cancelled job grouping in Progress, and bilingual species/folder-name search in Results and History.
   - Verified with a 10-gate automated release suite (`scripts/release_gate.py`) enforcing 100% byte-level parity across Windows and macOS packages.
