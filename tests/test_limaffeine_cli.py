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
            self.assertTrue(menu.call_args.kwargs['branded'])
            self.assertIn('Ботов вне архива: 0',menu.call_args.kwargs['summary'])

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
    def screen(self,height=30,width=100,keys=()):
        scr=mock.Mock();scr.getmaxyx.return_value=(height,width)
        scr.get_wch.side_effect=keys
        return scr

    def attrs(self):
        return {name:i*256 for i,name in enumerate(('copper','light','muted','selected','tile','positive','negative','warning'),1)}

    def render(self,h,w,choices=('Создать бота','Выход'),idx=0,**kw):
        scr=self.screen(h,w);attrs=self.attrs()
        setup._brand_menu_screen(scr,'Limaffeine v'+RELEASE_VERSION,choices,idx,attrs,**kw)
        writes=[c.args for c in scr.addnstr.call_args_list]
        for y,x,text,n,attr in writes:
            self.assertTrue(0<=y<h and x+setup.text_width(text)<=w-1,(y,x,text,w))
        return writes

    def test_full_tile_and_header(self):
        a=self.attrs();writes=self.render(30,100)
        tile=[(y,text) for y,x,text,n,attr in writes if attr==a['tile']]
        self.assertEqual(len(tile),8)
        self.assertTrue(all(len(text)==22 for y,text in tile))
        self.assertEqual(tile[0],(1,' 512'.ljust(22)))
        self.assertEqual(tile[-1],(8,('    ['+RELEASE_VERSION+']').ljust(22)))
        self.assertTrue(any(y==3 and x==27 and text=='Limaffeine' for y,x,text,n,attr in writes))
        self.assertTrue(any(y==4 and text==setup.TAGLINE_SHORT for y,x,text,n,attr in writes))
        self.assertTrue(any(y==10 and text.startswith('❯ Создать бота') and attr==a['selected'] for y,x,text,n,attr in writes))

    def test_adaptive_sizes(self):
        for h,w,expected in [(22,72,8),(22,79,8),(30,71,3),(21,100,3),(12,40,3),(12,39,0),(11,100,0),(4,24,0)]:
            with self.subTest(h=h,w=w):
                writes=self.render(h,w)
                self.assertEqual(sum(attr==self.attrs()['tile'] for y,x,text,n,attr in writes),expected)
                self.assertTrue(any(text.startswith('❯ ') for y,x,text,n,attr in writes))
        for width,line in [(72,setup.ENGINE_LINE_SHORT),(79,setup.ENGINE_LINE)]:
            self.assertTrue(any(text==line for y,x,text,n,attr in self.render(22,width)))

    def test_selected_tail_and_preview(self):
        choices=['bot '+str(n) for n in range(30)]+['Выход']
        for h,w in [(8,24),(22,72),(12,40)]:
            writes=self.render(h,w,choices,30)
            self.assertTrue(any(text.strip()=='❯ Выход' and attr==self.attrs()['selected'] for y,x,text,n,attr in writes))
        writes=self.render(12,60,['OK','Back'],1,branded=False,body=['preview '+str(i) for i in range(20)],body_scroll=5)
        self.assertTrue(any(text=='preview 5' for y,x,text,n,attr in writes))
        self.assertTrue(any(text.strip()=='❯ Back' for y,x,text,n,attr in writes))

    def test_summary_panel_only_when_room(self):
        summary=['Ботов вне архива: 1','Telegram: РАБОТАЕТ']
        self.assertTrue(any('Ботов вне архива: 1'==t for y,x,t,n,a in self.render(30,120,summary=summary)))
        self.assertFalse(any('Ботов вне архива: 1'==t for y,x,t,n,a in self.render(30,72,summary=summary)))

    def test_navigation_wrap_and_escape(self):
        for keys,expected in [([curses.KEY_UP,'\n'],2),([curses.KEY_DOWN,'\n'],1),(['\x1b'],None)]:
            with self.subTest(keys=keys),mock.patch.object(setup,'_brand_attributes',return_value=self.attrs()):
                self.assertEqual(setup.menu(self.screen(keys=keys),'Limaffeine',['one','two','three'],branded=True),expected)

    def test_no_color_and_palette_failure(self):
        with mock.patch.dict(setup.os.environ,{'NO_COLOR':''}),mock.patch.object(curses,'start_color') as start:
            self.assertEqual(setup._brand_attributes()['tile'],curses.A_REVERSE);start.assert_not_called()
        with mock.patch.dict(setup.os.environ,{},clear=True),mock.patch.object(curses,'has_colors',return_value=True),mock.patch.object(curses,'start_color',side_effect=curses.error):
            self.assertEqual(setup._brand_attributes()['selected'],curses.A_REVERSE)

    def test_palette_256_8_and_limited_pairs(self):
        for count,pairs in [(256,64),(8,64),(256,3)]:
            with self.subTest(count=count,pairs=pairs),mock.patch.dict(setup.os.environ,{},clear=True),mock.patch.object(curses,'has_colors',return_value=True),mock.patch.object(curses,'start_color'),mock.patch.object(curses,'use_default_colors'),mock.patch.object(curses,'COLORS',count,create=True),mock.patch.object(curses,'COLOR_PAIRS',pairs,create=True),mock.patch.object(curses,'color_pair',side_effect=lambda n:n*256),mock.patch.object(curses,'init_pair') as init:
                attrs=setup._brand_attributes()
                self.assertEqual(len(init.call_args_list),min(8,pairs-1))
                if count==256 and pairs>=9:
                    self.assertEqual([c.args for c in init.call_args_list],[(1,180,-1),(2,254,-1),(3,246,-1),(4,255,22),(5,234,180),(6,77,-1),(7,167,-1),(8,214,-1)])
                if pairs==3:self.assertEqual(attrs['tile'],curses.A_REVERSE)
                if count==8:self.assertTrue(attrs['tile'] & curses.A_REVERSE)

    def test_submenu_uses_same_renderer(self):
        scr=self.screen(keys=['\n'])
        with mock.patch.object(setup,'_brand_attributes',return_value=self.attrs()):
            self.assertEqual(setup.menu(scr,'Account',['Exit']),0)
        self.assertTrue(any(c.args[2].strip()=='❯ Exit' and c.args[4]==self.attrs()['selected'] for c in scr.addnstr.call_args_list))

if __name__=='__main__': unittest.main()
