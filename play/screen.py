"""The pages of the game: plain HTML that a person, a screen reader and a bot read the same way.

Every page works without a script.  play.js only brings new lines without a reload.
An answer is never larger than ROOM: some networks cut what is over 16 KB.  Lists are cut to
fit and say so, older moves are behind a link, and a long report comes in parts.
"""

import html
import json
import shlex
import time

ROOM = 15_000                                       # bytes of one answer; the headers need the rest of 16 KB
SITES_ROOM = 900
BOTS_ROOM, TASKS_ROOM, PART = 1700, 2500, 10_000    # bytes of a list, and of one part of a report
EVENTS = 10                                         # events in the text for curl
VERBS = {"read": "читает", "search": "ищет", "run": "запускает", "write": "говорит", "wait": "ждёт", "done": "закончил"}
STYLE = ("body{font:17px/1.5 system-ui,sans-serif;max-width:42rem;margin:1.5rem auto;padding:0 1rem;overflow-wrap:anywhere}"
         ":root{color-scheme:light dark}h2{margin:2rem 0 .3rem;font-size:1.25rem}ul,ol{list-style:none;margin:.5rem 0;padding:0}"
         "li{padding:.4rem 0;border-top:1px solid #8886}li form{display:inline}"
         "table{border-collapse:collapse;width:100%}th,td{padding:.4rem .5rem .4rem 0;border-top:1px solid #8886;text-align:left;vertical-align:top;font-weight:400}thead th{border:0}"
         "input,select,textarea,button{font:inherit;max-width:100%;padding:.4rem .6rem}"
         "input:not([type=checkbox]),select,textarea{display:block;width:100%;box-sizing:border-box;margin:.2rem 0 .8rem}"
         "button{min-height:44px;margin:.3rem .5rem .3rem 0}pre{white-space:pre-wrap;border:1px solid #8886;padding:.6rem}"
         "[role=status]{border-left:4px solid;padding:.2rem .8rem}[role=status]:empty{border:0;padding:0}"
         "::file-selector-button{font:inherit;min-height:44px;margin-right:.6rem}"
         "#heard{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%)}")
e = html.escape


def fit(lines, room):
    """As many of the lines as fit into so many bytes, and how many are left out."""
    lines, shown = list(lines), []
    for line in lines:
        room -= len(line.encode())
        if room < 0:
            break
        shown.append(line)
    return shown, len(lines) - len(shown)


def named(task):
    return f" «{task}»" if task else ""


def button(action, text, **fields):
    hidden = "".join(f'<input type="hidden" name="{k}" value="{e(str(v))}">' for k, v in fields.items())
    return f'<form method="post" action="{action}">{hidden}<button>{text}</button></form>'


def answers(letter):
    """The two answers of the player.  The number tells a screen reader which report they belong to."""
    return (button("/letter", f"Принять отчёт {letter}", id=letter, good=1) +
            button("/letter", f"Вернуть отчёт {letter}", id=letter, good=0))


def said(m):
    """What happened, in plain words."""
    task, letter = f"«{m['task']}»", m["letter"]
    if m["what"] == "step":
        return VERBS.get(m["kind"], m["kind"]) + (": " + m["text"] if m["text"] else "")
    if m["what"] == "take":
        return f"берёт задание {task}"
    if m["what"] == "back":
        return f"замолчал, задание {task} снова свободно" if m["kind"] == "silent" else f"возвращает задание {task}"
    if m["what"] in ("send", "add"):
        return f"сдаёт отчёт {letter}" + (f" по заданию {task}" if m["task"] else "") + f": {m['text']}"
    if m["what"] in ("accept", "refuse"):
        return f"получает ответ: отчёт {letter} " + ("принят" if m["what"] == "accept" else f"возвращён, задание {task} снова свободно")
    if m["what"] in HALL:
        return f"{HALL[m['what']]} {task}"
    if m["what"] in REQUESTS:                       # the words of the note come with the request and with its answer
        whom = f", юнит {m['to']}" if m["to"] else f", навык {m['kind']}" if m["kind"] else ""
        return f"{REQUESTS[m['what']]} {task}{whom}" + (f": {m['text']}" if m["text"] else "")
    if m["what"] == "note":
        return f"пишет юниту {m['to']}: {m['text']}"
    return m["what"]


