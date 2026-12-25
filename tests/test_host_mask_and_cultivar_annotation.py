from __future__ import annotations

import os
import random
import tempfile
import unittest
from pathlib import Path

import app.phenotype_linker as pl_mod
import app.protein_annotator as pa_mod
import app.transgene_analyzer as tg_mod


class HostMaskAndCultivarAnnotationTests(unittest.TestCase):
    def test_filter_host_endogenous_builtin_seqs_and_combined_ref(self) -> None:
        rng = random.Random(123)
        endo_seq = "".join(rng.choice("ACGT") for _ in range(400))
        exo_seq = "".join(rng.choice("ACGT") for _ in range(400))
        partial_seq = endo_seq[:60] + "".join(rng.choice("ACGT") for _ in range(340))

        with tempfile.TemporaryDirectory() as tmp:
            ref_fa = os.path.join(tmp, "host.fa")
            work_dir = os.path.join(tmp, "work")
            host_chr = ("T" * 150) + endo_seq + ("G" * 150)
            Path(ref_fa).write_text(f">Chr1\n{host_chr}\n", encoding="utf-8")

            builtin = {
                "EndoProm": endo_seq,
                "ExoCas9": exo_seq,
                "PartialHomolog": partial_seq,
            }
            filtered, excluded, masks = tg_mod.filter_host_endogenous_builtin_seqs(
                ref_fa,
                builtin,
                exclude_ratio=0.50,
            )
            self.assertIn("EndoProm", excluded)
            self.assertNotIn("EndoProm", filtered)
            self.assertIn("ExoCas9", filtered)
            self.assertIn("PartialHomolog", filtered)
            # pad_bp=100 应向左右各外扩，PartialHomolog 前 60+100 bp 应被屏蔽
            self.assertGreaterEqual(int(masks["PartialHomolog"].sum()), 150)

            combined = tg_mod._prepare_combined_ref_fasta(
                ref_fa,
                None,
                work_dir,
                use_builtin_tdna_panel=False,
                custom_elements=[{"name": "ExoUnit", "sequence": exo_seq}],
            )
            _, seqs = tg_mod._read_fasta_dict(combined)
            self.assertIn("ExoUnit", seqs)

    def test_masked_host_homolog_does_not_create_false_insertion_loci(self) -> None:
        endo_seq = "A" * 300
        host_chroms = {"Chr1"}
        masks = {"EndoProm": tg_mod.np.ones(300, dtype=bool)}
        recs = [
            {
                "qname": f"r{i}",
                "flag": 99,
                "rname": "EndoProm",
                "pos": 10 + i,
                "end": 109 + i,
                "mapq": 60,
                "cigar": "60M40S",
                "ops": [(60, "M"), (40, "S")],
                "rnext": "Chr1",
                "pnext": 5000 + i,
                "tlen": 0,
                "seq": "A" * 100,
                "sa": f"Chr1,5000,+,40M60S,60,0;",
            }
            for i in range(6)
        ]
        res = tg_mod.analyze_tdna_status(
            records=recs,
            vec_seqs={},
            host_chroms=host_chroms,
            builtin_seqs={"EndoProm": endo_seq},
            host_self_masks=masks,
        )
        self.assertEqual(res["verdict"], "PASS")
        self.assertEqual(len(res["detected_elements"]), 0)
        self.assertEqual(len(res["insertion_loci"]), 0)

    def test_rice_cultivar_species_inference_and_zh11_ortholog_bridge(self) -> None:
        for gid in (
            "OsZH11G0820796600.01",
            "Os9311G0100000100.01",
            "OsR498G1018107300.01",
            "OsZS97_01G0000100",
        ):
            self.assertEqual(pa_mod._infer_species_from_id(gid), "rice")
            self.assertEqual(pl_mod._infer_species_from_id(gid), "rice")

        zh_fa = r"D:\genome\ZH11\ZH11.fa"
        zh_gff = r"D:\genome\ZH11\ZH11.gff3"
        nip_fa = r"D:\genome\NIP_MSU7\NIP_MSU7.fa"
        nip_gff = r"D:\genome\NIP_MSU7\NIP_MSU7.gff3"
        if not (os.path.isfile(zh_fa) and os.path.isfile(zh_gff) and os.path.isfile(nip_fa) and os.path.isfile(nip_gff)):
            self.skipTest("Local ZH11 / NIP_MSU7 genomes not available")

        top4 = {
            "OsZH11G0820796600.01",
            "OsZH11G0880001958.01",
            "OsZH11G0612908300.01",
            "OsZH11G0101444100.01",
        }
        orths = pa_mod.resolve_rice_cultivar_orthologs(zh_fa, zh_gff, top4)
        self.assertGreaterEqual(len(orths), 3)
        annotated_with_desc = 0
        for gid in top4:
            nk = pa_mod.normalize_gene_key(gid)
            oinfo = orths.get(nk)
            if oinfo:
                self.assertTrue(oinfo["msu_id"].startswith("LOC_OS"))
                info = pa_mod.annotate_gene_protein(gid, impact="HIGH", ortholog_info=oinfo)
                self.assertTrue(info["ortholog_id"].startswith("LOC_OS"))
                if info["desc"] or info["domains"]:
                    annotated_with_desc += 1
        self.assertGreaterEqual(annotated_with_desc, 2)

    def test_frontend_compare_mode_enables_protein_annotations_and_field_mapping(self) -> None:
        app_js = Path(
            str(Path(__file__).resolve().parents[1] / "app" / "static" / "app.js")
        ).read_text(encoding="utf-8")
        self.assertNotIn('if (!job?.id || !geneRows.length || job.mode === "compare") return;', app_js)
        self.assertIn("g.description || g.gene_desc", app_js)
        self.assertIn("g.top_hgvs_p || g.top_hgvs", app_js)
        self.assertIn("p.ortholog_id", app_js)


if __name__ == "__main__":
    unittest.main()
