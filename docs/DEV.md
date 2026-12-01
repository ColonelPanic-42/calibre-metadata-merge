# Development, fetch semantics, comparison and apply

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
TZ=Australia/Brisbane python3 -m pytest tests/test_model.py tests/test_textutil.py tests/test_textutil_edit.py tests/test_state.py tests/test_applyplan.py tests/test_merge.py tests/test_comments_text.py tests/test_failure_text.py tests/test_resources.py tests/test_build.py
calibre-debug -e tests/test_fetch.py
calibre-debug -e tests/test_m0.py
TZ=Australia/Brisbane calibre-debug -e tests/test_grid.py
TZ=Australia/Brisbane calibre-debug -e tests/test_grid_edit.py
TZ=Australia/Brisbane calibre-debug -e tests/test_apply.py
TZ=Australia/Brisbane calibre-debug -e tests/test_covers.py
TZ=Australia/Brisbane calibre-debug -e tests/test_merge_grid.py
TZ=Australia/Brisbane calibre-debug -e tests/test_comments.py
TZ=Australia/Brisbane calibre-debug -e tests/test_failures.py

# The queue suite exercises the installed plugin and its worker subprocesses.
python3 build.py
calibre-customize -a dist/calibre-metadata-merge.zip
TZ=Australia/Brisbane calibre-debug -e tests/test_review_queue.py

