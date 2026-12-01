"""Calibre adapters. Completion callbacks run on background supervisor threads.

GUI callers must marshal callbacks through Qt signals. Timeouts bound this API,
not third-party code: abandoned work is daemonized and may continue until exit.
Do not launch overlapping fetches on the same singleton source after a timeout.
"""

from collections import Counter
from collections.abc import Mapping
import re
import threading
import time
from io import StringIO
from queue import Empty, Queue
from threading import Event, Lock, Thread
import traceback
from types import FunctionType

from calibre.customize.ui import metadata_plugins
from calibre.ebooks.metadata.sources.base import create_log
from calibre.ebooks.metadata.sources.covers import process_result
from calibre.ebooks.metadata.sources.identify import Worker as IdentifyWorker, identify
from calibre.ebooks.metadata.sources.update import patch_plugins
from calibre.utils.imghdr import identify as identify_image

from .model import CoverResult, SourceOutcome, SourceResult, Status, decide_status, is_junk


_active_lock = Lock()
_active = Counter()


def _acquire(name):
    with _active_lock:
        _active[name] += 1


def _release(name):
    with _active_lock:
        _active[name] -= 1
        if _active[name] <= 0:
            del _active[name]


def source_busy(name):
    """True while earlier work for this source is still running, e.g. after a timeout.

    Counts this adapter's operation/download threads and core identify Workers
    (whose `name` is the plugin name), so a retry never overlaps abandoned work.
    """
    with _active_lock:
        if _active.get(name):
            return True
    return any(isinstance(t, IdentifyWorker) and t.is_alive() and t.plugin.name == name
               for t in threading.enumerate())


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
        languages=list(mi.languages or []), identifiers=dict(mi.get_identifiers()),
        comments=mi.comments, relevance=relevance)


def _kwargs(identity, timeout):
    return dict(title=identity.title, authors=list(identity.authors),
                identifiers=dict(identity.identifiers), timeout=timeout)


def safe_patch_plugins():
    """Apply cached source updates; Calibre's updater thread can mutate the cache mid-iteration."""
    try:
        patch_plugins()
    except Exception:
        pass


def select_sources(capability, names=None):
    sources = {}
    for plugin in metadata_plugins([capability]):
        if names is not None and plugin.name not in names:
            continue
        try:
            if plugin.is_configured():
                sources[plugin.name] = plugin
        except Exception as err:
            sources[plugin.name] = SourceOutcome(plugin.name, Status.ERROR, log=traceback.format_exc(),
                                                 error=str(err)[:200] or type(err).__name__, configuration_error=True)
    return sources


def _identify_one(name, log, abort, **kwargs):
    # Calibre checks is_configured before allowed_plugins. Narrow its lookup
    # without changing module globals shared by other identify threads.
    core_globals = identify.__globals__
    enumerate_plugins = core_globals['metadata_plugins']

    def selected_plugins(capabilities):
        return (p for p in enumerate_plugins(capabilities) if p.name == name)

    core_identify = FunctionType(identify.__code__, dict(core_globals, metadata_plugins=selected_plugins),
                                 argdefs=identify.__defaults__)
    return core_identify(log, abort, allowed_plugins=[name], **kwargs)


def _fetch(identity, sources, abort, progress_cb, timeout, covers, cover_cb=None):
    if not isinstance(timeout, Mapping) and timeout <= 0:
        raise ValueError('timeout must be positive')
    safe_patch_plugins()
    capability = 'cover' if covers else 'identify'
    selected = list(sources) if sources is not None else list(select_sources(capability).values())
    shared_abort = abort if abort is not None else Event()
    outcomes = [None] * len(selected)
    payloads = [[] for _ in selected]

    def supervise(index, plugin):
        if isinstance(plugin, SourceOutcome):
            outcomes[index] = plugin
            if progress_cb is not None:
                progress_cb(plugin)
            return
        source_timeout = timeout.get(plugin.name, 60) if isinstance(timeout, Mapping) else timeout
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
                    kwargs = _kwargs(identity, source_timeout)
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
                            _release(plugin.name)
                            download_done.set()

                    _acquire(plugin.name)
                    Thread(target=download, name=f'MetadataMerge-cover-download-{plugin.name}', daemon=True).start()
                    while not abandoned.is_set() and (not download_done.is_set() or not queue.empty()):
                        try:
                            raw = queue.get(timeout=0.02)
                        except Empty:
                            continue
                        item = process_result(validation_log, raw)
                        with publication_lock:
                            if item is not None and not abandoned.is_set() and not shared_abort.is_set() and time.monotonic() - started < source_timeout:
                                source, _, _, _, data = item
                                fmt, width, height = identify_image(data)
                                cover = CoverResult(source.name, width, height, fmt, bytes(data))
                                values.append(cover)
                                if cover_cb is not None:
                                    cover_cb(cover)
                else:
                    raw = _identify_one(plugin.name, log, source_abort, **_kwargs(identity, source_timeout))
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
                _release(plugin.name)
                done.set()

        error = None
        aborted = shared_abort.is_set()
        if not aborted:
            _acquire(plugin.name)
            Thread(target=work, name=f'MetadataMerge-{capability}-{plugin.name}', daemon=True).start()
            while not done.wait(min(0.02, source_timeout)):
                if shared_abort.is_set():
                    aborted = True
                    break
                if time.monotonic() - started >= source_timeout:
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
               for i, p in enumerate(selected)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    return outcomes, payloads


def fetch_all(identity, sources=None, abort=None, progress_cb=None, timeout=60):
    """Return source-ordered outcomes, with isolated abort events and text logs.

    Explicit sources are plugin objects; core still filters disabled/unconfigured
    sources. Defaults are enabled/configured sources, plus error outcomes for
    sources whose configuration check raised. Callback order is completion order,
    not source order. Core normalization (including rating rounding) applies.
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


def fetch_source(identity, name, covers=False, abort=None, progress_cb=None, timeout=60, cover_cb=None):
    """Re-run one source, looked up by name among enabled/configured sources.

    Returns its SourceOutcome (and reports it to progress_cb), with the same
    semantics as fetch_all / fetch_covers. A source that is no longer enabled
    yields an error outcome without running anything. Check source_busy first.
    """
    safe_patch_plugins()
    capability = 'cover' if covers else 'identify'
    source = select_sources(capability, (name,)).get(name)
    if source is None or isinstance(source, SourceOutcome):
        outcome = source if source is not None else SourceOutcome(
            name, Status.ERROR, log=f'{name} is no longer an enabled and configured '
            f'{capability} source, so it was not retried.\n', error='source not enabled')
        if progress_cb is not None:
            progress_cb(outcome)
        return outcome
    outcomes, _ = _fetch(identity, [source], abort, progress_cb, timeout, covers, cover_cb)
    return outcomes[0]
