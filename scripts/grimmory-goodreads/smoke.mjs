import assert from 'node:assert/strict';
import {mkdir} from 'node:fs/promises';
import {createRequire} from 'node:module';
import {join, resolve} from 'node:path';
import {pathToFileURL} from 'node:url';

// Use the pinned frontend's own Playwright and login fixtures. No network or real login.
const frontend = resolve(process.argv[2]);
const root = join(frontend, 'dist/grimmory/browser');
const require = createRequire(join(frontend, 'package.json'));
const {chromium} = require('@playwright/test');
const {seedAuthenticatedSession, createLoginAndBooksScenario} =
  await import(pathToFileURL(join(frontend, 'playwright/login-and-books.fixture.ts')));
const browser = await chromium.launch({executablePath: process.env.CHROME_BIN || undefined});
const origin = 'https://books.paulynomial.com';
const captures = process.env.CAPTURES;
if (captures) await mkdir(captures, {recursive: true});
async function capture(page, name) {
  if (!captures) return;
  await page.evaluate(() => document.fonts.ready);
  await page.screenshot({path: join(captures, name + '.png'), animations: 'disabled'});
}
async function openBook(width, enabled, changes = {}) {
  const context = await browser.newContext({
    viewport: {width, height: width < 600 ? 844 : 840}, serviceWorkers: 'block',
  });
  const scenario = createLoginAndBooksScenario();
  const book = scenario.books[0];
  Object.assign(book.metadata, {title: 'Pride and Prejudice', authors: ['Jane Austen'],
    seriesName: null, seriesNumber: null, goodreadsId: '1885', pageCount: 279, publisher: 'Penguin Classics'});
  Object.assign(book, {readStatus: 'READING', epubProgress: {percentage: 42.3}, ...changes});
  const api = {
    '/api/v1/setup/status': {data: true},
    '/api/v1/public-settings': scenario.publicSettings,
    '/api/v1/settings': scenario.appSettings,
    '/api/v1/users/me': scenario.user,
    '/api/v1/libraries': [{id: 1, name: 'Main Library'}],
    '/api/v1/books/1': book,
    '/api/v1/books': scenario.books,
  };
  const external = [];
  await context.routeWebSocket('**/*', () => {});
  await context.route('**/*', async route => {
    const request = route.request();
    const url = new URL(request.url());
    if (url.origin !== origin) {
      external.push({url: request.url(), method: request.method(), referrer: request.headers()['referer']});
      return route.fulfill({contentType: 'text/html', body: '<meta name="viewport" content="width=device-width"><main style="font:16px system-ui;padding:18px"><small>OFFLINE FORM FIXTURE</small><h2>Pride and Prejudice</h2><form><label>Progress <input style="width:60px;padding:6px" name="user_status[percent]" type="number"> %</label> <button>Save</button></form></main>'});
    }
    if (url.pathname.startsWith('/api/')) {
      if (process.env.DEBUG_API) console.log(request.method(), url.pathname);
      return route.fulfill({json: api[url.pathname] ?? []});
    }
    const path = url.pathname.startsWith('/book/') ? 'index.html' : url.pathname.slice(1);
    if (!resolve(root, path).startsWith(root + '/')) return route.abort();
    try { await route.fulfill({path: join(root, path)}); }
    catch { await route.fulfill({status: 404, body: ''}); }
  });
  const page = await context.newPage();
  if (enabled) await context.addInitScript({path: 'progress.user.js'});
  await seedAuthenticatedSession(page);
  page.on('pageerror', e => console.error(e.message.slice(0,150)));
  page.setDefaultTimeout(10000);
  await page.goto(origin + '/book/1');
  await page.locator('app-metadata-viewer .metadata-grid').waitFor().catch(async error => {
    console.error(page.url(), (await page.locator('body').innerText()).slice(0,300));
    throw error;
  });
  assert.deepEqual(external, []);
  return {context, page, external};
}
try {
  for (const width of [1280, 390]) {
    const before = await openBook(width, false);
    await capture(before.page, 'before-' + width);
    await before.context.close();
    const after = await openBook(width, true);
    await after.page.getByText('Review 42% on Goodreads').waitFor();
    await capture(after.page, 'after-' + width);
    const {page, context, external} = after;
    const newPage = context.waitForEvent('page', {timeout: 5000});
    await page.getByText('Review 42% on Goodreads').click();
    const destination = await newPage;
    destination.setDefaultTimeout(5000);
    await destination.getByRole('button', {name: 'Fill 42%'}).waitFor();
    const field = destination.locator('input');
    assert.equal(await field.inputValue(), '');
    assert.equal(destination.url(), 'https://www.goodreads.com/book/show/1885');
    assert.equal(await destination.evaluate(() => window.opener), null);
    if (width === 390) await capture(destination, 'draft-390');
    await destination.getByRole('button', {name: 'Fill 42%'}).click();
    assert.equal(await field.inputValue(), '42');
    assert.equal(external.length, 1);
    assert.equal(external[0].method, 'GET');
    assert.equal(external[0].referrer, undefined);
    assert.equal(external[0].url.split('#')[0], destination.url());
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
    console.log(width, 'passed: exact edition, no opener/referrer, empty → 42, no submission');
    if (width === 390) {
      await capture(destination, 'filled-390');
      for (const invalid of ['1886,42,' + Date.now(), '1885,42,' + (Date.now() - 301000),
        '1885,42,' + (Date.now() + 90000), '1885,100,' + Date.now(), '1885,0,' + Date.now()]) {
        await destination.goto('about:blank');
        await destination.goto('https://www.goodreads.com/book/show/1885#grimmory=' + invalid);
        assert.equal(await destination.locator('aside').count(), 0);
      }
      console.log('Rejected mismatched, stale, future, completed and zero drafts');
      for (const markup of [
        '<input type="number" name="user_status[page]">',
        '<input type="number" name="user_status[percent]" value="68">',
        '<input name="user_status[percent]"><input name="user_status[percent]">',
        '<input name="user_status[percent]" readonly>',
        '<input name="user_status[percent]" hidden>',
        '<input name="user_status[percent]"><input name="user_status[book_id]" value="123">'
      ]) {
        await destination.goto('about:blank');
        await destination.goto('https://www.goodreads.com/book/show/1885#grimmory=1885,42,' + Date.now());
        await destination.locator('form').evaluate((form, html) => { form.innerHTML = html; }, markup);
        const values = () => field.evaluateAll(inputs => inputs.map(input => input.value));
        const initial = await values();
        await destination.getByRole('button', {name: 'Fill 42%'}).click();
        assert.deepEqual(await values(), initial);
        await destination.getByText('Dismiss').click();
        assert.equal(await destination.locator('aside').count(), 0);
      }
      console.log('Preserved page fields, existing edits, ambiguous, read-only, hidden and wrong-edition fields');
    }
    await context.close();
  }
  const mixed = await openBook(390, true, {koboProgress: {percentage: 76}, koreaderProgress: {percentage: 42.9}});
  const select = mixed.page.getByLabel('Reading position to share');
  await select.waitFor();
  assert.equal(await select.locator('option').count(), 3);
  assert.equal(await mixed.page.getByRole('link', {name: /Review/}).count(), 0);
  await select.selectOption('76');
  await mixed.page.getByText('Review 76% on Goodreads').waitFor();
  await mixed.page.locator('#grimmory-goodreads').evaluate(node => node.scrollIntoView({block: 'center'}));
  await capture(mixed.page, 'choice-390');
  await mixed.page.evaluate(() => fetch('/api/v1/books/reset-progress', {method: 'POST'}));
  assert.equal(await mixed.page.locator('#grimmory-goodreads').count(), 0);
  assert.deepEqual(mixed.external, []);
  await mixed.context.close();
  console.log('Distinct devices require selection, identical whole percentages collapse, reset clears draft');
  for (const change of [
    {metadata: {title: 'Missing ID'}}, {metadata: {title: 'Invalid ID', goodreadsId: '../42'}},
    {readStatus: 'READ'}, {readStatus: 'ABANDONED'}, {epubProgress: {percentage: 0}},
    {epubProgress: {percentage: 100}},
  ]) {
    const hidden = await openBook(390, true, change);
    assert.equal(await hidden.page.locator('#grimmory-goodreads').count(), 0);
    await hidden.context.close();
  }
  console.log('No handoff for unlinked, invalid, read, abandoned, zero or completed books');
} finally { await browser.close(); }
