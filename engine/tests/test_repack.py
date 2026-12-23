import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from porter import repack  # noqa: E402


class PlanStageTests(unittest.TestCase):
    def test_lollypop_uses_standalone_x64_exe(self):
        with tempfile.TemporaryDirectory() as tmp:
            unpack = Path(tmp)
            (unpack / 'cls-lollypop.dll').write_bytes(b'')
            (unpack / 'cls-lollypop_x64.exe').write_bytes(b'')
            (unpack / 'cls-lollypop_x86.exe').write_bytes(b'')
            stage = repack.plan_stage(
                'lollypop:d1024:al1:mc1023:lm0:rt0:mtb64:dt1:dtb0:x1:tt16',
                unpack, {},
            )
            self.assertEqual(stage.kind, 'files')
            self.assertEqual(stage.cmd[:3], ['cls-lollypop_x64.exe', 'd', 'in.bin'])
            self.assertEqual(stage.unpacked, 'out.bin')

    def test_magic2l_still_uses_cls_host(self):
        with tempfile.TemporaryDirectory() as tmp:
            unpack = Path(tmp)
            (unpack / 'cls-magic2l.dll').write_bytes(b'')
            (unpack / 'cls-magic2l_x64.exe').write_bytes(b'')
            stage = repack.plan_stage('magic2l', unpack, {})
            self.assertEqual(stage.kind, 'pipe')
            self.assertEqual(stage.cmd[0], 'clshost.exe')

    def test_missing_arc_ini_tool_falls_back_to_cls_plugin(self):
        with tempfile.TemporaryDirectory() as tmp:
            unpack = Path(tmp)
            (unpack / 'cls-mpzz.dll').write_bytes(b'')
            ini = {'mpzz': {'unpackcmd': 'oggre_dec.exe {options} $$arcpackedfile$$.tmp $$arcdatafile$$.tmp'}}
            stage = repack.plan_stage('mpzz', unpack, ini)
            self.assertEqual(stage.kind, 'pipe')
            self.assertEqual(stage.cmd[0], 'clshost.exe')
            self.assertEqual(stage.cmd[1], 'cls-mpzz.dll')

    def test_present_arc_ini_tool_stays_external(self):
        with tempfile.TemporaryDirectory() as tmp:
            unpack = Path(tmp)
            (unpack / 'oggre_dec.exe').write_bytes(b'')
            ini = {'mpzz': {'unpackcmd': 'oggre_dec.exe {options} $$arcpackedfile$$.tmp $$arcdatafile$$.tmp'}}
            stage = repack.plan_stage('mpzz', unpack, ini)
            self.assertEqual(stage.kind, 'files')
            self.assertEqual(stage.cmd[0], 'oggre_dec.exe')

    def test_unknown_method_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(SystemExit) as ctx:
                repack.plan_chain('nosuchcodec:1', Path(tmp), {})
            self.assertIn('no decoder', str(ctx.exception))


if __name__ == '__main__':
    unittest.main()
