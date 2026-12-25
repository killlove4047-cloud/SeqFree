"""专项回归测试：验证基因组库默认存储目录首次自动创建、只读目录回退、打开目录自动重建与下载建目录异常兜底。"""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import genome_hub as gh_mod  # noqa: E402
from app.genome_hub import GENOME_CATALOG, GenomeHubManager  # noqa: E402


class TestGenomeHubDirAutoCreate(unittest.TestCase):
    def test_auto_creates_default_genomes_dir_when_no_d_drive(self):
        with tempfile.TemporaryDirectory() as td:
            proj = Path(td) / "app_root"
            runs = Path(td) / "runs"
            proj.mkdir()
            runs.mkdir()

            orig_safe_is_dir = gh_mod._safe_is_dir

            def _fake_safe_is_dir(p):
                if str(p or "").upper().startswith("D:\\"):
                    return False
                return orig_safe_is_dir(p)

            with mock.patch.object(gh_mod, "_safe_is_dir", side_effect=_fake_safe_is_dir):
                mgr = GenomeHubManager(str(proj), str(runs))
                storage = mgr.get_storage_dir()
                self.assertEqual(os.path.normcase(storage), os.path.normcase(str(proj / "genomes")))
                self.assertTrue(os.path.isdir(storage), "首次初始化未自动创建默认 genomes 目录")

    def test_readonly_project_root_falls_back_to_runs_genomes(self):
        with tempfile.TemporaryDirectory() as td:
            proj = Path(td) / "ro_app"
            runs = Path(td) / "writable_runs"
            proj.mkdir()
            runs.mkdir()

            orig_safe_is_dir = gh_mod._safe_is_dir
            orig_ensure = gh_mod._ensure_writable_dir

            def _fake_safe_is_dir(p):
                if str(p or "").upper().startswith("D:\\"):
                    return False
                return orig_safe_is_dir(p)

            def _fake_ensure(p):
                if os.path.normcase(str(p or "")).startswith(os.path.normcase(str(proj))):
                    return False
                return orig_ensure(p)

            with mock.patch.object(gh_mod, "_safe_is_dir", side_effect=_fake_safe_is_dir), \
                 mock.patch.object(gh_mod, "_ensure_writable_dir", side_effect=_fake_ensure):
                mgr = GenomeHubManager(str(proj), str(runs))
                storage = mgr.get_storage_dir()
                self.assertEqual(os.path.normcase(storage), os.path.normcase(str(runs / "genomes")))
                self.assertTrue(os.path.isdir(storage))

    def test_deleted_custom_storage_dir_auto_recreates_on_ensure_and_open(self):
        with tempfile.TemporaryDirectory() as td:
            proj = Path(td) / "app_root"
            runs = Path(td) / "runs"
            custom = Path(td) / "my_genomes"
            proj.mkdir()
            runs.mkdir()

            (runs / "genome_hub_config.json").write_text(
                json.dumps({"storage_dir": str(custom)}, ensure_ascii=False),
                encoding="utf-8",
            )
            mgr = GenomeHubManager(str(proj), str(runs))
            self.assertEqual(os.path.normcase(mgr.get_storage_dir()), os.path.normcase(str(custom)))
            self.assertTrue(custom.is_dir(), "配置目录不存在但盘符有效时应自动创建")

            # 模拟运行中途用户删掉了该目录，再次调用 ensure_storage_dir_exists() 应自动重建
            shutil.rmtree(custom)
            self.assertFalse(custom.exists())
            rebuilt = mgr.ensure_storage_dir_exists()
            self.assertEqual(os.path.normcase(rebuilt), os.path.normcase(str(custom)))
            self.assertTrue(custom.is_dir())

    def test_download_worker_handles_makedirs_error_without_hanging(self):
        with tempfile.TemporaryDirectory() as td:
            proj = Path(td) / "app_root"
            runs = Path(td) / "runs"
            proj.mkdir()
            runs.mkdir()
            mgr = GenomeHubManager(str(proj), str(runs))
            item = GENOME_CATALOG[0]
            gid = item["id"]
            # 用一个普通文件路径冒充父目录，必然触发 os.makedirs 的 OSError
            blocker = Path(td) / "not_a_dir"
            blocker.write_text("x", encoding="utf-8")

            mgr._download_worker(item, str(blocker))
            with mgr._lock:
                task = dict(mgr._tasks.get(gid) or {})
            self.assertEqual(task.get("status"), "error")
            self.assertIn("无法创建基因组保存目录", str(task.get("error") or ""))


if __name__ == "__main__":
    unittest.main()
