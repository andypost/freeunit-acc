"""The empty streets: how a request goes through FreeUnit, as a town that a newcomer walks in five steps.

A drawing of how FreeUnit is made, not of what runs now, and the page says so.  It asks nothing and stores nothing,
so it works before there is a site, and without a script: a step is a link.  The list under the map says all that the
map does.
"""

import html
import json

from screen import page

e = html.escape
# id: (icon, x, y, name, what it does, what it is in FreeUnit).  x and y are the middle of the icon.
PLACES = {
    "main": ("tower", 60, 44, "Смотритель", "Запускает всех остальных и открывает порты. Гостей не встречает.", "процесс main"),
    "controller": ("office", 180, 44, "Контора", "Принимает новые настройки, проверяет их целиком и передаёт развилке. Гостей не видит.", "процесс controller"),
    "prototype": ("shop", 300, 44, "Плотницкая", "Один раз готовит приложение, а потом ставит на улице одинаковые дома.", "процесс-прототип, у каждого приложения свой"),
    "listener": ("arch", 60, 164, "Въезд", "Здесь город встречает гостей: это адрес и порт, на которых ждут запросов.", "listener"),
    "router": ("fork", 180, 164, "Развилка", "Читает адрес запроса и решает, куда ехать: на улицу, в библиотеку или на мост.", "процесс router и маршруты, routes"),
    "memory": ("store", 300, 164, "Склад", "Развилка кладёт сюда запрос, а дом кладёт ответ. Сами они обмениваются только короткими записками.", "общая память, shared memory"),
    "proxy": ("bridge", 60, 284, "Мост", "Дорога на другой сервер, если часть работы делают там.", "proxy и upstream"),
    "static": ("books", 180, 284, "Библиотека", "Картинки и другие готовые файлы. Развилка отдаёт их сама и дома не беспокоит.", "статические файлы, share"),
    "worker-1": ("house", 180, 404, "Дом 1", "Здесь работает ваше приложение. Дома на улице снаружи одинаковые, у всех внутри одно и то же.", "worker, рабочий процесс приложения"),
    "worker-2": ("house", 300, 404, "Дом 2", "Такой же дом. Пока первый занят, гостя примет этот.", "ещё один worker"),
}
STREET = "Улица"
OUTSIDE = "M0 164H60"                                # the road by which guests come and go
# (from, to, the line, dashed).  Dashed: who starts whom; a guest never goes there.
ROADS = (("listener", "router", "M60 164H180", False), ("router", "memory", "M180 164H300", False), ("memory", "worker-1", "M300 164V344H180V404", False),
         ("memory", "worker-2", "M300 164V404", False), ("router", "static", "M180 164V284", False), ("router", "proxy", "M180 224H60V284", False),
         ("controller", "router", "M180 44V164", False), ("main", "controller", "M60 44H180", True), ("main", "prototype", "M60 44V10H300V44", True),
         ("prototype", "worker-2", "M300 44H350V404H300", True))
# (where the request is, the roads it is on, title, words)
STEPS = (
    ("listener", (), "Гость приехал", "Кто-то открыл ваш сайт. Браузер послал запрос, и запрос въехал в город."),
    ("router", (0,), "Развилка выбрала дорогу", "Она прочитала адрес и поняла: это на вашу улицу. За готовой картинкой она бы сходила в библиотеку сама."),
    ("memory", (1,), "Запрос лёг на склад", "На улицу ушла только короткая записка: «есть работа». Так быстрее, чем носить весь запрос с места на место."),
    ("worker-1", (2,), "Дом взялся за работу", "Свободный дом забрал запрос со склада, и ваше приложение собрало ответ."),
    ("listener", (2, 1, 0), "Ответ уехал к гостю", "Дом положил ответ на склад, развилка отдала его гостю. Гость и ваше приложение друг друга не видели."),
)
DARK, LINE, WALL, LIGHT = "#14213a", "#c9d5ee", "#33477a", "#ffc857"
# Around the middle of the icon, 60 wide and 48 high.
ICONS = {
    "tower": '<path d="M-10 24-7-8H7l3 32zM-12-8H12L0-24z"/>',
    "office": '<path d="M-24 24V-6h48v30zM-29-6h58L0-24z"/><path d="M-12 24V3M0 24V3M12 24V3"/>',
    "shop": '<path d="M-26 24V0l14-12V0L2-12V0l14-12v36z"/><path d="M16-2h11v26H16"/>',
    "arch": '<path d="M-24 24v-38h10v38M14 24v-38h10v38"/><path d="M-29-14h58M-14-4h28"/>',
    "fork": '<circle r="21"/><path d="M0 14V0M0 0-10-9M0 0l10-9M0 0v-13"/>',
    "store": '<path d="M-26 24V-6L0-22 26-6v30z"/><path d="M-16 24V4h32v20M-16 14h32M-5 4v20M6 4v20"/>',
    "bridge": '<path d="M-28 22V6C-14-18 14-18 28 6V22H18c0-20-36-20-36 0z"/><path d="M-28 6h56"/>',
    "books": '<path d="M-25 24v-36h50v36z"/><path d="M-15 17V-3M-8 17V-3M-1 17V-3M7 17l5-19M17 17V-3"/>',
    "house": '<path d="M-22 24V-2h44v26z"/><path d="M-28 0 0-22 28 0z"/><path class="w" d="M-14 7h10v9h-10zM4 7h10v17H4z"/>',
}
STYLE = (f".map{{display:block;width:100%;max-width:30rem;background:{DARK};border-radius:8px;margin:1rem 0}}"
         f".map a{{fill:{WALL};stroke:{LINE};stroke-width:2;stroke-linejoin:round;stroke-linecap:round}}.map .w{{fill:{DARK}}}.map .on .w{{fill:{LIGHT}}}"
         f".map .on{{stroke:{LIGHT}}}.map rect{{fill:{DARK};stroke:none}}.map text{{fill:#fff;stroke:none;font-size:14px;font-weight:600;text-anchor:middle}}"
         f".map .on rect{{fill:{LIGHT}}}.map .on text{{fill:{DARK}}}.map a:focus-visible{{outline:3px solid {LIGHT};outline-offset:3px}}.map a:hover text{{text-decoration:underline}}"
         ".next{display:inline-block;min-height:44px;line-height:44px;padding:0 1.2rem;border:2px solid;border-radius:6px;font-weight:600;margin-right:1rem}"
         "li:target{border-left:6px solid;padding-left:.8rem}li .up{display:none}li:target .up{display:inline}"
         "@keyframes go{to{stroke-dashoffset:-24}}.go{animation:go .8s linear infinite}.home{animation-direction:reverse}"
         "@media (prefers-reduced-motion:reduce){.go{animation:none}}")


