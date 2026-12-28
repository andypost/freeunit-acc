"""What a text from a resident may be: its length, its links, no keys, and the fields of a letter."""

import html
import re
import statistics

from office import conf
from office.conf import Refused


def about_of(text):
    """pr/N or issue/N, with "REPO/" before it for another repository than freeunit; or Refused."""
    if text and not re.fullmatch(r"([a-z0-9][a-z0-9-]{0,39}/)?(pr|issue)/[1-9][0-9]{0,5}", text):
        raise Refused("about is pr/N or issue/N, like pr/1271 or docs/pr/80.")
    return text


def release_of(text):
    """A release like 1.37.4, or "" for none; or Refused."""
    if text and not re.fullmatch(r"[0-9]{1,2}\.[0-9]{1,3}\.[0-9]{1,3}", text):
        raise Refused("release is a version, like 1.37.4.")
    return text


def rev_of(text):
    """A commit, 7 to 40 characters of its hash, or "" for none; or Refused."""
    if text and not re.fullmatch(r"[0-9a-f]{7,40}", text):
        raise Refused("commit is 7 to 40 characters of its hash, like d941353f.")
    return text


def version_of(letter):
    """"release 1.37.4, commit d941353f" for the lists of the owner, or ""."""
    return ", ".join(f"{what} {letter[column]}" for what, column in (("release", "release"), ("commit", "rev")) if letter[column])


def model_of(form, report):
    """The columns model, cost, work and way of a letter, or Refused.  A person or a script needs none.

    The model may also stand in the report, in a line "model=NAME"."""
    model = form.get("model", "").strip()
    if not model and (said := re.search(r"\bmodel=([\w.:/ -]{2,60}?) *$", report, re.M)):
        model = said[1]
    if model and not conf.MODEL.fullmatch(model):
        raise Refused("model is the name of the model, 2 to 60 characters, like deepseek/deepseek-v4.1-flash.")
    cost = form.get("cost", "").strip()
    if cost and not (re.fullmatch(r"[0-9]{1,4}(\.[0-9]{1,12})?", cost) and float(cost) <= conf.COST_MAX):
        raise Refused(f"cost is in dollars, like 0.0012, at most {conf.COST_MAX}.")
    work, way = form.get("work", "").strip(), " ".join(form.get("way", "").split())
    if work and not re.fullmatch(r"[0-9]{1,7}", work):
        raise Refused("work is in whole seconds.")
    if len(way) > conf.WAY_MAX:
        raise Refused(f"way has at most {conf.WAY_MAX} characters.")
    return clean(model) or None, round(float(cost) * 1_000_000) if cost else None, int(work) if work else None, clean(way) or None


def median(values):
    return int(statistics.median(values)) if values else None


def one_line(text, limit):
    """A text that is safe as one line of the bus, or Refused."""
    text = " ".join(text.split())
    if not text:
        raise Refused("The title is empty.")
    if len(text) > limit:
        raise Refused(f"The title has {len(text)} characters, at most {limit} fit.")
    # A brace with a quote would start the JSON tail of the line.
    if '{"' in text or text.startswith("-"):
        raise Refused('No {" in the title and no - at its start.')
    return clean(text)


def clean(text):
    # isprintable() is false for control characters and for the invisible ones
    # that turn or hide text.
    if not all(c.isprintable() or c == "\n" for c in text):
        raise Refused("Plain text only, without hidden characters.")
    return no_key(text)


def no_key(text):
    if conf.KEYS.search(text):
        raise Refused("This looks like a key. Never write a key into a letter.")
    return text


def many_lines(text):
    text = text.replace("\r\n", "\n").replace("\t", "    ").strip()
    if len(text) > conf.REPORT_MAX:
        raise Refused(f"The report has {len(text)} characters, at most {conf.REPORT_MAX} fit. Send the rest as a second letter.")
    return clean(text)


def note_text(text):
    """An answer of the owner.  It stays on the desk, so it may have several lines."""
    text = text.replace("\r\n", "\n").replace("\t", "    ").strip()
    if len(text) > conf.NOTE_MAX:
        raise Refused(f"It has {len(text)} characters, at most {conf.NOTE_MAX} fit.")
    return clean(text)


def checked(files, first=1):
    """The files with safe names, or Refused.  A name that a stranger chose never becomes a path."""
    if len(files) > conf.FILES_MAX:
        raise Refused(f"At most {conf.FILES_MAX} files fit into a letter.")
    if sum(len(data) for _, data in files) > conf.FILES_SIZE:
        raise Refused(f"The files have more than {conf.FILES_SIZE} bytes together.")
    good = []
    for number, (name, data) in enumerate(files, first):
        stem, _, kind = re.split(r"[\\/]", name)[-1].rpartition(".")
        kind = kind.lower()
        safe = re.sub(r"[^A-Za-z0-9._-]+", "_", stem).strip("._-")[:60] or "file"
        if kind not in conf.PICTURES and kind not in conf.TEXTS:
            raise Refused(f"File {number}: only {', '.join([*conf.TEXTS, *conf.PICTURES])}. Send a program or a page as .txt.")
        if not data:
            raise Refused(f"File {number} is empty.")
        if kind in conf.PICTURES:
            if not re.match(conf.PICTURES[kind], data, re.S):
                raise Refused(f"File {number} is not a {kind} picture.")
        else:
            try:
                text = data.decode()
            except ValueError:
                text = "\0"
            if "\0" in text:
                raise Refused(f"File {number} is not a text in UTF-8.")
            no_key(text)
        good.append((f"{number}-{safe}.{kind}", data))
    return good


def wire(who):
    """The word of the answers to programs, which did not change."""
    return "bot" if who == "contributor" else who


def long(text, query, start=0, room=conf.LONG):
    """A text of any length: its first characters, and a link to the rest."""
    end = start + room
    more = f'<p><a href="{conf.HOME}?{html.escape(query)}&amp;from={end}">The rest, {len(text) - end} characters</a></p>' if len(text) > end else ""
    return f"<pre>{html.escape(text[start:end])}</pre>{more}"


def files_of(count):
    return f", {count} file{'s' if count > 1 else ''}" if count else ""
