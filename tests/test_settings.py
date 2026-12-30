import re
import subprocess
import tempfile
import unittest
import unittest.mock
from pathlib import Path

from editor import api, appearance, shortcuts
from editor import settings as settings_module
from editor.api import Context
from editor.worktrees import Worktrees
from editor.languages import language_of
from editor.settings import SETTINGS_FILE, load_settings, merge


class SettingsTest(unittest.TestCase):
    def test_the_defaults_load_alone(self):
        settings = load_settings(SETTINGS_FILE, Path('/nonexistent/settings.user.toml'))
        self.assertEqual(settings.port, 8765)
        self.assertEqual(settings.agent_name, 'agent')
        shipped = {path.stem for path in (SETTINGS_FILE.parent / 'plugins').glob('*.py')}
        self.assertTrue(set(settings.plugins) <= shipped)
        listed = SETTINGS_FILE.read_text()
        self.assertEqual({name for name in shipped if f'"{name}"' not in listed}, set(), 'shipped plugins missing from settings.toml')

    def test_the_user_file_overrides_key_by_key_and_tables_merge(self):
        with tempfile.TemporaryDirectory() as folder:
            user = Path(folder) / 'settings.user.toml'
            user.write_text(f'root = "{folder}"\n[plugins]\nenabled = ["a"]\n[plugins.a]\nlevel = 2\n')
            settings = load_settings(SETTINGS_FILE, user)
        self.assertEqual(settings.root, Path(folder).resolve())
        self.assertEqual(settings.plugins, ('a',))
        self.assertEqual(settings.hook_timeout_sec, 10)
        self.assertEqual(settings.plugin_settings, {'a': {'level': 2}})
        self.assertEqual(merge({'t': {'x': 1, 'y': 2}, 'k': 1}, {'t': {'y': 3}}), {'t': {'x': 1, 'y': 3}, 'k': 1})

    def test_default_worktree_and_per_worktree_table_load(self):
        with tempfile.TemporaryDirectory() as folder:
            user = Path(folder) / 'settings.user.toml'
            user.write_text(f'root = "{folder}"\ndefault_worktree = "github.com/foo/bar"\n\n'
                            '[worktrees."github.com/foo/bar"]\nharness_cwd = "/x/y"\n')
            settings = load_settings(SETTINGS_FILE, user)
            self.assertEqual(settings.default_worktree, 'github.com/foo/bar')
            self.assertEqual(settings.worktree_settings, {'github.com/foo/bar': {'harness_cwd': '/x/y'}})
            empty = load_settings(SETTINGS_FILE, Path(folder) / 'nope.toml')
            self.assertEqual((empty.default_worktree, empty.worktree_settings), ('', {}))

    def test_scalar_and_worktree_table_read_live_and_written_key_by_key(self):
        with tempfile.TemporaryDirectory() as folder:
            user = Path(folder) / 'settings.user.toml'
            user.write_text('# mine\nport = 1\n\n[plugins]\nenabled = []\n')
            self.assertEqual(settings_module.read_scalar('nonexistent_key', 'x', user=user), 'x')  # unset anywhere: the default
            self.assertEqual(settings_module.read_scalar('default_worktree', 'x', user=user), '')   # the shipped default ""
            settings_module.write_scalar('default_worktree', 'a/b', user)
            settings_module.write_worktree_key('a/b', 'harness_cwd', '/p/q', user)
            settings_module.write_worktree_key('a/b', 'harness_cwd', '/p/q2', user)  # replaced, not duplicated
            settings_module.write_scalar('default_worktree', 'a/b', user)               # replaced in place
            self.assertEqual(user.read_text(), '# mine\nport = 1\n\ndefault_worktree = "a/b"\n\n[plugins]\nenabled = []\n\n[worktrees."a/b"]\nharness_cwd = "/p/q2"\n')
            self.assertEqual(settings_module.read_scalar('default_worktree', '', user=user), 'a/b')
            self.assertEqual(settings_module.read_worktree_table('a/b', user=user), {'harness_cwd': '/p/q2'})
            self.assertEqual(settings_module.read_worktree_table('other', user=user), {})