def drawing(step):
    """The map.  A place is a link to its words in the list below."""
    here, lit, *_ = STEPS[step - 1] if step else ("", ())
    lines = "".join(f'<path d="{d}" stroke="#55699c" stroke-width="{3 if dashed else 7}"{" stroke-dasharray='2 8'" if dashed else ""}/>'
                    for d, dashed in [(OUTSIDE, False), *((r[2], r[3]) for r in ROADS)])
    way = "go home" if step == len(STEPS) else "go"
    lines += "".join(f'<path class="{way}" d="{d}" stroke="{LIGHT}" stroke-width="4" stroke-dasharray="14 10"/>' for d in [*(ROADS[n][2] for n in lit), *([OUTSIDE] if here == "listener" else [])])
    places = ""
    for name, (icon, x, y, title, *_) in PLACES.items():
        wide = len(title) * 9 + 10
        places += (f'<a href="#{name}"{' class="on" aria-current="step"' if name == here else ""}><g transform="translate({x} {y})">{ICONS[icon]}'
                   f'<rect x="{-wide / 2:g}" y="29" width="{wide}" height="20" rx="3"/><text y="44">{title}</text></g></a>')
    return (f'<svg class="map" id="map" viewBox="0 0 360 464" role="group" aria-label="Карта города"><g fill="none" stroke-linejoin="round" stroke-linecap="round">{lines}</g>'
            f'{places}<text x="62" y="409">{STREET}</text></svg>')


def walk(step, simple):
    """The words of this step and the way on."""
    if not step:
        return ('<p>Сейчас улицы пусты. Пройдите вместе с одним запросом: пять шагов, одна минута.</p>'
                '<p><a class="next" href="/streets?step=1#walk">Пройти вместе с запросом</a></p>')
    _, _, title, text = STEPS[step - 1]
    back = f'<a href="/streets{f"?step={step - 1}#walk" if step > 1 else ""}">Назад</a>'
    if step < len(STEPS):
        way = f'<p><a class="next" href="/streets?step={step + 1}#walk">Дальше</a> {back}</p>'
    else:
        way = (f'<p>Вот и весь путь. Обычно он занимает доли секунды.</p><p><a class="next" href="/">{"К дому" if simple else "В город"}</a> {back}</p>'
               '<p><a href="/streets?step=1#walk">Пройти ещё раз</a></p>')
    return f'<h2 id="walk">Шаг {step} из {len(STEPS)}. {title}</h2><p>{text}</p>{way}'


def streets(step=0, simple=True):
    step = step if 0 <= step <= len(STEPS) else 0
    rows = "".join(f'<li id="{name}"><strong>{title}</strong>. {text}<br><small>Во FreeUnit: {e(real)}.</small> <a class="up" href="#map">К карте</a></li>'
                   for name, (_, _, _, title, text, real) in PLACES.items())
    title = "Как это работает" + (f": шаг {step}" if step else "")
    return page(title, f"""<style>{STYLE}</style>
<p>FreeUnit это программа, которая встречает гостей вашего сайта. Здесь она нарисована как город.</p>
{walk(step, simple)}
{drawing(step)}
<h2>Что есть что</h2><p>Место на карте можно нажать: откроется его описание. Пунктир показывает, кто кого запускает, гости там не ездят.</p>
<ul>{rows}</ul>
<p>Это рисунок устройства, а не того, что сейчас работает на вашем компьютере.</p>
<p><a href="/">{"К дому" if simple else "В город"}</a></p>
<p>Для curl: <a href="/streets.txt">/streets.txt</a>, <a href="/streets.json">/streets.json</a>.</p>""")


def as_text():
    return ("Как это работает: путь запроса внутри FreeUnit\nЭто рисунок устройства, а не того, что сейчас работает.\n\n"
            + "".join(f"{n}. {title}. {text}\n" for n, (_, _, title, text) in enumerate(STEPS, 1))
            + "\nЧто есть что\n" + "".join(f"{title}: {text} Во FreeUnit: {real}.\n" for _, _, _, title, text, real in PLACES.values()))


def as_json():
    """live is false: nothing here was measured."""
    return json.dumps({"format": "fu-streets/1", "live": False,
                       "places": [{"id": i, "name": p[3], "text": p[4], "freeunit": p[5]} for i, p in PLACES.items()],
                       "roads": [{"from": a, "to": b, "kind": "starts" if dashed else "settings" if a == "controller" else "request"} for a, b, _, dashed in ROADS],
                       "steps": [{"at": at, "title": title, "text": text} for at, _, title, text in STEPS]}, ensure_ascii=False) + "\n"
