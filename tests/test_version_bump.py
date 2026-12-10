import importlib
import subprocess

import pytest

pytestmark = pytest.mark.pure


@pytest.fixture(scope='module')
def version_gate():
    return importlib.import_module('tools.check_version_bump')


def plugin_version(value):
    return (
        'from calibre.customize import InterfaceActionBase\n\n'
        f'class MetadataMergePlugin(InterfaceActionBase):\n    version = {value}\n'
    )


def test_parse_version_uses_only_the_plugin_class(version_gate):
    source = b'version = (0, 0, 0)\nclass Other:\n    version = (5, 0, 0)\n'
    source += plugin_version('(0, 10, 23)').encode()
    assert version_gate.parse_version(source) == (0, 10, 23)


@pytest.mark.parametrize('value', [
    '(1, 2)', '(1, 2, 3, 4)', '(1, -2, 3)', '(1, True, 3)', '(1, 2.0, 3)',
    "(1, '2', 3)", '[1, 2, 3]', "'1.2.3'", '(MAJOR, 2, 3)', '(1, 2, 1 + 2)',
])
def test_parse_version_rejects_non_semver_tuples(version_gate, value):
    with pytest.raises(ValueError, match='tuple of three nonnegative integers'):
        version_gate.parse_version(plugin_version(value))


@pytest.mark.parametrize('source, error', [
    ('version = (1, 2, 3)', 'version is missing'),
    ('class MetadataMergePlugin:\n    minimum_calibre_version = (9, 18, 0)', 'version is missing'),
    (plugin_version('(1, 2, 3)') + '    version = (1, 2, 4)\n', 'assigned exactly once'),
    (plugin_version('(1, 2,'), 'invalid Python'),
])
def test_parse_version_rejects_missing_or_invalid_source(version_gate, source, error):
    with pytest.raises(ValueError, match=error):
        version_gate.parse_version(source)


@pytest.mark.parametrize('path, packaged', [
    ('src/__init__.py', True),
    ('src/resources/nested/icon.png', True),
    ('LICENSE', True),
    ('src/__pycache__/cached.py', False),
    ('src/nested/cached.pyc', False),
    ('src', False),
    ('src_backup/runtime.py', False),
    ('doc/LICENSE', False),
    ('LICENSE.txt', False),
])
def test_packaged_paths(version_gate, path, packaged):
    assert version_gate.is_packaged_path(path) is packaged


@pytest.mark.parametrize('head', [(1, 9, 10), (1, 10, 0), (2, 0, 0)])
def test_accepts_strictly_higher_versions(version_gate, head):
    version_gate.require_version_bump((1, 9, 9), head)


@pytest.mark.parametrize('head', [(1, 9, 9), (1, 9, 8), (1, 8, 99), (0, 99, 99)])
def test_rejects_equal_and_lower_versions(version_gate, head):
    with pytest.raises(ValueError, match=r'bump src/__init__\.py above 1\.9\.9'):
        version_gate.require_version_bump((1, 9, 9), head)


@pytest.mark.parametrize('target', ['parent-feature', 'Master'])
def test_exempt_pr_does_not_read_git(version_gate, target):
    def git(*args):
        pytest.fail(f'exempt PR should not call git: {args}')

    assert version_gate.main(['--target-branch', target], git=git) == 0


@pytest.mark.parametrize('paths', [
    b'', b'tests/test_grid.py\0README.md\0tools/dev.py\0build.py\0.github/workflows/tests.yml\0',
    b'src/__pycache__/cached.py\0src/nested/cached.pyc\0',
])
def test_unpackaged_changes_do_not_read_versions(version_gate, paths, capsys):
    def git(*args):
        assert args == ('diff', '--name-only', '--no-renames', '-z', 'origin/master...HEAD', '--')
        return paths

    assert version_gate.main([], git=git) == 0
    assert 'No packaged inputs changed' in capsys.readouterr().out


@pytest.mark.parametrize('path', [b'src/nested/a source\nfile.py', b'LICENSE'])
@pytest.mark.parametrize('branch_version, status, message', [
    ('(1, 9, 10)', 0, 'Plugin version increased relative to origin/master'),
    ('(1, 9, 9)', 1, 'bump src/__init__.py above 1.9.9 (found 1.9.9)'),
    ('(1, 9, 8)', 1, 'bump src/__init__.py above 1.9.9 (found 1.9.8)'),
    ('(1, 9, True)', 1, 'pr-head:src/__init__.py: MetadataMergePlugin.version must be a tuple'),
])
def test_master_pr_checks_packaged_changes(version_gate, path, branch_version, status, message, capsys):
    expected_calls = {
        ('diff', '--name-only', '--no-renames', '-z', 'origin/master...pr-head', '--'): path + b'\0',
        ('show', 'origin/master:src/__init__.py'): plugin_version('(1, 9, 9)').encode(),
        ('show', 'pr-head:src/__init__.py'): plugin_version(branch_version).encode(),
    }
    assert version_gate.main(['--head', 'pr-head', '--target-branch', 'master'],
                             git=lambda *args: expected_calls.pop(args)) == status
    assert not expected_calls
    captured = capsys.readouterr()
    assert message in (captured.err if status else captured.out)


def test_git_failure_blocks_gate(version_gate, capsys):
    def git(*args):
        raise subprocess.CalledProcessError(128, args, stderr=b'fatal: origin/master unavailable\n')

    assert version_gate.main([], git=git) == 1
    assert capsys.readouterr().err == 'Version bump check failed: fatal: origin/master unavailable\n'


def test_uses_pr_head_and_current_master_instead_of_merge_base(version_gate, tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)

    def git(*args):
        return subprocess.run(
            ('git', '-c', 'user.name=Test', '-c', 'user.email=test@example.invalid',
             '-c', 'commit.gpgsign=false', *args),
            check=True, capture_output=True, text=True,
        ).stdout.strip()

    def commit_version(value):
        (tmp_path / 'src' / '__init__.py').write_text(plugin_version(value))
        git('add', 'src/__init__.py')
        git('commit', '-m', value)
        return git('rev-parse', 'HEAD')

    git('init')
    (tmp_path / 'src').mkdir()
    base = commit_version('(1, 0, 0)')
    head = commit_version('(1, 0, 1)')
    git('switch', '--detach', base)
    master = commit_version('(1, 0, 2)')
    git('update-ref', 'refs/remotes/origin/master', master)

    assert version_gate.main(['--head', head]) == 1
    assert 'bump src/__init__.py above 1.0.2 (found 1.0.1)' in capsys.readouterr().err
