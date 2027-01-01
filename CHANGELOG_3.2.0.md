# SeqFree v3.2.0 Release Notes (Scientific Hardening & Full QA Closure)

Release Date: 2027-01-01

SeqFree v3.2.0 is a scientific-rigor and software-quality upgrade over v3.1.1, keeping the offline desktop architecture, 4 integrated workflows, 23-entry Crop Genome Hub, and built-in offline knowledgebases while hardening edge-case statistical logic, reporting transparency, frontend parameter safety, and automated test coverage.

## Core Scientific & Algorithmic Improvements

1. **W1 MutMap / BSA Sliding-Window Density Parity (`app/bsa_algorithms.py`)**:
   - Exact per-window SNP counts (`N_VARIANTS`) are now computed directly from the filtered site array during multi-algorithm cross-validation and written to `multi_method/multi_method_windows.tsv` (compatible with both 5-column and 6-column `sliding_window.tsv`).
   - Unified the `>= 3 SNPs/window` guard (when total evaluable sites >= 20, matching `mutmap/window.py`) across `consensus_regions.tsv` and `candidate_regions.tsv`, preventing isolated 1-SNP spikes from entering multi-metric peaks.
   - Exported `min_window_variants` in `multi_method_summary.json` for full reproducibility.

2. **W2 Transgene & T-DNA Screening Transparency and Internal-Junction Classification (`app/transgene_analyzer.py`)**:
   - Transparently preserved all sub-threshold (`ABSENT`) panel elements with nonzero raw BAM support (`subthreshold_elements`) with exact `>= 1x` covered bases (`covered_bp_1x`, `coverage_pct_1x`), mean depth, mapped reads, and explicit `max_contiguous_bp` + `max_contiguous_min_depth` (`>= 2x`) fields, eliminating `>= 1x` vs `>= 2x` metric conflation.
   - Recorded matched-WT raw panel hits (`wt_panel_hits`) in `transgene_summary.json`.
   - Recorded exact host chromosome coordinates (`host_start`, `host_end`) during 21-mer host self-masking, automatically classifying breakpoints overlapping host-homologous panel loci (`INTERNAL_HOST_HOMOLOG`) or recurring within +/-50 bp across multiple independent lines without T-DNA border linkage (`PUTATIVE_INTERNAL_JUNCTION`, e.g., vector-borne endogenous promoter/intron junctions) and downgrading them to `LOW_INTERNAL` while preserving `raw_confidence`, `linked_elements`, and separate `high_confidence_loci` / `internal_junction_loci` counts.
   - Automatically audited pairwise sequence overlaps (>= 30 bp) within the 46-element panel (`transgene_panel_info.overlapping_pairs`) and reported per-element non-overlapping `unique_region_reads`.

3. **W3 CRISPR Target-Site Assessment Hardening (`app/compare_analyzer.py`, `app/worker.py`)**:
   - Hardened the target-window low-depth rescue channel: strictly requires `ALT AD >= 2` (removing the single-read `ALT AD >= 1 & AF >= 0.25` exception) and rejects records with missing `QUAL`/`DP`/`AD` fields.
   - Removed cross-site AF summation (`sum_af >= 0.85`) for calling `EDITED_HOM`; multiple distinct unphased heterozygous sites now remain `EDITED_HET` with explicit `unphased_multi_hit = true` and a phasing disclosure note.
   - Separated core sgRNA/cut-site editing calls from padding-window flanking SNPs (`FLANKING_SNP_ONLY`).
   - Added BAM-backed target coverage verification (`_query_target_bam_depths`, automatically wired from upstream material BAMs in `app/worker.py`) to distinguish `NO_COVERAGE` (`0x`) and `LOW_COVERAGE` (`< min_depth`) from true `UNEDITED` calls, while explicitly marking VCF-only runs as `coverage_verified = false`.

4. **W4 Two-Genome Pure-NumPy Engine Hardening (`app/genome_compare.py`)**:
   - Added local inversion detection (`SV_INV`) on large (>4 kb) non-collinear intervals via reverse-complement 19-mer anchoring, calling internal variants on `-` strand and counting aligned bases accurately.
   - Separated true large insertions/deletions (`|delta_len| > max_indel_len`, `SV_INS`/`SV_DEL`) from unresolved complex spans (`|delta_len| <= max_indel_len`, `UNRESOLVED_COMPLEX`) and appended `ref_span_bp`, `query_span_bp`, and `net_len_diff` to `structural_variants.tsv`.
   - Switched `coverage_pct` in `genome_alignment_stats.json` to true base-level aligned coverage while reporting `outer_span_coverage_pct`, `unresolved_ref_bp`, `n_svs_gt1kb`, `n_sv_inversions`, and `n_unresolved_complex`.
   - Applied standard left-alignment & parsimony normalization (`_left_normalize_indel`) to Pure-NumPy InDels.

## Frontend, Packaging & QA Fixes

- **Zero-value parameter safety (`app/static/app.js`, `app/static/modules/primer_ui.js`)**: Replaced `parseInt/parseFloat || default` patterns with `Number.isFinite`-safe parsers so legitimate `0` settings (`compare_min_depth`, `target_padding`, `strand_bias`, `min_mq`, `min_bq`, etc.) are never silently overwritten.
- **Download anchor hygiene (`app/static/index.html`)**: Removed hardcoded `href="#"` from all 26 `<a download>` elements so inactive buttons never trigger accidental `index.html` downloads.
- **Complete English i18n coverage (`app/static/i18n.js`)**: Added all remaining ~50 UI labels, headers, and v3.2.0 W3 target-status badges.
- **Methods citation & metadata fixes**: Updated the built-in SCI Methods template to cite `SeqFree v3.2.0` and `Ensembl Plants (Yates et al., 2022, Nucleic Acids Res 50:D996-D1003; Release 60)`; added `kb_origin` to `phenotype_summary.json`; widened upstream sample-name token truncation from 36 to 80 chars (`app/upstream_pipeline.py`).
- **Full automated unit-test closure (`tests/`)**: Repaired all legacy router/module-split test assertions, eliminated WSL blocking in unit tests, and added `tests/test_v320_scientific_hardening.py` covering all SW-2, SW-3, and SW-5 adversarial edge cases.
