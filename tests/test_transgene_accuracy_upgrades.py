from __future__ import annotations

import os
import random
import tempfile
import unittest
from pathlib import Path

import app.transgene_analyzer as tg_mod
from app.transgene_elements import get_builtin_transgene_seqs


class TransgeneAccuracyUpgradesTests(unittest.TestCase):
    def test_combined_ref_dedups_builtin_elements_and_adds_circular_padding(self) -> None:
        builtin = get_builtin_transgene_seqs()
        hpt = builtin["HPTII_HygR"]
        nos = builtin["NOS_Terminator"]
        rng = random.Random(42)
        pad_a = "".join(rng.choice("ACGT") for _ in range(300))
        pad_b = "".join(rng.choice("ACGT") for _ in range(300))
        pad_c = "".join(rng.choice("ACGT") for _ in range(300))
        vec_seq = pad_a + nos + pad_b + hpt + pad_c

        with tempfile.TemporaryDirectory() as tmp:
            ref_fa = os.path.join(tmp, "host.fa")
            vec_fa = os.path.join(tmp, "vec.fa")
            work_dir = os.path.join(tmp, "work")
            Path(ref_fa).write_text(">Chr1\n" + ("A" * 500) + "\n", encoding="utf-8")
            Path(vec_fa).write_text(f">pCustom\n{vec_seq}\n", encoding="utf-8")

            combined = tg_mod._prepare_combined_ref_fasta(
                ref_fa,
                vec_fa,
                work_dir,
                use_builtin_tdna_panel=True,
                circular_pad_bp=500,
            )
            _, seqs = tg_mod._read_fasta_dict(combined)
            self.assertIn("pCustom", seqs)
            self.assertNotIn("HPTII_HygR", seqs)
            self.assertNotIn("NOS_Terminator", seqs)
            self.assertIn("SpCas9_PlantOpt", seqs)
            # Circular tail padding appended (min(500, len(vec)//4))
            expected_pad = min(500, len(vec_seq) // 4)
            self.assertEqual(len(seqs["pCustom"]), len(vec_seq) + expected_pad)
            self.assertTrue(seqs["pCustom"].endswith(vec_seq[:expected_pad]))

        # Circular coordinate wrap inside analyze_tdna_status
        vec_len = len(vec_seq)
        wrap_recs = [
            {
                "qname": f"circ_{i}",
                "flag": 99,
                "rname": "pCustom",
                "pos": vec_len - 40,
                "end": vec_len + 60,
                "mapq": 60,
                "cigar": "100M",
                "ops": [(100, "M")],
                "rnext": "=",
                "pnext": 1,
                "tlen": 200,
                "seq": "A" * 100,
                "sa": "",
            }
            for i in range(4)
        ]
        res = tg_mod.analyze_tdna_status(
            records=wrap_recs,
            vec_seqs={"pCustom": vec_seq},
            host_chroms={"Chr1"},
            builtin_seqs={},
        )
        self.assertGreater(res["max_depth"], 0)
        self.assertEqual(res["max_contiguous_bp"], 60)
        self.assertGreater(res["coverage_pct"], 0.0)

    def test_host_self_masking_blocks_endogenous_homolog_without_wt(self) -> None:
        rng = random.Random(7)
        endo_seq = "".join(rng.choice("ACGT") for _ in range(300))
        exo_seq = "".join(rng.choice("ACGT") for _ in range(300))

        with tempfile.TemporaryDirectory() as tmp:
            ref_fa = os.path.join(tmp, "rice_host.fa")
            cache_p = os.path.join(tmp, "host_self_mask.json")
            host_chr = ("G" * 200) + endo_seq + ("T" * 200)
            Path(ref_fa).write_text(f">Chr1\n{host_chr}\n", encoding="utf-8")

            masks, regions = tg_mod.compute_host_self_mask(
                ref_fa,
                {"EndoProm": endo_seq, "ExoCas9": exo_seq},
                cache_path=cache_p,
            )
            self.assertTrue(os.path.isfile(cache_p))
            self.assertGreater(len(regions), 0)
            self.assertTrue(masks["EndoProm"].all())
            self.assertFalse(masks["ExoCas9"].any())

            endo_records = [
                {
                    "qname": f"endo_{i}",
                    "flag": 99,
                    "rname": "EndoProm",
                    "pos": 1 + (i % 150),
                    "end": 1 + (i % 150) + 99,
                    "mapq": 0,
                    "cigar": "100M",
                    "ops": [(100, "M")],
                    "rnext": "=",
                    "pnext": 1,
                    "tlen": 200,
                    "seq": endo_seq[:100],
                    "sa": "",
                }
                for i in range(25)
            ]
            # Without WT control, host self-masking prevents endogenous false positive
            res_masked = tg_mod.analyze_tdna_status(
                records=endo_records,
                vec_seqs={},
                host_chroms={"Chr1"},
                builtin_seqs={"EndoProm": endo_seq, "ExoCas9": exo_seq},
                wt_records=None,
                host_self_masks=masks,
            )
            self.assertEqual(res_masked["verdict"], "PASS")
            self.assertEqual(res_masked["mapped_reads"], 0)
            self.assertEqual(res_masked["host_masked_bp"], 124)

    def test_contiguous_micro_fragment_scanner_and_post_wt_read_counting(self) -> None:
        rng = random.Random(99)
        vec_15k = "".join(rng.choice("ACGT") for _ in range(15000))

        # Case A: 70 bp micro-fragment at 5x depth (< 0.5% total plasmid coverage) -> WARNING
        frag_60_recs = [
            {
                "qname": f"f60_{i}",
                "flag": 99,
                "rname": "p15k",
                "pos": 5000,
                "end": 5069,
                "mapq": 60,
                "cigar": "70M",
                "ops": [(70, "M")],
                "rnext": "=",
                "pnext": 5000,
                "tlen": 150,
                "seq": vec_15k[4999:5069],
                "sa": "",
            }
            for i in range(5)
        ]
        res_warn = tg_mod.analyze_tdna_status(
            records=frag_60_recs,
            vec_seqs={"p15k": vec_15k},
            host_chroms={"Chr1"},
            genome_mean_depth=20.0,
            builtin_seqs={},
        )
        self.assertEqual(res_warn["verdict"], "WARNING")
        self.assertEqual(res_warn["max_contiguous_bp"], 70)

        # Case B: 180 bp fragment at 4x depth (~1.2% total plasmid coverage) -> FAIL
        frag_180_recs = [
            {
                "qname": f"f180_{i}",
                "flag": 99,
                "rname": "p15k",
                "pos": 8000,
                "end": 8179,
                "mapq": 60,
                "cigar": "180M",
                "ops": [(180, "M")],
                "rnext": "=",
                "pnext": 8000,
                "tlen": 250,
                "seq": vec_15k[7999:8179],
                "sa": "",
            }
            for i in range(4)
        ]
        res_fail = tg_mod.analyze_tdna_status(
            records=frag_180_recs,
            vec_seqs={"p15k": vec_15k},
            host_chroms={"Chr1"},
            genome_mean_depth=20.0,
            builtin_seqs={},
        )
        self.assertEqual(res_fail["verdict"], "FAIL")
        self.assertEqual(res_fail["max_contiguous_bp"], 180)

        # Case C: WT masks the entire region -> post-mask effective mapped_reads must drop to 0 -> PASS
        res_wt_cleared = tg_mod.analyze_tdna_status(
            records=frag_180_recs,
            vec_seqs={"p15k": vec_15k},
            host_chroms={"Chr1"},
            genome_mean_depth=20.0,
            builtin_seqs={},
            wt_records=frag_180_recs,
        )
        self.assertEqual(res_wt_cleared["verdict"], "PASS")
        self.assertEqual(res_wt_cleared["mapped_reads"], 0)

    def test_breakpoint_consensus_and_pcr_duplicate_filtering(self) -> None:
        vec_seq = "A" * 500
        consistent_clip = "ACGTACGTACGTACGTACGTACGTACGT"
        good_split_recs = [
            {
                "qname": f"sp_{i}",
                "flag": 99,
                "rname": "pVec",
                "pos": 10,
                "end": 69,
                "mapq": 60,
                "cigar": "60M28S",
                "ops": [(60, "M"), (28, "S")],
                "rnext": "Chr1",
                "pnext": 1200 + i,
                "tlen": 0,
                "seq": ("A" * 60) + consistent_clip,
                "sa": f"Chr1,{1200 + i},+,60S28M,60,0;",
            }
            for i in range(4)
        ]
        # Noisy random discordant pair (2 reads, opposite strands, no split support)
        noisy_disc_recs = [
            {
                "qname": "noise_1",
                "flag": 99,
                "rname": "pVec",
                "pos": 100,
                "end": 199,
                "mapq": 10,
                "cigar": "100M",
                "ops": [(100, "M")],
                "rnext": "Chr2",
                "pnext": 5000,
                "tlen": 0,
                "seq": "A" * 100,
                "sa": "",
            },
            {
                "qname": "noise_2",
                "flag": 115,  # reverse strand (0x10)
                "rname": "pVec",
                "pos": 105,
                "end": 204,
                "mapq": 10,
                "cigar": "100M",
                "ops": [(100, "M")],
                "rnext": "Chr2",
                "pnext": 5020,
                "tlen": 0,
                "seq": "A" * 100,
                "sa": "",
            },
        ]
        res = tg_mod.analyze_tdna_status(
            records=good_split_recs + noisy_disc_recs,
            vec_seqs={"pVec": vec_seq},
            host_chroms={"Chr1", "Chr2"},
            builtin_seqs={},
        )
        self.assertEqual(len(res["insertion_loci"]), 1)
        locus = res["insertion_loci"][0]
        self.assertEqual(locus["chrom"], "Chr1")
        self.assertEqual(locus["confidence"], "HIGH")
        self.assertGreaterEqual(locus["softclip_consensus_pct"], 90.0)

        # PCR duplicate flag 0x400 must be filtered by _iter_sam_records
        with tempfile.TemporaryDirectory() as tmp:
            sam_p = os.path.join(tmp, "dup.sam")
            Path(sam_p).write_text(
                "@HD\tVN:1.6\n@SQ\tSN:pVec\tLN:500\n"
                + f"r_uniq\t99\tpVec\t1\t60\t50M\t=\t1\t100\t{'A'*50}\t{'I'*50}\n"
                + f"r_dup\t1123\tpVec\t1\t60\t50M\t=\t1\t100\t{'A'*50}\t{'I'*50}\n",
                encoding="utf-8",
            )
            parsed = tg_mod._iter_sam_records(sam_p)
            self.assertEqual(len(parsed), 1)
            self.assertEqual(parsed[0]["qname"], "r_uniq")

    def test_alignment_script_includes_samtools_markdup_with_fallback(self) -> None:
        script = tg_mod.build_transgene_alignment_script(
            combined_ref_wsl="/tmp/ref.fa",
            work_dir_wsl="/tmp/work",
            sample_jobs=[{
                "key": "S001",
                "name": "Line_01",
                "r1_wsl": "/tmp/L1_1.fq.gz",
                "r2_wsl": "/tmp/L1_2.fq.gz",
                "out_bam_wsl": "/tmp/L1.sorted.bam",
            }],
            dedup_pcr=True,
        )
        self.assertIn("samtools fixmate -m", script)
        self.assertIn("samtools markdup -r", script)
        self.assertIn("HAS_MARKDUP=false", script)


if __name__ == "__main__":
    unittest.main()
