"""Require a version bump for changes to the plugin package."""

import argparse
import ast
import os
import subprocess
import sys

from build import SOURCE_DIR, is_packaged_path


MASTER_REF = 'origin/master'
VERSION_FILE = f'{SOURCE_DIR}/__init__.py'


def parse_version(source):
    try:
        tree = ast.parse(source)
    except SyntaxError as error:
        raise ValueError(f'invalid Python: {error.msg}') from error

    versions = []
    for plugin in tree.body:
        if not isinstance(plugin, ast.ClassDef) or plugin.name != 'MetadataMergePlugin':
            continue
        for statement in plugin.body:
            if isinstance(statement, ast.Assign):
                targets = statement.targets
            elif isinstance(statement, ast.AnnAssign):
                targets = (statement.target,)
            else:
                continue
            if any(isinstance(target, ast.Name) and target.id == 'version' for target in targets):
                versions.append(statement.value)

    if not versions:
        raise ValueError('MetadataMergePlugin.version is missing')
    if len(versions) != 1:
        raise ValueError('MetadataMergePlugin.version must be assigned exactly once')
    version = versions[0]
    if not isinstance(version, ast.Tuple) or len(version.elts) != 3 or not all(
        isinstance(part, ast.Constant) and type(part.value) is int and part.value >= 0
        for part in version.elts
    ):
        raise ValueError('MetadataMergePlugin.version must be a tuple of three nonnegative integers')
    return tuple(part.value for part in version.elts)


def require_version_bump(base_version, head_version):
    if head_version <= base_version:
        base = '.'.join(map(str, base_version))
        head = '.'.join(map(str, head_version))
        raise ValueError(f'packaged inputs changed: bump {VERSION_FILE} above {base} (found {head})')


def run_git(*args):
    return subprocess.run(('git', *args), capture_output=True, check=True).stdout


def read_version(git, ref):
    revision = f'{ref}:{VERSION_FILE}'
    try:
        return parse_version(git('show', revision))
    except ValueError as error:
        raise ValueError(f'{revision}: {error}') from error


def main(argv=None, *, git=run_git):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--head', default='HEAD', help='branch commit to check')
    parser.add_argument('--target-branch', default='master', help='PR target branch')
    args = parser.parse_args(argv)

    if args.target_branch != 'master':
        print('Version bump check applies only to master-targeted PRs.')
        return 0

    try:
        changed_paths = git('diff', '--name-only', '--no-renames', '-z',
                            f'{MASTER_REF}...{args.head}', '--')
        if not any(is_packaged_path(os.fsdecode(path)) for path in changed_paths.split(b'\0')):
            print('No packaged inputs changed; no version bump required.')
            return 0

        require_version_bump(read_version(git, MASTER_REF), read_version(git, args.head))
    except subprocess.CalledProcessError as error:
        print(f'Version bump check failed: {os.fsdecode(error.stderr).strip()}', file=sys.stderr)
        return 1
    except ValueError as error:
        print(f'Version bump check failed: {error}', file=sys.stderr)
        return 1

    print(f'Plugin version increased relative to {MASTER_REF}.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
