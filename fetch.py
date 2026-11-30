"""Calibre adapters. Completion callbacks run on background supervisor threads.

GUI callers must marshal callbacks through Qt signals. Timeouts bound this API,
not third-party code: abandoned work is daemonized and may continue until exit.
Do not launch overlapping fetches on the same singleton source after a timeout.
"""

import re
import time
from io import StringIO
from queue import Empty, Queue
from threading import Event, Lock, Thread

from calibre.customize.ui import metadata_plugins
from calibre.ebooks.metadata.sources.base import create_log
from calibre.ebooks.metadata.sources.covers import process_result
from calibre.ebooks.metadata.sources.identify import identify
from calibre.ebooks.metadata.sources.update import patch_plugins
from calibre.utils.imghdr import identify as identify_image

from .merge import normalize_identifiers
from .model import CoverResult, SourceOutcome, SourceResult, decide_status, is_junk


class _LogBuffer(StringIO):
    def __init__(self):
        super().__init__()
        self.lock = Lock()

    def write(self, value):
        with self.lock:
            return super().write(value)

    def getvalue(self):
        with self.lock:
            return super().getvalue()


def _error_from_log(text):
    # Core Worker swallows exceptions, but copies their traceback into our log.
    if 'Traceback (most recent call last):' not in text:
        return None
    match = re.search(r'HTTP(?:Error| Error| status)?\s*:?\s*([45]\d\d)\b', text, re.I)
    if match:
        return f'HTTP {match[1]}'
    summaries = re.findall(r'^([\w.]+(?:Error|Exception):[^\n]*)', text, re.M)
    return summaries[-1][:200] if summaries else 'Source failed (see traceback in log)'


def _convert(name, mi, relevance):
    return SourceResult(
        source_name=name, title='' if mi.is_null('title') else mi.title,
        authors=[] if mi.is_null('authors') else list(mi.authors),
        series=mi.series, series_index=float(mi.series_index) if mi.series_index is not None else None,
        tags=list(mi.tags or []), publisher=mi.publisher, pubdate=mi.pubdate,
        rating=float(mi.rating) if mi.rating is not None else None,
        languages=list(mi.languages or []), identifiers=normalize_identifiers(mi.get_identifiers()),
        comments=mi.comments, relevance=relevance)


def _kwargs(identity, timeout):
    return dict(title=identity.title, authors=list(identity.authors),
                identifiers=normalize_identifiers(identity.identifiers), timeout=timeout)


def safe_patch_plugins():
    """Apply cached source updates; Calibre's updater thread can mutate the cache mid-iteration."""
    try:
        patch_plugins()
    except Exception:
        pass


def _fetch(identity, sources, abort, progress_cb, timeout, covers, cover_cb=None):
    if timeout <= 0:
        raise ValueError('timeout must be positive')
    safe_patch_plugins()
    capability = 'cover' if covers else 'identify'
    plugins = list(sources) if sources is not None else [
        p for p in metadata_plugins([capability]) if p.is_configured()]
    shared_abort = abort if abort is not None else Event()
    outcomes = [None] * len(plugins)
    payloads = [[] for _ in plugins]

    def supervise(index, plugin):
        started = time.monotonic()
        source_abort, done = Event(), Event()
        abandoned, publication_lock = Event(), Lock()
        buf = _LogBuffer()
        log = create_log(buf)
        values = []
        failures = []
        validation_buf = _LogBuffer()
        validation_log = create_log(validation_buf)

        def work():
            try:
                if covers:
                    queue = Queue()
                    kwargs = _kwargs(identity, timeout)
                    if plugin.can_get_multiple_covers:
                        kwargs['get_best_cover'] = False
                    download_done = Event()

                    def download():
                        try:
                            plugin.download_cover(log, queue, source_abort, **kwargs)
                        except Exception as err:
                            failures.append(str(err) or type(err).__name__)
                            log.exception('Source fetch failed')
                        finally:
                            download_done.set()

                    Thread(target=download, daemon=True).start()
                    while not abandoned.is_set() and (not download_done.is_set() or not queue.empty()):
                        try:
                            raw = queue.get(timeout=0.02)
                        except Empty:
                            continue
                        item = process_result(validation_log, raw)
                        with publication_lock:
                            if item is not None and not abandoned.is_set() and not shared_abort.is_set() and time.monotonic() - started < timeout:
                                source, _, _, _, data = item
                                fmt, width, height = identify_image(data)
                                cover = CoverResult(source.name, width, height, fmt, bytes(data))
                                values.append(cover)
                                if cover_cb is not None:
                                    cover_cb(cover)
                else:
                    raw = identify(log, source_abort, allowed_plugins=[plugin.name],
                                   **_kwargs(identity, timeout))
                    junk = 0
                    for relevance, mi in enumerate(raw):
                        result = _convert(plugin.name, mi, relevance)
                        if is_junk(result):
                            junk += 1
                        else:
                            values.append(result)
                    if junk:
                        log(f'Dropped {junk} junk result(s) (Unknown title and authors).')
            except Exception as err:
                failures.append(str(err) or type(err).__name__)
                log.exception('Source fetch failed')
            finally:
                done.set()

        error = None
        aborted = shared_abort.is_set()
        if not aborted:
            Thread(target=work, name=f'MetadataMerge-{capability}-{plugin.name}', daemon=True).start()
            while not done.wait(min(0.02, timeout)):
                if shared_abort.is_set():
                    aborted = True
                    break
                if time.monotonic() - started >= timeout:
                    error = 'timed out'
                    break
        if aborted or error:
            with publication_lock:
                abandoned.set()
                source_abort.set()
            log('Fetch aborted by caller.' if aborted else 'Fetch timed out.')
            completed_values = []
        else:
            completed_values = list(values)
        text = buf.getvalue()
        if error is None and not aborted:
            error = _error_from_log(text) or (failures[0][:200] if failures else None)
        if covers:
            text += validation_buf.getvalue()
            text += f'\nValidated {len(completed_values)} cover(s).\n'
        outcome = SourceOutcome(plugin.name, decide_status(len(completed_values), error, aborted),
                                [] if covers else completed_values, text,
                                time.monotonic() - started, error)
        payloads[index] = completed_values
        outcomes[index] = outcome
        if progress_cb is not None:
            progress_cb(outcome)

    threads = [Thread(target=supervise, args=(i, p), daemon=True)
               for i, p in enumerate(plugins)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    return outcomes, payloads


def fetch_all(identity, sources=None, abort=None, progress_cb=None, timeout=60):
    """Return source-ordered outcomes, with isolated abort events and text logs.

    Explicit sources are plugin objects; core still filters disabled/unconfigured
    sources. Defaults are enabled/configured sources. Callback order is completion
    order, not source order. Core normalization (including rating rounding) applies.
    """
    return _fetch(identity, sources, abort, progress_cb, timeout, covers=False)[0]


def fetch_covers(identity, sources=None, abort=None, progress_cb=None, timeout=60, cover_cb=None):
    """Return validated covers. Callback SourceOutcomes expose per-source logs/status.

    Cover callback outcomes have no metadata results; counts are in their logs.
    cover_cb receives each validated CoverResult as it arrives, on a background
    thread, even before its source finishes. Invalid images are skipped.
    Timeout/abort discards partial data from the return value; already streamed
    covers remain valid. No late covers are published after timeout/abort.
    Merge identify identifiers into identity in the caller before calling this.
    """
    _, payloads = _fetch(identity, sources, abort, progress_cb, timeout, covers=True, cover_cb=cover_cb)
    return [cover for source_covers in payloads for cover in source_covers]
