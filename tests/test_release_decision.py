import importlib
import subprocess

import pytest

pytestmark = pytest.mark.pure


@pytest.fixture(scope='module')
def release_decision():
    return importlib.import_module('tools.release_decision')


def plugin_version(value):
    return (
        'from calibre.customize import InterfaceActionBase\n\n'
        f'class MetadataMergePlugin(InterfaceActionBase):\n    version = {value}\n'
    )


def tags_output(*tags):
    return ''.join(f'{tag}\n' for tag in tags).encode()


def test_no_prior_release_tags_publishes_first_release(release_decision):
    decision = release_decision.decide_release((1, 2, 3), [])

    assert decision.publish is True
    assert decision.tag == 'v1.2.3'
    assert decision.asset == 'calibre-metadata-merge-1.2.3.zip'
    assert decision.reason == 'Publishing release v1.2.3.'


@pytest.mark.parametrize('tags', [
    ['v1.2.3'],
    ['v9.9.9', 'v1.2.3'],
    ['not-a-release', 'v1.2.3'],
])
def test_exact_current_tag_skips_successfully(release_decision, tags):
    decision = release_decision.decide_release((1, 2, 3), tags)

    assert decision.publish is False
    assert decision.reason == 'Release tag v1.2.3 already exists; skipping publish.'
    assert decision.ignored_tags == tuple(tag for tag in tags if tag == 'not-a-release')


def test_newer_version_publishes(release_decision):
    decision = release_decision.decide_release((1, 10, 0), ['v1.2.3', 'v1.9.9'])

    assert decision.publish is True


@pytest.mark.parametrize('current, tags, message', [
    ((1, 2, 2), ['v1.2.3'], '1.2.2 is not newer'),
    ((1, 2, 3), ['v1.2.4'], '1.2.3 is not newer'),
    ((1, 2, 3), ['v2.0.0'], r'not newer than existing release tag v2\.0\.0 \(2\.0\.0\)'),
])
def test_older_or_equal_versions_are_invalid_without_exact_tag(release_decision, current, tags, message):
    with pytest.raises(ValueError, match=message):
        release_decision.decide_release(current, tags)


@pytest.mark.parametrize('tag', [
    '1.2.3', 'v1.2', 'v1.2.3.4', 'v1.2.3-beta', 'v01.2.3', 'v1.02.3',
    'v1.2.x', 'release-1.2.3', '', 'v1.2.3 ',
])
def test_malformed_and_non_semver_tags_are_ignored(release_decision, tag):
    decision = release_decision.decide_release((0, 0, 1), [tag])

    assert decision.publish is True
    assert decision.ignored_tags == (tag,)


def test_semver_ordering_is_numeric_not_lexicographic(release_decision):
    decision = release_decision.decide_release((1, 10, 0), ['v1.9.2'])

    assert decision.publish is True
    with pytest.raises(ValueError, match=r'v1\.10\.0 \(1\.10\.0\)'):
        release_decision.decide_release((1, 9, 3), ['v1.10.0', 'v1.9.2'])


def test_decision_output_uses_github_output_format(release_decision):
    output = release_decision.decision_output(
        release_decision.decide_release((10, 20, 30), [])
    )

    assert output == (
        'publish=true\n'
        'version=10.20.30\n'
        'tag=v10.20.30\n'
        'asset=calibre-metadata-merge-10.20.30.zip\n'
    )


def run_main(release_decision, tmp_path, monkeypatch, source, tags, *args):
    version_file = tmp_path / 'src' / '__init__.py'
    version_file.parent.mkdir()
    version_file.write_text(source)
    monkeypatch.chdir(tmp_path)

    def git(*git_args):
        assert git_args == ('tag', '--list')
        return tags_output(*tags)

    return release_decision.main(['--version-file', str(version_file), *args], git=git)


def test_main_writes_publish_outputs(release_decision, tmp_path, monkeypatch, capsys):
    output = tmp_path / 'github-output'

    status = run_main(release_decision, tmp_path, monkeypatch, plugin_version('(1, 2, 3)'),
                      ['v1.2.2', 'junk'], '--github-output', str(output))

    assert status == 0
    assert output.read_text() == (
        'publish=true\n'
        'version=1.2.3\n'
        'tag=v1.2.3\n'
        'asset=calibre-metadata-merge-1.2.3.zip\n'
    )
    captured = capsys.readouterr()
    assert 'Ignoring non-release tag: junk' in captured.out
    assert 'Publishing release v1.2.3.' in captured.out


def test_main_writes_skip_outputs(release_decision, tmp_path, monkeypatch, capsys):
    output = tmp_path / 'github-output'

    status = run_main(release_decision, tmp_path, monkeypatch, plugin_version('(1, 2, 3)'),
                      ['v1.2.3'], '--github-output', str(output))

    assert status == 0
    assert 'publish=false\n' in output.read_text()
    assert 'skipping publish' in capsys.readouterr().out


def test_main_rejects_invalid_order_without_outputs(release_decision, tmp_path, monkeypatch, capsys):
    output = tmp_path / 'github-output'

    status = run_main(release_decision, tmp_path, monkeypatch, plugin_version('(1, 2, 2)'),
                      ['v1.2.3'], '--github-output', str(output))

    assert status == 1
    assert not output.exists()
    assert 'not newer than existing release tag v1.2.3' in capsys.readouterr().err


@pytest.mark.parametrize('source, error', [
    (plugin_version('(1, 2)'), 'must be a tuple of three nonnegative integers'),
    (plugin_version("(1, '2', 3)"), 'must be a tuple of three nonnegative integers'),
    ('class MetadataMergePlugin:\n    pass\n', 'version is missing'),
    (plugin_version('(1, 2,'), 'invalid Python'),
])
def test_main_rejects_malformed_plugin_version(release_decision, tmp_path, monkeypatch, capsys, source, error):
    status = run_main(release_decision, tmp_path, monkeypatch, source, [])

    assert status == 1
    assert error in capsys.readouterr().err


def test_main_uses_real_git_tags_in_a_temporary_repository(release_decision, tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)

    def git(*args):
        return subprocess.run(
            ('git', '-c', 'user.name=Test', '-c', 'user.email=test@example.invalid',
             '-c', 'commit.gpgsign=false', *args),
            check=True, capture_output=True,
        )

    version_file = tmp_path / 'src' / '__init__.py'
    version_file.parent.mkdir()
    version_file.write_text(plugin_version('(2, 0, 0)'))
    git('init')
    git('add', 'src/__init__.py')
    git('commit', '-m', 'initial')
    git('tag', 'v1.9.9')
    git('tag', 'v1.10.0')
    git('tag', 'not-semver')

    assert release_decision.main(['--version-file', str(version_file)]) == 0
    captured = capsys.readouterr()
    assert 'Ignoring non-release tag: not-semver' in captured.out
    assert 'Publishing release v2.0.0.' in captured.out


def test_git_failure_blocks_release(release_decision, tmp_path, monkeypatch, capsys):
    version_file = tmp_path / 'src' / '__init__.py'
    version_file.parent.mkdir()
    version_file.write_text(plugin_version('(1, 0, 0)'))

    def git(*args):
        raise subprocess.CalledProcessError(128, args, stderr=b'fatal: not a git repository\n')

    assert release_decision.main(['--version-file', str(version_file)], git=git) == 1
    assert capsys.readouterr().err == 'Release decision failed: fatal: not a git repository\n'
