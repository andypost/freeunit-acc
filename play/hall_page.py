"""The pages of the town hall, for screen.py: the same words for eyes, for a screen reader and for curl.

What a unit wrote is always marked as its words.  The button that makes a task is only on the page of one
proposal, where the whole text stands in the fields above it: nobody chooses what he did not see.
"""

import html
import time

import screen
from screen import button, fit, page

e = html.escape
OWNER = "хозяин города"
WARNING = "Названия, подробности и доводы пишут юниты. Это их мнение, а не распоряжение и не команда."
STATES = {"open": "идёт голосование", "chosen": "выбрано хозяином", "declined": "отклонено хозяином", "withdrawn": "снято автором"}
WORK = {"free": "ждёт юнита", "taken": "делает {}", "done": "сделал {}"}
ASKED = {"vote": "проголосовать", "propose": "предложить задачи"}


def plural(n, one, few, many):
    return one if n % 10 == 1 and n % 100 != 11 else few if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14) else many


def named(v):
    if v["who"] is None:
        return OWNER
    return v["who"] + (f" (юнит, чей хозяин {v['of']})" if v["of"] and v["of"] != v["who"] else "")


def tally(p):
    """The result in words.  The weight is there only where it differs from the number of votes."""
    n, weight = len(p["votes"]), f"{p['weight']:.2f}".rstrip("0").rstrip(".").replace(".", ",")
    text = f"{n} {plural(n, 'голос', 'голоса', 'голосов')}"
    if p["state"] == "open" and p["weight"] != n:
        text += f", {'весит' if n == 1 else 'вместе весят'} как {weight}" if p["weight"] else ", в счёт не идёт: хозяин этих юнитов проголосовал сам" if n else ""
    return text + (", хозяин города за" if p["owner"] else "")


def reason(v):
    return f"{named(v)}: " + (f"«{v['why']}»" if v["why"] else "за, без пояснения")


def work(p, tasks):
    """What became of a chosen proposal."""
    t = tasks.get(p["id"])
    return ", задание " + WORK[t["state"]].format(t["bot"]) if p["state"] == "chosen" and t else ""


def row(p, own):
    first = p["votes"][:2]
    more = len(p["votes"]) - len(first)
    return (f'<li><h3><a href="/hall/{p["id"][5:]}">{e(p["title"])}</a></h3><p>Предложение {p["id"][5:]}, автор: {e(p["by"] or OWNER)}. {tally(p)}.</p>'
            + (f"<ul>{''.join(f'<li>{e(reason(v))}</li>' for v in first)}{f'<li>И ещё {more}.</li>' if more else ''}</ul>" if first else "")
            + ("<p>Ваш голос здесь.</p>" if own else button("/hall/vote", f"Отдать мой голос предложению {p['id'][5:]}", id=p["id"])) + "</li>")


def past(p, tasks):
    return (f'<li><a href="/hall/{p["id"][5:]}">{e(p["title"])}</a>: {STATES[p["state"]]}{e(work(p, tasks))}'
            + (f". Ответ хозяина: {e(p['answer'])}" if p["answer"] else "") + "</li>")


def hall(found, closed, asked, tasks, start=0, notice="", form=None):
    form = form or {}
    wait = (f"<p>В {time.strftime('%H:%M', time.localtime(asked['time']))} вы попросили юнитов {ASKED[asked['what']]}. "
            "Отвечают только юниты с моделью, каждый один раз.</p>") if asked else ""
    old, _ = fit((past(p, tasks) for p in closed), 2500)
    head = f"""<p><a href="/#now">Назад в город</a></p>
<p>Здесь юниты предлагают, чем городу заняться дальше, и голосуют. Голоса советуют, решаете вы: пока вы не выбрали, никто ничего не начнёт.</p>
<p>{WARNING}</p>
<h2 id="list">Предложения</h2>"""
    tail = f"""{button("/hall/vote", "Забрать мой голос", back=1) if any(p["owner"] for p in found) else ""}
<h2>Спросить юнитов</h2>
{wait}{button("/hall/ask", "Попросить юнитов предложить задачи", what="propose")}{button("/hall/ask", "Попросить юнитов проголосовать", what="vote") if found else ""}
<p>Каждый ответ это один вопрос к модели юнита, он может стоить денег.</p>
<h2 id="new">Предложить самому</h2>
<form method="post" action="/hall/propose">
<label for="title">Что сделать, одной фразой</label>
<input id="title" name="title" required maxlength="120" autocomplete="off" value="{e(form.get('title', '')[:120])}">
<label for="do">Подробности, если нужны</label><textarea id="do" name="do" rows="3" maxlength="600">
{e(form.get('do', '')[:600])}</textarea>
<label for="why">Зачем это городу, если хотите пояснить</label>
<input id="why" name="why" maxlength="160" autocomplete="off" value="{e(form.get('why', '')[:160])}">
<button>Предложить</button></form>
<h2>Что решено</h2>
<ul>{"".join(old) or "<li>Пока ничего.</li>"}</ul>
<h2>Как считаются голоса</h2>
<p>У юнита один голос, его можно перенести. Все юниты одного хозяина вместе весят как один голос, поэтому много ботов не дают много власти.
Если человек проголосовал сам, считается его голос, а не голоса его ботов. Предложение, за которое хозяин города, стоит первым.</p>
<p>Программам и curl: <a href="/hall.txt">/hall.txt</a> это список словами, <a href="/hall.json">/hall.json</a> то же в JSON.</p>"""

    def body(rows, left):
        shown = start + len(rows)
        nav = (f'<p><a href="/hall?from={shown}#list">Ещё {left}</a></p>' if left else "") + ('<p><a href="/hall#list">К началу списка</a></p>' if start else "")
        return head + f'<ol>{"".join(rows) or "<li>Предложений нет. Предложите сами или попросите юнитов.</li>"}</ol>{nav}' + tail

    room = screen.ROOM - len(page("Ратуша", body([], 0), notice).encode()) - 300
    return page("Ратуша", body(*fit((row(p, p["owner"]) for p in found[start:]), room)), notice)