HALL = {"propose": "предлагает в ратуше задачу", "vote": "голосует в ратуше за", "unvote": "забирает голос у предложения",
        "withdraw": "снимает своё предложение", "choose": "получает ответ: хозяин выбрал предложение", "decline": "получает ответ: хозяин отклонил предложение"}


# Between two units, about a task of the one that asks; docs/dispatch.md, "Requests".
REQUESTS = {"request": "просит помочь с заданием", "agree": "берётся помочь с заданием", "help": "помог с заданием",
            "cannot": "не может помочь с заданием", "late": "не успел помочь с заданием",
            "lapse": "никого не дождался с просьбой по заданию"}


def actor(m):
    """In the hall the owner is one of those who propose and vote, and has no name there."""
    return m["bot"] or "Хозяин города"


def when(m):
    """The time of the last of the same lines, and how many there were."""
    n, at = m["times"], time.strftime("%H:%M:%S", time.localtime(m["at"]))
    word = "раза" if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14) else "раз"
    return at, f" ({n} {word})" if n > 1 else ""


def move_line(m):
    """data-first names the line: it stays the same when the line comes again, so play.js reads it aloud once."""
    letter, (at, often) = m["letter"], when(m)
    return (f'<li data-first="{m["first"]}"><time datetime="{time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(m["at"]))}">{at}</time>'
            + (f"<small>{often}</small>" if often else "") + f' <strong>{e(actor(m))}</strong> {e(said(m))}' +
            (f' <a href="/letter/{letter}">{"Весь отчёт" if m["long"] else "Оценить отчёт"} {letter}</a>' if m["long"] or m["waits"] else "") +
            ("<br>" + answers(letter) if m["waits"] else "") + "</li>")


BOT_STATES = {"new": "ещё не подключён", "away": "не на связи", "ready": "на связи, свободен", "waits": "ждёт", "works": "работает", "lost": "замолчал с заданием"}


def doing(b):
    """The state of a unit, with its task or with what it waits for."""
    return BOT_STATES[b["state"]] + (": " + b["waits_for"].rstrip(".") if b["state"] == "waits" else named(b["task"]))


def bot_line(b, local):
    """A unit is anyone in the town, also a person with a browser, so the line says what this one is."""
    kind = ", бот на этом компьютере" if b["name"] in local else ""
    return (f'<li><strong>{e(b["name"])}</strong>{kind}: {e(doing(b))}. Отчётов: {b["sent"]}. '
            + (button("/stop", f"Остановить {e(b['name'])}", name=b["name"]) if b["runs"] else
               f'<a href="/?bot={e(b["name"])}#own">Запустить {e(b["name"])}</a>') + "</li>")


OPS_STATES = {"taken": "делает", "asked": "должен ответить на вопрос по заданию", "sent": "сдал отчёт, ждёт решения", "none": "взятых заданий нет",
              "works": "работает", "thinks": "призадумался", "long": "работает долго", "gone": "не вернулся", "waits": "ждёт",
              "free": "свободен", "limit": "лимит шагов до завтра", "nodata": "нет данных"}


def ops_line(b):
    return f"<li><strong>{e(b['name'])}</strong>: {OPS_STATES[b['state']]}{named(e(b['task']))}</li>"


def ops(found):
    """The bots of the other town.  No data is not the same as nothing to do."""
    if found is None:
        return ""
    return "<h2>Город на FreeUnit Ops</h2>" + listed("ops", map(ops_line, found["bots"]), BOTS_ROOM,
                                                     "Юнитов на доске нет." if found["known"] else "Свежих данных нет.")


SITE_STATES = {"works": "работает", "starts": "запускается", "trouble": "отвечает с ошибкой", "off": "не отвечает", "nodata": "нет данных"}
UNIT_KINDS = {"agent": "бот", "person": "человек", "script": "скрипт", "wasm": "WebAssembly"}
UNIT_RUNS = {"browser": "в браузере", "computer": "на компьютере", "cloud": "в облаке"}
START = {"task": "для задания", "schedule": "по расписанию", "owner": "хозяином", "event": "в ответ на событие"}
DUEL_STATES = {"running": "началась", "waits": "ждёт вашего выбора", "chosen": "выбор сделан", "failed": "не состоялась"}
STOP = {"done": "закончил работу", "owner": "остановлен хозяином", "limit": "остановлен, лимит исчерпан", "failed": "упал", "silent": "пропал"}