class ShortcutsTest(unittest.TestCase):
    def test_defaults_overrides_and_invalid_values(self):
        with tempfile.TemporaryDirectory() as folder:
            user = Path(folder) / 'settings.user.toml'
            user.write_text('[shortcuts]\nmode = "Ctrl+Shift+K"\nclose_tab = "Alt+Wat"\nllm_note = ""\nnope = "F1"\n')
            found = shortcuts.read(SETTINGS_FILE, user)
        self.assertEqual(found, {'mode': 'Ctrl+Shift+K', 'close_tab': '', 'cycle_tab': 'Ctrl+Shift+Y', 'llm_note': '', 'notes': 'Ctrl+Shift+H', 'ai': 'Ctrl+Shift+K', 'stage_close': 'Ctrl+Shift+A', 'term_wrap': 'Ctrl+Shift+U', 'editor_wrap': 'Ctrl+Shift+L', 'term_show': 'Ctrl+`', 'default_worktree': 'Ctrl+Shift+1', 'actions': 'Ctrl+Shift+E'})

    def test_defaults_avoid_chrome_reserved_and_reserved_is_detected(self):
        for action, combination in shortcuts.DEFAULTS.items():
            if combination:
                self.assertIsNone(shortcuts.chrome_reserved(combination), f'{action}: {combination}')
        self.assertIn('devtools', shortcuts.chrome_reserved('Ctrl+Shift+I'))
        self.assertIn('new tab', shortcuts.chrome_reserved('ctrl+t'))  # spelling does not matter
        self.assertIn('AltGr', shortcuts.chrome_reserved('Ctrl+Alt+M'))
        self.assertIn('window manager', shortcuts.chrome_reserved('Meta+M'))
        self.assertIsNone(shortcuts.chrome_reserved('Ctrl+Shift+M'))
        self.assertEqual(shortcuts.normalize('shift+ctrl+k'), 'Ctrl+Shift+K')

    def test_worktree_shortcuts_come_from_the_table_valid_ones_only(self):
        with tempfile.TemporaryDirectory() as folder:
            user = Path(folder) / 'settings.user.toml'
            user.write_text('[worktree_shortcuts]\n"Alt+1" = "main repo"\n"Alt+Wat" = "bad key"\n"Alt+P" = ""\n"Alt+N" = 5\n"Ctrl+Alt+D" = "other"\n')
            found = shortcuts.read_worktree_shortcuts(SETTINGS_FILE, user)
        self.assertEqual(found, {'Alt+1': 'main repo', 'Ctrl+Alt+D': 'other'})
        # the shipped settings.toml carries examples as comments only: no defaults
        self.assertEqual(shortcuts.read_worktree_shortcuts(SETTINGS_FILE, Path('/nonexistent/user.toml')), {})
        # and the API answers them beside the actions
        ctx = Context(settings=None, worktrees=Worktrees(None, 3, frozenset()))
        answer = api.get_shortcuts(ctx, {})
        self.assertIn('worktree_shortcuts', answer)
        self.assertEqual(set(answer['actions']), set(answer['shortcuts']))



