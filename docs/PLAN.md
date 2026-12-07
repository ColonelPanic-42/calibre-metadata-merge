# Implementation plan

## Architecture and repo layout

The plugin runtime lives in `src/`. The build script archives its contents at the zip root, excluding Python caches, and adds the repository's `LICENSE`.

```text
src/
  plugin-import-name-calibre_metadata_merge.txt   (empty file; enables multi-file plugin imports)
  __init__.py     InterfaceActionBase wrapper only; no GUI imports
  ui.py           InterfaceAction: action_spec, genesis, launch dialog
  config.py       JSONConfig prefs ('plugins/calibre_metadata_merge')
  fetch.py        adapter: per-source fetch in threads, per-source logs, covers
  fetch_worker.py, worker_process.py   isolated Calibre fetch processes and cancellation
  worker_main.py  pipe worker entry point; waits for the fetch request
  model.py        pure: SourceResult, SourceOutcome, FieldValue, ResultState, merge rules
  merge.py        pure: tag, identifier and comments merge operations
  textutil.py     pure: html to text, previews, value normalisation
  resources.py    pure: comment-image path policy
  applyplan.py    pure: diff Current vs Result into a list of field writes
  apply.py        adapter: execute a plan via db.new_api
  dialog.py       main dialog
  grid.py         grid widget, cells, tag/identifier chips
  mergecells.py   merge-row controls
  coverstrip.py   horizontal single-selection cover previews
  editors.py      comments editor panel
  logview.py      failure chip row and per-source log dialog
tests/          pytest for pure modules; calibre-debug tests for adapters and GUI
build.py        zips the plugin
docs/PLAN.md, docs/SPIKE.md
```

From the repo root, build and install with `python3 build.py` and `calibre-customize -a dist/calibre-metadata-merge.zip`. For a source-only development install, Calibre can also build and load `src/` with `calibre-customize -b src`.

## Milestones

### M0: environment and feasibility spike

- Install Calibre 9.18.0 in the sandbox (the official Linux binary installer, pinned to that version). Document the exact steps. For headless Qt use `QT_QPA_PLATFORM=offscreen`. Confirm `calibre-debug -e script.py` runs.
- Skeleton plugin: installs, adds an action, opens an empty dialog.
- Spike script: for the fixture book (title All Systems Red, author Martha Wells, isbn 9780765397539), call the core identify function once per enabled source with that source as the only allowed plugin, each in its own thread, and print the results and logs.
- Questions to answer in `docs/SPIKE.md`: (a) does the single-source option exist in 9.18.0 and what is its exact signature; (b) do the browser-automation based sources (the log shows calibre/web/automate) work when called from a thread in the GUI process, or only via the worker machinery used by bulk download; (c) what the returned Metadata objects look like, including how junk results (title and authors both Unknown) appear; (d) how covers are fetched per source.
- If the sandbox cannot reach the metadata sites, say so and rely on the fixtures below for everything except (a) and (b).

Acceptance: skeleton installs and opens; SPIKE.md answers (a) to (d) with evidence or states plainly what could not be tested.

### M1: fetch layer

- `fetch.py` exposes `fetch_all(identity, sources=None, abort=None, progress_cb=None, timeout=60)` returning one `SourceOutcome` per source: status (running, ok, empty, error, aborted), results list, log (plain text; HTML rendering in M7), elapsed seconds and short error reason.
- Each source runs in its own thread with its own thread-safe log and its own abort Event. A caller's shared abort propagates to those events, never the other way around: core identify may set a source event itself. A slow or hung source must not block the others; a hard timeout marks it as error. Daemonized third-party code cannot be forcibly killed by Python threads.
- Apply the same normalisation the core pipeline applies to results (as found in M0). Drop junk results.
- Respect Calibre's own enabled/disabled source settings by default. The user's setup has Amazon.com disabled.
- Covers: fetch from each cover-capable source, returning source name, width, height, format and bytes; skip invalid images.
- Pure model types hold plain Python values only (including timezone-aware datetime, float and bytes), so tests do not need Calibre. Downloaded rating values remain on the 0–5 scale.
- Tests: fake sources that succeed, return nothing, raise, return junk, and hang (abort test).

