"""The first evening: the house, and the page of the owner that is edited where it is read; the rules are in album.py."""

import html
import json
import time

import album
import receipt
from screen import ROOM, button, fit, page

e = html.escape
NAMES = {album.ADA: "Ада"}
SAID = {"back": "Вернули как было.", "forward": "Отменённое снова на месте.", "drop": "Фотография убрана. Её ещё можно вернуть.",
        "forget": "Прежние версии удалены с этого компьютера.", "save": "Сохранено.", "new": "Чистая страничка готова. Прежнюю ещё можно вернуть."}
SCRIPT = '<script src="/album.js" defer></script>'


def house(title):
    """The light is on from the first minute.  The words are beside the picture, so it is silent for a screen reader."""
    return (f'<div style="border-bottom:4px solid"><svg aria-hidden="true" width="150" height="112" viewBox="0 0 150 112" style="display:block" stroke="currentColor" stroke-width="3" stroke-linejoin="round">'
            '<path d="M102 32V10h13v32" fill="#33477a"/><path d="M28 52v60h94V52L75 14z" fill="#33477a"/><path d="M14 58 75 10l61 48" fill="none"/>'
            '<rect x="42" y="62" width="28" height="24" fill="#ffc857"/><path d="M86 112V66h22v46" fill="#ffc857"/></svg></div>'
            f'<p style="margin:.4rem 0 1rem"><strong id="sign" style="font-size:1.25rem">{e(title)}</strong></p>')


def chooser(label):
    """Photos go through the browser, which makes them smaller, so this one needs the script."""
    return (f'<div id="chooser" hidden><label for="photos"><strong>{label}</strong></label><input id="photos" type="file" accept="image/*" multiple>'
            '</div><p id="uploading" role="status"></p><noscript><p>Чтобы добавить фотографии, включите в браузере JavaScript.</p></noscript>')


def whole(on):
    return button("/page", "Показать весь город", do="all") if on else ""


def start(notice="", simple=True):
    """Nothing is here yet: three ways to begin, and no question about a name."""
    return page("Мой город FreeUnit" if simple else "Ваша страничка", f"""{house("Ваш дом")}
<p>Свет в доме уже горит. Город живёт только на этом компьютере, снаружи его никто не видит.</p>
<h2>С чего начнём?</h2>
<p>Ада, ваш первый юнит, соберёт страничку. Интернет, ключи и регистрация ей не нужны.</p>
{chooser("Выбрать фотографии для альбома")}
{button("/page", "Рассказать о себе", do="about")}
{button("/page", "Попробовать на примере", do="example")}
<h2>Остальной город</h2><p>Задания, юниты с моделями, почта и всё остальное уже здесь, просто не мешает.</p>
{whole(simple) or '<p><a href="/">В город</a></p>'}{SCRIPT}""", notice)


def home(found, notice=""):
    """The town of who has a page and no other units yet."""
    later = "<p>Вы хотели добавить ещё фотографии. Это можно сделать, когда захочется.</p>" if found["later"] else ""
    return page("Мой город FreeUnit", f"""{house(found["title"] or "Ваш дом")}
<p>На страничке {album.photos_word(len(found["photos"]))}. Всё сохранено на этом компьютере.</p>{later}
<p><a href="/page">Открыть страничку</a></p>
<p><a href="/streets">Посмотреть, как это работает</a>: путь гостя до сайта, пять коротких шагов.</p>
<h2>Остальной город</h2><p>Задания, юниты с моделями, почта и всё остальное уже здесь, просто не мешает.</p>
{whole(True)}""", notice)


def photo(number, p):
    name = f"caption-{p['id']}"
    return (f'<li><img src="/page/photo/{p["id"]}" width="{p["width"]}" height="{p["height"]}" alt="Фото {number}" loading="lazy" style="display:block;max-width:100%;max-height:75vh;width:auto;height:auto">'
            f'<label for="{name}">Подпись к фото {number}</label><input id="{name}" name="{name}" maxlength="{album.CAPTION}" autocomplete="off" value="{e(p["caption"])}">'
            f'<button name="do" value="drop {p["id"]}">Убрать фото {number}</button></li>')


