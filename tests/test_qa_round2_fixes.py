"""第二轮全方位 QA 质检 11 项缺陷修复专项回归测试（P0 + P1 + P2）。"""

from __future__ import annotations

import io
import os
import re
import tempfile
import unittest
import zipfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent


class TestQARound2Fixes(unittest.TestCase):
    def test_p1_transgene_fastq_pairing_standard_formats(self) -> None:
        """#2: 转基因批量 FASTQ 自动配对支持 Illumina _R1_001、_1.clean、_val_1 与中文空格路径。"""
        from app.transgene_analyzer import pair_transgene_fastq_files

        cases = [
            ["Line1_R1_001.fastq.gz", "Line1_R2_001.fastq.gz"],
            ["Line1_1.clean.fq.gz", "Line1_2.clean.fq.gz"],
            ["sample_1_val_1.fq.gz", "sample_2_val_2.fq.gz"],
            ["Line1.R1.fq.gz", "Line1.R2.fq.gz"],
            [r"D:\测试 数据\样本 1_R1.fq.gz", r"D:\测试 数据\样本 1_R2.fq.gz"],
        ]
        for paths in cases:
            res = pair_transgene_fastq_files(paths)
            self.assertEqual(len(res["samples"]), 1, f"Failed to pair {paths}: {res}")
            self.assertEqual(res["unpaired_fastq"], [], f"Unexpected unpaired for {paths}: {res}")
            self.assertTrue(res["samples"][0]["fastq_r1"].endswith(os.path.basename(paths[0])))
            self.assertTrue(res["samples"][0]["fastq_r2"].endswith(os.path.basename(paths[1])))

        # BAM 文件也应保留正常解析
        bam_res = pair_transgene_fastq_files(["/data/T1_05.sorted.bam"])
        self.assertEqual(len(bam_res["samples"]), 1)
        self.assertEqual(bam_res["samples"][0]["name"], "T1_05")

    def test_p1_runner_drive_watchdog_calls_kill_wsl_tree(self) -> None:
        """#3: 外置硬盘拔出看门狗必须调用 _kill_wsl_tree(job_id)，而非无效的 stop_input(up_work)。"""
        src = (PROJECT_ROOT / "app" / "runner.py").read_text(encoding="utf-8")
        self.assertNotIn("stop_input(up_work)", src)
        m = re.search(r"def _drive_watchdog\(.*?(?=\n        wd_thread\s*=)", src, re.S)
        self.assertIsNotNone(m)
        self.assertIn("self._kill_wsl_tree(job_id)", m.group(0))

    def test_p1_rerun_restores_targets_and_two_genomes_pill(self) -> None:
        """#4 & #8: 重跑还原 editing_targets 与转基因高级参数，双基因组高亮 two_genomes，pad=0 不被覆盖。"""
        js = (PROJECT_ROOT / "app" / "static" / "app.js").read_text(encoding="utf-8")
        self.assertIn('b.dataset.expressIntent === "two_genomes"', js)
        self.assertIn("state.express.editingTargets = Array.isArray(cfg.editing_targets)", js)
        self.assertIn("tg.hostMaskPadBp = cfg.host_mask_pad_bp ?? 100;", js)
        self.assertIn("Number.isFinite(rawStgPad) ? Math.max(0, Math.min(500, rawStgPad)) : 100", js)
        self.assertIn("Number.isFinite(rawPad) ? Math.max(0, Math.min(500, rawPad)) : 100", js)
        # 专业调参转基因按钮与后端必填 GFF3 要求保持一致
        self.assertIn("if (!refPath || !gffPathStg)", js)
        self.assertNotIn("pickNativeFiles(", js)
        self.assertIn('include_indel: mode === "compare"', js)

    def test_p1_runs_dir_rebind_phenotype_and_protein_cache(self) -> None:
        """#5 & #10: 动态切换 runs_dir 时同步更新 phenotype_kb / protein_annotator 缓存路径并清理 result_cache。"""
        from app.phenotype_linker import PhenotypeKnowledgeBase
        from app.protein_annotator import _resolve_sqlite_cache_path, rebind_protein_cache_dir

        with tempfile.TemporaryDirectory() as td1, tempfile.TemporaryDirectory() as td2:
            kb = PhenotypeKnowledgeBase(str(PROJECT_ROOT), td1)
            self.assertEqual(kb.runs_dir, td1)
            kb.rebind_runs_dir(td2)
            self.assertEqual(kb.runs_dir, td2)
            self.assertEqual(kb.user_kb_dir, os.path.join(td2, "pheno_kb"))
            self.assertEqual(kb.custom_kb_path, os.path.join(td2, "pheno_kb", "custom_cloned_genes.json"))
            self.assertEqual(kb.sqlite_cache_path, os.path.join(td2, "pheno_kb", "kb_index.sqlite3"))

            p_cache = _resolve_sqlite_cache_path(td2)
            self.assertEqual(os.path.normcase(p_cache), os.path.normcase(os.path.join(td2, "pheno_kb", "protein_domains_v2.sqlite3")))

            # 验证 rebind_protein_cache_dir 生效并恢复默认目录
            old_path = _resolve_sqlite_cache_path()
            try:
                bound = rebind_protein_cache_dir(td2)
                self.assertEqual(os.path.normcase(bound), os.path.normcase(p_cache))
            finally:
                rebind_protein_cache_dir(os.path.dirname(os.path.dirname(old_path)))

        main_src = (PROJECT_ROOT / "app" / "main.py").read_text(encoding="utf-8") + "\n" + (PROJECT_ROOT / "app" / "routers" / "system.py").read_text(encoding="utf-8")
        self.assertIn("clear_under(old_runs_dir)", main_src)
        self.assertIn("rebind_runs_dir(new_dir)", main_src)
        self.assertIn("rebind_protein_cache_dir(new_dir)", main_src)

    def test_p1_pub_export_includes_real_phenotype_editing_and_sv_tables(self) -> None:
        """#6: SCI 投稿打包正确打包 genotype_phenotype_correlations.csv、editing_targets_validation.csv、structural_variants.tsv 与 chrom_compare_summary.csv。"""
        from app.pub_export import build_sci_submission_bundle

        with tempfile.TemporaryDirectory() as td:
            out_dir = Path(td) / "out"
            (out_dir / "phenotype").mkdir(parents=True)
            (out_dir / "compare").mkdir(parents=True)
            (out_dir / "summary.json").write_text('{"mode":"compare"}', encoding="utf-8")
            (out_dir / "phenotype" / "genotype_phenotype_correlations.csv").write_text(
                "Gene,Symbol,Trait\nLOC_Os01g66100,SD1,plant_arch\n", encoding="utf-8"
            )
            (out_dir / "phenotype" / "cloned_gene_phenotype_summary.csv").write_text(
                "Symbol,Score\nSD1,98\n", encoding="utf-8"
            )
            (out_dir / "compare" / "chrom_compare_summary.csv").write_text(
                "chrom,n_total\nChr1,10\n", encoding="utf-8"
            )
            (out_dir / "compare" / "editing_targets_validation.csv").write_text(
                "Target,Status\nSE5_sg1,EDITED_HOM\n", encoding="utf-8"
            )
            (out_dir / "compare" / "structural_variants.tsv").write_text(
                "chrom\tstart\tend\tsv_type\nChr1\t1000\t2000\tDEL\n", encoding="utf-8"
            )

            zbytes = build_sci_submission_bundle(
                out_dir=str(out_dir),
                job={"id": "test_pub", "mode": "compare", "config": {"compare_input_mode": "two_genomes"}},
                formats=("png",),
                dpi=150,
            )
            with zipfile.ZipFile(io.BytesIO(zbytes), "r") as zf:
                names = set(zf.namelist())
                self.assertIn("tables/Table_S6_Phenotype_Correlations.csv", names)
                self.assertIn("tables/Table_S6b_Cloned_Gene_Phenotype_Summary.csv", names)
                self.assertIn("tables/Table_S7_Compare_Summary.csv", names)
                self.assertIn("tables/Table_S8_Editing_Targets_Validation.csv", names)
                self.assertIn("tables/Table_S9_Structural_Variants.csv", names)
                self.assertIn("SD1", zf.read("tables/Table_S6_Phenotype_Correlations.csv").decode("utf-8"))

    def test_p1_p2_biallelic_filter_and_i18n_coverage(self) -> None:
        """#7 & #9: 差异位点下拉包含 biallelic_het，且对比子页/双基因组/专业调参转基因英译齐全。"""
        html = (PROJECT_ROOT / "app" / "static" / "index.html").read_text(encoding="utf-8")
        self.assertIn('<option value="biallelic_het">双等位复合杂合 (0/0→1/2)</option>', html)

        i18n = (PROJECT_ROOT / "app" / "static" / "i18n.js").read_text(encoding="utf-8")
        for key in (
            "双等位复合杂合 (0/0→1/2)",
            "近缘品种 (<5% · asm5 推荐)",
            "基准品种 A 名称",
            "对比品种 B 名称",
            "按严重程度优先 (HIGH → MOD)",
            "野生型 (GT / DP)",
            "待测材料 (GT / DP / AF)",
            "可选：挂载 .gff3 / .gtf 文件用于插入位点基因注释…",
            "如 pHEE401E.gb 或自定义载体 FASTA…",
        ):
            self.assertIn(key, i18n, f"Missing Round-2 i18n key: {key}")


if __name__ == "__main__":
    unittest.main()
