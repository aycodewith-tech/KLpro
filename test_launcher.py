"""Tests for the single cross-platform launcher (launcher.py) and its double-click wrappers."""
from pathlib import Path
import subprocess
import unittest
from unittest import mock

import launcher

HERE = Path(__file__).resolve().parent


class DetectTest(unittest.TestCase):
    def test_maps_the_two_supported_systems(self):
        self.assertEqual(launcher.detect_os('win32'), 'windows')
        self.assertEqual(launcher.detect_os('darwin'), 'macos')
        self.assertEqual(launcher.detect_os('linux'), 'other')

    def test_label_and_plan_name_the_os_and_what_it_will_do(self):
        self.assertEqual(launcher.os_label('windows'), 'Windows')
        self.assertEqual(launcher.os_label('macos'), 'macOS')
        mac = '\n'.join(launcher.steps('macos'))
        win = '\n'.join(launcher.steps('windows'))
        self.assertIn('Detected macOS', mac)
        self.assertIn('ARIA MCP', mac)
        self.assertIn('Detected Windows', win)
        self.assertIn('WebView2', win)
        self.assertIn('win_preflight.py', win)
        self.assertIn('local terminal', win)
        self.assertIn('supports macOS and Windows only', '\n'.join(launcher.steps('other')))


class PrepareTest(unittest.TestCase):
    def test_mac_python_takes_the_first_interpreter_that_imports_the_stack(self):
        seen = []

        def run(argv, **kw):
            seen.append(argv[0])
            ok = argv[0].endswith('/usr/local/bin/python3')
            return subprocess.CompletedProcess(argv, 0 if ok else 1)

        def look(entry):
            p = Path('/x') / entry
            return mock.Mock(exists=lambda: True, __str__=lambda self=None, e=str(p): e)

        winner = launcher.mac_python(look=look, run=run)
        self.assertTrue(winner.endswith('/usr/local/bin/python3'))
        self.assertEqual(len(seen), 4)          # .venv, framework 3.11, homebrew, then /usr/local
        self.assertTrue(seen[0].endswith('.venv/bin/python'))

    def test_mac_python_returns_none_when_nothing_is_ready(self):
        run = lambda argv, **kw: subprocess.CompletedProcess(argv, 1)
        look = lambda entry: mock.Mock(exists=lambda: True)
        self.assertIsNone(launcher.mac_python(look=look, run=run))

    def test_windows_python_must_be_64bit_and_recent(self):
        class Fake(mock.Mock):
            def __str__(self):
                return 'C:/Program Files/Python311/python.exe'
        path = Fake(exists=lambda: True)
        good = subprocess.CompletedProcess(['x'], 0)
        bad = subprocess.CompletedProcess(['x'], 1)
        with mock.patch.object(launcher, 'resolve', return_value=path), \
                mock.patch('subprocess.run', return_value=good) as run:
            self.assertTrue(launcher.windows_ready_python().endswith('python.exe'))
            self.assertIn('calcsize', ' '.join(run.call_args[0][0]))
        with mock.patch.object(launcher, 'resolve', return_value=path), \
                mock.patch('subprocess.run', return_value=bad):
            self.assertIsNone(launcher.windows_ready_python())
        with mock.patch.object(launcher, 'resolve', return_value=mock.Mock(exists=lambda: False)):
            self.assertIsNone(launcher.windows_ready_python())


class MainTest(unittest.TestCase):
    def run_main(self, key, preflight_rc=0, argv=()):
        started = []
        done = subprocess.CompletedProcess(['app.py'], 0)
        with mock.patch.object(launcher, 'detect_os', return_value=key), \
                mock.patch.object(launcher, 'prepare_windows', return_value='py.exe'), \
                mock.patch.object(launcher, 'prepare_macos', return_value='mac-python'), \
                mock.patch.object(launcher, 'preflight', return_value=None) as pre, \
                mock.patch('subprocess.run', side_effect=lambda a, **k: (started.append(a), done)[1]), \
                mock.patch('os.chdir'):
            rc = launcher.main(list(argv))
        return rc, started, pre

    def test_windows_runs_the_check_then_the_app_with_passthrough(self):
        rc, started, pre = self.run_main('windows', argv=['--connection', 'mcp'])
        self.assertEqual(rc, 0)
        pre.assert_called_once()
        self.assertEqual(len(started), 1)
        self.assertTrue(started[0][-3].endswith('app.py'))
        self.assertEqual(started[0][-2:], ['--connection', 'mcp'])

    def test_windows_check_can_be_skipped(self):
        rc, started, pre = self.run_main('windows', argv=['--no-preflight'])
        pre.assert_not_called()
        self.assertEqual(rc, 0)

    def test_macos_never_runs_the_windows_check(self):
        rc, started, pre = self.run_main('macos')
        pre.assert_not_called()
        self.assertEqual(rc, 0)
        self.assertTrue(started[0][-1].endswith('app.py'))

    def test_unsupported_system_stops_without_starting_anything(self):
        rc, started, pre = self.run_main('other')
        self.assertEqual(rc, 1)
        self.assertEqual(started, [])

    def test_a_failed_windows_setup_stops_before_the_app(self):
        started = []
        with mock.patch.object(launcher, 'detect_os', return_value='windows'), \
                mock.patch.object(launcher, 'prepare_windows', return_value='py.exe'), \
                mock.patch.object(launcher, 'preflight', side_effect=RuntimeError('Edge WebView2 Runtime FAIL')), \
                mock.patch('subprocess.run', side_effect=lambda a, **k: started.append(a)), \
                mock.patch('os.chdir'):
            rc = launcher.main([])
        self.assertEqual(rc, 1)
        self.assertEqual(started, [])

    def test_detect_and_plan_never_start_the_app(self):
        started = []
        with mock.patch.object(launcher, 'detect_os', return_value='macos'), \
                mock.patch('subprocess.run', side_effect=lambda *a, **k: started.append(a)):
            self.assertEqual(launcher.main(['--detect']), 0)
            self.assertEqual(launcher.main(['--plan']), 0)
        self.assertEqual(started, [])


class WrapperTest(unittest.TestCase):
    def test_both_double_click_wrappers_exist_and_call_the_same_launcher(self):
        mac = HERE / 'Start macOS.command'
        win = HERE / 'Start Windows.cmd'
        self.assertTrue(mac.exists())
        self.assertTrue(win.exists())
        self.assertIn('launcher.py', mac.read_text(encoding='utf-8'))
        self.assertIn('launcher.py', win.read_text(encoding='utf-8', errors='replace'))
        self.assertTrue((HERE / 'win_preflight.py').exists())

    def test_old_launcher_names_are_aliases(self):
        self.assertIn('Start macOS.command', (HERE / 'run.command').read_text(encoding='utf-8'))
        self.assertIn('Start Windows.cmd', (HERE / 'Run Windows.cmd').read_text(encoding='utf-8', errors='replace'))


if __name__ == '__main__':
    unittest.main()
