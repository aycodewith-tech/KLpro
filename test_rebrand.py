"""Rebrand: new names everywhere, old names still read, settings carried over once."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import runtime_info


class EnvTest(unittest.TestCase):
    def test_new_name_wins_and_the_old_name_still_works(self):
        with mock.patch.dict(os.environ, {'KEYLEVELS_MT5_EXEC': 'mcp', 'AYTRADES_MT5_EXEC': ''}):
            self.assertEqual(runtime_info.env('KEYLEVELS_MT5_EXEC'), 'mcp')
        with mock.patch.dict(os.environ, {'AYTRADES_MT5_EXEC': 'mcp'}):
            os.environ.pop('KEYLEVELS_MT5_EXEC', None)
            self.assertEqual(runtime_info.env('KEYLEVELS_MT5_EXEC'), 'mcp')
        with mock.patch.dict(os.environ, {'KEYLEVELS_MT5_EXEC': '', 'AYTRADES_MT5_EXEC': ''}):
            self.assertIsNone(runtime_info.env('KEYLEVELS_MT5_EXEC'))
            self.assertEqual(runtime_info.env('KEYLEVELS_MT5_EXEC', 'auto'), 'auto')

    def test_every_renamed_variable_maps_to_its_old_name(self):
        for new, old in (('KEYLEVELS_MT5_TERMINAL', 'AYTRADES_MT5_TERMINAL'),
                         ('KEYLEVELS_MT5_EXEC', 'AYTRADES_MT5_EXEC'),
                         ('KEYLEVELS_MT5_SPECS', 'AYTRADES_MT5_SPECS'),
                         ('KEYLEVELS_MT5_CONNECTION', 'AYTRADES_MT5_CONNECTION'),
                         ('KEYLEVELS_STATE', 'AYTRADES_KEYLEVELS_STATE')):
            clean = {k: v for k, v in os.environ.items() if not k.startswith(('KEYLEVELS_', 'AYTRADES_'))}
            with mock.patch.dict(os.environ, dict(clean, **{old: 'x'}), clear=True):
                self.assertEqual(runtime_info.env(new), 'x', old)


class PathTest(unittest.TestCase):
    def test_the_new_settings_folder_is_used(self):
        with mock.patch.dict(os.environ, {'HOME': '/home/tester'}, clear=False):
            for key in ('KEYLEVELS_STATE', 'AYTRADES_KEYLEVELS_STATE'):
                os.environ.pop(key, None)
            self.assertEqual(runtime_info.state_path(), Path('/home/tester/.keylevelspro/state.json'))
            self.assertEqual(runtime_info.legacy_state_path(), Path('/home/tester/.aytrades-keylevels/state.json'))
        with mock.patch.dict(os.environ, {'LOCALAPPDATA': 'test-appdata'}), \
                mock.patch.object(runtime_info.sys, 'platform', 'win32'):
            self.assertEqual(runtime_info.state_path(), Path('test-appdata/KeyLevels Pro/state.json'))

    def test_an_explicit_state_path_is_never_migrated_over(self):
        with tempfile.TemporaryDirectory() as d:
            dest = Path(d) / 'state.json'
            with mock.patch.dict(os.environ, {'KEYLEVELS_STATE': str(dest)}):
                self.assertIsNone(runtime_info.migrate(dest))


class MigrateTest(unittest.TestCase):
    def test_first_launch_copies_the_old_settings_and_symbol_specs(self):
        with tempfile.TemporaryDirectory() as d:
            old = Path(d) / 'old'
            new = Path(d) / 'new'
            old.mkdir()
            (old / 'state.json').write_text('{"settings": {"trade": {"risk_pct": 10}}}', encoding='utf-8')
            (old / 'mcp_symbols.json').write_text('{"X": {"source": "manual"}}', encoding='utf-8')
            dest = new / 'state.json'
            clean = {k: v for k, v in os.environ.items() if not k.startswith(('KEYLEVELS_', 'AYTRADES_'))}
            with mock.patch.dict(os.environ, clean, clear=True), \
                    mock.patch.object(runtime_info, 'legacy_state_path', return_value=old / 'state.json'), \
                    mock.patch.object(runtime_info, 'state_path', return_value=dest):
                self.assertEqual(runtime_info.migrate(), old / 'state.json')
                self.assertEqual(dest.read_text(encoding='utf-8'), '{"settings": {"trade": {"risk_pct": 10}}}')
                self.assertTrue((new / 'mcp_symbols.json').exists())
                self.assertTrue((old / 'state.json').exists())        # never deleted
                self.assertIsNone(runtime_info.migrate())             # second launch does nothing

    def test_nothing_happens_when_there_is_no_old_settings_file(self):
        with tempfile.TemporaryDirectory() as d:
            dest = Path(d) / 'new' / 'state.json'
            clean = {k: v for k, v in os.environ.items() if not k.startswith(('KEYLEVELS_', 'AYTRADES_'))}
            with mock.patch.dict(os.environ, clean, clear=True), \
                    mock.patch.object(runtime_info, 'legacy_state_path', return_value=Path(d) / 'missing.json'), \
                    mock.patch.object(runtime_info, 'state_path', return_value=dest):
                self.assertIsNone(runtime_info.migrate())
                self.assertFalse(dest.exists())

    def test_the_new_file_is_never_overwritten(self):
        with tempfile.TemporaryDirectory() as d:
            old = Path(d) / 'old.json'
            dest = Path(d) / 'new.json'
            old.write_text('{"old": true}', encoding='utf-8')
            dest.write_text('{"new": true}', encoding='utf-8')
            clean = {k: v for k, v in os.environ.items() if not k.startswith(('KEYLEVELS_', 'AYTRADES_'))}
            with mock.patch.dict(os.environ, clean, clear=True), \
                    mock.patch.object(runtime_info, 'legacy_state_path', return_value=old), \
                    mock.patch.object(runtime_info, 'state_path', return_value=dest):
                self.assertIsNone(runtime_info.migrate())
                self.assertEqual(dest.read_text(encoding='utf-8'), '{"new": true}')


if __name__ == '__main__':
    unittest.main()
