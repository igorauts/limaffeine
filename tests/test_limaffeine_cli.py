"""CLI contract: offline fixtures only; no real account or systemd calls."""
import curses
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import limaffeine_paths as paths
import okxbot as manager
import okx_setup as setup
from okx_manager_version import RELEASE_VERSION
from okx_version import ENGINE_VERSION

ROOT = Path(__file__).resolve().parents[1]
LAUNCHER = ROOT / 'deploy/limaffeine-cli'

class CLIContract(unittest.TestCase):
    def run_manager(self, *args):
        return subprocess.run([sys.executable, '-B', '-E', '-s', str(ROOT/'okxbot.py'), *args],
                              stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=10)

    def test_help_version_and_non_tty_default(self):
        for args in (('--help',), ()):
            p = self.run_manager(*args)
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertIn('usage: lm ', p.stdout)
            self.assertIn('Limaffeine', p.stdout)
            self.assertIn('panic-all', p.stdout)
            self.assertNotIn('okxbot.py', p.stdout)
        p = self.run_manager('--version')
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(p.stdout.strip(), f'Limaffeine {RELEASE_VERSION} (engine {ENGINE_VERSION})')

    def test_subcommand_help_and_invalid_arguments(self):
        p = self.run_manager('new', '--help')
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn(str(paths.ACCOUNT_ENV), p.stdout)
        self.assertIn('usage: lm new', p.stdout)
        self.assertEqual(self.run_manager('start').returncode, 2)
        self.assertEqual(self.run_manager('not-a-command').returncode, 2)

    def test_existing_command_dispatch(self):
        cases = [('new', 'cmd_new', [str(paths.ACCOUNT_ENV)]), ('list','cmd_list', []),
                 ('stats','cmd_stats',['test']), ('status','cmd_status',['test']),
                 ('show','cmd_show',['test']), ('start','cmd_start',['test']),
                 ('stop','cmd_stop',['test']), ('soft','cmd_stop',['test']),
                 ('pause','cmd_control',['test','PAUSE']), ('resume','cmd_control',['test','RUN']),
                 ('hard','cmd_control',['test','HARD']), ('panic','cmd_control',['test','PANIC']),
                 ('panic-all','cmd_panic_all',[]), ('account-reset','cmd_account_reset',[]),
                 ('account-status','cmd_account_status',[]), ('clone','cmd_clone',['test','copy']),
                 ('logs','cmd_logs',['test',True]), ('monitor','cmd_monitor',['test','burst','status']),
                 ('attach','cmd_attach',['test','/tmp/fixture','limaffeine-grid-test'])]
        for cmd, fn, expected in cases:
            with self.subTest(cmd=cmd), mock.patch.object(manager, fn) as dispatch:
                if cmd == 'logs': args=[cmd,'test','-f']
                elif cmd == 'attach': args=[cmd,'test','--path','/tmp/fixture','--service','limaffeine-grid-test']
                elif cmd == 'monitor': args=[cmd,'test','burst','status']
                elif cmd == 'clone': args=[cmd,'test','copy']
                elif cmd in ('new','list','panic-all','account-reset','account-status'): args=[cmd]
                else: args=[cmd,'test']
                manager.main(args)
                dispatch.assert_called_once_with(*expected)

    def test_interactive_entry_and_title(self):
        with mock.patch.object(manager.sys.stdin, 'isatty', return_value=True), mock.patch.object(manager,'interactive_main') as call:
            manager.main([])
            call.assert_called_once_with(str(paths.ACCOUNT_ENV))
        with mock.patch.object(manager,'display_registry',return_value=({},[])), \
             mock.patch.object(manager,'telegram_monitor_label',return_value='OFF'), \
             mock.patch.object(manager.curses,'wrapper',side_effect=lambda f:f(None)), \
             mock.patch.object(manager.wizard,'menu',return_value=None) as menu:
            manager.interactive_main(str(paths.ACCOUNT_ENV))
            self.assertEqual(menu.call_args.args[1], 'Limaffeine v'+RELEASE_VERSION)
            self.assertIn('Выход',menu.call_args.args[2])
            self.assertEqual(menu.call_args.kwargs, {'branded':True})

    def test_user_facing_lookup_hint(self):
        with mock.patch.object(manager,'load_registry',return_value={}):
            with self.assertRaisesRegex(ValueError, 'lm list'):
                manager.find_entry('nonexistent')

    def test_launcher_canonical_paths_and_pin(self):
        raw=LAUNCHER.read_text()
        self.assertIn('python='+str(paths.SHARED_VENV/'bin/python'),raw)
        self.assertIn('manager='+str(paths.SHARED_CODE/'okxbot.py'),raw)
        self.assertIn('exec "$python" -B -E -s "$manager" "$@"',raw)
        self.assertEqual(paths.CLI.name,'lm')
        self.assertEqual(paths.CLI_ALIAS.name,'limaffeine')
        self.assertIn('deploy/limaffeine-cli',json.loads((ROOT/'install_manifest.json').read_text())['deployment_sha256'])

    def test_both_launcher_names_forward_args_and_exit_without_shell_evaluation(self):
        # Only substitute the two fixed installation paths, never install globally.
        with tempfile.TemporaryDirectory() as td:
            d=Path(td); python=d/'python'; entry=d/'manager.py'
            python.write_text('#!'+sys.executable+'\nimport json,sys\nprint(json.dumps(sys.argv[1:]))\nsys.exit(37)\n');python.chmod(0o755)
            entry.write_text('# fixture\n')
            raw=LAUNCHER.read_text().replace(str(paths.SHARED_VENV/'bin/python'),str(python)).replace(str(paths.SHARED_CODE/'okxbot.py'),str(entry))
            for name in ('lm','limaffeine'):
                p=d/name;p.write_text(raw);p.chmod(0o755)
                args=['logs','a b;$(touch SHOULD_NOT_EXIST)','-f']
                proc=subprocess.run([str(p),*args],cwd=d,capture_output=True,text=True,timeout=10)
                self.assertEqual(proc.returncode,37,proc.stderr)
                self.assertEqual(json.loads(proc.stdout),['-B','-E','-s',str(entry),*args])
                self.assertFalse((d/'SHOULD_NOT_EXIST').exists())
            python.unlink()
            proc=subprocess.run([str(d/'lm'),'--version'],capture_output=True,text=True,timeout=10)
            self.assertEqual(proc.returncode,1)
            self.assertIn('missing or incomplete',proc.stderr)

