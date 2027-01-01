from __future__ import annotations

import re
import tempfile
import unittest
from pathlib import Path

from app.express_helper import analyze_express_attachments


ROOT = Path(__file__).resolve().parents[1]
APP_JS = ROOT / "app" / "static" / "app.js"
INDEX_HTML = ROOT / "app" / "static" / "index.html"


def _extract_js_block(source: str, signature: str, max_chars: int = 2500) -> str:
    idx = source.find(signature)
    if idx == -1:
        raise AssertionError(f"找不到前端函数: {signature}")
    return source[idx : idx + max_chars]


class _FakeReadyNipHub:
    """模拟本机已就绪 nip_msu7 的 GenomeHub。"""

    def __init__(self, ref_path: Path, gff_path: Path) -> None:
        self._ref = str(ref_path)
        self._gff = str(gff_path)

    def list_genomes(self) -> list[dict]:
        return [
            {
                "id": "nip_msu7",
                "name": "水稻日本晴 (MSU7 / IRGSP-1.0)",
                "short_name": "水稻 NIP (MSU7)",
                "species": "Oryza sativa",
                "is_ready": True,
                "status": "ready",
                "fasta_path": self._ref,
                "gff_path": self._gff,
            }
        ]


class TestNoDefaultGenomeSelection(unittest.TestCase):
    """确保打开页面及 FASTQ 模式下不会自动默认选中日本晴 (nip_msu7)。"""

    def test_frontend_static_pills_do_not_auto_select_first_genome(self) -> None:
        js = APP_JS.read_text(encoding="utf-8")

        block_static = _extract_js_block(js, "function renderExpressStaticGenomePills()", max_chars=1400)
        self.assertNotIn("readyList[0]", block_static)
        self.assertNotRegex(block_static, r"state\.express\.selectedGenomeId\s*=\s*(?!=)")

        block_ref_wt = _extract_js_block(js, "function renderExpressRefAsWtPills(")
        self.assertNotIn("ready[0]", block_ref_wt)

        block_resolve = _extract_js_block(js, "function resolveExpressFastqGenome()")
        self.assertNotIn("rgs[0]", block_resolve)

        block_checklist = _extract_js_block(js, "function renderExpressChecklist()", max_chars=5500)
        self.assertNotIn("readyGenomes[0]", block_checklist)

    def test_index_html_cache_buster_updated(self) -> None:
        html = INDEX_HTML.read_text(encoding="utf-8")
        self.assertRegex(html, r"/static/app\.js\?v=\d+\.\d+\.\d+(?:\.\d+)?")

    def test_backend_fastq_does_not_auto_select_ready_nipponbare(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            ref = tmp_dir / "NIP_MSU7.fa"
            gff = tmp_dir / "NIP_MSU7.gff3"
            ref.write_text(">Chr1\nACGTACGT\n", encoding="utf-8")
            gff.write_text("##gff-version 3\n", encoding="utf-8")

            wt_r1 = tmp_dir / "WT_1.fq"
            wt_r2 = tmp_dir / "WT_2.fq"
            mut_r1 = tmp_dir / "Mut_1.fq"
            mut_r2 = tmp_dir / "Mut_2.fq"
            fq_content = "@r1\nACGTACGTACGT\n+\nIIIIIIIIIIII\n"
            for p in (wt_r1, wt_r2, mut_r1, mut_r2):
                p.write_text(fq_content, encoding="utf-8")

            hub = _FakeReadyNipHub(ref, gff)
            res = analyze_express_attachments(
                [],
                wt_paths=[str(wt_r1), str(wt_r2)],
                mut_paths=[str(mut_r1), str(mut_r2)],
                genome_hub=hub,
                demo_dir=str(ROOT / "vendor" / "MutMap-master" / "example"),
            )
            self.assertEqual(res["input_kind"], "fastq")
            self.assertIsNone(res["auto_genome"])
            self.assertIsNone(res["recommendation"]["ref_path"])
            self.assertFalse(res["ready"])


if __name__ == "__main__":
    unittest.main()
