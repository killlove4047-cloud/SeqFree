"""阶段 1 精准热修专项测试：流式防 OOM、原子目录重绑、下载锚点与转基因双语修复。"""

from __future__ import annotations

import json
import os
import re
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from unittest.mock import patch

from app import compare_analyzer as ca
from app.json_stream import iter_json_array_objects
from app.runner import JobManager

ROOT = Path(__file__).resolve().parents[1]


class TestStage1HotfixOomAndQa(unittest.TestCase):
    def test_compare_variants_sqlite_streams_without_full_json_load(self):
        with tempfile.TemporaryDirectory() as tmp:
            json_path = os.path.join(tmp, "differential_variants.json")
            rows = [
                {
                    "chrom": f"Chr{(i % 3) + 1}",
                    "pos": 1000 + i * 10,
                    "impact": "HIGH" if i % 5 == 0 else "MODERATE",
                    "mat_zyg": "hom" if i % 2 == 0 else "het",
                    "mat_dp": 20 + i,
                    "diff_type": "hom_novel",
                    "var_type": "SNP",
                    "gene_id": f"LOC_Os01g{i:05d}",
                    "gene_name": f"Gene{i}",
                }
                for i in range(25)
            ]
            Path(json_path).write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")

            # 确保 iter_json_array_objects 能以极小分块正确逐条解析
            streamed = list(iter_json_array_objects(json_path, chunk_size=64))
            self.assertEqual(len(streamed), 25)

            # 验证 _ensure_variants_sqlite 不再调用 json.load
            with patch.object(ca.json, "load", side_effect=AssertionError("should stream instead of json.load")):
                db_path = ca._ensure_variants_sqlite(json_path)
            self.assertTrue(db_path and os.path.isfile(db_path))
            page = ca._query_variants_sqlite(db_path, "ALL", "HIGH", "ALL", "ALL", "", "", "default", "asc", 1, 10)
            self.assertEqual(page["total_all"], 25)
            self.assertEqual(page["total"], 5)
            self.assertEqual(len(page["items"]), 5)

    def test_job_manager_rebind_runs_dir_atomic_and_clears_memory(self):
        with tempfile.TemporaryDirectory() as d1, tempfile.TemporaryDirectory() as d2:
            jm = JobManager(str(ROOT), d1)
            with jm._lock:
                jm._jobs["job_old"] = {"id": "job_old", "status": "completed", "created_at": "2026-01-01"}
                jm._logs["job_old"] = ["line1"]
                jm._log_chars["job_old"] = 5
                jm._job_meta["job_old"] = {"start_ts": 1.0}
            self.assertTrue(jm.rebind_runs_dir(d2))
            self.assertEqual(jm.runs_dir, d2)
            self.assertEqual(jm.list_jobs(), [])
            self.assertEqual(jm._logs, {})
            self.assertEqual(jm._job_meta, {})

            # 存在运行中任务时必须拒绝切换
            with jm._lock:
                jm._jobs["job_busy"] = {"id": "job_busy", "status": "running", "created_at": "2026-01-02"}
            self.assertFalse(jm.rebind_runs_dir(d1))
            self.assertEqual(jm.runs_dir, d2)

    def test_i18n_has_zero_duplicate_keys_and_transgene_labels(self):
        txt = (ROOT / "app/static/i18n.js").read_text(encoding="utf-8")
        keys = re.findall(r'^\s*"([^"]+)"\s*:', txt, re.M)
        dups = [k for k, c in Counter(keys).items() if c > 1]
        self.assertEqual(dups, [])
        for must_have in (
            "⬇ 导出检测总表 (CSV)",
            "📍 插入位点表 (CSV)",
            "元件注释表 (CSV)",
            "转基因 / T-DNA 覆盖度与深度总览图",
            "残留转基因与骨架元件覆盖热图",
        ):
            self.assertIn(must_have, txt)

    def test_frontend_transgene_badge_and_download_anchors_and_guide_plan(self):
        js = (ROOT / "app/static/app.js").read_text(encoding="utf-8")
        modes_js = (ROOT / "app/static/modules/modes.js").read_text(encoding="utf-8")
        self.assertIn("getModeBadgeText(job, t)", js)
        self.assertIn('const isTransgene = j.mode === "transgene";', modes_js)
        self.assertIn('bindDownloadAnchor("btn-download-upstream-vcf"', js)
        self.assertIn('bindDownloadAnchor("btn-tg-dl-summary"', js)
        self.assertIn('bindDownloadAnchor("btn-mm-download-plot"', js)
        self.assertIn('bindDownloadAnchor("btn-brief-download-plot"', js)
        self.assertIn('const isNoFastqIntent = e.intent === "transgene" || (e.intent === "compare" && e.genomeCompare);', js)

    def test_hardware_check_wsl2_space_matches_catalog(self):
        hw = (ROOT / "app/hardware_check.py").read_text(encoding="utf-8")
        self.assertIn("{'WSL2 ' if is_win else '本机'}运行时资源", hw)


if __name__ == "__main__":
    unittest.main()
