"""Android projects (a folder with an AndroidManifest.xml and gradle files, like pole-position/android), read
with the standard library; nothing is built and no tool is needed.

AndroidManifest.xml: the package, the permissions asked, and the components (activities, services, receivers,
providers), with the min/target SDK when the manifest carries them. Gradle files (*.gradle, *.gradle.kts,
settings.gradle.kts): the namespace, minSdk, targetSdk, compileSdk, the plugins applied (kts) and whether the
wrapper (gradlew) is in the worktree's top.
Files: AndroidManifest.xml, *.gradle, *.gradle.kts (languages xml, groovy, kotlin).
Settings: none."""

import re
import xml.etree.ElementTree as ET
from pathlib import Path

from editor.plugin_api import Section

LANGUAGES = {'xml', 'groovy', 'kotlin'}
MANIFEST = 'AndroidManifest.xml'
GRADLE = re.compile(r'(?:^|/)(?:settings\.)?[^/]*\.gradle(?:\.kts)?$', re.IGNORECASE)
SDK = re.compile(r'\b(minSdk|targetSdk|compileSdk)\s*=?\s*(\d+)', re.IGNORECASE)
NAMESPACE = re.compile(r'namespace\s*=\s*"([^"]+)"')
PLUGIN = re.compile(r'id\s*\(\s*"([^"]+)"')
VERSION = re.compile(r'(?:kotlin|agp|androidGradlePlugin)\D*?(\d+\.\d+(?:\.\d+)?)')
COMPONENTS = ('activity', 'activity-alias', 'service', 'receiver', 'provider')
ANDROID = '{http://schemas.android.com/apk/res/android}'


def _wants(file):
    name = file.path.rsplit('/', 1)[-1]
    return name == MANIFEST or bool(GRADLE.search(file.path))


def _top(file):
    return Path(str(file.absolute)[: -len(file.path)].rstrip('/'))


def _local(tag):
    return tag.rsplit('}', 1)[-1]


def _manifest(file, api):
    root = ET.fromstring(api.read(file))
    attrs = {_local(key): value for key, value in root.attrib.items()}
    rows = [('Package', attrs.get('package', '—'))]
    if attrs.get('versionName'):
        rows.append(('Version', f"{attrs['versionName']} ({attrs.get('versionCode', '?')})"))
    permissions = [element.attrib.get(ANDROID + 'name', element.attrib.get('name', '')) for element in root.iter('uses-permission')]
    permissions = [name for name in permissions if name]
    rows.append(('Permissions', f'{len(permissions)}' + (f": {', '.join(permissions[:8])}" if permissions else '')))
    counts = {}
    for element in root.iter():
        name = _local(element.tag)
        if name in COMPONENTS:
            counts[name] = counts.get(name, 0) + 1
    if counts:
        rows.append(('Components', ', '.join(f'{count} {name}{"s" if count != 1 else ""}' for name, count in sorted(counts.items()))))
    for element in root.iter('uses-sdk'):
        sdk = {_local(key): value for key, value in element.attrib.items()}
        if sdk.get('minSdkVersion') or sdk.get('targetSdkVersion'):
            rows.append(('SDK (manifest)', f"min {sdk.get('minSdkVersion', '?')}, target {sdk.get('targetSdkVersion', '?')}"))
    return Section('AndroidManifest', rows)


def _gradle(file, api):
    text = api.read(file)
    top = _top(file)
    rows = [
        ('Kind', 'settings' if file.path.rsplit('/', 1)[-1].startswith('settings.') else 'build script'),
        ('Gradle wrapper', 'yes (gradlew in the worktree)' if (top / 'gradlew').is_file() else 'no gradlew in the worktree'),
    ]
    namespace = NAMESPACE.search(text)
    if namespace:
        rows.append(('Namespace', namespace.group(1)))
    for name, value in SDK.findall(text):
        rows.append((name, value))
    plugins = PLUGIN.findall(text)
    if plugins:
        rows.append(('Plugins', ', '.join(plugins[:10])))
    version = VERSION.search(text)
    if version:
        rows.append(('Toolchain version', version.group(1)))
    kt = sorted((top).rglob('*.kt'))
    rows.append(('Kotlin sources', f'{len(kt)} .kt files under the worktree'))
    return Section('Gradle', rows)


def file_info(file, api):
    if not _wants(file):
        return None
    if file.path.rsplit('/', 1)[-1] == MANIFEST:
        return _manifest(file, api)
    return _gradle(file, api)
