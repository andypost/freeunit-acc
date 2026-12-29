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
  // Reads new events aloud, the oldest first.  A line that came again keeps its data-first, so it is read once.
  const first = li => Number(li.dataset.first || 0);
  let known = Math.max(0, ...[...document.querySelectorAll('#feed li')].map(first));
  const hear = feed => {
    if (!$('heard')) return;              // a page of the version before
    const found = [...feed.children].filter(li => first(li) > known).sort((a, b) => first(a) - first(b));
    for (const li of found) {
      known = first(li);
      if (!aloud.checked) continue;
      const p = document.createElement('p'), text = li.cloneNode(true);
      text.querySelectorAll('time, small, a, form').forEach(x => x.remove());
      p.textContent = text.textContent;
      $('heard').append(p);
    }
    while ($('heard').children.length > 30) $('heard').firstElementChild.remove();
  };
  const say = (text, id = 'line') => { if ($(id).textContent !== text) $(id).textContent = text; };
  const look = async () => {
    if (!fresh.checked || document.hidden) return;
    try {
      const r = await fetch(location.pathname + location.search);
      if (!r.ok) throw new Error(r.status);
      const page = new DOMParser().parseFromString(await r.text(), 'text/html');
      for (const id of ['news', 'feed', 'older', 'bots', 'ops', 'sites', 'tasks']) if ($(id)) sync($(id), page.getElementById(id));
      hear(page.getElementById('feed'));
      say(page.getElementById('line').textContent);
      say(page.getElementById('weather').textContent, 'weather');
    } catch (e) {
      say('Город не отвечает. Проверьте, что play.py ещё работает.');
    }
  };
  if (fresh) {
    keep(fresh, 'fu-fresh');
    keep(aloud, 'fu-aloud');
    $('tools').hidden = false;
    (async function again() { await look(); setTimeout(again, 2000); })();
  }
  // A duel: when both answers are here, show them.
  if ($('wait')) {
    (async function again() {
      try {
        const r = await fetch(location.pathname);
        if (r.ok && !(await r.text()).includes('id="wait"')) return location.reload();
      } catch (e) { /* the next look tells */ }
      setTimeout(again, 2000);
    })();
  }
}
