"use strict";

// The section about the threads of Claude and the limits of the agents, read
// only.  work.json comes from work.py and is private: titles can name bugs that
// nobody has published.  Without that file the page has no such section.
(function () {
  var T = I18N.t;
  var el = PAGE.el;
  var make = PAGE.make;
  var EVERY_MS = 300000;
  var OLD_MS = 6 * 3600000;
  var PROJECT = "https://claude.ai/code/project/";
  var GROUPS = [
    ["waiting", "Waiting for you: {n}"], ["working", "At work: {n}"], ["ready", "Result to look at: {n}"],
    ["failed", "Failed: {n}"], ["done", "Finished in the last day: {n}"]
  ];

  var work = null;

  function rows(value) { return Array.isArray(value) ? value : []; }

  function of(state) {
    return rows(work.threads).filter(function (t) { return t.state === state; });
  }

  function thread(t) {
    var li = make("li");
    var name = make("a", t.title);
    if (typeof t.url === "string" && t.url.indexOf(PROJECT) === 0) { name.href = t.url; }
    li.appendChild(name);
    li.appendChild(make("span", PAGE.ago(t.at), "kind"));
    if (t.needs) { li.appendChild(make("p", t.needs)); }
    return li;
  }

  function group(g, opened) {
    var found = of(g[0]);
    var box = make("details");
    var list = make("ul", null, "threads");
    box.id = "w-" + g[0];
    // What waits for the reader needs no second click.
    box.open = box.id in opened ? opened[box.id] : g[0] === "waiting";
    box.appendChild(make("summary", T(g[1], { n: found.length })));
    found.forEach(function (t) { list.appendChild(thread(t)); });
    box.appendChild(list);
    return box;
  }

  function limit(l) {
    var li = make("li");
    var known = typeof l.used === "number" && l.total > 0;
    var over = l.reset && Date.parse(l.reset) <= Date.now();
    var text = !known ? T("not known") : over ? T("the period is over, no new number yet")
      : T("{n} % left", { n: Math.max(0, Math.round(100 * (l.total - l.used) / l.total)) });
    var more = [];
    if (known && l.unit !== "%") {
      more.push(T("used {used} of {total} {unit}", { used: l.used, total: l.total, unit: l.unit }));
    }
    if (l.reset && !over) { more.push(T("new period: {time}", { time: PAGE.clock(l.reset) })); }
    if (known) { more.push(T("measured {ago}", { ago: PAGE.ago(l.seen) })); }
    li.appendChild(make("b", l.agent + ", " + l.what));
    li.appendChild(make("span", text, known && !over ? "" : "none"));
    if (more.length) { li.appendChild(make("p", more.join(", "))); }
    return li;
  }

  function put(id, nodes) {
    var parent = el(id);
    parent.textContent = "";
    nodes.forEach(function (node) { parent.appendChild(node); });
  }

  function render() {
    el("work").hidden = !work;
    el("not-shown").hidden = !!work;
    if (!work) { PAGE.signal("work", null); return; }
    var opened = {};
    el("work-threads").querySelectorAll("details").forEach(function (d) { opened[d.id] = d.open; });
    var waiting = of("waiting").length;
    var old = !(Date.now() - Date.parse(work.generated_at) < OLD_MS);
    var text = waiting ? T("Waiting for you: {n}", { n: waiting }) : T("Nothing waits for you");

    PAGE.signal("work", old ? "none" : waiting ? "wait" : "good", text,
      T("Threads of Claude, {ago}", { ago: PAGE.ago(work.generated_at) }), "work");
    el("work-short").textContent = text + ", " + T("At work: {n}", { n: of("working").length });
    el("work-note").textContent = T("Threads in all: {n}, finished: {done}. State of {time}. The list does not refresh by itself.",
      { n: work.total, done: work.done, time: PAGE.clock(work.generated_at) });
    put("work-threads", GROUPS.filter(function (g) { return of(g[0]).length; })
      .map(function (g) { return group(g, opened); }));
    put("limits", rows(work.limits).map(limit));
  }

  function refresh() {
    return fetch("work.json", { cache: "no-cache", credentials: "same-origin" }).then(function (response) {
      // A key without the right to this file gets 404.
      return response.ok ? response.json() : null;
    }).then(function (file) {
      work = file && file.version === 1 ? file : null;
      render();
    }).catch(function () { /* keep the last */ });
  }

  function tick() {
    (document.hidden ? Promise.resolve() : refresh()).then(function () { setTimeout(tick, EVERY_MS); });
  }

  I18N.start().then(function () {
    I18N.on(render);
    tick();
  });
}());
