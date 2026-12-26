// Browser regression for the public pages. Run it against an isolated staging copy, never the live volume.
const { chromium, firefox, webkit } = require('playwright');
const assert = require('node:assert/strict');
const fs = require('node:fs');

const base = process.env.CORDIUM_TEST_URL || 'http://localhost:14320';
const engineName = process.env.BROWSER || 'chromium';
const engine = { chromium, firefox, webkit }[engineName];
const wide = { width: 1440, height: 820 };
const phone = { width: 390, height: 844 };
const problems = [];
const cleanup = []; // Pages this run published: { id, key }.
const PAGE = (title, extra = '') => `<!doctype html><html lang="en"><head><title>${title}</title></head><body><h1>${title}</h1>${extra}</body></html>`;

async function open(browser, viewport = wide, options = {}) {
  const { init, path = '/', ...rest } = options;
  const context = await browser.newContext({ viewport, reducedMotion: 'reduce', ...rest });
  if (init) await context.addInitScript(init);
  const page = await context.newPage();
  page.on('pageerror', error => problems.push(`page error: ${error.message}`));
  page.on('console', message => {
    if (message.type() === 'error' && !/Failed to load resource|ERR_FAILED|ERR_INTERNET|missing\.png|[/]app\.js|interactive-widget/.test(message.text())) problems.push(`console: ${message.text()}`);
  });
  await page.goto(base + path, { waitUntil: 'networkidle' });
  return { context, page };
}

const state = page => page.locator('#panel').getAttribute('data-s');
const waitState = (page, name) => page.locator(`#panel[data-s=${name}]`).waitFor({ timeout: 30000 });
const keptPages = page => page.evaluate(() => JSON.parse(localStorage.getItem('cordium-pages') || '[]'));
const remember = async page => cleanup.push(...(await keptPages(page)).filter(entry => entry.key));

// The clipboard permission differs per browser, so tests stand in for the reading side only.
const clipboard = text => `Object.defineProperty(navigator, 'clipboard', { value: { readText: async () => ${text === null ? "{ throw new DOMException('no', 'NotAllowedError') }" : JSON.stringify(text)}, writeText: async value => { window.copied = value; } } });`;

async function writeHtml(page, html, name) {
  await page.locator('#write').click();
  await page.locator('#html').fill(html);
  if (name) await page.locator('#title').fill(name);
}