Acceptance: tests pass; with real sources reachable, the fixture book produces per-source outcomes broadly matching the fixtures section.

### M2: grid with single-value rows

- Dialog layout: header (book title/author, position in queue), the grid, cover strip placeholder, status chip row, footer buttons (Previous, Cancel, Apply and next).
- Rows: title, authors, series (name plus index as one unit), publisher, published, rating, languages. Later milestones add tags, identifiers, comments.
- Columns: Field, Current, one per source that returned data, Result. Sources with no results are hidden from the columns (they appear in the chip row, see M7).
- Click a source cell to copy it to Result and mark it selected. Default selection is Current for every row.
- Cell states: same as Current is dimmed; source has nothing is a dash and not clickable; differs from Current is normal weight; selected is highlighted.
- Column header action: 'Take all from this source', including the Current column (this replaces any separate reset button).
- Result cells are editable by hand. Editing marks the row as a manual value.
- Use the Qt palette and theme colours, not hard-coded colours, so KDE and Calibre dark themes work. Keyboard: arrow keys move, Enter selects.
- Tests: selection logic in pure code; offscreen Qt smoke test that builds the dialog from fixtures, simulates clicks, and asserts Result values.

Acceptance: with fixture data the grid renders, hidden/dimmed/dash states are correct, selection and 'take all' work, manual edit works.

### M3: apply

- `applyplan.py` compares Current and Result with `textutil.normalized` and returns `Write(field, library_value)` only for changed M2 fields. Empty title/authors reject the entire plan before writing. Other empty values clear fields; an empty series becomes `(None, 1.0)`. A series write carries name and index as one unit, including index-only changes. Pubdate remains the selected aware datetime; same local calendar dates produce no write.
- Rating conversion (verified v9.18.0): stock download paths multiply source stars by 2 (`sources/worker.py:96`, `gui2/metadata/single.py:596`); the database rating adapter **truncates** with `int`, not `round` (`db/write.py:114–122,195–198`). The single editor's `RatingEditor.rating_value` also calls `int` (`gui2/widgets2.py:408–417`), with additional whole-star flooring when half-stars are disabled. The planner uses `int(stars * 2)` for library half-star units, preserving raw source values until planning. Thus 4.4 writes 8, not 9; this differs from the grid's display-only nearest-half-star comparison rule.
- `apply.apply_plan` uses verified `db.new_api.set_field(name, {book_id: value})` (`db/cache.py:2186–2250`); series and series_index are separate consecutive calls, name first. It returns the physical field names written; an empty plan makes no calls. No cover writes until M4. `set_field` updates paths/dirty state and invokes field writers; the title writer recomputes title sort (`db/write.py:250–254`), and changed author links recompute author sort (`write.py:522–524`), so no extra sort writes are required. These calls are not a multi-field transaction; an I/O failure can leave partial changes.
- 'Apply' is always enabled for the single book; invalid required values show an error and keep the review open, while an empty plan simply closes. Rejected manual edits remain pending even if focus loss closes the editor before Apply: Apply reopens that field with the rejected text until it is corrected or explicitly replaced/reset. Guard against a changed library before applying.
- After nonempty successful writes, use `gui.iactions['Edit Metadata'].refresh_books_after_metadata_edit([book_id])`, verified in `gui2/actions/edit_metadata.py:539–548` and reused by stock `gui2/init.py:777` / `gui2/changes.py:53`. It calls model `refresh_ids`, `refresh_cover_browser`, model `current_changed` (book details), `tags_view.recount_after_metadata_edit()` (categories), and optional Quickview refresh. A row-only refresh leaves tag-browser publisher/author/language categories stale. Empty plans and validation/write failures do not invoke this helper.
- Tests with a temporary library: create a book with known metadata, apply a plan, read back and assert; assert unchanged fields are not written.

Acceptance: tests pass; the user can apply a result to a real book in the GUI (manual check).

