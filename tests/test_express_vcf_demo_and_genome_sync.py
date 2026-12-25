from __future__ import annotations

import gzip
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app import express_helper as eh
from app import main as main_mod
from app.models import ExpressAnalyzeRequest

ROOT = Path(__file__).resolve().parents[1]


def _write_minimal_vcf_gz(path: Path, chrom: str = "Chr1") -> None:
    content = (
        "##fileformat=VCFv4.2\n"
        f"##contig=<ID={chrom},length=1000000>\n"
        '##FORMAT=<ID=GT,Number=1,Type=String,Description="Genotype">\n'
        '##FORMAT=<ID=AD,Number=R,Type=Integer,Description="Allelic depths">\n'
        '##FORMAT=<ID=DP,Number=1,Type=Integer,Description="Depth">\n'
        "#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\tFORMAT\tWT\tMUT\n"
        f"{chrom}\t1000\t.\tG\tA\t99\tPASS\t.\tGT:AD:DP\t0/0:25,0:25\t1/1:0,28:28\n"
    )
    with gzip.open(path, "wt", encoding="utf-8") as fh:
        fh.write(content)


class ExpressVcfDemoAndGenomeSyncTests(unittest.TestCase):
    def test_rice_cloned_pheno_demo_exempt_via_api_and_helper(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            mutmap_dir = td / "mutmap_example"
            sample_dir = td / "sample_data"
            mutmap_dir.mkdir()
            sample_dir.mkdir()
            demo_vcf = sample_dir / "demo_rice_cloned_pheno.vcf.gz"
            normal_vcf = sample_dir / "user_rice.vcf.gz"
            _write_minimal_vcf_gz(demo_vcf, chrom="Chr1")
            _write_minimal_vcf_gz(normal_vcf, chrom="Chr1")

            # 多套水稻基因组并存时，auto_match_local_genome 不会替用户猜测（返回 None）
            with patch.object(eh, "auto_match_local_genome", return_value=None):
                res_demo = eh.analyze_express_attachments(
                    paths=[str(demo_vcf)],
                    intent="compare",
                    demo_dir=str(mutmap_dir),
                    sample_dir=str(sample_dir),
                )
                self.assertTrue(res_demo["ready"], f"水稻克隆表型示例应免填外挂基因组直接就绪，warnings={res_demo.get('warnings')}")
                self.assertFalse(any("参考基因组 FASTA" in w for w in res_demo.get("warnings") or []))
                self.assertFalse(any("GFF3/GTF" in w for w in res_demo.get("warnings") or []))

                # 普通用户 VCF 依然必须严格校验 FASTA + GFF3
                res_normal = eh.analyze_express_attachments(
                    paths=[str(normal_vcf)],
                    intent="compare",
                    demo_dir=str(mutmap_dir),
                    sample_dir=str(sample_dir),
                )
                self.assertFalse(res_normal["ready"])
                self.assertTrue(any("参考基因组 FASTA" in w for w in res_normal.get("warnings") or []))
                self.assertTrue(any("GFF3/GTF" in w for w in res_normal.get("warnings") or []))

        # 真实路由入口 /api/express/analyze 透传 SAMPLE_DIR 验证
        real_demo_vcf = Path(main_mod.SAMPLE_DIR) / "demo_rice_cloned_pheno.vcf.gz"
        if real_demo_vcf.is_file():
            with patch.object(eh, "auto_match_local_genome", return_value=None):
                api_res = main_mod.api_express_analyze(
                    ExpressAnalyzeRequest(paths=[str(real_demo_vcf)], intent="compare")
                )
            self.assertTrue(api_res["ready"], f"/api/express/analyze 对内置水稻表型示例应返回 ready=True: {api_res.get('warnings')}")

    def test_vcf_branch_resolves_selected_genome_id_when_multiple_genomes_exist(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            vcf = td / "rice_mut.vcf.gz"
            _write_minimal_vcf_gz(vcf, chrom="Chr1")
            nip_fa = td / "NIP.fa"
            nip_gff = td / "NIP.gff3"
            zh11_fa = td / "ZH11.fa"
            zh11_gff = td / "ZH11.gff3"
            for p, txt in (
                (nip_fa, ">Chr1\nACGTACGT\n"),
                (nip_gff, "##gff-version 3\n"),
                (zh11_fa, ">Chr1\nACGTACGT\n"),
                (zh11_gff, "##gff-version 3\n"),
            ):
                p.write_text(txt, encoding="utf-8")

            ready_genomes = [
                {"id": "rice_msu7", "name": "水稻 NIP (MSU7)", "species": "Oryza sativa", "ref_path": str(nip_fa), "gff_path": str(nip_gff)},
                {"id": "rice_zh11", "name": "水稻 ZH11", "species": "Oryza sativa", "ref_path": str(zh11_fa), "gff_path": str(zh11_gff)},
            ]
            with patch.object(eh, "_list_ready_local_genomes", return_value=ready_genomes), patch.object(
                eh, "auto_match_local_genome", return_value=None
            ):
                # 1. 未选定基因组时应阻止启动并提示缺 FASTA / GFF3
                res_none = eh.analyze_express_attachments(paths=[str(vcf)], intent="compare")
                self.assertFalse(res_none["ready"])

                # 2. 手动选中 水稻 NIP (MSU7) 后，VCF 分支应立即解析 FASTA+GFF3 并返回 ready=True、无警告
                res_picked = eh.analyze_express_attachments(
                    paths=[str(vcf)],
                    intent="compare",
                    selected_genome_id="rice_msu7",
                )
                self.assertTrue(res_picked["ready"], f"手动选定 selected_genome_id 后应就绪，warnings={res_picked.get('warnings')}")
                self.assertEqual(res_picked["warnings"], [])
                self.assertEqual(res_picked["auto_genome"]["id"], "rice_msu7")
                self.assertEqual(res_picked["recommendation"]["ref_path"], str(nip_fa))
                self.assertEqual(res_picked["recommendation"]["gff_path"], str(nip_gff))

    def test_frontend_quick_genome_pills_and_demo_menu_fixes(self) -> None:
        app_js = (ROOT / "app" / "static" / "app.js").read_text(encoding="utf-8")
        hub_js = (ROOT / "app" / "static" / "modules" / "genome_hub_ui.js").read_text(encoding="utf-8")

        # 1. 两处 [data-fqg-id] 点击监听均触发后端重算 analyzeExpressAttachmentsUI()
        fqg_blocks = re.findall(r'querySelectorAll\("\[data-fqg-id\]"\)\.forEach\(\(btn\)\s*=>\s*\{[\s\S]*?\}\);', app_js)
        self.assertGreaterEqual(len(fqg_blocks), 2)
        for blk in fqg_blocks:
            self.assertIn("await analyzeExpressAttachmentsUI()", blk)

        # 2. 基因组库弹窗从顶栏 (target === "auto") 选用基因组时也会触发重算
        self.assertIn('target === "auto"', hub_js)

        # 3. runExpressDemo 与 runTransgeneDemo 均自动收起下拉菜单并重置 genomeCompare = false
        demo_m = re.search(r"async function runExpressDemo\(kind\)\s*\{[\s\S]*?return true;\s*\};", app_js)
        self.assertIsNotNone(demo_m)
        demo_head = demo_m.group(0)
        self.assertIn('$("express-demo-dropdown")', demo_head)
        self.assertIn("demoDropdown.open = false", demo_head)
        self.assertIn("e.genomeCompare = false", demo_head)

        tg_m = re.search(r"async function runTransgeneDemo\(\)\s*\{[\s\S]*?state\.transgene\.submitting = true;", app_js)
        self.assertIsNotNone(tg_m)
        tg_head = tg_m.group(0)
        self.assertIn("demoDropdown.open = false", tg_head)
        self.assertIn("state.express.genomeCompare = false", tg_head)


if __name__ == "__main__":
    unittest.main()
