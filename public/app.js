"use strict";

// Renders the public state file of the project.  The text of that file goes
// to the page with textContent only, and a link must point to GitHub.
(function () {
  var LIVE = "https://raw.githubusercontent.com/andypost/freeunit-model/state/state.json";
  var COPY = "state.json";
  var EVERY_MS = 300000;
  var TIMEOUT_MS = 15000;
  var MAX_ROWS = 200;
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
  var live = false;     // the last read of LIVE worked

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

  function rows(value) { return Array.isArray(value) ? value.slice(0, MAX_ROWS) : []; }

  function word(key) {
    return T(Object.prototype.hasOwnProperty.call(WORDS, key) ? WORDS[key] : key);
  }

  function day(text) {
    var date = new Date(text);
    return isNaN(date) ? T("no date") : date.toLocaleDateString(I18N.code === "en" ? "en-GB" : I18N.code,
      { day: "numeric", month: "long", year: "numeric", timeZone: "UTC" });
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

  function item(i) {
    var li = make("li");
    li.appendChild(link(i.url, "#" + i.number));
    li.appendChild(make("span", i.type === "issue" ? T("issue") : i.draft ? T("draft PR") : T("PR"), "kind"));
    li.appendChild(i.title ? make("span", i.title)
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

  function release(state) {
    var next = state.next_release;
    var last = state.latest_release || {};
    var figures = [figure(T("Latest release, {day}", { day: day(last.published_at) }), last.tag, last.url)];

    if (!next) {
      el("headline").textContent = T("No release is planned");
      el("h-open").textContent = T("Still open");
      el("lamps-note").textContent = "";
      fill("lamps", []);
      fill("open", []);
      fill("figures", figures);
      return null;
    }

    var stone = rows(state.milestones).filter(function (m) { return m.title === next.milestone; })[0];
    var open = rows(stone && stone.open);
    var closed = Number(next.closed_items) || 0;
    var lamps = [];
    var i;

    el("headline").textContent = next.open_items
      ? T("FreeUnit {version}: {n} still open", { version: next.milestone, n: next.open_items })
      : T("FreeUnit {version}: nothing left open", { version: next.milestone });

    for (i = 0; i < Math.min(closed, 400); i++) { lamps.push(make("i")); }
    open.forEach(function (o) {
      var a = link(o.url, o.number);
      a.title = o.title || "";
      lamps.push(a);
    });
    fill("lamps", lamps);
    el("lamps-note").textContent = 
      T("Each light is an issue or pull request of {version}. Closed: {closed}, open: {open}.",
        { version: next.milestone, closed: closed, open: next.open_items });

    if (next.due) {
      // Whole days between two UTC dates.
      var left = Math.round((Date.parse(next.due) - Math.floor(Date.now() / DAY_MS) * DAY_MS) / DAY_MS);
      figures.push(figure(T("Planned for {day}", { day: day(next.due) }), relative(left, "day")));
    }

    if (next.candidate) {
      var c = next.candidate;
      var k = c.checks || {};
      figures.push(figure(c.draft ? T("Release candidate, draft") : T("Release candidate, ready for review"),
        "#" + c.number, c.url));
      figures.push(figure(
        T("Checks of the candidate. Passed: {passed}, running: {pending}, skipped: {skipped}", k),
        T("Failed: {n}", { n: k.failed }), null, k.failed ? "bad" : ""));
    }

    fill("figures", figures);
    el("h-open").textContent = T("Still open in {version}", { version: next.milestone });
    fill("open", open.length ? open.map(item) : [make("li", T("Nothing"))]);
    return next.milestone;
  }

  function later(state, current) {
    var opened = {};
    el("later").querySelectorAll("details[open]").forEach(function (d) { opened[d.id] = true; });

    fill("later", rows(state.milestones).filter(function (m) {
      return m.title !== current;
    }).map(function (m) {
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

    el("h-bugs").textContent = T("{n} fixed bugs since 2017", { n: bugs.fixed });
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

  function fail() {
    if (!shown) {
      el("status").textContent = T("The data could not be loaded");
      el("status").className = "stale";
    }
  }

  function refresh() {
    return get(LIVE)
      .then(function () { live = true; }, function () { live = false; })
      .then(function () { if (shown) { status(); } });
  }

  function tick() {
    (document.hidden ? Promise.resolve() : refresh()).then(function () {
      setTimeout(tick, EVERY_MS);
    });
  }

  I18N.start().then(function () {
    I18N.on(function () {
      if (shown) { render(shown); status(); } else { fail(); }
    });
    var copy = get(COPY).then(status, function () {});
    var first = refresh();
    Promise.all([copy, first]).then(fail);
    setTimeout(tick, EVERY_MS);
  });
}());
