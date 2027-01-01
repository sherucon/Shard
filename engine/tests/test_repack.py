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


class CachedArchiveMapTests(unittest.TestCase):
    def test_verify_uses_cached_blocks(self):
        from unittest import mock
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ex = extract.Extractor(root / 'src', root / 'work', root / 'out')
            (root / 'out' / 'a.bin').write_bytes(b'abc')

            def blocks(size):
                return {'fg-01.bin': [{'files': [{'path': 'a.bin', 'size': size, 'dir': False}]}]}

            boom = AssertionError('archives must not be read')
            with mock.patch.object(extract.repack, 'map_archive', side_effect=boom):
                ex.verify([Path('fg-01.bin')], blocks_by_name=blocks(3))
                with self.assertRaises(SystemExit):
                    ex.verify([Path('fg-01.bin')], blocks_by_name=blocks(4))


class PartHashTests(unittest.TestCase):
    def _repack(self, tmp, manifest_lines, names=('fg-01.bin',)):
        import hashlib
        source = Path(tmp)
        (source / 'MD5').mkdir()
        archives, hashes = [], {}
        for i, name in enumerate(names):
            data = f'part-{i}'.encode() * 100
            (source / name).write_bytes(data)
            archives.append(source / name)
            hashes[name] = hashlib.md5(data).hexdigest()
        if manifest_lines is not None:
            (source / 'MD5' / 'fitgirl-bins.md5').write_text(
                '; comment\r\n' + ''.join(line.format(**{
                    'h1': hashes[names[0]], 'H1': hashes[names[0]].upper(),
                }) + '\r\n' for line in manifest_lines))
        return source, archives

    def test_matching_parts_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            source, archives = self._repack(tmp, ['{h1} *fg-01.bin'])
            seen = []
            ok = repack.verify_part_hashes(source, archives,
                                           progress=lambda name, done, total: seen.append((name, done, total)))
            self.assertTrue(ok)
            size = archives[0].stat().st_size
            self.assertEqual(seen[-1], ('fg-01.bin', size, size))

    def test_mismatch_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            source, archives = self._repack(tmp, ['00000000000000000000000000000000 *fg-01.bin'])
            with self.assertRaises(SystemExit) as ctx:
                repack.verify_part_hashes(source, archives)
            self.assertIn('fg-01.bin', str(ctx.exception))

    def test_manifest_names_match_case_and_prefix(self):
        with tempfile.TemporaryDirectory() as tmp:
            source, archives = self._repack(tmp, ['{H1} *..\\FG-01.BIN'])
            self.assertTrue(repack.verify_part_hashes(source, archives))

    def test_part_missing_from_manifest_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            source, archives = self._repack(tmp, ['{h1} *fg-01.bin'],
                                            names=('fg-01.bin', 'fg-02.bin'))
            with self.assertRaises(SystemExit) as ctx:
                repack.verify_part_hashes(source, archives)
            self.assertIn('fg-02.bin', str(ctx.exception))
            self.assertNotIn('fg-01.bin', str(ctx.exception))

    def test_no_manifest_returns_false(self):
        with tempfile.TemporaryDirectory() as tmp:
            source, archives = self._repack(tmp, None)
            self.assertIsNone(repack.read_part_hashes(source))
            self.assertFalse(repack.verify_part_hashes(source, archives))

    def test_manifest_with_bom_is_read(self):
        with tempfile.TemporaryDirectory() as tmp:
            source, archives = self._repack(tmp, ['{h1} *fg-01.bin'])
            manifest = source / 'MD5' / 'fitgirl-bins.md5'
            manifest.write_bytes(b'\xef\xbb\xbf' + manifest.read_bytes().split(b'\r\n', 1)[1])
            self.assertTrue(repack.verify_part_hashes(source, archives))

    def test_unreadable_manifest_is_rejected_not_ignored(self):
        with tempfile.TemporaryDirectory() as tmp:
            source, archives = self._repack(tmp, None)
            (source / 'MD5' / 'fitgirl-bins.md5').write_text(
                '00000000000000000000000000000000 *fg-01.bin\r\n', encoding='utf-16')
            with self.assertRaises(SystemExit) as ctx:
                repack.verify_part_hashes(source, archives)
            self.assertIn('fitgirl-bins.md5', str(ctx.exception))

    def test_listed_part_missing_from_disk_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            source, archives = self._repack(tmp, ['{h1} *fg-01.bin',
                                                  '00000000000000000000000000000000 *fg-02.bin'])
            with self.assertRaises(SystemExit) as ctx:
                repack.verify_part_hashes(source, archives)
            self.assertIn('fg-02.bin', str(ctx.exception))

    def test_listed_part_missing_from_disk_is_fine_when_allowed(self):
        with tempfile.TemporaryDirectory() as tmp:
            source, archives = self._repack(tmp, ['{h1} *fg-01.bin',
                                                  '00000000000000000000000000000000 *fg-optional-bonus.bin'])
            self.assertTrue(repack.verify_part_hashes(
                source, archives, allowed_missing=lambda name: 'optional' in name))


