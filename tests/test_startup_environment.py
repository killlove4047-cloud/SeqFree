import io
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace
from app import wsl_installer as wi

ROOT = Path(__file__).resolve().parents[1]

class StartupEnvironmentTests(unittest.TestCase):
    def test_utf16_and_utf8_stream_no_garbled_newline(self):
        text = '有关信息，请访问 https://aka.ms/wsl2\r\n服务器运行失败\r\n错误代码: Wsl/Service/0x80080005\n'
        for encoding in ('utf-16-le', 'utf-16', 'utf-8', 'utf-8-sig'):
            class SmallChunks(io.BytesIO):
                def read1(self, n=-1):
                    return self.read(3)
            with self.subTest(encoding=encoding):
                self.assertEqual(list(wi.iter_console_lines(SmallChunks(text.encode(encoding)))), text.splitlines())

    def test_existing_distro_probe_failure_does_not_import(self):
        with tempfile.TemporaryDirectory() as tmp:
            setup = wi.WslAutoInstaller(tmp, tmp)
            env = {'can_run_wsl':False, 'wsl_ready':True, 'wsl_distros':['Ubuntu'], 'tools':{}}
            with patch.object(wi,'sys',SimpleNamespace(platform='win32')), \
                 patch.object(wi,'detect_upstream_env',return_value=env), \
                 patch.object(wi,'probe_bios_virtualization',return_value={'enabled':True}), \
                 patch.object(wi,'choose_best_wsl_drive',return_value=('D:',100)), \
                 patch.object(wi,'probe_windows_wsl_features',return_value={}), \
                 patch.object(wi.subprocess,'run',side_effect=TimeoutError('probe timed out')), \
                 patch.object(setup,'_run_stream') as run:
                setup._worker('mutmap')
                run.assert_not_called()
                self.assertEqual(setup.get_status()['state'],'error')
                self.assertIn('不会覆盖已有发行版',setup.get_status()['error'])

    def test_ready_environment_no_installer_commands(self):
        with tempfile.TemporaryDirectory() as tmp:
            setup = wi.WslAutoInstaller(tmp,tmp)
            with patch.object(wi,'sys',SimpleNamespace(platform='win32')), \
                 patch.object(wi,'detect_upstream_env',return_value={'can_run_wsl':True,'tools':{'fastp':True},'default_distro':'Ubuntu'}), \
                 patch.object(setup,'_run_stream') as run:
                setup._worker('mutmap')
                self.assertEqual(setup.get_status()['state'],'done')
                run.assert_not_called()

    def test_cancel_keeps_worker_guard(self):
        with tempfile.TemporaryDirectory() as tmp:
            setup = wi.WslAutoInstaller(tmp,tmp)
            entered,release = threading.Event(),threading.Event()
            def work(*args):
                entered.set(); release.wait(3)
            with patch.object(setup,'_worker',side_effect=work) as worker:
                setup.start(); self.assertTrue(entered.wait(1))
                setup.cancel(); setup.start()
                self.assertEqual(worker.call_count,1)
                release.set(); setup._worker_thread.join(2)
                self.assertFalse(setup._running)

    def test_startup_check_is_independent_and_home_is_immediately_usable(self):
        js = (ROOT/'app/static/app.js').read_text()
        init=js[js.index('async function init()'):js.index('async function refreshReusableBams()')]
        self.assertIn('initializeStartupEnvironment()', init)
        self.assertIn('renderExpressAnalysisUI();', init)
        self.assertNotIn('await refreshJobList()', init)
        self.assertIn('refreshJobList()', init)
        probe=js[js.index('async function loadUpstreamEnv('):js.index('function renderUpstreamEnvBanner(')]
        self.assertIn('timeoutMs: 300000',probe)
        self.assertNotIn('/api/upstream/setup/start',probe)
        self.assertIn('state.upstreamEnvError',probe)
        self.assertIn('state.upstreamEnvPromise',probe)

    def test_auto_setup_is_once_even_after_restart_and_manual_resume(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(wi,'sys',SimpleNamespace(platform='win32')):
            entered, release = threading.Event(), threading.Event()
            def work(*args):
                entered.set(); release.wait(3)
            setup = wi.WslAutoInstaller(tmp,tmp)
            with patch.object(setup,'_worker',side_effect=work) as worker:
                setup.start(automatic=True); self.assertTrue(entered.wait(1))
                setup.start(automatic=True); setup.cancel()
                self.assertEqual(worker.call_count,1)
                release.set(); setup._worker_thread.join(2)
            restarted=wi.WslAutoInstaller(tmp,tmp)
            with patch.object(restarted,'_worker') as worker:
                self.assertEqual(restarted.start(automatic=True)['auto_skipped'],'previous_attempt')
                worker.assert_not_called()
                restarted.start(); restarted._worker_thread.join(2)
                worker.assert_called_once()

    def test_auto_setup_non_windows_is_noop(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(wi,'sys',SimpleNamespace(platform='linux')):
            setup=wi.WslAutoInstaller(tmp,tmp)
            self.assertEqual(setup.start(automatic=True)['state'],'idle')
            self.assertFalse((Path(tmp)/'.wsl-auto-setup-attempted').exists())

    def test_auto_setup_registered_distro_not_visible_is_protected(self):
        with tempfile.TemporaryDirectory() as tmp:
            setup=wi.WslAutoInstaller(tmp,tmp); setup._automatic_attempt=True
            with patch.object(wi,'sys',SimpleNamespace(platform='win32')), \
                 patch.object(wi,'detect_upstream_env',return_value={'can_run_wsl':False,'wsl_distros':[]}), \
                 patch.object(wi,'registered_user_distros',return_value=['Ubuntu']), \
                 patch.object(setup,'_run_stream') as run:
                setup._worker('mutmap')
                run.assert_not_called()
                self.assertIn('已注册 WSL',setup.get_status()['error'])

    def test_auto_setup_low_disk_stops_before_install(self):
        with tempfile.TemporaryDirectory() as tmp:
            setup=wi.WslAutoInstaller(tmp,tmp); setup._automatic_attempt=True
            with patch.object(wi,'sys',SimpleNamespace(platform='win32')), \
                 patch.object(wi,'detect_upstream_env',return_value={'can_run_wsl':False,'wsl_distros':[]}), \
                 patch.object(wi,'registered_user_distros',return_value=[]), \
                 patch.object(wi,'probe_bios_virtualization',return_value={'enabled':True}), \
                 patch.object(wi,'choose_best_wsl_drive',return_value=('C:',8)), \
                 patch.object(setup,'_run_stream') as run:
                setup._worker('mutmap')
                run.assert_not_called()
                self.assertIn('15 GiB',setup.get_status()['error'])

if __name__=='__main__': unittest.main()
