"""验证 parse_paf_cs_to_variants 按单条目标序列长度 tlen 独立计算最小比对块门槛，避免短 scaffold 拉低大染色体阈值。"""

from __future__ import annotations

import os
import tempfile
import unittest

from app.genome_compare import parse_paf_cs_to_variants


class TestPafContigMinBlockLen(unittest.TestCase):
    def _make_paf_line(
        self,
        qname: str,
        qlen: int,
        qstart: int,
        qend: int,
        tname: str,
        tlen: int,
        tstart: int,
        tend: int,
        nmatch: int,
        alen: int,
        mapq: int,
        cs_tag: str,
    ) -> str:
        return "\t".join(
            [
                qname,
                str(qlen),
                str(qstart),
                str(qend),
                "+",
                tname,
                str(tlen),
                str(tstart),
                str(tend),
                str(nmatch),
                str(alen),
                str(mapq),
                "tp:A:P",
                f"cs:Z:{cs_tag}",
            ]
        )

    def test_short_unplaced_scaffold_does_not_lower_large_chrom_threshold(self) -> None:
        ref_lengths = {
            "Chr1": 40_000_000,
            "scaffold_unplaced_1": 300,
        }
        paf_lines = [
            # 1) Chr1 上 250 bp 的碎片块（< 1000 bp），在旧全局 min_ref_contig=300 逻辑下会被误放行，现在必须过滤
            self._make_paf_line(
                "Q_frag", 250, 0, 250,
                "Chr1", 40_000_000, 1000, 1250,
                249, 250, 60,
                ":100*ag:149",
            ),
            # 2) Chr1 上 1200 bp 的正常共线性块（>= 1000 bp），必须保留
            self._make_paf_line(
                "Q_chr1", 40_000_000, 5000, 6200,
                "Chr1", 40_000_000, 5000, 6200,
                1199, 1200, 60,
                ":500*ct:699",
            ),
            # 3) 300 bp 短 scaffold 上 200 bp 的有效比对块（>= max(50, 300 // 2)=150），仍应放宽保留
            self._make_paf_line(
                "Q_scaf", 300, 0, 200,
                "scaffold_unplaced_1", 300, 0, 200,
                199, 200, 60,
                ":80*ga:119",
            ),
        ]

        with tempfile.TemporaryDirectory() as tmp:
            paf_path = os.path.join(tmp, "test.paf")
            with open(paf_path, "w", encoding="utf-8") as fh:
                fh.write("\n".join(paf_lines) + "\n")

            variants, _svs, stats = parse_paf_cs_to_variants(
                paf_path=paf_path,
                ref_lengths=ref_lengths,
                min_mapq=20,
                min_block_len=1000,
            )

            sites = {(v["chrom"], v["pos"], v["ref"], v["alt"]) for v in variants}
            # Chr1 的 250 bp 碎片位点 (1000 + 100 + 1 = 1101) 已被严格过滤
            self.assertNotIn(("Chr1", 1101, "A", "G"), sites)
            # Chr1 的 1200 bp 主块位点 (5000 + 500 + 1 = 5501) 正常保留
            self.assertIn(("Chr1", 5501, "C", "T"), sites)
            # 短 scaffold 的 200 bp 块位点 (0 + 80 + 1 = 81) 正常放宽保留
            self.assertIn(("scaffold_unplaced_1", 81, "G", "A"), sites)
            self.assertEqual(stats["n_blocks"], 2)

            # min_block_len=0 时应合法保留 0 阈值，所有 3 个块均通过
            variants_zero, _svs_z, stats_z = parse_paf_cs_to_variants(
                paf_path=paf_path,
                ref_lengths=ref_lengths,
                min_mapq=20,
                min_block_len=0,
            )
            self.assertEqual(stats_z["n_blocks"], 3)
            self.assertEqual(len(variants_zero), 3)


if __name__ == "__main__":
    unittest.main()