### M4: covers

- Cover strip below the grid: Current plus one thumbnail per fetched cover, labelled with source and pixel size. Click to select. Default is Current. Selected cover is applied with the rest.
- After all metadata outcomes finish, the same background worker merges identifiers from **ok** outcomes into Current (without overriding existing keys), then fetches enabled/configured cover sources. Cover downloads have independent abort events and the shared caller abort. `fetch_covers(..., cover_cb=...)` streams each validated `CoverResult` before its source finishes; `progress_cb` still reports per-source outcomes/logs. Validation has a separate log so invalid-image tracebacks do not count as plugin failures. A daemon downloader lets validation stream while the supervisor still bounds hung downloads/validation. No new callbacks after timeout/abort; already streamed valid covers remain selectable, although timed-out/aborted partials are omitted from the aggregate return value.
- GUI delivery is explicitly queued through `FetchSignals.cover_started`, `.cover`, `.cover_outcome`; widgets and display decoding run only on the GUI thread. The status reports completed cover sources and received cover count; empty/error cover outcomes appear in the chip row (M7). Closing aborts both phases and skips covers if metadata was cancelled.
- Current cover uses verified `db.new_api.cover(book_id)` (`db/cache.py:1573–1615`), returning bytes or None without creating a temporary cover path. `get_metadata(book_id, get_cover=True, cover_as_data=True)` is also valid (`cache.py:1503–1537`), but a separate bytes read avoids adding covers to metadata SourceResult. A missing Current cover shows a No cover tile.
- `coverstrip.py` decodes each image when added, keeps only an aspect-preserving <=150px thumbnail for display, and never replaces the original CoverResult bytes with thumbnail data. Single selection updates pure `ResultState.selected_cover` (None = Current). `plan_writes(..., selected_cover=...)` appends `Write('cover', exact_bytes)` only for a non-current selection; selecting Current means leave the existing cover untouched, not remove it.
- API correction found during real-GUI verification: `sources/covers.py:88–105` measures format/dimensions **before** `save_cover_data_to` converts to JPEG and applies `tweaks['maximum_cover_size']` (`utils/img.py:296–390`). Its tuple can therefore misdescribe its own returned bytes. The adapter re-reads processed headers with verified `calibre.utils.imghdr.identify(data)` (`utils/imghdr.py:42–51`), so CoverResult/strip dimensions and format describe the actual payload. Fixture dimensions below are original download resolutions; for example the isolated profile's `(1650, 2200)` maximum makes Goodreads 1500×2400 become 1375×2200 before display/apply. This is Calibre validation processing, not thumbnail scaling.
- Applying a cover uses verified `db.new_api.set_cover({book_id: data})` (`db/cache.py:2509–2526`), which invalidates registered cover caches and updates the cover field. Calibre may process/re-encode the stored JPEG via `db/backend.py:2221–2251` / `utils.img.save_cover_data_to`, so database tests compare decoded dimensions/pixels, while spies assert the exact selected bytes reach set_cover. The existing stock `refresh_books_after_metadata_edit` calls `refresh_cover_browser` and model `current_changed` (`gui2/actions/edit_metadata.py:539–548`), refreshing cover browser and book details after cover-only writes too. Unselected means no set_cover call.

Acceptance: selecting and applying a cover works; unselected means the cover is untouched.

### M5: merge rows (tags, identifiers, comments)

