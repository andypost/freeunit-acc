"use strict";

// Puts the key in a cookie of this folder.  The routes compare the cookie, so
// the key is never part of an address and there is no program on the server.
(function () {
  var NAME = "control_key";
  var ATTRS = "; Path=/control/; Secure; SameSite=Strict; Max-Age=";
  var T = I18N.t;
  var note = document.getElementById("note");
  var message = "";

  function say(text) {
    message = text;
    note.textContent = text && T(text);
  }

  I18N.on(function () { say(message); });
  I18N.start();

  // This page is shown only when the cookie is missing or wrong.
  if (document.cookie.split("; ").some(function (c) { return c.indexOf(NAME + "=") === 0; })) {
    document.cookie = NAME + "=" + ATTRS + "0";
    say("This key does not fit");
  }

  document.getElementById("form").addEventListener("submit", function (event) {
    event.preventDefault();
    var key = document.getElementById("key").value.trim();
    if (!/^[0-9a-f]{64}$/.test(key)) {
      say("A key has 64 characters, 0-9 and a-f");
      return;
    }
    document.cookie = NAME + "=" + key + ATTRS + 90 * 86400;
    location.reload();
  });
}());
