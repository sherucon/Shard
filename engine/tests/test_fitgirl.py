import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from porter import fitgirl  # noqa: E402
import shard_engine  # noqa: E402


class FitGirlPostprocessTests(unittest.TestCase):
    def test_finds_build_and_mover_scripts_in_order(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            (out / 'work' / 'work').mkdir(parents=True)
            (out / 'mover').mkdir()
            (out / 'work' / 'work' / 'build02.bat').write_text('')
            (out / 'work' / 'work' / 'build01.bat').write_text('')
            (out / 'mover' / 'mover.bat').write_text('')
            builds, movers = fitgirl.find_postprocess_scripts(out)
            self.assertEqual([p.name for p in builds], ['build01.bat', 'build02.bat'])
            self.assertEqual([p.name for p in movers], ['mover.bat'])

    def test_prepare_script_rewrites_placeholder_and_drops_network_lines(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            tools = out / 'work' / 'work'
            tools.mkdir(parents=True)
            (tools / 'countdown.exe').write_bytes(b'')
            script = tools / 'build01.bat'
            script.write_text(
                'md "x64\\dlcpacks\\mp001"\r\n'
                '"fitgirl2-path\\work\\countdown.exe" 1\r\n'
                '"fitgirl2-path\\work\\run.exe" " " http://example.com "file" 0\r\n'
                '"fitgirl2-path\\work\\x.exe" -f a b c\r\n'
            )
            patched, dropped = fitgirl.prepare_script(script.read_text(), out, script)
            self.assertEqual(len(dropped), 2)
            self.assertNotIn('fitgirl2-path', patched)
            self.assertNotIn('http://', patched)
            expected = 'Z:' + str(out.resolve()).replace('/', '\\') + '\\work\\work\\x.exe'
            self.assertIn(expected, patched)
            self.assertIn('md "x64\\dlcpacks\\mp001"', patched)

    def test_forbidden_command_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            tools = out / 'work' / 'work'
            tools.mkdir(parents=True)
            script = tools / 'build01.bat'
            script.write_text('format c:\r\n')
            with self.assertRaises(RuntimeError):
                prepare = fitgirl.prepare_script(script.read_text(), out, script)
                self.fail(f'expected rejection, got {prepare}')

    def test_run_exe_line_is_rewritten_to_sanitized_command_list(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / 'game'
            tools = out / 'work' / 'work'
            temp = out / 'temp' / '01'
            tools.mkdir(parents=True)
            temp.mkdir(parents=True)
            (temp / 'chunk.fgr').write_bytes(b'x')
            (temp / 'chunk.x').write_bytes(b'x')
            (tools / 'run.exe').write_bytes(b'')
            lines = '\n'.join(
                f'cmd /c ""fitgirl2-path\\work\\fgpack.exe" chunk.fgr chunk.fgr_&&'
                f'"fitgirl2-path\\work\\x.exe" -f -d -s chunk.fgr_ chunk.x chunk.fga"'
                for _ in range(64)
            )
            (tools / 'fitgirl02.txt').write_text(lines)
            script = tools / 'build02.bat'
            text = ('"fitgirl2-path\\work\\run.exe" " " http://bit.ly/fitgirl-repacks-new-list '
                    '"fitgirl2-path\\work\\fitgirl02.txt" 0\r\n'
                    'del "fitgirl2-path\\work\\fitgirl02.txt"\r\n')
            work = Path(tmp) / 'engine-work'
            patched, dropped, cwd = fitgirl.prepare_build_script(text, out, script, work=work)
            self.assertEqual(cwd.resolve(), temp.resolve())
            self.assertNotIn('fitgirl2-path', patched)
            self.assertNotIn('fitgirl02.txt" 0', patched)
            import re
            m = re.search(r'"\s+(\d+)\s*$', patched, re.M)
            self.assertTrue(m and int(m.group(1)) > 1)
            staged = list((work / 'scripts' / 'cmdlists').glob('*.txt'))
            self.assertEqual(len(staged), 1)
            self.assertNotIn('fitgirl2-path', staged[0].read_text())
            self.assertTrue(all('run.exe' not in line for line in dropped))

    def test_command_list_inputs_in_subfolder_are_resolved_from_script_cwd(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / 'game'
            tools = out / 'work' / 'work'
            data = out / 'Data'
            (data / 'm').mkdir(parents=True)
            tools.mkdir(parents=True)
            (tools / 'run.exe').write_bytes(b'')
            (data / 'm' / '01.fgpack').write_bytes(b'x')
            (tools / 'fitgirl01.txt').write_text(
                'cmd /c ""fitgirl2-path\\work\\x.exe" m\\01.fgpack m\\01.fga"\n')
            script = tools / 'build01.bat'
            text = ('"fitgirl2-path\\work\\run.exe" " " http://bit.ly/fitgirl '
                    '"fitgirl2-path\\work\\fitgirl01.txt" 0\r\n')
            work = Path(tmp) / 'work'
            patched, dropped, cwd = fitgirl.prepare_build_script(
                text, out, script, work=work, base_cwd=data)
            self.assertEqual(cwd.resolve(), data.resolve())
            self.assertNotIn('skipped fitgirl01.txt', patched)
            self.assertFalse(any('skipped fitgirl01.txt' in d for d in dropped))

    def test_skips_command_list_when_inputs_are_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            tools = out / 'work' / 'work'
            tools.mkdir(parents=True)
            (tools / 'run.exe').write_bytes(b'')
            (tools / 'fitgirl01.txt').write_text(
                'cmd /c ""fitgirl2-path\\work\\x.exe" missing.fgr missing.fga"\n')
            script = tools / 'build01.bat'
            text = ('"fitgirl2-path\\work\\run.exe" " " http://bit.ly/fitgirl-repacks-new-list '
                    '"fitgirl2-path\\work\\fitgirl01.txt" 0\r\n')
            patched, dropped = fitgirl.prepare_script(text, out, script)
            self.assertNotIn('run.exe', patched)
            self.assertIn('skipped fitgirl01.txt', patched)

    def test_wait_loop_for_missing_file_is_skipped_not_hung(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            tools = out / 'work' / 'work'
            tools.mkdir(parents=True)
            script = tools / 'build01.bat'
            text = (
                ':wait_optional\r\n'
                'if not exist optional.bin goto wait_optional\r\n'
                'x.exe optional.bin out.bin\r\n'
                ':next_step\r\n'
                'echo next\r\n'
            )
            patched, dropped = fitgirl.prepare_script(text, out, script)
            self.assertIn('goto :next_step', patched)
            self.assertTrue(any('wait loop skipped' in d for d in dropped))

    def test_wait_loop_for_present_file_passes_through(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            tools = out / 'work' / 'work'
            tools.mkdir(parents=True)
            (out / 'present.bin').write_bytes(b'x')
            script = tools / 'build01.bat'
            text = (
                ':wait_present\r\n'
                'if not exist present.bin goto wait_present\r\n'
                'x.exe present.bin out.bin\r\n'
            )
            patched, _ = fitgirl.prepare_script(text, out, script)
            self.assertIn('input present: present.bin', patched)
            self.assertIn('x.exe present.bin out.bin', patched)


class FitGirlBuilderAndVerifyTests(unittest.TestCase):
    def test_parse_pck_map(self):
        import struct
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / '01.pck.map'
            p.write_bytes(struct.pack('<I', 2)
                          + b'01\\01_a.fga\0' + struct.pack('<Q', 1000)
                          + b'01\\01_b.fga\0' + struct.pack('<Q', 2000))
            entries = fitgirl.parse_pck_map(p)
            self.assertEqual(entries, [('01/01_a.fga', 1000), ('01/01_b.fga', 2000)])

    def test_verify_skips_optional_top_level_directory(self):
        import hashlib
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            out = root / 'game'
            (out / 'DE').mkdir(parents=True)
            (out / '_Redist').mkdir()
            data = b'hello'
            (out / 'DE' / 'file.bin').write_bytes(data)
            good = hashlib.md5(data).hexdigest()
            (out / '_Redist' / 'fitgirl.md5').write_text(
                f'{good} *..\\DE\\file.bin\n'
                '00000000000000000000000000000000 *..\\LE\\optional.bin\n')
            source = root / 'repack'
            source.mkdir()
            (source / 'fg-01.bin').write_bytes(b'')
            work = root / 'work'
            work.mkdir()
            from unittest import mock

            def fake_map(archive):
                return [{'files': [{'path': 'DE/file.bin'}]}]

            with mock.patch.object(fitgirl.repack, 'find_archives', return_value=[source / 'fg-01.bin']), \
                 mock.patch.object(fitgirl.repack, 'map_archive', side_effect=fake_map):
                verified = fitgirl.verify_fitgirl_files(out, source, [], None, work,
                                                       lambda m: None)
            self.assertEqual(verified, 1)

    def test_verify_reports_md5_mismatch(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            out = root / 'game'
            (out / '_Redist').mkdir(parents=True)
            (out / 'file.bin').write_bytes(b'actual')
            (out / '_Redist' / 'fitgirl.md5').write_text(
                '00000000000000000000000000000000 *..\\file.bin\n')
            work = root / 'work'
            work.mkdir()
            with self.assertRaises(RuntimeError) as ctx:
                fitgirl.verify_fitgirl_files(out, None, None, None, work, lambda m: None)
            self.assertIn('file.bin', str(ctx.exception))

    def test_verify_restores_shared_file_from_matching_duplicate(self):
        import hashlib
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            out = root / 'game'
            (out / '_Redist').mkdir(parents=True)
            data = b'shared game data'
            (out / 'Animation.bix').write_bytes(data)
            good = hashlib.md5(data).hexdigest()
            (out / '_Redist' / 'fitgirl.md5').write_text(
                f'{good} *..\\DE\\Animation.bix\n')
            work = root / 'work'
            work.mkdir()
            verified = fitgirl.verify_fitgirl_files(out, None, None, None, work, lambda m: None)
            self.assertEqual(verified, 1)
            self.assertEqual((out / 'DE' / 'Animation.bix').read_bytes(), data)
            self.assertFalse((out / 'Animation.bix').exists())

    def test_verify_relocates_root_archives_under_game_prefix(self):
        import hashlib
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            out = root / 'install'
            (out / '_Redist').mkdir(parents=True)
            (out / 'game').mkdir()
            (out / 'Data').mkdir()
            files = {
                'anim.rpf': b'animation data',
                'data/ttdb/a.ttpf': b'texture data',
                'Data/runners.json': b'{}',
                'AmericasLauncher.exe': b'launcher',
            }
            lines = []
            for rel, data in files.items():
                p = out / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(data)
                target = 'game/' + rel if rel.startswith(('anim.rpf', 'data/')) else rel
                lines.append(f'{hashlib.md5(data).hexdigest()} *..\\{target.replace("/", "\\\\")}')
            (out / '_Redist' / 'fitgirl.md5').write_text('\n'.join(lines) + '\n')
            work = root / 'work'
            work.mkdir()
            verified = fitgirl.verify_fitgirl_files(out, None, None, None, work, lambda m: None)
            self.assertEqual(verified, 4)
            self.assertFalse((out / 'anim.rpf').exists())
            self.assertEqual((out / 'game' / 'anim.rpf').read_bytes(), files['anim.rpf'])
            self.assertEqual((out / 'game' / 'data' / 'ttdb' / 'a.ttpf').read_bytes(),
                             files['data/ttdb/a.ttpf'])
            self.assertFalse((out / 'data' / 'ttdb').exists())
            self.assertTrue((out / 'Data' / 'runners.json').exists())
            self.assertTrue((out / 'AmericasLauncher.exe').exists())

    def test_find_game_executable_skips_helpers(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            (out / 'DE').mkdir()
            (out / '_Redist').mkdir()
            (out / 'Installers').mkdir()
            (out / 'DE' / 'game.exe').write_bytes(b'x' * 100)
            (out / 'DE' / 'Language Selector.exe').write_bytes(b'x' * 5000)
            (out / '_Redist' / 'dxwebsetup.exe').write_bytes(b'x' * 5000)
            (out / 'Installers' / 'helper.exe').write_bytes(b'x' * 5000)
            self.assertEqual(fitgirl.find_game_executable(out), 'DE/game.exe')
            (out / 'Minecraft.Windows.exe').write_bytes(b'x' * 10000)
            self.assertEqual(fitgirl.find_game_executable(out), 'Minecraft.Windows.exe')

    def test_required_tops_uses_given_file_list_without_reading_archives(self):
        from unittest import mock
        boom = AssertionError('archives must not be read')
        with mock.patch.object(fitgirl.repack, 'find_archives', side_effect=boom), \
             mock.patch.object(fitgirl.repack, 'map_archive', side_effect=boom):
            tops = fitgirl._required_tops(Path('gone'), [],
                                          archive_files={'DE/file.bin', 'movies.rpf'})
        self.assertEqual(tops, {'de', 'movies.rpf'})


class ShardEngineHelpersTests(unittest.TestCase):
    def test_clean_game_name_strips_repack_tag(self):
        self.assertEqual(
            shard_engine.clean_game_name('Red Dead Redemption 2 [FitGirl Repack]'),
            'Red Dead Redemption 2',
        )
        self.assertEqual(shard_engine.clean_game_name('Game Name (FitGirl Repack)'), 'Game Name')

    def test_read_part_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp)
            (source / 'MD5').mkdir()
            (source / 'MD5' / 'fitgirl-bins.md5').write_text(
                '; If you miss selective download files - that\'s OK\r\n'
                'abc *fg-01.bin\r\n'
                'def *fg-optional-limited-edition.bin\r\n'
                'ghi *fg-selective-french.bin\r\n'
            )
            name, parts = shard_engine.read_part_manifest(source)
            self.assertEqual(name, 'fitgirl-bins.md5')
            self.assertEqual(parts, ['fg-01.bin', 'fg-optional-limited-edition.bin', 'fg-selective-french.bin'])
            self.assertFalse(shard_engine.is_optional_part(parts[0]))
            self.assertTrue(shard_engine.is_optional_part(parts[1]))
            self.assertTrue(shard_engine.is_optional_part(parts[2]))



class ProbeDeletedPartsTests(unittest.TestCase):
    def test_probe_rejects_a_repack_with_deleted_parts(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / 'src'
            src.mkdir()
            (src / 'setup.exe').write_bytes(b'setup')
            (src / '.shard_parts_deleted').write_text('fg-01.bin\n')
            result = shard_engine.probe(src, Path(tmp) / 'work')
            self.assertFalse(result['ok'])
            self.assertEqual(result['deleted_parts_missing'], ['fg-01.bin'])
            self.assertIn('fg-01.bin', result['errors'][0])
            self.assertIn('deleted', result['errors'][0])

    def test_probe_ignores_a_marker_whose_parts_are_back(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / 'src'
            src.mkdir()
            (src / 'setup.exe').write_bytes(b'setup')
            (src / 'fg-01.bin').write_bytes(b'not an archive')
            (src / '.shard_parts_deleted').write_text('fg-01.bin\n')
            result = shard_engine.probe(src, Path(tmp) / 'work')
            self.assertEqual(result['deleted_parts_missing'], [])
            self.assertNotIn('deleted', result['errors'][0])


if __name__ == '__main__':
    unittest.main()
