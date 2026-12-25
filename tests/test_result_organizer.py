from __future__ import annotations

import json
import os
import tempfile
import unittest

from app.result_organizer import organize_flat_deliverables, resolve_runs_dir, save_runs_dir_config


class ResultOrganizerTests(unittest.TestCase):
    def test_organize_flat_deliverables_preserves_out_and_creates_flat_dir(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            job_dir = os.path.join(tmp, "Rice_SC247_20261218")
            out_dir = os.path.join(job_dir, "out")
            os.makedirs(os.path.join(out_dir, "plots"), exist_ok=True)
            os.makedirs(os.path.join(out_dir, "tables"), exist_ok=True)
            os.makedirs(os.path.join(out_dir, "candidates"), exist_ok=True)

            rep = os.path.join(out_dir, "report.html")
            man = os.path.join(out_dir, "plots", "snp_index_manhattan.png")
            csv_p = os.path.join(out_dir, "tables", "chrom_snp_index_summary.csv")
            var_p = os.path.join(out_dir, "candidates", "candidate_variants.tsv")
            for p, c in ((rep, "<html>ok</html>"), (man, "PNG"), (csv_p, "CHROM,N\nChr1,10\n"), (var_p, "chrom\tpos\nChr1\t100\n")):
                with open(p, "w", encoding="utf-8") as fh:
                    fh.write(c)

            res = organize_flat_deliverables(job_dir, out_dir, {})
            self.assertGreaterEqual(res["count"], 4)
            flat_dir = os.path.join(job_dir, "00_核心结果直达")
            self.assertTrue(os.path.isdir(flat_dir))
            self.assertTrue(os.path.isfile(os.path.join(flat_dir, "01_GeneCloning_MutMap_Report.html")))
            self.assertTrue(os.path.isfile(os.path.join(flat_dir, "03_全基因组SNP-index峰值图.png")))
            self.assertTrue(os.path.isfile(os.path.join(flat_dir, "09_染色体SNP-index汇总表.csv")))
            self.assertTrue(os.path.isfile(os.path.join(flat_dir, "10_候选位点与基因表.tsv")))
            self.assertTrue(os.path.isfile(os.path.join(job_dir, "_system_manifest.json")))
            # 原始 out/ 目录文件必须原样保留
            self.assertTrue(os.path.isfile(rep))
            self.assertTrue(os.path.isfile(man))

    def test_custom_runs_dir_save_and_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            proj = os.path.join(tmp, "proj")
            custom = os.path.join(tmp, "custom_runs")
            os.makedirs(proj, exist_ok=True)

            info0 = resolve_runs_dir(proj)
            self.assertFalse(info0["is_custom"])

            saved = save_runs_dir_config(proj, custom)
            self.assertTrue(saved["is_custom"])
            self.assertEqual(os.path.abspath(saved["effective_dir"]), os.path.abspath(custom))

            # 模拟配置了一个不存在的盘符路径，验证安全回退
            cfg_path = os.path.join(proj, "runs_storage_config.json")
            with open(cfg_path, "w", encoding="utf-8") as fh:
                json.dump({"runs_dir": r"Z:\NonExistentDrive_999\PhenoBSA_Runs"}, fh)
            fb = resolve_runs_dir(proj)
            self.assertFalse(fb["is_custom"])
            self.assertIn("已自动回退到默认目录", fb["fallback_warning"])

            # 恢复默认
            rst = save_runs_dir_config(proj, "")
            self.assertFalse(rst["is_custom"])
            self.assertFalse(os.path.exists(cfg_path))

    def test_runs_dir_api_endpoints(self) -> None:
        import app.main as main_mod

        data = main_mod.api_get_runs_dir()
        self.assertIn("effective_dir", data)
        self.assertIn("default_dir", data)
        self.assertIn("active_runs_dir", data)

        # 验证热切换 runs_dir 后 _runs_static.directory 同步更新并恢复默认
        orig_dir = main_mod.RUNS_DIR
        with tempfile.TemporaryDirectory() as tmp:
            try:
                res = main_mod.api_set_runs_dir({"runs_dir": tmp})
                self.assertEqual(os.path.abspath(res["active_runs_dir"]), os.path.abspath(tmp))
                self.assertEqual(os.path.abspath(str(main_mod._runs_static.directory)), os.path.abspath(tmp))
            finally:
                main_mod.api_set_runs_dir({"runs_dir": ""})
                if os.path.normcase(main_mod.RUNS_DIR) != os.path.normcase(orig_dir):
                    main_mod.RUNS_DIR = orig_dir

    def test_display_paths_and_report_prefer_flat_dir(self) -> None:
        from app.runner import _attach_display_paths
        from app.summary_report import build_cloning_summary_report_html

        with tempfile.TemporaryDirectory() as tmp:
            job_dir = os.path.join(tmp, "Rice_Demo")
            out_dir = os.path.join(job_dir, "out")
            os.makedirs(out_dir, exist_ok=True)

            # 无平铺目录时回退 out_dir
            snap0 = _attach_display_paths({"id": "j1", "out_dir": out_dir})
            self.assertEqual(snap0["flat_dir"], "")
            self.assertEqual(snap0["display_dir"], out_dir)

            # 创建平铺目录后优先展示 00_核心结果直达
            flat_dir = os.path.join(job_dir, "00_核心结果直达")
            os.makedirs(flat_dir, exist_ok=True)
            with open(os.path.join(flat_dir, "01_一站式克隆分析报告.html"), "w", encoding="utf-8") as fh:
                fh.write("<html></html>")

            snap1 = _attach_display_paths({"id": "j1", "out_dir": out_dir})
            self.assertEqual(snap1["flat_dir"], flat_dir)
            self.assertEqual(snap1["display_dir"], flat_dir)

            html_txt = build_cloning_summary_report_html(
                {"job": {"id": "j1", "name": "Demo", "mode": "mutmap", "out_dir": out_dir}, "summary": {}},
                out_dir,
                lang="zh",
            )
            self.assertIn("00_核心结果直达", html_txt)


if __name__ == "__main__":
    unittest.main()