class PeakSpaceTests(unittest.TestCase):
    def test_peak_is_reached_on_the_first_large_part(self):
        parts = [(77_715_231_585, 123_931_201_024), (50_609_433_875, 62_217_061_888),
                 (21_765_791_855, 28_543_454_672), (7_749_438_278, 8_832_481_776),
                 (431_912_933, 640_793_419), (2_307_025, 11_604_229)]
        self.assertEqual(repack.peak_extra_bytes(parts), 123_931_201_024)

    def test_peak_can_fall_on_a_later_part(self):
        self.assertEqual(repack.peak_extra_bytes([(10, 12), (10, 50)]), 52)

    def test_peak_of_no_parts_is_zero(self):
        self.assertEqual(repack.peak_extra_bytes([]), 0)


class DeleteArchivesTests(unittest.TestCase):
    """Extractor.run with decoding faked: each block's files are written at their listed size."""

    def _run(self, tmp, delete, hashes=True, short=(), skip=None, blocks=None, unlink_error=False,
             marker=None):
        from unittest import mock
        root = Path(tmp)
        src = root / 'src'
        src.mkdir()
        names = ['fg-01.bin', 'fg-02.bin']
        for name in names:
            (src / name).write_bytes(b'part')
        (src / 'setup.exe').write_bytes(b'setup')
        if marker is not None:
            (src / repack.DELETED_MARKER).write_text(marker)
        self.marker_at_unlink = {}
        blocks = blocks or {
            'fg-01.bin': [{'method': 'storing', 'offset': 0, 'compsize': 10,
                           'files': [{'path': 'data/one.dat', 'size': 5, 'dir': False}]}],
            'fg-02.bin': [{'method': 'storing', 'offset': 0, 'compsize': 10,
                           'files': [{'path': 'two.dat', 'size': 7, 'dir': False}]}],
        }
        ex = extract.Extractor(src, root / 'work', root / 'out', delete_archives=delete)
        self.ex, self.src = ex, src
        self.present_during = {}
        self.hashed = None

        def fake_prepare():
            ex.unpack = root / 'unpack'
            ex.unpack.mkdir(exist_ok=True)
            ex.ini = {}

        def fake_block(archive, block, label, *args, **kwargs):
            self.present_during[archive.name] = sorted(p.name for p in src.glob('*.bin'))
            for f in block['files']:
                if f['dir']:
                    continue
                dest = ex.out / f['path']
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(b'x' * (f['size'] - (1 if f['path'] in short else 0)))

        def fake_hashes(source, archives, progress=None, allowed_missing=None):
            self.hashed = [Path(a).name for a in archives]
            if isinstance(hashes, BaseException):
                raise hashes
            return hashes

        real_unlink = Path.unlink

        def fake_unlink(path, *args, **kwargs):
            if path.suffix == '.bin':
                note = path.parent / repack.DELETED_MARKER
                self.marker_at_unlink[path.name] = note.read_text() if note.exists() else None
            if unlink_error and path.suffix == '.bin':
                raise PermissionError('locked')
            return real_unlink(path, *args, **kwargs)

        with mock.patch.object(ex, 'prepare', side_effect=fake_prepare), \
             mock.patch.object(ex, 'shutdown'), \
             mock.patch.object(ex, 'extract_block', side_effect=fake_block) as block_mock, \
             mock.patch.object(extract.repack, 'find_archives',
                               side_effect=lambda source: sorted(Path(source).glob('*.bin'))), \
             mock.patch.object(extract.repack, 'map_archive',
                               side_effect=lambda archive: blocks[Path(archive).name]), \
             mock.patch.object(extract.repack, 'verify_part_hashes', side_effect=fake_hashes), \
             mock.patch.object(Path, 'unlink', fake_unlink):
            self.block_mock = block_mock
            ex.run(skip=skip)
        return ex

    def _bins(self):
        return sorted(p.name for p in self.src.glob('*.bin'))

    def test_parts_are_kept_without_the_flag(self):
        with tempfile.TemporaryDirectory() as tmp:
            ex = self._run(tmp, delete=False)
            self.assertEqual(self._bins(), ['fg-01.bin', 'fg-02.bin'])
            self.assertIsNone(self.hashed)
            self.assertEqual(ex.deleted, [])

    def test_parts_are_deleted_one_by_one(self):
        with tempfile.TemporaryDirectory() as tmp:
            ex = self._run(tmp, delete=True)
            self.assertEqual(self.present_during['fg-01.bin'], ['fg-01.bin', 'fg-02.bin'])
            self.assertEqual(self.present_during['fg-02.bin'], ['fg-02.bin'])
            self.assertEqual(self._bins(), [])
            self.assertTrue((self.src / 'setup.exe').is_file())
            self.assertEqual(ex.deleted, ['fg-01.bin', 'fg-02.bin'])
            self.assertEqual((ex.out / 'data/one.dat').stat().st_size, 5)

    def test_bad_hash_deletes_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(SystemExit):
                self._run(tmp, delete=True, hashes=SystemExit('fg-01.bin (MD5 mismatch)'))
            self.block_mock.assert_not_called()
            self.assertEqual(self._bins(), ['fg-01.bin', 'fg-02.bin'])

    def test_part_is_kept_when_its_output_is_short(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(SystemExit):
                self._run(tmp, delete=True, short=('data/one.dat',))
            self.assertEqual(self._bins(), ['fg-01.bin', 'fg-02.bin'])

    def test_skipped_part_is_not_hashed_or_deleted(self):
        with tempfile.TemporaryDirectory() as tmp:
            ex = self._run(tmp, delete=True, skip=['fg-02.bin'])
            self.assertEqual(self.hashed, ['fg-01.bin'])
            self.assertEqual(self._bins(), ['fg-02.bin'])
            self.assertEqual(ex.deleted, ['fg-01.bin'])

    def test_missing_manifest_still_deletes(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._run(tmp, delete=True, hashes=False)
            self.assertEqual(self._bins(), [])

    def test_delete_failure_is_not_fatal(self):
        with tempfile.TemporaryDirectory() as tmp:
            ex = self._run(tmp, delete=True, unlink_error=True)
            self.assertEqual(self._bins(), ['fg-01.bin', 'fg-02.bin'])
            self.assertEqual(ex.deleted, [])

    def test_empty_archive_is_deleted(self):
        with tempfile.TemporaryDirectory() as tmp:
            blocks = {
                'fg-01.bin': [{'method': 'storing', 'offset': 0, 'compsize': 0,
                               'files': [{'path': 'emptydir', 'size': 0, 'dir': True}]}],
                'fg-02.bin': [{'method': 'storing', 'offset': 0, 'compsize': 10,
                               'files': [{'path': 'two.dat', 'size': 7, 'dir': False}]}],
            }
            ex = self._run(tmp, delete=True, blocks=blocks)
            self.assertEqual(self._bins(), [])
            self.assertTrue((ex.out / 'emptydir').is_dir())


    def test_marker_is_written_before_the_first_part_is_deleted(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._run(tmp, delete=True)
            self.assertEqual(self.marker_at_unlink['fg-01.bin'].split(), ['fg-01.bin'])
            self.assertEqual(self.marker_at_unlink['fg-02.bin'].split(), ['fg-01.bin', 'fg-02.bin'])
            self.assertTrue((self.src / repack.DELETED_MARKER).is_file())

    def test_no_marker_without_the_flag(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._run(tmp, delete=False)
            self.assertFalse((self.src / repack.DELETED_MARKER).exists())

    def test_run_refuses_a_repack_with_deleted_parts(self):
        for delete in (True, False):
            with tempfile.TemporaryDirectory() as tmp:
                with self.assertRaises(SystemExit) as caught:
                    self._run(tmp, delete=delete, hashes=False, marker='fg-03.bin\n')
                self.assertIn('fg-03.bin', str(caught.exception))
                self.block_mock.assert_not_called()
                self.assertEqual(self._bins(), ['fg-01.bin', 'fg-02.bin'])

    def test_run_accepts_a_marker_whose_parts_are_back(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._run(tmp, delete=False, marker='fg-01.bin\n')
            self.assertEqual(self.block_mock.call_count, 2)


class DeletedMarkerTests(unittest.TestCase):
    def test_no_marker_means_nothing_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(repack.missing_deleted_parts(tmp), [])

    def test_recorded_part_that_is_gone_is_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp)
            (src / 'fg-02.bin').write_bytes(b'x')
            repack.record_deleted_part(src, 'fg-01.bin')
            repack.record_deleted_part(src, 'fg-02.bin')
            self.assertEqual(repack.missing_deleted_parts(src), ['fg-01.bin'])

    def test_recording_the_same_part_twice_lists_it_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            repack.record_deleted_part(tmp, 'fg-01.bin')
            repack.record_deleted_part(tmp, 'fg-01.bin')
            self.assertEqual((Path(tmp) / repack.DELETED_MARKER).read_text().split(), ['fg-01.bin'])

    def test_failed_marker_replace_keeps_previous_contents(self):
        from unittest import mock
        with tempfile.TemporaryDirectory() as tmp:
            repack.record_deleted_part(tmp, 'fg-01.bin')
            with mock.patch.object(repack.os, 'replace', side_effect=OSError('disk full')):
                with self.assertRaises(OSError):
                    repack.record_deleted_part(tmp, 'fg-02.bin')
            marker = Path(tmp) / repack.DELETED_MARKER
            self.assertEqual(marker.read_text().split(), ['fg-01.bin'])
            self.assertFalse((Path(tmp) / (repack.DELETED_MARKER + '.tmp')).exists())

    def test_marker_is_a_hidden_file(self):
        self.assertTrue(repack.DELETED_MARKER.startswith('.'))


if __name__ == '__main__':
    unittest.main()
