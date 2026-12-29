#!/usr/bin/env python3
"""Thinks for a bot with a free open model and the player's own key.

  think.py SERVICE < task > report          SERVICE is groq or openrouter

bot.py runs it like any other command.  The key is a file of the player, outside the town and outside any
repository; it goes only into the header of a request to its own service.  No message of this program holds the
key or words of the service, which could repeat it.

It never pays.  The models are a fixed list of free ones; OpenRouter is told a highest price of zero, and an
answer of Groq that shows a paid plan ends the work.  When the free limit is used up, it ends with the status
LATER and prints {"until": time, "why": "limit" or "access", "text": words for the player, "file": the key}.
"""

import http.client
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

LATER = 75                                          # EX_TEMPFAIL
LOCAL = ("127.0.0.1", "localhost", "::1")
FREE_A_DAY = 1000                                   # a plan of Groq with more requests a day than this is a paid one
BUSY, HOUR, DAY = 120, 3600, 86400
ANSWER_MAX = 1_000_000
CHECKED = "27.12.2026"
SERVICES = {                                        # the first one is the default
    "groq": {
        "title": "Groq", "url": "https://api.groq.com/openai/v1", "keys": "https://console.groq.com/keys", "key": r"gsk_\w{16,200}",
        "models": ("openai/gpt-oss-120b", "qwen/qwen3.8-27b", "openai/gpt-oss-20b"),
        "tokens": 4000, "more": {},                 # the free plan has 8000 tokens a minute, the question included
        "facts": ("Банковская карта не нужна. Не привязывайте её: с картой запросы станут платными.",
                  "Бесплатно до 100 запросов в сутки на каждую из трёх моделей. Одно задание это обычно один запрос.",
                  "Текст задания увидит Groq. По договору он не учит модели на ваших запросах.",
                  "По договору сервиса вам должно быть не меньше 18 лет. Работает он не во всех странах."),
        "rules": "https://console.groq.com/docs/legal/services-agreement"},
    "openrouter": {
        "title": "OpenRouter", "url": "https://openrouter.ai/api/v1", "keys": "https://openrouter.ai/settings/keys", "key": r"sk-or-[\w-]{16,200}",
        # The free models that keep no requests were busy or silent on 27.12.2026; these answered in Russian in 6 to 21 seconds.
        "models": ("prime-intellect/intellect-4:free", "nvidia/nemotron-3.5-super-vl:free", "nvidia/nemotron-3.5-lightning:free", "z-ai/glm-5.3:free"),
        "tokens": 8000, "more": {"provider": {"data_collection": "allow", "max_price": {"prompt": 0, "completion": 0}}},
        "facts": ("Ваши запросы могут сохранить и учить на них модели. Давайте такому юниту только задания, которые не жалко показать всем.",
                  "Текст задания увидят OpenRouter и компания, у которой работает модель.",
                  "Банковская карта не нужна. Бесплатно 50 запросов в сутки, одно задание это обычно один запрос.",
                  "По правилам сервиса вам должно быть не меньше 18 лет. Работает он не во всех странах."),
        "rules": "https://openrouter.ai/terms"},
}


class Later(Exception):
    """Not now.  The text is for the player and says what the bot waits for."""

    def __init__(self, why, until, text):
        super().__init__(text)
        self.why, self.until = why, until


class Refused(Exception):
    """The text is for the player."""


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None                                 # the key goes to no other address


# ---------- the key ----------

def key_file(service):
    folder = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    return os.path.join(folder, "freeunit-town", "keys", service)


def key_of(service):
    try:
        with open(key_file(service), encoding="ascii") as f:
            return f.read().strip()
    except (OSError, ValueError):
        return ""


