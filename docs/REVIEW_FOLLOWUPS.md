# Review follow-ups after M4

Fixes for Devin Review findings on the merged M2 to M4 PRs.

- An untouched Result editor (Enter, or Apply with an editor open) no longer
  commits: `MetadataGrid.commit_edit` skips text equal to what editing started
  with, so a selected source value is not turned into a manual one. A pending
  rejected edit is still re-validated.
- Editor text for series index and rating round-trips exactly (`number_text`),
  so editing only a series name cannot round the index.
- Language codes are validated against Calibre's `lang_map()`, injected from
  `ui.py` as `language_ok` so `textutil` stays Calibre-free.
- After a failed (possibly partial) write the review closes and the book row is
  refreshed, because the review's baseline snapshot is stale.
- Reusing an open review also compares the library, not just the book id.
- `ui.py` calls `patch_plugins()` before enumerating sources and enumerates
  cover sources only when the cover phase starts, so a plugin patched from
  Calibre's cached updates is the instance that downloads.

Not changed: a cancelled review's abandoned source threads can still be running
if a new review starts (documented M1 limit), and the DST-midnight date parse was
not reproducible on Python 3.12.

## Tests

- `tests/test_textutil_edit.py`: pure pytest (`python -m pytest tests/test_textutil_edit.py`).
- `tests/test_grid_edit.py`: imports no Calibre modules. Run with
  `TZ=Australia/Brisbane QT_QPA_PLATFORM=offscreen calibre-debug -e tests/test_grid_edit.py`.

Verification status: both new test files pass outside Calibre (pure pytest, and
the grid tests under PyQt6 with a `qt.core` shim, offscreen). Five of the seven
grid tests fail against the pre-fix code. The Calibre-dependent suites
(`test_grid.py`, `test_apply.py`, `test_fetch.py`, `test_covers.py`) and the
`ui.py` changes (patching order, library check, close-on-failed-write) were not
run: `ui.py` needs a live Calibre GUI.