def under(found):
    """The receipt and the way back.  The buttons belong to the form of the page, so words that were not saved yet go along."""
    r = found["receipt"]
    at = time.strftime("%d.%m.%Y %H:%M", time.localtime(r["at"]))
    rows = "".join(f"<li>{e(title)}: {e(text)}</li>" for title, text in receipt.lines(r, NAMES))
    back = (f'<button form="page" name="do" value="back">Вернуть как было</button> Отменится: {found["back"]}.' if found["back"]
            else "Возвращать пока нечего: это первая версия.")
    forward = '<br><button form="page" name="do" value="forward">Вернуть отменённое</button>' if found["forward"] else ""
    return f'<section id="receipt"><h2>Квитанция</h2><ul>{rows}<li>Когда: {at}</li></ul><p>{back}{forward}</p></section>'


def edit(found, start_at=0, notice="", form=None, simple=True):
    """form: the words that were refused, so that nothing has to be written twice."""
    form, photos = form or {}, found["photos"]
    start_at = start_at if start_at < len(photos) else 0
    title, text = form.get("title", found["title"])[:album.TITLE * 2], form.get("text", found["text"])[:album.TEXT + 200]

    def body(shown, left):
        after = start_at + len(shown)
        pages = "".join(f'<p><a href="/page?from={n}#list">{words}</a></p>' for n, words, on in
                        ((after, f"Следующие фотографии, осталось {left}", left), (0, "К первым фотографиям", start_at)) if on)
        example = f'<p>Это пример. {button("/page", "Начать со своей чистой странички", do="new")}</p>' if found["example"] else ""
        more = f"""<h2>Ещё фотографии</h2><p>Ада спрашивает: есть ли ещё фотографии? Место съёмки и другие скрытые данные из них убираются.</p>
{chooser("Добавить фотографии")}{button("/page", "Добавлю потом", do="later") if photos and not found["example"] else ""}"""
        return f"""{house(found["title"] or "Ваш дом")}{example}
<form id="page" method="post" action="/page"><input type="hidden" name="from" value="{start_at}">
<p id="byhand">Меняйте слова прямо здесь. <button name="do" value="save">Сохранить</button></p><p id="saved" role="status"></p>
<label for="title">Название, оно же на вашем доме</label>
<input id="title" name="title" maxlength="{album.TITLE}" autocomplete="off" style="font-size:1.6rem;font-weight:bold" value="{e(title)}">
<label for="text">Рассказ</label><textarea id="text" name="text" rows="5" maxlength="{album.TEXT}">
{e(text)}</textarea>
<h2 id="list">Фотографии: {len(photos)}</h2><ol start="{start_at + 1}">{"".join(shown) or "<li>Фотографий пока нет.</li>"}</ol>{pages}</form>
{more}
{under(found)}
<h2>Забрать с собой</h2><p><a href="/page.html" download>Сохранить отдельным файлом</a>. Он откроется на любом компьютере без города и без интернета.</p>
{f'<p>Прежние версии и убранные фотографии хранятся на этом компьютере, чтобы их можно было вернуть.</p>{button("/page", "Удалить прежние версии навсегда", do="forget")}' if found["older"] else ""}
<p><a href="/">{"К дому" if simple else "В город"}</a></p>
<p>Для curl: <a href="/page.json">/page.json</a>.</p>{SCRIPT}"""

    frame = len(page("Ваша страничка", body([], len(photos)), notice).encode()) + 200
    lines = [photo(n, p) for n, p in enumerate(photos, 1)][start_at:]
    return page("Ваша страничка", body(*fit(lines, ROOM - frame)), notice)


def as_json(found, start_at=0):
    """The page for programs.  "next" is the address of the photos after these."""
    if found is None:
        return json.dumps({"format": "fu-page/1", "title": None, "photos": []}) + "\n"
    photos = [{"address": f"/page/photo/{p['id']}", "caption": p["caption"]} for p in found["photos"]][start_at:]
    # Of a run of new photos the receipt could name forty.
    r = found["receipt"]
    r = {**r, "changed": r["changed"][:10], "changed_left_out": max(0, len(r["changed"]) - 10)}
    head = {"format": "fu-page/1", "title": found["title"], "text": found["text"], "count": len(found["photos"]), "version": found["version"], "receipt": r}
    shown, left = fit((json.dumps(p, ensure_ascii=False) + ", " for p in photos), ROOM - 200 - len(json.dumps(head, ensure_ascii=False).encode()))
    return json.dumps({**head, "photos": photos[:len(shown)], "next": f"/page.json?from={start_at + len(shown)}" if left else None}, ensure_ascii=False) + "\n"