- Tags: cell shows each tag as a toggle chip. Clicking the cell background replaces Result tags with that source's tags; clicking a chip adds or removes that tag. De-duplicate case-insensitively. Keep tag text exactly as given (for example 'Androids; Robots & Artificial Intelligences' is one tag).
- Identifiers: key:value chips. Result starts as Current's identifiers. Clicking a source chip adds that identifier. Same key with a different value is flagged as a conflict and selecting one replaces the other. Click a Result chip to remove its key, just as with tags.
- Type comma-separated tags or one `key:value` identifier below the Result chips and press Enter to add them. Identifier values can contain commas. Duplicate values do not add another chip. A typed identifier with a different value replaces that key and is flagged against any other column with a competing value.
- Normalize valid `isbn` values to compact ISBN-13 for display, selection and comparison; keep invalid values unchanged. Identify and cover requests retain the original identifiers for source cache lookups. The pure normalization matches Calibre 9.18.0's `check_isbn` and `normalize_isbn` (`ebooks/metadata/__init__.py:443–476`). An unchanged library ISBN is not rewritten solely to change its format; new or changed valid ISBNs are written as ISBN-13.
- Comments: click replaces Result; shift-click (or a '+' button) appends with a paragraph break. Result stays hand-editable (see M6).
- These three rows must look and feel different from single-value rows (chips), so the click model is clear.
- Take all replaces tags and comments (including empty values) but adds identifiers to Result. The Current header does not remove extra identifier keys. M6 replaced the M5 plain-text Result comments editor with Calibre's rich editor.
- Verified library writes use `set_field(name, {book_id: value})` (`db/cache.py:2186`). Pass tags as a list, so the semicolon in the Google tag is not a separator. Calibre's tag writer normalizes whitespace and replaces commas (`db/write.py:94–106`); with `allow_case_change=False`, it also reuses spelling of existing library-wide tags rather than renaming them for other books. The grid and planner preserve the supplied tag text.
- Pass the **full merged identifier dict**: Calibre's identifier writer replaces the stored mapping and removes absent keys (`db/write.py:545–569`). Apply reads the live dict with `field_for('identifiers', book_id)` (`db/cache.py:1040`) and applies only the review's additions, replacements and removals, preserving newer changes to untouched keys. The comments adapter preserves HTML and interior whitespace, strips outer whitespace, and clears empty values to None (`db/write.py:36–44,180–182`). No unchanged merge fields are written.

Acceptance: pure-code tests for each merge rule; GUI smoke test for chip toggling.

### M6: comments preview, expand and editor