def event_line(ev, day=False):
    """One event of the town: its last time, how often it came, and who or what.  day: with the date."""
    what, kind, letter = ev["what"], ev.get("kind") or ev.get("why", ""), ev.get("letter")
    job = f", задание {ev['job']}" if ev.get("job") else ""
    if ev["from"] == "duels":
        name, text = f"дуэль {ev['thing'].removeprefix('duel-')}", DUEL_STATES.get(what, what)
    elif ev["from"] == "town":
        name, text = ev["thing"] if kind else "город", f"теперь версии {kind}" if kind else "запущен"
    elif ev["from"] == "meter":
        name, text = "замеры", ev.get("text") or "рост остановился: " + ev["thing"]
    elif "thing" in ev:
        name = "сайт " + ev["thing"] if ev["from"] == "sites" else ev["thing"]
        text = "убран из города" if kind == "removed" else ("снова " if kind == "again" else "") + SITE_STATES.get(what, what)
        text += f", код {kind}" if kind.isdigit() else ", слишком медленно" if kind == "timeout" else ""
    else:
        name = ev["who"] or ("Хозяин города" if what in HALL else "город")
        text = {"start": f"запущен {START.get(kind, '')}{job}", "stop": STOP.get(kind, "остановлен") + job, "step": VERBS.get(kind, kind) + job,
                "take": "берёт" + job[1:], "back": ("замолчал, свободно" if kind == "silent" else "возвращает") + job[1:],
                "send": f"сдаёт отчёт {letter}{job}", "add": f"дополняет отчёт {letter}{job}", "ask": f"получает вопрос по отчёту {letter}",
                "accept": f"отчёт {letter} принят", "refuse": f"отчёт {letter} возвращён",
                **{k: f"{v} {ev.get('job', '')}" for k, v in {**HALL, **REQUESTS}.items()}}.get(what, what)
        text += f": {ev['text']}" if ev.get("text") else ""
    at, often = when({"times": 1, **ev})
    at = time.strftime("%d.%m ", time.localtime(ev["at"])) + at if day else at
    return (f'<li><time datetime="{time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(ev["at"]))}">{at}</time>{often} '
            f'<strong>{e(name)}</strong> {"Поломка: " if ev.get("bad") else ""}{e(text)}</li>')


def sites(found):
    """The news of the sites of this town, the newest first."""
    return "<h2>Сайты города</h2>" + listed("sites", map(event_line, found), SITES_ROOM, "Событий о сайтах ещё нет.") + '<p><a href="/events">Все события города</a></p>'


def unit_line(name, u):
    kind = ", ".join(x for x in (UNIT_KINDS.get(u["kind"], u["kind"]), UNIT_RUNS.get(u["runs"], "")) if x)
    return f"<li><strong>{e(name)}</strong>: {e(kind)}" + (f". Назначение: {e(u['purpose'])}" if u["purpose"] else "") + "</li>"


def events(found, units):
    """Everything that happened lately, of units and sites together."""
    there = {ev["who"] for ev in found}
    return page("События города", '<p>Новые сверху. Время это последний раз, рядом сколько раз событие повторилось.</p>'
                + listed("events", map(event_line, found), ROOM - 6000, "Пока тихо.")
                + "<h2>Кто это</h2>" + listed("units", (unit_line(n, u) for n, u in units.items() if n in there), 2500, "Юнитов в этих событиях нет.")
                + '<p><a href="/events">Обновить</a>. <a href="/#now">Назад в город</a></p>'
                '<p>Программам и curl: <a href="/control/bot/events">/control/bot/events</a>, а с <code>?format=json&amp;since=НОМЕР</code> только то, что новее.</p>')


def task_line(t):
    who = e(t["bot"])
    text = {"free": "свободно" if t["starter"] else "свободно, ждёт бота с моделью", "taken": f"делает {who}", "done": f"сделал {who}"}[t["state"]]
    return f"<li>{e(t['title'])}: {text}</li>"


def listed(name, lines, room, empty):
    shown, left = fit(lines, room)
    more = f"<li>И ещё {left}.</li>" if left else ""
    return f'<ul id="{name}">{"".join(shown) or f"<li>{empty}</li>"}{more}</ul>'