class AppearanceChoicesTest(unittest.TestCase):
    def test_font_choices_are_exactly_the_vendored_fonts(self):
        css = (Path(__file__).resolve().parent.parent / 'static' / 'fonts.css').read_text(encoding='utf-8')
        vendored = sorted(set(re.findall(r'font-family: "([^"]+)"', css)))
        self.assertEqual(sorted(appearance.FONTS), vendored)  # no font offered that is not shipped

    def test_ludicrous_themes_are_the_defaults_and_other_choices_are_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            user = Path(folder) / 'settings.user.toml'
            values = appearance.read(SETTINGS_FILE, user)
            self.assertEqual((values['theme_light'], values['theme_dark'], values['panel_font']),
                             ('ludicrous-light', 'ludicrous', 'Selawik'))
            with self.assertRaises(ValueError):
                appearance.write({'skin': 'none'}, SETTINGS_FILE, user)
            with self.assertRaises(ValueError):
                appearance.write({'theme_dark': 'x"] body { display: none'}, SETTINGS_FILE, user)

    def test_window_scale_is_a_choice_defaulting_to_native(self):
        with tempfile.TemporaryDirectory() as folder:
            user = Path(folder) / 'settings.user.toml'
            self.assertEqual(appearance.read(SETTINGS_FILE, user)['window_scale'], 1)
            self.assertEqual(appearance.write({'window_scale': 1.5}, SETTINGS_FILE, user)['window_scale'], 1.5)
            self.assertEqual(appearance.read(SETTINGS_FILE, user)['window_scale'], 1.5)
            with self.assertRaises(ValueError):
                appearance.write({'window_scale': 1.3}, SETTINGS_FILE, user)  # not a choice

    def test_light_or_dark_follows_the_os_unless_set(self):
        with tempfile.TemporaryDirectory() as folder:
            user = Path(folder) / 'settings.user.toml'
            self.assertEqual(appearance.read(SETTINGS_FILE, user)['mode'], 'auto')
            self.assertEqual(appearance.write({'mode': 'dark'}, SETTINGS_FILE, user)['mode'], 'dark')
            self.assertEqual(appearance.read(SETTINGS_FILE, user)['notifications'], 'on')
            self.assertEqual(appearance.write({'notifications': 'off'}, SETTINGS_FILE, user)['notifications'], 'off')
            with self.assertRaises(ValueError):
                appearance.write({'mode': 'sepia'}, SETTINGS_FILE, user)

    def test_the_accent_is_a_wp7_choice_and_every_choice_has_a_colour_in_the_page(self):
        with tempfile.TemporaryDirectory() as folder:
            user = Path(folder) / 'settings.user.toml'
            self.assertEqual(appearance.read(SETTINGS_FILE, user)['accent'], 'blue')
            self.assertEqual(appearance.write({'accent': 'magenta'}, SETTINGS_FILE, user)['accent'], 'magenta')
            self.assertEqual(appearance.read(SETTINGS_FILE, user)['accent'], 'magenta')
            with self.assertRaises(ValueError):
                appearance.write({'accent': '#ff0000'}, SETTINGS_FILE, user)
        js = (Path(SETTINGS_FILE).parent / 'static' / 'js' / 'appearance.js').read_text()
        for name in appearance.CHOICES['accent']:
            self.assertIn(f'{name}: [', js)

    def test_file_info_on_changed_tabs_is_on_until_turned_off(self):
        with tempfile.TemporaryDirectory() as folder:
            user = Path(folder) / 'settings.user.toml'
            self.assertEqual(appearance.read(SETTINGS_FILE, user)['diff_info'], 'on')
            self.assertEqual(appearance.write({'diff_info': 'off'}, SETTINGS_FILE, user)['diff_info'], 'off')
            self.assertEqual(appearance.read(SETTINGS_FILE, user)['diff_info'], 'off')
            with self.assertRaises(ValueError):
                appearance.write({'diff_info': 'yes'}, SETTINGS_FILE, user)
        static = Path(SETTINGS_FILE).parent / 'static'
        css = (static / 'app.css').read_text()
        self.assertNotIn('prefers-color-scheme', css, 'the mode comes from <html data-mode>, not the OS')
        self.assertIn('[data-mode=', css)

    def test_the_own_themes_have_their_css_and_lgp7_is_loaded(self):
        static = Path(SETTINGS_FILE).parent / 'static'
        css = (static / 'themes.css').read_text()
        for theme in ('ludicrous', 'ludicrous-light', 'hacker', 'borland'):
            self.assertIn(f'.cm-s-{theme}', css)
        self.assertIn('href="/static/vendor/lgp7/lgp7.css"', (static / 'index.html').read_text())

    def test_selawik_is_vendored_and_checked(self):
        static = Path(SETTINGS_FILE).parent / 'static'
        sums = (static / 'vendor' / 'SHA256SUMS').read_text()
        for weight in (300, 400, 600):
            self.assertIn(f'fonts/selawik-{weight}.woff2', sums)
            self.assertIn(f'selawik-{weight}.woff2', (static / 'fonts.css').read_text())
        self.assertTrue((static / 'vendor' / 'fonts' / 'LICENSE-selawik.txt').exists())


