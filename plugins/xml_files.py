"""XML: well-formedness while typing and when a file opens (an error at its line and column; a save is never
refused), and in the Info view what the document is, with more for SOAP WSDL, XML Schema and SVG. Standard
library only.

Any XML: root element, namespaces, elements, depth, attributes, declaration, DOCTYPE, the leading comment (vendors
put the version and date there). WSDL 1.1 and 2.0: services and their ports with the endpoint address, bindings
(style, transport, SOAP 1.1 or 1.2), operations with their input, output and faults, messages, schemas inline,
included or imported. XSD: target namespace, element form, top-level elements and types, includes and imports.
SVG: size and view box, and a flag on scripts and external references.
Safety: nothing is fetched (no external entity or schema is loaded), and a document declaring entities is not
expanded: it is only reported.
Settings: max_bytes (default 20000000).
"""

import io
import re
import xml.etree.ElementTree as ET

from editor.plugin_api import Problem, Section

LANGUAGES = {'xml'}
EXTENSIONS = {'xml', 'xsd', 'wsdl', 'svg', 'xsl', 'xslt', 'plist', 'xhtml', 'rss', 'atom', 'pom'}
WSDL = 'http://schemas.xmlsoap.org/wsdl/'
WSDL2 = 'http://www.w3.org/ns/wsdl'
XS = 'http://www.w3.org/2001/XMLSchema'
SOAP_VERSIONS = {'http://schemas.xmlsoap.org/wsdl/soap/': 'SOAP 1.1', 'http://schemas.xmlsoap.org/wsdl/soap12/': 'SOAP 1.2',
                 'http://schemas.xmlsoap.org/wsdl/http/': 'HTTP'}


def _local(tag):
    return tag.rsplit('}', 1)[-1] if isinstance(tag, str) else ''


def _namespace(tag):
    return tag[1:].split('}', 1)[0] if isinstance(tag, str) and tag.startswith('{') else ''


def _parse(text):
    """(root, namespaces) of the text; ET.ParseError when it is not well-formed. Entities are never expanded."""
    if re.search(r'<!ENTITY', text):
        raise ValueError('declares entities: not expanded (safety)')
    namespaces = []
    events = ET.iterparse(io.BytesIO(text.encode('utf-8')), events=('start-ns',))
    for _, item in events:
        namespaces.append(item)
    return events.root, namespaces


def problems(text):
    try:
        _parse(text)
    except ET.ParseError as error:
        line, column = error.position
        return [Problem(line=line, column=column + 1, message=str(error).split(':')[0])]
    except ValueError:
        return []
    return []


def on_file_changed(event, api):
    api.report(event.file, problems(event.data['text']))


def on_file_read(event, api):
    if event.file.absolute.stat().st_size <= api.settings.get('max_bytes', 20_000_000):
        api.report(event.file, problems(api.read(event.file)))


def _depth(element, level=1):
    return max((_depth(child, level + 1) for child in element), default=level)


def file_info(file, api):
    if file.absolute.stat().st_size > api.settings.get('max_bytes', 20_000_000):
        return Section('XML', [('Read', 'larger than max_bytes: not read')])
    text = api.read(file)
    try:
        root, namespaces = _parse(text)
    except ET.ParseError as error:
        return Section('XML', [('Well-formed', f'no: line {error.position[0]}, column {error.position[1] + 1}: {error}')])
    except ValueError as reason:
        return Section('XML', [('Read', str(reason))])
    elements = list(root.iter())
    declaration = re.match(r'\s*<\?xml([^?]*)\?>', text)
    rows = [
        ('Well-formed', 'yes'),
        ('Root', f'{_local(root.tag)}' + (f' ({_namespace(root.tag)})' if _namespace(root.tag) else '')),
        ('Elements', f'{len(elements):,}, depth {_depth(root)}, {sum(len(e.attrib) for e in elements):,} attributes'),
    ]
    if declaration:
        rows.append(('Declaration', ' '.join(declaration.group(1).split())))
    if '<!DOCTYPE' in text:
        rows.append(('DOCTYPE', 'present (nothing it names is loaded)'))
    if namespaces:
        rows.append(('Namespaces', ', '.join(f"{prefix or '(default)'}={uri}" for prefix, uri in dict.fromkeys(namespaces))))
    comment = re.match(r'\s*(?:<\?xml[^>]*\?>)?\s*<!--(.*?)-->', text, re.DOTALL)
    sections = [Section('XML', rows)]
    if comment and comment.group(1).strip():
        sections.append(Section('Leading comment', text='\n'.join(line.strip() for line in comment.group(1).strip().splitlines())))
    kind, namespace = _local(root.tag), _namespace(root.tag)
    if kind == 'definitions' and namespace == WSDL:
        sections += _wsdl(root)
    elif kind == 'description' and namespace == WSDL2:
        sections += _wsdl2(root)
    elif kind == 'schema' and namespace == XS:
        sections += _schema(root, 'XML Schema')
    elif kind == 'svg':
        sections.append(_svg(root))
    return sections


