"""Decide whether the current master commit should be published as a release."""

import argparse
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from tools.check_version_bump import VERSION_FILE, parse_version


ASSET_PATTERN = 'calibre-metadata-merge-{}.zip'
SEMVER_TAG = re.compile(r'v(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)\Z')


@dataclass(frozen=True)
class ReleaseDecision:
    publish: bool
    version: tuple
    tag: str
    asset: str
    reason: str
    ignored_tags: tuple = ()


def version_text(version):
    return '.'.join(map(str, version))


def release_tag(version):
    return f'v{version_text(version)}'


def parse_release_tag(tag):
    match = SEMVER_TAG.fullmatch(tag)
    if match is None:
        return None
    return tuple(int(part) for part in match.groups())


def decide_release(current_version, tags):
    tag = release_tag(current_version)
    asset = ASSET_PATTERN.format(version_text(current_version))
    release_versions = []
    ignored = []
    exact_tag_exists = False

    for candidate in tags:
        if candidate == tag:
            exact_tag_exists = True
        version = parse_release_tag(candidate)
        if version is None:
            ignored.append(candidate)
        else:
            release_versions.append((version, candidate))

    if exact_tag_exists:
        return ReleaseDecision(
            publish=False,
            version=current_version,
            tag=tag,
            asset=asset,
            reason=f'Release tag {tag} already exists; skipping publish.',
            ignored_tags=tuple(ignored),
        )

    if release_versions:
        highest_version, highest_tag = max(release_versions)
        if current_version <= highest_version:
            current = version_text(current_version)
            highest = version_text(highest_version)
            raise ValueError(
                f'plugin version {current} is not newer than existing release tag '
                f'{highest_tag} ({highest})'
            )

    return ReleaseDecision(
        publish=True,
        version=current_version,
        tag=tag,
        asset=asset,
        reason=f'Publishing release {tag}.',
        ignored_tags=tuple(ignored),
    )


def decision_output(decision):
    return ''.join((
        f'publish={str(decision.publish).lower()}\n',
        f'version={version_text(decision.version)}\n',
        f'tag={decision.tag}\n',
        f'asset={decision.asset}\n',
    ))


def run_git(*args):
    return subprocess.run(('git', *args), capture_output=True, check=True).stdout


def release_tags(git):
    return os.fsdecode(git('tag', '--list')).splitlines()


def main(argv=None, *, git=run_git):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--version-file', default=VERSION_FILE,
                        help='plugin registration file to inspect')
    parser.add_argument('--github-output', help='write release outputs to this file')
    args = parser.parse_args(argv)

    try:
        source = Path(args.version_file).read_bytes()
        try:
            current_version = parse_version(source)
        except ValueError as error:
            raise ValueError(f'{args.version_file}: {error}') from error
        decision = decide_release(current_version, release_tags(git))
    except (OSError, subprocess.CalledProcessError, ValueError) as error:
        detail = error
        if isinstance(error, subprocess.CalledProcessError):
            detail = os.fsdecode(error.stderr).strip() or error
        print(f'Release decision failed: {detail}', file=sys.stderr)
        return 1

    output = decision_output(decision)
    if args.github_output:
        try:
            with open(args.github_output, 'a', encoding='utf-8') as output_file:
                output_file.write(output)
        except OSError as error:
            print(f'Release decision failed: {error}', file=sys.stderr)
            return 1

    for ignored in decision.ignored_tags:
        print(f'Ignoring non-release tag: {ignored}')
    print(decision.reason)
    return 0


if __name__ == '__main__':
    sys.exit(main())
