# Development and M1 fetch semantics

Use Calibre **9.18.0** from `~/opt/calibre`, its versioned source under
`~/src/calibre-9.18.0/src/calibre`, and **only** an isolated configuration and
temporary library. Installation and the real-GUI skeleton check are documented
in [SPIKE.md](SPIKE.md).

## Test commands

From the repository root:

```sh
export CALIBRE_CONFIG_DIRECTORY="$HOME/calibre-dev/config"
export QT_QPA_PLATFORM=offscreen
export PATH="$HOME/opt/calibre:$PATH"

# Development dependency only; no runtime third-party dependency is added.
python3 -m pip install --user pytest
python3 -m pytest tests/test_model.py   # equivalently: pytest tests/test_model.py
calibre-debug -e tests/test_fetch.py
calibre-debug -e tests/test_m0.py

# Network-dependent manual run, no library writes:
calibre-debug -e tools/fetch_live.py
```

Run each suite explicitly: M0 and adapter tests need Calibre, while the model
suite intentionally runs with system Python and imports no Calibre/Qt modules.
`pytest.ini` sets `--confcutdir=tests` so pytest does not collect the plugin root
as a package and execute its Calibre-dependent `__init__.py`. This small test
configuration is necessary for the plain pytest command above; it does not stub
Calibre or modify the production wrapper.

Adapter tests load the working-tree adapter in a synthetic package, so they do
not accidentally test an older installed plugin zip. Fake `Source` subclasses
go through the **real core identify** function. Tests patch its module-local
`metadata_plugins` name, confirmed at `sources/identify.py:436`, as well as the
adapter and covers lookup names. `patch_plugins` is suppressed only in tests.
Default enumeration filtering is tested with an unconfigured fake. Production
uses `metadata_plugins` (already disabled-source filtered) and `is_configured`.

## API contract and choices

`model.py` imports only the Python standard library. `Identity`, `SourceResult`,
`SourceOutcome`, `CoverResult`, `Status`, `is_junk`, `decide_status` and
`merge_identifiers_for_covers` are usable without Calibre. SourceResult pubdates
are returned datetimes (normally timezone-aware UTC), without display conversion.
Ratings are floats on the **downloaded 0–5 scale**, not library 0–10 values.
Core may round an ISBN-pool rating but preserve an unmerged ISBN-less rating;
the adapter never rounds it again. Lists and identifier dictionaries are copied.
Comments are kept as returned by core, without HTML stripping by the adapter;
if the user has enabled core's `msprefs['txt_comments']`, core itself can return
plain text instead of HTML. Relevance is the index in core's returned ordering.

```python
fetch_all(identity, sources=None, abort=None, progress_cb=None, timeout=60)
fetch_covers(identity, sources=None, abort=None, progress_cb=None, timeout=60)
```

- `sources` is an optional iterable of plugin objects. By default both APIs use
  enabled **and configured** plugins. Core identify additionally performs its
  own enabled/configured filtering, even for an explicit source list; do not use
  this parameter to force disabled plugins to run. Explicit cover sources are
  called directly, so the caller owns that selection.
- `patch_plugins()` runs before source enumeration, matching stock worker entry
  points. It applies cached source patches; it is not the network updater.
- Each source has a daemon operation thread and a lightweight daemon supervisor.
  Identify also creates its own internal core Worker. Supervisors poll completion,
  the caller abort and a monotonic deadline at roughly 20ms intervals. A timed-out
  source gets `error='timed out'`; a caller-aborted unfinished source gets
  `status='aborted'`. Completed sources retain their status and data.
- Every source gets an independent Event. Shared abort propagates **only toward**
  those Events. A core source setting its own abort cannot cancel its siblings
  or set the caller's Event. Pre-aborted requests do not start source operations.
- Thread timeouts bound return time, not execution of arbitrary Python/plugin
  code. An uncooperative plugin may continue in a daemon thread. No late data is
  published after a timeout/abort, and partial data from that operation is
  discarded. Avoid overlapping another fetch on the same singleton source until
  abandoned work has stopped. Process isolation/forced termination is not M1.
- Identify outcomes are returned in enumeration order; callbacks occur once per
  source on background **supervisor threads**, including timeout/abort outcomes.
  GUI callers must marshal via Qt signals. Callbacks may run concurrently and
  must return promptly; a blocking callback also delays the synchronous API.
- Junk means an empty/Unknown title AND no authors or exactly `['Unknown']`.
  An identifier alone does not save it. Dropped junk count is appended to the log.
  Status is error if an exception was detected, otherwise ok if a non-junk result
  exists, otherwise empty. Caller abort takes precedence for unfinished sources.

### Logs and swallowed exceptions

`sources/base.py:44` returns `calibre.utils.logging.ThreadSafeLog` at DEBUG level
with a FileStream. `ThreadSafeLog` locks writes and exception output
(`utils/logging.py:219`). We use that factory with a private StringIO subclass
that also locks reads/writes, so a timeout snapshot cannot race a stream write.
Logs are plain text snapshots, not HTML, and do not change after publication.

