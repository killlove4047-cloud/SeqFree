"""测试 runs/ 目录自动扫描并恢复未登记历史分析结果的完整行为与边界条件。"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import time
import unittest

from app.runner import JobManager, _deleted_dir_signature


PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _write_json(path: str, data: dict) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)


def _write_text(path: str, content: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(content)


def _seed_mutmap_dir(job_dir: str, job_id: str, name: str = "SC247_MutMap", old_job_id: str | None = None) -> None:
    out_dir = os.path.join(job_dir, "out")
    old_id = old_job_id or job_id
    _write_json(
        os.path.join(job_dir, "payload.json"),
        {
            "job_id": old_id,
            "job_dir": f"/Users/alice/SeqFree/runs/{old_id}",
            "out_dir": f"/Users/alice/SeqFree/runs/{old_id}/out",
            "compute_env": {"cpu_logical": 8},
            "config": {
                "mode": "mutmap",
                "name": name,
                "job_type": "fastq_wsl",
                "vcf_path": f"/Users/alice/SeqFree/runs/{old_id}/upstream/work/vcf/sc247.vcf.gz",
                "gff_path": "/Users/alice/genomes/NIP.gff3",
                "ref_path": "/Users/alice/genomes/NIP.fa",
                "multi_method": True,
            },
        },
    )
    _write_text(os.path.join(job_dir, "upstream", "work", "vcf", "sc247.vcf.gz"), "fake-vcf-gz")
    _write_json(
        os.path.join(out_dir, "summary.json"),
        {
            "n_variants_kept": 2044,
            "n_windows": 120,
            "candidate_regions": [{"chrom": "Chr3", "start": 27500000, "end": 36300000}],
            "parameters": {"mutmap_plus": False, "gff": "/Users/alice/genomes/NIP.gff3"},
        },
    )
    _write_json(os.path.join(out_dir, "qc", "qc_metrics.json"), {"total_variants": 2044})
    _write_text(os.path.join(out_dir, "tables", "snp_index.tsv"), "CHROM\tPOS\tSNP_INDEX\nChr3\t1000\t0.95\n")
    _write_text(os.path.join(out_dir, "tables", "sliding_window.tsv"), "CHROM\tSTART\tEND\tMEAN\nChr3\t1\t100000\t0.95\n")
    _write_text(os.path.join(out_dir, "candidates", "candidate_regions.tsv"), "CHROM\tSTART\tEND\nChr3\t27500000\t36300000\n")
    _write_text(
        os.path.join(out_dir, "candidates", "candidate_variants.tsv"),
        "CHROM\tPOS\tREF\tALT\tIMPACT\tGENE\nChr3\t28000000\tA\tG\tHIGH\tLOC_Os03g57940\n",
    )
    _write_json(
        os.path.join(out_dir, "multi_method", "multi_method_summary.json"),
        {"method_counts": {"consensus_3_of_3": 1}},
    )
    _write_text(os.path.join(out_dir, "report.html"), "<html><body>report</body></html>")
    _write_text(os.path.join(job_dir, "00_核心结果直达", "01_GeneCloning_MutMap_Report.html"), "<html></html>")


def _seed_compare_dir(job_dir: str, *, two_genomes: bool = False, include_payload: bool = True, include_summary: bool = True) -> None:
    out_dir = os.path.join(job_dir, "out")
    if include_payload:
        cfg = {
            "mode": "compare",
            "name": "双基因组对比 - NIP vs ZH11" if two_genomes else "Cat1_SE5_Compare",
            "gff_path": "/data/ZH11.gff3",
            "ref_path": "/data/ZH11.fa",
        }
        if two_genomes:
            cfg["compare_input_mode"] = "two_genomes"
            cfg["ref_genome_path"] = "/data/ZH11.fa"
            cfg["query_genome_path"] = "/data/NIP.fa"
        _write_json(os.path.join(job_dir, "payload.json"), {"job_id": os.path.basename(job_dir), "config": cfg})
    if include_summary:
        _write_json(
            os.path.join(out_dir, "summary.json"),
            {
                "mode": "compare",
                "compare_input_mode": "two_genomes" if two_genomes else "joint_vcf",
                "n_variants_kept": 726,
                "n_mutated_genes": 409,
                "n_coding_genes": 61,
                "n_high_impact": 14,
            },
        )
    _write_json(
        os.path.join(out_dir, "compare", "compare_summary.json"),
        {
            "input_mode": "two_genomes" if two_genomes else "joint_vcf",
            "genes_csv_rel": "compare/mutated_genes_summary.csv",
            "genes_tsv_rel": "compare/mutated_genes.tsv",
            "vars_csv_rel": "compare/differential_variants.csv",
            "vars_tsv_rel": "compare/differential_variants.tsv",
            "chrom_csv_rel": "compare/chrom_summary.csv",
            "kpi": {
                "total_differential_variants": 726,
                "mutated_genes": 409,
                "coding_mutated_genes": 61,
                "high_impact_variants": 14,
            },
            "annotation_stats": {"annotated": 409},
        },
    )
    if two_genomes:
        _write_json(os.path.join(out_dir, "compare", "genome_alignment_stats.json"), {"engine": "minimap2"})
    _write_text(os.path.join(out_dir, "compare", "mutated_genes_summary.csv"), "gene_id\nOs06g0603000\n")
    _write_text(os.path.join(out_dir, "compare", "differential_variants.csv"), "chrom,pos\nChr6,24520686\n")
    _write_json(os.path.join(out_dir, "compare", "mutated_genes.json"), {"genes": []})
    _write_json(os.path.join(out_dir, "compare", "differential_variants.json"), {"variants": []})
    _write_text(os.path.join(out_dir, "report.html"), "<html></html>")


def _seed_transgene_dir(job_dir: str) -> None:
    out_dir = os.path.join(job_dir, "out")
    _write_json(
        os.path.join(job_dir, "payload.json"),
        {
            "job_id": os.path.basename(job_dir),
            "config": {"mode": "transgene", "name": "TransgeneAudit_3Lines", "gff_path": "/data/ZH11.gff3"},
        },
    )
    _write_json(
        os.path.join(out_dir, "summary.json"),
        {
            "mode": "transgene",
            "n_variants_kept": 16,
            "n_samples": 3,
            "n_detected_elements": 16,
            "n_insertion_loci": 2,
            "candidate_regions": [],
        },
    )
    _write_json(
        os.path.join(out_dir, "transgene", "transgene_summary.json"),
        {
            "mode": "transgene",
            "n_samples": 3,
            "n_detected_elements": 16,
            "n_insertion_loci": 2,
            "tdna_screening": [],
            "insertion_loci": [],
        },
    )
    _write_text(os.path.join(out_dir, "transgene", "transgene_summary.csv"), "sample,status\nS1,present\n")
    _write_text(os.path.join(out_dir, "report.html"), "<html></html>")


class TestRecoverCopiedRuns(unittest.TestCase):
    def test_startup_recovers_all_four_modes_without_jobs_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            runs_dir = os.path.join(tmp, "runs")
            os.makedirs(runs_dir, exist_ok=True)

            # 4 种真实模式任务目录，且目录里故意没有任何 jobs.json
            _seed_mutmap_dir(
                os.path.join(runs_dir, "Rice_SC247_GeneCloning_MutMap_20261224_100833"),
                "Rice_SC247_GeneCloning_MutMap_20261224_100833",
            )
            _seed_compare_dir(
                os.path.join(runs_dir, "Rice_Cat1_VariantCompare_20261224_100600"),
                two_genomes=False,
            )
            # 无 payload.json 且无 summary.json 的双基因组旧目录也应能从 compare_summary.json 恢复
            _seed_compare_dir(
                os.path.join(runs_dir, "Rice_NIP_GenomeCompare_20261224_095801"),
                two_genomes=True,
                include_payload=False,
                include_summary=False,
            )
            _seed_transgene_dir(
                os.path.join(runs_dir, "Rice_Cat1_Transgene_TDNA_20261224_095854"),
            )

            # 系统目录与无关用户目录，必须被忽略
            for skip in ("_uploads", "vcf_archive", "pheno_kb", "detached_work", ".mplcache", "my_random_notes"):
                os.makedirs(os.path.join(runs_dir, skip, "out"), exist_ok=True)
            _write_json(os.path.join(runs_dir, "my_random_notes", "out", "summary.json"), {"hello": "world"})

            jm = JobManager(PROJECT_ROOT, runs_dir)
            jobs = jm.list_jobs()
            by_id = {j["id"]: j for j in jobs}

            self.assertEqual(len(by_id), 4)
            self.assertIn("Rice_SC247_GeneCloning_MutMap_20261224_100833", by_id)
            self.assertIn("Rice_Cat1_VariantCompare_20261224_100600", by_id)
            self.assertIn("Rice_NIP_GenomeCompare_20261224_095801", by_id)
            self.assertIn("Rice_Cat1_Transgene_TDNA_20261224_095854", by_id)

            # 校验每种模式字段、时间提取与 get_job_results 真实读取
            mm = by_id["Rice_SC247_GeneCloning_MutMap_20261224_100833"]
            self.assertEqual(mm["mode"], "mutmap")
            self.assertEqual(mm["status"], "completed")
            self.assertEqual(mm["created_at"], "2026-12-24 10:08:33")
            self.assertEqual(mm["n_variants_kept"], 2044)
            self.assertEqual(mm["n_candidate_regions"], 1)
            self.assertEqual(mm["n_high_impact"], 1)
            self.assertEqual(mm["n_consensus_3"], 1)
            self.assertTrue(mm["recovered_from_disk"])
            self.assertTrue(mm["flat_dir"].endswith("00_核心结果直达"))

            g2 = by_id["Rice_NIP_GenomeCompare_20261224_095801"]
            self.assertEqual(g2["mode"], "compare")
            self.assertEqual(g2["config"].get("compare_input_mode"), "two_genomes")
            self.assertEqual(g2["n_variants_kept"], 726)
            self.assertEqual(g2["n_mutated_genes"], 409)
            self.assertEqual(g2["n_high_impact"], 14)

            tg = by_id["Rice_Cat1_Transgene_TDNA_20261224_095854"]
            self.assertEqual(tg["mode"], "transgene")
            self.assertEqual(tg["n_variants_kept"], 16)

            for jid in by_id:
                res = jm.get_job_results(jid)
                self.assertIsNotNone(res)
                self.assertEqual(res["job"]["id"], jid)

            # 校验 jobs.json 已持久化写回磁盘
            self.assertTrue(os.path.isfile(os.path.join(runs_dir, "jobs.json")))
            with open(os.path.join(runs_dir, "jobs.json"), encoding="utf-8") as fh:
                persisted = json.load(fh)
            self.assertEqual(set(persisted.keys()), set(by_id.keys()))

    def test_delete_then_copy_back_same_or_renamed_folder(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            runs_dir = os.path.join(tmp, "runs")
            backup_dir = os.path.join(tmp, "backup_copy")
            os.makedirs(runs_dir, exist_ok=True)

            orig_id = "Rice_SC247_GeneCloning_MutMap_20261224_100833"
            orig_path = os.path.join(runs_dir, orig_id)
            _seed_mutmap_dir(orig_path, orig_id)
            shutil.copytree(orig_path, backup_dir)

            jm = JobManager(PROJECT_ROOT, runs_dir)
            self.assertIsNotNone(jm.get_job(orig_id))

            # 1) 在平台内删除
            self.assertTrue(jm.delete_job(orig_id))
            self.assertIsNone(jm.get_job(orig_id))
            self.assertFalse(os.path.exists(orig_path))

            # 2) 从外部备份拷回（改名拷入，模拟跨机器/改名粘贴）
            renamed_id = "Restored_SC247_20261225_110000"
            renamed_path = os.path.join(runs_dir, renamed_id)
            shutil.copytree(backup_dir, renamed_path)

            jobs, recovered = jm.list_jobs_with_scan_info(rescan=True)
            self.assertEqual(recovered, 1)
            self.assertEqual(len(jobs), 1)
            rec = jobs[0]
            self.assertEqual(rec["id"], renamed_id)
            self.assertEqual(os.path.abspath(rec["out_dir"]), os.path.abspath(os.path.join(renamed_path, "out")))
            # 验证改名后的内部 VCF 路径也正确重定位到新目录
            expected_vcf = os.path.abspath(os.path.join(renamed_path, "upstream", "work", "vcf", "sc247.vcf.gz"))
            self.assertEqual(os.path.abspath(rec["config"]["vcf_path"]), expected_vcf)
            self.assertEqual(os.path.abspath(rec["upstream_vcf_path"]), expected_vcf)

            # 再次刷新不应重复计入 recovered_count
            jobs2, recovered2 = jm.list_jobs_with_scan_info(rescan=True)
            self.assertEqual(recovered2, 0)
            self.assertEqual(len(jobs2), 1)

    def test_partial_copy_skipped_then_recovered_when_complete(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            runs_dir = os.path.join(tmp, "runs")
            os.makedirs(runs_dir, exist_ok=True)
            jm = JobManager(PROJECT_ROOT, runs_dir)

            # 模拟文件夹正在拷贝中：summary.json 只有半截不合法 JSON
            jid = "Rice_Copying_MutMap_20261225_112000"
            jdir = os.path.join(runs_dir, jid)
            _write_text(os.path.join(jdir, "out", "summary.json"), '{"n_variants_kept": 123')

            jobs, recovered = jm.list_jobs_with_scan_info(rescan=True)
            self.assertEqual(recovered, 0)
            self.assertEqual(len(jobs), 0)

            # 拷贝完成后（补全 JSON），再次扫描应成功恢复（即使 rescan=False，只需超防抖窗口）
            _seed_mutmap_dir(jdir, jid)
            jm._last_auto_scan_ts = 0.0
            jobs2, recovered2 = jm.list_jobs_with_scan_info(rescan=False)
            self.assertEqual(recovered2, 1)
            self.assertEqual(jobs2[0]["id"], jid)

    def test_suppressed_deleted_residual_does_not_resurrect_until_replaced(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            runs_dir = os.path.join(tmp, "runs")
            os.makedirs(runs_dir, exist_ok=True)
            jid = "Rice_Locked_MutMap_20261225_112500"
            jdir = os.path.join(runs_dir, jid)
            _seed_mutmap_dir(jdir, jid)

            jm = JobManager(PROJECT_ROOT, runs_dir)
            self.assertIsNotNone(jm.get_job(jid))

            # 模拟 Windows 文件锁导致删除后原目录及 summary.json 仍在磁盘残留
            sig = _deleted_dir_signature(jdir)
            with jm._lock:
                jm._jobs.pop(jid, None)
                jm._suppressed_deleted[jid] = sig

            jobs, recovered = jm.list_jobs_with_scan_info(rescan=True)
            self.assertEqual(recovered, 0)
            self.assertEqual(len(jobs), 0)

            # 若原目录被删除再重新拷入（或 out 目录发生实质更新），应当自动解除抑制并恢复
            shutil.rmtree(jdir)
            # 先扫描一次清空残留抑制，或直接写入新目录（mtime_ns/ctime_ns 变化）
            time.sleep(0.02)
            _seed_mutmap_dir(jdir, jid)
            out_dir = os.path.join(jdir, "out")
            os.utime(out_dir, (time.time() + 5, time.time() + 5))

            jobs2, recovered2 = jm.list_jobs_with_scan_info(rescan=True)
            self.assertEqual(recovered2, 1)
            self.assertEqual(jobs2[0]["id"], jid)

    def test_rebind_runs_dir_auto_discovers_backup_folder(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            runs_a = os.path.join(tmp, "runs_a")
            runs_b = os.path.join(tmp, "runs_b")
            os.makedirs(runs_a, exist_ok=True)
            os.makedirs(runs_b, exist_ok=True)
            _seed_transgene_dir(os.path.join(runs_b, "Rice_Backup_Transgene_TDNA_20261225_090000"))

            jm = JobManager(PROJECT_ROOT, runs_a)
            self.assertEqual(len(jm.list_jobs()), 0)

            ok = jm.rebind_runs_dir(runs_b)
            self.assertTrue(ok)
            jobs = jm.list_jobs()
            self.assertEqual(len(jobs), 1)
            self.assertEqual(jobs[0]["id"], "Rice_Backup_Transgene_TDNA_20261225_090000")
            self.assertEqual(jobs[0]["mode"], "transgene")


if __name__ == "__main__":
    unittest.main()
