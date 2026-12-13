# Review Grimmory progress on Goodreads

An opt-in browser pilot for Grimmory v3.6.0. Bring a whole percentage to the linked Goodreads edition and decide whether to save it there. No server changes, background publishing, shelf changes or sync credentials.

## Try it

1. Inspect [the userscript](progress.user.js). Install it from the raw file in a userscript manager that supports page-context scripts at document start. Enable it only on the two listed origins.
2. In a browser signed in to Grimmory, load a book's full details page (`/book/123`, for example). Reload if the page was already open. Dialogs, cached navigation and native mobile apps may skip this step.
3. A reading or rereading book needs a numeric Goodreads edition ID and a position from 1% to below 100%. The pilot rounds down and groups matching whole percentages. If devices disagree, choose the position you want.
4. Select **Review 42% on Goodreads**. Check the book, account, current progress and audience. Open the Goodreads progress editor and switch to percentage. Select **Fill 42%** or enter the displayed number yourself.
5. Stop here for a dry run. Only use Goodreads' own Save action if you intend to share. Dismiss the prompt to cancel. Disable or uninstall the script and reload both tabs to roll back. This cannot undo a post you saved.

## Boundaries

The script observes a copy of the current book detail response. It never requests a library export, reads login tokens, collects cookies or contacts another service in the background. It runs only in the reader's browser.

The link opens a new tab without a referrer or opener. The edition ID is in the path. The percentage, edition ID and timestamp travel in a URL fragment. The receiving script removes the fragment and expires the prompt after five minutes.

Fragments are omitted from HTTP requests but may still be visible to page scripts, extensions and history. Treat the link as private.
The prompt is a convenience, never proof of origin or identity. Check the visible book and account before saving.

The script tries only a single visible, editable, empty percentage input on that edition. A missing field, existing value or changed layout requires manual entry.
A redirect, mobile app handoff or blocked injection may leave only the number on Grimmory.

[Goodreads stopped issuing new developer keys](https://www.goodreads.com/group/show/8095-goodreads-developers). This experiment keeps the reader in control of publication.
It cannot check whether Goodreads accepted a post or resolve a newer remote position.

## Repeat the offline browser test

Use Node 26 with pnpm 12.25.1 and a clean checkout of [Grimmory v3.6.0](https://github.com/grimmory-tools/grimmory/tree/v3.6.0). Run these commands here, replacing the checkout path.

```sh
grimmory=/path/to/grimmory
(cd "$grimmory" && pnpm install --frozen-lockfile)
(cd "$grimmory/frontend" && pnpm run build:prod && pnpm exec playwright install chromium)
CAPTURES=evidence node smoke.mjs "$grimmory/frontend"
```

Set `CHROME_BIN` to use an existing Chromium executable. The test loads the production Angular bundle, a synthetic reader and book, and a minimal offline form. Playwright intercepts network requests and injects the script at page start.

The captures show a browser viewport at 1280 or 390 pixels. They do not verify a userscript manager, physical phone, live deployment, Goodreads markup or account. No real account or library data is required.