# Network-dependent manual run, no library writes:
calibre-debug -e tools/fetch_live.py
```

Run each suite explicitly: M0, adapter and grid tests need Calibre, while the
model/text/state suites run with system Python and import no Calibre/Qt modules.
Tests that exercise working-tree modules load from `src/` without executing the
plugin wrapper. `pytest.ini` makes the root-level `build.py` importable for the
packaging test.

## M2 grid and library boundary

`textutil.py` handles display/comparison/manual parsing without importing Qt or
Calibre. `ResultState` owns selected values (deep copies), source choices and
manual flags. It filters unsuccessful/junk-only outcomes and chooses the lowest
relevance result per successful source. A source take-all skips missing fields;
Current take-all resets **all** rows, including manual edits and missing values.
Series is always a name/index pair. Rating comparison/display rounds half-up to
the nearest half-star; the stored raw value remains untouched.

`apply.read_current` only reads: library ratings are divided by two, undefined
pubdates become None, and naive dates become UTC-aware. The grid displays local
calendar dates. Manual date input is explicitly a local date, so local midnight
is made aware before storage. Current's fixture date is **2017-05-01 00:00+10:00**
(the PLAN only specified May 2017). Language labels use the verified
`calibre_langcode_to_name`, while comparison uses code sets.

The grid's delegate validates before changing ResultState. Rendering is deferred
until Qt closes the editor; invalid edits preserve the previous state and show a
tooltip. Click a source cell or press Enter to select; click its header to take
all. Double-click Result, F2 or Enter starts editing. Missing source cells are
disabled. Chosen values use palette Highlight/HighlightedText; SAME uses disabled
Text. Manual Result values are italic and have a tooltip. There are no fixed
UI colors. Previous remains disabled; covers are a placeholder. M3 enables Apply.

The interface action reads the first selected library book and starts `fetch_all`
on a daemon thread. Source callbacks emit QObject object signals; only queued
GUI-thread slots update the dialog. The signal relay outlives a closed dialog
until fetch returns, and then deletes itself. Cancel/window close sets the shared
abort event and prevents later outcomes being added. `update_sources()` is the
stock nonblocking daemon updater; it is called before fetching, separately from
M1's cached patch application. No database writes occur in M2.

## M3 single-book apply

`applyplan.plan_writes(current, result_values)` is pure. It accepts M2 field keys
(omitted keys are unchanged), compares through the same normalization as the
grid, and returns copied `Write(field, value)` objects. Required title/authors
are validated before **any** writes. Empty optional values clear their fields.
Series name/index are one logical write, with index default 1.0; the adapter
performs consecutive physical `series` then `series_index` calls. A clear resets
the index to 1.0. `apply_plan` returns the physical field names written and does
not access the database at all for an empty plan. Tags, identifiers, comments and
covers are not part of M3's write plan and are preserved.

Ratings follow the verified stock download/database conversion, **int(stars * 2)**,
not `round`: Calibre's rating adapter truncates to an integer. The selected raw
value is used (4.9 -> 9, 4.4 -> 8); display/comparison continues to use M2's
nearest-half-star rule. For example, 4.1 compared with Current 4 is unchanged and
produces no write. Library zero is Calibre's unrated/empty value. Pubdates are
passed as selected aware datetimes; same local date/different time is unchanged.
See PLAN's M3 section for source references and the rating API correction.

Apply is always enabled, including while fetching. An open Result editor is
committed first. Rejected edits remain pending across editor focus loss; Apply
reopens the rejected text rather than silently saving the old value. The action
validates, writes via `db.new_api.set_field`, and calls the stock Edit Metadata
action's `refresh_books_after_metadata_edit`. This refreshes library rows,
current book details, cover browser, tag-browser categories and optional Quickview.
The action then accepts the dialog (which also aborts outstanding fetch work). Empty plans
just accept without writing or refreshing. Invalid required values show an error
and keep the review open. A changed library is rejected. I/O errors also keep the
review open and warn that some fields may already have changed: these individual
field calls do not provide a multi-field rollback transaction.

Title/author sort values and paths are maintained by Calibre's field writers;
the plugin does not issue extra sort/path writes. The API's default
`allow_case_change=True` is retained, matching Calibre: case-only category changes
can affect other books sharing that publisher/author entry.

`test_applyplan.py` covers each field's changed/unchanged behavior, same-day dates,
required-value rejection, optional clears, raw rating conversion, series/index
units and value-copy isolation. `test_apply.py` creates disposable libraries under
`~/calibre-dev`, reads results back, checks title/author sorts, and spies on
set_field to prove unchanged fields/empty plans are not written. It also tests
actual Apply-button validation, row/details refresh, closing, committing open
edits, changed-library rejection and database errors.

M3 checks: 68 pure tests, 8 apply/library tests, 11 grid/library tests, 9 fetch
tests and 3 M0 tests passed. Real-GUI evidence uses the isolated profile and
`~/calibre-dev/library`. The installed QAction opened All Systems Red; a launch
script invoked the Google header's take-all action and clicked the real Apply
button. The library row visibly changed from `All Systems Red` to
`All Systems Red: The Murderbot Diaries`; readback confirmed the new publisher
`Tor Publishing Group`, published date and `eng` language. Apply closed the review
and aborted the other unfinished sources. Evidence (not committed):

- `~/calibre-dev/evidence/m3-library-before.png`, `m3-library-after.png`
- `~/calibre-dev/evidence/m3-row-before.png`, `m3-row-after.png`
- `~/calibre-dev/evidence/m3-review-selected.png`
- `~/calibre-dev/evidence/m3-live-gui.log`, `open_m3.py`

No real user library was accessed. Writes to comments/tags/identifiers and
multiple-book iteration remain later milestones. Database
errors were simulated; no real disk-failure or multi-field rollback was tested.

## M4 covers

The metadata worker starts the cover phase only after `fetch_all` returns and
only if the shared abort is unset. Current identifiers win over identifiers from
successful metadata sources. `fetch_covers` keeps its aggregate return value and
per-source `progress_cb(SourceOutcome)` API, with an optional
`cover_cb(CoverResult)` that streams validated images on background threads before
download completion. A separate daemon downloader and validator retain bounded
timeout/abort behavior. Already streamed valid images remain usable after a
source times out; late images are suppressed and timed-out partials are not in
the aggregate return list. Validation logs are kept separate from plugin-error
logs until the final outcome is assembled.

Calibre's `process_result` tuple reports pre-conversion dimensions/format even
though its data has already passed through JPEG conversion and maximum-cover-size
processing. M4 re-identifies the processed bytes with `utils.imghdr.identify` so
labels and CoverResult metadata match the bytes. The original fixture resolutions
can therefore differ: the default maximum (1650, 2200) yields a 1375×2200 Goodreads
payload from a 1500×2400 download. The strip and planner do not alter those bytes.

All three cover-phase signals are queued to the dialog. The horizontal strip
decodes images only when added on the GUI thread and builds <=150px previews.
Its item payload and pure selection retain the original validated bytes; scaling
is display-only. Current (including a No cover tile) is initially selected and
means no cover write. New images do not reset an existing selection. Clicking a
downloaded cover adds one cover write to the normal plan; applying calls
`new_api.set_cover` and the standard Edit Metadata refresh helper, including
cover browser, details, categories and optional Quickview. Calibre can re-encode
the stored JPEG, so readback tests compare dimensions and representative pixels.

`test_covers.py` checks real mouse selection, labels, current/empty/invalid images,
thumbnail dimensions, byte preservation, progressive status, cancellation and
the two-phase action using queued signals from worker/child threads. Planning
and temporary-library cover tests live in the existing apply suites; fetch tests
also assert streaming before completion, late-callback suppression, independent
source aborts and invalid image rejection. No runtime dependency was added.

M4 checks passed: 70 pure tests, 6 cover-strip/pipeline tests, 12 apply/library
tests, 11 grid/library tests, 13 fetch tests and 3 M0 tests. The fetch suite also
forces a small maximum cover size with a PNG source, verifying that dimensions
and format describe the processed JPEG payload rather than the original image.

Real GUI verification used only the isolated profile and temporary library,
driving the installed QAction and actual thumbnail mouse/Apply actions via
`~/calibre-dev/evidence/open_m4.py`. Google, Goodreads and Amazon metadata completed
before the cover phase. Goodreads, Open Library, Amazon.com and Google Images all
returned covers (8 images total). The final selection was Goodreads, 1375×2200;
the plan contained only `cover`, the review closed, and library readback was
1375×2200 / 373119 bytes. Book details visibly refreshed to the chosen cover.
Clearing then reselecting the focused thumbnail was also checked: no selection
means no hidden cover write, and reselecting restores the chosen bytes.
The source-font-list HTTP 404 used Camoufox's fallback and did not prevent covers.

Evidence (not committed):

- `~/calibre-dev/evidence/m4-dialog-selected.png`, `m4-strip-selected.png`
- `~/calibre-dev/evidence/m4-library-before.png`, `m4-library-after.png`
- `~/calibre-dev/evidence/m4-details-before.png`, `m4-details-after.png`
- `~/calibre-dev/evidence/m4-live-gui.log`, `open_m4.py`

Thumbnails are decoded on arrival, not virtualized by viewport; no stress test
with hundreds of covers was performed. Uncooperative plugin code can still run
in abandoned daemon threads after timeout, as in M1. Disk failures and rollback
were not exercised against real storage.

`tests/test_grid.py` uses a disposable library under `~/calibre-dev`, verifies a
stored library rating of 8 becomes 4 model stars, verifies series' default 1.0,
and compares fixture date display against Calibre's own date helpers. It tests
cell/header/keyboard selection, manual valid/empty/invalid edits, queued delivery,
progressive selection preservation, cancellation and no-selection handling.
The pure tests set/reset TZ themselves; the GUI suite also sets TZ before its
imports. M0's obsolete placeholder-label/Close assertions now check the book
header/Cancel contract; its other tests are unchanged. The unittest runners load
test cases explicitly because `calibre-debug -e` executes in its own namespace.

Grid tests save `~/calibre-dev/evidence/m2-fixtures-light.png` and
`m2-fixtures-dark.png`; create that evidence directory first if needed. Dark uses
Calibre's verified `gui2.palette.dark_palette()` through `app.setPalette`, not an
unverified environment variable. Qt's offscreen backend prints unsupported
`propagateSizeHints()` / `raise()` notices; these are window-manager limitations,
not missing dependencies. The real xcb GUI does not need the offscreen backend.

M2 was rebased onto `origin/devin/m1-fetch-layer` at **8060152**, including the
cover-error queue-drain and translated Unknown fixes; previous suites were rerun
on that base. Results: 34 pure tests, 7 grid/library tests, 9 fetch tests and 3 M0
tests passed. The fixture/state tests were rerun after marking the junk fixture
empty, consistent with M1's output.

The real xcb GUI was opened on `DISPLAY=:0`, with the installed plugin's actual
QAction and the selected All Systems Red book in `~/calibre-dev/library`.
Google, Goodreads and Amazon.com each returned one `ok` result and progressively
added columns. Amazon remains enabled in this isolated profile, unlike the
original PLAN fixture profile. Evidence outside git:

- `~/calibre-dev/evidence/m2-live-dialog.png`
- `~/calibre-dev/evidence/m2-live-desktop.png`
- `~/calibre-dev/evidence/m2-live-gui.log`
- `~/calibre-dev/evidence/open_m2.py` (launch/capture script)

The first launch script selected too early during Calibre startup, whose saved
selection restoration subsequently chose Quick Start Guide. The final script
selects All Systems Red **after** startup and before triggering the QAction;
the saved screenshots show the correct title. The known Camoufox remote font-list
404 used its built-in fallback and did not prevent Amazon succeeding. Other
third-party fixture sources were tested offline only; no metadata apply or cover
UI is implemented or claimed in M2.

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

## Comment images (M6 follow-up)

The comments viewer and the Result editor load an image only from the current
book's library folder (`apply.book_folder`: the library path joined with
`Cache.get_book_path(book_id, unsafe=True)`). `resources.book_image_path` decides
lexically, with no filesystem access, whether a reference can name a file in that
folder: no scheme or `file:` without a host, no backslashes or `//` anywhere (UNC
and network shares), no Windows drive or rooted path outside the folder, and no
`..` escape. Only a path that passes is resolved: `editors.book_image` then
requires `realpath(path)` to be inside `realpath(book_dir)` (symlink escape), a
regular file and at most 32 MiB, and decodes it to a `QImage`: given bytes it cannot
decode, `QTextDocument` would retry the name itself relative to the working
directory. Everything else, and every non-image resource,
is drawn as the `[image] not loaded` placeholder. Image tags are never rewritten.
The log viewer and any widget without a book folder load nothing.

