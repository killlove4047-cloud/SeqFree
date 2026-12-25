"""Dedicated regression tests for:
1. Two-genome assembly comparison (PAF cs:Z parsing + native Python engine + GFF3 annotation + API validation).
2. Output folder visibility on Results/Monitor UI and offline cloning report.
"""

from __future__ import annotations

import os
from pathlib import Path
import random
import tempfile
import unittest

from fastapi import HTTPException

from app.compare_analyzer import run_compare_pipeline
from app.express_helper import analyze_express_attachments
from app.genome_compare import parse_paf_cs_to_variants, run_genome_pair_alignment
from app.main import api_create_job
from app.models import JobCreateRequest
from app.result_integrity import inspect_core_outputs
from app.summary_report import build_cloning_summary_report_html

ROOT = Path(__file__).resolve().parents[1]


def _revcomp(seq: str) -> str:
    return seq.translate(str.maketrans("ACGTNacgtn", "TGCANtgcan"))[::-1]


class GenomeCompareAndOutdirTests(unittest.TestCase):
    def test_parse_paf_cs_snps_indels_rev_sv_and_dedup(self):
        with tempfile.TemporaryDirectory() as td:
            paf = Path(td) / "test.paf"
            # Primary block on Chr1: 1-based pos 1..20 (0-based 0..20)
            # =ACGTA (5) *CT (pos 6 C->T) =GGGG (4) +TT (after pos 10 G) =AAAA (4) -CC (del at 15..16) =TTTT (4)
            cs1 = "=ACGTA*ct=GGGG+tt=AAAA-cc=TTTT"
            # Second overlapping block on Chr1 (same span, lower mapq) should be deduplicated
            cs2 = "=ACGTACGGGGAAAACCTTTT"
            # Reverse strand block on Chr2 with a large SV insertion (> 20 bp)
            cs3 = "=ACGTACGTAC+AAAAAAAAAAAAAAAAAAAAAAAAA=TTTT"
            paf.write_text(
                "\n".join([
                    f"q1\t20\t0\t20\t+\tChr1\t100\t0\t20\t19\t20\t60\ttp:A:P\tcs:Z:{cs1}",
                    f"q1b\t20\t0\t20\t+\tChr1\t100\t0\t20\t20\t20\t30\ttp:A:P\tcs:Z:{cs2}",
                    f"q2\t39\t0\t39\t-\tChr2\t100\t10\t24\t14\t39\t55\ttp:A:P\tcs:Z:{cs3}",
                ]) + "\n",
                encoding="utf-8",
            )
            variants, svs, stats = parse_paf_cs_to_variants(
                str(paf),
                ref_lengths={"Chr1": 100, "Chr2": 100},
                min_mapq=20,
                min_block_len=10,
                max_indel_len=20,
            )
            self.assertEqual(stats["n_blocks"], 2)
            self.assertEqual(stats["n_svs"], 1)
            self.assertEqual(svs[0]["sv_type"], "SV_INS")
            self.assertEqual(svs[0]["sv_len"], 25)
            by_pos = {(v["chrom"], v["pos"]): (v["ref"], v["alt"]) for v in variants}
            self.assertEqual(by_pos[("Chr1", 6)], ("C", "T"))
            self.assertEqual(by_pos[("Chr1", 10)], ("G", "GTT"))
            self.assertEqual(by_pos[("Chr1", 14)], ("ACC", "A"))

    def test_native_two_genome_end_to_end_with_gff_annotation(self):
        rng = random.Random(20261217)
        bases = "ACGT"
        # Build Chr1 (1800 bp) with a coding gene on + strand at 301..360 (20 codons, CDS divisible by 3)
        chr1_list = [rng.choice(bases) for _ in range(1800)]
        # Put ATG at 301 (0-based 300): ATG GCT TAC GAA ... (20 codons = 60 bp)
        gene_cds = "ATGGCTTACGAACGTAGCTAGCTAGCTAGCTAGCTAGCTAGCTAGCTAGCTAGCTAGCTAA"  # 61? let's make exact 60 bp
        gene_cds = (
            "ATGGCT"  # M A (codons 1-2: 301..306)
            "TACGAA"  # Y E (codons 3-4: 307..312)
            "CGTTCG"  # R S (codons 5-6: 313..318)
            "GCTACC"  # A T (codons 7-8: 319..324)
            "GGTTAA"  # G *? no, put internal codon GGT AAA (codons 9-10: 325..330)
        )
        gene_cds = (
            "ATGGCT"  # 1: ATG(M), 2: GCT(A)
            "TACGAA"  # 3: TAC(Y) -> TAA(*) stop_gained if C->A at pos 309
            "CGTTCG"  # 5: CGT(R) -> CAT(H) missense if G->A at pos 314
            "GCTACC"  # 7: GCT(A), 8: ACC(T)
            "GGTAAA"  # 9: GGT(G), 10: AAA(K)
            "CTGATC"  # 11: CTG(L), 12: ATC(I)
            "GTTAAC"  # 13: GTT(V), 14: AAC(N)
            "CCGGAA"  # 15: CCG(P), 16: GAA(E)
            "TTTGGC"  # 17: TTT(F), 18: GGC(G)
            "AGCTAA"  # 19: AGC(S), 20: TAA(*)
        )
        assert len(gene_cds) == 60
        chr1_list[300:360] = list(gene_cds)
        ref_chr1 = "".join(chr1_list)

        # Build Chr2 (1200 bp)
        ref_chr2 = "".join(rng.choice(bases) for _ in range(1200))

        # Query genome:
        # - Renamed chr01 from ref_chr1 with:
        #   1) SNP at pos 309: C -> A (stop_gained in LOC_Test01)
        #   2) SNP at pos 314: G -> A (missense_variant in LOC_Test01)
        #   3) 3-bp insertion after pos 700 (before 0-based 700)
        q1_list = list(ref_chr1)
        q1_list[308] = "A"  # 1-based 309: TAC -> TAA (stop_gained)
        q1_list[313] = "A"  # 1-based 314: CGT -> CAT (missense)
        qry_chr1 = "".join(q1_list[:700]) + "GTA" + "".join(q1_list[700:])

        # - Reverse-complemented chr02 from ref_chr2 with a SNP at ref pos 500
        q2_list = list(ref_chr2)
        q2_list[499] = "T" if q2_list[499] != "T" else "G"
        qry_chr2 = _revcomp("".join(q2_list))

        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            ref_fa = td_path / "VarietyA.fa"
            qry_fa = td_path / "VarietyB.fa"
            gff = td_path / "VarietyA.gff3"
            out_dir = td_path / "out"

            ref_fa.write_text(f">Chr1\n{ref_chr1}\n>Chr2\n{ref_chr2}\n", encoding="utf-8")
            qry_fa.write_text(f">chr01\n{qry_chr1}\n>chr02\n{qry_chr2}\n", encoding="utf-8")
            gff.write_text(
                "\n".join([
                    "##gff-version 3",
                    "Chr1\tmanual\tgene\t301\t360\t.\t+\t.\tID=LOC_Test01;Name=TestGene1;Note=Test dwarfism kinase",
                    "Chr1\tmanual\tmRNA\t301\t360\t.\t+\t.\tID=LOC_Test01.1;Parent=LOC_Test01",
                    "Chr1\tmanual\texon\t301\t360\t.\t+\t.\tID=LOC_Test01.1.exon1;Parent=LOC_Test01.1",
                    "Chr1\tmanual\tCDS\t301\t360\t.\t+\t0\tID=LOC_Test01.1.cds1;Parent=LOC_Test01.1",
                ]) + "\n",
                encoding="utf-8",
            )

            cfg = {
                "mode": "compare",
                "compare_input_mode": "two_genomes",
                "ref_genome_path": str(ref_fa),
                "query_genome_path": str(qry_fa),
                "ref_path": str(ref_fa),
                "gff_path": str(gff),
                "sample1_name": "VarietyA",
                "sample2_name": "VarietyB",
                "genome_align_preset": "asm5",
                "genome_engine": "python_native",
                "include_indel": True,
            }

            aln_res = run_genome_pair_alignment(cfg=cfg, out_dir=str(out_dir))
            self.assertTrue(os.path.isfile(aln_res["vcf_path"]))
            self.assertTrue(os.path.isfile(aln_res["stats_path"]))
            self.assertTrue(os.path.isfile(aln_res["sv_tsv_path"]))
            self.assertGreaterEqual(aln_res["stats"]["n_snps"], 3)
            self.assertGreaterEqual(aln_res["stats"]["n_indels"], 1)

            cfg["vcf_path"] = aln_res["vcf_path"]
            cfg["sample1_index"] = 0
            cfg["sample2_index"] = 1
            cmp_res = run_compare_pipeline(cfg=cfg, out_dir=str(out_dir))

            self.assertEqual(cmp_res["input_mode"], "two_genomes")
            self.assertGreaterEqual(cmp_res["kpi"]["n_mutated_genes"], 1)
            self.assertGreaterEqual(cmp_res["kpi"]["n_high_variants"], 1)
            integrity = inspect_core_outputs(str(out_dir), "compare")
            self.assertEqual(integrity["status"], "present", integrity)

            # Verify express helper recognizes two FASTA files
            exp = analyze_express_attachments(paths=[str(ref_fa), str(qry_fa)], intent="compare")
            self.assertTrue(exp["ready"])
            self.assertEqual(exp["input_kind"], "genomes")
            self.assertEqual(exp["recommendation"]["compare_input_mode"], "two_genomes")

            # Verify offline summary report embeds the results folder path
            fake_res = {
                "job": {
                    "id": "test_job",
                    "name": "TwoGenomeTest",
                    "mode": "compare",
                    "out_dir": str(out_dir),
                    "created_at": "2026-12-17 21:00:00",
                    "config": cfg,
                },
                "summary": {},
                "compare": cmp_res,
                "plots": [],
            }
            html_zh = build_cloning_summary_report_html(fake_res, str(out_dir), lang="zh")
            self.assertIn(str(out_dir), html_zh)

    def test_api_rejects_identical_two_genomes(self):
        with tempfile.TemporaryDirectory() as td:
            fa = Path(td) / "G.fa"
            fa.write_text(">c1\nACGTACGT\n", encoding="utf-8")
            req = JobCreateRequest(
                mode="compare",
                compare_input_mode="two_genomes",
                ref_genome_path=str(fa),
                query_genome_path=str(fa),
            )
            with self.assertRaises(HTTPException) as ctx:
                api_create_job(req)
            self.assertEqual(ctx.exception.status_code, 400)

    def test_ui_markers_present_for_outdir_and_two_genomes(self):
        html_text = (ROOT / "app" / "static" / "index.html").read_text(encoding="utf-8")
        js_text = (ROOT / "app" / "static" / "app.js").read_text(encoding="utf-8")
        for marker in (
            "res-output-dir-bar",
            "res-output-dir-path",
            "btn-res-copy-dir",
            "mon-output-dir-bar",
            "qc-output-dir-path",
            "express-two-genomes-wrap",
            "express-genome-pair-box",
            "express-ga-hub-pills",
            "express-gb-hub-pills",
            "express_genome_a",
            "express_genome_b",
        ):
            self.assertIn(marker, html_text if marker not in ("express_genome_a", "express_genome_b") else js_text)
            self.assertIn(marker, js_text)

    def test_zh11_catalog_and_tar_gz_unpack(self):
        import io
        import tarfile
        from app.genome_hub import GENOME_CATALOG, GenomeHubManager

        zh11 = next(g for g in GENOME_CATALOG if g["id"] == "zh11")
        self.assertTrue(zh11["fasta_url"].startswith("https://ricerc.sicau.edu.cn/"))
        self.assertEqual(zh11["fasta_archive"], "tar.gz:ZH11.genome")
        self.assertTrue(zh11["gff_url"].startswith("https://ricerc.sicau.edu.cn/"))
        self.assertEqual(zh11["gff_archive"], "tar.gz:.gff")

        nip_msu7 = next(g for g in GENOME_CATALOG if g["id"] == "nip_msu7")
        self.assertTrue(nip_msu7["fasta_url"].startswith("https://ricerc.sicau.edu.cn/"))
        self.assertTrue(nip_msu7.get("fasta_fallbacks"))
        self.assertTrue(nip_msu7.get("gff_fallbacks"))

        for gid in ("mh63rs3", "zs97rs3"):
            item = next(g for g in GENOME_CATALOG if g["id"] == gid)
            self.assertTrue(item["fasta_url"].startswith("https://riceome.hzau.edu.cn/"))
            self.assertTrue(item["gff_url"].startswith("https://riceome.hzau.edu.cn/"))
            self.assertTrue(item.get("fasta_fallbacks"))
            self.assertTrue(item.get("gff_fallbacks"))

        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            mgr = GenomeHubManager(str(ROOT), str(td_path))
            fa_tar = td_path / "zh11_fa.tar.gz"
            gff_tar = td_path / "zh11_gff.tar.gz"
            with tarfile.open(fa_tar, "w:gz") as tf:
                payload = b">Chr1\nACGTACGT\n"
                info = tarfile.TarInfo("ZH11.genome")
                info.size = len(payload)
                tf.addfile(info, io.BytesIO(payload))
            with tarfile.open(gff_tar, "w:gz") as tf:
                payload = b"Chr1\tIGDBv1\tgene\t1\t8\t.\t+\t.\tID=G1\n"
                info = tarfile.TarInfo("ZH11/ZH11.IGDBv1.Allset.gff")
                info.size = len(payload)
                tf.addfile(info, io.BytesIO(payload))

            fa_out = td_path / "ZH11.fa"
            gff_out = td_path / "ZH11.gff3"
            mgr._unpack_file(str(fa_tar), zh11["fasta_archive"], str(fa_out))
            mgr._unpack_file(str(gff_tar), zh11["gff_archive"], str(gff_out))
            self.assertEqual(fa_out.read_bytes(), b">Chr1\nACGTACGT\n")
            self.assertEqual(gff_out.read_bytes(), b"Chr1\tIGDBv1\tgene\t1\t8\t.\t+\t.\tID=G1\n")

    def test_curl_download_retries_without_resume_on_range_error(self):
        from unittest.mock import patch
        from app.genome_hub import GenomeHubManager

        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            mgr = GenomeHubManager(str(ROOT), str(td_path))
            dst = td_path / "test.fa"
            part = td_path / "test.fa.part"
            part.write_bytes(b"stale_partial_data")

            calls = []

            class FakeProc:
                def __init__(self, cmd, stderr_fh):
                    calls.append(cmd)
                    self.returncode = 33 if len(calls) == 1 else 0
                    if self.returncode == 33:
                        stderr_fh.write(b"curl: (33) HTTP server doesn't seem to support byte ranges.\n")
                        stderr_fh.flush()
                    else:
                        part.write_bytes(b">Chr1\n" + b"A" * 2048 + b"\n")

                def poll(self):
                    return self.returncode

            def fake_popen(cmd, **kwargs):
                return FakeProc(cmd, kwargs["stderr"])

            with patch("app.genome_hub.shutil.which", return_value="curl.exe"), \
                 patch("app.genome_hub.subprocess.Popen", side_effect=fake_popen):
                mgr._curl_download("https://example.com/a.fa", str(dst), "zh11", "FASTA", 0, 50, 4096)

            self.assertEqual(len(calls), 2)
            self.assertIn("-C", calls[0])
            self.assertNotIn("-C", calls[1])
            self.assertTrue(dst.is_file())

    def test_minhash_pairing_and_two_genomes_resume_and_ui_contracts(self):
        import json
        import random
        import sys
        from unittest.mock import patch
        from app.genome_compare import _align_genomes_python_native
        from app.genome_hub import GENOME_CATALOG
        from app import worker

        # 1. MinHash pairing: two chromosomes with length difference still pair 1-to-1
        rng = random.Random(42)
        chr1_a = "".join(rng.choices("ACGT", k=4000))
        chr2_a = "".join(rng.choices("ACGT", k=3500))
        chr1_b = chr1_a[:500] + "A" * 200 + chr1_a[500:]
        chr2_b = chr2_a[:1200] + chr2_a[1300:]

        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            fa_a = td_path / "A.fa"
            fa_b = td_path / "B.fa"
            fa_a.write_text(f">Chr1\n{chr1_a}\n>Chr2\n{chr2_a}\n", encoding="utf-8")
            fa_b.write_text(f">1\n{chr1_b}\n>2\n{chr2_b}\n", encoding="utf-8")
            _vars, _svs, stats = _align_genomes_python_native(str(fa_a), str(fa_b))
            pairs = {p["query_chrom"]: p["ref_chrom"] for p in stats["chrom_pairs"]}
            self.assertEqual(pairs.get("1"), "Chr1")
            self.assertEqual(pairs.get("2"), "Chr2")

        # 2. two_genomes resume does NOT wipe out_dir or crash when run twice
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            job_dir = td_path / "job1"
            out_dir = job_dir / "out"
            job_dir.mkdir(parents=True)
            out_dir.mkdir(parents=True)
            fa1 = td_path / "ref.fa"
            fa2 = td_path / "qry.fa"
            seq1 = "".join(rng.choices("ACGT", k=1200))
            seq2 = seq1[:400] + ("T" if seq1[400] != "T" else "A") + seq1[401:]
            fa1.write_text(f">Chr1\n{seq1}\n", encoding="utf-8")
            fa2.write_text(f">Chr1\n{seq2}\n", encoding="utf-8")
            payload = {
                "job_id": "job1",
                "job_dir": str(job_dir),
                "out_dir": str(out_dir),
                "config": {
                    "mode": "compare",
                    "compare_input_mode": "two_genomes",
                    "ref_genome_path": str(fa1),
                    "query_genome_path": str(fa2),
                    "sample1_name": "RefA",
                    "sample2_name": "QryB",
                    "genome_engine": "python_native",
                },
            }
            payload_path = job_dir / "payload.json"
            payload_path.write_text(json.dumps(payload), encoding="utf-8")

            with patch.object(sys, "argv", ["worker", str(payload_path)]), \
                 patch("app.phenotype_linker.PhenotypeKnowledgeBase", return_value=object()), \
                 patch("app.phenotype_linker.build_genotype_phenotype_analysis", return_value={"kpi": {}}):
                rc1 = worker.main()
                self.assertEqual(rc1, 0)
                self.assertTrue((out_dir / "compare" / "genome_diff.vcf.gz").is_file())
                # Second run (resume) should reuse existing alignment and succeed cleanly
                with patch("app.genome_compare.run_genome_pair_alignment", side_effect=AssertionError("should reuse")):
                    rc2 = worker.main()
                self.assertEqual(rc2, 0)

        # 3. app.js & i18n.js & genome_hub contracts
        app_js = (ROOT / "app" / "static" / "app.js").read_text(encoding="utf-8")
        self.assertIn("/api/reference/guess-annotation", app_js)
        self.assertNotIn("/api/genomes/guess-annotation", app_js)
        self.assertIn('state.express.genomeAGff = null;', app_js)
        self.assertIn('cfg.compare_input_mode === "two_genomes"', app_js)

        i18n_js = (ROOT / "app" / "static" / "i18n.js").read_text(encoding="utf-8")
        self.assertIn("Closely Related (<5% · asm5, recommended)", i18n_js)
        self.assertIn("Environment Details", i18n_js)

        peanut = next(g for g in GENOME_CATALOG if g["id"] == "peanut_tifrunner")
        self.assertTrue(peanut.get("fasta_fallbacks"))
        self.assertTrue(peanut.get("gff_fallbacks"))

        # 4. RiceRC 93-11 replacement & high-quality genome catalog upgrades
        ids = {g["id"] for g in GENOME_CATALOG}
        self.assertNotIn("9311_ensembl", ids)
        self.assertIn("9311_ricerc", ids)
        g9311 = next(g for g in GENOME_CATALOG if g["id"] == "9311_ricerc")
        self.assertEqual(
            g9311["fasta_url"],
            "https://ricerc.sicau.edu.cn/RiceRC/download/downloadFile?name=9311.genome.tar.gz",
        )
        self.assertEqual(
            g9311["gff_url"],
            "https://ricerc.sicau.edu.cn/RiceRC/download/downloadFile?name=9311.IGDBv1.Allset.gff.tar.gz",
        )
        self.assertEqual(g9311["fasta_archive"], "tar.gz:.genome")
        self.assertEqual(g9311["gff_archive"], "tar.gz:.gff")

        r498 = next(g for g in GENOME_CATALOG if g["id"] == "r498")
        self.assertTrue(any("ricerc.sicau.edu.cn" in fb["url"] for fb in (r498.get("fasta_fallbacks") or [])))
        self.assertTrue(any("ricerc.sicau.edu.cn" in fb["url"] for fb in (r498.get("gff_fallbacks") or [])))

        soy = next(g for g in GENOME_CATALOG if g["id"] == "soybean_w82")
        self.assertIn("Wm82.gnm6.S97D", soy["fasta_url"])
        tom = next(g for g in GENOME_CATALOG if g["id"] == "tomato_sl3")
        self.assertIn("build_4.00", tom["fasta_url"])
        self.assertIn("ITAG4.0", tom["gff_url"])

    def test_compare_variants_sqlite_index_and_win_dialog_and_ui_perf(self):
        import json
        from app.compare_analyzer import _write_variants_sqlite, _query_variants_sqlite
        from app.win_dialog import _build_win32_filter

        # 1. SQLite variant index filtering, sorting, and pagination
        with tempfile.TemporaryDirectory() as td:
            db_path = os.path.join(td, "differential_variants.sqlite3")
            rows = [
                {
                    "chrom": "Chr10", "pos": 200, "ref": "A", "alt": "G", "var_type": "SNP",
                    "impact": "MODERATE", "mat_zyg": "hom", "mat_dp": 30, "diff_type": "hom_novel",
                    "gene_id": "G10", "gene_name": "OsG10", "effect": "missense_variant",
                    "effect_zh": "错义突变", "hgvs_c": "c.10A>G", "hgvs_p": "p.Met1Val", "gene_desc": "grain",
                },
                {
                    "chrom": "Chr2", "pos": 100, "ref": "C", "alt": "T", "var_type": "SNP",
                    "impact": "HIGH", "mat_zyg": "het", "mat_dp": 45, "diff_type": "het_novel",
                    "gene_id": "G2", "gene_name": "sd1", "effect": "stop_gained",
                    "effect_zh": "终止密码子获得", "hgvs_c": "c.5C>T", "hgvs_p": "p.Gln2*", "gene_desc": "dwarf",
                },
            ]
            _write_variants_sqlite(db_path, rows, "sig1")
            res_all = _query_variants_sqlite(db_path, "ALL", "ALL", "ALL", "ALL", "", "", "impact", "asc", 1, 80)
            self.assertEqual(res_all["total"], 2)
            self.assertEqual(res_all["items"][0]["gene_name"], "sd1")
            res_kw = _query_variants_sqlite(db_path, "ALL", "ALL", "ALL", "ALL", "", "p.Met1Val", "pos", "asc", 1, 80)
            self.assertEqual(res_kw["total"], 1)
            self.assertEqual(res_kw["items"][0]["chrom"], "Chr10")

        # 2. Win32 filter string helper
        flt = _build_win32_filter("VCF (*.vcf)|*.vcf|All (*.*)|*.*")
        self.assertTrue(flt.endswith("\0\0"))
        self.assertEqual(flt.split("\0")[:4], ["VCF (*.vcf)", "*.vcf", "All (*.*)", "*.*"])

        # 3. Frontend responsiveness & bug-fix contracts
        app_js = (ROOT / "app" / "static" / "app.js").read_text(encoding="utf-8")
        self.assertIn("if (!subName) return;", app_js)
        self.assertIn("clearTimeout(state.cmpvSearchTimer);", app_js)
        self.assertIn("window.scrollTo(0, 0);", app_js)
        self.assertIn("results-loading-banner", app_js)
        self.assertIn("async function pickNativeMultiFiles(", app_js)

    def test_cross_cultivar_rice_ortholog_lookup_and_loader(self):
        import json
        from app.phenotype_linker import PhenotypeKnowledgeBase, _load_run_ortholog_map

        kb = PhenotypeKnowledgeBase(str(ROOT), str(ROOT / "runs"))
        with kb.batch_session():
            hit = kb.lookup(
                "OsR498G0100443900.01",
                "OsR498G0100443900.01",
                "receptor kinase (LOC_Os01g12290)",
                preferred_species="rice",
            )
            self.assertIsNotNone(hit)
            self.assertEqual(hit["msu_id"], "LOC_Os01g12290")

        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            ref_dir = td_path / "ref"
            job_dir = td_path / "job"
            out_dir = job_dir / "out"
            ref_dir.mkdir()
            out_dir.mkdir(parents=True)
            gff_p = ref_dir / "R498.gff3"
            gff_p.write_text(
                "Chr1\tIGDBv3\tgene\t100\t500\t.\t+\t.\tID=OsR498G01000100.01;Name=OsR498G01000100.01;Note=sd1%20%28LOC_Os01g66100%29\n",
                encoding="utf-8",
            )
            anno_p = ref_dir / "R498_coreset_MSU.anno"
            anno_p.write_text(
                "OsR498G02000200.01\tLOC_Os02g12345\tputative kinase\n",
                encoding="utf-8",
            )
            (job_dir / "payload.json").write_text(
                json.dumps({"config": {"gff_path": str(gff_p), "ref_genome_path": str(ref_dir / "R498.fa")}}),
                encoding="utf-8",
            )
            omap = _load_run_ortholog_map(str(out_dir))
            self.assertEqual(omap["OSR498G01000100.01"][0], "LOC_OS01G66100")
            self.assertEqual(omap["OSR498G02000200.01"][0], "LOC_OS02G12345")

        guide_js = (ROOT / "app" / "static" / "guide.js").read_text(encoding="utf-8")
        self.assertIn("function resolveSelector(", guide_js)
        self.assertIn("#express-fq-genomes-wrap", guide_js)
        self.assertIn("#express-genome-pair-box", guide_js)
        self.assertIn("#express-genome-params-bar", guide_js)
        self.assertIn("genomeCompare", guide_js)

    def test_posix_local_minimap2_passes_qry_summary_without_nameerror(self):
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            ref_fa = td_path / "Ref.fa"
            qry_fa = td_path / "Qry.fa"
            out_dir = td_path / "out"
            seq = "ACGT" * 200
            ref_fa.write_text(f">Chr1\n{seq}\n", encoding="utf-8")
            qry_fa.write_text(f">Chr1\n{seq[:100]}T{seq[101:]}\n", encoding="utf-8")

            called = {}

            def fake_local_mm2(
                *,
                ref_fasta,
                query_fasta,
                paf_out_path,
                ref_summary,
                query_summary,
                preset,
                min_mapq,
                min_block_len,
                max_indel_len,
                conda_env,
                minimap2_bin,
            ):
                called["ref_summary"] = ref_summary
                called["query_summary"] = query_summary
                called["minimap2_bin"] = minimap2_bin
                Path(paf_out_path).write_text("", encoding="utf-8")
                return (
                    [{"chrom": "Chr1", "pos": 101, "ref": "A", "alt": "T", "is_indel": False}],
                    [],
                    {
                        "engine": "minimap2_local",
                        "n_blocks": 1,
                        "n_snps": 1,
                        "n_indels": 0,
                        "n_svs": 0,
                        "aligned_bp": 800,
                        "ref_total_bp": 800,
                        "aligned_pct": 100.0,
                        "coverage_pct": 100.0,
                        "identity_pct": 99.88,
                        "chrom_pairs": [],
                    },
                )

            cfg = {
                "mode": "compare",
                "compare_input_mode": "two_genomes",
                "ref_genome_path": str(ref_fa),
                "query_genome_path": str(qry_fa),
                "sample1_name": "Ref",
                "sample2_name": "Qry",
                "genome_align_preset": "asm5",
                "genome_engine": "minimap2_wsl",
            }
            with patch("app.genome_compare.sys.platform", "darwin"), \
                 patch("app.genome_compare._find_local_minimap2", return_value="/opt/homebrew/bin/minimap2"), \
                 patch("app.genome_compare._align_genomes_local_minimap2", side_effect=fake_local_mm2):
                res = run_genome_pair_alignment(cfg=cfg, out_dir=str(out_dir))

            self.assertIn("query_summary", called)
            self.assertEqual(called["query_summary"]["total_bp"], 800)
            self.assertEqual(called["minimap2_bin"], "/opt/homebrew/bin/minimap2")
            self.assertEqual(res["stats"]["n_snps"], 1)

    def test_bsa_multi_method_plot_renders_clean_300dpi_png(self):
        import numpy as np
        import pandas as pd
        from app.bsa_algorithms import _render_multi_method_plot

        with tempfile.TemporaryDirectory() as td:
            out_png = Path(td) / "multi_method_bsa.png"
            pos = np.arange(500_000, 5_500_000, 250_000)
            win_df = pd.DataFrame({
                "CHROM": ["Chr1"] * len(pos) + ["Chr2"] * len(pos),
                "POSI": np.concatenate([pos, pos]),
                "mean_SNPindex": np.concatenate([np.full(len(pos), 0.5), np.linspace(0.5, 0.96, len(pos))]),
                "mean_p95": np.full(len(pos) * 2, 0.72),
                "mean_p99": np.full(len(pos) * 2, 0.82),
                "G_prime": np.concatenate([np.full(len(pos), 2.0), np.linspace(2.0, 22.0, len(pos))]),
                "ED4": np.concatenate([np.full(len(pos), 0.05), np.linspace(0.05, 1.8, len(pos))]),
            })
            _render_multi_method_plot(
                win_df=win_df,
                out_path=str(out_png),
                mutmap_plus=False,
                g_thresh_05=8.5,
                g_thresh_01=12.5,
                g_thresh_is_bonferroni=False,
                ed4_thresh=0.45,
                consensus_regions=[{"CHROM": "Chr2", "START": 3_000_000, "END": 5_000_000, "N_METHODS": 3}],
                dpi=300,
            )
            self.assertTrue(out_png.is_file())
            self.assertGreater(out_png.stat().st_size, 20_000)


if __name__ == "__main__":
    unittest.main()
