// Admin area: every action, and the layout at six sizes in both themes.
// It deletes every page, so it refuses to run anywhere but an isolated local copy with test credentials.
const { chromium } = require('playwright');
const assert = require('node:assert/strict');
const inspect = require('./inspect.cjs');
const base = process.env.CORDIUM_TEST_URL || 'http://localhost:14320';
const out = process.env.SHOTS || '/shots';
const { ADMIN_USERNAME: username, ADMIN_PASSWORD: password } = process.env;
if (!/^http:\/\/localhost:14\d{3}$/.test(base) || process.env.CORDIUM_DISPOSABLE !== 'yes') throw new Error('Run this only on a disposable local copy (CORDIUM_DISPOSABLE=yes).');
const sizes = { small: [320, 568], phone: [390, 844], sideways: [740, 360], tablet: [820, 1180], pc: [1440, 820], ultrawide: [3440, 1330] };
const failures = [];

(async () => {
  const browser = await chromium.launch();
  const context = await browser.newContext({ viewport: { width: 1440, height: 820 }, reducedMotion: 'reduce' });
  context.setDefaultTimeout(10000);
  const page = await context.newPage();
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  page.on('console', message => { if (message.type() === 'error' && !/Failed to load resource/.test(message.text())) errors.push(message.text()); });
  const text = selector => page.locator(selector).first().textContent();
  const publish = (title, html = '<h1>Page</h1>') => context.request.post(`${base}/api/projects`, { data: { title, html }, headers: { Prefer: 'wait=1' } });

  const long = 'A very long title that needs to be shortened on a phone because it goes on and on without stopping';
  await Promise.all(Array.from({ length: 24 }, (_, index) => publish(index ? `Sample page ${index}` : `${long} <script>alert(1)</script>`)));

  // Signing in
  await page.goto(`${base}/admin`);
  assert.equal(new URL(page.url()).pathname, '/admin/login');
  assert(await page.evaluate(() => document.fonts.load('16px Schibsted').then(fonts => fonts.length > 0)), 'the font loads under the admin policy');
  await page.locator('#username').fill(username);
  await page.locator('#password').fill('wrong');
  await page.locator('#show-password').click();
  assert.equal(await page.locator('#password').getAttribute('type'), 'text');
  await page.getByRole('button', { name: 'Sign in' }).click();
  await page.getByText('The username or password is incorrect.').waitFor();
  await page.locator('#username').fill(username);
  await page.locator('#password').fill(password);
  await page.getByRole('button', { name: 'Sign in' }).click();
  await page.getByRole('heading', { name: 'Publications' }).waitFor();
  const state = await context.storageState();
  console.log('PASS: wrong and right password, show password, font');

  // Finding and removing a page
  assert.equal(await page.locator('.project-row').count(), 20);
  await page.getByRole('link', { name: 'Next' }).click();
  assert(/Page 2 of/.test(await text('.pagination')));
  await page.locator('#q').fill('Sample page 7');
  await page.locator('#sort').selectOption('title');
  await page.getByRole('button', { name: 'Search' }).click();
  assert.equal(await page.locator('.project-row').count(), 1);
  const id = await text('.project-row code');
  await page.getByRole('link', { name: 'Remove Sample page 7' }).click();
  assert.equal(await text('.project-summary strong'), 'Sample page 7');
  await page.getByRole('button', { name: 'Delete project' }).click();
  assert.equal((await context.request.get(`${base}/${id}`)).status(), 200, 'nothing is deleted without the tick');
  await page.getByRole('link', { name: 'Cancel' }).click();
  await page.goto(`${base}/admin/delete/${id}`);
  await page.locator('[name=confirm]').check();
  await page.getByRole('button', { name: 'Delete project' }).click();
  await page.locator('.notice').waitFor();
  assert.equal((await context.request.get(`${base}/${id}`)).status(), 404);
  console.log('PASS: pages, search, sort, cancel and remove');

  // Pausing and opening publishing
  const setMode = async (mode, secret = password) => {
    await page.goto(`${base}/admin/settings`);
    await page.locator('#publishing-mode').selectOption(mode);
    assert.equal(await page.locator('#pause-start').isDisabled(), mode !== 'scheduled');
    await page.locator('#publishing-message').fill('Back after lunch.');
    await page.locator('#publishing-password').fill(secret);
    await page.getByRole('button', { name: 'Save availability' }).click();
  };
  await setMode('paused', 'wrong');
  await page.getByText('Your password is incorrect.').waitFor();
  for (const issue of await page.evaluate(inspect)) failures.push(`pc error page: ${issue}`);
  await page.screenshot({ path: `${out}/admin-pc-wrong-password.png` });
  await setMode('paused');
  await page.getByText('Publishing availability saved.').waitFor();
  assert.equal((await publish('Refused')).status(), 503);
  await setMode('open');
  await page.getByText('Publishing availability saved.').waitFor();
  assert([201, 202].includes((await publish('Accepted')).status()));

  // Limits, including one inside the closed "Advanced limits"
  const uploads = await page.locator('#upload_attempts_per_hour').inputValue();
  const deletes = await page.locator('#author_deletes_per_window').inputValue();
  const save = async (uploadLimit, deleteLimit) => {
    await page.locator('#upload_attempts_per_hour').fill(uploadLimit);
    if (!(await page.locator('#author_deletes_per_window').isVisible())) await page.locator('.advanced-limits summary').click();
    await page.locator('#author_deletes_per_window').fill(deleteLimit);
    await page.locator('#settings-password').fill(password);
    await page.getByRole('button', { name: 'Save limits' }).click();
    await page.getByText('Settings saved').waitFor();
  };
  await save('4321', '77');
  assert.equal(await page.locator('#upload_attempts_per_hour').inputValue(), '4321');
  assert((await (await context.request.get(`${base}/developers`)).text()).includes('4321 upload attempts'));
  await save(uploads, deletes);
  console.log('PASS: pause, resume, wrong password, normal and advanced limits');

  // Layout, light and dark. A saved session avoids signing in again.
  const themes = ['light', 'dark'];
  await Promise.all(themes.map(async colorScheme => {
    for (const [size, [width, height]] of Object.entries(sizes)) {
      const owner = await browser.newContext({ viewport: { width, height }, colorScheme, storageState: state, reducedMotion: 'reduce', isMobile: width < 900, hasTouch: width < 900, deviceScaleFactor: width < 500 ? 2 : 1 });
      const visitor = await browser.newContext({ viewport: { width, height }, colorScheme, reducedMotion: 'reduce', isMobile: width < 900, hasTouch: width < 900, deviceScaleFactor: width < 500 ? 2 : 1 });
      const check = async (tab, name) => {
        await tab.evaluate(() => document.fonts.ready);
        assert.equal(await tab.evaluate(() => document.documentElement.dataset.theme), colorScheme);
        for (const issue of await tab.evaluate(inspect)) failures.push(`${size} ${colorScheme} ${name}: ${issue}`);
        await tab.screenshot({ path: `${out}/admin-${size}-${colorScheme}-${name}.png`, fullPage: true });
        await tab.evaluate(() => scrollTo(0, 0));
        await tab.screenshot({ path: `${out}/admin-${size}-${colorScheme}-${name}-view.png` });
      };
      const first = await visitor.newPage();
      await first.goto(`${base}/admin/login`);
      await check(first, 'login');
      const tab = await owner.newPage();
      for (const [name, path] of [['projects', ''], ['none', '?q=nothing-like-this'], ['health', '/observability'], ['settings', '/settings'], ['delete-all', '/delete-all'], ['error', '/not-here']]) {
        await tab.goto(`${base}/admin${path}`);
        for (const summary of await tab.locator('summary').all()) await summary.click();
        await check(tab, name);
      }
      await tab.goto(`${base}/admin`);
      await tab.getByRole('link', { name: /^Remove/ }).first().click();
      await check(tab, 'delete');
      await owner.close();
      await visitor.close();
    }
  }));

  // Deleting everything, then signing out
  await page.goto(`${base}/admin/delete-all`);
  await page.locator('#reauth-password').fill(password);
  await page.locator('#confirmation').fill('delete');
  await page.locator('button.delete').click();
  await page.locator('.msg.err').waitFor();
  assert((await (await context.request.get(`${base}/status.json`)).json()).statistics.live > 0);
  await page.locator('#reauth-password').fill(password);
  await page.locator('#confirmation').fill('DELETE ALL');
  await page.locator('button.delete').click();
  await page.getByText('No publications yet.').waitFor();
  await page.locator('.theme-toggle').click();
  await page.getByRole('button', { name: 'Sign out' }).click();
  await page.locator('#password').waitFor();
  await page.goBack();
  await page.goto(`${base}/admin`);
  assert.equal(new URL(page.url()).pathname, '/admin/login');
  assert.deepEqual(errors, []);
  console.log('PASS: delete all needs the exact words, theme, sign out');
  await browser.close();
  for (const failure of new Set(failures)) console.error(`FAIL: ${failure}`);
  console.log(failures.length ? `${failures.length} layout problems` : 'PASS: every admin page fits at all sizes, light and dark');
  process.exitCode = failures.length ? 1 : 0;
})().catch(error => {
  console.error(`FAIL: ${String(error.stack || error).split(password || '\0').join('[REDACTED]').split('\n').slice(0, 12).join('\n')}`);
  process.exit(1);
});