def _wsdl(root):
    rows = [('Name', root.get('name', '—')), ('Target namespace', root.get('targetNamespace', '—'))]
    for service in root.iter(f'{{{WSDL}}}service'):
        for port in service.iter(f'{{{WSDL}}}port'):
            address = next((child for child in port if _local(child.tag) == 'address'), None)
            rows.append((f"Service {service.get('name')} · port {port.get('name')}",
                         f"{address.get('location') if address is not None else 'no address'} · binding {port.get('binding')}"))
    bindings = []
    for binding in root.iter(f'{{{WSDL}}}binding'):
        style = next((child for child in binding if _local(child.tag) == 'binding'), None)
        version = SOAP_VERSIONS.get(_namespace(style.tag), _namespace(style.tag)) if style is not None else '—'
        detail = f"{version}, {style.get('style', 'document')} style" if style is not None else version
        transport = style.get('transport', '') if style is not None else ''
        bindings.append((f"Binding {binding.get('name')}", f"{detail} · type {binding.get('type')}" + (f' · transport {transport}' if transport else '')))
    operations = []
    for port_type in root.iter(f'{{{WSDL}}}portType'):
        for operation in port_type.iter(f'{{{WSDL}}}operation'):
            parts = []
            for direction in ('input', 'output', 'fault'):
                for item in operation.findall(f'{{{WSDL}}}{direction}'):
                    parts.append(f"{direction} {item.get('message', '?')}")
            operations.append((f"{port_type.get('name')}.{operation.get('name')}", ' · '.join(parts) or 'no messages'))
    messages = root.findall(f'{{{WSDL}}}message')
    rows.append(('Messages', f"{len(messages)}: {', '.join(m.get('name', '?') for m in messages[:20])}"))
    sections = [Section('WSDL', rows + bindings)]
    if operations:
        sections.append(Section('Operations', operations))
    schemas = [schema for types in root.iter(f'{{{WSDL}}}types') for schema in types if _local(schema.tag) == 'schema']
    for index, schema in enumerate(schemas, 1):
        sections += _schema(schema, f'Inline schema {index}' if len(schemas) > 1 else 'Inline schema')
    imports = [(_local(item.tag), item.get('location') or item.get('namespace')) for item in root.findall(f'{{{WSDL}}}import')]
    if imports:
        sections.append(Section('WSDL imports', imports))
    return sections


def _wsdl2(root):
    rows = [('Target namespace', root.get('targetNamespace', '—'))]
    for service in root.iter(f'{{{WSDL2}}}service'):
        for endpoint in service.iter(f'{{{WSDL2}}}endpoint'):
            rows.append((f"Service {service.get('name')} · endpoint {endpoint.get('name')}", f"{endpoint.get('address', 'no address')} · binding {endpoint.get('binding')}"))
    operations = [(f"{interface.get('name')}.{operation.get('name')}", operation.get('pattern', ''))
                  for interface in root.iter(f'{{{WSDL2}}}interface') for operation in interface.iter(f'{{{WSDL2}}}operation')]
    return [Section('WSDL 2.0', rows)] + ([Section('Operations', operations)] if operations else [])


def _schema(schema, title):
    children = list(schema)
    count = lambda name: [child for child in children if _local(child.tag) == name]  # noqa: E731
    elements = count('element')
    rows = [
        ('Target namespace', schema.get('targetNamespace', '— (no namespace)')),
        ('Element form', schema.get('elementFormDefault', 'unqualified')),
        ('Top-level elements', f"{len(elements)}: {', '.join(e.get('name', '?') for e in elements[:30])}{' …' if len(elements) > 30 else ''}"),
        ('Types', f"{len(count('complexType'))} complex, {len(count('simpleType'))} simple, {len(count('group'))} groups, {len(count('attributeGroup'))} attribute groups"),
    ]
    if schema.get('version'):
        rows.append(('Version', schema.get('version')))
    for kind in ('include', 'import', 'redefine'):
        for item in count(kind):
            rows.append((kind.capitalize(), ' · '.join(filter(None, [item.get('schemaLocation'), item.get('namespace')]))))
    return [Section(title, rows)]


def _svg(root):
    elements = list(root.iter())
    scripts = [e for e in elements if _local(e.tag) == 'script']
    links = [value for e in elements for key, value in e.attrib.items() if _local(key) == 'href' and not value.startswith('#') and not value.startswith('data:')]
    handlers = [key for e in elements for key in e.attrib if _local(key).startswith('on')]
    rows = [('Size', f"{root.get('width', '?')} × {root.get('height', '?')}"), ('View box', root.get('viewBox', '—')), ('Elements', str(len(elements)))]
    if scripts or handlers:
        rows.append(('Scripts', f'{len(scripts)} script elements, {len(handlers)} event attributes: runs code when opened as a page'))
    if links:
        rows.append(('External references', ', '.join(links[:10])))
    return Section('SVG', rows)
