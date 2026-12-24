// Browser test of /control/ behind a key: the sign-in form and the page.
// It only reads, so it can also run against a live site.
//
//   CONTROL_PUBLIC_URL=https://example.org CONTROL_KEY_FILE=~/.key.test-bot \
//   CONTROL_USER=test-bot node tests/browser.js
//
// Needs the package "playwright" or "playwright-core".  CHROMIUM is the path of
// a browser, if the package has none.  The key is never printed.
"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");

let playwright;
try { playwright = require("playwright"); } catch { playwright = require("playwright-core"); }

const url = process.env.CONTROL_PUBLIC_URL + "/control/";
const user = process.env.CONTROL_USER;
const key = fs.readFileSync(process.env.CONTROL_KEY_FILE, "utf8").trim();
const LIVE = "https://raw.githubusercontent.com/**";

const tests = {
  async "a wrong key opens nothing"(page) {
    await page.goto(url);
    await page.getByLabel("Access key").fill("short");
    await page.getByRole("button", { name: "Open" }).click();
    await page.getByText("A key has 64 characters").waitFor();
    await page.getByLabel("Access key").fill("0".repeat(64));
    await page.getByRole("button", { name: "Open" }).click();
    await page.getByText("This key does not fit").waitFor();
    assert.equal(await page.locator("#headline").count(), 0);
    assert.deepEqual(await page.context().cookies(), []);
  },

  async "the right key opens the page and is remembered"(page) {
    await signIn(page);
    await page.reload();
    await page.getByText("Signed in as " + user, { exact: true }).waitFor();
    assert.equal(page.url(), url, "the key is not in the address");
    const [cookie] = await page.context().cookies();
    assert.deepEqual([cookie.path, cookie.secure, cookie.sameSite], ["/control/", true, "Strict"]);
  },

  async "the page shows the release and its data"(page) {
    await signIn(page);
    await page.waitForFunction(() => /Collected|collected/.test(document.getElementById("status").textContent));
    assert.match(await page.locator("#headline").textContent(), /^(FreeUnit \d+\.\d+|No release)/);
    assert.ok(await page.locator("#sources li").count() > 0);
  },

  async "without GitHub the saved copy is shown"(page) {
    await page.route(LIVE, (route) => route.abort());
    await signIn(page);
    await page.getByText(/saved copy$/).waitFor();
  },

  async "newer live data replaces the saved copy, older does not"(page) {
    for (const [stamp, version] of [["2099-01-01T00:00:00Z", "9.9.9"], ["2001-01-01T00:00:00Z", null]]) {
      await page.unrouteAll();
      await page.route(LIVE, async (route) => {
        const state = await (await page.request.get(url + "state.json")).json();
        state.generated_at = stamp;
        state.next_release = version && { milestone: version, open_items: 0, closed_items: 1 };
        await route.fulfill({ json: state, headers: { "access-control-allow-origin": "*" } });
      });
      if (version) { await signIn(page); } else { await page.reload(); }
      const headline = page.locator("#headline");
      await page.getByText(/^(Old data, c|C)ollected/).waitFor();
      await page.waitForLoadState("networkidle");
      assert.equal(/9\.9\.9/.test(await headline.textContent()), Boolean(version));
      assert.notEqual(await headline.textContent(), "No release is planned");
    }
  },

  async "every language, on the form and on the page"(page) {
    await page.goto(url);
    const read = (name) => page.evaluate((n) => fetch("lang/" + n + ".json").then((r) => r.json()), name);
    const codes = Object.keys(await read("index"));
    assert.deepEqual(codes, ["en", "de", "es", "fr", "ru", "uk"]);
    const words = { en: null };
    for (const code of codes.slice(1)) {
      words[code] = await read(code);
      await page.locator("#lang").selectOption(code);
      await page.getByLabel(words[code]["Access key"]).waitFor();
    }
    await page.locator("#lang").selectOption("en");
    await signIn(page);
    for (const code of codes.slice(1)) {
      await page.locator("#lang").selectOption(code);
      await page.getByRole("heading", { name: words[code]["Later milestones"] }).waitFor();
      const lines = (await page.locator("body").innerText()).split("\n").map((l) => l.trim());
      const left = Object.keys(words[code]).filter((k) => words[code][k] !== k && lines.includes(k));
      // Two languages can share a word, so look only for whole English texts.
      const own = new Set(Object.values(words[code]));
      assert.deepEqual(left.filter((k) => !own.has(k)), [], code);
      assert.doesNotMatch(lines.join("\n"), /\{\w+\}|undefined|Invalid Date/);
      for (const width of [360, 390, 720, 1200]) {
        await page.setViewportSize({ width, height: 800 });
        // Text that leaves its own box, which a check of the page width can miss.
        assert.deepEqual(await page.evaluate((w) => [...document.querySelectorAll("main *, header *, footer *")]
          .filter((e) => e.clientWidth && e.scrollWidth > e.clientWidth + 1 || e.getBoundingClientRect().right > w)
          .map((e) => e.tagName + " " + e.textContent.slice(0, 40)), width), [], code + " " + width);
      }
    }
    await page.reload();
    await page.getByRole("heading", { name: words.uk["Later milestones"] }).waitFor();
  },

  async "a phone needs no sideways scroll"(page) {
    await page.setViewportSize({ width: 360, height: 700 });
    await signIn(page);
    await page.locator("#sources li").first().waitFor();
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  },
};

async function signIn(page) {
  await page.goto(url);
  await page.getByLabel("Access key").fill(key);
  await page.getByRole("button", { name: "Open" }).click();
  await page.getByText("Signed in as " + user, { exact: true }).waitFor();
}

(async () => {
  const browser = await playwright.chromium.launch({
    executablePath: process.env.CHROMIUM || undefined,
    args: process.getuid() === 0 ? ["--no-sandbox"] : [],
  });
  let failed = 0;
  for (const [name, test] of Object.entries(tests)) {
    const context = await browser.newContext({ locale: "en-US" });
    context.setDefaultTimeout(15000);
    const page = await context.newPage();
    const errors = [];
    page.on("pageerror", (error) => errors.push(error.message));
    try {
      await test(page);
      assert.deepEqual(errors, []);
      console.log("ok    " + name);
    } catch (error) {
      failed++;
      console.log("FAIL  " + name + "\n" + String(error.message).replaceAll(key, "<key>"));
    }
    await context.close();
  }
  await browser.close();
  process.exitCode = failed ? 1 : 0;
})();
