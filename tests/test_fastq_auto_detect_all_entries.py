"""专项回归测试：验证转基因检测（新建/专业）与专业调参上游的 Raw/Clean FASTQ 自动识别、自动切换与提示闭环。"""

from __future__ import annotations

import gzip
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.main import (  # noqa: E402
    FastqDetectTypeRequest,
    TransgenePairFilesRequest,
    api_detect_fastq_data_type,
    api_transgene_pair_files,
    app,
)
from app.upstream_pipeline import detect_fastq_data_type  # noqa: E402


def _write_fastq_pair(
    directory: str,
    stem: str,
    n_reads: int = 120,
    qual_char: str = "I",
    adapter_every: int = 0,
    mismatch_r2_id: bool = False,
) -> tuple[str, str]:
    r1 = os.path.join(directory, f"{stem}_1.fq.gz")
    r2 = os.path.join(directory, f"{stem}_2.fq.gz")
    seq_clean = "ACGTACGTACGTACGTACGTACGTACGTACGTACGTACGTACGTACGTACGTACGTACGTACGTACGTACGTACGTACGT"
    seq_adapter = "ACGTACGTACGTACGTACGTACGTACGTAGATCGGAAGAGCACACGTCTGAACTCCAGTCACACGTACGTACGTACGTAC"
    qual = qual_char * len(seq_clean)
    with gzip.open(r1, "wt", encoding="ascii") as f1, gzip.open(r2, "wt", encoding="ascii") as f2:
        for i in range(n_reads):
            s = seq_adapter if (adapter_every > 0 and i % adapter_every == 0) else seq_clean
            id1 = f"@READ_{i:05d}/1"
            id2 = f"@OTHER_{i:05d}/2" if mismatch_r2_id else f"@READ_{i:05d}/2"
            f1.write(f"{id1}\n{s}\n+\n{qual}\n")
            f2.write(f"{id2}\n{seq_clean}\n+\n{qual}\n")
    return r1, r2


class TestFastqAutoDetectAllEntries(unittest.TestCase):
    def test_detect_fastq_data_type_clean_vs_raw_vs_mixed_vs_mismatch(self):
        with tempfile.TemporaryDirectory() as tmp:
            # 1. 高质量无接头 -> 自动识别为 Clean Data
            c1, c2 = _write_fastq_pair(tmp, "Line01", qual_char="I", adapter_every=0)
            res_clean = detect_fastq_data_type([(c1, c2)])
            self.assertTrue(res_clean["detected"])
            self.assertEqual(res_clean["data_type"], "clean")
            self.assertFalse(res_clean["run_fastp"])
            self.assertGreaterEqual(res_clean["min_q30"], 95.0)
            self.assertEqual(res_clean["max_adapter_pct"], 0.0)

            # 2. 含 Illumina TruSeq 接头残留（10%）-> 自动识别为 Raw Data
            a1, a2 = _write_fastq_pair(tmp, "Line02", qual_char="I", adapter_every=10)
            res_adapter = detect_fastq_data_type([(a1, a2)])
            self.assertTrue(res_adapter["detected"])
            self.assertEqual(res_adapter["data_type"], "raw")
            self.assertTrue(res_adapter["run_fastp"])
            self.assertGreater(res_adapter["max_adapter_pct"], 5.0)

            # 3. 文件名含 raw 标识，即便接头低也保守识别为 Raw Data
            r1, r2 = _write_fastq_pair(tmp, "SampleA_raw", qual_char="I", adapter_every=0)
            res_raw_name = detect_fastq_data_type([(r1, r2)])
            self.assertEqual(res_raw_name["data_type"], "raw")
            self.assertTrue(res_raw_name["run_fastp"])

            # 4. 混选 Clean + Raw -> 判为 Raw 并提示 mixed_hint 警告
            cl1, cl2 = _write_fastq_pair(tmp, "SampleB_clean", qual_char="I", adapter_every=0)
            res_mix = detect_fastq_data_type([(cl1, cl2), (r1, r2)])
            self.assertEqual(res_mix["data_type"], "raw")
            self.assertTrue(res_mix["mixed_hint"])
            self.assertTrue(any("Raw" in w and "Clean" in w for w in res_mix["warnings"]))

            # 5. 双端 Read ID 不一致 -> 不跳过质控并给出配对警告
            m1, m2 = _write_fastq_pair(tmp, "MismatchLine", qual_char="I", adapter_every=0, mismatch_r2_id=True)
            res_mis = detect_fastq_data_type([(m1, m2)])
            self.assertFalse(res_mis["paired_id_ok"])
            self.assertEqual(res_mis["data_type"], "raw")

    def test_api_detect_data_type_and_transgene_pair_files_embed_detection(self):
        paths = app.openapi().get("paths") or {}
        self.assertIn("/api/upstream/detect-data-type", paths)
        self.assertIn("/api/transgene/pair-files", paths)

        with tempfile.TemporaryDirectory() as tmp:
            a1, a2 = _write_fastq_pair(tmp, "TG_Line1", qual_char="I", adapter_every=5)
            # 1. /api/upstream/detect-data-type 实测
            data = api_detect_fastq_data_type(FastqDetectTypeRequest(pairs=[[a1, a2]]))
            self.assertTrue(data["detected"])
            self.assertEqual(data["data_type"], "raw")
            self.assertTrue(data["run_fastp"])

            # 2. /api/transgene/pair-files 随配对结果直接返回 data_type_detection
            p_data = api_transgene_pair_files(TransgenePairFilesRequest(paths=[a1, a2]))
            self.assertEqual(len(p_data.get("samples") or []), 1)
            det = p_data.get("data_type_detection")
            self.assertIsInstance(det, dict)
            self.assertTrue(det["detected"])
            self.assertEqual(det["data_type"], "raw")

    def test_frontend_wired_all_three_entries_with_auto_notice_and_reset(self):
        html = (ROOT / "app" / "static" / "index.html").read_text(encoding="utf-8")
        js = (ROOT / "app" / "static" / "app.js").read_text(encoding="utf-8")
        for dom_id in ("tg-dtype-auto-notice", "stg-dtype-auto-notice", "up-dtype-auto-notice"):
            self.assertIn(f'id="{dom_id}"', html)
            self.assertIn(f'"{dom_id}"', js)
        for sym in (
            "function renderDataTypeAutoNotice(",
            "async function autoDetectUpstreamDataType()",
            "async function autoDetectTransgeneExpressDataType(",
            "async function autoDetectSetupTransgeneDataType(",
            "/api/upstream/detect-data-type",
        ):
            self.assertIn(sym, js)


if __name__ == "__main__":
    unittest.main()