class McpTokenTest(unittest.TestCase):
    def test_the_token_is_made_kept_replaced_and_put_in_a_config(self):
        import contextlib
        import io
        import json as json_module
        from editor import mcp_token as cli
        with tempfile.TemporaryDirectory() as folder:
            token_file = Path(folder) / '.mcp-token'
            with unittest.mock.patch.object(settings_module, 'MCP_TOKEN_FILE', token_file), unittest.mock.patch.object(cli, 'MCP_TOKEN_FILE', token_file):
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    cli.main([])
                first = out.getvalue().strip()
                self.assertEqual(oct(token_file.stat().st_mode & 0o777), '0o600')
                with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                    cli.main(['--new'])
                second = token_file.read_text().strip()
                self.assertNotEqual(first, second)
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    cli.main(['--config'])
                server = json_module.loads(out.getvalue())['mcpServers']['lgp7-ide']
                self.assertEqual(server['headers']['Authorization'], f'Bearer {second}')
                self.assertTrue(server['url'].startswith('http://127.0.0.1:') and server['url'].endswith('/mcp'))

class FirstRunTest(unittest.TestCase):
    def test_roots_win_over_root_and_the_setup_writes_once(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder).resolve()
            (folder / 'work').mkdir()
            user = folder / 'settings.user.toml'
            self.assertFalse(settings_module.configured(user))
            settings_module.first_run_settings(folder / 'work', user)
            self.assertTrue(settings_module.configured(user))
            self.assertEqual(load_settings(SETTINGS_FILE, user).root, folder / 'work')
            with self.assertRaises(FileExistsError):
                settings_module.first_run_settings(folder, user)

    def test_setup_endpoints_only_on_the_first_run(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder).resolve()
            (folder / 'work' / 'repo').mkdir(parents=True)
            subprocess.run(['git', 'init', '-q', str(folder / 'work' / 'repo')], check=True)
            (folder / 'work' / '.hidden').mkdir()
            user = folder / 'settings.user.toml'
            ctx = Context(settings=None, worktrees=Worktrees(None, 3, frozenset()))
            with unittest.mock.patch.object(settings_module, 'USER_SETTINGS_FILE', user):
                self.assertEqual(api.get_setup(ctx, {})['configured'], False)
                self.assertEqual(ctx.worktrees.names, [])
                listed = api.get_setup_folders(ctx, {'path': str(folder / 'work')})
                self.assertEqual([f['name'] for f in listed['folders']], ['repo'])
                self.assertEqual(api.put_setup(ctx, {}, {'root': str(folder / 'work')}), {'worktrees': ['repo']})
                self.assertIn(str(folder / 'work'), user.read_text())
                self.assertIn('work', [f['name'] for f in api.get_setup_folders(ctx, {'path': str(folder)})['folders']])
                with self.assertRaises(FileExistsError):
                    api.put_setup(ctx, {}, {'root': str(folder)})
                (folder / 'other' / 'repo2').mkdir(parents=True)
                subprocess.run(['git', 'init', '-q', str(folder / 'other' / 'repo2')], check=True)
                self.assertEqual(api.put_root(ctx, {}, {'root': str(folder / 'other')}), {'worktrees': ['repo2']})
                self.assertEqual(api.get_setup(ctx, {})['root'], str(folder / 'other'))

    def test_a_new_root_goes_first_and_only_that_key_changes(self):
        with tempfile.TemporaryDirectory() as folder:
            user = Path(folder) / 'settings.user.toml'
            user.write_text('# mine\nroots = [\n    "/a",\n    "/b",\n]\nport = 1\n\n[plugins]\nenabled = []\n')
            settings_module.write_root(Path('/b'), user)
            self.assertEqual(user.read_text(), '# mine\nroots = ["/b", "/a"]\nport = 1\n\n[plugins]\nenabled = []\n')
            old = Path(folder) / 'old.toml'
            old.write_text('root = "~/x"\n')
            settings_module.write_root(Path('/c'), old)
            self.assertEqual(old.read_text(), 'roots = ["/c", "~/x"]\n')
            empty = Path(folder) / 'empty.toml'
            empty.write_text('[plugins]\nenabled = []\n')
            settings_module.write_root(Path('/d'), empty)
            self.assertEqual(empty.read_text(), 'roots = ["/d"]\n\n[plugins]\nenabled = []\n')

    def test_agent_cli_key_replaced_only(self):
        with tempfile.TemporaryDirectory() as folder:
            user = Path(folder) / 'settings.user.toml'
            user.write_text('# mine\nport = 1\nagent_cli = "vibe"\n\n[plugins]\nenabled = []\n')
            settings_module.write_agent_cli('/opt/harness/bin/agent', user)
            self.assertEqual(user.read_text(), '# mine\nport = 1\nagent_cli = "/opt/harness/bin/agent"\n\n[plugins]\nenabled = []\n')
            empty = Path(folder) / 'empty.toml'
            empty.write_text('[plugins]\nenabled = []\n')
            settings_module.write_agent_cli('auto', empty)
            self.assertEqual(empty.read_text(), 'agent_cli = "auto"\n\n[plugins]\nenabled = []\n')

