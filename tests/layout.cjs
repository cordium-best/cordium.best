// Layout checks and screenshots of every public page and step. Run against an isolated staging copy.
const { chromium } = require('playwright');
const inspect = require('./inspect.cjs');
const base = process.env.CORDIUM_TEST_URL || 'http://localhost:14320';
const out = process.env.SHOTS || '/shots';
const themes = (process.env.THEMES || 'light,dark').split(',');
const sizes = { small: [320, 568], phone: [390, 844], sideways: [740, 360], tablet: [820, 1180], pc: [1440, 820], ultrawide: [3440, 1330] };
const wanted = (process.env.SIZES || Object.keys(sizes).join(',')).split(',');
const failures = [];

(async () => {
  const browser = await chromium.launch();
  const PAGE = '<!doctype html><title>A name long enough that it has to be shortened somewhere on a small phone screen</title><h1>Hi</h1><img src="photo-of-the-garden.jpg">';
  await Promise.all(themes.map(async colorScheme => {
    for (const [size, [width, height]] of Object.entries(sizes)) {
      if (!wanted.includes(size)) continue;
      const context = await browser.newContext({ viewport: { width, height }, colorScheme, reducedMotion: 'reduce', hasTouch: width < 900, isMobile: width < 900, deviceScaleFactor: width > 3000 ? 1 : width < 500 ? 2 : 1 });
      context.setDefaultTimeout(10000);
      const page = await context.newPage();
      const errors = [];
      page.on('pageerror', error => errors.push(error.message));
      page.on('console', message => { if (message.type() === 'error' && !/Failed to load resource|photo-of-the-garden/.test(message.text())) errors.push(message.text()); });
      const check = async (name, fullPage = false) => {
        await page.evaluate(() => document.fonts.ready);
        for (const issue of await page.evaluate(inspect)) failures.push(`${size} ${colorScheme} ${name}: ${issue}`);
        await page.screenshot({ path: `${out}/${size}-${colorScheme}-${name}.png`, fullPage });
      };
      const go = path => page.goto(base + path, { waitUntil: 'load' });
      await go('/');
      await check('1-home');
      await page.locator('#file').setInputFiles({ name: 'x.png', mimeType: 'image/png', buffer: Buffer.from('x') });
      await page.locator('#oops').waitFor();
      await check('error-message');
      for (const sheet of ['ai', 'dev']) {
        await page.locator(`[data-sheet=${sheet}]`).click();
        await page.locator(`#${sheet}[open]`).waitFor();
        await check(`sheet-${sheet}`);
        await page.goBack();
      }
      await page.locator('#file').setInputFiles({ name: 'x.html', mimeType: 'text/html', buffer: Buffer.from(PAGE) });
      await page.locator('#frame').waitFor();
      await page.frameLocator('#frame').locator('h1').waitFor();
      await check('2-check-warning');
      await page.locator('#tab-code').click();
      await check('2-check-code');
      await page.locator('#leave').click();
      await check('home-draft');
      await page.locator('#example').click();
      await page.frameLocator('#frame').locator('h1').waitFor();
      await check('2-check');
      await page.locator('#submit').click();
      await page.locator('#panel[data-s=done]').waitFor({ timeout: 20000 });
      await check('3-online');
      const [entry] = await page.evaluate(() => JSON.parse(localStorage.getItem('cordium-pages')));
      await page.locator('#again').click();
      await page.locator('#pages button').first().click();
      await check('sheet-page');
      await page.goBack();
      await check('your-pages');
      await context.request.delete(`${base}/api/projects/${entry.id}`, { headers: { Authorization: `Bearer ${entry.key}` } });
      for (const path of ['developers', 'policies', 'status', 'remove', 'a-missing-page']) {
        await go(`/${path}`);
        await check(`page-${path}`, true);
      }
      for (const error of errors) failures.push(`${size} ${colorScheme} console: ${error}`);
      await context.close();
    }
  }));
  await browser.close();
  for (const failure of new Set(failures)) console.error(`FAIL: ${failure}`);
  console.log(failures.length ? `${failures.length} layout problems` : 'PASS: every page and step fits at all sizes, light and dark');
  process.exitCode = failures.length ? 1 : 0;
})();
