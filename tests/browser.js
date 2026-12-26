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
    assert.deepEqual([cookie.path, cookie.secure, cookie.sameSite, cookie.httpOnly], ["/control/", true, "Strict", true]);
    assert.equal(await page.evaluate(() => document.cookie), "", "no script can read the key");
  },

  async "a key that no longer fits can be replaced"(page) {
    await signIn(page);
    const [cookie] = await page.context().cookies();
    await page.context().addCookies([{ ...cookie, value: "0".repeat(64) }]);
    await signIn(page);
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
    const saved = await savedState(page);
    for (const [stamp, version] of [["2099-01-01T00:00:00Z", "9.9.9"], ["2001-01-01T00:00:00Z", null]]) {
      await page.unrouteAll();
      await page.route(LIVE, async (route) => {
        const state = structuredClone(saved);
        state.generated_at = stamp;
        state.next_release = version && { milestone: version, open_items: 0, closed_items: 1 };
        await route.fulfill({ json: state, headers: { "access-control-allow-origin": "*" } });
      });
      await page.reload();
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
      await openAll(page);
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

  async "the version switch counts every item once"(page) {
    const saved = await savedState(page);
    const pull = (number, draft) => ({ number, type: "pull", title: "t" + number, draft,
      url: "https://github.com/freeunitorg/freeunit/pull/" + number });
    const issue = (number) => ({ ...pull(number, false), type: "issue" });
    const milestone = (title, open, merged, backport) => ({ title, due: null, open, merged, backport,
      url: "https://github.com/freeunitorg/freeunit/milestone/1" });
    let milestones = [
      milestone("9.7.4", [pull(9, true), pull(8, true), pull(7, false)], [pull(3, false)], [pull(2, false), pull(1, false)]),
      milestone("9.8", [pull(12, true), issue(11)], [pull(10, false)], null),
      milestone("9.8.1", [], [], null), milestone("9.10", [issue(20)], [], null)];
    let unsorted = [pull(31, true), issue(30)];
    await page.route(LIVE, async (route) => {
      const state = structuredClone(saved);
      Object.assign(state, { generated_at: "2099-01-01T00:00:00Z", milestones, unsorted,
        next_release: { milestone: "9.7.4", due: null, branch: "9.7", open_items: 3, closed_items: 3,
          candidate: { number: 9, draft: true, checks: {}, url: pull(9).url } } });
      await route.fulfill({ json: state, headers: { "access-control-allow-origin": "*" } });
    });
    await page.reload();
    await openAll(page);
    const show = async (version) => {
      await page.getByRole("button", { name: version, exact: true }).click();
      return page.locator("#counts > div").evaluateAll((all) => all.map((d) => d.innerText.split("\n").sort().join(" ")));
    };
    await page.getByRole("button", { name: "9.7.4" }).waitFor();
    assert.deepEqual(await page.locator("#versions button").allTextContents(), ["9.7.4", "9.7.5", "9.8"]);
    assert.deepEqual(await show("9.7.4"), ["2 In the backport", "1 Merged, not in the backport yet",
      "1 Open, ready for review", "1 Drafts", "0 Open issues", "2 Waiting for a version"]);
    assert.match(await page.locator("#headline").textContent(), /9\.7\.4: 2 still open/);
    assert.deepEqual(await show("9.7.5"), ["2 Waiting for a version"]);
    assert.match(await page.locator("#headline").textContent(), /9\.7\.5: no milestone yet/);
    assert.deepEqual(await show("9.8"), ["1 Merged into master", "0 Open, ready for review", "1 Drafts",
      "1 Open issues", "2 Waiting for a version"]);
    assert.deepEqual(await page.locator("#later b").allTextContents(), ["9.8.1", "9.10"]);
    await page.getByRole("link", { name: "Drafts: 1" }).click();
    assert.ok(await page.locator("#g-draft .items").getByText("t12").isVisible());

    // A title by an outside author comes from its own file, as text.
    unsorted[1].title = null;
    await page.route("https://raw.githubusercontent.com/**/titles.json", (route) => route.fulfill({
      json: { version: 1, titles: { 30: "<b>outside</b>" } }, headers: { "access-control-allow-origin": "*" } }));
    await page.reload();
    await openAll(page);
    await page.locator("#g-unsorted").getByText("<b>outside</b>").waitFor();

    // A long list is counted and shown whole.
    unsorted = Array.from({ length: 201 }, (_, n) => issue(1000 + n));
    await page.reload();
    await openAll(page);
    assert.equal(await page.locator("#g-unsorted .items li").count(), 201);

    // A state file from before these fields.
    milestones = milestones.map(({ merged, backport, ...old }) => old);
    unsorted = undefined;
    await page.route("**/control/state.json", (route) => route.abort());
    await page.reload();
    await page.getByRole("button", { name: "9.7.4" }).waitFor();
    await openAll(page);
    assert.deepEqual(await show("9.7.4"), ["1 Open, ready for review", "1 Drafts", "0 Open issues"]);
  },

  async "the snapshot of the contributors"(page) {
    await signIn(page);
    await page.getByRole("heading", { name: "Contributors and tasks" }).click();
    assert.ok(await page.getByText(/^Snapshot of /).isVisible());
    assert.ok(await page.locator("#contributors > li").count() >= 8);
  },

  async "the visits and the three views of the log"(page) {
    const at = "2026-12-25T03:30:00Z";
    const group = (level, text, count, before, news) => ({ level, text, count, before, news, first: at, last: at,
      by_hour: [...Array(23).fill(0), count], samples: ["03:00:00 " + text + " <img src=x>"] });
    const files = {};
    await page.route(/\/control\/(logs\.json|messages\.json|log\/\d\d\.txt)$/, (route) => {
      const file = files[route.request().url().split("/control/")[1]];
      return route.fulfill(file === undefined ? { status: 404 } : typeof file === "string" ? { body: file } : { json: file });
    });
    await signIn(page);
    const sign = page.locator("#signal-log a");
    await sign.getByText("No data").waitFor();
    await sign.click();
    await page.getByText("The server gives no groups of its log yet.").waitFor();
    assert.equal(await page.locator("#logs button").count(), 0);

    files["logs.json"] = { version: 1, from: at, to: at, requests: 60,
      agents: [{ name: "GPTBot", kind: "ai", requests: 40 }, { name: "browsers", kind: "browser", requests: 9 },
        { name: "<b>x</b>", kind: "constructor", requests: 1 }], pages: [{ path: "/llms.txt", requests: 20 }] };
    files["messages.json"] = { version: 1, generated_at: at, from: at, to: at, compared: true, messages: 12, groups: 3,
      rows: [group("alert", "process <n> exited", 3, 0, "new"), group("warn", "slow", 7, 2, "grew"), group("info", "same", 2, 2, null)] };
    files["log/03.txt"] = "# hour\n<b>line</b>\n";
    await page.goto(url + "#logs");
    await page.reload();
    await page.getByText(/^Answers that were served: 60, from 25 December/).waitFor();
    assert.deepEqual(await page.locator("#visits li").evaluateAll((all) => all.map((li) => li.textContent)),
      ["GPTBot, AI robots40", "browsers9", "<b>x</b>, constructor1", "/llms.txt20"]);

    const shown = () => page.locator("#log-groups summary").evaluateAll((all) => all.map((s) =>
      [...s.children].map((c) => c.textContent).filter(Boolean).join("|")));
    const news = ["3|alert|process <n> exited|new", "7|warn|slow|was 2"];
    assert.deepEqual(await shown(), news);
    await page.getByText("process <n> exited", { exact: true }).click();
    await page.getByText("03:00:00 process <n> exited <img src=x>").waitFor();
    await page.getByRole("button", { name: "All groups" }).click();
    assert.deepEqual(await shown(), [...news, "2|info|same"]);

    await page.getByRole("button", { name: "One hour of the log" }).click();
    const buttons = await page.locator("#log-hours button").allTextContents();
    assert.deepEqual([buttons.length, buttons[0], buttons[23]], [24, "04", "03"]);
    await page.getByRole("button", { name: "03", exact: true }).click();
    await page.getByText("<b>line</b>").waitFor();
    await page.getByRole("button", { name: "04", exact: true }).click();
    await page.getByText("This hour could not be loaded").waitFor();
  },

  async "the threads and the limits, only for a key that may read them"(page) {
    let file = null;
    await page.route(/\/control\/work\.json$/, (route) => route.fulfill(file ? { json: file } : { status: 404 }));
    await signIn(page);
    await page.locator("#signal-log a").waitFor();
    assert.ok(await page.locator("#work").isHidden());
    assert.ok(await page.locator("#signal-work").isHidden());

    const now = new Date().toISOString();
    const thread = (state, title, needs = null) => ({ state, title, needs, kind: "other", at: now,
      url: needs === "bad link" ? "javascript:alert(1)" : "https://claude.ai/code/project/p?thread=" + title });
    const limit = (agent, used, reset, unit = "%") => ({ agent, what: "week", used, total: 100, unit, reset, seen: now });
    file = { version: 1, generated_at: now, total: 9, done: 5,
      threads: [thread("waiting", "server", "Say <b>yes</b>"), thread("waiting", "link", "bad link"),
        thread("working", "review"), thread("done", "old")],
      limits: [limit("a", 75, "2099-01-01T00:00:00Z"), limit("b", null, null), limit("c", 90, "2020-01-01T00:00:00Z"),
        limit("d", 13, null, "$")] };
    await page.reload();
    await page.locator("#signal-work").getByText("Waiting for you: 2").waitFor();
    await page.locator("#signal-work a").click();
    await page.getByText("Say <b>yes</b>").waitFor();
    assert.equal(await page.getByRole("link", { name: "review" }).count(), 0, "other groups are closed");
    assert.deepEqual(await page.locator("#w-waiting a").evaluateAll((all) => all.map((a) => a.getAttribute("href"))),
      ["https://claude.ai/code/project/p?thread=server", null]);
    const shown = await page.locator("#limits li > span").allTextContents();
    assert.deepEqual(shown, ["25 % left", "not known", "the period is over, no new number yet", "87 % left"]);
    assert.ok(await page.getByText("used 13 of 100 $").isVisible());
  },

  async "a phone needs no sideways scroll"(page) {
    await page.setViewportSize({ width: 360, height: 700 });
    await signIn(page);
    await openAll(page);
    await page.locator("#sources li").first().waitFor();
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  },

  async "the first screen is short, and the keyboard opens the rest"(page) {
    const now = new Date().toISOString();
    const row = { level: "alert", text: "boom", count: 1, before: 0, news: "new", first: now, last: now, by_hour: [], samples: [] };
    let file = { version: 1, generated_at: now, from: now, to: now, compared: true, messages: 1, groups: 1, rows: [row] };
    await page.route("**/control/messages.json", (route) => route.fulfill({ json: file }));
    await signIn(page);
    const sign = page.locator("#signal-log a");
    const state = async () => [await sign.getAttribute("class"), await sign.locator("b").textContent()];
    await sign.getByText("New and grown: 1").waitFor();
    assert.deepEqual(await state(), ["bad", "New and grown: 1"]);
    assert.equal(await page.locator("details.part[open]").count(), 0);
    assert.equal(await page.locator("#log-note").isVisible(), false);

    await sign.focus();
    await page.keyboard.press("Enter");
    assert.ok(await page.locator("#log-note").isVisible());
    assert.equal(await page.evaluate(() => document.activeElement.parentNode.id), "logs");
    await page.keyboard.press("Space");
    assert.equal(await page.locator("#log-note").isVisible(), false);

    for (const [change, want] of [[{ rows: [] }, ["good", "Quiet"]],
      [{ rows: [], compared: false }, ["none", "Nothing to compare with"]],
      [{ generated_at: "2026-01-01T00:00:00Z" }, ["none", "Old data"]]]) {
      file = { ...file, compared: true, generated_at: now, ...change };
      await page.reload();
      await sign.getByText(want[1]).waitFor();
      assert.deepEqual(await state(), want);
    }
  },
};

const openAll = (page) => page.evaluate(() => document.querySelectorAll("details").forEach((d) => { d.open = true; }));

async function savedState(page) {
  await signIn(page);
  return page.evaluate(() => fetch("state.json").then((r) => r.json()));
}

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
