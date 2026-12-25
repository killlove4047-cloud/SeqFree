from __future__ import annotations

import gzip
import os
import tempfile
import unittest

import app.transgene_analyzer as tg_mod
from app.runner import JobManager


class TransgeneWslStabilityTests(unittest.TestCase):
    def test_read_fasta_contig_names_plain_and_gz(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            plain_fa = os.path.join(tmp, "ref.fa")
            with open(plain_fa, "w", encoding="utf-8") as fh:
                fh.write(">Chr1 length=100\nACGT\n>Chr2\nTGCA\n")
            self.assertEqual(tg_mod._read_fasta_contig_names(plain_fa), {"Chr1", "Chr2"})

            gz_fa = os.path.join(tmp, "ref.fa.gz")
            with gzip.open(gz_fa, "wt", encoding="utf-8") as fh:
                fh.write(">Scaffold_1 desc\nAAAA\n>Scaffold_2\nCCCC\n")
            self.assertEqual(tg_mod._read_fasta_contig_names(gz_fa), {"Scaffold_1", "Scaffold_2"})

    def test_alignment_script_uses_safe_sort_mem_and_native_tmp(self) -> None:
        script = tg_mod.build_transgene_alignment_script(
            combined_ref_wsl="/mnt/d/work/combined.fa",
            work_dir_wsl="/mnt/d/work",
            sample_jobs=[
                {
                    "key": "S001",
                    "name": "Line_01",
                    "r1_wsl": "/mnt/d/in/Line_01_1.fq.gz",
                    "r2_wsl": "/mnt/d/in/Line_01_2.fq.gz",
                    "out_bam_wsl": "/mnt/d/work/bam/S001.sorted.bam",
                }
            ],
            data_type="clean",
            conda_env="mutmap",
            threads=0,
        )
        self.assertNotIn("-m 1G", script)
        for token in (
            "AVAIL_RAM_MB",
            "MAP_T",
            "VIEW_T",
            "SORT_T",
            "MAX_SORT_MB=512",
            "SAFE_SORT_MEM",
            '-m "$SAFE_SORT_MEM"',
            '-t "$MAP_T"',
            '-@ "$VIEW_T"',
            '-@ "$SORT_T"',
            "/tmp/seqfree-tg-sort",
            "trap cleanup_tg_tmp EXIT",
            "dump_tg_err",
        ):
            self.assertIn(token, script)

    def test_runner_updates_transgene_minibwa_progress(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            jm = JobManager(project_root=tmp, runs_dir=tmp)
            jid = "tg_prog_test"
            jm._jobs[jid] = {
                "id": jid,
                "mode": "transgene",
                "status": "running",
                "stage": "align",
                "stage_label": "FASTQ 合并载体比对",
                "progress": 40,
                "config": {"samples": []},
            }
            line = "[M::worker_pipeline::58.150*11.97] mapped 100000200 bp in 666668 sequences"
            consumed = jm._update_upstream_progress(jid, line)
            self.assertFalse(consumed)
            self.assertGreater(jm._jobs[jid]["progress"], 40.0)
            self.assertLessEqual(jm._jobs[jid]["progress"], 72.0)
            self.assertIn("已比对", jm._jobs[jid]["stage_label"])
            self.assertIn("Gb", jm._jobs[jid]["stage_label"])


if __name__ == "__main__":
    unittest.main()
