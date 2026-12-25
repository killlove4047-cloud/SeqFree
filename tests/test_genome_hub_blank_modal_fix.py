"""参考基因组库弹窗空白修复专项测试：坏盘容错、首屏优先调度、加载态/重试态与模块作用域闭环。"""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app import genome_hub as gh

ROOT = Path(__file__).resolve().parents[1]


class TestGenomeHubBlankModalFix(unittest.TestCase):
    def test_list_genomes_survives_oserror_on_unreachable_drive(self):
        with tempfile.TemporaryDirectory() as tmp:
            hub = gh.GenomeHubManager(project_root=str(ROOT), runs_dir=tmp)
            hub._local_overrides["nip_msu7"] = {
                "fasta_path": r"Z:\DisconnectedUSB\NIP.fa",
                "gff_path": r"Z:\DisconnectedUSB\NIP.gff3",
            }
            orig_getsize = os.path.getsize

            def flaky_getsize(p):
                if "DisconnectedUSB" in str(p):
                    raise OSError("Device not ready")
                return orig_getsize(p)

            with patch("os.path.getsize", side_effect=flaky_getsize):
                res = hub.list_genomes()
            self.assertGreaterEqual(res["total_count"], 23)
            self.assertEqual(len(res["genomes"]), res["total_count"])
            self.assertTrue(res["storage_dir"])

    def test_frontend_genome_modal_loading_retry_and_priority_boot(self):
        app_js = (ROOT / "app/static/app.js").read_text(encoding="utf-8")
        mod_js = (ROOT / "app/static/modules/genome_hub_ui.js").read_text(encoding="utf-8")
        # 1. autoMountGenomeAAnnotation 已提升为顶层函数并注入 genome_hub_ui.js
        self.assertIn("async function autoMountGenomeAAnnotation(fp)", app_js)
        self.assertIn("autoMountGenomeAAnnotation,", mod_js)
        # 2. init() 首屏第一梯队优先加载基因组库，WSL 与重型探针在第一梯队后错峰启动
        init_blk = app_js[app_js.index("async function init()"): app_js.index("async function refreshReusableBams()")]
        self.assertIn("refreshGenomeHub(false)", init_blk)
        self.assertLess(init_blk.index("refreshGenomeHub(false)"), init_blk.index("initializeStartupEnvironment()"))
        self.assertLess(init_blk.index("refreshGenomeHub(false)"), init_blk.index("refreshHardwareReport(true)"))
        # 3. 弹窗加载态、失败错误提示、重试按钮及请求去重
        self.assertIn("function renderGenomeHubError(", mod_js)
        self.assertIn("btn-genome-retry-inline", mod_js)
        self.assertIn("state._genomeHubPromise", mod_js)


if __name__ == "__main__":
    unittest.main()
