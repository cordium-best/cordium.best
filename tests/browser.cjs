const { chromium } = require('playwright');
const assert = require('node:assert/strict');
const fs = require('node:fs');

const base = process.env.CORDIUM_TEST_URL || 'http://localhost:14320';

async function waitForPublication(api, publication) {
  for (let attempt = 0; attempt < 100; attempt += 1) {
    const response = await api.get(`${base}/api/publications/${publication.id}`);
    const status = await response.json();
    if (status.state === 'published') return;
    await new Promise(resolve => setTimeout(resolve, 100));
  }
  throw new Error('Publication did not complete');
}

(async () => {
  const browser = await chromium.launch({ headless: true, args: ['--no-sandbox'] });
  const errors = [];
  try {
    for (const width of [1440, 390]) {
      const context = await browser.newContext({ viewport: { width, height: 1000 }, reducedMotion: 'reduce' });
      const page = await context.newPage();
      page.on('pageerror', () => errors.push('Unexpected browser script error'));
      await page.goto(base, { waitUntil: 'networkidle' });
      assert.equal(await page.locator('html').getAttribute('lang'), 'en');
      assert.equal(await page.evaluate(() => getComputedStyle(document.body).backgroundColor), 'rgb(21, 20, 18)');
      assert.equal(await page.locator('#submit').evaluate(element => getComputedStyle(element).backgroundColor), 'rgb(237, 189, 119)');
      assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
      assert.equal(await page.locator('.progress-line').evaluate(element => getComputedStyle(element).animationName), 'none');
      await page.keyboard.press('Tab');
      assert.equal(await page.evaluate(() => document.activeElement.textContent), 'Skip to content');
      await page.locator('.theme-toggle').click();
      assert.equal(await page.locator('html').getAttribute('data-theme'), 'light');
      await page.reload({ waitUntil: 'networkidle' });
      assert.equal(await page.locator('html').getAttribute('data-theme'), 'light');
      await page.locator('.theme-toggle').click();
      await page.screenshot({ path: `/artifacts/home-${width}.png`, fullPage: true });
      await page.locator('#example').click();
      assert((await page.locator('#html').inputValue()).startsWith('<!doctype html>'));
      if (width === 1440 && process.env.CHECK_TRANSIENT_ERROR === '1') {
        let attempts = 0;
        await page.route('**/api/projects', async route => {
          attempts += 1;
          await route.fulfill({ status: 503, contentType: 'text/html', headers: { 'Retry-After': '1' }, body: '<html>Temporary upstream failure</html>' });
        });
        const started = Date.now();
        await page.locator('#submit').click();
        await page.locator('#error').filter({ hasText: 'Could not confirm publication.' }).waitFor({ timeout: 15000 });
        assert.equal(attempts, 4);
        assert(Date.now() - started >= 3200);
        await page.unroute('**/api/projects');
        console.log('PASS: simulated HTML 503 retried with Retry-After plus jitter; final error uses clear publication guidance');
      }
      const posted = page.waitForResponse(response => response.url() === `${base}/api/projects` && response.request().method() === 'POST');
      await page.locator('#submit').click();
      const response = await posted;
      assert([201, 202].includes(response.status()));
      const publication = await response.json();
      assert(typeof publication.deletion_secret === 'string' && publication.deletion_secret.length >= 40);
      if (width === 1440 && process.env.EXPECT_QUEUE === '1') {
        assert.equal(publication.state, 'queued');
        await page.locator('#progress-text').filter({ hasText: /queue|worker/i }).waitFor();
        fs.writeFileSync('/artifacts/queue-observed', 'queued');
      }
      await page.locator('#result-title').filter({ hasText: 'Your idea has an address.' }).waitFor({ timeout: 30000 });
      assert.equal(await page.locator('#public-link').getAttribute('href'), publication.url);
      assert(await page.locator('#deletion-secret').inputValue() === publication.deletion_secret);
      const downloadEvent = page.waitForEvent('download');
      await page.locator('#download-secret').click();
      const download = await downloadEvent;
      assert(download.suggestedFilename().endsWith('-removal.txt'));
      await download.delete();
      const publicPage = await context.newPage();
      await publicPage.goto(publication.url);
      assert.equal(await publicPage.locator('h1').textContent(), 'Hello, world.');
      await publicPage.close();
      await page.goto(`${base}/remove`);
      await page.locator('#project-id').fill(publication.url);
      await page.locator('#removal-secret').fill('invalid-secret');
      await page.locator('input[type=checkbox]').check();
      await page.getByRole('button', { name: 'Permanently remove page' }).click();
      await page.locator('#removal-status').filter({ hasText: /valid deletion secret|secret is invalid/ }).waitFor();
      await page.locator('#removal-secret').fill(publication.deletion_secret);
      await page.getByRole('button', { name: 'Permanently remove page' }).click();
      await page.locator('#removal-status').filter({ hasText: /Removed at origin/ }).waitFor();
      assert.equal(await page.locator('#removal-secret').inputValue(), '');
      let removed = false;
      for (let attempt = 0; attempt < 50; attempt += 1) {
        if ((await context.request.get(publication.url)).status() === 404) { removed = true; break; }
        await new Promise(resolve => setTimeout(resolve, 200));
      }
      assert(removed);
      await context.close();
      console.log(`PASS: Chromium ${width}px, keyboard focus, reduced motion, theme persistence, publication, secret download and wrong/correct deletion`);
    }

    if (process.env.SKIP_FORM_FIXTURE !== '1') {
    const context = await browser.newContext();
    const response = await context.request.post(`${base}/api/projects`, {
      data: '<!doctype html><html lang="en"><body><form method="post" action="https://blocked-form.invalid/submit"><input name="sample" value="harmless-check"><button>Test form</button></form><script>document.body.dataset.scripts="working";try{localStorage.setItem("isolation-check","1");document.body.dataset.storage="allowed"}catch(error){document.body.dataset.storage="blocked"}</script></body></html>',
      headers: { 'Content-Type': 'text/html' }
    });
    const publication = await response.json();
    await waitForPublication(context.request, publication);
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
    assert.equal((await context.request.delete(`${base}/api/projects/${publication.id}`, { headers: { Authorization: `Bearer ${publication.deletion_secret}` } })).status(), 200);
    await context.close();
    assert.equal(errors.length, 0);
    console.log('PASS: Chromium blocks external form POSTs; published JavaScript works; sandbox blocks same-origin storage; no application page errors');
    } else {
      assert.equal(errors.length, 0);
      console.log('PASS: live application UI flows completed without script errors');
    }

  } finally {
    await browser.close();
  }
})().catch(error => {
  console.error('FAIL: browser regression');
  console.error(String(error.stack || error.name).replace(/[A-Za-z0-9_=\-]{32,}/g, '[REDACTED]').split('\n').slice(0, 8).join('\n'));
  process.exitCode = 1;
});
