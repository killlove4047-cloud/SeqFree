"""Portable 1.3.20 regression tests. No real Windows installs or user files."""
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
import unittest
from unittest.mock import patch

from app.runner import JobManager, _error_summary, _job_stages
from app.upstream_pipeline import generate_upstream_bundle, copy_vcf_atomic
from app.worker import (_run_wsl_script_via_stdin, _save_upstream_checkpoint,
                        _upstream_input_stamp, verified_upstream_vcf)
from app.wsl_transport import bash_command, bash_input, stop_input

BASE = Path(__file__).resolve().parents[1]


class TempTest(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.root = Path(td.name)


@unittest.skipUnless(os.name == "posix" and shutil.which("bash"), "POSIX Bash required")
class Transport(TempTest):
    def setUp(self):
        super().setUp()
        self.exe = self.root / "wsl"
        self.exe.write_text('''#!/bin/bash
if [[ $1 == -d ]]; then shift 2; fi
[[ $# == 6 && "$*" == "--exec bash --noprofile --norc -s --" ]] || exit 91
shift
exec "$@"
''')
        self.exe.chmod(0o755)

    def run_sh(self, text, **kw):
        out = io.StringIO()
        with redirect_stdout(out), patch.dict(os.environ, {"TMPDIR": '"/nonexistent path"'}):
            rc = _run_wsl_script_via_stdin(text, "Ubuntu Test", wsl_exe=str(self.exe), **kw)
        return rc, out.getvalue()

    def test_regression_74_shell_reparse_with_writable_tmp(self):
        # Model a Windows-formatted command line interpreted once more by a
        # shell. This reproduces the 1.3.19 diagnostic on a healthy Linux /tmp.
        old = r'''tmp_script="$(mktemp "${TMPDIR:-/tmp}/phenobsa-upstream.XXXXXX.sh")" || exit 70
trap 'rm -f "$tmp_script"' EXIT
cat > "$tmp_script" || exit 74'''
        env = {**os.environ, "TMPDIR": "/tmp", "LC_ALL": "C"}
        env.pop('tmp_script', None)
        def extra_parse(cmd, payload):
            return subprocess.run(["bash", "-c", subprocess.list2cmdline(cmd)], cwd=self.root,
                                  env=env, input=payload, capture_output=True, timeout=8)
        failed = extra_parse(["bash", "-c", old], b"echo unstarted\n")
        self.assertEqual(failed.returncode, 74)
        self.assertIn(b'"/tmp/phenobsa-upstream.', failed.stderr)
        self.assertIn(b'line 3: : No such file or directory', failed.stderr)
        direct = extra_parse(bash_command()[2:], bash_input("printf 'started\\n'"))
        self.assertEqual((direct.returncode, direct.stdout), (0, b"started\n"))
        self.assertNotIn("-c", bash_command("Ubuntu"))
        self.assertEqual(list(self.root.iterdir()), [self.exe])

    def test_bom_crlf_literal_quotes_and_no_stdin_leak(self):
        source = "\ufeffset -euo pipefail\r\nif read -r stray; then exit 19; fi\r\ncat\r\nprintf '%s\\n' '/mnt/f/水稻 (A) $1 & Z'\r\n"
        rc, out = self.run_sh(source)
        self.assertEqual(rc, 0)
        self.assertIn('/mnt/f/水稻 (A) $1 & Z', out)
        self.assertNotIn("mktemp", out)

    def test_incomplete_script_cannot_execute_prefix(self):
        p = self.root / "partial"
        proc = subprocess.run(["bash", "-s"], input=bash_input(f'touch "{p}"\necho hi').split(b'} </dev/null')[0],
                              capture_output=True, timeout=5)
        self.assertNotEqual(proc.returncode, 0)
        self.assertFalse(p.exists())
        with self.assertRaises(ValueError):
            bash_input("echo ok\0bad")
        with self.assertRaises(RuntimeError):
            self.run_sh('exit 0', require_done=True)

    def test_failed_pipeline_not_masked_by_group(self):
        rc, out = self.run_sh("set -euo pipefail\nfalse | cat\necho SHOULD_NOT_RUN\n")
        self.assertNotEqual(rc, 0)
        self.assertNotIn("SHOULD_NOT_RUN", out)

    def test_live_output_before_process_exit_and_large_output(self):
        import shlex
        flag = self.root / 'received'
        class Live(io.StringIO):
            def write(self, text):
                if text.startswith("BEFORE_EXIT"):
                    flag.touch()
                return super().write(text)
        out = Live()
        source = ('echo BEFORE_EXIT\nfor i in {1..100}; do test -e ' + shlex.quote(str(flag)) +
                  ' && break; sleep 0.02; done\ntest -e ' + shlex.quote(str(flag)) +
                  ' || exit 87\nprintf "%0100d\\n" {1..4096}\necho AFTER_EXIT\n')
        with redirect_stdout(out):
            rc = _run_wsl_script_via_stdin(source, wsl_exe=str(self.exe))
        self.assertEqual(rc, 0)
        self.assertIn('AFTER_EXIT', out.getvalue())
        self.assertGreater(len(out.getvalue()), 400_000)

    def test_actual_generated_scripts_reach_input_checks(self):
        tools = self.root / "bin"
        tools.mkdir()
        for name in ("fastp", "bwa", "samtools", "bcftools", "tabix"):
            (tools / name).symlink_to("/bin/false")
        cfg = dict(aligner="bwa", ref_path=r"F:\缺少 文件\水稻.fa", sample1_r1='wt1', sample1_r2='wt2',
                   sample2_r1="a", sample2_r2="b", target_env="wsl", use_native_fast_tmp=False)
        for kind in ("raw", "clean"):
            data = generate_upstream_bundle(str(self.root), dict(cfg, data_type=kind))
            with patch.dict(os.environ, {"PATH":str(tools)+":"+os.environ["PATH"], "HOME":str(self.root)}):
                rc, output = self.run_sh(data["script_content"], require_done=True)
            self.assertEqual(rc, 1, output)
            self.assertIn("@@UPSTAGE:check@@", output)
            self.assertIn("/mnt/f/缺少 文件/水稻.fa", output)
            self.assertNotIn("mktemp:", output)

    def test_preflight_existing_input_no_changes(self):
        from app.wsl_check import check_script
        inputs = {"single_bulk_vs_ref":True, "data_type":"clean", "aligner":"bwa"}
        for key in ("ref_path", "sample2_r1", "sample2_r2"):
            path = self.root / (key + " 空 格 $one & 'test'.fq")
            path.write_bytes(b"file")
            inputs[key] = str(path)
        for tool in ("samtools", "bcftools", "bwa", "tabix"):
            (self.root / tool).symlink_to("/bin/false")
        before = sorted(self.root.iterdir())
        env = dict(os.environ, PATH=str(self.root)+":"+os.environ["PATH"], HOME=str(self.root))
        script = check_script({"config":inputs,"upstream_work_dir":str(self.root)})
        p = subprocess.run(["bash","-s"],input=script,capture_output=True,env=env,timeout=5)
        self.assertEqual(p.returncode,0,p.stderr)
        self.assertIn(b"PHENOBSA_CHECK_DONE",p.stdout)
        self.assertEqual(before, sorted(self.root.iterdir()))
        Path(inputs["sample2_r1"]).unlink()
        p = subprocess.run(["bash","-s"],input=script,capture_output=True,env=env,timeout=5)
        self.assertNotEqual(p.returncode,0)
        self.assertIn(b"sample2_r1",p.stdout)

    def test_stop_rejects_stale_pid_and_quoted_path(self):
        pidfile = self.root / "空 格 & 'job.pid"
        sleeper = subprocess.Popen(["sleep", "10"])
        try:
            for pid in (str(sleeper.pid), "0", "-1", "1", "not-a-number"):
                pidfile.write_text(pid)
                subprocess.run(["bash", "-s"], input=stop_input(str(pidfile)), check=True, timeout=5)
                self.assertIsNone(sleeper.poll())
        finally:
            sleeper.terminate()
            sleeper.wait(timeout=5)

    @unittest.skipUnless(Path("/proc/self/fd").exists(), "Linux /proc required")
    def test_stop_matches_own_process_only(self):
        path = self.root / ".phenobsa.pid"
        p = subprocess.Popen(["bash","-c",'exec 9>.phenobsa.lock; echo $$ >.phenobsa.pid; sleep 12; :'],cwd=self.root)
        try:
            for _ in range(100):
                if path.exists() and path.stat().st_size: break
                time.sleep(.01)
            subprocess.run(["bash", "-s"], input=stop_input(str(path)), check=True, timeout=5)
            self.assertIsNotNone(p.wait(timeout=3))
        finally:
            if p.poll() is None: p.terminate()
            p.wait(timeout=4)


class Monitor(TempTest):
    def setUp(self):
        super().setUp()
        self.m = JobManager(str(BASE), str(self.root))
        cfg = {"job_type":"fastq_wsl"}
        self.j = self.m._jobs["j"] = dict(id="j",status="running",config=cfg,progress=2,stage="queued",
                                            stage_states={"prepare":"pending","upstream":"pending"})

    def test_stage_boundaries(self):
        self.assertEqual(_job_stages("mutmap",{})[0]["id"], "prepare")
        self.assertEqual(_job_stages("compare",self.j["config"])[0]["id"],"upstream")
        for line in ("@@STAGE:upstream@@", "@@UPSTAGE:check@@","@@UPSTAGE:align@@","@@UPSTAGE:done@@"):
            self.m._update_upstream_progress("j", line)
            self.m._infer_stage_from_line("j", line)
            self.assertEqual(self.j["stage_states"]["prepare"], "pending")
            self.assertEqual(self.j["stage"], "upstream")
        self.m._infer_stage_from_line("j","@@STAGE:prepare@@")
        self.assertEqual(self.j["stage_states"]["upstream"], "done")
        self.assertEqual(self.j["stage_states"]["prepare"], "running")
        self.assertGreater(self.j["progress"],76)

    def test_migrate_legacy_launch_failure_without_rewriting_history(self):
        self.j.update(status="failed", progress=4, stage_states={"prepare":"failed"},
                      error="WSL2 上游流程执行失败（退出码 74）\nTraceback...")
        self.m._save_index()
        old = Path(self.m.index_path).read_bytes()
        job = JobManager(str(BASE), str(self.root)).get_job("j")
        self.assertTrue(job["legacy_wsl_launch"])
        self.assertEqual(job["stage_states"]["upstream"], "failed")
        self.assertEqual(job["stage_states"]["prepare"], "pending")
        self.assertNotIn("Traceback", job["error"])
        self.assertEqual(Path(self.m.index_path).read_bytes(), old)

    def test_out_of_order_chunks_and_replay(self):
        progress=[]
        for idx in (8,8,1,5,4,7,2,3,6):
            self.m._update_upstream_progress("j",f"[变异检测进度] ({idx}/8) 区块编号 chr1 完成")
            progress.append(self.j["progress"])
        self.assertEqual(progress[0], progress[1])
        self.assertLess(progress[0], 61)
        self.assertEqual(progress, sorted(progress))
        self.assertEqual(progress[-1], 75)

    def test_log_size_cursor_and_error_summary(self):
        for i in range(4000):
            self.m._append_log("j", str(i) + 'x'*17000)
        snap=self.m.monitor_snapshot("j",0)
        self.assertLessEqual(sum(map(len,snap["logs"])), 524288)
        self.assertTrue(snap["log_reset"])
        self.assertEqual(snap["log_cursor"], 4000)
        self.assertEqual(self.m.monitor_snapshot("j",4000)["logs"], [])
        self.assertEqual(len(self.m.monitor_snapshot("j",3999)["logs"]),1)
        msg=_error_summary(["[ERROR] 缺少 samtools","Traceback","raise RuntimeError()","RuntimeError: 缺少 samtools"],1)
        self.assertEqual(msg, "缺少 samtools")


class Checkpoint(TempTest):
    def setUp(self):
        super().setUp()
        self.cfg={"mode":"mutmap","job_type":"fastq_wsl"}
        for key in ("ref_path","sample1_r1","sample1_r2","sample2_r1","sample2_r2"):
            src=self.root/key
            src.write_text(key)
            self.cfg[key]=str(src)
        (self.root/"upstream").mkdir()
        self.vcf=str(self.root/"out.vcf.gz")
        shutil.copy2(BASE/"sample_data/demo_mutmap_plus.vcf.gz",self.vcf)
        Path(self.vcf+".csi").write_bytes(b"index")
        _save_upstream_checkpoint(self.root,self.cfg,_upstream_input_stamp(self.cfg),self.vcf)

    def test_input_replaced_even_same_size_and_date(self):
        self.assertEqual(verified_upstream_vcf(self.root,self.cfg),self.vcf)
        path=Path(self.cfg['sample2_r2'])
        st=path.stat()
        path.write_bytes(b"X"*st.st_size)
        os.utime(path, ns=(st.st_atime_ns,st.st_mtime_ns))
        self.assertIsNone(verified_upstream_vcf(self.root,self.cfg))

    def test_wrong_parameters_and_paths_and_changed_index(self):
        self.assertIsNone(verified_upstream_vcf(self.root,dict(self.cfg,min_mq=1)))
        self.assertIsNone(verified_upstream_vcf(self.root,self.cfg,self.vcf+".wrong"))
        Path(self.vcf+".csi").write_bytes(b"")
        self.assertIsNone(verified_upstream_vcf(self.root,self.cfg))

    def test_no_partial_copy_on_low_space(self):
        new=self.root/"copy.vcf.gz"
        with patch("app.upstream_pipeline.shutil.disk_usage") as usage:
            usage.return_value.free=3
            with self.assertRaises(OSError):
                copy_vcf_atomic(self.vcf,str(new))
        self.assertFalse(new.exists())
        copy_vcf_atomic(self.vcf,str(new))
        self.assertEqual(new.read_bytes(),Path(self.vcf).read_bytes())
        self.assertTrue(Path(str(new)+".csi").exists())

    def test_external_vcf_download_is_bound_to_the_job(self):
        from app import main
        from fastapi import HTTPException
        mgr=JobManager(str(BASE),str(self.root/'runs'))
        external=self.root/'work'
        (external/'vcf').mkdir(parents=True)
        target=external/'vcf'/'sample.vcf.gz'
        copy_vcf_atomic(self.vcf,str(target))
        mgr._jobs['j']=dict(id='j',upstream_work_dir=str(external),upstream_vcf_path=str(target))
        expected=os.path.realpath(str(target))
        self.assertEqual(os.path.realpath(mgr.upstream_result_path('j')),expected)
        with patch.object(main,'job_manager',mgr):
            self.assertEqual(os.path.realpath(main.api_upstream_result('j',target.name).path),expected)
            with self.assertRaises(HTTPException):
                main.api_upstream_result('j','other.vcf.gz')

    def test_duplicate_fastq_rejected_before_submit(self):
        from app import main
        from app.routers import upstream as up_router
        from fastapi import HTTPException
        from app.models import UpstreamConfigRequest
        env={'can_run_wsl':True,'tools':{k:True for k in ['fastp','bwa','tabix','samtools','bcftools']}}
        gff = Path(self.cfg['ref_path']).with_suffix('.gff3')
        gff.write_text('##gff-version 3\nchr1\t.\tgene\t1\t10\t.\t+\t.\tID=G1\n', encoding='utf-8')
        cfg=dict(self.cfg,gff_path=str(gff),sample2_r2=self.cfg['sample2_r1'],aligner='bwa')
        with patch.object(up_router,'detect_upstream_env',return_value=env),patch.object(up_router,'_submit_once') as submit:
            with self.assertRaises(HTTPException) as raised:
                main.api_run_upstream_wsl(UpstreamConfigRequest(**cfg))
            self.assertIn("同一个文件",str(raised.exception.detail))
            submit.assert_not_called()


if __name__ == "__main__":
    unittest.main()
