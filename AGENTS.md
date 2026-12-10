# Agent guidance

This file applies to the whole repository. It is written for coding agents and contributors making changes to the Calibre Metadata Merge plugin.

## Project overview

Metadata Merge is a Calibre interface-action plugin for reviewing metadata and covers from enabled Calibre metadata sources. It shows the library value, one column per usable source, and an editable Result column; the user can select or edit individual fields, merge tags/identifiers/comments, choose a cover, retry failed sources, review multiple selected books, and apply only changed fields.

Key constraints:

- Requires Calibre 9.18.0 or later.
- Runtime code uses Python, Calibre, and Qt (`qt.core`). Do not add runtime third-party dependencies.
- Development tests may use pytest, but pytest is not shipped in the plugin.
- The plugin zip is built by `python3 build.py`; runtime files under `src/` are packaged at the zip root, plus `LICENSE`. Tests and tools must not be packaged.

## Repository map

| Path | Responsibility |
| --- | --- |
| `src/__init__.py` | Calibre plugin registration and customization hook. |
| `src/ui.py` | `InterfaceAction`, multi-book review queue, prefetch, retries, worker orchestration and apply action. |
| `src/dialog.py` | Review dialog shell, status/progress, navigation, failure chips and cover deduplication. |
| `src/grid.py` | Comparison grid, cell rendering, selection, inline editing and validation integration. |
| `src/mergecells.py` | Tag, identifier and comment chip widgets and editors. |
| `src/editors.py` | Sandboxed comments viewer/editor and Qt resource interception. |
| `src/coverstrip.py` | Cover thumbnails and selection. |
| `src/logview.py` | Failure/empty-source chips and per-source log dialog. |
| `src/model.py` | Domain values, source outcomes, result state, merge state and failure-chip classification. |
| `src/merge.py`, `src/textutil.py` | Pure normalization, comparison, parsing and merge helpers. |
| `src/applyplan.py` | Pure differential write planner and validation. |
| `src/apply.py` | Calibre database adapter for reading current state and applying planned writes. |
| `src/fetch.py` | Metadata/cover source adapter and source-selection logic. |
| `src/fetch_worker.py`, `src/worker_main.py` | In-worker fetch execution and event publication. |
| `src/worker_process.py` | Worker process containment, cancellation, deadline and event collection. |
| `src/resources.py` | Lexical policy for comment images confined to the book folder. |
| `src/config.py` | Plugin preferences and configuration widget. |
| `build.py` | Plugin zip builder. |
| `tests/` | Marker-categorized pure and Calibre/Qt pytest suites, fixtures and queue/process coverage. |
| `tools/` | Manual diagnostic tools and the Calibre pytest runner; not part of runtime. |

## Environment setup

Use the versioned Calibre installation and source already expected by this repository:

- Calibre binary: `~/opt/calibre`
- Calibre 9.18.0 source: `~/src/calibre-9.18.0/src/calibre`
- Isolated configuration: `~/calibre-dev/config`
- Disposable libraries and evidence: under `~/calibre-dev`

Before testing or manual verification:

```sh
export CALIBRE_CONFIG_DIRECTORY="$HOME/calibre-dev/config"
export QT_QPA_PLATFORM=offscreen
export PATH="$HOME/opt/calibre:$PATH"
```

Never test against a real user Calibre configuration or library. Always use an isolated `CALIBRE_CONFIG_DIRECTORY` and a temporary/disposable library. pytest is a development-only dependency; never add it to runtime requirements.

When using a Calibre API, Qt behavior or stock widget behavior, verify it in the Calibre 9.18.0 source before relying on it. Do not claim behavior works merely because it should. If something could not be exercised, say exactly that it needs manual verification.

## Test commands

Run tests from the repository root after setting the environment above.

Tests are categorized with standard pytest markers. Every test module must declare exactly one category at module scope:

```python
pytestmark = pytest.mark.pure      # no Calibre or Qt imports
pytestmark = pytest.mark.calibre   # requires the Calibre runtime or Qt
```

`tests/conftest.py` uses those declarations to keep Calibre-marked modules out of pure-Python collection before any Qt import can fail. Do not bypass this by adding hard-coded test-file lists to CI or documentation.

### Pure Python tests

These tests do not import Calibre/Qt. On the standard development VM, use the pyenv Python shim because `/usr/bin/python3` may not have pytest:

```sh
TZ=Australia/Brisbane "$HOME/.pyenv/shims/python" -m pytest -m pure
```

Do not run bare `pytest` as the primary validation: outside Calibre it cannot collect the Calibre/Qt category, and inside Calibre it may collect tests for the wrong environment. Select a marker explicitly.