def keep(service, key):
    path = key_file(service)
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    os.chmod(os.path.dirname(path), 0o700)
    forget(service, ".new")
    with os.fdopen(os.open(path + ".new", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="ascii") as f:
        f.write(key + "\n")
    os.replace(path + ".new", path)


def forget(service, tail=""):
    try:
        os.remove(key_file(service) + tail)
    except FileNotFoundError:
        pass


# ---------- the service ----------

def body_of(answer, end):
    """The body.  The time limit of urllib starts again with every byte, and a busy service sends spaces for minutes."""
    body = b""
    while part := answer.read1(65536):
        body += part
        if time.monotonic() > end or len(body) > ANSWER_MAX:
            raise TimeoutError
    return body


def call(service, key, path, form=None, seconds=90):
    """(status, headers, answer).  FU_THINK_URL is a stand-in for the tests, only on this computer."""
    url = os.environ.get("FU_THINK_URL") or SERVICES[service]["url"]
    parts = urllib.parse.urlsplit(url)
    local = parts.hostname in LOCAL
    if not local and url != SERVICES[service]["url"]:
        raise Refused("FU_THINK_URL может вести только на этот компьютер.")
    opener = urllib.request.build_opener(NoRedirect, *([urllib.request.ProxyHandler({})] if local else []))
    request = urllib.request.Request(url + path, None if form is None else json.dumps(form).encode(),
                                     {"Authorization": "Bearer " + key, "Content-Type": "application/json", "User-Agent": "freeunit-town"})
    end = time.monotonic() + seconds
    try:
        with opener.open(request, timeout=seconds) as answer:
            status, headers, body = answer.status, answer.headers, body_of(answer, end)
    except urllib.error.HTTPError as answer:
        with answer:
            status, headers, body = answer.code, answer.headers, body_of(answer, end)
    try:
        found = json.loads(body)
    except ValueError:
        found = {}
    return status, headers, found if isinstance(found, dict) else {}


def chat(service, key, model, text, tokens=0, seconds=90):
    return call(service, key, "/chat/completions", {"model": model, "messages": [{"role": "user", "content": text}],
                                                    "max_tokens": tokens or SERVICES[service]["tokens"], **SERVICES[service]["more"]}, seconds)


def number(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def left_today(answer):
    """(left, limit) of the free requests of OpenRouter, or None."""
    data = answer.get("data")
    day = data.get("free_model_daily_requests") if isinstance(data, dict) else None
    if not isinstance(day, dict) or not isinstance(day.get("remaining"), int) or not isinstance(day.get("limit"), int):
        return None
    return max(0, day["remaining"]), day["limit"]


def midnight():
    """The free day of OpenRouter ends at 0:00 UTC."""
    return (int(time.time()) // DAY + 1) * DAY


def clock(at):
    """A time of this computer: в 15:40, or завтра в 01:00."""
    days = (time.mktime(time.localtime(at)[:3] + (12, 0, 0, 0, 0, -1)) - time.mktime(time.localtime()[:3] + (12, 0, 0, 0, 0, -1))) / DAY
    return ("завтра в " if round(days) == 1 else time.strftime("%d.%m в ", time.localtime(at)) if days > 1 else "в ") + time.strftime("%H:%M", time.localtime(at))


def limit(until):
    return Later("limit", until, f"бесплатный лимит кончился. Продолжу сам {clock(until)}. Платить не нужно, на платную модель не перехожу.")


def access(text):
    return Later("access", time.time() + DAY, text)


def paid(service, headers, answer):
    """Whether this answer was, or could be, paid for.  A Groq that does not say its limit is not trusted."""
    if service == "groq":
        a_day = number(headers.get("x-ratelimit-limit-requests"))
        return a_day is None or a_day > FREE_A_DAY
    usage = answer.get("usage")
    return bool(isinstance(usage, dict) and number(usage.get("cost")))


def limited(service, key, headers, answer):
    """When to try again after a 429, and whether that holds for every model of the service."""
    wait = number(headers.get("Retry-After"))
    if service == "groq":
        return time.time() + min(max(wait or BUSY, 5), DAY), False
    error = answer.get("error")
    data = error.get("metadata") if isinstance(error, dict) else None
    if isinstance(data, dict) and (data.get("provider_name") or str(data.get("limit_source")).startswith("upstream")):
        return time.time() + min(max(wait or 0, BUSY), HOUR), False      # only this model is busy
    day = left_today(call(service, key, "/key", seconds=20)[2])
    if day and day[0] == 0:
        return midnight(), True
    reset = (number(headers.get("X-RateLimit-Reset")) or 0) / 1000
    return (min(reset, time.time() + DAY) if reset > time.time() else time.time() + 60), True


def ask(service, key, text):
    """(answer, model) of the first free model that gives one, or Later or Refused."""
    title = SERVICES[service]["title"]
    if not key:
        raise access(f"нет ключа {title}. Вставьте его на странице «Бесплатная модель».")
    full, busy, gone = [], False, 0
    for model in SERVICES[service]["models"]:
        try:
            status, headers, answer = chat(service, key, model, text)
        except (OSError, http.client.HTTPException):
            busy = True                             # no connection, or no answer in time
            continue
        if status == 200:
            if paid(service, headers, answer):
                raise access(f"{title} считает этот ключ платным. Я остановился, чтобы не тратить деньги. Нужен ключ без карты.")
            try:
                report, ended = answer["choices"][0]["message"]["content"], answer["choices"][0]["finish_reason"] == "stop"
            except (KeyError, IndexError, TypeError):
                report, ended = "", True
            if ended and isinstance(report, str) and report.strip():
                return report, model
            busy = busy or ended                    # an answer that was cut is not a report, another try gives the same
        elif status in (401, 403):
            raise access(f"{title} не принял ключ. Вставьте новый на странице «Бесплатная модель».")
        elif status == 402:
            raise access(f"{title} просит оплату. Платить я не буду. Проверьте счёт или вставьте другой ключ.")
        elif status == 429:
            until, everywhere = limited(service, key, headers, answer)
            if everywhere:
                raise limit(until)
            if service == "groq":
                full.append(until)
            else:
                busy = True
        elif status == 404:
            gone += 1
        elif status not in (400, 413):
            busy = True
    if busy:
        until = time.time() + BUSY
        raise Later("limit", until, f"бесплатные модели {title} сейчас заняты. Попробую снова {clock(until)}.")
    if full:
        raise limit(min(full))
    if gone == len(SERVICES[service]["models"]):
        raise access(f"{title} не даёт бесплатных моделей из моего списка. Проверьте настройки приватности на его сайте или выберите другой сервис.")
    raise Refused("сервис не взял это задание, возможно, оно слишком большое для бесплатной модели")


def check(service, key):
    """Whether the key works, in words for the player.  Refused: it does not, and it is not kept."""
    about = SERVICES[service]
    if not re.fullmatch(about["key"], key):
        raise Refused(f"Это не похоже на ключ {about['title']}. Скопируйте его целиком, без пробелов.")
    try:
        if service == "openrouter":
            status, headers, answer = call(service, key, "/key", seconds=20)
        else:                                       # one short request: only an answer tells the plan
            status, headers, answer = chat(service, key, about["models"][-1], "Скажи: да", 50, 30)
    except (OSError, http.client.HTTPException):
        raise Refused(f"Нет связи с {about['title']}. Ключ не сохранён, попробуйте ещё раз.") from None
    if status in (401, 403):
        raise Refused(f"{about['title']} не принял ключ. Проверьте, что он скопирован целиком, или создайте новый.")
    if service == "groq" and status == 429:
        return "Ключ подходит, но бесплатный лимит сейчас исчерпан. Юнит подождёт и начнёт сам."
    if status != 200:
        raise Refused(f"{about['title']} сейчас не отвечает как надо (код {status}). Ключ не сохранён, попробуйте позже.")
    if service == "groq":
        if paid(service, headers, answer):
            raise Refused("Похоже, это ключ платного тарифа. Город его не сохранил, чтобы не тратить ваши деньги.")
        return "Ключ работает, тариф бесплатный."
    day = left_today(answer)
    if day is None:
        return "Ключ работает."
    if not day[0]:
        return f"Ключ работает, но бесплатные запросы на сегодня кончились. Юнит начнёт сам {clock(midnight())}."
    return f"Ключ работает. Бесплатных запросов на сегодня осталось {day[0]} из {day[1]}."


def main(args):
    tell = args[1:] == ["--json"]                   # bot.py asks for the name of the model too
    if not args or args[0] not in SERVICES or (args[1:] and not tell):
        sys.exit("think: name one service: " + ", ".join(SERVICES))
    service = args[0]
    try:
        report, model = ask(service, key_of(service), sys.stdin.read())
        print(json.dumps({"report": report, "model": model}, ensure_ascii=False) if tell else report)
    except Later as why:
        print(json.dumps({"until": int(why.until), "why": why.why, "text": str(why), "file": key_file(service)}, ensure_ascii=False))
        sys.exit(LATER)
    except Refused as why:
        sys.exit(f"think: {why}")


if __name__ == "__main__":
    main(sys.argv[1:])
