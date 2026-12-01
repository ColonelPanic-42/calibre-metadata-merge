from zipfile import ZipFile

from support import ROOT, module


build = module('build')


def test_build_packages_the_plugin_not_the_checkout(tmp_path):
    destination = tmp_path / 'output' / 'plugin.zip'
    assert build.build(destination) == destination
    with ZipFile(destination) as archive:
        expected = {file.name for file in ROOT.glob('*.py') if file.name != 'build.py'}
        assert set(archive.namelist()) == expected | {
            'LICENSE', 'plugin-import-name-calibre_metadata_merge.txt',
        }
        assert archive.read('plugin-import-name-calibre_metadata_merge.txt') == b''
        assert archive.read('__init__.py') == (ROOT / '__init__.py').read_bytes()
        assert archive.testzip() is None
