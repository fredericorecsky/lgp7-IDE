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



class ShortcutsTest(unittest.TestCase):
    def test_defaults_overrides_and_invalid_values(self):
        with tempfile.TemporaryDirectory() as folder:
            user = Path(folder) / 'settings.user.toml'
            user.write_text('[shortcuts]\nmode = "Ctrl+Shift+K"\nclose_tab = "Alt+Wat"\nllm_note = ""\nnope = "F1"\n')
            found = shortcuts.read(SETTINGS_FILE, user)
        self.assertEqual(found, {'mode': 'Ctrl+Shift+K', 'close_tab': '', 'cycle_tab': 'Alt+T', 'llm_note': '', 'stage_close': 'Alt+A', 'term_wrap': 'Alt+R', 'editor_wrap': 'Alt+L', 'term_show': 'Ctrl+`'})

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



class SkinTest(unittest.TestCase):
    def test_ludicrous_is_the_default_and_a_skin_is_a_choice(self):
        with tempfile.TemporaryDirectory() as folder:
            user = Path(folder) / 'settings.user.toml'
            values = appearance.read(SETTINGS_FILE, user)
            self.assertEqual((values['skin'], values['theme_light'], values['theme_dark'], values['panel_font']),
                             ('ludicrous', 'ludicrous-light', 'ludicrous', 'Selawik'))
            self.assertEqual(appearance.write({'skin': 'none'}, SETTINGS_FILE, user)['skin'], 'none')
            with self.assertRaises(ValueError):
                appearance.write({'skin': 'x"] body { display: none'}, SETTINGS_FILE, user)

    def test_light_or_dark_follows_the_os_unless_set(self):
        with tempfile.TemporaryDirectory() as folder:
            user = Path(folder) / 'settings.user.toml'
            self.assertEqual(appearance.read(SETTINGS_FILE, user)['mode'], 'auto')
            self.assertEqual(appearance.write({'mode': 'dark'}, SETTINGS_FILE, user)['mode'], 'dark')
            self.assertEqual(appearance.read(SETTINGS_FILE, user)['notifications'], 'on')
            self.assertEqual(appearance.write({'notifications': 'off'}, SETTINGS_FILE, user)['notifications'], 'off')
            with self.assertRaises(ValueError):
                appearance.write({'mode': 'sepia'}, SETTINGS_FILE, user)

    def test_file_info_on_changed_tabs_is_off_until_turned_on(self):
        with tempfile.TemporaryDirectory() as folder:
            user = Path(folder) / 'settings.user.toml'
            self.assertEqual(appearance.read(SETTINGS_FILE, user)['diff_info'], 'off')
            self.assertEqual(appearance.write({'diff_info': 'on'}, SETTINGS_FILE, user)['diff_info'], 'on')
            self.assertEqual(appearance.read(SETTINGS_FILE, user)['diff_info'], 'on')
            with self.assertRaises(ValueError):
                appearance.write({'diff_info': 'yes'}, SETTINGS_FILE, user)
        static = Path(SETTINGS_FILE).parent / 'static'
        for name in ('app.css', 'skins.css'):
            css = (static / name).read_text()
            self.assertNotIn('prefers-color-scheme', css, f'{name}: the mode comes from <html data-mode>, not the OS')
            self.assertIn('[data-mode=', css)

    def test_every_skin_and_own_theme_has_its_css(self):
        static = Path(SETTINGS_FILE).parent / 'static'
        css = (static / 'skins.css').read_text() + (static / 'themes.css').read_text()
        for skin in appearance.SKINS:
            if skin != 'none':
                self.assertIn(f'html[data-skin="{skin}"]', css)
        for theme in ('ludicrous', 'ludicrous-light', 'hacker', 'borland'):
            self.assertIn(f'.cm-s-{theme}', css)
        self.assertIn('href="/static/skins.css"', (static / 'index.html').read_text())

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
            self.assertEqual((values['theme_dark'], values['code_font_size'], values['code_font']), ('nord', 15, 'SF Mono'))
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
