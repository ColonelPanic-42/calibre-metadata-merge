import os
from pathlib import Path
import pickle
import subprocess
import time

from calibre.customize import ui
from calibre.ebooks.metadata.book.base import Metadata
from calibre.ebooks.metadata.sources.base import Source
from calibre.utils.ipc.simple_worker import start_pipe_worker
from calibre_plugins.calibre_metadata_merge import fetch_worker


def register(request_dir, test_dir):
    with (request_dir / 'request').open('rb') as stream:
        kind, *_ = pickle.load(stream)

    class FixtureSource(Source):
        name = 'M8 fixture'
        capabilities = frozenset({'identify'})

        def identify(self, log, result_queue, abort, title=None, **kwargs):
            if title == 'Book 1' and kind == 'identify':
                raise ValueError('HTTP Error 403: Fixture initial failure')
            child = start_pipe_worker('import os, time; os.setpgrp(); print("ready", flush=True); time.sleep(90)',
                                      stdin=subprocess.DEVNULL)
            assert child.stdout.readline() == b'ready\n'
            target = Path(test_dir) / ('retry' if kind.startswith('retry-') else 'prefetch')
            temp = target.with_suffix('.tmp')
            temp.write_text(f'{os.getpid()} {child.pid}')
            temp.replace(target)
            time.sleep(90)

    fetch_worker.update_sources = lambda: None
    ui._initialized_plugins.append(FixtureSource(None))


def register_cached_source(request_dir, fail_initial=False, source_name='M8 fixture', configured_flag=None):
    with (request_dir / 'request').open('rb') as stream:
        kind, *_ = pickle.load(stream)

    class CachedSource(Source):
        name = source_name
        capabilities = frozenset({'identify', 'cover'})

        def is_configured(self):
            if configured_flag is not None:
                flag = Path(configured_flag)
                if kind == 'retry-metadata':
                    flag.touch()
                if not flag.exists():
                    raise ValueError('malformed source settings')
            return super().is_configured()

        def identify(self, log, result_queue, abort, title=None, authors=None, **kwargs):
            if fail_initial and kind == 'identify':
                raise ValueError('Fixture metadata failed; retry it')
            self.cache_identifier_to_cover_url('shared-id', title)
            metadata = Metadata(title, authors)
            metadata.set_identifier('fixture', 'shared-id')
            result_queue.put(metadata)

        def download_cover(self, log, result_queue, abort, title=None, identifiers=None, **kwargs):
            cached = self.cached_identifier_to_cover_url(identifiers.get('fixture'))
            if cached != title:
                raise ValueError(f'Wrong cache for {title}: {cached}')
            log(f'Reused cache for {cached}')
            if kind == 'cover':
                raise ValueError('Fixture cover failed; retry it')

    fetch_worker.update_sources = lambda: None
    ui._initialized_plugins.append(CachedSource(None))
