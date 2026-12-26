"use strict";

// The section about logs, read only.  logs.json has the visits as sums,
// messages.json the groups of messages (log-groups.py), and log/HH.txt the lines
// of one hour.  Strangers write into logs (paths, names of programs), so every
// text goes to the page with textContent only.
(function () {
  var T = I18N.t;
  var el = PAGE.el;
  var make = PAGE.make;
  var clock = PAGE.clock;
  var EVERY_MS = 300000;
  var OLD_MS = 3600000;
  var MAX_ROWS = 50;
  var SVG = "http://www.w3.org/2000/svg";
  var KINDS = { ai: "AI robots", search: "search robots", own: "our bots", browser: "browsers", other: "other programs" };

  var visits = null;   // logs.json
  var log = null;      // messages.json
  var mode = "news";
  var hour = null;     // the hour on the page, 0 to 23 in UTC
  var turn = 0;

  function rows(value) { return Array.isArray(value) ? value.slice(0, MAX_ROWS) : []; }

  function draw(tag, values) {
    var node = document.createElementNS(SVG, tag);
    Object.keys(values).forEach(function (k) { node.setAttribute(k, values[k]); });
    return node;
  }

  function bars(title, items) {
    var box = make("div");
    var list = make("ul", null, "bars");
    var top = items.reduce(function (most, i) { return Math.max(most, i.count); }, 1);
    box.appendChild(make("h3", title));
    items.forEach(function (i) {
      var li = make("li");
      var svg = draw("svg", { "aria-hidden": "true" });
      svg.appendChild(draw("rect", { width: 100 * i.count / top + "%", height: 14, rx: 3 }));
      li.appendChild(make("span", i.text));
      li.appendChild(svg);
      li.appendChild(make("span", i.count, "n"));
      list.appendChild(li);
    });
    box.appendChild(list);
    return box;
  }

  function agent(a) {
    var kind = Object.prototype.hasOwnProperty.call(KINDS, a.kind) ? T(KINDS[a.kind]) : a.kind;
    return { text: a.name === kind ? kind : a.name + ", " + kind, count: Number(a.requests) || 0 };
  }

  function came() {
    var parent = el("visits");
    parent.textContent = "";
    if (!visits) { return; }
    var two = make("div", null, "two");
    parent.appendChild(make("p", T("Answers that were served: {n}, from {from} to {to}.",
      { n: visits.requests, from: clock(visits.from), to: clock(visits.to) })));
    two.appendChild(bars(T("Who came"), rows(visits.agents).map(agent)));
    two.appendChild(bars(T("What they opened"), rows(visits.pages).map(function (p) {
      return { text: p.path, count: Number(p.requests) || 0 };
    })));
    parent.appendChild(two);
  }

  // 24 small bars, the last one is the current hour.
  function hours(counts) {
    var svg = draw("svg", { viewBox: "0 0 120 20", "aria-hidden": "true" });
    var list = Array.isArray(counts) ? counts.slice(0, 24) : [];
    var top = Math.max.apply(null, list.concat(1));
    list.forEach(function (n, i) {
      if (n) {
        var high = Math.max(2, 20 * n / top);
        svg.appendChild(draw("rect", { x: i * 5, y: 20 - high, width: 4, height: high }));
      }
    });
    return svg;
  }

  function group(g) {
    var box = make("details", null, "message");
    var head = make("summary");
    head.appendChild(make("b", g.count));
    head.appendChild(make("span", g.level, /^(alert|error)$/.test(g.level) ? "level bad" : "level"));
    head.appendChild(make("code", g.text));
    if (g.news) {
      head.appendChild(make("span", g.news === "new" ? T("new") : T("was {n}", { n: g.before }), "grew"));
    }
    head.appendChild(hours(g.by_hour));
    box.appendChild(head);
    box.appendChild(make("p", T("First: {first}, last: {last}. The last examples:",
      { first: clock(g.first), last: clock(g.last) })));
    box.appendChild(make("pre", rows(g.samples).join("\n")));
    return box;
  }

  function choice(pressed, name, act) {
    var button = make("button", name);
    button.type = "button";
    button.setAttribute("aria-pressed", String(pressed));
    button.addEventListener("click", function () {
      var id = this.parentNode.id;
      act();
      render();
      el(id).querySelector("[aria-pressed=true]").focus();
    });
    return button;
  }

  function put(id, nodes) {
    var parent = el(id);
    parent.textContent = "";
    nodes.forEach(function (node) { parent.appendChild(node); });
  }

  function lines() {
    var mine = ++turn;
    el("log-lines").textContent = "";
    if (hour === null) { return; }
    var name = "log/" + ("0" + hour).slice(-2) + ".txt";
    fetch(name, { cache: "no-cache", credentials: "same-origin" }).then(function (response) {
      if (!response.ok) { throw new Error("HTTP " + response.status); }
      return response.text();
    }).catch(function () { return T("This hour could not be loaded"); }).then(function (text) {
      if (mine === turn) { el("log-lines").textContent = text; }
    });
  }

  function messages() {
    var found = log ? rows(log.rows).filter(function (g) { return mode !== "news" || g.news; }) : [];
    var end = log ? new Date(log.to) : new Date(NaN);
    var first = isNaN(end) ? [] : Array.from({ length: 24 }, function (_, i) {
      return (end.getUTCHours() + 1 + i) % 24;
    });

    el("log-note").textContent = !log ? T("The server gives no groups of its log yet.")
      : T("Messages: {n} in {groups} groups, from {from} to {to}.",
        { n: log.messages, groups: log.groups, from: clock(log.from), to: clock(log.to) });
    put("log-modes", !log ? [] : [["news", T("New and grown")], ["all", T("All groups")], ["hour", T("One hour of the log")]]
      .map(function (m) { return choice(mode === m[0], m[1], function () { mode = m[0]; }); }));
    put("log-hours", !log || mode !== "hour" ? [] : first.map(function (h) {
      return choice(h === hour, ("0" + h).slice(-2), function () { hour = h; });
    }));
    el("log-lines").hidden = !log || mode !== "hour";

    if (!log || mode === "hour") {
      put("log-groups", log ? [make("p", T("Hours are in UTC. Addresses and keys are cut out."))] : []);
      if (log) { lines(); }
    } else if (found.length) {
      put("log-groups", found.map(group));
    } else {
      put("log-groups", [make("p", mode === "news" && !log.compared
        ? T("The log is shorter than two days, so there is nothing to compare with.")
        : T("Nothing new and nothing that grew."))]);
    }
  }

  // The first screen and the line of the closed part.
  function short() {
    var old = log && !(Date.now() - Date.parse(log.generated_at) < OLD_MS);
    var news = log ? rows(log.rows).filter(function (g) { return g.news; }) : [];
    var bad = news.some(function (g) { return /^(alert|error)$/.test(g.level); });
    var text = !log ? T("No data") : old ? T("Old data") : news.length ? T("New and grown: {n}", { n: news.length })
      : log.compared ? T("Quiet") : T("Nothing to compare with");
    PAGE.signal("log", !log || old || !log.compared ? "none" : bad ? "bad" : news.length ? "wait" : "good",
      text, T("Log of the server, 24 hours"), "logs");
    el("logs-short").textContent = text;
  }

  function render() {
    came();
    short();
    messages();
  }

  function get(name) {
    return fetch(name, { cache: "no-cache", credentials: "same-origin" })
      .then(function (response) { return response.ok ? response.json() : null; })
      .then(function (file) { return file && file.version === 1 ? file : null; });
  }

  function refresh() {
    return Promise.all([
      get("logs.json").then(function (file) { visits = file; }, function () { /* keep the last */ }),
      get("messages.json").then(function (file) {
        // Do not close the groups that the reader has opened.
        if (file && log && file.generated_at === log.generated_at) { return; }
        log = file;
      }, function () { /* keep the last */ })
    ]);
  }

  function tick() {
    var before = log;
    var seen = visits;
    (document.hidden ? Promise.resolve() : refresh()).then(function () {
      if (log !== before) { render(); } else if (visits !== seen) { came(); }
      short();
      setTimeout(tick, EVERY_MS);
    });
  }

  el("logs").hidden = false;
  I18N.start().then(function () {
    I18N.on(render);
    render();
    tick();
  });
}());