class LanguagesTest(unittest.TestCase):
    def test_name_extension_and_shebang(self):
        self.assertEqual(language_of('infra/main.tf'), 'terraform')
        self.assertEqual(language_of('Dockerfile.dev'), 'dockerfile')
        self.assertEqual(language_of('app/local.Dockerfile'), 'dockerfile')
        self.assertEqual(language_of('app.dockerfile'), 'dockerfile')
        self.assertEqual(language_of('.dockerfile'), 'dockerfile')
        self.assertEqual(language_of('.env.local'), 'properties')
        self.assertEqual(language_of('bin/run', '#!/usr/bin/env python3\n'), 'python')
        self.assertEqual(language_of('certs/ca.crt'), 'pem')
        self.assertIsNone(language_of('notes', 'plain'))



class AppearanceTest(unittest.TestCase):
    def test_writes_only_its_table_of_the_user_file(self):
        with tempfile.TemporaryDirectory() as folder:
            user = Path(folder) / 'settings.user.toml'
            user.write_text('# mine\nroot = "~"\n\n[appearance]\ntheme_dark = "nord"\n\n# plugins next\n[plugins]\nenabled = []\n')
            self.assertEqual(appearance.read(SETTINGS_FILE, user)['theme_dark'], 'nord')
            values = appearance.write({'code_font_size': 15}, SETTINGS_FILE, user)
            self.assertEqual((values['theme_dark'], values['code_font_size'], values['code_font']), ('nord', 15, 'JetBrains Mono'))
            self.assertEqual(
                user.read_text(),
                '# mine\nroot = "~"\n\n[appearance]\ntheme_dark = "nord"\ncode_font_size = 15\n\n# plugins next\n[plugins]\nenabled = []\n',
            )
            with self.assertRaises(ValueError):
                appearance.write({'code_font': 'x; } body { display: none'}, SETTINGS_FILE, user)

    def test_a_user_file_without_the_table_gets_it_at_the_end(self):
        with tempfile.TemporaryDirectory() as folder:
            user = Path(folder) / 'settings.user.toml'
            user.write_text('root = "~"\n')
            appearance.write({'theme_light': 'idea'}, SETTINGS_FILE, user)
            self.assertEqual(user.read_text(), 'root = "~"\n\n[appearance]\ntheme_light = "idea"\n')

    def test_preview_side_is_a_choice_and_the_css_reads_it(self):
        with tempfile.TemporaryDirectory() as folder:
            user = Path(folder) / 'settings.user.toml'
            self.assertEqual(appearance.read(SETTINGS_FILE, user)['preview_side'], 'right')
            self.assertEqual(appearance.write({'preview_side': 'left'}, SETTINGS_FILE, user)['preview_side'], 'left')
            self.assertEqual(appearance.read(SETTINGS_FILE, user)['preview_side'], 'left')
            with self.assertRaises(ValueError):
                appearance.write({'preview_side': 'top'}, SETTINGS_FILE, user)
        css = (Path(SETTINGS_FILE).parent / 'static' / 'app.css').read_text()
        self.assertIn('html[data-preview-side="left"]', css)