class BrandedMenuContract(unittest.TestCase):
    def screen(self, height=24, width=80, keys=()):
        scr = mock.Mock()
        scr.getmaxyx.return_value = (height, width)
        scr.get_wch.side_effect = keys
        return scr

    def test_logo_title_and_selected_row(self):
        scr = self.screen()
        setup._brand_menu_screen(scr, 'Limaffeine v'+RELEASE_VERSION,
                                 ['Создать бота', 'Выход'], 0, (11, 12, 13))
        writes = [call.args for call in scr.addnstr.call_args_list]
        self.assertIn((1, 2, '┌──────┐', 76, 11), writes)
        self.assertIn((2, 2, '│  Lm  │  Limaffeine v'+RELEASE_VERSION, 76, 11), writes)
        self.assertIn((3, 2, '│      │  The Missing Element', 76, 11), writes)
        self.assertIn((6, 2, '❯ Создать бота', 76, 13), writes)
        scr.chgat.assert_called_once_with(6, 2, 76, 13)

    def test_compact_viewport_shows_selected_tail(self):
        scr = self.screen(8, 24)
        choices = ['bot '+str(n) for n in range(30)] + ['Выход']
        setup._brand_menu_screen(scr, 'Limaffeine v'+RELEASE_VERSION,
                                 choices, 30, (11, 12, 13))
        writes = [call.args for call in scr.addnstr.call_args_list]
        self.assertTrue(any('❯ Выход' == x[2] and x[4] == 13 for x in writes))
        self.assertTrue(all(0 <= x[0] < 8 and x[3] == 20 for x in writes))
        self.assertTrue(any('31/31' in x[2] for x in writes))

    def test_navigation_wrap_and_escape(self):
        for keys, expected in [([curses.KEY_UP, '\n'], 2),
                               ([curses.KEY_DOWN, '\n'], 1),
                               (['\x1b'], None)]:
            with self.subTest(keys=keys), mock.patch.object(setup, '_brand_attributes', return_value=(1,2,3)):
                self.assertEqual(setup.menu(self.screen(keys=keys), 'Limaffeine',
                                            ['one','two','three'], branded=True), expected)

    def test_no_color_and_palette_failure(self):
        expected = (curses.A_BOLD, curses.A_DIM, curses.A_REVERSE)
        with mock.patch.dict(setup.os.environ, {'NO_COLOR':'1'}), \
             mock.patch.object(curses, 'start_color') as start:
            self.assertEqual(setup._brand_attributes(), expected)
            start.assert_not_called()
        with mock.patch.dict(setup.os.environ, {}, clear=True), \
             mock.patch.object(curses, 'has_colors', return_value=True), \
             mock.patch.object(curses, 'start_color', side_effect=curses.error):
            self.assertEqual(setup._brand_attributes(), expected)

    def test_256_and_8_color_terminal(self):
        for count, expected in [(256, [(5,180,-1),(6,246,-1),(7,255,22)]),
                                (8, [(5,curses.COLOR_YELLOW,-1),(6,curses.COLOR_WHITE,-1),
                                     (7,curses.COLOR_BLACK,curses.COLOR_GREEN)])]:
            with self.subTest(colors=count), mock.patch.dict(setup.os.environ, {}, clear=True), \
                 mock.patch.object(curses, 'has_colors', return_value=True), \
                 mock.patch.object(curses, 'start_color'), mock.patch.object(curses, 'use_default_colors'), \
                 mock.patch.object(curses, 'COLORS', count, create=True), \
                 mock.patch.object(curses, 'COLOR_PAIRS', 8, create=True), \
                 mock.patch.object(curses, 'color_pair', side_effect=lambda n:n*256), \
                 mock.patch.object(curses, 'init_pair') as init:
                setup._brand_attributes()
                self.assertEqual([c.args for c in init.call_args_list], expected)

    def test_existing_menu_keeps_original_renderer(self):
        scr=self.screen(keys=['\n'])
        with mock.patch.object(setup, 'screen') as old, mock.patch.object(setup, '_brand_attributes') as brand:
            self.assertEqual(setup.menu(scr,'Account',['Exit']),0)
            old.assert_called_once()
            brand.assert_not_called()

if __name__=='__main__': unittest.main()