- Source comments are HTML. Cell preview is plain text: convert block tags (p, br, div, li, h1 to h6, hr) to newlines first, strip tags, decode entities, collapse whitespace, clip to about 120 characters with an ellipsis. Show a small HTML badge when the raw string contains markup.
- Expand control per cell opens a read-only rendered HTML view (QTextBrowser; no web engine, no remote resource loading).
- The Result comments cell opens an editor panel using Calibre's own comments editor widget (`calibre.gui2.comments_editor.Editor`, verified in 9.18.0: its `.html` property gets and sets HTML, and the stock `CommentsEdit` feeds it `calibre.library.comments.comments_to_html(value)`) so the user gets the same WYSIWYG editing as the stock metadata dialog. The editor normalises markup (for example `b` becomes `strong`, `i` becomes `em`, and the body is wrapped in a `div`), so an edited value is not byte-identical; an untouched Result is kept exactly. It needs `calibre.gui2.Application` (theme helpers), which Calibre's GUI always provides; tests that open it must create that rather than a plain `QApplication`. The plugin subclasses it (`Editor.editor_class`) so the editor, like the viewer, loads only images inside the current book's library folder: fetched comments can name remote, network-share or local paths. The stock editor's base URL is the book folder (`db.abspath(id_, index_is_id=True)` + `metadata.html`) and its `loadResource` opens any local or network-share path; it does not fetch `http(s)`. The plugin decides lexically first (pure `resources.py`: no host, no UNC or `//`, no backslashes, no `..` escape), so a blocked path is never resolved or opened, then requires the `realpath` to stay inside the folder (symlinks). Everything else gets a visible "[image] not loaded" placeholder PNG: returning nothing lets `QTextDocument` read local files and network shares itself. Image tags stay in the HTML unchanged. The book folder comes from `Cache.get_book_path(book_id, unsafe=True)` (verified in 9.18.0: relative path with OS separators, or None) joined to `backend.library_path`. Images Qt cannot decode also get the placeholder, because otherwise `QTextDocument` retries the name relative to the working directory. Calibre's image "Change size" action fits the loaded image's pixel size (wrong for a placeholder) and in 9.18.0 reads the format of the character before the image (it does nothing, or with two adjacent images gives one the other's source), so the plugin's editor shows a message instead and points to the HTML source tab.
- Row height for comments is clamped to about three lines.

Acceptance: preview and badge logic tested in pure code with the fixture comments; editor round-trips HTML (manual check).

### M7: failure chips and logs

- Chip row under the grid: one chip per failed source (error with short reason, for example HTTP 403) and a quieter list of sources hidden for returning nothing.
- Clicking a chip opens that source's log in a dialog (rendered HTML log, copy button) with a 'Retry this source' button that re-runs only that source and, if it now returns data, adds its column.

Acceptance: with fake failing sources, chips appear and the log dialog shows the captured log and traceback; retry works.

Implementation notes (verified against v9.18.0):
- `create_log(ostream)` in `sources/base.py` returns a `ThreadSafeLog` whose output is plain text, and core identify's `Worker.run()` (`identify.py`) records plugin exceptions with `log.exception('Plugin', name, 'failed')`, so the traceback is already in each per-source snapshot. The plugin does not use Calibre's `HTMLStream`; `textutil.log_html` escapes the plain snapshot into a `<pre>` block (fetched text is never interpreted) with tracebacks and source banners in bold. It is shown in the same `OfflineBrowser` as the M6 preview, so no resource is ever loaded. Calibre's own `LogViewer` (`gui2/metadata/single_download.py`) has the same shape: a `QTextBrowser` with a copy button.
- The chip row (`logview.FailureChips`) groups failed metadata/cover sources (error or aborted, labelled with the short reason) above a quieter "No results" row (empty, or ok with only junk). Pure classification is `model.failure_chips`.
- Retry (`fetch.fetch_source`) looks the source up again among enabled/configured sources and runs it alone through the same code path as `fetch_all`/`fetch_covers`; a cover retry reuses the identifiers merged from ok metadata outcomes. Results come back by queued signals into the existing `add_outcome`/`add_cover_outcome`, which replace that source's outcome, so a retry that now returns data adds its column (or covers). A source whose earlier work is still alive, such as an abandoned timed-out thread (core identify `Worker` threads included), is refused with a note rather than run twice concurrently. Retry waits until the initial metadata and cover phases have finished (so a metadata retry never overlaps that source's automatic cover download), and is disabled once a source has data (a column, or an ok cover download), because re-running it would replace a column the user may have picked from or duplicate covers. A cover retry merges identifiers from ok outcomes in source order, as the original cover phase does. Closing the review aborts a pending retry.

### M8: multiple books, config, packaging

