import pickle
import traceback
from pathlib import Path
from threading import Lock

from calibre.ebooks.metadata.sources.update import update_sources

from .config import enabled_sources
from .fetch import fetch_all, fetch_covers, fetch_source, safe_patch_plugins
from .model import SourceOutcome, Status


class WorkerAbort:
    def __init__(self, directory):
        self.path = directory / 'abort'

    def is_set(self):
        return self.path.exists()


def run(directory):
    directory = Path(directory)
    with (directory / 'request').open('rb') as stream:
        kind, identity, names, timeouts, refresh_sources, caches = pickle.load(stream)
    index = 0
    lock = Lock()
    abort = WorkerAbort(directory)

    def publish(kind, value):
        nonlocal index
        with lock:
            temp = directory / 'event.tmp'
            with temp.open('wb') as stream:
                pickle.dump((kind, value), stream)
            temp.replace(directory / str(index))
            index += 1

    def outcome(value):
        publish('outcome', value)

    def cover(value):
        publish('cover', value)

    updated_caches = None
    try:
        if abort.is_set():
            return
        if refresh_sources:
            update_sources()
        safe_patch_plugins()
        capability = {'retry-metadata': 'identify', 'retry-cover': 'cover'}.get(kind, kind)
        sources = [p for p in enabled_sources(capability) if p.name in names]
        for source in sources:
            if cache := caches.get(source.name):
                try:
                    source.load_caches(cache)
                except Exception:
                    traceback.print_exc()
        if kind.startswith('retry-'):
            name, = names
            fetch_source(identity, name, covers=kind == 'retry-cover', abort=abort,
                         progress_cb=outcome, cover_cb=cover, timeout=timeouts)
        else:
            available = {p.name for p in sources}
            for name in names:
                if name not in available:
                    outcome(SourceOutcome(name, Status.ERROR, error='source not enabled',
                                          log=f'{name} is no longer an enabled and configured {kind} source.'))
            if kind == 'identify':
                fetch_all(identity, sources, abort=abort, progress_cb=outcome, timeout=timeouts)
            else:
                fetch_covers(identity, sources, abort=abort, progress_cb=outcome, cover_cb=cover, timeout=timeouts)
        if capability == 'identify' and not abort.is_set():
            updated_caches = {}
            for source in sources:
                try:
                    updated_caches[source.name] = source.dump_caches()
                except Exception:
                    traceback.print_exc()
    except Exception:
        publish('error', traceback.format_exc())
    finally:
        publish('done', updated_caches)
