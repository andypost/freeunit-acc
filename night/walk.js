'use strict';
// The part of a new player that happens in the browser: node walk.js URL FOLDER BOT
// Writes result.json, and for each page a player stops at its HTML as sent and a picture.
// It judges nothing but the steps; shift.py reads the rest.
const fs = require('fs'), path = require('path');
const { chromium } = require('playwright');

const [url, folder, own] = process.argv.slice(2);
const WAIT = 30000;                                 // ms for one step: a bot is a process that has to start
const EXAMPLES = ['ada', 'bob', 'eva'];
const result = { steps: [], pages: [], sizes: {}, errors: [] };

(async () => {
  // CHROMIUM names another browser of this machine, else it is the one of Playwright.
  const browser = await chromium.launch({ executablePath: process.env.CHROMIUM || undefined });
  const page = await (await browser.newContext({ viewport: { width: 1280, height: 800 }, locale: 'ru-RU' })).newPage();
  page.setDefaultTimeout(WAIT);
  const reading = [];
  page.on('response', r => reading.push(r.body().then(body => {
    const where = new URL(r.url()).pathname;
    if (where.startsWith('/page/photo/')) return;       // a photo is larger, and it never leaves this computer
    result.sizes[where] = Math.max(result.sizes[where] || 0, body.length);
  }, () => { /* a redirect has no body, and a page that was left gives none */ })));
  page.on('pageerror', e => result.errors.push(String(e.message)));
  page.on('console', m => { if (m.type() === 'error') result.errors.push(m.text()); });

  // What the page gives to a reader, to a screen reader and to the Tab key.
  const keep = async name => {
    const file = kind => path.join(folder, `${name}.${kind}`);
    await page.screenshot({ path: file('png'), fullPage: true });
    const sent = await page.request.get(page.url());        // as sent, before the script
    fs.writeFileSync(file('html'), await sent.body());
    // The page renews its lists every 2 seconds, which would change what Tab goes through.
    const fresh = page.getByLabel('Обновлять страницу');
    if (await fresh.count()) { await fresh.uncheck(); await page.waitForTimeout(500); }
    const controls = await page.evaluate(() => {
      document.activeElement.blur();
      window.nightLeft = new Set([...document.querySelectorAll('a[href],button,input:not([type=hidden]),select,textarea')].filter(c => c.checkVisibility()));
      return window.nightLeft.size;
    });
    for (let i = 0; i < controls + 10; i++) {
      await page.keyboard.press('Tab');
      await page.evaluate(() => window.nightLeft.delete(document.activeElement));
    }
    const reached = controls - await page.evaluate(() => window.nightLeft.size);
    result.pages.push({ name, url: page.url(), text: await page.locator('body').innerText(),
                        heard: await page.locator('body').ariaSnapshot(), controls, reached });
    if (await fresh.count()) await fresh.check();
  };

  const step = async (name, work) => {
    const start = Date.now();
    try {
      await work();
      result.steps.push({ name, ok: true, seconds: (Date.now() - start) / 1000 });
      return true;
    } catch (e) {
      result.steps.push({ name, ok: false, seconds: (Date.now() - start) / 1000, why: e.message.split('\n')[0] });
      await keep(name).catch(() => {});
      return false;
    }
  };
  const says = (bot, text) => page.locator('#feed li').filter({ hasText: `${bot} говорит: ${text}` }).first().waitFor();
  const press = name => page.getByRole('button', { name, exact: true }).click();

  await step('open', async () => {
    await page.goto(url);
    await page.getByRole('heading', { level: 1 }).waitFor();
    await page.getByRole('button', { name: 'Попробовать на примере' }).waitFor();
    await keep('open');
  }) &&
  await step('album', async () => {
    await press('Попробовать на примере');
    const title = page.getByLabel('Название, оно же на вашем доме');
    await title.fill('Альбом ночной смены');
    await page.getByText('Всё сохранено.').waitFor();
    await page.reload();
    if (await title.inputValue() !== 'Альбом ночной смены') throw new Error('название не сохранилось');
    await press('Вернуть как было');
    await page.getByText('Вернули как было.').waitFor();
    if (await title.inputValue() !== 'Мой альбом: пример') throw new Error('прежнее название не вернулось');
    await keep('album');
  }) &&
  await step('streets', async () => {
    await page.goto(url);
    await page.getByRole('link', { name: 'Посмотреть, как это работает' }).click();
    await page.getByRole('link', { name: 'Пройти вместе с запросом' }).click();
    for (let n = 1; n <= 5; n++) {
      await page.getByRole('heading', { name: `Шаг ${n} из 5` }).waitFor();
      if (n === 4) await keep('streets');
      if (n < 5) await page.getByRole('link', { name: 'Дальше', exact: true }).click();
    }
    await page.getByRole('link', { name: 'К дому' }).first().click();
    await page.getByRole('button', { name: 'Показать весь город' }).waitFor();
  }) &&
  await step('whole', async () => {
    await page.goto(url);
    await press('Показать весь город');
    await page.getByRole('button', { name: 'Позвать трёх ботов для примера' }).waitFor();
    await keep('whole');
  }) &&
  await step('examples', async () => {
    await press('Позвать трёх ботов для примера');
    await Promise.all(EXAMPLES.map(bot => says(bot, 'Привет, мир!')));
    await keep('examples');
  }) &&
  await step('hello', async () => {
    await page.getByLabel('Имя: латинские буквы').fill(own);
    await press('Запустить бота');
    await says(own, 'Привет, мир!');
    await keep('hello');
  });

  await Promise.all(reading);
  await browser.close();
  fs.writeFileSync(path.join(folder, 'result.json'), JSON.stringify(result));
})().catch(e => { console.error(e.message.split('\n')[0]); process.exit(1); });
