import sys
import unittest
import unittest.mock

from editor import browser


class BrowserTest(unittest.TestCase):
    def test_profile_dir_is_under_the_os_data_home(self):
        with unittest.mock.patch.dict('os.environ', {'XDG_DATA_HOME': '/tmp/xdg'}), unittest.mock.patch.object(sys, 'platform', 'linux'):
            self.assertEqual(str(browser.profile_dir()), '/tmp/xdg/lgp7-ide')

    def test_profile_dir_on_macos(self):
        with unittest.mock.patch.object(sys, 'platform', 'darwin'):
            self.assertTrue(str(browser.profile_dir()).endswith('Library/Application Support/lgp7-ide'))

    def test_app_command_without_chromium_is_none(self):
        with unittest.mock.patch.object(sys, 'platform', 'linux'), unittest.mock.patch('editor.browser.shutil.which', return_value=None):
            self.assertIsNone(browser.app_command('http://127.0.0.1:8765'))

    def test_app_command_with_chromium_uses_app_and_the_dedicated_profile(self):
        which = lambda name: f'/usr/bin/{name}' if name == 'chromium' else None  # noqa: E731
        with unittest.mock.patch.object(sys, 'platform', 'linux'), unittest.mock.patch('editor.browser.shutil.which', side_effect=which), \
                unittest.mock.patch.dict('os.environ', {'XDG_DATA_HOME': '/tmp/xdg'}):
            self.assertEqual(
                browser.app_command('http://127.0.0.1:8765'),
                ['/usr/bin/chromium', '--app=http://127.0.0.1:8765', '--user-data-dir=/tmp/xdg/lgp7-ide'],
            )

    def test_app_command_on_macos_uses_open(self):
        with unittest.mock.patch.object(sys, 'platform', 'darwin'), unittest.mock.patch('pathlib.Path.exists', return_value=True):
            command = browser.app_command('http://127.0.0.1:8765')
            self.assertEqual(command[:4], ['open', '-na', 'Chromium', '--args'])
            self.assertIn('--app=http://127.0.0.1:8765', command)


if __name__ == '__main__':
    unittest.main()
