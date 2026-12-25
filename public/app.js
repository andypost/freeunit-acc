"use strict";

// Renders the public state file of the project.  The text of that file goes
// to the page with textContent only, and a link must point to GitHub.
(function () {
  var LIVE = "https://raw.githubusercontent.com/andypost/freeunit-model/state/state.json";
  var TITLES = LIVE.replace("state.json", "titles.json");
  var COPY = "state.json";
  var EVERY_MS = 300000;
  var TIMEOUT_MS = 15000;
  var DAY_MS = 86400000;
  var SVG = "http://www.w3.org/2000/svg";

  var WORDS = {
    "errorpath": "error handling", "lifetime": "memory lifetime", "bounds": "out of bounds",
    "leak": "leaks", "race": "races", "trust": "access, isolation", "config": "configuration",
    "lang-module": "language modules", "process": "processes", "port-ipc": "messages (IPC)",
    "conf-controller": "configuration", "http": "HTTP", "tls": "TLS", "wasm": "WebAssembly",
    "server": "Server", "bug-labels": "Bug labels", "model": "Formal model",
    "control-center": "Control center"
  };

  var T = I18N.t;
  var user = "";        // the name of the key
  var shown = null;     // the state on the page
  var chosen = null;    // the version on the page
  var live = false;     // the last read of LIVE worked
  var titles = {};      // by outside authors: number to title, text only

  function el(id) { return document.getElementById(id); }

  function make(tag, text, cls) {
    var node = document.createElement(tag);
    if (text !== undefined && text !== null) { node.textContent = String(text); }
    if (cls) { node.className = cls; }
    return node;
  }

  function link(url, text) {
    if (typeof url !== "string" || url.indexOf("https://github.com/") !== 0) {
      return make("span", text);
    }
    var a = make("a", text);
    a.href = url;
    return a;
  }

  function fill(id, nodes) {
    var parent = el(id);
    parent.textContent = "";
    nodes.forEach(function (node) {
      parent.appendChild(typeof node === "string" ? document.createTextNode(node) : node);
    });
  }

  function rows(value) { return Array.isArray(value) ? value : []; }

  function word(key) {
    return T(Object.prototype.hasOwnProperty.call(WORDS, key) ? WORDS[key] : key);
  }

  function day(text) {
    var date = new Date(text);
    return isNaN(date) ? T("no date") : date.toLocaleDateString(I18N.code === "en" ? "en-GB" : I18N.code,
      { day: "numeric", month: "long", year: "numeric", timeZone: "UTC" });
  }

  function clock(text) {
    var date = new Date(text);
    return isNaN(date) ? T("no date") : date.toLocaleString(I18N.code === "en" ? "en-GB" : I18N.code,
      { day: "numeric", month: "long", hour: "2-digit", minute: "2-digit", timeZoneName: "short" });
  }

  function relative(n, unit) {
    return new Intl.RelativeTimeFormat(I18N.code, { numeric: unit === "day" ? "auto" : "always" })
      .format(n, unit);
  }

  function ago(text) {
    var min = Math.round((Date.now() - Date.parse(text)) / 60000);
    if (isNaN(min)) { return T("no date"); }
    if (min < 60) { return relative(-Math.max(min, 0), "minute"); }
    if (min < 48 * 60) { return relative(-Math.round(min / 60), "hour"); }
    return relative(-Math.round(min / 1440), "day");
  }

  // Opens a part of the page and everything around it, and goes there.
  function reveal(id) {
    var box = el(id);
    if (!box || box.tagName !== "DETAILS") { return; }
    for (var node = box; node; node = node.parentElement) {
      if (node.tagName === "DETAILS") { node.open = true; }
    }
    box.scrollIntoView();
    box.querySelector("summary").focus({ preventScroll: true });
  }

  // One sign on the first screen.  The state is a shape and a word, too, never
  // only a color: "good", "bad", "wait" or "none" (nothing is known).
  function signal(name, state, value, note, part) {
    var shapes = { good: "M3 9l4 4 8-9", bad: "M9 2v8M9 14v2", wait: "M9 3v6l4 3", none: "M3 9h12" };
    var li = el("signal-" + name);
    var svg = document.createElementNS(SVG, "svg");
    var path = document.createElementNS(SVG, "path");
    var a = make("a");
    li.hidden = !state;
    if (!state) { return; }
    path.setAttribute("d", shapes[state]);
    svg.setAttribute("viewBox", "0 0 18 18");
    svg.setAttribute("aria-hidden", "true");
    svg.appendChild(path);
    a.href = "#" + part;
    a.className = state;
    a.appendChild(svg);
    a.appendChild(make("b", value));
    a.appendChild(document.createTextNode(" "));
    a.appendChild(make("span", note));
    // The same sign again: keep the node, so that the focus stays on it.
    if (!li.firstChild || !li.firstChild.isEqualNode(a)) {
      a.addEventListener("click", function (event) { event.preventDefault(); reveal(part); });
      li.textContent = "";
      li.appendChild(a);
    }
  }

  function item(i) {
    var li = make("li");
    li.appendChild(link(i.url, "#" + i.number));
    li.appendChild(make("span", i.type === "issue" ? T("issue") : i.draft ? T("draft PR") : T("PR"), "kind"));
    var title = i.title || titles[i.number];
    li.appendChild(typeof title === "string" ? make("span", title)
      : make("span", T("title not shown: outside author"), "none"));
    return li;
  }

  function figure(name, value, url, cls) {
    var div = make("div");
    var dd = make("dd", null, cls);
    dd.appendChild(url ? link(url, value) : make("span", value));
    div.appendChild(make("dt", name));
    div.appendChild(dd);
    return div;
  }

  // The next release, the patch after it even before it has a milestone, and
  // the next milestone of another line: 1.37.4, 1.37.5, 1.38.
  function versions(state) {
    var next = state.next_release;
    if (!next) { return []; }
    var line = function (title) { return title.split(".").slice(0, 2).join("."); };
    var parts = next.milestone.split(".");
    var patch = parts.slice(0, 2).concat((Number(parts[2]) || 0) + 1).join(".");
    var after = rows(state.milestones).map(function (m) { return m.title; }).filter(function (title) {
      return title.localeCompare(next.milestone, "en", { numeric: true }) > 0
        && line(title) !== line(next.milestone);
    })[0];
    return [next.milestone, patch].concat(after || []);
  }

  function tabs(state, names) {
    fill("versions", names.map(function (name) {
      var button = make("button", name);
      button.type = "button";
      button.setAttribute("aria-pressed", String(name === chosen));
      button.addEventListener("click", function () {
        chosen = name;
        render(state);
        el("versions").querySelector("[aria-pressed=true]").focus();
      });
      return button;
    }));
  }

  function group(id, name, items, lamp) {
    return { id: id, name: name, items: items, lamp: lamp };
  }

  // What the page counts for one version.  Every pull request and issue is in
  // one group; the release candidate itself is in none.
  function groups(state, stone, candidate) {
    var list = [];
    if (stone) {
      var open = rows(stone.open).filter(function (o) { return o.number !== candidate; });
      var pulls = open.filter(function (o) { return o.type !== "issue"; });
      if (stone.backport) {
        list.push(group("backport", T("In the backport"), rows(stone.backport), "done"));
        list.push(group("merged", T("Merged, not in the backport yet"), rows(stone.merged), "wait"));
      } else if (stone.merged) {
        list.push(group("merged", T("Merged into master"), rows(stone.merged), "done"));
      }
      list.push(group("ready", T("Open, ready for review"),
        pulls.filter(function (o) { return !o.draft; }), "ready"));
      list.push(group("draft", T("Drafts"), pulls.filter(function (o) { return o.draft; }), "draft"));
      list.push(group("issues", T("Open issues"),
        open.filter(function (o) { return o.type === "issue"; }), "issue"));
    }
    if (state.unsorted) {
      list.push(group("unsorted", T("Waiting for a version"), rows(state.unsorted), null));
    }
    return list;
  }

  function lists(found) {
    var opened = {};
    el("lists").querySelectorAll("details").forEach(function (d) { opened[d.id] = d.open; });
    fill("lists", found.map(function (g) {
      var box = make("details");
      var head = make("summary");
      var list = make("ul", null, "items");
      box.id = "g-" + g.id;
      box.open = !!opened[box.id];
      head.appendChild(make("b", g.name));
      head.appendChild(make("span", g.items.length));
      box.appendChild(head);
      if (g.id === "unsorted") {
        box.appendChild(make("p", T("Open on GitHub with no milestone, so they belong to no version yet. " +
          "Pull requests: {pulls}, issues: {issues}. The list is the same for every version.", {
          pulls: g.items.filter(function (i) { return i.type !== "issue"; }).length,
          issues: g.items.filter(function (i) { return i.type === "issue"; }).length })));
      }
      g.items.forEach(function (i) { list.appendChild(item(i)); });
      box.appendChild(list);
      return box;
    }));
  }

  // A number at the top opens its list.
  function count(g) {
    var div = make("div");
    var dd = make("dd");
    var a = make("a", g.items.length);
    a.href = "#g-" + g.id;
    a.setAttribute("aria-label", g.name + ": " + g.items.length);
    a.addEventListener("click", function (event) {
      event.preventDefault();
      reveal("g-" + g.id);
    });
    dd.appendChild(a);
    div.appendChild(make("dt", g.name, g.lamp && "key " + g.lamp));
    div.appendChild(dd);
    return div;
  }

  function release(state) {
    var next = state.next_release;
    var last = state.latest_release || {};
    var figures = [figure(T("Latest release, {day}", { day: day(last.published_at) }), last.tag, last.url)];
    var names = versions(state);

    if (names.indexOf(chosen) < 0) { chosen = names[0] || null; }
    tabs(state, names);

    var stone = rows(state.milestones).filter(function (m) { return m.title === chosen; })[0];
    var c = next && next.milestone === chosen ? next.candidate : null;
    var found = groups(state, stone, c && c.number);
    var lamps = [];
    var left = 0;

    found.forEach(function (g) {
      if (!g.lamp) { return; }
      if (g.lamp !== "done" && g.lamp !== "wait") { left += g.items.length; }
      g.items.forEach(function (o) {
        var a = link(o.url, g.lamp === "done" ? "" : o.number);
        a.className = g.lamp;
        a.title = "#" + o.number + (o.title ? " " + o.title : "");
        // The lists hold the same links, so only they are in the tab order.
        a.tabIndex = -1;
        a.setAttribute("aria-hidden", "true");
        lamps.push(a);
      });
    });
    fill("lamps", lamps);

    el("headline").textContent = !chosen ? T("No release is planned")
      : !stone ? T("FreeUnit {version}: no milestone yet", { version: chosen })
      : left ? T("FreeUnit {version}: {n} still open", { version: chosen, n: left })
      : T("FreeUnit {version}: nothing left open", { version: chosen });
    el("lamps-note").textContent = !chosen ? ""
      : (stone ? T("Each light is a pull request or an issue of {version}.", { version: chosen })
        : T("GitHub has no milestone {version}, so nothing can be sorted into it.", { version: chosen }))
        + " " + T("Read from GitHub: {time}.", { time: clock(state.generated_at) });

    if (stone && stone.due) {
      // Whole days between two UTC dates.
      var days = Math.round((Date.parse(stone.due) - Math.floor(Date.now() / DAY_MS) * DAY_MS) / DAY_MS);
      signal("date", days < 0 ? "bad" : "wait", relative(days, "day"),
        T("Planned for {day}", { day: day(stone.due) }), "open");
    } else {
      signal("date", null);
    }

    if (c) {
      var k = c.checks || {};
      signal("checks", k.failed ? "bad" : k.pending ? "wait" : k.passed ? "good" : "none",
        k.failed ? T("Failed: {n}", { n: k.failed }) : k.pending ? T("Running: {n}", { n: k.pending })
          : k.passed ? T("Passed: {n}", { n: k.passed }) : T("No data"),
        T("Checks of the candidate"), "open");
      figures.push(figure(c.draft ? T("Release candidate, draft") : T("Release candidate, ready for review"),
        "#" + c.number, c.url));
      figures.push(figure(
        T("Checks of the candidate. Passed: {passed}, running: {pending}, skipped: {skipped}", k),
        T("Failed: {n}", { n: k.failed }), null, k.failed ? "bad" : ""));
    } else {
      signal("checks", null);
    }

    // The groups that are not empty, in words, for the closed part.
    el("open-short").textContent = found.filter(function (g) { return g.items.length; })
      .map(function (g) { return g.name + ": " + g.items.length; }).join(", ");
    fill("counts", found.map(count));
    fill("figures", figures);
    el("h-open").textContent = chosen ? T("What is in {version}", { version: chosen }) : T("Still open");
    lists(found);
    return names;
  }

  function later(state, above) {
    var opened = {};
    el("later").querySelectorAll("details[open]").forEach(function (d) { opened[d.id] = true; });

    var stones = rows(state.milestones).filter(function (m) { return above.indexOf(m.title) < 0; });
    el("later-short").textContent = stones.map(function (m) { return m.title; }).join(", ");
    fill("later", stones.map(function (m) {
      var open = rows(m.open);
      var box = make("details");
      var head = make("summary");
      var list = make("ul", null, "items");
      box.id = "m-" + m.title;
      box.open = !!opened[box.id];
      head.appendChild(make("b", m.title));
      head.appendChild(make("span", m.due
        ? T("Open: {n}, planned for {day}", { n: open.length, day: day(m.due) })
        : T("Open: {n}, no date yet", { n: open.length })));
      box.appendChild(head);
      open.forEach(function (o) { list.appendChild(item(o)); });
      box.appendChild(list);
      return box;
    }));
  }

  function bars(id, counts) {
    var names = Object.keys(counts || {}).filter(function (k) { return k !== "other"; });
    names.sort(function (a, b) { return counts[b] - counts[a]; });
    if (counts && counts.other) { names.push("other"); }
    var top = Math.max.apply(null, names.map(function (k) { return counts[k]; }).concat(1));

    fill(id, names.map(function (name) {
      var li = make("li");
      var svg = document.createElementNS(SVG, "svg");
      var rect = document.createElementNS(SVG, "rect");
      svg.setAttribute("aria-hidden", "true");
      rect.setAttribute("width", 100 * counts[name] / top + "%");
      rect.setAttribute("height", "14");
      rect.setAttribute("rx", "3");
      svg.appendChild(rect);
      li.appendChild(make("span", word(name)));
      li.appendChild(svg);
      li.appendChild(make("span", counts[name], "n"));
      return li;
    }));
  }

  function status() {
    el("user").textContent = T("Signed in as {user}", { user: user });
    el("user").hidden = !user;
    var node = el("status");
    var old = !(Date.now() < Date.parse(shown.stale_after));
    var when = { ago: ago(shown.generated_at) };
    node.textContent = old
      ? live ? T("Old data, collected {ago}", when) : T("Old data, collected {ago}, saved copy", when)
      : live ? T("Collected {ago}", when) : T("Collected {ago}, saved copy", when);
    node.className = old ? "stale" : "";
  }

  function render(state) {
    var bugs = state.bug_statistics || {};
    var model = state.model_manifest || {};

    later(state, release(state));

    el("bugs-short").textContent = T("{n} fixed bugs since 2017", { n: bugs.fixed });
    fill("bugs-note", [
      T("Counted on {day}. Newer commits that are not sorted yet: {n}.",
        { day: day(bugs.as_of), n: bugs.unlabelled_commits }),
      " ", link(bugs.method, T("How they are counted"))]);
    bars("by-class", bugs.by_class);
    bars("by-component", bugs.by_component);

    fill("model", [
      T("Closed properties: {closed} of {rows}. Closed means: when the fault is put back into the " +
        "model, the checker finds it. This is a check of the model, not a proof about the server.",
        { closed: model.closed, rows: model.rows }),
      " ", link(model.url, T("List of the properties"))]);

    fill("sources", rows(state.sources).map(function (s) {
      var li = make("li");
      li.appendChild(link(s.url, word(s.id)));
      li.appendChild(make("span", T("read {ago}", { ago: ago(s.as_of) }), "kind"));
      return li;
    }));
  }

  // The newer of the two files wins, so a slow or blocked GitHub leaves the
  // saved copy on the page, with its age.
  function take(state) {
    if (!state || state.version !== 1 || isNaN(Date.parse(state.generated_at))) {
      throw new Error("unknown format");
    }
    if (shown && Date.parse(state.generated_at) < Date.parse(shown.generated_at)) { return; }
    // A file from before "unsorted" has no lists of merged pull requests.
    if (shown && shown.unsorted && !state.unsorted) { return; }
    render(state);
    shown = state;
  }

  function get(url) {
    return fetch(url, { cache: "no-cache", credentials: "same-origin",
                        signal: AbortSignal.timeout(TIMEOUT_MS) })
      .then(function (response) {
        if (!response.ok) { throw new Error("HTTP " + response.status); }
        // The route of a named key adds this header.
        if (url === COPY) { user = response.headers.get("X-Control-User") || ""; }
        return response.json();
      })
      .then(take);
  }

  // These titles are not in the state file, because agents read that one.
  function outside() {
    return fetch(TITLES, { cache: "no-cache", signal: AbortSignal.timeout(TIMEOUT_MS) })
      .then(function (response) { return response.ok ? response.json() : null; })
      .then(function (file) {
        if (!file || file.version !== 1 || JSON.stringify(file.titles) === JSON.stringify(titles)) { return; }
        titles = file.titles;
        if (shown) { render(shown); }
      })
      .catch(function () { /* the page says that a title is not shown */ });
  }

  function fail() {
    if (!shown) {
      el("status").textContent = T("The data could not be loaded");
      el("status").className = "stale";
    }
  }

  function refresh() {
    return get(LIVE)
      .then(function () { live = true; }, function () { live = false; })
      .then(function () { if (shown) { status(); } outside(); });
  }

  function tick() {
    (document.hidden ? Promise.resolve() : refresh()).then(function () {
      setTimeout(tick, EVERY_MS);
    });
  }

  window.PAGE = { el: el, make: make, clock: clock, ago: ago, signal: signal };

  I18N.start().then(function () {
    // A link from outside can name a part: /control/#logs.
    var goal = function () { reveal(location.hash.slice(1)); };
    window.addEventListener("hashchange", goal);
    goal();
    I18N.on(function () {
      if (shown) { render(shown); status(); } else { fail(); }
    });
    var copy = get(COPY).then(status, function () {});
    var first = refresh();
    Promise.all([copy, first]).then(fail);
    setTimeout(tick, EVERY_MS);
  });
}());
