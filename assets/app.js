"use strict";

// Renders /state.json with textContent only.  The text of the state file is
// never parsed as HTML.
(function () {
  var FAST_MS = 5000;
  var SLOW_MS = 30000;
  var STALE_MS = 60000;
  var SOON_MS = 14 * 86400000;
  var MAX_ROWS = 200;

  function el(id) { return document.getElementById(id); }

  function put(node, value) {
    node.textContent = value === undefined || value === null ? "" : String(value);
  }

  function clear(node) {
    while (node.firstChild) { node.removeChild(node.firstChild); }
  }

  function pair(list, name, value) {
    var dt = document.createElement("dt");
    var dd = document.createElement("dd");
    put(dt, name);
    put(dd, value);
    list.appendChild(dt);
    list.appendChild(dd);
    return dd;
  }

  function cell(row, value, cls) {
    var td = document.createElement("td");
    put(td, value);
    if (cls) { td.className = cls; }
    row.appendChild(td);
  }

  function word(value) {
    return typeof value === "string" ? value.replace(/[^a-z-]/g, "") : "";
  }

  // Shows a section only when the state has its data.
  function section(id, data) {
    el("h-" + id).parentNode.hidden = data === undefined || data === null;
  }

  function rows(id, data, fill) {
    var body = el(id);
    var list = Array.isArray(data) ? data.slice(0, MAX_ROWS) : [];
    clear(body);
    section(id, data);
    list.forEach(function (item) {
      var row = document.createElement("tr");
      fill(row, item || {});
      body.appendChild(row);
    });
  }

  function price(item) {
    if (item.per === "use") { return "by use"; }
    if (item.price === undefined) { return "not known"; }
    if (Number(item.price) === 0) { return "free"; }
    return item.price + " " + item.currency + " / " + item.per;
  }

  // A date that is near or past gets a colour.
  function dateClass(day) {
    var left = Date.parse(day) - Date.now();
    if (isNaN(left)) { return ""; }
    return left < 0 ? "down" : left < SOON_MS ? "stale" : "";
  }

  function item(row, x) {
    cell(row, x.id);
    cell(row, x.provider);
    cell(row, x.purpose);
    cell(row, x.status);
    cell(row, price(x), price(x) === "not known" ? "stale" : "");
    cell(row, x.payer);
    cell(row, x.renews, dateClass(x.renews));
    cell(row, x.secret_at);
    cell(row, x.notes);
  }

  // The private part of the state: machines, services, access, spending.
  function renderRegistry(reg) {
    rows("machines", reg.machines, item);
    rows("services", reg.services, item);
    rows("access", reg.access, function (row, a) {
      cell(row, a.who);
      cell(row, a.target);
      cell(row, a.rights);
      cell(row, a.via);
      cell(row, a.until, dateClass(a.until));
      cell(row, a.notes);
    });
    rows("spend", reg.spend, function (row, s) {
      cell(row, s.id);
      cell(row, s.month + " " + s.currency);
      cell(row, s.total + " " + s.currency);
      cell(row, s.cap ? s.cap + " " + s.currency + (s.cap_per === "month" ? " / month" : " in all") : "none");
      cell(row, s.state, word(s.state));
    });

    var fixed = reg.fixed || {};
    var parts = (Array.isArray(fixed.month) ? fixed.month : []).map(function (m) {
      return m.amount + " " + m.currency;
    });
    put(el("fixed"), "Fixed costs per month: " + (parts.join(" + ") || "0")
        + (fixed.unknown ? "; price not known for " + fixed.unknown : ""));

    var url = typeof reg.records_url === "string" && /^https:\/\//.test(reg.records_url);
    el("records").hidden = !url;
    if (url) { el("records-link").href = reg.records_url; }
  }

  function render(state) {
    var pipeline = el("pipeline");
    var queue = el("queue");
    var agents = el("agents");
    var stops = el("stops");
    var info = state.pipeline || {};
    var q = state.queue || {};
    var i;

    clear(pipeline); clear(queue); clear(agents); clear(stops);

    section("pipeline", state.pipeline);
    section("queue", state.queue);
    section("agents", state.agents);
    section("stops", state.stops);
    renderRegistry(state.registry || {});

    pair(pipeline, "State", info.state).className = word(info.state);
    pair(pipeline, "Reason", info.reason);
    pair(queue, "Depth", q.depth);
    pair(queue, "Oldest (s)", q.oldest_age_s);

    var list = Array.isArray(state.agents) ? state.agents.slice(0, MAX_ROWS) : [];
    for (i = 0; i < list.length; i++) {
      var row = document.createElement("tr");
      var a = list[i] || {};
      cell(row, a.id);
      cell(row, a.role);
      cell(row, a.circuit);
      cell(row, a.status, word(a.status));
      cell(row, a.last_seen);
      agents.appendChild(row);
    }

    var halts = Array.isArray(state.stops) ? state.stops.slice(0, MAX_ROWS) : [];
    for (i = 0; i < halts.length; i++) {
      var li = document.createElement("li");
      var s = halts[i] || {};
      put(li, (s.at || "") + " " + (s.reason || ""));
      stops.appendChild(li);
    }

    var status = el("status");
    var age = Date.now() - Date.parse(state.updated);
    if (isNaN(age)) {
      put(status, "Updated: unknown");
      status.className = "stale";
    } else if (age > (state.stale_after_s > 0 ? state.stale_after_s * 1000 : STALE_MS)) {
      put(status, "Stale: updated " + Math.round(age / 1000) + " s ago");
      status.className = "stale";
    } else {
      put(status, "Updated " + Math.round(age / 1000) + " s ago");
      status.className = "";
    }
  }

  function fail(message) {
    var status = el("status");
    put(status, "No state: " + message);
    status.className = "stale";
  }

  function tick() {
    fetch("/state.json", { cache: "no-cache" })
      .then(function (response) {
        if (!response.ok) { throw new Error("HTTP " + response.status); }
        return response.json();
      })
      .then(render)
      .catch(function (error) { fail(error.message); })
      .then(function () {
        setTimeout(tick, document.hidden ? SLOW_MS : FAST_MS);
      });
  }

  tick();
}());