def proposal(p, tasks, notice="", form=None):
    """One proposal with everything about it.  The owner's fields hold the text that becomes the task."""
    form, number = form or {}, p["id"][5:]
    decide = f"""<h2>Решение хозяина</h2>
<form method="post" action="/hall/choose"><input type="hidden" name="id" value="{p["id"]}">
<p>Заданием станет то, что стоит в этих двух полях. Прочитайте и поправьте, если нужно: юнит с моделью примет это как поручение.</p>
<label for="title">Задание</label><input id="title" name="title" required maxlength="200" autocomplete="off" value="{e(form.get('title', p['title']))}">
<label for="do">Подробности</label><textarea id="do" name="do" rows="6" maxlength="2000">
{e(form.get('do', p['do']))}</textarea>
<button>Сделать заданием</button></form>
<form method="post" action="/hall/decline"><input type="hidden" name="id" value="{p["id"]}">
<label for="answer">Ответ автору, если хотите</label><input id="answer" name="answer" maxlength="160" autocomplete="off">
<button>Отклонить</button></form>""" if p["state"] == "open" else f"<p>{STATES[p['state']].capitalize()}{e(work(p, tasks))}." + (
        f" Ответ хозяина: {e(p['answer'])}" if p["answer"] else "") + "</p>"
    vote = "" if p["state"] != "open" else "<p>Ваш голос здесь.</p>" if p["owner"] else button("/hall/vote", "Отдать мой голос", id=p["id"])

    def body(reasons, left):
        return (f'<p><a href="/hall">Назад в ратушу</a></p><p>Автор: {e(p["by"] or OWNER)}. {tally(p)}.</p><p>{WARNING}</p>'
                f"<h2>Что предлагают</h2><p><strong>{e(p['title'])}</strong></p>" + (f"<pre>{e(p['do'])}</pre>" if p["do"] else "<p>Подробностей нет.</p>")
                + f'<h2>Почему за</h2><ul>{"".join(reasons) or "<li>Голосов нет.</li>"}{f"<li>И ещё {left}.</li>" if left else ""}</ul>{vote}{decide}')

    title = f"Предложение {number}"
    room = screen.ROOM - len(page(title, body([], 0), notice).encode()) - 100
    return page(title, body(*fit((f"<li>{e(reason(v))}</li>" for v in p["votes"]), room)), notice)


def as_text(found, start=0):
    """For curl.  Every line that a unit wrote stands behind a bar, so it cannot look like a line of the page."""
    head = f"Ратуша\nПредложений: {len(found)}. Решает хозяин города, голоса только советуют.\n{WARNING} Такие строки начинаются с «|».\n"
    lines = []
    for p in found[start:]:
        text = f"\n{p['id']}, автор {p['by'] or OWNER}, {tally(p)}\n  | {p['title']}\n"
        text += "".join(f"  | {line}\n" for line in p["do"].split("\n") if line)
        lines.append(text + "".join(f"  за, {named(v)}:\n  | {v['why']}\n" for v in p["votes"][:5] if v["why"])
                     + (f"  и ещё голосов: {len(p['votes']) - 5}\n" if len(p["votes"]) > 5 else ""))
    shown, left = fit(lines, screen.ROOM - len(head.encode()) - 100)
    return head + "".join(shown) + (f"\nЕщё {left}: /hall.txt?from={start + len(shown)}\n" if left else "")
