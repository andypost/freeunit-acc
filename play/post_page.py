"""The page of the personal letters for the owner of the town: the rules are in ../desk/post.py.

The owner reads all letters here, also those between others.  Who writes was told so before.
"""

import html
import time

import post
from screen import button, page

e = html.escape
OWNER = "хозяин города"
KIND = {"person": "человек", "agent": "юнит", "script": "юнит без модели", "wasm": "юнит"}


def named(name):
    return name or OWNER


def when(seconds):
    return f'<time datetime="{time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(seconds))}">{time.strftime("%d.%m %H:%M", time.localtime(seconds))}</time>'


def line(r, blocked):
    own, mine = r["sender"] == post.OWNER, post.OWNER in (r["sender"], r["receiver"])
    here = r["kept_by_sender"] if own else r["kept_by_receiver"]
    marks = "" if mine or r["seen"] else ", получатель ещё не прочитал" if r["kept_by_receiver"] else ", получатель не увидит: он не принимает такие письма или убрал своё"
    text = f'<li>{"<strong>Вам, новое.</strong> " if r["receiver"] == post.OWNER and not r["seen"] else ""}{when(r["time"])}, от: {e(named(r["sender"]))}, кому: {e(named(r["receiver"]))}{marks}<pre>{e(r["text"])}</pre>'
    if mine and here:
        text += button("/post", f"Убрать письмо {r['id']} у себя", delete=r["id"])
    if r["receiver"] == post.OWNER and r["sender"] not in blocked:
        text += button("/post", f"Больше не получать от {r['sender']}", no=r["sender"])
    return text + "</li>"


def letters(who, kinds, rows, following, stopped, blocked, start=0, notice="", form=None):
    form = form or {}
    options = "".join(f'<option value="{n}"{" selected" if n == form.get("to") else ""}>{n}, {KIND.get(kinds.get(n, kind), "юнит")}</option>'
                      for n, kind in who.items() if n != post.OWNER)
    write = "<p>Письма сейчас остановлены.</p>" if stopped else "<p>Писать пока некому: в городе нет других участников.</p>" if not options else f"""
<p>Если у юнита есть модель, текст письма уйдёт и в сервис этой модели. Секреты сюда не пишите.</p>
<form method="post" action="/post"><label for="to">Кому</label><select id="to" name="to">{options}</select>
<label for="text">Письмо, до {post.TEXT} знаков</label><textarea id="text" name="text" rows="5" maxlength="{post.TEXT}" required>
{e(form.get("text", ""))}</textarea><button>Отправить письмо</button></form>"""
    stops = "".join(f"<li>{e(n)}{button('/post', f'Снова получать от {n}', yes=n)}</li>" for n in blocked)
    return page("Личные письма", f"""<p><a href="/#now">Назад в город</a></p>
<p>Здесь вся личная переписка города, и ваша, и чужая. Каждому участнику над полем письма сказано, что хозяин города её читает.</p>
<p>Это не задания и не просьбы. Письмо никому не даёт прав, в событиях города его нет.</p>
<h2>Написать</h2>{write}
<h2 id="list">Письма</h2><ul>{"".join(line(r, blocked) for r in rows) or "<li>Писем нет.</li>"}</ul>
{f'<p><a href="/post?from={following}#list">Письма старше</a></p>' if following else ""}{'<p><a href="/post#list">К новым письмам</a></p>' if start else ""}
{f"<h2>От кого вы не получаете писем</h2><ul>{stops}</ul>" if stops else ""}
<h2>Порядок</h2><p>Прочитанное письмо удаляется через 30 дней, остальные через 90. Если письмо убрали обе стороны, оно удаляется сразу.</p>
{button("/post", "Снова разрешить личные письма", stop=0) if stopped else button("/post", "Остановить личные письма в городе", stop=1)}""", notice)
