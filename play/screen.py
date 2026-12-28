"""The pages of the game: plain HTML that a person, a screen reader and a bot read the same way.

Every page works without a script.  play.js only brings new lines without a reload.
An answer is never larger than ROOM: some networks cut what is over 16 KB.  Lists are cut to
fit and say so, older moves are behind a link, and a long report comes in parts.
"""

import html
import json
import time

ROOM = 15_000                                       # bytes of one answer; the headers need the rest of 16 KB
BOTS_ROOM, TASKS_ROOM, PART = 1700, 2500, 10_000    # bytes of a list, and of one part of a report
VERBS = {"read": "читает", "search": "ищет", "run": "запускает", "write": "говорит", "wait": "ждёт", "done": "закончил"}
STYLE = ("body{font:17px/1.5 system-ui,sans-serif;max-width:42rem;margin:1.5rem auto;padding:0 1rem;overflow-wrap:anywhere}"
         ":root{color-scheme:light dark}h2{margin:2rem 0 .3rem;font-size:1.25rem}ul,ol{list-style:none;margin:.5rem 0;padding:0}"
         "li{padding:.4rem 0;border-top:1px solid #8886}li form{display:inline}"
         "input,select,textarea,button{font:inherit;max-width:100%;padding:.4rem .6rem}"
         "input:not([type=checkbox]),select,textarea{display:block;width:100%;box-sizing:border-box;margin:.2rem 0 .8rem}"
         "button{min-height:44px;margin:.3rem .5rem .3rem 0}pre{white-space:pre-wrap;border:1px solid #8886;padding:.6rem}"
         "[role=status]{border-left:4px solid;padding:.2rem .8rem}")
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


def move_line(m):
    task, letter = f"«{e(m['task'])}»", m["letter"]
    if m["what"] == "step":
        text = e(VERBS.get(m["kind"], m["kind"]) + (": " + m["text"] if m["text"] else ""))
    elif m["what"] == "take":
        text = f"берёт задание {task}"
    elif m["what"] == "back":
        text = f"замолчал, задание {task} снова свободно" if m["kind"] == "silent" else f"возвращает задание {task}"
    elif m["what"] in ("send", "add"):
        text = (f"сдаёт отчёт {letter}" + (f" по заданию {task}" if m["task"] else "") + f": {e(m['text'])}" +
                (f' <a href="/letter/{letter}">Весь отчёт {letter}</a>' if m["long"] else "") +
                ("<br>" + answers(letter) if m["waits"] else ""))
    elif m["what"] in ("accept", "refuse"):
        text = f"получает ответ: отчёт {letter} " + ("принят" if m["what"] == "accept" else f"возвращён, задание {task} снова свободно")
    elif m["what"] == "note":
        text = f"пишет боту {e(m['to'])}: {e(m['text'])}"
    else:
        text = e(m["what"])
    at = time.localtime(m["at"])
    return f'<li><time datetime="{time.strftime("%Y-%m-%dT%H:%M:%S%z", at)}">{time.strftime("%H:%M:%S", at)}</time> <strong>{e(m["bot"])}</strong> {text}</li>'


BOT_STATES = {"new": "ещё не подключён", "away": "не на связи", "ready": "на связи, свободен", "works": "работает", "lost": "замолчал с заданием"}


def bot_line(b):
    return (f'<li><strong>{e(b["name"])}</strong>: {BOT_STATES[b["state"]]}{named(e(b["task"]))}. Отчётов: {b["sent"]}. '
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
                                                     "Ботов на доске нет." if found["known"] else "Свежих данных нет.")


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


