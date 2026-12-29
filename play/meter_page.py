"""The pages of the measurements: what each part of the town takes, and what grows.  The rules are in ../desk/series.py."""

import html
import json
import os
import platform
import time

from screen import fit, page
from series import UNIT

e = html.escape
ROOM = 15_000                                       # bytes, as everywhere: some networks cut at 16 KB
WHAT = {"memory": "Память", "disk": "Место на диске", "cache": "Кеш сборки", "time": "Время ответа", "free": "Свободно на диске"}
THINGS = {"FreeUnit": "FreeUnit", "town": "город целиком", "town-desk": "экран и стол", "town-friends": "друзья", "town-shares": "показ сайтов",
          "town-weather": "погода", "units": "юниты, запущенные здесь", "docker": "Docker", "computer": "этот компьютер"}


def thing(name, what=""):
    if name == "town" and what == "memory":
        return "экран и стол"
    return THINGS.get(name) or ("сайт " + name[5:] if name.startswith("site-") else name)


def size(value, what):
    if what == "time":
        return f"{value / 1e6:.1f} с".replace(".", ",") if value >= 1e6 else f"{value / 1e3:.0f} мс"
    for unit, step in (("ГБ", 1 << 20), ("МБ", 1 << 10)):
        if value >= step:
            number = value / step
            return (f"{number:.1f}" if number < 10 else f"{number:.0f}").replace(".", ",") + " " + unit
    return f"{value} КБ"


def grew(r):
    return f"{WHAT[r['what']]}, {thing(r['thing'], r['what'])}: было {size(r['before'], r['what'])}, стало {size(r['now'], r['what'])}."


def machine():
    try:
        ram = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") // 1024
    except (ValueError, OSError, AttributeError):
        ram = 0
    return {"cores": os.cpu_count(), "memory": ram, "system": f"{platform.system()} {platform.release()}"}


def table(head, rows, room):
    shown, left = fit(rows, room)
    return (f"<table><thead><tr>{''.join(f'<th scope=col>{h}</th>' for h in head)}</tr></thead><tbody>{''.join(shown)}</tbody></table>"
            + (f"<p>И ещё {left}.</p>" if left else ""))


def cells(name, *more):
    return f"<tr><th scope=row>{name}</th>{''.join(f'<td>{x}</td>' for x in more)}</tr>"


def overview(found):
    grows = [r for r in found if r["before"] is not None]
    body = ("<p><strong>Растёт:</strong></p><ul>" + "".join(f'<li><a href="/meter?id={r["id"]}">{e(grew(r))}</a></li>' for r in grows[:10]) + "</ul>"
            if grows else "<p>Ничего необычно не растёт. Чтобы это заметить, городу нужно проработать хотя бы полтора дня.</p>" if found
            else "<p>Замеров ещё нет, первый появится через минуту.</p>")
    for i, (what, name) in enumerate(WHAT.items()):
        rows = [cells(f'<a href="/meter?id={r["id"]}">{e(thing(r["thing"], what))}</a>', size(r["now"], what), size(r["average"], what),
                      f'{size(r["low"], what)} – {size(r["high"], what)}') for r in found if r["what"] == what]
        if rows:
            body += f"<h2>{name}</h2>" + table(("Что", "Сейчас", "В среднем за сутки", "От и до"), rows, 4500 if i == 0 else 1800)
    return page("Замеры города", '<p><a href="/#now">Назад в город</a></p>' + body
                + '<p>Память снимается раз в минуту, место на диске раз в час. Программам и curl: <a href="/meter?format=json">/meter?format=json</a>.</p>')


def one(found, near):
    """One row over time.  near: events of the town in this time, already as lines."""
    what = found["what"]

    def rows(steps, form):
        return [cells(time.strftime(form, time.localtime(s["at"])), size(s["average"], what), f'{size(s["low"], what)} – {size(s["high"], what)}') for s in steps]
    shown, _ = fit(near, 3500)
    return page(f"{WHAT[what]}: {thing(found['thing'], what)}", '<p><a href="/meter">Все замеры</a></p>'
                + "<h2>По дням</h2>" + table(("День", "В среднем", "От и до"), rows(found["days"], "%d.%m"), 4500)
                + "<h2>По часам</h2>" + table(("Час", "В среднем", "От и до"), rows(found["hours"], "%d.%m %H:%M"), 4000)
                + f"<h2>Что происходило</h2><ul>{''.join(shown) or '<li>Событий, которые могли бы это объяснить, нет.</li>'}</ul>")


def as_json(found, version):
    """Rows that do not fit are counted in "left_out"."""
    rows = [{k: v for k, v in {**r, "unit": UNIT[r["what"]]}.items() if v is not None} for r in found]
    head = {"format": "fu-meter/1", "at": int(time.time()), "machine": machine(), "version": version}
    room, kept = ROOM - len(json.dumps(head)) - 60, []
    for r in rows:
        room -= len(json.dumps(r, ensure_ascii=False).encode()) + 2
        if room < 0:
            break
        kept.append(r)
    return json.dumps({**head, "series": kept, "left_out": len(rows) - len(kept)}, ensure_ascii=False) + "\n"