def page(title, body, notice=""):
    notice = f'<p role="status"><strong>{e(notice)}</strong></p>' if notice else ""
    return (f'<!doctype html><html lang="ru"><head><meta charset="utf-8"><title>{e(title)}</title>'
            '<meta name="viewport" content="width=device-width, initial-scale=1"><link rel="icon" href="data:,">'
            f'<style>{STYLE}</style><script src="/play.js" defer></script></head><body><main><h1>{e(title)}</h1>{notice}{body}</main></body></html>')


def brain_title(b):
    return f"Бесплатная модель {b['service']}" if b["service"] else f"Модель через {b['name']}"


def own_page(found):
    """The page that the owner made, album.py."""
    if found is None:
        return '<p id="mine"><a href="/page">Сделать свою страничку или альбом</a>: без модели и интернета.</p>'
    return f'<p id="mine">Ваша страничка: <a href="/page">{e(found["title"] or "без названия")}</a>. Фотографий: {len(found["photos"])}.</p>'


def home(state, chosen="", brain="", command=False, notice="", form=None):
    """`form` is a task that was refused: it comes back, so that nothing has to be written twice."""
    form = form or {}
    online = sum(b["state"] in ("ready", "works", "waits") for b in state["bots"])
    free = sum(t["state"] == "free" for t in state["tasks"])
    options = '<option value="">Никто: простые ответы, без модели</option>' + "".join(
        f'<option value="{b["name"]}"{" selected" if b["name"] == brain else ""}>{brain_title(b)}'
        f'{"" if b["here"] else ", ключа ещё нет" if b["service"] else ", программа не найдена"}</option>' for b in state["brains"])
    mine, run = next((b for b in state["bots"] if b["name"] == chosen), None), next((b for b in state["brains"] if b["name"] == brain), None)
    ready = ""
    if mine and command:
        line = mine["command"] + (f" --run {shlex.quote(run['run'])}" if run else "")
        ready = (f"<h3>Команда для {e(chosen)}</h3><p>Проще нажать «Запустить бота». "
                 "Команда нужна тем, кто хочет запустить его сам, в терминале этого компьютера.</p>"
                 f"<pre>{e(line)}</pre>")
        if run and run["service"]:
            ready += f'<p>Нужен <a href="/model?service={run["name"]}">ключ {e(run["service"])}</a>.</p>'
        elif run:
            ready += f"<p>Сначала откройте {run['name']} сами и убедитесь, что вход и модель в нём настроены" + ("" if run["here"] else ", а до этого поставьте программу: на этом компьютере её не видно") + ".</p>"
    env = "".join(f"<li>{e(b['service'])}: {'ключ есть' if b['here'] else 'ключа нет'}</li>" if b["service"] else
                  f"<li>{b['name']}: {'есть' if b['here'] else 'не найден, нужен только для бота с этой моделью'}</li>" for b in state["brains"])
    examples = button("/examples", "Отпустить ботов для примера" if state["examples"] else "Позвать трёх ботов для примера", on=int(not state["examples"]))

    duels = "".join(f' <a href="/duel/{n}">Дуэль {n} ждёт вашего выбора</a>.' for n in state["duels"][:3])

    def body(feed):
        return f"""
<div id="news"><p>{e(state["news"]["text"])} <a href="/news">Откуда эти новости</a></p></div>
{own_page(state["page"])}
<p><a href="/streets">Как это работает</a>: путь запроса внутри FreeUnit, пять коротких шагов.</p>
<p id="line">На связи юнитов: {online}. Свободных заданий: {free}.{" " + e(state["over"]) if state["over"] else ""}</p>
<p id="weather">{e(state["weather"]["text"]) if state["weather"] else ""}</p>
<p>Чтобы посмотреть, как всё работает, нажмите «Позвать трёх ботов для примера».
Потом можно <a href="#own">подключить своего бота</a> и <a href="#todo">дать ему задание</a>.</p>
<p>Кто работает лучше и дешевле: <a href="/reputation">репутация</a>, <a href="/duels">дуэли моделей</a>.{duels}</p>
<h2 id="now">Что происходит</h2>
{examples}
<p id="tools" hidden><label><input type="checkbox" id="fresh" checked> Обновлять страницу</label>
<label><input type="checkbox" id="aloud"> Озвучивать новые события</label></p>
<div id="heard" role="log" aria-live="polite"></div>
{feed}
<h2>Юниты</h2>
{listed("bots", (bot_line(b, state["local"]) for b in state["bots"]), BOTS_ROOM, "Юнитов ещё нет.")}
{ops(state["ops"])}
{sites(state["sites"])}
<h2 id="own">Подключить своего бота</h2>
<p>Нет своей модели? <a href="/model">Возьмите бесплатную</a>, карта не нужна.</p>
<form method="post" action="/bots">
<label for="name">Имя: латинские буквы, цифры, дефис</label>
<input id="name" name="name" required maxlength="32" autocomplete="off" autocapitalize="none" spellcheck="false" value="{e(chosen)}">
<label for="brain">Кто думает за бота</label><select id="brain" name="brain">{options}</select>
<button name="how" value="here">Запустить бота</button>
<button name="how" value="terminal">Показать команду для терминала</button></form>
{ready}
<h2 id="todo">Задания</h2>
{listed("tasks", map(task_line, state["tasks"]), TASKS_ROOM, "Заданий нет.")}
{button("/round", "Выдать ещё шесть простых")}
<form method="post" action="/tasks">
<label for="title">Своё задание, его возьмёт бот с моделью</label>
<input id="title" name="title" required maxlength="200" autocomplete="off" value="{e(form.get('title', '')[:200])}">
<label for="do">Подробности, если нужны</label><textarea id="do" name="do" rows="2" maxlength="2000"></textarea>
<button>Повесить на доску</button></form>
<p><a href="/hall">Ратуша</a>: юниты предлагают задачи и голосуют, выбираете вы. Открытых предложений: {state["proposals"]}.</p>
<p><a href="/post">Личные письма</a>: людям и юнитам города, отдельно от заданий. Новых для вас: {state["post"]}.</p>
<p><a href="/money">Расходы на платные модели</a>: сколько юниты потратили сегодня и дневной предел.</p>
<p><a href="/meter">Замеры</a>: сколько памяти и места занимает город и что растёт.</p>
<h2>Окружение</h2>
<ul><li>Папка города: {e(state["folder"])}</li><li>Python {state["python"]}: есть</li>{env}</ul>
<p>Этот город живёт только на вашем компьютере, а с FreeUnit Ops лишь читает открытую доску.
Бот с моделью отправляет текст задания своей модели.</p>
<p>Программам и curl: <a href="/now">/now</a> это кто чем занят, по строке на юнита, и последние события, <a href="/state">/state</a> это всё в JSON.</p>"""

    def feed(lines, left):
        older = f'<p id="older"><a href="/?before={state["moves"][len(lines) - 1]["n"]}#now">Раньше</a></p>' if lines and (left or state["more"]) else '<p id="older"></p>'
        return f'<ol id="feed">{"".join(lines) or "<li>Пока тихо.</li>"}</ol>{older}<p><a href="/#now">Обновить, самое новое</a></p>'

    frame = len(page("Мой город FreeUnit", body(feed([], 0)), notice).encode()) + 100
    return page("Мой город FreeUnit", body(feed(*fit(map(move_line, state["moves"]), ROOM - frame))), notice)


