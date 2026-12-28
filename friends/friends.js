// The page works without this file, except for the QR picture and a link that fills in the code.
'use strict';
(function () {
  const get = (id) => document.getElementById(id);

  const form = get('enter');
  const code = location.hash.slice(1);
  if (form && code) {
    form.elements.code.value = code;
    form.querySelector('label').hidden = true;
    get('door').textContent = get('door').dataset.have;
  }
  if (code) history.replaceState(null, '', location.pathname);   // the secret leaves the address

  const box = get('qr');
  if (box) {
    const qr = qrcode(0, 'M');
    qr.addData(box.dataset.text);
    qr.make();
    const n = qr.getModuleCount(), ns = 'http://www.w3.org/2000/svg';
    const svg = document.createElementNS(ns, 'svg');
    svg.setAttribute('viewBox', `-4 -4 ${n + 8} ${n + 8}`);
    svg.setAttribute('role', 'img');
    svg.setAttribute('aria-label', 'QR');
    const path = document.createElementNS(ns, 'path');
    let d = '';
    for (let y = 0; y < n; y++) for (let x = 0; x < n; x++) if (qr.isDark(y, x)) d += `M${x} ${y}h1v1h-1z`;
    path.setAttribute('d', d);
    svg.append(path);
    box.append(svg);
  }

  const copy = get('copy');
  if (copy) copy.addEventListener('click', async () => {
    get('link').select();
    try { await navigator.clipboard.writeText(get('link').value); copy.textContent += ' ✓'; } catch { /* the text is selected */ }
  });

  const poll = get('poll');
  if (poll) {
    const until = Date.now() + 5 * 60 * 1000;
    const ask = async () => {
      try {
        const answer = await fetch(poll.dataset.url, { cache: 'no-store' });
        const { state } = await answer.json();
        if (state !== poll.dataset.was) { location.href = poll.querySelector('a').href; return; }
      } catch { /* try again */ }
      if (Date.now() < until) setTimeout(ask, 2000);
    };
    setTimeout(ask, 2000);
  }
})();
