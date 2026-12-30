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

    def test_app_command_linux_scale_factor(self):
        which = lambda name: '/usr/bin/chromium' if name == 'chromium' else None  # noqa: E731
        with unittest.mock.patch.object(sys, 'platform', 'linux'), unittest.mock.patch('editor.browser.shutil.which', side_effect=which), \
                unittest.mock.patch.dict('os.environ', {'XDG_DATA_HOME': '/tmp/xdg'}):
            native = browser.app_command('http://127.0.0.1:8765')
            scaled = browser.app_command('http://127.0.0.1:8765', 1.5)
            self.assertNotIn('--force-device-scale-factor=1.5', native)  # scale 1: no flag
            self.assertEqual(scaled[-1], '--force-device-scale-factor=1.5')

    def test_app_command_macos_ignores_the_scale(self):
        with unittest.mock.patch.object(sys, 'platform', 'darwin'), unittest.mock.patch('pathlib.Path.exists', return_value=True):
            command = browser.app_command('http://127.0.0.1:8765', 1.5)
            self.assertFalse(any(arg.startswith('--force-device-scale-factor') for arg in command))


if __name__ == '__main__':
    unittest.main()
