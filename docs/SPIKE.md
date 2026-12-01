# M0 — Calibre 9.18.0 feasibility spike

## Scope and reproduction

M0 only: an installable InterfaceAction plugin, a placeholder modal dialog, and
source experiments. Nothing writes metadata or downloads a cover into a library.
No third-party Python dependencies are used by this plugin or harness.

The official Linux x86_64 binary was already installed for this task using:

```sh
mkdir -p ~/opt/calibre ~/calibre-dev/{config,library,evidence}
curl -L --fail https://download.calibre-ebook.com/9.18.0/calibre-9.18.0-x86_64.txz \
  -o ~/calibre-dev/calibre-9.18.0-x86_64.txz
tar xJf ~/calibre-dev/calibre-9.18.0-x86_64.txz -C ~/opt/calibre
export PATH="$HOME/opt/calibre:$PATH"
export CALIBRE_CONFIG_DIRECTORY="$HOME/calibre-dev/config"
calibre-debug --version
# calibre-debug (calibre 9.18)
```

Versioned API verification used the supplied source tree
`~/src/calibre-9.18.0/src/calibre/`, not an unversioned online API reference.
All Calibre invocations that use configuration use the isolated profile above;
the only library used is `~/calibre-dev/library`.

Dev loop (from the repo root):

```sh
export PATH="$HOME/opt/calibre:$PATH"
export CALIBRE_CONFIG_DIRECTORY="$HOME/calibre-dev/config"
calibre-debug -s                       # only if this isolated GUI is running
calibre-customize -b "$PWD/src"
calibre-customize -l
calibredb add --with-library "$HOME/calibre-dev/library" --empty \
  --title 'All Systems Red' --authors 'Martha Wells' --identifier isbn:9780765397539
DISPLAY=:0 calibre --with-library "$HOME/calibre-dev/library"
# Add 'Review metadata from all sources' via Preferences > Toolbars & menus.
QT_QPA_PLATFORM=offscreen calibre-debug -e tests/test_m0.py
QT_QPA_PLATFORM=offscreen calibre-debug -e tools/spike_identify.py \
  > "$HOME/calibre-dev/evidence/spike-plain.log" 2>&1
QT_QPA_PLATFORM=offscreen calibre-debug -e tools/spike_identify.py -- --gui \
  > "$HOME/calibre-dev/evidence/spike-qapp.log" 2>&1
```

Do not repeat `calibredb add` on each iteration. Finish the welcome wizard on the
isolated profile (or cancel it); Calibre may also add its Quick Start Guide.
The skeleton's toolbar action is available for customization, not forcibly
inserted into a user's saved toolbar. M0 used `calibre-customize -b` to build and
install directly from source. For the release zip including `LICENSE`, use
`python3 build.py` from the repository root.

## Installation and real GUI evidence

```text
Plugin updated: Metadata Merge (0, 0, 1)
User interface action Metadata Merge                                        (0, 0, 1)      False
Added book ids: 1
```

`customize/__init__.py:726` defines InterfaceActionBase and resolves
`actual_plugin` as `module:class` in `load_actual_plugin`.
`gui2/actions/__init__.py:82` defines InterfaceAction; `action_spec` supplies the
automatically created `qaction`, which is available in `genesis`. The wrapper
imports no GUI modules. All Qt imports use `qt.core`.

The **full Calibre GUI** ran on DISPLAY=:0 against the temporary library.
To avoid toolbar customization during this check, a `calibre-debug -e` launch
script imported the installed action class, replaced its `initialization_complete`
hook to schedule `self.qaction.trigger()` with QTimer, and then called
`calibre.gui2.main.main(['calibre', '--with-library', temporary_library])`.
This exercises the installed plugin's QAction connection and modal dialog in
the real GUI, not just an independently constructed QDialog. The hook is test
instrumentation outside the repo, not plugin behavior.

Screenshot: `~/calibre-dev/evidence/dialog-open.png` (not committed).
Launch helper: `~/calibre-dev/evidence/open_plugin.py`.
The screenshot shows the dialog label and Close button with the fixture book
visible in the library behind it. GUI startup log:

```text
[2.17] GUI main window shown
[2.34] main UI initialized...
[2.35] Started up in 2.35 seconds with 2 books
```

The offscreen smoke tests cover the Close button and spike normal/empty/error
serialization plus the synthetic Unknown shape:

