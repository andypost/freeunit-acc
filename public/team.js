"use strict";

// Contributors and their tasks: a snapshot of the desk of the town, kept in
// team.json.  It does not refresh by itself.  Text goes to the page with
// textContent only.  Without the file the page has no such section.
(function () {
  var T = I18N.t;
  var STATES = { next: "Next", taken: "In work", asked: "Question open", sent: "Report sent" };
  var team = null;

  function make(tag, text, cls) {
    var node = document.createElement(tag);
    if (text !== undefined) { node.textContent = String(text); }
    if (cls) { node.className = cls; }
    return node;
  }

  function contributor(c) {
    var li = make("li");
    var list = make("ul", undefined, "items");
    li.appendChild(make("b", c.name));
    li.appendChild(make("span", c.desk ? T("Reports sent: {n}", { n: c.sent }) : T("Not on the desk board"), "kind"));
    (c.tasks || []).forEach(function (task) {
      var row = make("li");
      var known = Object.prototype.hasOwnProperty.call(STATES, task.state);
      row.appendChild(make("span", known ? T(STATES[task.state]) : task.state, "kind"));
      row.appendChild(make("span", task.title));
      list.appendChild(row);
    });
    li.appendChild(list);
    return li;
  }

  function render() {
    var at = new Date(team.taken_at);
    var box = document.getElementById("contributors");
    document.getElementById("team-note").textContent = T("Snapshot of {time}. It does not refresh by itself.", {
      time: at.toLocaleString(I18N.code === "en" ? "en-GB" : I18N.code,
        { day: "numeric", month: "long", hour: "2-digit", minute: "2-digit", timeZoneName: "short" }) });
    box.textContent = "";
    team.contributors.forEach(function (c) { box.appendChild(contributor(c)); });
    document.getElementById("team").hidden = false;
  }

  I18N.start().then(function () {
    return fetch("team.json", { cache: "no-cache", credentials: "same-origin" });
  }).then(function (response) {
    return response.ok ? response.json() : null;
  }).then(function (file) {
    if (!file || file.version !== 1 || !Array.isArray(file.contributors)) { return; }
    team = file;
    I18N.on(render);
    render();
  }).catch(function () { /* the page works without it */ });
}());