### Calibre/Qt offscreen suites

Calibre's frozen Python does not include pytest. Install pytest into a development-only target directory, expose it through `PYTEST_PYTHONPATH`, build and install the plugin into the isolated profile, then run the marked category through `tools/pytest_in_calibre.py`:

```sh
"$HOME/.pyenv/shims/python" -m pip install --upgrade --target "$HOME/calibre-dev/pytest-python" pytest
export PYTEST_PYTHONPATH="$HOME/calibre-dev/pytest-python"
python3 build.py
calibre-customize -a dist/calibre-metadata-merge.zip
calibre-debug -e tools/pytest_in_calibre.py -- -m calibre
```

The calibre category includes `tests/test_review_queue.py`, which exercises the installed plugin and its worker subprocesses. Build and install the zip before running the category; otherwise collection of that module fails because `calibre_plugins.calibre_metadata_merge` is unavailable.

Calibre's own `calibre.utils.run_tests` helpers filter Calibre's built-in unittest suite by module or test name. They do not discover external plugin test categories or produce JUnit XML, so this repository uses pytest markers instead.

### Live/network diagnostics

`tools/fetch_live.py` is network-dependent but performs no library writes:

```sh
calibre-debug -e tools/fetch_live.py
```

Treat live-source output as evidence about that run only; source availability and metadata can change.

## Testing expectations

For every code change:

- Add or update tests covering normal behavior, boundaries and edge cases. Aim for near-complete coverage of the changed logic within reason.
- Prefer narrow relevant suites while iterating, then run the broader affected suites before finishing.
- Keep pure logic testable without Calibre or Qt where practical.
- Use fakes through the real Calibre identify/cover machinery when source semantics matter; do not replace the system under test with a mock so broad that it proves nothing.
- GUI tests must run offscreen with an isolated config. Tests using Calibre's comments editor need `calibre.gui2.Application`, not a plain `QApplication`, because the editor depends on Calibre application state such as theme handling.
- Write calibre-category tests with `unittest` assertion methods rather than bare `assert`. Calibre's frozen Python runs optimized with assertions disabled, so bare asserts would not execute there; test collection rejects them.
- Qt offscreen warnings about unsupported window-manager operations are usually environmental noise; do not treat them as product behavior without corroboration.
- For UI-visible changes, verify real behavior through actual widgets, keyboard/mouse operations or the installed action—not only internal method calls.
- For queue, retry, prefetch or cancellation changes, check that plugin fetch threads and worker processes do not remain live after close/cancel. Linux is the automated process-liveness platform; Windows and macOS process cleanup still need manual validation when relevant.
- Browser-backed sources can leave Calibre's shared browser installing or running after a review closes. Do not kill or claim ownership of Calibre's shared browser; only the plugin's workers are within the plugin cancellation boundary.

GitHub Actions runs the pure and calibre pytest categories for pull requests using `.github/workflows/tests.yml`, then publishes both JUnit reports with `dorny/test-reporter`. Keep that workflow synchronized with these commands when changing how categories run. Do not describe a change as "CI green" until those checks have actually passed; report exactly which local/manual suites ran as well.

## Manual Calibre GUI verification

Automated offscreen tests do not replace real Calibre GUI verification for user-facing behavior. Use the built zip installed in the isolated profile and a disposable library. Drive the actual QAction and real widgets where possible.

Useful baseline fixture: *All Systems Red* by Martha Wells, ISBN `9780765397539`.

When manually verifying:

1. Install the zip with `calibre-customize -a dist/calibre-metadata-merge.zip` in the isolated profile.
2. Open Calibre on the real display when windowing behavior matters (`DISPLAY=:0` on Linux), otherwise use offscreen.
3. Select one or more books and trigger **Review metadata**.
4. Exercise the real interaction path affected by the change, including Apply/navigation/cancel behavior where relevant.
5. Save screenshots, launch scripts and logs under `~/calibre-dev/evidence/`; do not commit profiles, libraries or evidence.
6. Report anything not verified as needing manual check.

## Architecture and coding rules

Follow SOLID and Clean Code principles:

- Keep business/domain logic separate from Qt, Calibre database and process/platform adapters.
- Prefer explicit constructor/function dependencies over hidden global coupling.
- Keep adapters thin and testable; put decisions in pure or near-pure logic.
- Preserve one-way boundaries. In particular, `textutil.py` imports from `merge.py`; never import `textutil` from `merge.py` because that circular import breaks test collection.
- Avoid fragile structures that no build or test can validate, such as hand-maintained file lists or unchecked behavior embedded in strings, where a checkable alternative exists.
- Copy mutable values where ownership crosses boundaries; do not accidentally share mutable source/current/result state.
- Use small focused edits and follow the surrounding style. There is no formatter/linter configuration in the repo; consistency with existing code is the standard.