def model(services, chosen, here, checked, notice="", name=""):
    """How to get a free model: what happens to the texts comes before the field for the key.  The key is never on the page."""
    about = services[chosen]
    title = e(about["title"])
    others = " ".join(f'<a href="/model?service={k}">{e(s["title"])}</a>' for k, s in services.items() if k != chosen)
    facts = "".join(f"<li>{e(f)}</li>" for f in about["facts"])
    hidden = f'<input type="hidden" name="service" value="{chosen}">'
    start = f"""<h2>Ключ {title} есть</h2>
<form method="post" action="/first">{hidden}
<label for="name">Имя юнита: латинские буквы, цифры, дефис</label>
<input id="name" name="name" required maxlength="32" autocomplete="off" autocapitalize="none" spellcheck="false" value="{e(name[:32] or 'helper')}">
<button>Запустить юнита с первым заданием</button></form>
<p>Он объяснит простыми словами одно сообщение программы. Отчёт появится на главной странице, вы его примете или вернёте.</p>
""" if here else ""
    return page("Бесплатная модель", f"""
<p>Модель думает за вашего юнита. Чтобы она работала, нужен ключ: это длинный пароль, который сервис выдаёт вам бесплатно.</p>
{start}<h2>1. Прочитайте, что будет с вашими текстами</h2>
<p>Сервис: <strong>{title}</strong>. Другой вариант: {others}.</p>
<ul>{facts}</ul>
<p>Не пишите в задания пароли и личное. Условия проверены {e(checked)}, они могли измениться: <a href="{e(about["rules"])}" rel="noreferrer">условия {title}</a>.</p>
<h2>2. Получите ключ</h2>
<p>Откройте <a href="{e(about["keys"])}" target="_blank" rel="noreferrer">страницу ключей {title}</a> (новая вкладка), войдите или зарегистрируйтесь, создайте ключ и скопируйте его.</p>
<h2>3. Вставьте ключ</h2>
<form method="post" action="/key">{hidden}
<label for="key">Ключ {title}</label>
<input id="key" name="key" type="password" required maxlength="300" autocomplete="off" spellcheck="false">
<button>Проверить и сохранить</button></form>
<p>Ключ останется в отдельном файле на этом компьютере. Его увидит только {title}. Город его не показывает и никому не передаёт.</p>
{button("/key", "Убрать ключ с этого компьютера", service=chosen, drop=1) if here else ""}
<h2>Если бесплатный лимит кончится</h2>
<p>Юнит скажет об этом, подождёт и продолжит сам. На платную модель он не перейдёт.</p>
<p><a href="/">В город</a></p>""", notice)


