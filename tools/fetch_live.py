"""Run with calibre-debug -e tools/fetch_live.py in an isolated profile."""

import importlib
import json
from pathlib import Path
import sys
from threading import Lock
import types

from qt.core import QApplication


SRC = Path(__file__).resolve().parents[1] / 'src'
package = types.ModuleType('merge_live')
package.__path__ = [str(SRC)]
sys.modules[package.__name__] = package
fetch = importlib.import_module('merge_live.fetch')
model = importlib.import_module('merge_live.model')
output_lock = Lock()


def report(outcome):
    with output_lock:
        print(json.dumps(dict(source=outcome.source_name, status=outcome.status,
                              count=len(outcome.results), elapsed=round(outcome.elapsed, 2),
                              error=outcome.error, results=[dict(
                                  title=r.title, authors=r.authors, series=r.series,
                                  series_index=r.series_index, rating=r.rating,
                                  publisher=r.publisher, tags=r.tags, languages=r.languages,
                                  identifiers=r.identifiers, pubdate=repr(r.pubdate))
                                  for r in outcome.results]), ensure_ascii=False), flush=True)
        if outcome.error:
            print('LOG TAIL', outcome.source_name, outcome.log[-1500:], flush=True)


if __name__ == '__main__':
    app = QApplication([])
    identity = model.Identity('All Systems Red', ['Martha Wells'], {'isbn': '9780765397539'})
    print('IDENTIFY', flush=True)
    outcomes = fetch.fetch_all(identity, progress_cb=report)
    cover_identity = model.Identity(identity.title, identity.authors,
        model.merge_identifiers_for_covers(identity.identifiers, outcomes))
    print('COVERS', flush=True)
    covers = fetch.fetch_covers(cover_identity, progress_cb=report)
    for cover in covers:
        print(json.dumps(dict(source=cover.source_name, width=cover.width,
                              height=cover.height, fmt=cover.fmt, bytes=len(cover.data))), flush=True)