class ShortcutSettingsWriteTest(unittest.TestCase):
    def test_write_table_key_sets_replaces_and_removes_keeping_the_rest(self):
        with tempfile.TemporaryDirectory() as folder:
            user = Path(folder) / 'settings.user.toml'
            user.write_text('# mine\nroot = "~"\n\n[shortcuts]\n# keep me\nmode = "Alt+X"\n\n[worktree_shortcuts]\n"Alt+1" = "a"\n')
            settings_module.write_table_key('shortcuts', 'mode', '"Ctrl+K"', user)       # quoted or not, found
            settings_module.write_table_key('shortcuts', 'llm_note', '""', user)          # new key in the table
            settings_module.write_table_key('worktree_shortcuts', 'Alt+1', None, user)     # removed
            settings_module.write_table_key('worktree_shortcuts', 'Alt+P', '"main"', user)
            text = user.read_text()
            self.assertIn('# keep me', text)
            self.assertIn('"mode" = "Ctrl+K"', text)
            self.assertIn('"llm_note" = ""', text)
            self.assertNotIn('Alt+1', text)
            self.assertIn('"Alt+P" = "main"', text)
            self.assertIn('root = "~"', text)

    def test_write_table_key_appends_the_table_when_missing(self):
        with tempfile.TemporaryDirectory() as folder:
            user = Path(folder) / 'settings.user.toml'
            user.write_text('root = "~"\n\n[plugins]\nenabled = []\n')
            settings_module.write_table_key('worktree_shortcuts', 'Alt+P', '"main"', user)
            self.assertEqual(user.read_text(), 'root = "~"\n\n[plugins]\nenabled = []\n\n[worktree_shortcuts]\n"Alt+P" = "main"\n')
            settings_module.write_table_key('worktree_shortcuts', 'Alt+P', None, user)
            self.assertEqual(user.read_text(), 'root = "~"\n\n[plugins]\nenabled = []\n\n[worktree_shortcuts]\n')

    def test_the_shortcut_endpoints_write_the_user_file_and_refuse_bad_values(self):
        with tempfile.TemporaryDirectory() as folder:
            user = Path(folder) / 'settings.user.toml'
            user.write_text(f'root = "{folder}"\n')
            ctx = Context(settings=None, worktrees=Worktrees(None, 3, frozenset()))
            with unittest.mock.patch.object(settings_module, 'USER_SETTINGS_FILE', user):
                api.put_shortcut(ctx, {}, {'action': 'mode', 'shortcut': 'Ctrl+K'})
                self.assertIn('"mode" = "Ctrl+K"', user.read_text())
                api.put_shortcut(ctx, {}, {'action': 'mode', 'shortcut': ''})
                self.assertIn('"mode" = ""', user.read_text())
                with self.assertRaises(ValueError):
                    api.put_shortcut(ctx, {}, {'action': 'mode', 'shortcut': 'not a key'})
                with self.assertRaises(ValueError):
                    api.put_shortcut(ctx, {}, {'action': 'bogus', 'shortcut': 'F1'})
                api.put_worktree_shortcut(ctx, {}, {'combination': 'Alt+P', 'name': 'main repo'})
                self.assertIn('"Alt+P" = "main repo"', user.read_text())
                api.put_worktree_shortcut(ctx, {}, {'combination': 'Alt+Q', 'name': 'other', 'old': 'Alt+P'})
                text = user.read_text()
                self.assertNotIn('"Alt+P"', text)
                self.assertIn('"Alt+Q" = "other"', text)
                api.put_worktree_shortcut(ctx, {}, {'combination': '', 'name': '', 'old': 'Alt+Q'})
                self.assertNotIn('Alt+Q', user.read_text())
                with self.assertRaises(ValueError):
                    api.put_worktree_shortcut(ctx, {}, {'combination': 'nope', 'name': 'x'})
            self.assertEqual(shortcuts.read_worktree_shortcuts(SETTINGS_FILE, user), {})


if __name__ == '__main__':
    unittest.main()
