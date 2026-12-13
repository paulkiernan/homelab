// ==UserScript==
// @name         Grimmory → Goodreads progress
// @description  Bring a reading percentage to Goodreads for review. Never submits.
// @version      0.1.0
// @match        https://books.paulynomial.com/*
// @match        https://www.goodreads.com/book/show/*
// @run-at       document-start
// @inject-into  page
// @grant        none
// @noframes
// ==/UserScript==

(() => {
  'use strict';
  if (window.top !== window) return;
  const goodreads = 'https://www.goodreads.com';
  const lifetime = 5 * 60_000;

  function element(tag, text, style) {
    const node = document.createElement(tag);
    node.textContent = text;
    node.style.cssText = style;
    return node;
  }

  function edition() {
    return location.pathname.match(/^\/book\/show\/([1-9]\d*)(?:[.-][^/]*)?\/?$/)?.[1];
  }

  function showDraft() {
    const match = location.hash.match(/^#grimmory=([1-9]\d*),([1-9]\d?),(\d{13})$/);
    if (!match) return;
    history.replaceState(history.state, '', location.pathname + location.search);
    const [, id, percent, created] = match;
    const remaining = Number(created) + lifetime - Date.now();
    if (edition() !== id || remaining <= 0 || remaining > lifetime) return;

    function mount() {
      if (edition() !== id || Date.now() - Number(created) >= lifetime) return;
      const panel = element('aside', '', 'position:fixed;bottom:16px;left:50%;transform:translateX(-50%);z-index:2147483646;box-sizing:border-box;width:min(410px,94vw);background:#fffdf8;color:#302820;border:1px solid #d7cfc0;border-radius:12px;padding:16px;box-shadow:0 5px 24px #231c1526;font:15px/1.45 system-ui');
      panel.setAttribute('aria-label', 'Grimmory reading progress');
      const title = element('strong', 'Grimmory · ' + percent + '% read', 'font-size:17px');
      const note = element('p', 'Check the book and account. Open Update Progress and select percent. You decide when to save.', 'margin:6px 0 12px');
      note.role = 'status';
      const fill = element('button', 'Fill ' + percent + '%', 'background:#433627;color:white;border:none;border-radius:6px;padding:10px 16px;cursor:pointer');
      const dismiss = element('button', 'Dismiss', 'margin-left:8px;color:inherit;background:none;border:none;padding:10px;cursor:pointer');
      dismiss.onclick = () => panel.remove();
      fill.onclick = event => {
        if (!event.isTrusted) return;
        if (edition() !== id || Date.now() - Number(created) >= lifetime) return panel.remove();
        const fields = [...document.querySelectorAll('input[name="user_status[percent]"], input#user_status_percent, input[aria-label="Percent complete" i]')]
          .filter(input => input.getClientRects().length && !input.disabled && !input.readOnly &&
            ['text', 'number', 'tel'].includes(input.type) && getComputedStyle(input).visibility === 'visible');
        if (fields.length !== 1 || fields[0].value !== '') {
          note.textContent = 'No single empty percentage field found. Enter ' + percent + '% manually on Goodreads.';
          return;
        }
        const input = fields[0];
        const formBook = input.form?.querySelector('[name="user_status[book_id]"]');
        if (formBook && formBook.value !== id) {
          note.textContent = 'This form is for another edition. Check the book before updating.';
          return;
        }
        // Use the native setter so controlled inputs also see the input event.
        Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(input, percent);
        input.dispatchEvent(new Event('input', {bubbles: true}));
        input.focus();
        panel.remove();
      };
      panel.append(title, note, fill, dismiss);
      document.body.append(panel);
      setTimeout(() => panel.remove(), Number(created) + lifetime - Date.now());
      window.addEventListener('pagehide', () => panel.remove(), {once: true});
    }
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', mount, {once: true});
    else mount();
  }

  if (location.origin === goodreads) return showDraft();
  if (location.origin !== 'https://books.paulynomial.com') return;

  function sources(book) {
    const values = new Map();
    for (const [key, label] of [['epub', 'Ebook'], ['pdf', 'PDF'], ['cbx', 'Comic'],
      ['audiobook', 'Audio'], ['koreader', 'KOReader'], ['kobo', 'Kobo']]) {
      const value = book[key + 'Progress']?.percentage;
      if (!Number.isFinite(value) || value < 1 || value >= 100) continue;
      const percent = Math.floor(value);
      if (!values.has(percent)) values.set(percent, label);
    }
    return values;
  }

  function action(book, id) {
    const values = sources(book);
    if (!values.size || !['READING', 'RE_READING'].includes(book.readStatus)) return;
    const row = element('div', '', 'display:flex;align-items:center;gap:8px;flex-wrap:wrap;font-size:14px');
    row.id = 'grimmory-goodreads';
    const link = element('a', '', 'display:inline-flex;align-items:center;justify-content:center;min-height:44px;border-radius:7px;padding:6px 12px;background:#f5ede0;color:#493825;border:1px solid #d8c7ac;text-decoration:none;font-weight:600');
    link.target = '_blank';
    link.rel = 'noopener noreferrer';
    const url = goodreads + '/book/show/' + id;
    link.href = url;
    const choices = element('select', '', 'padding:7px;min-height:44px;border-radius:6px;background:inherit;color:inherit;border:1px solid currentColor');
    choices.setAttribute('aria-label', 'Reading position to share');
    if (values.size > 1) {
      choices.add(new Option('Choose a position', ''));
      for (const [value, label] of values) choices.add(new Option(label + ' · ' + value + '%', value));
      row.append(choices);
    }
    function update() {
      const percent = values.size > 1 ? Number(choices.value) : values.keys().next().value;
      link.hidden = !percent;
      link.style.display = percent ? 'inline-flex' : 'none';
      link.textContent = 'Review ' + percent + '% on Goodreads';
      link.onclick = event => {
        if (!event.isTrusted || !values.has(percent) || !current(book)) return event.preventDefault();
        link.href = url + '#grimmory=' + id + ',' + percent + ',' + Date.now();
        setTimeout(() => { link.href = url; }, 0);
      };
    }
    choices.onchange = update;
    update();
    row.append(link, element('span', 'Nothing posts until you save.', 'font-size:12px;opacity:.84'));
    return row;
  }

  const normalize = text => text.replace(/\s+/g, ' ').trim();
  function current(book) {
    const heading = document.querySelector('app-metadata-viewer .book-title');
    const {title, subtitle} = book.metadata;
    return location.pathname === '/book/' + book.id && heading &&
      normalize(heading.textContent) === normalize(title + (subtitle ? ': ' + subtitle : ''));
  }

  // Observe the detail response the app already fetched. Never inspect request
  // headers, credentials or unrelated bodies, or delay the reader's response.
  const original = window.fetch;
  let sequence = 0;
  let observer;
  function invalidate() {
    sequence++;
    observer?.disconnect();
    document.getElementById('grimmory-goodreads')?.remove();
  }
  window.fetch = function (...args) {
    const promise = original.apply(this, args);
    const path = location.pathname;
    if (!/^\/book\/[1-9]\d*$/.test(path)) return promise;
    const url = URL.parse(args[0]?.url ?? args[0], document.baseURI);
    if (url?.origin !== location.origin) return promise;
    if (['/api/v1/books/status', '/api/v1/books/reset-progress', '/api/v1/books/progress'].includes(url.pathname)) {
      invalidate();
      return promise;
    }
    if (url.pathname !== '/api/v1/books/' + path.split('/')[2]) return promise;
    invalidate();
    const version = sequence;
    promise.then(response => response.ok && response.clone().json()).then(book => {
      const id = book?.metadata?.goodreadsId;
      if (version !== sequence || !book?.metadata?.title || typeof id !== 'string' || !/^[1-9]\d*$/.test(id) || path !== '/book/' + book.id) return;
      if (location.pathname !== path) return;
      const row = action(book, id);
      if (!row) return;
      function render() {
        if (version !== sequence || location.pathname !== path) {
          row.remove();
          watcher.disconnect();
          return;
        }
        const grid = document.querySelector('app-metadata-viewer .metadata-grid');
        if (grid && current(book)) {
          if (row.parentNode !== grid.parentNode) grid.before(row);
        } else row.remove();
      }
      const watcher = new MutationObserver(render);
      observer = watcher;
      watcher.observe(document.documentElement, {childList: true, subtree: true, characterData: true});
      render();
    }).catch(() => {}); // A failed or incompatible response leaves the normal UI intact.
    return promise;
  };
})();
