"""Regression coverage for restarting one job without interrupting another."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

from app.runner import JobManager
from app.worker import _compute_stage_fingerprint

ROOT = Path(__file__).resolve().parents[1]


class HotRestartTests(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.runs = Path(d.name)
        self.directory = self.runs / 'demo'
        self.out = self.directory / 'out'
        self.out.mkdir(parents=True)
        self.m = JobManager(str(ROOT), str(self.runs))
        self.j = self.m._jobs['demo'] = {
            'id': 'demo', 'status': 'running', 'stage': 'upstream', 'progress': 14,
            'stage_states': {'upstream':'running'}, 'out_dir': str(self.out),
            'config': {'mode': 'mutmap', 'job_type': 'fastq_wsl'},
            'resume_count': 2
        }
        self.m._run_tokens['demo'] = 'previous'
        self.expect = dict(expected_run=2, expected_status='running')

    def test_stale_tabs_or_double_submit(self):
        with patch.object(self.m, '_start_thread') as start:
            self.m.resume_job('demo', **self.expect)
            self.assertEqual(self.j['resume_count'], 3)
            self.j['status'] = 'running'
            with self.assertRaises(ValueError):
                self.m.resume_job('demo', **self.expect)
            with self.assertRaises(ValueError):
                self.m.resume_job('demo', expected_run=3, expected_status='failed')
            self.assertEqual(start.call_count, 1)
            self.assertEqual(self.j['status'], 'running')

    def test_stale_stop_cannot_cancel_restarted_job(self):
        with self.assertRaises(ValueError):
            self.m.cancel_job("demo", expected_run=1)
        self.assertEqual(self.j["status"],"running")
        self.j["stage"] = "finalize"
        with self.assertRaises(ValueError):
            self.m.cancel_job("demo", expected_run=2)
        self.assertEqual(self.j["status"],"running")

    def test_finished_during_inspection(self):
        def finish(*args):
            self.j.update(status='completed', stage='done')
            return None
        with patch('app.worker._read_object', side_effect=finish), patch.object(self.m, '_kill_wsl_tree') as stop:
            with self.assertRaises(ValueError):
                self.m.resume_job('demo', **self.expect)
            stop.assert_not_called()
            self.assertEqual(self.m._run_tokens['demo'], 'previous')
            self.assertEqual(self.j['status'], 'completed')

    def test_finalization_and_competing_operation(self):
        with self.m._changing_job('demo'), self.assertRaises(ValueError):
            self.m.resume_job('demo')
        self.j.update(stage='finalize')
        self.assertFalse(self.m.get_job('demo')['can_resume'])
        with self.assertRaises(ValueError):
            self.m.resume_job('demo')
        self.assertEqual(self.m._run_tokens['demo'], 'previous')

    def test_stop_failure_does_not_start_duplicate(self):
        with patch.object(self.m,'_kill_wsl_tree',return_value=False), patch.object(self.m,'_start_thread') as start:
            with self.assertRaisesRegex(ValueError, 'WSL'):
                self.m.resume_job('demo', **self.expect)
            start.assert_not_called()
        self.assertEqual(self.j['status'],'failed')
        self.assertTrue(self.m.get_job('demo')['can_resume'])

    def test_stubborn_worker_keeps_handle(self):
        stubborn = Mock()
        stubborn.poll.return_value = None
        self.m._procs['demo'] = stubborn
        with patch.object(self.m,'_start_thread') as start, self.assertRaisesRegex(ValueError,'旧进程'):
            self.m.resume_job('demo')
        start.assert_not_called()
        self.assertIs(self.m._procs['demo'],stubborn)
        self.assertEqual(self.j['status'],'failed')

    def test_payload_not_torn_on_write_error(self):
        path = self.directory / 'payload.json'
        path.write_bytes(b'{"original":1}')
        original = os.replace
        def full(src, dest):
            if str(dest) == str(path):
                raise OSError('drive full')
            return original(src,dest)
        with patch.object(self.m,'_start_thread') as start, patch('app.runner.os.replace',side_effect=full):
            with self.assertRaisesRegex(OSError,'drive full'):
                self.m.resume_job('demo')
            start.assert_not_called()
        self.assertEqual(path.read_bytes(),b'{"original":1}')
        self.assertFalse(list(self.directory.glob('*.tmp')))
        self.assertEqual(self.j['status'], 'failed')
        self.assertEqual(self.j['resume_count'], 2)
        self.assertEqual(json.loads(Path(self.m.index_path).read_text(encoding='utf8'))['demo']['status'],'failed')

    def test_interrupted_service_and_unsigned_summary(self):
        self.m._save_index()
        mgr = JobManager(str(ROOT),str(self.runs))
        self.assertIn('从断点继续',mgr.get_job('demo')['error'])
        self.assertEqual(mgr.get_job('demo')['stage_states']['upstream'],'failed')
        (self.out / 'phenotype').mkdir()
        for f in (self.out/'summary.json', self.out/'phenotype/phenotype_summary.json', self.directory/'worker_result.json'):
            f.write_text('{"old":1}')
        with patch.object(mgr, '_start_thread') as start:
            res = mgr.resume_job('demo', expected_run=2,expected_status='failed')
            self.assertFalse(res['recovered_instantly'])
            start.assert_called_once()

    def test_event_counts_exclude_plans_and_duplicates(self):
        m = self.m
        m._record_reuse('demo', '[热重启续跑] 复用既有上游工作目录')
        self.assertEqual(m.get_job('demo')['reused_steps'], {})
        for _ in range(2):
            for line in ('[索引复用] 已核验 minibwa 索引','[完成] 第二个 比对与质控用时 30 秒，test',
                         '[续跑跳过] WT 的比对输入和完整性检查通过','[变异检测进度] (4/5) 区块编号 F 已复用',
                         '[变异检测进度] (2/5) 区块编号 B 已复用','[变异检测进度] (1/5) 区块编号 A 完成'):
                m._record_reuse('demo', line)
        snap = m.get_job('demo')
        self.assertEqual(snap['reused_steps'],{'ref':1,'bam':1,'chunks':2})
        self.assertEqual(snap['aligned_samples'],2)
        snap['reused_steps']['bam'] = 15
        self.assertEqual(m.get_job('demo')['reused_steps']['bam'],1)
        with patch.object(m,'_start_thread'):
            m.resume_job('demo')
        self.assertEqual(m.get_job('demo')['reused_steps'],{})
        self.assertEqual(m.get_job('demo')['aligned_samples'],0)

    def test_stage_compatibility_with_1320(self):
        vcf = str(ROOT/'sample_data/demo_mutmap_plus.vcf.gz')
        with patch('app.__version__','1.3.20'):
            fp = _compute_stage_fingerprint(vcf,{'n_bulk':22})
        with patch('app.__version__','1.3.21'):
            self.assertEqual(fp,_compute_stage_fingerprint(vcf,{'n_bulk':22,'resume_work_dir':'changed'}))
            self.assertNotEqual(fp,_compute_stage_fingerprint(vcf,{'n_bulk':23}))

    @unittest.skipUnless(shutil.which("bash") and shutil.which("sha256sum"), "Requires Bash and sha256sum")
    def test_corrupt_block_and_legacy_marker(self):
        src = (ROOT/'app/upstream_fast.sh').read_text(encoding='utf8')
        part = src[src.index("call_one_chunk() {"):].split("\n}",1)[0] + "\n}\n"
        fixture = """set -euo pipefail
CHUNKS=.
N_CHUNKS=3
LOCAL_LOG_DIR=.
call_variants(){ echo output > "$1"; echo new >> calls; }
bcftools(){ [[ "$1" = view && "$(< "$5")" = output ]]; }
"""
        checks = """call_one_chunk 00001 unused one
call_one_chunk 00001 unused one
echo bad > 00001.bcf
call_one_chunk 00001 unused one
test "$(< 00001.bcf)" = output
: > 00001.bcf.done
call_one_chunk 00001 unused one
test -s 00001.bcf.done
: > 00001.bcf.done
echo damaged > 00001.bcf
call_one_chunk 00001 unused one
test "$(< 00001.bcf)" = output
test "$(wc -l < calls)" -eq 3
"""
        res = subprocess.run(['bash','-s'],cwd=self.runs,input=(fixture+part+checks).encode(),
                             timeout=10,capture_output=True)
        self.assertEqual(res.returncode,0,res.stdout+res.stderr)
        self.assertEqual(res.stdout.decode().count('已复用'),2)
        self.assertEqual(res.stdout.decode().count('校验未通过'),2)
