# Metadata Merge for Calibre

Review each enabled metadata source separately and choose which values to keep, field by field. Requires Calibre 9.18.0 or later.

## Install

1. Get `calibre-metadata-merge.zip`, or run `python3 build.py` to build it at `dist/calibre-metadata-merge.zip`. Do not extract it.
2. In Calibre, open **Preferences → Plugins → Load plugin from file**, select the zip, and restart Calibre. From a terminal, the equivalent install is `calibre-customize -a dist/calibre-metadata-merge.zip`.
3. If the action is not visible, open **Preferences → Toolbars & menus** and add **Review metadata** to your library toolbar or menu.

The build packages the runtime files in `src/` at the zip root, plus `LICENSE`. Tests and tools are not packaged.

## Review a selection

Select one or more books in the library, then trigger **Review metadata**. The progress bar counts finished metadata and cover source checks, with a per-phase breakdown beneath it. The grid shows **Current**, one column per source that found usable metadata, and **Result**. Click a cell to take its value, click a column heading to take its values, or double-click a Result cell (or press F2) to edit it. Toggle tag and identifier chips to merge values. For comments, click to replace, Shift-click or **+** to append, and use the Result editor to edit the rich text. Pick a cover in the strip; keeping Current leaves the library cover unchanged.

Use **Sources…** to change the sources for the current review without changing the plugin's saved defaults. Unchecking a source hides its column, covers and failure chips. Values already chosen in **Result** are kept. A source that was already requested keeps downloading in the background; late results stay hidden unless you check it again. Checking a source that was never requested starts it after any fetch already running for that book finishes.

Sources that failed or returned nothing are listed below the grid. Click a chip to see and copy its log. **Retry this source** is available for a failed or empty source after that book's initial metadata and cover downloads finish.

Browser-backed sources such as Google Images use Calibre's shared browser when it is available. Calibre can keep installing or starting that browser after you close a review.

In a multi-book review, **Previous** and **Next** move without writing and keep unapplied drafts. The next book starts fetching in the background. **Apply and next** writes only changed fields for the displayed book; **Apply** on the last book ends the review. Cancel or close to stop pending work and discard unapplied drafts. Changes already applied are not undone.

## Customize

Go to **Preferences → Plugins → User interface action → Metadata Merge → Customize plugin**. By default the plugin uses Calibre's enabled, configured metadata sources. To use a subset, uncheck **Use all enabled Calibre metadata sources** and pick the sources you want. This does not enable sources that Calibre has disabled. Set the timeout for each source in seconds (default 60). The review remembers the dialog size and the widths of resized columns, including per-source widths.

## Limitations

- Results, covers and failure reasons depend on which plugins are installed and what each site returns. Sources can omit fields, truncate comments, rate-limit requests, hit CAPTCHAs or fail to start their browser. The plugin does not add support for Amazon sources.
- The review does not change files inside books, support custom columns or provide undo. Writes are not a multi-field transaction; a storage error can leave earlier writes in place.
- Comments preview and editor load images only from the book's own folder; remote and other local resources are blocked. Edited HTML may be normalized by Calibre.
- Third-party sources that deliberately detach into a new POSIX session are outside the worker's cancellation boundary.

## Manual test checklist

Use a disposable profile and library. Start with **All Systems Red** by Martha Wells (ISBN 9780765397539) and two other books.

**M8 results (Linux, Calibre 9.18.0):** The zip installed and loaded in an empty profile. In the real GUI, Previous/Next worked across three selected books, the second book was already loaded when opened, the custom source selection and timeout survived reopening Preferences, and Apply and next wrote only the selected publisher on the first book. Google returned metadata for all three; Open Library returned covers for the first and third. The offscreen suite verified draft and layout persistence and checked that cancelling an active prefetch and retry left no live fetch threads or worker processes. The checks below include remaining live-profile and platform coverage.

1. Install the zip in an empty profile, add the toolbar action if necessary, and open the selected books. Check Previous/Next at the queue boundaries, that the following book starts fetching before you advance, and that an unapplied draft is still present when you go back.
2. Customize one source's timeout and choose a subset; reopen to confirm the setting sticks. Resize the review window and drag a column divider, then close and reopen to check both sizes.
3. On a profile with the fixture sources enabled, check FictionDB, Goodreads and Google columns and inspect the empty/failure chips for ISFDB3, Wikidata, Barnes & Noble, Smashwords, Edelweiss and OpenLibraryPlus. Exact metadata and availability can change. Live junk/timeout cases and third-party sources other than Goodreads were not reproduced in the earlier dedicated fetch tests.
4. Pick the publisher from Google, series from Goodreads, tags from two sources, edit comments, and select a cover. Apply and verify only those fields changed. Verify the comments editor's HTML round trip in an actual Apply and the chips, HTML badge and editor under your theme and font size.
5. Enable Google Images and review a book with known covers. If Calibre is still installing or starting Camoufox, close the review, let it finish, then reopen or retry and check for Google Images covers. For a live source failure, inspect the log before retrying. Close with both a retry and a prefetch active; Calibre should stay responsive and leave no plugin fetch workers, without stopping Calibre's shared browser. Exercise a source with a cached Calibre source update to check that updated code is used.
6. On Windows, verify that a fetched comment naming a network-share image does not read it. Check worker cleanup on Windows and macOS; Linux is the automated process-liveness test platform.

GPL-3.0; see `LICENSE`.