Core `identify.Worker.run` catches plugin exceptions and calls
`self.log.exception('Plugin', name, 'failed')`. Core identify later copies the
entire internal plugin buffer into the passed per-source log
(`identify.py:502–520`). The fake HTTP 403 test asserts **both** that failure
line and the traceback are present in our returned log.

The adapter treats an actual `Traceback (most recent call last):` marker in the
completed core log as failure, extracts an HTTP 4xx/5xx code where present, then
an exception summary or a generic traceback message. Exceptions reaching our
operation thread are logged and also recorded directly. Thus a core-swallowed
exception is not mistaken for an empty result. This is intentionally conservative:
even a plugin that logs a handled traceback and then returns data yields error
with those results retained. A plugin that silently suppresses failures, or only
prints prose without a traceback, cannot reliably be distinguished from empty;
we do not classify arbitrary occurrences of the word 'failed' as exceptions.
Literal traceback text embedded in metadata could also cause a false positive.
No global monkeypatching of core's Worker or source methods is used in production.

### Covers and identifier policy

Cover source queues are private, and each `(plugin, bytes)` is passed through
`covers.process_result`, verified in v9.18.0 (`sources/covers.py:83`). The adapter
passes `get_best_cover=False` only for sources declaring
`can_get_multiple_covers`, exactly as core's Worker does. Invalid image diagnostics
are retained in logs but skipped, not promoted to a download exception: source
log text is captured before validation so validation's own tracebacks do not
turn an invalid-only result into an error.

`fetch_covers` returns a flat source-ordered `list[CoverResult]`. Its callback
receives a SourceOutcome with status/error/elapsed and the per-source cover log;
`results` is empty because that field holds metadata, not images. The log ends
with `Validated N cover(s).` Thus callback metadata count 0 can coexist with ok.
Use the returned cover list for image counts. Supply `progress_cb` to retain
cover logs, particularly failure/timeout diagnostics; they are not in the image
dataclasses.

The caller chooses the identifiers used for covers. The pure
`merge_identifiers_for_covers(current, outcomes)` copies current values and adds
missing keys, first outcome/result encountered wins; it never overwrites current
values and ignores junk results. The live runner demonstrates this policy.

## M1 verification evidence

```text
tests/test_model.py ...............                                      [100%]
============================== 15 passed in 0.03s ==============================

Ran 9 tests in 1.958s
OK

Ran 3 tests in 0.031s
OK
```

The adapter suite includes success, empty, HTTP and ordinary exceptions, junk,
NFC and ignored publisher cleanup, undefined dates, both rating merge paths,
own-event cancellation isolation, caller abort, hard timeout with a concurrently
successful source, empty selections/configuration filtering, valid/garbage cover
images and cover timeout/abort with an unaffected successful sibling.

Live run output was saved outside git at
`~/calibre-dev/evidence/m1-live.log`. Summary of actual records:

| Identify source | Status | Results | Seconds | Selected values |
| --- | --- | --- | --- | --- |
| Google | ok | 1 | 0.82 | All Systems Red: The Murderbot Diaries; Tor Publishing Group; eng; google:Zl5s0AEACAAJ |
| Goodreads | ok | 1 | 2.02 | All Systems Red; The Murderbot Diaries [1.0]; Tor.com; rating 4.0; eng; goodreads:33387769 |
| Amazon.com | ok | 1 | 27.88 | All Systems Red: The Murderbot Diaries; The Murderbot Diaries [1.0]; Tordotcom; rating 4.0 |

Goodreads returned tags Science Fiction, Fantasy, Adult and pubdate
`datetime.datetime(2017, 5, 2, 7, 0, tzinfo=datetime.timezone.utc)`.
Google returned the five fixture tags, including the unsplit semicolon tag,
and pubdate
`datetime.datetime(2017, 5, 2, 7, 34, 12, 741244, tzinfo=datetime.timezone.utc)`.
These broadly match PLAN's Google/Goodreads fixtures; core rounds Goodreads'
parser rating 4.1 to 4.0, as established in M0. Amazon remains enabled only in
this isolated profile, not necessarily in the user's settings.

Live validated covers (all jpeg):

```text
Goodreads      1500x2400  373119 bytes
Google Images  1556x2475  406068 bytes
Google Images  1800x2863  388218 bytes
Google Images  1556x2475  696009 bytes
Google Images  1382x2200  447560 bytes
Google Images  1556x2475  404124 bytes
Amazon.com      943x1500  115880 bytes
Open Library    313x500    31326 bytes
```

Goodreads and Open Library match the fixture sizes. Google Images succeeded
here, unlike the user's original browser-worker failure. The known camoufox
font-list 404/fallback warning from M0 recurred; browser startup completed in
12.4s and the cover download succeeded. No live HTTP exception, timeout or junk
result occurred; those paths are covered by fakes through core. Other third-party
fixture sources were not installed or re-tested. No new GUI surface or library
write is part of M1, and no visual GUI check was performed for this milestone.