### Calibre-first UI behavior

- Match stock Calibre behavior by default unless doing so creates a security risk.
- Reuse Calibre/Qt built-in widgets, helpers and conventions where possible. Do not reinvent an existing, verified wheel.
- Keep similar widgets consistent with each other, especially tag and identifier chips.
- Verify each stock helper before delegating to it. Known exception: Calibre 9.18.0 `EditorWidget.resize_image_at` is broken for inline images because it reads the previous character's format; do not delegate inline-image resizing to it.
- Do not hard-code fixed UI colors. Use the application palette so light/dark themes and user font sizes work.
- Keep keyboard interaction, accessible names, focus behavior and tooltips consistent with the existing grid/chip interactions.

### Threading, workers and cancellation

- Worker/source callbacks happen on background threads. GUI state may be updated only through queued Qt signals/slots.
- Cancellation is cooperative inside source operations and enforced by process containment at the worker boundary.
- Do not overlap a retry/fetch for a source while an earlier timed-out attempt can still be running.
- Process containment differs by platform: POSIX uses a separate session/process groups; Windows uses a Job Object. Preserve those invariants.
- Do not introduce global monkeypatching of Calibre workers or source methods in production code.
- A timeout bounds return time, not arbitrary Python execution in an abandoned daemon thread. Be precise about this limitation.

### Metadata and database writes

- `applyplan.plan_writes` is the pure decision layer; `apply.apply_plan` is the Calibre adapter. Preserve that separation.
- Validate required title/authors before any write.
- Write only changed values. Do not add hidden sort/path writes; Calibre's field writers maintain those.
- Remember that writes are not a multi-field transaction. A storage error can leave earlier writes applied; surface that limitation honestly.
- Downloaded ratings use the 0–5 scale. Calibre library storage conversion truncates with `int(stars * 2)`; display/comparison uses the existing half-star rounding rules.
- Dates are timezone-aware internally, displayed as local calendar dates, and manual date input means local midnight.

### Comments, resources and security

- Comments preview/editor may load images only from the current book's own library folder.
- Keep the lexical checks in `resources.py` separate from filesystem checks: reject schemes/hosts, backslashes, network shares, rooted paths outside the folder and `..` escapes before touching the filesystem.
- Resolve real paths and reject symlink escapes, non-regular files and oversized files before decoding.
- Decode image bytes to `QImage` and return placeholder bytes for blocked or undecodable resources. Returning `None` from `loadResource` is not sufficient because `QTextDocument` can fall back to reading local files itself; undecodable bytes can make Qt retry relative to the current working directory.
- Never rewrite or drop `<img>` tags merely because their resources are blocked.
- Source logs are plain text. Escape them before rendering as rich text/HTML.

## Documentation and packaging discipline

- Update `README.md` for user-visible behavior, limitations or install/use changes.
- Do not commit generated zips, isolated-profile files, disposable libraries, logs, screenshots or other evidence.
- Do not commit credentials or real user data.
- Build with `python3 build.py` and use `tests/test_build.py` to catch packaging regressions.

## Versioning and releases

`version` in `src/__init__.py` is the plugin version. It is a numeric SemVer `(major, minor, patch)` tuple and follows standard SemVer precedence and rules.

- `master` is always release-ready.
- A PR targeting `master` that changes packaged inputs must bump the version relative to `origin/master`. Packaged inputs are exactly the files under `src/` plus `LICENSE`, because those are what `build.py` packages.
- Changes limited to tests, documentation, `tools/`, GitHub workflows or `build.py` do not require a bump, even though `build.py` affects packaging.
- CI can validate the version format and that it strictly increases; it cannot judge the level. Choose the SemVer level semantically:
  - major for incompatible or breaking changes;
  - minor for backwards-compatible functionality;
  - patch for backwards-compatible fixes and internal changes.
- Stack-internal PRs targeting a parent feature branch do not need individual bumps. When a stack is collapsed top-down, the final `master`-targeted PR must include the feature's bump. When merging bottom-up, each `master`-targeted slice that changes packaged inputs must be independently releasable and bump the version (usually patch); otherwise it should not land on `master` yet.
- Releases are driven from `master` only when the version has changed since the corresponding release tag: tag `vX.Y.Z`, release title `vX.Y.Z`, asset `calibre-metadata-merge-X.Y.Z.zip`. An already-tagged version is not rebuilt or republished; a version older than the latest release, or an invalid version ordering, is a failure.
