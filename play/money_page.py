"""What the paid models of the units cost today, and the limit of a day: the rules are in ../desk/spend.py."""

import html

from duel import cents
from reputation import money
from screen import page

e = html.escape


def over(found):
    """One sentence when units had to stop for the day, else "".  found: spend.known()."""
    if not found["refused"]:
        return ""
    limit = cents(found["limit"] / 10_000)
    if found["spent"] - found["held"] >= found["limit"]:
        return f"Дневной предел на платные модели, {limit}, исчерпан: юниты с ними продолжат завтра."
    return f"До конца дня ждут юниты, чей ответ не помещается в дневной предел, {limit}: {', '.join(found['refused'])}."


def line(name, n):
    unknown = f", без известной цены: {n['unknown']}, посчитаны по ожидаемой" if n["unknown"] else ""
    return f"<li><strong>{e(name)}</strong>: {money(n['spent'])}, ответов: {n['answers']}{unknown}</li>"


def spending(found, notice="", form=None):
    limit = f"{found['limit'] / 10_000:g}".replace(".", ",")
    stop = over(found)
    return page("Расходы на модели", f"""<p><a href="/#now">Назад в город</a></p>
{f"<p><strong>{e(stop)}</strong></p>" if stop else ""}
<p>Сегодня потрачено: {money(found["spent"] - found["held"])}. Занято ответами, которых ещё ждут: {money(found["held"])}. Предел на день: {cents(found["limit"] / 10_000)}.</p>
<form method="post" action="/money"><label for="cents">Предел на день для всех юнитов вместе, в центах</label>
<input id="cents" name="cents" required maxlength="7" inputmode="decimal" autocomplete="off" value="{e((form or {}).get("cents", limit)[:7])}"><button>Поменять предел</button></form>
<h2>Кто сколько</h2><ul>{"".join(line(name, n) for name, n in list(found["units"].items())[:40]) or "<li>Сегодня моделей не спрашивали.</li>"}</ul>
<h2>Порядок</h2>
<p>Перед каждым вопросом к модели юнит просит у города место под ожидаемую цену. Если она не помещается в предел, модель не спрашивают.</p>
<p>Цену называет программа модели. Ответ может выйти дороже ожидаемого, поэтому предел можно немного превысить. Если вы платите за подписку, а не за каждый ответ, это счёт по прейскуранту, а не ваши деньги.</p>
<p>0 оставляет работать только бесплатные модели. У <a href="/duels">дуэлей</a> свой предел. День считается по часам этого компьютера.</p>""", notice)