`tests/test_resources.py` covers the lexical policy (POSIX and `ntpath`).
`tests/test_comments.py` builds a temporary library whose book folder holds
`art.png` and `sub/deep.png`, plus `outside.png` beside it and symlinks
`escape.png` and `up/` that point out; it checks the loaded and placeholder sizes
in the viewer and the editor, that the editor keeps every `<img>`, and that blocked
references never call `realpath`, `isfile`, `getsize` or `open`.

"Change size" in the Result editor shows a message and points to the HTML source
tab, for loaded images and placeholders alike. Calibre 9.18.0's own action is broken
for an inline image: `resize_image_at` moves its cursor back with `KeepAnchor`, so
`charFormat()` reads the character before the image. Usually that is text and the
action does nothing (stock Calibre's metadata editor behaves the same); when two
images touch, it gives the second image the first one's source.

## M7 failure chips and logs

`tests/test_failure_text.py` covers chip classification and log rendering in pure
code. `tests/test_failures.py` drives fake sources through the real core identify
and cover code: the chip row, the log dialog (captured log, bold traceback, copy),
metadata and cover retries that now succeed (column or cover added, chip removed),
a retry that still fails, a source disabled before retry, a refused retry while a
timed-out attempt is still running, and closing the review during a retry.

Real GUI verification used the isolated profile and a temporary library
(`~/calibre-dev/library-m7`) on `DISPLAY=:0`, with the installed plugin and
fake sources injected by a launch script outside git
(`~/calibre-dev/evidence/open_m7.py`): Fake ISFDB3 fails with HTTP 403 and then
succeeds, Fake Wikidata always returns HTTP 429, Fake Edelweiss returns nothing and
Fake Google Images fails its first cover download. Chips, log dialogs, copy and both
retries were exercised with real mouse clicks. Screenshots are in
`~/calibre-dev/evidence/m7-*.png` (not committed).
