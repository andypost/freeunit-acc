'use strict';
// Brings new lines into the page without a reload.  Everything works without this file too.
// A line that did not change is not touched, so a screen reader and the focus stay where they are.
{
  const $ = id => document.getElementById(id), fresh = $('fresh'), aloud = $('aloud');
  const keep = (box, key) => {
    try { box.checked = JSON.parse(localStorage.getItem(key)) ?? box.checked; } catch (e) { /* no storage */ }
    box.addEventListener('change', () => { try { localStorage.setItem(key, box.checked); } catch (e) { /* no storage */ } });
  };
  const sync = (old, now) => {
    const wanted = new Set([...now.children].map(li => li.outerHTML));
    for (const li of [...old.children]) if (!wanted.has(li.outerHTML)) li.remove();
    let at = old.firstElementChild;
    for (const li of [...now.children]) {
      if (at && at.outerHTML === li.outerHTML) at = at.nextElementSibling;
      else old.insertBefore(document.importNode(li, true), at);
    }
    while (at) { const next = at.nextElementSibling; at.remove(); at = next; }
  };
  const say = (text, id = 'line') => { if ($(id).textContent !== text) $(id).textContent = text; };
  const look = async () => {
    if (!fresh.checked || document.hidden) return;
    try {
      const r = await fetch(location.pathname + location.search);
      if (!r.ok) throw new Error(r.status);
      const page = new DOMParser().parseFromString(await r.text(), 'text/html');
      for (const id of ['feed', 'older', 'bots', 'ops', 'tasks']) if ($(id)) sync($(id), page.getElementById(id));
      say(page.getElementById('line').textContent);
      say(page.getElementById('weather').textContent, 'weather');
    } catch (e) {
      say('Город не отвечает. Проверьте, что play.py ещё работает.');
    }
  };
  if (fresh) {
    keep(fresh, 'fu-fresh');
    keep(aloud, 'fu-aloud');
    const live = () => { $('feed').setAttribute('aria-live', aloud.checked ? 'polite' : 'off'); };
    aloud.addEventListener('change', live);
    live();
    $('tools').hidden = false;
    (async function again() { await look(); setTimeout(again, 2000); })();
  }
}
