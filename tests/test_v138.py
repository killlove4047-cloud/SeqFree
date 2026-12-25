"""Regression coverage for local PhenoBSA 1.3.8."""
import asyncio
import csv
import json
import tempfile
import time
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import numpy as np
import pandas as pd

from app import chrom_stats
from app.bsa_algorithms import _compute_consensus_regions, _smooth_columns
from app.express_helper import analyze_express_attachments
from app.kept_sites import KeptSites
from app.runner import JobManager
from app.summary_report import build_cloning_summary_report_html
from app.worker import _compute_stage_fingerprint, _store_single_bulk_qc

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "sample_data" / "demo_mutmap_plus.vcf.gz"


class Calculations(unittest.TestCase):
    def test_same_window_only(self):
        windows = pd.DataFrame(dict(CHROM=["1"]*3, POSI=[100,110,120], mean_SNPindex=[.4,.5,.9],
                                    G_prime=[1,2,3], G_FDR=[.01,.05,.3], ED4=[.1,.2,.3]))
        votes = np.eye(3, dtype=bool)
        for level in (1,2,3):
            votes[:level,0] = True
            regions = _compute_consensus_regions(windows, *votes, 100, {"1": 150})
            self.assertEqual(len(regions),1)
            self.assertEqual(regions[0]['N_METHODS'], level)
            self.assertEqual(regions[0]['END'], 150)
            self.assertEqual(len(regions[0]["METHODS"].split(", ")),level)

    def test_shared_weights_and_empty_window(self):
        loc = np.array([0.,1.,2.,4.,5.])
        data = (loc*2, loc**4, loc+10)
        centers = np.array([0.,2.,5.,9.,99.])
        result = _smooth_columns(loc, data, centers, 4)
        for i, center in enumerate(centers):
            mask = abs(loc-center) <= 4
            w = (1-(abs(loc[mask]-center)/4)**3)**3
            for j, col in enumerate(data):
                expected = (np.average(col[mask],weights=w) if sum(w)>0 else
                            col[mask].mean() if mask.any() else np.nan)
                if np.isnan(expected):
                    self.assertTrue(np.isnan(result[j,i]))
                else:
                    self.assertTrue(np.isclose(result[j,i], expected, rtol=1e-12, atol=0.0))

    def test_polarity_repeated_coordinates_and_indels(self):
        b = KeptSites()
        for pos, ref, alt in [(18,"A","T"),(2,"AC","A"),(2,"G","C")]:
            b(["chr1",pos,".",ref,alt,"0",".","."],
              dict(cultivar_GT="1/1",bulk_ref_AD=2,bulk_alt_AD=9),"1|1","1,16")
        self.assertTrue(b.finish(3))
        self.assertEqual(b.row("chr1",0,2,"indel")[:2], ("AC","A"))
        self.assertEqual(b.row("chr1",1,2,"snp")[:3], ("G","C","1/1"))
        self.assertEqual(b.depths("chr1").tolist(), [[2,16,2,1,9],[18,16,2,1,9]])
        with self.assertRaises(ValueError):
            b.row("chr1",0,2,"snp")

    def test_plus_depth_and_budget_fallback(self):
        for limit in (8,8192):
            b=KeptSites(plus=True,limit=limit)
            b(["1",9,".","G","A","0",".","ANN=example"],
              dict(wt_ref_AD=10,wt_alt_AD=11,bulk_ref_AD=3,bulk_alt_AD=5),"0|1",None)
            self.assertEqual(b.finish(1), limit>8)
            if limit==8:
                self.assertEqual((b.blocks,b.rows), ({},{}))
            else:
                self.assertEqual(b.depths("1").tolist(), [[9,10,3,11,5]])
                self.assertEqual(b.row("1",0,9,"snp")[-1],"ANN=example")
                self.assertFalse(b.finish(2))

    def test_mode_override(self):
        for auto,mode in [(True,"mutmap_plus"),(False,"mutmap")]:
            res=analyze_express_attachments([str(DEMO)],intent="mutmap",auto_mode=auto)
            self.assertEqual(res["recommendation"]["mode"],mode)

    def test_common_chromosome_names_are_not_demo_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp)/"real.vcf"
            f.write_text("##fileformat=VCFv4.2\n##contig=<ID=chr1,length=999>\n##contig=<ID=chr2,length=999>\n"
                         "#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\tFORMAT\tS1\n"
                         "chr1\t101\t.\tA\tG\t99\tPASS\t.\tGT:AD\t1/1:0,25\n")
            res=analyze_express_attachments([str(f)],demo_dir=str(ROOT/"vendor/MutMap-master/example"))
            self.assertIsNone(res["auto_genome"])
            self.assertTrue(res["recommendation"]["single_bulk_vs_ref"])

    def test_separate_vcf_columns_and_excess_files(self):
        second=ROOT/"sample_data/demo_mutmap_3samples.vcf.gz"
        with tempfile.TemporaryDirectory() as tmp:
            fa = Path(tmp) / "ref.fa"
            gff = Path(tmp) / "ref.gff3"
            fa.write_text(">Chr1\nACGTACGT\n", encoding="utf-8")
            gff.write_text("##gff-version 3\nChr1\t.\tgene\t1\t8\t.\t+\t.\tID=G1\n", encoding="utf-8")
            r=analyze_express_attachments([str(second), str(fa), str(gff)],wt_paths=[str(DEMO)],intent="compare")
            self.assertTrue(r["ready"])
            self.assertEqual(r["vcf_inspect"]["wt_samples"],["WT_F2_Bulk","Mutant_F2_Bulk"])
            self.assertEqual(len(r["vcf_inspect"]["samples"]),3)
        bad=analyze_express_attachments([str(DEMO),str(second),str(ROOT/"sample_data/demo_rice_cloned_pheno.vcf.gz")])
        self.assertFalse(bad["ready"])

    def test_checkpoint_identity(self):
        with tempfile.TemporaryDirectory() as tmp:
            ref = Path(tmp)/"ref.fa"
            ref.write_text(">s\nAC\n")
            cfg = dict(seed=5,ref_path=str(ref),sample2_index=1)
            def fp(**changes):
                return _compute_stage_fingerprint(str(DEMO),{**cfg,**changes})
            base = fp()
            self.assertEqual(base,fp(name="new title",resume_vcf_path="temporary"))
            self.assertNotEqual(base,fp(sample2_index=2))
            self.assertNotEqual(base,fp(seed=2))
            ref.write_text(">s\nACTG\n")
            self.assertNotEqual(base,fp())


