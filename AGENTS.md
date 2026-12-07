# Agent guidance

This file applies to the whole repository. It is written for coding agents and contributors making changes to the Calibre Metadata Merge plugin.

## Project overview

Metadata Merge is a Calibre interface-action plugin for reviewing metadata and covers from enabled Calibre metadata sources. It shows the library value, one column per usable source, and an editable Result column; the user can select or edit individual fields, merge tags/identifiers/comments, choose a cover, retry failed sources, review multiple selected books, and apply only changed fields.

Key constraints:

- Requires Calibre 9.18.0 or later.
- Runtime code uses Python, Calibre, and Qt (`qt.core`). Do not add runtime third-party dependencies.
- Development tests may use pytest, but pytest is not shipped in the plugin.
- The plugin zip is built by `python3 build.py`; runtime files under `src/` are packaged at the zip root, plus `LICENSE`. Tests, tools and docs must not be packaged.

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
| `tests/` | Pure pytest suites, Calibre/Qt unittest suites, fixtures and queue/process coverage. |
| `tools/` | Manual diagnostic tools; not part of runtime. |
| `docs/` | Design, milestone verification and development notes. Keep these accurate when behavior changes. |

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

Never test against a real user Calibre configuration or library. Always use an isolated `CALIBRE_CONFIG_DIRECTORY` and a temporary/disposable library. If pytest is missing, install it only as a development dependency for the Python used to run tests; do not add it to runtime requirements.

When using a Calibre API, Qt behavior or stock widget behavior, verify it in the Calibre 9.18.0 source before relying on it. Do not claim behavior works merely because it should. If something could not be exercised, say exactly that it needs manual verification.

## Test commands

Run tests from the repository root after setting the environment above.

### Pure Python tests

These suites do not import Calibre/Qt and run with normal Python:

```sh
TZ=Australia/Brisbane python3 -m pytest \
  tests/test_model.py \
  tests/test_textutil.py \
  tests/test_textutil_edit.py \
  tests/test_state.py \
  tests/test_applyplan.py \
  tests/test_merge.py \
  tests/test_comments_text.py \
  tests/test_failure_text.py \
  tests/test_resources.py \
  tests/test_build.py
```

Do not run bare `pytest` as the primary validation: collection includes Qt suites that require Calibre's `qt.core` environment. Run the pure files explicitly.

### Calibre/Qt offscreen suites

Run these individually through `calibre-debug -e`:

```sh
calibre-debug -e tests/test_fetch.py
calibre-debug -e tests/test_m0.py
TZ=Australia/Brisbane calibre-debug -e tests/test_grid.py
TZ=Australia/Brisbane calibre-debug -e tests/test_grid_edit.py
TZ=Australia/Brisbane calibre-debug -e tests/test_apply.py
TZ=Australia/Brisbane calibre-debug -e tests/test_covers.py
TZ=Australia/Brisbane calibre-debug -e tests/test_merge_grid.py
TZ=Australia/Brisbane calibre-debug -e tests/test_comments.py
TZ=Australia/Brisbane calibre-debug -e tests/test_failures.py
```

### Installed-plugin queue/worker suite

`tests/test_review_queue.py` exercises the installed plugin and its worker subprocesses. Build and install into the isolated profile first:

```sh
python3 build.py
calibre-customize -a dist/calibre-metadata-merge.zip
TZ=Australia/Brisbane calibre-debug -e tests/test_review_queue.py
```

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
- Qt offscreen warnings about unsupported window-manager operations are usually environmental noise; do not treat them as product behavior without corroboration.
- For UI-visible changes, verify real behavior through actual widgets, keyboard/mouse operations or the installed action—not only internal method calls.
- For queue, retry, prefetch or cancellation changes, check that plugin fetch threads and worker processes do not remain live after close/cancel. Linux is the automated process-liveness platform; Windows and macOS process cleanup still need manual validation when relevant.
- Browser-backed sources can leave Calibre's shared browser installing or running after a review closes. Do not kill or claim ownership of Calibre's shared browser; only the plugin's workers are within the plugin cancellation boundary.

There is currently no GitHub Actions CI in this repository. Do not describe a change as "CI green" unless a real external check exists; report exactly which local/manual suites ran.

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
- Update `docs/DEV.md` when development commands, architecture, verification evidence or API findings change.
- Update `docs/PLAN.md` when a verified Calibre API fact contradicts it or when milestone semantics change.
- Do not commit generated zips, isolated-profile files, disposable libraries, logs, screenshots or other evidence.
- Do not commit credentials or real user data.
- Build with `python3 build.py` and use `tests/test_build.py` to catch packaging regressions.