```text
test_dialog_close_button (__main__.M0Tests.test_dialog_close_button) ... This plugin does not support propagateSizeHints()
ok
test_spike_outcomes (__main__.M0Tests.test_spike_outcomes) ... ok
test_unknown_shape (__main__.M0Tests.test_unknown_shape) ... ok
Ran 3 tests in 0.027s
OK
```

## (a) Single-source identify and normalization

Verified at `ebooks/metadata/sources/identify.py:408`:

```python
identify(log, abort, title=None, authors=None, identifiers=None,
         timeout=30, allowed_plugins=None)
```

**Abort is the second positional parameter.** `allowed_plugins` is a collection
of source **names**. It filters enabled, configured identify plugins. Calling
with one name does not bypass core processing:

1. The core Worker calls `plugin.identify(log, queue, abort, **kwargs)`.
2. Results are sorted with the source's `identify_results_keygen` and duplicate
   title/authors results from that source are discarded.
3. `ignore_fields` is applied; ignoring series resets its index too.
   `relevance_in_source`, `has_cached_cover_url` and `identify_plugin` are set on
   source results; `txt_comments` optionally converts HTML to text.
4. `merge_identify_results` invokes ISBNMerge even with one source. It can merge
   editions, select fields and round ratings. Result attribution therefore must
   not rely on arbitrary auxiliary attributes surviving onto a new merged object.
5. NFC Unicode cleanup, tag mapping/max_tags, dates at or before UNDEFINED_DATE
   to None, publisher/series mapping, surname-first swapping and author mapping
   are applied to the merged list.

`Source.clean_downloaded_metadata` is a separate source-level helper; Google
calls it at `sources/google.py:391`, Amazon through its parsing worker. The
core Worker does not universally invoke it again. Direct calls miss the core
pipeline, even when the plugin already calls its cleaning helper.

Raw log evidence, plain-thread Google core versus direct:

```text
Found 1 results
We have 1 merged results, merging took: 0.00 seconds
```

The JSON records show core count **1**, direct count **2** with the same
title/authors but Google IDs `Zl5s0AEACAAJ` and `6NhzswEACAAJ` and different
publishers. Single-source means source isolation, not raw result preservation.

Source enumeration is `calibre.customize.ui.metadata_plugins(['identify'])` or
`['cover']`. `is_disabled` at `customize/ui.py:191` first checks explicit
`config['enabled_plugins']` overrides, then `config['disabled_plugins']` and
`default_disabled_plugins`. This is **not msprefs**. msprefs contains download
and normalization preferences. In this clean sandbox Google and Amazon.com were
the enabled identify sources; Amazon was not disabled as it is in the user's
profile. It was exercised only because the spike explicitly asks for every
enabled source; no Amazon-specific implementation was added. Edelweiss and
Google Images were initially disabled by default.

## (b) Browser automation from threads

The harness calls `patch_plugins()` before enumeration, matching
`ebooks/metadata/sources/worker.py` (`main`, `single_identify`, `single_covers`).
Bulk download dispatches through `fork_job` in `gui2/metadata/bulk_download.py`;
single-book dispatch does so in `gui2/metadata/single_download.py:461,660`.
That worker machinery is how the stock UI downloads, but is **not required to
enter browser automation from a Python thread**.

Reachability was checked, not inferred solely from the existence of a helper:
`sources/google_images.py` declares `uses_camoufox_worker = True`; its cover
search calls `run_in_browser('google_images', 'search', ...)` at line 217.
`web/automate/metadata.py:1027` uses CALIBRE_METADATA_BROWSER_WORKER if supplied;
otherwise `session_worker.ensure_started()` starts a per-process browser worker
under a lock. The initial harness contexts both printed
`"browser_worker_env": false`. The supplemental Google Images runs likewise
did not set that variable. No `fork_job` was used by these experiments.

Google Images was explicitly enabled in the isolated profile and called in its
own thread, first without QApplication, then with a QApplication event loop on
the main thread (offscreen), to test the alternative to the stock worker path.
Enable it with `calibre-customize --enable-plugin 'Google Images'`; subsequent
full harness runs will then include it in the cover phase.
Evidence files: `google-images-plain.log`, `google-images-qapp.log` under
`~/calibre-dev/evidence/`.

Plain-thread evidence (browser starts, site refuses):

