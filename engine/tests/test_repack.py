import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from porter import extract, repack, stagerun  # noqa: E402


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

    def test_tool_from_archive_enables_external_decoder(self):
        ini = {
            'gta6rpf': {'header': '0', 'unpackcmd': 'rpf.exe -t100p -m4g <stdin> <stdout>'},
            'xt3bk2': {'header': '0', 'unpackcmd': r'xt3\xtool.exe decode -t100p - - <stdin> <stdout>'},
        }
        with tempfile.TemporaryDirectory() as tmp:
            unpack = Path(tmp)
            with self.assertRaises(SystemExit):
                repack.plan_chain('gta6rpf', unpack, ini)
            stage = repack.plan_chain('gta6rpf', unpack, ini, extra_tools={'rpf.exe'})[0]
            self.assertEqual(stage.kind, 'pipe')
            self.assertEqual(stage.cmd[0], 'rpf.exe')
            stage = repack.plan_chain('xt3bk2', unpack, ini, extra_tools={'xt3/xtool.exe'})[0]
            self.assertEqual(stage.cmd[0], r'xt3\xtool.exe')

    def test_resolve_exe_in_subdirectory_is_case_insensitive(self):
        with tempfile.TemporaryDirectory() as tmp:
            unpack = Path(tmp)
            (unpack / 'xt3').mkdir()
            (unpack / 'xt3' / 'XTool.EXE').write_bytes(b'')
            old = os.environ.get('PORTER_UNPACK')
            os.environ['PORTER_UNPACK'] = tmp
            try:
                self.assertEqual(
                    stagerun.resolve_exe(r'xt3\xtool.exe'),
                    r'C:\unpack\xt3\XTool.EXE',
                )
            finally:
                if old is None:
                    os.environ.pop('PORTER_UNPACK', None)
                else:
                    os.environ['PORTER_UNPACK'] = old

    def test_bootstrap_archive_is_extracted_first_and_installs_tools(self):
        ini = {'gta6rpf': {'header': '0', 'unpackcmd': 'rpf.exe -t100p -m4g <stdin> <stdout>'}}
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            unpack = root / 'unpack'
            out = root / 'out'
            unpack.mkdir()
            out.mkdir()
            ex = extract.Extractor(root / 'src', root / 'work', out)
            ex.unpack = unpack
            ex.ini = ini
            provider = root / 'fg-06.bin'
            consumer = root / 'fg-01.bin'
            provider_blocks = [{
                'method': 'storing', 'offset': 0, 'compsize': 0,
                'files': [{'path': 'rpf.exe', 'size': 3, 'dir': False}],
            }]
            consumer_blocks = [{
                'method': 'gta6rpf', 'offset': 0, 'compsize': 10,
                'files': [{'path': 'anim.rpf', 'size': 3, 'dir': False}],
            }]
            planned = [(consumer, consumer_blocks, 3), (provider, provider_blocks, 3)]
            ordered, providers = ex._bootstrap_order(planned)
            self.assertEqual([p[0].name for p in ordered], ['fg-06.bin', 'fg-01.bin'])
            self.assertEqual(providers, {'fg-06.bin': {'rpf.exe'}})
            (out / 'rpf.exe').write_bytes(b'abc')
            ex._install_unpack_tools(provider_blocks, {'rpf.exe'})
            self.assertEqual((unpack / 'rpf.exe').read_bytes(), b'abc')

    def test_bootstrap_cycle_is_reported(self):
        ini = {
            'gta6rpf': {'header': '0', 'unpackcmd': 'rpf.exe <stdin> <stdout>'},
            'gta6ttpf': {'header': '0', 'unpackcmd': 'ttpf.exe <stdin> <stdout>'},
        }
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            unpack = root / 'unpack'
            out = root / 'out'
            unpack.mkdir()
            out.mkdir()
            ex = extract.Extractor(root / 'src', root / 'work', out)
            ex.unpack = unpack
            ex.ini = ini
            a = root / 'a.bin'
            b = root / 'b.bin'
            a_blocks = [{
                'method': 'gta6rpf', 'offset': 0, 'compsize': 1,
                'files': [{'path': 'ttpf.exe', 'size': 0, 'dir': False}],
            }]
            b_blocks = [{
                'method': 'gta6ttpf', 'offset': 0, 'compsize': 1,
                'files': [{'path': 'rpf.exe', 'size': 0, 'dir': False}],
            }]
            with self.assertRaises(SystemExit):
                ex._bootstrap_order([(a, a_blocks, 0), (b, b_blocks, 0)])


if __name__ == '__main__':
    unittest.main()