const tests = {
  async 'theme, focus, language and reduced motion'(shared) {
    for (const [viewport, scheme] of [[wide, 'light'], [phone, 'dark']]) {
      // Firefox drops Playwright's emulated scheme on pages with an opener policy, so set the browser itself to dark.
      const browser = engineName === 'firefox' && scheme === 'dark' ? await firefox.launch({ firefoxUserPrefs: { 'ui.systemUsesDarkTheme': 1, 'layout.css.prefers-color-scheme.content-override': 0 } }) : shared;
      const { context, page } = await open(browser, viewport, { colorScheme: browser === shared ? scheme : null });
      assert.equal(await page.locator('html').getAttribute('lang'), 'en');
      assert.equal(await page.title(), 'A little HTML. A world to share · cordium');
      const colour = () => page.evaluate(() => getComputedStyle(document.body).backgroundColor);
      const dark = 'rgb(21, 20, 18)';
      const light = 'rgb(255, 255, 255)';
      assert.equal(await colour(), scheme === 'dark' ? dark : light, 'follows the device first');
      assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
      assert.equal(await page.locator('#submit i').evaluate(element => getComputedStyle(element).transitionProperty), 'none');
      if (engineName !== 'webkit') { // Safari only tabs to links when that is switched on.
        await page.keyboard.press('Tab');
        assert.equal(await page.evaluate(() => document.activeElement.textContent), 'Skip to content');
      }
      await page.locator('.theme-toggle').click();
      assert.equal(await colour(), scheme === 'dark' ? light : dark);
      await page.reload({ waitUntil: 'networkidle' });
      assert.equal(await colour(), scheme === 'dark' ? light : dark, 'the choice is remembered');
      assert.equal(await page.evaluate(() => localStorage.getItem('cordium-theme')), scheme === 'dark' ? 'light' : 'dark');
      await context.close();
      if (browser !== shared) await browser.close();
    }
  },

  async 'publish, save the key, open and remove'(browser) {
    for (const viewport of [wide, phone]) {
      const { context, page } = await open(browser, viewport, { acceptDownloads: true, init: clipboard('') });
      await page.locator('#example').click();
      await waitState(page, 'check');
      assert.equal(await page.locator('#file').isVisible(), false, 'the plain file field is only for pages without JavaScript');
      assert.equal(await page.locator('#title').inputValue(), 'Sunday soup club');
      await page.frameLocator('#frame').locator('h1').filter({ hasText: 'Sunday' }).waitFor();
      const posted = page.waitForResponse(response => response.url() === `${base}/api/projects` && response.request().method() === 'POST');
      await page.locator('#submit').click();
      const response = await posted;
      assert([201, 202].includes(response.status()));
      assert(/^[\w-]{16,128}$/.test(response.request().headers()['idempotency-key']));
      const publication = await response.json();
      assert(publication.deletion_secret.length >= 40);
      await waitState(page, 'done');
      await remember(page);
      const status = await (await context.request.get(`${base}/api/publications/${publication.id}`)).json();
      assert.equal(status.state, 'published', '"It’s online" only after it is published');
      assert.equal(await page.locator('#public-link').textContent(), publication.url.replace(/^https?:\/\//, ''));
      assert.equal(await page.locator('#open-link').getAttribute('href'), publication.url);
      assert.equal(await page.evaluate(() => document.activeElement.id), 'result-title');
      const [entry] = await keptPages(page);
      assert.deepEqual(entry, { id: publication.id, key: publication.deletion_secret, name: 'Sunday soup club', waiting: false });
      await page.locator('#copy-secret').click();
      assert.equal(await page.evaluate(() => window.copied), publication.deletion_secret);
      const downloading = page.waitForEvent('download');
      await page.locator('#download-secret').click();
      const download = await downloading;
      assert.equal(download.suggestedFilename(), `cordium-key-${publication.id}.txt`);
      const saved = fs.readFileSync(await download.path(), 'utf8');
      assert(saved.includes(publication.url) && saved.includes(publication.deletion_secret) && !/demo|concept/i.test(saved));
      await download.delete();
      const opening = context.waitForEvent('page');
      await page.locator('#open-link').click();
      const publicPage = await opening;
      await publicPage.locator('h1').filter({ hasText: 'Sunday' }).waitFor();
      await publicPage.close();

      await page.goto(`${base}/remove`);
      await page.locator('#project-id').fill(publication.url);
      await page.locator('#removal-secret').fill('invalid-secret');
      await page.locator('input[type=checkbox]').check();
      await page.getByRole('button', { name: 'Permanently remove page' }).click();
      await page.locator('#removal-status').filter({ hasText: 'key is invalid' }).waitFor();
      await page.locator('#removal-secret').fill(publication.deletion_secret);
      await page.getByRole('button', { name: 'Permanently remove page' }).click();
      await page.locator('#removal-status').filter({ hasText: 'Page removed' }).waitFor();
      assert.equal(await page.locator('#removal-secret').inputValue(), '');
      assert.equal((await context.request.get(publication.url)).status(), 404);
      assert.equal((await keptPages(page)).length, 0, 'the list forgets it too');
      await context.close();
    }
  },

  async 'your pages: delete only after success'(browser) {
    const { context, page } = await open(browser, phone, { init: clipboard(PAGE('Keep me')) });
    await page.locator('#paste').click();
    await waitState(page, 'check');
    await page.locator('#submit').click();
    await waitState(page, 'done');
    await remember(page);
    const [entry] = await keptPages(page);
    await page.locator('#again').click();
    await waitState(page, 'start');
    await page.locator('#pages button').click();
    await page.locator('#one-key').click();
    assert.equal(await page.evaluate(() => window.copied), entry.key);
    await page.locator('#one[open]').waitFor({ state: 'detached' });
    await page.route('**/api/projects/*', route => route.fulfill({ status: 500, body: 'x' }));
    await page.locator('#pages button').click();
    await page.locator('#one-delete').click();
    assert.equal(await page.locator('#one-delete').textContent(), 'Delete for good? Tap again');
    assert.equal((await keptPages(page)).length, 1);
    await page.locator('#one-delete').click();
    await page.locator('#one-error').filter({ hasText: 'couldn’t be deleted' }).waitFor();
    assert.equal((await keptPages(page)).length, 1, 'a failed delete keeps the key');
    await page.unroute('**/api/projects/*');
    await page.locator('#one-delete').click();
    await page.locator('#one-delete').click();
    await page.locator('#mine').waitFor({ state: 'hidden' });
    assert.equal((await context.request.get(`${base}/${entry.id}`)).status(), 404);
    assert.equal(await page.locator('dialog[open]').count(), 0);
    await context.close();
  },

  async 'temporary failures retry with the same key and body'(browser) {
    const { context, page } = await open(browser);
    const sent = [];
    await page.route('**/api/projects', async route => {
      sent.push([route.request().headers()['idempotency-key'], route.request().postData()]);
      await route.fulfill({ status: 503, contentType: 'text/html', headers: { 'Retry-After': '1' }, body: '<html>Temporary upstream failure</html>' });
    });
    await writeHtml(page, PAGE('Retry me'));
    const started = Date.now();
    await page.locator('#submit').click();
    await page.locator('#error').filter({ hasText: 'didn’t answer properly' }).waitFor({ timeout: 20000 });
    assert.equal(sent.length, 4);
    assert(Date.now() - started >= 3200, 'honours Retry-After plus jitter');
    assert.equal((await page.locator('#submit').textContent()).trim(), 'Try again');
    assert.equal(await page.locator('#html').evaluate(field => field.readOnly), true, 'content stays the same while unsure');
    await page.unroute('**/api/projects');

    // The answer is lost after the server saved the page: a retry must not create a second one.
    let lostId;
    await page.route('**/api/projects', async route => {
      sent.push([route.request().headers()['idempotency-key'], route.request().postData()]);
      lostId = (await (await route.fetch()).json()).id;
      await route.abort();
    });
    await page.locator('#submit').click();
    await page.locator('#error').filter({ hasText: 'connection dropped' }).waitFor();
    await page.unroute('**/api/projects');
    const again = page.waitForRequest(request => request.url() === `${base}/api/projects`);
    await page.locator('#submit').click();
    const request = await again;
    sent.push([request.headers()['idempotency-key'], request.postData()]);
    await waitState(page, 'done');
    assert.equal(new Set(sent.map(String)).size, 1);
    const [entry] = await keptPages(page);
    assert.equal(entry.id, lostId);
    assert.equal(entry.key, null);
    assert(/lost/.test(await page.locator('#key-text').textContent()));
    assert.equal(await page.locator('#key-buttons').isVisible(), false);
    await context.close();
  },

  async 'limits and paused publishing explain what to do'(browser) {
    const { context, page } = await open(browser, phone);
    let reply = { status: 503, json: { error: 'Back after lunch.', error_code: 'publishing_paused', resume_at: null }, headers: { 'Retry-After': '60' } };
    let count = 0;
    await page.route('**/api/projects', route => { count += 1; return route.fulfill(reply); });
    await writeHtml(page, PAGE('Paused'));
    await page.locator('#submit').click();
    await page.locator('#error').filter({ hasText: 'Back after lunch. Your page wasn’t sent.' }).waitFor();
    assert.equal(count, 1);
    assert.equal(await page.locator('#html').evaluate(field => field.readOnly), false);
    reply = { status: 429, json: { error: 'x', error_code: 'uploads' }, headers: { 'Retry-After': '1800' } };
    await page.locator('#submit').click();
    await page.locator('#progress-text').filter({ hasText: 'You’ve used this hour’s uploads. Trying again at' }).waitFor();
    await page.locator('#leave').click(); // A long wait never traps anyone.
    await waitState(page, 'start');
    assert.equal(await page.locator('#resume').textContent(), 'Continue with your page');
    await page.locator('#resume').click();
    await page.locator('#tab-code').click();
    assert((await page.locator('#html').inputValue()).includes('Paused'), 'the draft is kept');
    reply = { status: 507, json: { error: 'full' } };
    await page.locator('#submit').click();
    await page.locator('#error').filter({ hasText: 'cordium is full right now' }).waitFor();
    assert.equal(count, 3);
    await context.close();
  },

  async 'queued pages are saved at once and never shown as online early'(browser) {
    const { context, page } = await open(browser);
    let release = false;
    await page.route('**/api/publications/*', async route => {
      const response = await route.fetch();
      const data = await response.json();
      await route.fulfill({ response, json: release ? data : { ...data, state: 'queued', queued_ahead: 2 } });
    });
    await writeHtml(page, PAGE('In line'), 'My queued page');
    await page.locator('#submit').click();
    await page.locator('#progress-text').filter({ hasText: '2 ahead of it in line' }).waitFor({ timeout: 15000 });
    let [entry] = await keptPages(page);
    assert(entry.key.length >= 40 && entry.waiting === true, 'the key is saved while still queued');
    await remember(page);
    assert.equal(await state(page), 'check');
    assert(!/It’s online/.test(await page.locator('#submit').textContent()));

    // Closing the tab now loses nothing.
    const second = await context.newPage();
    await second.goto(base);
    assert.equal(await second.locator('#pages b').first().textContent(), 'My queued page');
    await second.close();

    // Leaving while queued keeps the page in the list, and the old check cannot pull anyone back.
    await page.locator('#leave').click();
    await waitState(page, 'start');
    assert.equal(await page.locator('#resume').isVisible(), false);
    release = true;
    await page.waitForFunction(() => JSON.parse(localStorage.getItem('cordium-pages'))[0].waiting === false, null, { timeout: 20000 });
    await page.waitForTimeout(1500);
    assert.equal(await state(page), 'start');
    [entry] = await keptPages(page);
    assert.equal(entry.name, 'My queued page');
    await context.close();
  },

  async 'two tabs do not lose each other’s keys'(browser) {
    const { context, page } = await open(browser);
    const other = await context.newPage();
    await other.goto(base);
    for (const [tab, name] of [[page, 'Tab one'], [other, 'Tab two']]) {
      await writeHtml(tab, PAGE(name));
      await tab.locator('#submit').click();
      await waitState(tab, 'done');
    }
    assert.deepEqual((await keptPages(page)).map(entry => entry.name).sort(), ['Tab one', 'Tab two']);
    await remember(page);
    await context.close();
  },

  async 'blocked storage asks people to keep the key'(browser) {
    const { context, page } = await open(browser, phone, { init: "Storage.prototype.setItem = () => { throw new DOMException('full', 'QuotaExceededError'); };" });
    await writeHtml(page, PAGE('No storage'));
    await page.locator('#submit').click();
    await waitState(page, 'done');
    assert.equal(await page.locator('#key-text').textContent(), 'You need the deletion key, and it’s only shown now. Save it somewhere safe.');
    await page.locator('#again').click();
    await page.locator('#pages button').click();
    await page.locator('#one-delete').click();
    await page.locator('#one-delete').click();
    await page.locator('#mine').waitFor({ state: 'hidden' });
    await context.close();
  },

  async 'pasting'(browser) {
    const answer = 'Here is your page:\n\n```css\nbody{color:red}\n```\n\n```html\n' + PAGE('From a chat') + '\n```\n\nEnjoy! Use <b>bold</b> text.';
    let run = await open(browser, phone, { init: clipboard(answer) });
    await run.page.locator('#paste').click();
    await waitState(run.page, 'check');
    assert.equal(await run.page.locator('#html').inputValue(), PAGE('From a chat'));
    assert.equal(await run.page.locator('#title').inputValue(), 'From a chat');
    await run.context.close();

    // A real page that merely shows ``` inside must stay complete.
    const documentation = PAGE('Docs', '<pre>\n```html\n<p>sample</p>\n```\n</pre>');
    run = await open(browser, phone, { init: clipboard(documentation) });
    await run.page.locator('#paste').click();
    assert.equal(await run.page.locator('#html').inputValue(), documentation);
    await run.context.close();

    for (const [text, message] of [['just some words', 'isn’t HTML'], ['', 'Nothing copied yet']]) {
      run = await open(browser, phone, { init: clipboard(text) });
      await run.page.locator('#paste').click();
      await run.page.locator('#oops').filter({ hasText: message }).waitFor();
      assert.equal(await state(run.page), 'start');
      await run.context.close();
    }

    run = await open(browser, phone, { init: clipboard(null) });
    await run.page.locator('#paste').click();
    await waitState(run.page, 'check');
    assert.equal(await run.page.evaluate(() => document.activeElement.id), 'html', 'a blocked clipboard opens the editor');
    await run.page.locator('#html').fill(PAGE('My draft'));
    await run.page.locator('#leave').click();
    await run.page.locator('#paste').click();
    assert((await run.page.locator('#html').inputValue()).includes('My draft'), 'an unsent page is never wiped');
    await run.context.close();
  },

  async 'files'(browser) {
    const { context, page } = await open(browser);
    await page.locator('#file').setInputFiles({ name: 'photo.png', mimeType: 'image/png', buffer: Buffer.from('x') });
    await page.locator('#oops').filter({ hasText: 'isn’t an HTML file' }).waitFor();
    await page.locator('#file').setInputFiles({ name: 'big.html', mimeType: 'text/html', buffer: Buffer.alloc(10000001, 'a') });
    await page.locator('#oops').filter({ hasText: 'over 10 MB' }).waitFor();
    await page.locator('#file').setInputFiles({ name: 'my page.html', mimeType: 'text/html', buffer: Buffer.from('<h1>Hi</h1><img src="img/missing.png"><img src="https://example.com/ok.png"><script src="app.js"></script>') });
    await waitState(page, 'check');
    assert.equal(await page.locator('#title').inputValue(), 'my page');
    assert.equal(await page.locator('#warn').textContent(), 'missing.png and app.js won’t show. Put everything inside the one HTML file.');
    await context.close();
  },

  async 'preview behaves like the published page and stays isolated'(browser) {
    const probe = PAGE('Probe', '<script>document.body.dataset.scripts="working";try{localStorage.setItem("a","1");document.body.dataset.storage="allowed"}catch(e){document.body.dataset.storage="blocked"}try{parent.document.title;document.body.dataset.parent="open"}catch(e){document.body.dataset.parent="closed"}</script>');
    const { context, page } = await open(browser);
    await writeHtml(page, probe);
    await page.locator('#tab-preview').click();
    const body = page.frameLocator('#frame').locator('body[data-parent]');
    await body.waitFor();
    assert.equal(await page.locator('#frame').getAttribute('sandbox'), 'allow-scripts allow-forms');
    assert.equal(await body.getAttribute('data-scripts'), 'working');
    assert.equal(await body.getAttribute('data-storage'), 'blocked');
    assert.equal(await body.getAttribute('data-parent'), 'closed');
    const headers = path => context.request.get(base + path).then(response => response.headers());
    await page.locator('#submit').click();
    await waitState(page, 'done');
    await remember(page);
    const [entry] = await keptPages(page);
    assert.equal((await headers('/preview'))['content-security-policy'], (await headers(`/${entry.id}`))['content-security-policy']);
    await context.close();
  },

  async 'the back button works at every step'(browser) {
    const { context, page } = await open(browser, phone, { init: clipboard(PAGE('Back')) });
    const steps = () => page.evaluate(() => history.length);
    const start = await steps();
    await page.locator('[data-sheet=ai]').click();
    await page.locator('#ai[open]').waitFor();
    await page.goBack();
    assert.equal(await page.locator('dialog[open]').count(), 0);
    assert.equal(await state(page), 'start');
    await page.locator('#paste').click();
    await waitState(page, 'check');
    for (let index = 0; index < 3; index += 1) {
      await page.locator('#tab-code').click();
      await page.locator('#tab-preview').click();
    }
    await page.waitForTimeout(500);
    assert.equal(await steps(), start + 1, 'previews add no steps');
    await page.goBack();
    await waitState(page, 'start');
    assert.equal(await page.locator('#resume').textContent(), 'Continue with “Back”');
    await page.locator('#resume').click();
    await page.locator('#submit').click();
    await waitState(page, 'done');
    await remember(page);
    await page.goBack();
    await waitState(page, 'start');
    assert.equal(await page.locator('#resume').isVisible(), false);
    await page.goForward();
    await waitState(page, 'done');
    await page.reload({ waitUntil: 'networkidle' });
    assert.equal(await state(page), 'start');
    assert.equal(await page.locator('#pages li').count(), 1);
    await context.close();
  },

  async 'the cut corner survives the preview and back'(browser) {
    const { context, page } = await open(browser, phone, { reducedMotion: 'no-preference', init: clipboard('just words') });
    for (const pause of [30, 400]) {
      await page.locator(await page.locator('#resume').isVisible() ? '#resume' : '#example').click();
      await page.waitForTimeout(pause);
      await page.goBack();
      await waitState(page, 'start');
      await page.locator('#paste').click();
      await page.locator('#oops').waitFor();
      const panel = await page.locator('#panel').evaluate(element => ({ clip: getComputedStyle(element).clipPath, paint: getComputedStyle(element).backgroundImage, cut: getComputedStyle(element).getPropertyValue('--c').trim(), moving: element.getAnimations().length }));
      assert(panel.clip === 'none' && /gradient\(135deg/.test(panel.paint) && panel.cut !== '0px' && panel.moving === 0);
    }
    await context.close();
  },

  async 'finishing while a sheet is open'(browser) {
    const { context, page } = await open(browser);
    await page.route('**/api/publications/*', async route => {
      await new Promise(resolve => setTimeout(resolve, 1500));
      await route.continue();
    });
    await writeHtml(page, PAGE('Sheet'));
    await page.locator('#submit').click();
    await page.locator('[data-sheet=dev]').click();
    await page.locator('#dev[open]').waitFor();
    await waitState(page, 'done');
    await remember(page);
    assert.equal(await page.locator('dialog[open]').count(), 0);
    await page.goBack();
    await waitState(page, 'start');
    await context.close();
  },

  async 'keyboard shortcut and empty editor'(browser) {
    const { context, page } = await open(browser);
    await page.locator('#write').click();
    await page.keyboard.press('Control+Enter');
    await page.locator('#error').filter({ hasText: 'Add your HTML first.' }).waitFor();
    await page.locator('#html').fill('plain words');
    await page.keyboard.press('Control+Enter');
    await page.locator('#error').filter({ hasText: 'isn’t HTML yet' }).waitFor();
    await page.locator('#html').fill(PAGE('Shortcut'));
    await page.keyboard.press('Control+Enter');
    await waitState(page, 'done');
    await remember(page);
    await context.close();
  },

  async 'publishing without JavaScript'(browser) {
    const context = await browser.newContext({ viewport: phone, javaScriptEnabled: false });
    const page = await context.newPage();
    await page.goto(base);
    await page.locator('#title').fill('No JavaScript');
    await page.locator('#html').fill(PAGE('Plain form'));
    await page.locator('#submit').click();
    await page.getByText('Save your private deletion secret').waitFor();
    const [url, key] = await page.locator('.addr').allTextContents();
    cleanup.push({ id: url.trim().split('/').pop(), key: key.trim() });
    await context.close();
  },

  async 'published pages cannot post forms or use storage'(browser) {
    const context = await browser.newContext();
    const response = await context.request.post(`${base}/api/projects`, {
      data: '<!doctype html><html lang="en"><body><form method="post" action="https://blocked-form.invalid/submit"><input name="sample" value="harmless-check"><button>Test form</button></form><script>document.body.dataset.scripts="working";try{localStorage.setItem("isolation-check","1");document.body.dataset.storage="allowed"}catch(error){document.body.dataset.storage="blocked"}</script></body></html>',
      headers: { 'Content-Type': 'text/html' }
    });
    const publication = await response.json();
    cleanup.push({ id: publication.id, key: publication.deletion_secret });
    for (let attempt = 0; attempt < 100; attempt += 1) {
      if ((await (await context.request.get(`${base}/api/publications/${publication.id}`)).json()).state === 'published') break;
      await new Promise(resolve => setTimeout(resolve, 100));
    }
    const page = await context.newPage();
    let externalPosts = 0;
    await page.route('https://blocked-form.invalid/**', async route => {
      externalPosts += 1;
      await route.abort();
    });
    await page.goto(publication.url);
    assert.equal(await page.locator('body').getAttribute('data-scripts'), 'working');
    assert.equal(await page.locator('body').getAttribute('data-storage'), 'blocked');
    await page.evaluate(() => document.querySelector('form').requestSubmit());
    await page.waitForTimeout(500);
    assert.equal(externalPosts, 0);
    await context.close();
  }
};

(async () => {
  const browser = await engine.launch({ headless: true });
  let failed = 0;
  try {
    for (const [name, test] of Object.entries(tests)) {
      if (process.env.ONLY && !name.includes(process.env.ONLY)) continue;
      const before = problems.length;
      try {
        await test(browser);
        assert.deepEqual(problems.slice(before), []);
        console.log(`PASS: ${engineName}: ${name}`);
      } catch (error) {
        failed += 1;
        console.error(`FAIL: ${engineName}: ${name}`);
        console.error(String(error.stack || error).replace(/[A-Za-z0-9_=-]{32,}/g, '[REDACTED]').split('\n').slice(0, 9).join('\n'));
      }
    }
    const context = await browser.newContext();
    for (const { id, key } of cleanup) await context.request.delete(`${base}/api/projects/${id}`, { headers: { Authorization: `Bearer ${key}` } });
  } finally {
    await browser.close();
  }
  console.log(failed ? `${failed} browser test(s) failed` : 'All browser tests passed');
  process.exitCode = failed ? 1 : 0;
})();