```text
Camoufox ready for metadata downloads in 13.8 seconds
Searching Google failed: Google asked for a CAPTCHA to be solved, probably because too many searches were made. Wait for some time and try again.
No images found for, title: 'All Systems Red' and authors: ['Martha Wells']
```

QApplication-thread evidence (browser starts and downloads):

```text
Camoufox ready for metadata downloads in 16.5 seconds
Downloading 5 covers
Downloaded cover from: https://mpd-biblio-covers.imgix.net/9781250214713.jpg
```

The latter JSON reports **5 validated covers in 19.53s**, including
1556x2475, 1382x2200 and 1800x2863. This disproves the hypothesis that a
GUI-like process must call identify/cover through fork_job to start camoufox.
It does not guarantee success against CAPTCHA/rate limiting. The two initial
full harness runs were launched close together; different network/browser
sessions can explain different results, but the reason for each site's
variation was not independently established.

No missing `browserforge` import occurred and no manual browser install was
needed. After the runs, resources existed at
`~/.local/share/calibre-dbin/{camoufox,browserforge}`; a running
`camoufox/158.0.1-beta.41/camoufox-bin` was observed. We did not capture whether
these resources were downloaded on first use or already cached. A repeated
warning was investigated against `web/automate/camoufox.py:489`: the remote
font-list fetch returned 404 and the code deliberately used its embedded
fallback, not a missing project environment:

```text
Failed to get the list of fonts camoufox 158.0.1-beta.41 reports for linux, using the fallback list instead, with error: HTTP Error 404: Not Found
```

Offscreen Qt also printed GPU/Vulkan context diagnostics in the initial
QApplication run; they did not prevent network results or cover validation.

## (c) Metadata shape and observed results

All full records (including comments[:200], identifiers, elapsed, error and
per-source log tail) are JSON lines in the evidence logs. `create_log` at
`sources/base.py:44` creates a ThreadSafeLog writing to each thread's own
StringIO. Core additionally captures its internal plugin thread's log.
Each harness phase waits at most 120s, reports UNFINISHED if necessary, and
does not overlap later phases on a still-running singleton source. It is a
diagnostic harness, not the M1 cancellation/timeout implementation.

Initial full-run result counts and elapsed seconds:

| Mode/source | Plain thread | QApplication thread |
| --- | --- | --- |
| core Google | 1 / 0.61s | 1 / 0.61s |
| direct Google | 2 / 0.48s | 2 / 0.56s |
| core Amazon.com | 1 / 58.15s | 0 / 14.23s |
| direct Amazon.com | 1 / 10.54s | 0 / 4.27s |

The Amazon empty log says `No matches found with query: ['All', 'Systems',
'Red', 'Martha', 'Wells']`; these are empty results, not a thrown harness error.

Goodreads was easy to install from the Calibre plugin index:

```sh
curl -L --fail https://plugins.calibre-ebook.com/130638.zip -o ~/calibre-dev/Goodreads.zip
calibre-customize -a ~/calibre-dev/Goodreads.zip
# Plugin added: Goodreads (1, 10, 0)
```

It was installed after the initial two full runs. A supplemental QApplication
thread run (`evidence/goodreads_spike.py`, output `goodreads.log`) called core,
direct and covers sequentially on that source. Core returned one result in
1.81s, direct one in 1.68s, cover one in 0.17s. Selected actual JSON fields:

```json
{"title":"All Systems Red","authors":["Martha Wells"],"series":"The Murderbot Diaries","series_index":1.0,"tags":["Science Fiction","Fantasy","Adult"],"publisher":"Tor.com","languages":["eng"],"identifiers":{"goodreads":"33387769","isbn":"9780765397539"}}
```

Direct Goodreads rating was **4.1**, core rating **4**. Direct Amazon rating
was **4.4**, core **4**. `identify.py:329–336` averages valid positive ratings
at most 5 and calls `round()`, even for a single-source result. Downloaded
ratings use 0–5, but library Metadata uses 0–10: bulk worker `worker.py:96`
multiplies by 2 before writing and the single editor `gui2/metadata/single.py:596`
sets its rating widget from `mi.rating * 2`. This explains why displaying raw
download values as library ratings can halve the stars. **Metadata's scale
depends on context**, not just its class.

Actual pubdate reprs (timezone-aware UTC, not dates or strings):

