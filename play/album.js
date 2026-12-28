'use strict';
// Saves the words while they are written, and makes photos smaller before they go to the town.
// Without this file the words are saved with the button; only photos need it.
{
  const $ = id => document.getElementById(id), form = $('page'), input = $('photos');
  const SIDE = 1600, QUALITY = 0.82, PAUSE = 800;

  // ---------- words ----------
  const fields = form ? [...form.querySelectorAll('input[name=title], textarea, input[name^=caption-]')] : [];
  const kept = new Map(fields.map(f => [f, f.defaultValue]));
  const say = (id, text) => { if ($(id).textContent !== text) $(id).textContent = text; };
  const changed = () => fields.filter(f => f.value !== kept.get(f));
  let timer, failed = false, sending = Promise.resolve(true);

  const send = async leaving => {
    const now = changed();
    if (!now.length) return true;
    const sent = now.map(f => [f, f.value]), body = new URLSearchParams({ do: 'auto' });
    for (const [f, value] of sent) body.set(f.name, value);
    try {
      const r = await fetch('/page', { method: 'POST', body, keepalive: leaving === true });
      const page = new DOMParser().parseFromString(await r.text(), 'text/html');
      if (!r.ok) {
        say('saved', page.querySelector('main > [role=status]')?.textContent || 'Не сохранилось.');
        return false;
      }
      for (const [f, value] of sent) kept.set(f, value);
      $('receipt').replaceWith(document.importNode(page.getElementById('receipt'), true));
      say('sign', page.getElementById('sign').textContent);
      say('saved', changed().length ? 'Сохраняю.' : 'Всё сохранено.');
      return true;
    } catch (e) {
      say('saved', 'Город не отвечает, последние слова пока не сохранены. Не закрывайте страницу.');
      timer = setTimeout(save, 5000);
      return false;
    }
  };
  // One after the other, so that an older word never comes after a newer one.
  const save = leaving => { clearTimeout(timer); return sending = sending.then(() => send(leaving)).then(good => { failed = !good; return good; }); };

  if (form) {
    $('byhand').textContent = 'Меняйте слова прямо здесь, они сохраняются сами.';
    form.addEventListener('input', () => { say('saved', 'Сохраняю.'); clearTimeout(timer); timer = setTimeout(save, PAUSE); });
    document.addEventListener('visibilitychange', () => { if (document.hidden) save(true); });
    window.addEventListener('beforeunload', e => { if (failed && changed().length) e.preventDefault(); });
    // A button of this form or another one first waits for the words, and the page asks nothing when it leaves.
    document.addEventListener('submit', async e => {
      if (e.defaultPrevented || e.target.dataset.ready) return;
      e.preventDefault();
      const to = e.target, by = e.submitter;
      if (!await save()) return;
      to.dataset.ready = '1';
      setTimeout(() => to.requestSubmit(by));       // not within this event: the browser ignores it there
    });
    // Enter in a line only saves: the button for it is gone, and the next one removes a photo.
    for (const f of fields) if (f.tagName === 'INPUT') f.addEventListener('keydown', e => { if (e.key === 'Enter') { e.preventDefault(); save(); } });
  }

  // ---------- photos ----------
  // The picture is drawn anew, so nothing but the picture is left: no place, no time, no camera.
  const smaller = async file => {
    const picture = await createImageBitmap(file, { imageOrientation: 'from-image' });
    const part = Math.min(1, SIDE / Math.max(picture.width, picture.height)), canvas = document.createElement('canvas');
    canvas.width = Math.max(1, Math.round(picture.width * part));
    canvas.height = Math.max(1, Math.round(picture.height * part));
    const pen = canvas.getContext('2d');
    pen.fillStyle = '#fff';
    pen.fillRect(0, 0, canvas.width, canvas.height);
    pen.imageSmoothingQuality = 'high';
    pen.drawImage(picture, 0, 0, canvas.width, canvas.height);
    picture.close();
    return new Promise((ok, no) => canvas.toBlob(b => b ? ok(b) : no(new Error('no picture')), 'image/jpeg', QUALITY));
  };
  if (input) {
    $('chooser').hidden = false;
    input.addEventListener('change', async () => {
      const files = [...input.files], left = [];
      let added = 0, why = '';
      if (!files.length || (form && !await save())) return;
      input.disabled = true;
      for (const [n, file] of files.entries()) {
        say('uploading', `Ада добавляет фото ${n + 1} из ${files.length}.`);
        let small;
        try { small = await smaller(file); } catch (e) { left.push(file.name); continue; }
        try {
          const r = await fetch('/page/photo', { method: 'POST', body: small, headers: { 'Content-Type': 'image/jpeg' } });
          if (!r.ok) { why = await r.text(); break; }
          added++;
        } catch (e) { why = 'Город не отвечает.'; break; }
      }
      input.disabled = false;
      input.value = '';
      if (added && !left.length && !why) return location.assign('/page');
      const text = [added ? `Добавлено: ${added}.` : '', left.length ? `Браузер не смог открыть: ${left.join(', ')}. Сохраните эти снимки как JPEG и попробуйте ещё раз.` : '', why].filter(Boolean).join(' ');
      say('uploading', text);
      if (added) {
        const a = document.createElement('a');
        a.href = '/page';
        a.textContent = 'Посмотреть страничку';
        $('uploading').append(' ', a);
      }
    });
  }
}
