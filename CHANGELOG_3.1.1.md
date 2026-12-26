# Changelog — SeqFree v3.1.1

Release date: 2026-12-26

## Bug Fixes & Improvements

1. **Per-Contig Minimum Alignment Block Threshold in Two-Genome `minimap2` Mode (`app/genome_compare.py`)**
   - Fixed a general filtering bug in `parse_paf_cs_to_variants()` where `eff_min_block_len` was previously computed globally from `min(ref_lengths.values())`. Whenever a plant reference assembly contained even a single short unplaced scaffold (e.g., a few hundred bp `scaffold_xxx` or `ChrUn`), the minimum alignment block threshold for all large chromosomes was inadvertently lowered from `1,000 bp` down to `~50–200 bp`, allowing short fragmented alignments to introduce noise.
   - Replaced the global calculation with a per-contig threshold derived from each alignment record's target contig length `tlen` (`min(min_block_len, max(50, tlen // 2))` when `min_block_len > 0`, otherwise `0`). Large chromosomes now strictly retain the full `1,000 bp` threshold while short unplaced scaffolds and synthetic test sequences continue to relax proportionally.
   - Added standalone regression test `tests/test_paf_contig_min_block.py`.

2. **Repository & SCI Citation Metadata Alignment**
   - Updated repository URLs in `CITATION.cff`, SCI submission `Methods_and_Legends_Template.md` (`app/pub_export.py`), and the in-app citation modal (`app/static/app.js`) from `PhenoBSA` to `https://github.com/killlove4047-cloud/SeqFree`.
   - Switched primary repository documentation (`README.md`, `CHANGELOG_3.1.1.md`) to standard English with a standalone Simplified Chinese guide (`README.zh-CN.md`).