```text
Goodreads: datetime.datetime(2017, 5, 2, 7, 0, tzinfo=datetime.timezone.utc)
Amazon:   datetime.datetime(2017, 5, 2, 0, 0, tzinfo=datetime.timezone.utc)
Google:   datetime.datetime(2017, 5, 2, 7, 18, 17, 88731, tzinfo=datetime.timezone.utc)
```

Google's time-of-day varied between calls. Its tags included the single string
`Androids; Robots & Artificial Intelligences`, not three separate tags. HTML
comments already contain run-together award text, as the PLAN fixture warned.
Missing fields appeared as `None`, empty lists or empty dicts. Series index
was a float when present; it was None for Google. Languages were `['eng']`.

No live junk result was returned by these sources. A deliberately constructed
`Metadata('Unknown')` printed this shape (synthetic evidence, not a network hit):

```json
{"title":"Unknown","authors":["Unknown"],"series":null,"series_index":null,"tags":[],"publisher":null,"pubdate":"None","rating":null,"languages":[],"identifiers":{},"comments":""}
```

The fixture's OpenLibraryPlus identifier-only result remains unverified live;
the built-in Open Library in this profile has **cover only** capability and is
not OpenLibraryPlus. Do not confuse these plugins.

## (d) Per-source covers

`Source.download_cover(log, result_queue, abort, title=None, authors=None,
identifiers=None, timeout=30, get_best_cover=False)` enqueues `(plugin, bytes)`.
The harness mirrors `covers.Worker`: only pass get_best_cover for
`can_get_multiple_covers` sources. It passes every queued result through
`covers.process_result(log, result)` which auto-trims where requested,
identifies/validates the image, rejects dimensions below 50x50, and returns
`(plugin, width, height, format, bytes)` or None. The reported bytes are the
processed bytes, not necessarily the original transport size. Covers may
populate source caches by running identify internally.

`covers.run_download` starts enabled/configured source workers; the public
`covers.download_cover(log, title=None, authors=None, identifiers=None,
timeout=30)` returns only the preferred cover across sources, so it is not the
right API for a per-source cover strip.

Observed validated covers:

| Source/context | Size | Format | Bytes |
| --- | --- | --- | --- |
| Open Library, plain and QApplication | 313x500 | jpeg | 31326 |
| Amazon.com, plain and QApplication | 943x1500 | jpeg | 115880 |
| Goodreads, supplemental QApplication | 1500x2400 | jpeg | 373119 |
| Google Images, supplemental QApplication | 1556x2475 | jpeg | 406068 |
| Google Images, supplemental QApplication | 1382x2200 | jpeg | 447560 |
| Google Images, supplemental QApplication | 1800x2863 | jpeg | 388218 |
| Google Images, supplemental QApplication | 1556x2475 | jpeg | 696009 |
| Google Images, supplemental QApplication | 1556x2475 | jpeg | 404124 |

Google Images plain-thread run returned zero after CAPTCHA, with no raised
harness exception. A zero count is not proof the source found no matching book.

## Limits and next-milestone implications

- Browser success was demonstrated inside a running QApplication, not from a
  fetching feature in the real Calibre main window (M0 has no fetch UI). The
  placeholder action/dialog itself was verified in the full main window.
- Goodreads was only run in the supplemental QApplication context, not the
  initial plain-thread sweep. Google Images was separately tested in both.
- FictionDB, OpenLibraryPlus, ISFDB3, Barnes & Noble, Smashwords and Wikidata
  were not installed/tested; Apple Books was not present. Their PLAN fixtures
  are reference data, not reproduced evidence. Disabled Edelweiss was not run.
- Brisbane local-calendar comparison and live library apply/refresh APIs were
  not tested or used by M0. Those reference API notes remain pending M1/M3.
- No robust abort, forced cancellation, GUI progress signals, source result
  model or apply path is implemented; those belong to later milestones.
- Core single-source results are normalized but lossy (dedup and rating
  rounding). M1 must consciously choose whether matching stock output or
  preserving raw editions/precision is desired, rather than assuming both.
- The installed third-party Goodreads plugin and Calibre's managed browser
  resources are environment-only dependencies, not bundled plugin code.
- Raw evidence and screenshots are intentionally outside git in
  `~/calibre-dev/evidence/`. A clean profile's source set differs from the
  user's configured third-party source set.
