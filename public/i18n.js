'use strict';
/* Languages of the game pages. The English string is the key, lang/<code>.json holds {English: translation},
   lang/index.json holds {code: name of the language in that language}. A missing text falls back to English.
   Put this script and I18N.start() right after the markup, before the heavy scripts. A page needs <select id="lang" hidden>. */
const I18N = (() => {
  const root = document.documentElement, fixed = [], follow = [];
  let words = {}, code = 'en', turn = 0, title = '';
  const fill = (s, v) => v ? s.replace(/\{(\w+)\}/g, (m, k) => k in v ? v[k] : m) : s;
  const t = (s, v) => fill(Object.hasOwn(words, s) ? words[s] : s, v);
  const load = async name => { const r = await fetch('lang/' + name + '.json'); if (!r.ok) throw new Error(name + ': ' + r.status); return r.json(); };
  async function use(c) {
    const my = ++turn;
    let w = {};
    if (c !== 'en') try { w = await load(c); } catch (e) { console.warn(e); c = 'en'; }
    if (my !== turn) return;                       /* a later choice won */
    words = w; code = c; root.lang = c; document.title = t(title);
    const list = document.getElementById('lang'); if (list) list.value = c;
    fixed.forEach(f => f()); follow.forEach(f => f());
  }
  /* The texts that stand in the HTML. An element with data-raw keeps its own. */
  function collect() {
    title = document.title;
    const skip = 'script,style,[data-raw],#lang';
    for (const e of document.body.querySelectorAll('[aria-label],[placeholder]')) if (!e.closest('[data-raw]'))
      for (const a of ['aria-label', 'placeholder']) if (e.hasAttribute(a)) { const s = e.getAttribute(a); fixed.push(() => e.setAttribute(a, t(s))); }
    const walk = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    for (let n; (n = walk.nextNode());) {          /* a node that a script has replaced is changed in vain, which is harmless */
      if (!/\p{L}/u.test(n.data) || n.parentElement.closest(skip)) continue;
      const node = n, [, before, s, after] = n.data.match(/^(\s*)([^]*?)(\s*)$/);
      fixed.push(() => { node.data = before + t(s) + after; });
    }
  }
  async function start(name) {
    collect(); if (name) title = name;
    const show = () => { root.style.visibility = ''; }, late = setTimeout(show, 2000);
    root.style.visibility = 'hidden';              /* no flash of the wrong language */
    let langs = {en: 'English'}, wanted = null;
    try { langs = await load('index'); } catch (e) { console.warn(e); }
    const list = document.getElementById('lang');
    if (list) {
      for (const c in langs) { const o = document.createElement('option'); o.value = c; o.lang = c; o.textContent = langs[c]; list.append(o); }
      list.hidden = Object.keys(langs).length < 2;
      list.addEventListener('change', async () => { const c = list.value; await use(c); try { localStorage.setItem('fu-lang', c); } catch (e) { /* no storage */ } });
    }
    try { wanted = localStorage.getItem('fu-lang'); } catch (e) { /* no storage */ }
    if (!Object.hasOwn(langs, wanted)) wanted = (navigator.languages || [navigator.language]).map(l => l.slice(0, 2).toLowerCase()).find(l => Object.hasOwn(langs, l)) || 'en';
    await use(wanted);
    clearTimeout(late); show();
  }
  let ready = null;
  return {
    t,
    start: name => ready ||= start(name),                /* resolves when the texts are there */
    on: f => follow.push(f),                       /* called after each change of the language */
    get code() { return code; }
  };
})();