class Runtime(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.jm=JobManager(str(ROOT),tmp.name)
        self.cfg={"mode":"mutmap","vcf_path":str(DEMO)}

    def test_failed_popen_does_not_stay_running(self):
        with patch("app.runner.subprocess.Popen",side_effect=OSError("test error")):
            j=self.jm.create_and_start_job(self.cfg)
            for _ in range(150):
                j=self.jm.get_job(j["id"])
                if j["status"]=="failed":
                    break
                time.sleep(.02)
            self.assertEqual(j["status"],"failed")
            self.assertIn("test error",j["error"])
            self.assertFalse(j["worker_alive"])
            self.assertTrue(any("test error" in line for line in self.jm.get_logs(j["id"])))

    def test_launch_and_disk_failure(self):
        with patch.object(self.jm,"_save_index",side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                self.jm.create_and_start_job(self.cfg)
            self.assertEqual(self.jm.list_jobs(),[])
        with patch("app.runner.threading.Thread.start",side_effect=RuntimeError("thread failed")):
            j=self.jm.create_and_start_job(self.cfg)
            self.assertEqual(j["status"],"failed")
            self.assertIn("thread failed",j["error"])

    def test_cancel_during_process_launch(self):
        entered=threading.Event()
        release=threading.Event()
        terminated=threading.Event()
        proc=Mock()
        proc.poll.return_value=None
        proc.terminate.side_effect=terminated.set
        def delayed(*args,**kwargs):
            entered.set()
            release.wait(3)
            return proc
        with patch("app.runner.subprocess.Popen",side_effect=delayed):
            jid=self.jm.create_and_start_job(self.cfg)["id"]
            self.assertTrue(entered.wait(3))
            try:
                self.assertTrue(self.jm.cancel_job(jid))
            finally:
                release.set()
            self.assertTrue(terminated.wait(3))
            self.assertEqual(self.jm.get_job(jid)["status"],"cancelled")
            self.assertNotIn(jid,self.jm._procs)

    def test_stream_rotation_and_idle_heartbeat(self):
        jm=self.jm
        jm._jobs["j"]=dict(id="j",status="running",stage="multi_method")
        jm._last_activity["j"]=time.time()-612
        jm._job_meta["j"]=dict(start_ts=time.time()-745)
        jm._log_max_lines=2
        for x in "ABC":
            jm._append_log("j",x)
        ss=jm.monitor_snapshot("j",0)
        self.assertTrue(ss["log_reset"])
        self.assertEqual(ss["logs"],["B","C"])
        self.assertEqual(jm.monitor_snapshot("j",2)["logs"],["C"])
        self.assertGreaterEqual(ss["job"]["idle_sec"],612)
        self.assertGreaterEqual(ss["job"]["elapsed_sec"],745)
        async def run():
            gen=jm.stream_job_events("j",after=3,heartbeat_sec=.05)
            async def one():
                frame=await asyncio.wait_for(anext(gen),3)
                return json.loads(frame.split("data: ")[1])
            self.assertEqual((await one())["new_logs"],[])
            self.assertEqual((await one())["new_logs"],[])
            jm._append_log("j","D")
            jm._jobs["j"]["status"]="failed"
            end=await one()
            self.assertEqual(end["log_cursor"],4)
            self.assertEqual(end["new_logs"],["D"])
            self.assertEqual(end["job"]["status"],"failed")
            await gen.aclose()
        asyncio.run(run())

    def test_count_and_filter_beyond_preview(self):
        out=self.root/"j"/"out"
        tab=out/"candidates"/"candidate_variants.tsv"
        tab.parent.mkdir(parents=True)
        self.jm._jobs["j"]=dict(id="j",mode="mutmap",out_dir=str(out),status="completed")
        tab.write_text("CHROM\tPOSI\tIMPACT\n"+"1\t5\tLOW\n"*2000+"1\t8\tHIGH\n1\t9\tMODERATE\n")
        result=self.jm.get_job_results("j")
        self.assertEqual(len(result["candidate_variants"]),2000)
        self.assertEqual(result["candidate_counts"],dict(total=2002,high=1,moderate=1))
        page=chrom_stats.query_candidate_variants(str(out),impact="HIGH")
        self.assertEqual(page["items"][0]["POSI"],"8")
        self.assertEqual(page["total_unfiltered"],2002)
        report=build_cloning_summary_report_html(result,str(out))
        self.assertIn("2,002",report)
        self.assertIn("MODERATE 中等影响 1 个",report)
        with tab.open("a") as fh:
            fh.write("1\t10\tHIGH\n")
        self.assertEqual(chrom_stats.candidate_counts(str(tab))["high"],2)

    def test_single_bulk_qc_visible_and_idempotent(self):
        from app.vcf_utils import synthesize_ref_parent_vcf
        vcf=self.root/"single.vcf"
        vcf.write_text("##fileformat=VCFv4.2\n#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\tFORMAT\tBULK\n"+
                       "".join(f"chr1\t{i}\t.\tC\tT\t99\tPASS\t.\tGT:AD:DP\t1/1:0,30:30\n" for i in range(1,121)))
        _,audit,_=synthesize_ref_parent_vcf(str(vcf),0,str(self.root/"bulk.vcf.gz"),ems_only=False)
        self.assertTrue(audit["high_background_warning"])
        (self.root/"qc").mkdir()
        path=self.root/"qc/qc_metrics.json"
        path.write_text(json.dumps({"diagnostics":{"warnings":["prior warning"],"recommended_depth_range":[12,68]}}))
        for _ in range(2):
            _store_single_bulk_qc(str(self.root),audit)
        self.jm._jobs["j"]=dict(id="j",status="completed",mode="mutmap",config={"single_bulk_vs_ref":True},out_dir=str(self.root))
        result=self.jm.get_job_results("j")
        self.assertTrue(result["qc"]["single_bulk_audit"]["high_background_warning"])
        marks=result['qc']['diagnostics']
        self.assertEqual(marks["recommended_depth_range"],[12,68])
        self.assertEqual(len(marks["warnings"]),2)
        self.assertIn("prior warning",marks["warnings"])
        self.assertIn("无亲本单混池背景失配预警",build_cloning_summary_report_html(result,str(self.root)))
        self.assertIn("WT-Free Single-Bulk Background Warning",build_cloning_summary_report_html(result,str(self.root),"en"))

    def test_finalization_does_not_retry_failed_optional_modules(self):
        self.jm._jobs["j"]=dict(id="j",status="running",mode="mutmap",out_dir=str(self.root),
                                 warnings=[{"module":"chrom_stats"},{"module":"phenotype"}])
        self.jm.phenotype_kb=object()
        with patch("app.chrom_stats.load_or_build_chrom_stats",side_effect=AssertionError("repeated work")), \
             patch("app.phenotype_linker.load_or_build_phenotype_analysis",side_effect=AssertionError("repeated work")):
            self.assertIsNone(self.jm.get_job_results("j")["chrom_stats"])

    def test_cache_keeps_paused_unknown_and_shared_inputs(self):
        root=self.root/self.jm.WORK_CACHE_FOLDER
        for jid,status in [("other",None),("paused","cancelled"),("failed","failed"),("wt","completed"),("old","completed")]:
            directory=root/jid
            directory.mkdir(parents=True)
            (directory/"file.bam").write_bytes(b"cache")
            if status:
                self.jm._jobs[jid]=dict(id=jid,status=status,upstream_work_dir=str(directory))
        self.jm._jobs["failed"]["config"]={"wt_bam_path":str(root/"wt"/"file.bam")}
        with patch.object(self.jm,"_work_cache_roots",return_value=[str(root)]):
            res=self.jm.clean_work_drive_cache(include_completed=True)
            self.assertEqual(res["removed"],1)
            self.assertFalse((root/"old").exists())
            for jid in ("other","paused","failed","wt"):
                self.assertTrue((root/jid/"file.bam").exists())

    def test_position_view_uses_summary_and_stream(self):
        out=self.root/"tables"
        out.mkdir()
        with (out/"snp_index_sites_by_chrom.csv").open("w",newline="") as fh:
            w=csv.writer(fh)
            w.writerow(["CHROM","POS"]+["x"]*12)
            for i in range(1,24):
                w.writerow(["1",i,"A","T","snp",22,-.9,.5,.8,"p99" if i%2 else "ns","","","",""])
        meta=dict(chrom="1",n_sites=23,n_p95=12,n_p99=12)
        (out/"chrom_snp_index_stats.json").write_text(json.dumps(dict(total=meta,chroms=[meta])))
        with patch("app.chrom_stats._load_cached_chrom_sites",side_effect=AssertionError("large allocation")):
            page=chrom_stats.query_chrom_sites(str(self.root),mode="mutmap_plus",chrom="1",sig="p95",page_size=10,page=3)
            self.assertEqual((page['total'],page['page']), (12,2))
            self.assertEqual([row["pos"] for row in page['items']],[21,23])


if __name__=="__main__":
    unittest.main()
