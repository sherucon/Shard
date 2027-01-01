import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from porter import fitgirl, setup_plan  # noqa: E402


class SetupPlanParsingTests(unittest.TestCase):
    def test_installer_literals_reads_strings_in_program_order(self):
        def literal(text):
            body = text.encode('cp1252')
            return b'\x01ABCD' + len(body).to_bytes(4, 'little') + body

        header = b'junk IFPS ' + literal('{tmp}\\x.exe') + literal('{app}\\Data\\')
        self.assertEqual(setup_plan.installer_literals(header),
                         ['{tmp}\\x.exe', '{app}\\Data\\'])

    def test_parse_literals_preserves_rdr2_style_script_order(self):
        literals = [
            '{app}\\',
            '{tmp}\\work\\build01.bat',
            '{app}\\',
            '/C call ',
            '{tmp}\\mover.bat',
            '{cmd}',
            '{app}\\',
            '{tmp}\\work\\build02.bat',
        ]
        plan = setup_plan.parse_literals(literals)
        self.assertTrue(plan.usable)
        self.assertEqual([a.kind for a in plan.actions],
                         ['build_script', 'batch_call', 'build_script'])
        self.assertEqual([a.label for a in plan.actions],
                         ['run build01.bat', 'call mover.bat', 'run build02.bat'])

    def test_parse_literals_reads_build_workdir_and_helpers(self):
        literals = [
            '{app}\\temp\\04\\',
            '{tmp}\\work\\build01.bat',
            '{app}\\temp\\',
            '/C ',
            '{tmp}\\_Redist\\builder.exe',
            '04.pck&&del 04.pck.map&&rd /q /s 04',
            '{cmd}',
            '{app}\\Data\\',
            '{tmp}\\arc.ini',
            '{tmp}\\unarc.dll',
            '{app}\\LE\\',
            '{app}\\LE\\Animation.big.fgpack',
        ]
        plan = setup_plan.parse_literals(literals)
        self.assertTrue(plan.usable, plan.warnings)
        self.assertEqual(plan.actions[0].kind, 'build_script')
        self.assertEqual(plan.actions[0].workdir, 'temp/04')
        self.assertEqual(plan.actions[1].kind, 'helper')
        self.assertEqual(plan.actions[1].tool, '{tmp}\\_Redist\\builder.exe')
        self.assertEqual(plan.actions[1].workdir, 'temp')
        self.assertEqual(plan.actions[2].kind, 'unpack_archive')
        self.assertEqual(plan.actions[2].archive, 'LE/Animation.big.fgpack')
        self.assertEqual(plan.actions[2].target, 'LE')

    def test_missing_setup_falls_back_with_warning(self):
        plan = setup_plan.parse_setup('/nonexistent/setup.exe')
        self.assertFalse(plan.usable)
        self.assertTrue(plan.warnings)


class SetupPlanReplayTests(unittest.TestCase):
    def test_plan_helper_runs_tool_directly_under_wine(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            out = root / 'game'
            out.mkdir()
            payload = root / 'payload'
            tool = payload / 'tmp' / 'x5.exe'
            tool.parent.mkdir(parents=True)
            tool.write_bytes(b'')
            action = setup_plan.PlanAction(
                'helper', 'run x5.exe', workdir='', tool='{tmp}\\x5.exe',
                args=' DE\\Animation.big.fgpack LE\\Animation.big.x5 LE\\Animation.big.fgpack'
                     '&&del LE\\Animation.big.x5')
            calls = []

            def fake_process(cmd, *args, **kwargs):
                calls.append(cmd)
                return 0

            with mock.patch.object(fitgirl, '_run_plan_process', side_effect=fake_process), \
                 mock.patch.object(fitgirl, '_run_plan_shell') as shell:
                fitgirl._run_plan_helper(
                    action, out, {'PORTER_WINE': '/wine/bin'}, root / 'work',
                    payload, [], None, None, lambda _m: None)
            self.assertEqual(calls[0][:2],
                             ['/wine/bin/wine',
                              fitgirl.windows_path(tool)])
            self.assertEqual(calls[0][2:], ['DE\\Animation.big.fgpack',
                                           'LE\\Animation.big.x5',
                                           'LE\\Animation.big.fgpack'])
            shell.assert_called_once()

    def test_postprocess_plan_runs_actions_in_plan_order(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            out = root / 'game'
            work = root / 'work'
            out.mkdir()
            plan = setup_plan.SetupPlan(
                actions=[
                    setup_plan.PlanAction('build_script', 'run build01.bat',
                                          workdir='', script='{tmp}\\work\\build01.bat'),
                    setup_plan.PlanAction('batch_call', 'call mover.bat',
                                          workdir='', script='{tmp}\\mover.bat'),
                    setup_plan.PlanAction('build_script', 'run build02.bat',
                                          workdir='', script='{tmp}\\work\\build02.bat'),
                ],
                temp_bases=['work', 'mover'],
                warnings=[], errors=[],
            )
            called = []

            def record_batch(action, *args, **kwargs):
                called.append(action.label)
                return True

            with mock.patch.object(fitgirl, '_run_plan_batch', side_effect=record_batch), \
                 mock.patch.object(fitgirl, 'overlay_app', return_value=0), \
                 mock.patch.object(fitgirl, 'verify_fitgirl_files', return_value=1):
                fitgirl.postprocess_plan(out, {}, work, lambda _m: None, plan)
            self.assertEqual(called, ['run build01.bat', 'call mover.bat', 'run build02.bat'])


if __name__ == '__main__':
    unittest.main()