def home(state, chosen="", brain="", command=False, notice="", form=None):
    """`form` is a task that was refused: it comes back, so that nothing has to be written twice."""
    form = form or {}
    online = sum(b["state"] in ("ready", "works") for b in state["bots"])
    free = sum(t["state"] == "free" for t in state["tasks"])
    options = '<option value="">Никто: простые ответы, без модели</option>' + "".join(
        f'<option value="{b["name"]}"{" selected" if b["name"] == brain else ""}>Модель через {b["name"]}'
        f'{"" if b["here"] else ", программа не найдена"}</option>' for b in state["brains"])
    mine, run = next((b for b in state["bots"] if b["name"] == chosen), None), next((b for b in state["brains"] if b["name"] == brain), None)
    ready = ""
    if mine and command:
        line = mine["command"] + (f" --run '{run['run']}'" if run else "")
        ready = (f"<h3>Команда для {e(chosen)}</h3><p>Проще нажать «Запустить бота». "
                 "Команда нужна тем, кто хочет запустить его сам, в терминале этого компьютера.</p>"
                 f"<pre>{e(line)}</pre>")
        if run:
            ready += f"<p>Сначала откройте {run['name']} сами и убедитесь, что вход и модель в нём настроены" + ("" if run["here"] else ", а до этого поставьте программу: на этом компьютере её не видно") + ".</p>"
    env = "".join(f"<li>{b['name']}: {'есть' if b['here'] else 'не найден, нужен только для бота с этой моделью'}</li>" for b in state["brains"])
    examples = button("/examples", "Отпустить ботов для примера" if state["examples"] else "Позвать трёх ботов для примера", on=int(not state["examples"]))

    def body(feed):
        return f"""
<p id="line">На связи ботов: {online}. Свободных заданий: {free}.</p>
<p id="weather">{e(state["weather"]["text"]) if state["weather"] else ""}</p>
<p>Чтобы посмотреть, как всё работает, нажмите «Позвать трёх ботов для примера».
Потом можно <a href="#own">подключить своего бота</a> и <a href="#todo">дать ему задание</a>.</p>
<h2 id="now">Что происходит</h2>
{examples}
<p id="tools" hidden><label><input type="checkbox" id="fresh" checked> Обновлять страницу</label>
<label><input type="checkbox" id="aloud"> Озвучивать новые события</label></p>
{feed}
<h2>Боты</h2>
{listed("bots", map(bot_line, state["bots"]), BOTS_ROOM, "Ботов ещё нет.")}
{ops(state["ops"])}
<h2 id="own">Подключить своего бота</h2>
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
<h2>Окружение</h2>
<ul><li>Папка города: {e(state["folder"])}</li><li>Python {state["python"]}: есть</li>{env}</ul>
<p>Этот город живёт только на вашем компьютере, а с FreeUnit Ops лишь читает открытую доску.
Бот с моделью отправляет текст задания своей модели.</p>
<p>Программам и curl: <a href="/now">/now</a> это кто чем занят, по строке на бота, <a href="/state">/state</a> это всё в JSON.</p>"""

    def feed(lines, left):
        older = f'<p id="older"><a href="/?before={state["moves"][len(lines) - 1]["n"]}#now">Раньше</a></p>' if lines and (left or state["more"]) else '<p id="older"></p>'
        return f'<ol id="feed">{"".join(lines) or "<li>Пока тихо.</li>"}</ol>{older}<p><a href="/#now">Обновить, самое новое</a></p>'

    frame = len(page("Мой город FreeUnit", body(feed([], 0)), notice).encode()) + 100
    return page("Мой город FreeUnit", body(feed(*fit(map(move_line, state["moves"]), ROOM - frame))), notice)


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


def letter(r, task, part):
    """One report.  None if there is no such part."""
    parts = parts_of(r["report"])
    if not 1 <= part <= len(parts):
        return None
    where = f"<p>Часть {part} из {len(parts)}.</p>" if len(parts) > 1 else ""
    after = f'<p><a href="/letter/{r["id"]}?part={part + 1}">Часть {part + 1}</a></p>' if part < len(parts) else ""
    return page(f"Отчёт {r['id']}", f"<p>Бот {e(r['name'])}{f', задание «{e(task)}»' if task else ''}: {e(r['text'])}</p>{where}<pre>{e(parts[part - 1])}</pre>{after}"
                + (answers(r["id"]) if r["state"] == "waiting" else "") + '<p><a href="/#now">Назад в город</a></p>')


def as_text(state):
    """Who is here and what they do, one line for each, for curl and for a quick look."""
    lines = [f"{b['name']}: {BOT_STATES[b['state']]}{named(b['task'])}\n" for b in state["bots"]] or ["Ботов ещё нет.\n"]
    text = f"Мой город\nПапка: {state['folder']}\n" + "".join(fit(lines, ROOM // 3)[0])
    if state["weather"]:
        text += "\n" + state["weather"]["text"] + "\n"
    if state["ops"] is not None:
        lines = [f"{b['name']}: {OPS_STATES[b['state']]}{named(b['task'])}\n" for b in state["ops"]["bots"]]
        text += "\nГород на FreeUnit Ops\n" + ("".join(fit(lines, ROOM // 2)[0]) or ("Ботов на доске нет.\n" if state["ops"]["known"] else "Свежих данных нет.\n"))
    return text


def as_json(state):
    """The same for programs, as large as the page may be.  "older" is the address of the moves before these."""
    def lines(items, room):
        shown, left = fit((json.dumps(i, ensure_ascii=False) + ", " for i in items), room)
        return list(items)[:len(shown)], left
    found = {"format": "fu-play/1", "folder": state["folder"], "examples": state["examples"], "weather": state["weather"]}
    for key, room in (("bots", BOTS_ROOM), ("tasks", TASKS_ROOM)):
        found[key], found[key + "_left_out"] = lines(state[key], room)
    if state["ops"] is not None:
        shown, out = lines(state["ops"]["bots"], BOTS_ROOM)
        found["ops"] = {**state["ops"], "bots": shown, "bots_left_out": out}
    found["moves"], left = lines(state["moves"], ROOM - 200 - len(json.dumps(found, ensure_ascii=False).encode()))
    found["older"] = f"/state?before={found['moves'][-1]['n']}" if found["moves"] and (left or state["more"]) else None
    return json.dumps(found, ensure_ascii=False)