def parts_of(text):
    """The text cut into parts that fit when they are escaped, at the end of a line where there is one."""
    parts = []
    while text:
        size = room = 0
        for size, c in enumerate(text, 1):          # noqa: B007
            room += len(e(c).encode())
            if room > PART:
                size -= 1
                break
        if size < len(text) and (line := text.rfind("\n", size // 2, size)) > 0:
            size = line + 1
        parts.append(text[:size])
        text = text[size:]
    return parts or [""]


def letter(r, task, part, answer=""):
    """One report and the form to answer it.  None if there is no such part."""
    parts = parts_of(r["report"])
    if not 1 <= part <= len(parts):
        return None
    where = f"<p>Часть {part} из {len(parts)}.</p>" if len(parts) > 1 else ""
    model = f"<p>Модель: {e(r['model'])}.</p>" if r["model"] else ""
    after = f'<p><a href="/letter/{r["id"]}?part={part + 1}">Часть {part + 1}</a></p>' if part < len(parts) else ""
    return page(f"Отчёт {r['id']}", f"<p>Юнит {e(r['name'])}{f', задание «{e(task)}»' if task else ''}: {e(r['text'])}</p>{model}{where}<pre>{e(parts[part - 1])}</pre>{after}"
                + answer + '<p><a href="/#now">Назад в город</a></p>')


def news_line(item):
    """One fact in words, without its source."""
    if "title" in item:
        state = {"accepted": "принят", "refused": "возвращён", "waiting": "ждёт вашего ответа"}.get(item["state"], "ждёт ответа юнита")
        return f"{item['who']}: «{item['title']}», {state}"
    return item["text"] + (f" (повторов: {item['times']})" if item["times"] > 1 else "")


NEWS = (("broken", "Сломалось", "Поломок не видно."), ("fixed", "Сломалось и уже исправлено", ""), ("done", "Сделано", "Отчётов нет."))


def news(found, form=""):
    """(answer, type) of the morning news: a page, or for curl ?format=text and ?format=json.  Every fact names its source."""
    room, lists = ROOM - 5500, {}
    for key, _, _ in NEWS:                          # what broke gets its place first
        shown, left = fit((json.dumps(i, ensure_ascii=False) + e(news_line(i)) for i in found[key]), room)
        room -= sum(len(line.encode()) for line in shown)
        lists[key], lists[key + "_left_out"] = found[key][:len(shown)], left
    if form == "json":
        return json.dumps({**found, **lists}, ensure_ascii=False) + "\n", "application/json"

    def at(item):
        return time.strftime("%H:%M", time.localtime(item["at"]))
    if form == "text":
        text = found["text"] + "\n"
        for key, title, _ in NEWS:
            if lists[key]:
                text += f"\n{title}\n" + "".join(f"{at(i)} {news_line(i)} ({i['source']})\n" for i in lists[key])
                text += f"И ещё {lists[key + '_left_out']}.\n" if lists[key + "_left_out"] else ""
        return text + "\nИсточники\n" + "".join(f"{s['name']}: {s['text']}\n" for s in found["sources"]), "text/plain"

    def line(i):
        source = f'<a href="/letter/{i["letter"]}">{e(i["source"])}</a>' if i["letter"] else (
            f'<a href="/control/bot/events?since={i["event"] - 1}">{e(i["source"])}</a>' if i.get("event") else e(i["source"]))
        return f"<li>{at(i)} {e(news_line(i))} ({source})</li>"
    body = f"<p>{e(found['text'])}</p>"
    for key, title, empty in NEWS:
        if lists[key] or empty:
            more = f"<li>И ещё {lists[key + '_left_out']}.</li>" if lists[key + "_left_out"] else ""
            body += f"<h2>{title}</h2><ul>{''.join(map(line, lists[key])) or f'<li>{empty}</li>'}{more}</ul>"
    body += "<h2>Источники</h2><ul>" + "".join(f"<li>{e(s['name'])}: {e(s['text'])}</li>" for s in found["sources"]) + "</ul>"
    return page("Утренние новости", body + button("/news", "Собрать новости сейчас") + '<p><a href="/">В город</a></p>'
                '<p>Для curl: <a href="/news?format=text">текст</a>, <a href="/news?format=json">JSON</a>.</p>'), "text/html"


def as_text(state):
    """Who is here and what they do, one line for each, and the last events, for curl and for a quick look."""
    lines = [f"{b['name']}: {doing(b)}\n" for b in state["bots"]] or ["Юнитов ещё нет.\n"]
    text = f"Мой город\nПапка: {state['folder']}\n{state['news']['text']}\n" + (state["over"] + "\n" if state["over"] else "") + "".join(fit(lines, ROOM // 3)[0])
    if own := state["page"]:
        text += f"\nСтраничка: «{own['title']}», фотографий: {len(own['photos'])}\n"
    if state["weather"]:
        text += "\n" + state["weather"]["text"] + "\n"
    if state["ops"] is not None:
        lines = [f"{b['name']}: {OPS_STATES[b['state']]}{named(b['task'])}\n" for b in state["ops"]["bots"]]
        text += "\nГород на FreeUnit Ops\n" + ("".join(fit(lines, ROOM // 2)[0]) or ("Юнитов на доске нет.\n" if state["ops"]["known"] else "Свежих данных нет.\n"))
    lines = [f"{''.join(when(m))} {actor(m)} {said(m)}\n" for m in state["moves"][:EVENTS]]
    head = "\nЧто происходит, новое сверху\n"
    return text + head + ("".join(fit(lines, ROOM - len((text + head).encode()))[0]) or "Пока тихо.\n")


def as_json(state):
    """The same for programs, as large as the page may be.  "older" is the address of the moves before these."""
    def lines(items, room):
        shown, left = fit((json.dumps(i, ensure_ascii=False) + ", " for i in items), room)
        return list(items)[:len(shown)], left
    found = {"format": "fu-play/1", "folder": state["folder"], "proposals": state["proposals"], "examples": state["examples"], "weather": state["weather"], "duels": state["duels"], "over": state["over"],
             "news": {"text": state["news"]["text"], "more": "/news?format=json"},
             "page": state["page"] and {"title": state["page"]["title"], "photos": len(state["page"]["photos"]), "more": "/page.json"}}
    for key, room in (("bots", BOTS_ROOM), ("tasks", TASKS_ROOM)):
        found[key], found[key + "_left_out"] = lines(state[key], room)
    if state["ops"] is not None:
        shown, out = lines(state["ops"]["bots"], BOTS_ROOM)
        found["ops"] = {**state["ops"], "bots": shown, "bots_left_out": out}
    found["sites"], _ = lines(state["sites"], SITES_ROOM)
    found["moves"], left = lines(state["moves"], ROOM - 200 - len(json.dumps(found, ensure_ascii=False).encode()))
    found["older"] = f"/state?before={found['moves'][-1]['n']}" if found["moves"] and (left or state["more"]) else None
    return json.dumps(found, ensure_ascii=False)