- Multi-book: queue of selected books with Previous/Next. While the user reviews book N, fetch for book N+1 in the background (bounded concurrency). Closing the dialog aborts all pending fetches cleanly.
- Config (Preferences, Plugins, Customize): source list (default is Calibre's enabled set), per-source timeout, remember dialog size and column widths.
- Packaging: `build.py` produces the plugin zip; README with install and usage; version number in the plugin class.
- Final pass: README lists limitations and the manual test checklist results.

Acceptance: queue works with 3+ books; no thread or process left running after close; zip installs on a clean Calibre profile.

Implementation notes:
- Previous/Next preserve unapplied drafts. Apply and next writes the current book only and revisiting it reads a fresh Current snapshot. The current and next books are scheduled first; a two-slot job pool is shared by initial downloads, prefetch and retry.
- In M8 the threaded M1 adapter runs inside a separate Calibre process per phase or retry, never inside the GUI. The dialog signals abort, cancels queued jobs and joins the pool after its workers and their process trees have stopped. M7's guard against retrying while the initial phases run still applies; abandoned M1 threads can no longer keep the GUI retry blocked after that worker exits.
- The GUI calls Calibre's `env_for_metadata_jobs()` only when a fetch request includes a configured browser-backed source, then shares the endpoint with fetch processes, including prefetches and retries. Calibre owns that browser worker outside the plugin's process trees, so closing a review does not interrupt it. If Calibre cannot provide an endpoint, its sources can still fall back to a job-local browser.
- The review follows the cache handoff in Calibre 9.18.0's `ebooks/metadata/sources/worker.py:single_identify/single_covers`, but calls `Source.dump_caches()` and `Source.load_caches()` only on the sources selected for that request. A failed cache hook does not block other sources. The review keeps these caches per book for retries as well.
- v9.18.0 worker API: `utils/ipc/simple_worker.py:start_pipe_worker(command, env=None, priority='normal', **process_args)` returns a subprocess using Calibre's headless executable; `utils/ipc/worker.py:main` executes the command for `--pipe-worker`. The command explicitly imports `calibre.customize.ui` to initialize installed plugins. `web/automate/worker.py:start_worker` closes its browser server when stdin closes; Camoufox uses a separate process group in the same POSIX session, and a Windows Job Object (`web/automate/camoufox.py`). The plugin contains each fetch in a POSIX session or Windows Job Object. On POSIX, a plugin that intentionally daemonizes into a new session is outside that session's control.
- v9.18.0 customization API: the wrapper returns true from `is_customizable()`, a QWidget from `config_widget()`, and saves it in `save_settings(config_widget)`; Calibre's `Plugin.do_user_config` calls the latter only on acceptance (`customize/__init__.py`). `JSONConfig` inherited context-manager semantics batch writes and commit on exit (`utils/config.py`). `metadata_plugins` yields enabled sources matching any requested capability; the adapter filters `is_configured()` separately (`customize/ui.py`).

## Out of scope

Changing Calibre core, editing metadata inside book files, custom columns, undo history, Amazon sources, and anything that needs a fork.

# Reference

## Calibre API notes (all verify against v9.18.0)

These are from memory. Confirm each before use.

- Plugin packaging: multi-file plugins need the empty file `plugin-import-name-<name>.txt` and import via `calibre_plugins.<name>.<module>`. The wrapper class in `__init__.py` is an `InterfaceActionBase` with `actual_plugin = 'calibre_plugins.<name>.ui:<Class>'`; the real `InterfaceAction` lives in `ui.py`. Documented in the tutorial.
- Qt: import from `qt.core`.
- Source plugins: base class `calibre.ebooks.metadata.sources.base.Source`. Methods: `identify(log, result_queue, abort, title=None, authors=None, identifiers=None, timeout=30)` and `download_cover(log, result_queue, abort, title=None, authors=None, identifiers=None, timeout=30, get_best_cover=False)`. Only pass `get_best_cover` to sources with `can_get_multiple_covers` (as core's cover Worker does).
- Core merge (verified v9.18.0): `identify(log, abort, title=None, authors=None, identifiers=None, timeout=30, allowed_plugins=None)` in `calibre/ebooks/metadata/sources/identify.py`. Abort is the second positional argument; `allowed_plugins` contains source names but Calibre checks `is_configured()` before testing that list. The adapter narrows the enumeration for each call without modifying Calibre's shared registry or bypassing duplicate filtering, ISBNMerge and post-merge cleanup. See SPIKE.md for the cleanup inventory and observed rating rounding.
- Enumerating sources: `calibre.customize.ui.metadata_plugins(['identify'])` and `['cover']` yield enabled sources only. Use `calibre.customize.ui.is_disabled`, not `msprefs`: it checks `config['enabled_plugins']` overrides, `config['disabled_plugins']` and `default_disabled_plugins`. `msprefs` holds download/merge preferences.
- Bulk download internals worth reading: `calibre/gui2/metadata/bulk_download.py`, `calibre/ebooks/metadata/sources/worker.py`, and `calibre/web/automate/` (browser-based workers, camoufox, which the user's log shows failing with a missing `browserforge` module for Google Images).
- Reference UI code: `calibre/gui2/metadata/diff.py` (CompareSingle and CompareMany; reference only, they are built for exactly two Metadata objects), `calibre/gui2/metadata/single_download.py`, `calibre/gui2/comments_editor.py`.
- Library access: `gui.current_db.new_api` with `get_metadata(book_id, get_cover=True, cover_as_data=True)`, `set_field(name, {book_id: value})`, `set_cover({book_id: data})`. M2 verifies `get_metadata(book_id)` (`db/cache.py:1503`) returns library rating on **0–10**, timezone-aware pubdate and series index defaulting to **1.0** when named (`cache.py:474–507`); `apply.read_current` converts rating to model stars. Selected ids via `gui.library_view.get_selected_ids()` (`gui2/library/views.py:1676`); refresh with `gui.library_view.model().refresh_ids([...])`. Series needs `series` and `series_index`. Merge identifiers in Result before writing; the database replaces the dict with what is passed (see M5). Languages are stored as ISO 639-2 codes, not display names; display with `calibre.utils.localization.calibre_langcode_to_name(code)`.
- GUI fetching: `ebooks.metadata.sources.update.update_sources(wait_for_completion=False)` starts a daemon updater and returns immediately by default (`update.py:160`), as used by `gui2/metadata/single.py`. M8 starts it in the first metadata worker, not in the GUI, so it cannot outlive the review; the best-effort update can be interrupted when the worker exits. M1's `patch_plugins()` applies cached patches before the GUI snapshots source names and independently in each fetch worker (including before cover enumeration).
- Logging: per-source `ThreadSafeLog` from `sources.base.create_log` captured as plain text; rendered as escaped HTML by the plugin (M7), not via `HTMLStream`.
- Threads: Python threads for fetching, results to the GUI by Qt signals only.

## Field rules

| Field | Click behaviour | Notes |
| --- | --- | --- |
| Title, publisher | replace | NFC and collapsed whitespace comparison; case-sensitive. Google titles may carry a subtitle |
| Authors | replace | list of names; element-wise NFC/whitespace comparison; display joined with ' & ' |
| Series | replace | name and index are one unit; NFC/whitespace/casefold name comparison, exact numeric index; absent index with name means 1.0 |
| Published | replace | compare and show by calendar date in local time (see traps) |
| Rating | replace | model stars 0–5; compare/display rounded to nearest half-star without changing raw value |
| Languages | replace | both sources and Current contain ISO 639-2 codes; compare code sets, inject names for display only |
| Tags | replace set, or toggle chips | union merge, case-insensitive de-duplication |
| Identifiers | add chips | conflicts flagged |
| Comments | replace, or append | HTML; plain-text preview |
| Cover | select thumbnail | separate strip |

## Fixtures (from a real Calibre run for All Systems Red, Martha Wells, isbn 9780765397539)

Use these as offline test data. Dates are as the plugins reported them.

Current (in library): title All Systems Red; authors Martha Wells; series The Murderbot Diaries \[1\]; tags Science Fiction, Speculative Fiction; publisher Tom Doherty Associates; published May 2017; rating 4 stars; language English; identifiers goodreads:33387769, google:Zl5s0AEACAAJ, isbn:9780765397539, amazon:B01MYZ8X5C; comments: HTML starting with a bold 'A murderous android discovers itself in All Systems Red...' paragraph, then an italic quote, then the usual blurb paragraphs.

FictionDB: title All Systems Red; authors Martha Wells; series Murderbot Diaries #1; tags Science Fiction, Speculative Fiction; published 2017-04-30T14:00:00+00:00; identifiers fictiondb:all-systems-red\~martha-wells\~1640393, isbn:9780765397539; comments a truncated string ending in 'As a...'; no publisher, language or rating.

Goodreads: title All Systems Red; authors Martha Wells; series The Murderbot Diaries #1; tags Science Fiction, Fantasy, Adult; publisher Tor.com; language eng; published 2017-05-02T07:00:00+00:00; rating reported as 4.1 by the parser; identifiers goodreads:33387769, isbn:9780765397539; comments: four short HTML paragraphs starting 'In a corporate-dominated spacefaring future...' plus a cover-credit line.

Google: title 'All Systems Red: The Murderbot Diaries'; authors Martha Wells; publisher Tor Publishing Group; tags Fiction, Science Fiction, 'Androids; Robots & Artificial Intelligences', Action & Adventure, Crime & Mystery; language eng; published 2017-05-02T05:33:02.841866+00:00; identifiers google:Zl5s0AEACAAJ, isbn:9780765397539; comments: HTML whose first paragraph is a run-together award blurb ('...Best NovellaWinner of the Alex AwardA New York Times...') followed by the real blurb paragraphs and a list of series titles run together.

OpenLibraryPlus: title Unknown, authors Unknown, identifier openlibrary:OL26500848M only. Treat as a junk result; hide the column (the identifier alone is not enough to show it).

Sources with no result or a failure: Barnes & Noble (0 results, matched a URL but could not parse title or authors), ISFDB3 (HTTP 403 forbidden, with traceback), Smashwords Metadata (0 results, search page layout changed), Wikidata (HTTP 429 rate limited), Edelweiss (0 results; plugin warns it returns random books for any query).

Covers: Apple Books 1556x2475; Goodreads 1500x2400; Open Library 313x500; FictionDB 250x400. No cover from Barnes & Noble, ISFDB3, Smashwords, Wikidata, Edelweiss; Google Images failed (browser worker could not start).

## Known traps

- Published dates: keep aware datetimes in the model; compare/display `datetime.astimezone().date()`, interpreting incoming naive datetimes as UTC. M2 checked parity against `utils.date.as_local_time` (naive defaults to UTC) and `format_date(..., 'yyyy-MM-dd')`; library delegates use `format_date`. Tests set `TZ=Australia/Brisbane` and expect 2017-05-01 (FictionDB), 2017-05-02 (Goodreads), 2017-05-02 (Google). `is_date_undefined` (`utils/date.py:66`) recognizes None and the undefined-date sentinel; the library adapter maps these to None. Manual YYYY-MM-DD input represents an explicitly entered **local calendar date**, stored as an aware local-midnight datetime.
- Rating: downloaded `Metadata.rating` is on a 0–5 scale; the core merge rounds the average when it invokes ISBNMerge.merge (observed Goodreads direct 4.1 versus merged 4). An ISBN-less result that bypasses that merge can retain 4.1; do not round again in the adapter. Library reads and writes use 0–10: M2's temporary-database test confirms stored rating 8 reads as 8 and becomes 4 model stars; `db/write.py` caps ratings at 10. The grid displays/compares 4.1 as 4 stars while retaining 4.1. Write conversion belongs in M3.
- Comments: Google's blurb is already run together inside a single paragraph in the HTML it returns, so no preview logic can fix it. The preview must still behave sensibly (collapse whitespace, no crash on odd markup).
- Comments from FictionDB are truncated at the source; the expand view should show that honestly rather than hide it.
- Languages: compare codes, not display names.
- Series strings differ in form ('Murderbot Diaries #1' vs 'The Murderbot Diaries \[1\]'); normalise index and name separately, and do not silently merge differently named series.
- Core pipeline cleanup (title and author fixups, tag cleanup) happens in the merge path; make sure per-source results get the same cleanup or the grid will show raw values that differ from what Calibre would write.
- Thread safety: no widget access from worker threads; abort must stop pending work and not leak threads when the dialog closes.

## Manual test checklist for User (end of each milestone)

1. Plugin installs from the zip on a clean profile and the action appears.
2. Select All Systems Red, open the dialog, confirm columns for FictionDB, Goodreads and Google and chips for ISFDB3, Wikidata, Barnes & Noble, Smashwords, Edelweiss, OpenLibraryPlus.
3. Pick publisher from Google, series from Goodreads, tags merged from two sources, edit comments by hand, choose a cover, Apply, and confirm only those fields changed in the library.
4. Close mid-fetch and confirm Calibre does not hang.
5. Repeat with 3 selected books and check the next book is already loaded when you move on.
6. Enable Google Images and check covers via Calibre's shared browser. If Camoufox is still installing, close the review, let it finish, and try again without restarting Calibre.
