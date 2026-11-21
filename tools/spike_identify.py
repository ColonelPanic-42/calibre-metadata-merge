"""Run with calibre-debug -e tools/spike_identify.py -- [--gui]."""

import json
import os
import sys
import time
from io import StringIO
from queue import Empty, Queue
from threading import Event, Lock, Thread

from calibre.customize.ui import metadata_plugins
from calibre.ebooks.metadata.book.base import Metadata
from calibre.ebooks.metadata.sources.base import create_log
from calibre.ebooks.metadata.sources.covers import process_result
from calibre.ebooks.metadata.sources.identify import identify
from calibre.ebooks.metadata.sources.update import patch_plugins


IDENTITY = dict(title='All Systems Red', authors=['Martha Wells'],
                identifiers={'isbn': '9780765397539'}, timeout=30)
OUTPUT_LOCK = Lock()


def describe(mi):
    return dict(title=mi.title, authors=mi.authors, series=mi.series,
                series_index=mi.series_index, tags=mi.tags, publisher=mi.publisher,
                pubdate=repr(mi.pubdate), rating=mi.rating, languages=mi.languages,
                identifiers=mi.get_identifiers(), comments=(mi.comments or '')[:200])


def run_source(plugin, mode):
    buf = StringIO()
    log = create_log(buf)
    abort = Event()
    queue = Queue()
    started = time.monotonic()
    results = []
    error = None
    try:
        if mode == 'core':
            results = [describe(mi) for mi in identify(
                log, abort, allowed_plugins=[plugin.name], **IDENTITY)]
        else:
            if mode == 'direct':
                plugin.identify(log, queue, abort, **IDENTITY)
            else:
                kwargs = dict(IDENTITY)
                if plugin.can_get_multiple_covers:
                    kwargs['get_best_cover'] = False
                plugin.download_cover(log, queue, abort, **kwargs)
            while True:
                try:
                    item = queue.get_nowait()
                except Empty:
                    break
                if mode == 'direct':
                    results.append(describe(item))
                else:
                    cover = process_result(log, item)
                    if cover is not None:
                        source, width, height, fmt, data = cover
                        results.append(dict(source=source.name, width=width,
                                            height=height, format=fmt, bytes=len(data)))
    except Exception as err:
        error = repr(err)
        log.exception('Spike call failed')
    with OUTPUT_LOCK:
        print(json.dumps(dict(source=plugin.name, mode=mode, count=len(results),
                              results=results, elapsed=round(time.monotonic() - started, 2),
                              error=error, log_tail=buf.getvalue()[-6000:]),
                         ensure_ascii=False), flush=True)


def run():
    patch_plugins()
    print('CONTEXT', json.dumps(dict(gui='--gui' in sys.argv,
          browser_worker_env=bool(os.environ.get('CALIBRE_METADATA_BROWSER_WORKER')))), flush=True)
    print('SYNTHETIC_UNKNOWN', json.dumps(describe(Metadata('Unknown'))), flush=True)
    # Avoid overlapping calls on the same singleton plugin between phases.
    for mode, capability in (('core', 'identify'), ('direct', 'identify'), ('cover', 'cover')):
        threads = []
        for plugin in metadata_plugins([capability]):
            thread = Thread(target=run_source, args=(plugin, mode), daemon=True)
            thread.start()
            threads.append((plugin.name, thread))
        deadline = time.monotonic() + 120
        for name, thread in threads:
            thread.join(max(0, deadline - time.monotonic()))
        hung = [name for name, thread in threads if thread.is_alive()]
        if hung:
            print('UNFINISHED', mode, hung, flush=True)
            return


if __name__ == '__main__':
    if '--gui' in sys.argv:
        from qt.core import QApplication, QTimer

        app = QApplication([])
        worker = Thread(target=run, daemon=True)
        worker.start()
        timer = QTimer()
        timer.timeout.connect(lambda: app.quit() if not worker.is_alive() else None)
        timer.start(100)
        app.exec()
    else:
        run()
