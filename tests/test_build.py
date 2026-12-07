from zipfile import ZipFile

import pytest

import build
from support import ROOT, SRC

pytestmark = pytest.mark.pure


def test_build_packages_the_plugin_not_the_checkout(tmp_path):
    destination = tmp_path / 'output' / 'plugin.zip'
    assert build.build(destination) == destination
    with ZipFile(destination) as archive:
        expected = {path.relative_to(SRC).as_posix() for path in SRC.rglob('*')
                    if path.is_file() and path.suffix != '.pyc'
                    and '__pycache__' not in path.relative_to(SRC).parts}
        assert sorted(archive.namelist()) == sorted(expected | {'LICENSE'})
        assert archive.read('plugin-import-name-calibre_metadata_merge.txt') == b''
        assert archive.read('__init__.py') == (SRC / '__init__.py').read_bytes()
        assert archive.read('LICENSE') == (ROOT / 'LICENSE').read_bytes()
        assert archive.testzip() is None


def test_build_includes_nested_sources_and_resources_but_not_caches(tmp_path, monkeypatch):
    monkeypatch.setattr(build, 'ROOT', tmp_path)
    files = {
        'src/subpackage/helper.py': b'pass',
        'src/resources/icon.png': b'example resource bytes',
        'src/__pycache__/cached.py': b'not a source',
        'src/subpackage/helper.pyc': b'bytecode',
        'LICENSE': b'license',
        'README.md': b'not runtime',
    }
    for name, data in files.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    with ZipFile(build.build(tmp_path / 'plugin.zip')) as archive:
        assert {name: archive.read(name) for name in archive.namelist()} == {
            'subpackage/helper.py': files['src/subpackage/helper.py'],
            'resources/icon.png': files['src/resources/icon.png'],
            'LICENSE': files['LICENSE'],
        }
