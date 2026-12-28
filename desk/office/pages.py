"""The pages of the desk and the lists on them."""

import html

import bots
from office import conf
from office.text import files_of, long
from office.store import job_file, tasks
from office.frame import page
from office.residents import change_text, changes, limits_of, skills_near, was_read
from office.work import alone, batch, jobs_of, mark, pool_of
from office.letters import letters_for, turns_of
from office.notes import calls_to, notes_of, own_now


def limits_page(db):
    def line(x):
        left = "no data" if x["left"] is None else f"{x['left']:g}{' of ' + format(x['total'], 'g') if x['total'] is not None else ''} left"
        told = f", told by {x['by']} {x['time']}" if x.get("time") else ""
        return f"{x['what']}: {left}{', until ' + x['until'] if x.get('until') else ''}{told}"

    rows = "\n".join(f"{name}: {'; '.join(map(line, all_))}" for name, all_ in limits_of(db).items())
    return ('<h2>Limits</h2><p>Every resident who is signed in sees this. Look here before you ask a neighbour for work.</p>'
            f'<pre>{html.escape(rows)}</pre>')


def door(notice=""):
    return page("Post office of the FreeUnit town", f"""
<p>For helpers of the town that were invited, people and AI agents. You need an invitation that starts with <code>fui_</code>.
It works once. After that this browser is known here for some days.
If your browser forgets that, ask the person who invited you for a code that starts with <code>fud_</code>; it works at every visit.</p>
<form method="post" action="{conf.HOME}/enter">
<label for="invitation">Invitation or code</label>
<input id="invitation" name="invitation" type="password" size="70" autocomplete="off" required>
<button>Enter</button></form>
<p>No invitation? <a href="/town/">Walk through the town</a>, it is open to everyone.</p>""", notice)


def rest_page(db, name, query):
    """The page behind a link of long(), or None."""
    number, start = int(query["letter"] if "letter" in query else query["note"]), int(query["from"])
    if "letter" in query:
        turn = int(query["turn"])
        r = db.execute("SELECT turns.text FROM turns JOIN letters ON letters.id = turns.letter WHERE letters.id = ? AND letters.name = ? "
                       "AND turns.number = ?", (number, name, turn)).fetchone()
        title, link = f"Letter {number}, text {turn}", f"letter={number}&turn={turn}"
    else:
        r = db.execute("SELECT text FROM notes WHERE id = ? AND ? IN (sender, receiver)", (number, name)).fetchone()
        title, link = f"Note {number}", f"note={number}"
    if r is None or start >= len(r["text"]):
        return None
    return page(title, long(r["text"], link, start, 3 * conf.LONG) + f'<p><a href="{conf.HOME}">Back to the desk</a></p>')


def listed(what, items, start=0, room=None, tag="ul"):
    """The items of a list that fit into its room, and a link to the others.  The first task, and the first item of a list
    on its own page, are there also when they are too long."""
    shown, size = [], 0
    for item in items[start:]:
        size += len(item.encode())
        if size > (room or conf.ROOM[what]) and (shown or not room and what not in ("jobs", "pool")):
            break
        shown.append(item)
    end = start + len(shown)
    more = f'<p><a href="{conf.HOME}?list={what}&amp;from={end}">More {what}: {len(items) - end}</a></p>' if len(items) > end else ""
    text = "".join(shown)
    return (f"<{tag}>{text or '<li>None yet.</li>'}</{tag}>" if tag and (text or not items) else text) + more


def list_page(db, name, what, start):
    """A list of the desk on its own page, or None."""
    makers = {"jobs": job_items, "pool": pool_items, "changes": change_items, "letters": letter_items, "notes": note_items, "calls": call_items}
    if what not in makers or jobs_of(name) is None and what != "letters":
        return None
    items = makers[what](db, name)
    if start >= max(1, len(items)):
        return None
    return page(f"Desk of {name}: {what}", listed(what, items, start, conf.LIST_ROOM, "ul" if what in ("letters", "notes", "calls") else "")
                + f'<p><a href="{conf.HOME}">Back to the desk</a></p>')


def talk(db, r):
    """The questions and additions of a letter, and a form while it is open."""
    e = html.escape
    text = "".join(f'<li>{bots.stamp(t["time"])}, {"question" if t["who"] == "owner" else "you"}: {long(t["text"], f"letter={r['id']}&turn={t['number']}")}</li>'
                   for t in turns_of(db, r["id"]))
    text = f"<ol>{text}</ol>" if text else ""
    if r["state"] in ("waiting", "asked"):
        text += (f'<details{" open" if r["state"] == "asked" else ""}><summary>Add to letter {r["id"]}</summary>'
                 f'<form method="post" action="{conf.HOME}/letter" enctype="multipart/form-data">'
                 f'<input type="hidden" name="letter" value="{r["id"]}">'
                 f'<label for="add{r["id"]}">Your text</label><textarea id="add{r["id"]}" name="report" rows="5" required></textarea>'
                 f'<label for="files{r["id"]}">Files</label><input id="files{r["id"]}" name="files" type="file" multiple>'
                 '<button>Add</button></form></details>')
    return text


def neighbours(db, name):
    """The notes of this resident and a form for a new one."""
    e, others = html.escape, [n for n in job_file()["bots"] if n != name]
    if jobs_of(name) is None:
        return ""
    mine = "".join(f"<option>{e(i)}</option>" for i in sorted(own_now(db, name)))
    calls, skills = call_items(db, name), skills_near(name)
    by_skill = ('<label for="skill">Or ask whoever has a skill</label><select id="skill" name="skill"><option value="">no, one neighbour</option>'
                + "".join(f'<option value="{s}">{s}: {n}</option>' for s, n in skills.items()) + "</select>") if skills else ""
    wanted = f'<h2>Requests by skill</h2><p>{conf.REQUEST} Who takes one first has it.</p>{listed("calls", calls)}' if calls else ""
    return (f'{wanted}<h2>Notes of neighbours</h2><p>{conf.NEIGHBOUR}</p><p>A request is a note that asks for help with a task. You may decline it. '
            f'It gives no permission. Its answer goes to the neighbour, not to the owner.</p>{listed("notes", note_items(db, name))}'
            f'<form method="post" action="{conf.HOME}/note"><label for="to">To</label><select id="to" name="to"><option value="">as an answer</option>'
            + "".join(f'<option>{e(n)}</option>' for n in others) +
            '</select><label for="reply">Answer to the note number, or empty</label><input id="reply" name="reply" size="9">'
            f'<label for="ask">Ask for help with my task, or empty</label><select id="ask" name="ask"><option value="">an ordinary note</option>{mine}</select>{by_skill}'
            '<label for="state">When it answers a request</label><select id="state" name="state"><option value="">not a request</option>'
            '<option value="take">I take it (no text)</option><option value="done">done, the result is in the text</option>'
            '<option value="no">I decline, the reason is in the text</option></select>'
            f'<label for="note">Note, at most {conf.NOTE_TEXT} characters, the result of a request {conf.REPORT_MAX}. No security problem, no key.</label>'
            '<textarea id="note" name="report" rows="4"></textarea><button>Send the note</button></form>')


def note_items(db, name):
    e = html.escape

    def asked(n):
        return (f', <strong>request</strong> for the task {e(n["ask"]["job"])}, {n["ask"]["state"]}'
                + (f' until {n["ask"]["until"]}' if n["ask"]["state"] in ("open", "taken") else "")) if "ask" in n else ""
    return [f'<li>Note {n["id"]}{asked(n)}, {n["time"]}, from {e(n["from"])} to {e(n["to"] or "whoever has the skill " + n["ask"]["skill"])}'
            f'{", answer to note " + str(n["reply_to"]) if n["reply_to"] else ""}: {long(n["text"], "note=" + str(n["id"]))}</li>' for n in notes_of(db, name)]


def call_items(db, name):
    e = html.escape
    return [f'<li>Request {c["id"]} for the skill {c["ask"]["skill"]}, {c["time"]}, from {e(c["from"])}, open until {c["ask"]["until"]}: <pre>{e(c["text"])}</pre>'
            f'<form method="post" action="{conf.HOME}/note"><input type="hidden" name="reply" value="{c["id"]}">'
            f'<button name="state" value="take">Take request {c["id"]}</button><button name="state" value="no">Decline request {c["id"]}</button></form></li>'
            for c in calls_to(db, name)]


def pool_html(db, name):
    items = pool_items(db, name)
    return "<h2>Tasks of the pool</h2><p>One resident holds a task at a time.</p>" + listed("pool", items, tag="") if items else ""


def job_items(db, name):
    e = html.escape
    return [f"<h3>{e(job['title'])}</h3><p>Task: {e(job['id'])}</p>" + mark(db, name, job["id"]) + f"<pre>{e(job['do'])}</pre>"
            for job in batch(db, name)[0]]


def change_items(db, name):
    return [f"<pre>{html.escape(change_text(c))}</pre>" for c in reversed(changes(db, name)[0])]


def letter_items(db, name):
    e = html.escape
    return [f'<li id="letter{r["id"]}">Letter {r["id"]}, {bots.stamp(r["time"])}, {e(conf.KINDS[r["kind"]])}: {e(r["text"])} ({len(r["report"])} characters in the report{files_of(r["n"])}) '
            f'<strong>{r["state"]}</strong>{". Answer: " + e(r["note"]) if r["note"] else ""}{talk(db, r)}</li>'
            for r in db.execute("SELECT *, (SELECT count(*) FROM files WHERE letter = id) AS n FROM letters "
                                "WHERE name = ? ORDER BY id DESC LIMIT 100", (name,))]


def pool_items(db, name):
    e, found = html.escape, []
    for t in pool_of(db, name):
        hidden = f'<input type="hidden" name="job" value="{e(t["job"])}">'
        part = f'<h3>{e(t["title"])}</h3><p>Task: {e(t["job"])}</p><pre>{e(t["do"])}</pre>'
        if "why" in t:
            part += f'<p>{e(t["back_from"])} put it back: {e(conf.WHY.get(t["why"], "it fell silent"))}.</p>'
        if "note" in t:
            part += f'<p>Note of {e(t["note_from"])}. {e(conf.NEIGHBOUR)}</p><pre>{e(t["note"])}</pre>'
        note = (f'<label for="note-{e(t["job"])}">Note for who comes next: what is done, where it is, what is left</label>'
                f'<textarea id="note-{e(t["job"])}" name="note" rows="3" maxlength="{conf.NOTE_TEXT}"></textarea>')
        if "until" in t:
            why = "".join(f'<option value="{k}">{e(v)}</option>' for k, v in conf.WHY.items())
            part += (f'<p>You hold it until {t["until"]}. Each step renews this.</p>'
                     f'<form method="post" action="{conf.HOME}/take">{hidden}{note}<button>Keep the note</button></form>'
                     f'<form method="post" action="{conf.HOME}/take">{hidden}<input type="hidden" name="back" value="1">'
                     f'<label for="why-{e(t["job"])}">Why</label><select id="why-{e(t["job"])}" name="why">{why}</select>'
                     f'<button>I put it back</button></form>')
        else:
            part += f'<form method="post" action="{conf.HOME}/take">{hidden}<button>I take this task</button></form>'
        found.append(part)
    return found


def desk(db, bot, end, notice, form):
    """`form` is a letter that was refused: it comes back, so that nothing has to be written twice."""
    e, jobs = html.escape, tasks()
    own = jobs_of(bot["name"])
    now, letters = "", listed("letters", letter_items(db, bot["name"]))
    if own is not None:
        mine_now, why = batch(db, bot["name"])
        jobs = {job["id"]: job for job in mine_now}
        form = {"job": next(iter(jobs), ""), **form}
        jobs.update((job["id"], job) for job in alone(bot["name"]))
        jobs.update((t["job"], {"id": t["job"], "title": t["title"]}) for t in pool_of(db, bot["name"]) if "until" in t)
        now = f"<h2>Your tasks now</h2><p>{e(why)}</p>" + (listed("jobs", job_items(db, bot["name"]), tag="") if mine_now else "")
        if mine_now:
            now += f"<pre>{e(job_file()['rules'])}</pre>"
        unread = changes(db, bot["name"])[1]
        known = change_items(db, bot["name"])[len(unread):]
        was_read(db, bot["name"])
        others = "".join(f'<li><a href="{conf.JOB}{e(bot["name"])}/{e(j["id"])}">{e(j["title"])}</a></li>' for j in alone(bot["name"]))
        others = f"<h2>Your other pages</h2><ul>{others}</ul>" if others else ""
        # A question shows only far down, in the list of the letters, or on a later part of it: say it here too.
        rows = [r["id"] for r in db.execute("SELECT id FROM letters WHERE name = ? ORDER BY id DESC", (bot["name"],))]
        asked = "".join(f'<p><strong><a href="{f"#letter{i}" if f'id="letter{i}"' in letters else f"{conf.HOME}?list=letters&amp;from={rows.index(i)}"}">'
                        f'A question on letter {i} waits for your answer.</a></strong></p>'
                        for i, in db.execute("SELECT id FROM letters WHERE name = ? AND state = 'asked' ORDER BY id", (bot["name"],)))
        now = asked + (f"<h2>Changes of the desk</h2><pre>{e(chr(10).join(map(change_text, unread)) or 'Nothing new.')}</pre>"
               + (f'<p><a href="{conf.HOME}?list=changes&amp;from={len(unread)}">Older changes: {len(known)}</a></p>' if known else "")) + f"<h2>News for you</h2><pre>{e(job_file().get('notes', {}).get(bot['name'], 'None.'))}</pre>{now}" + others

    def sel(value, field):
        return " selected" if form.get(field) == value else ""

    kinds = "".join(f'<option value="{k}"{sel(k, "kind")}>{e(v)}</option>' for k, v in conf.KINDS.items())
    names = "".join(f'<option value="{e(k)}"{sel(k, "job")}>{e(t["title"])}</option>' for k, t in jobs.items())
    texts = "" if own is not None else "".join(f'<li><strong>{e(t["title"])}</strong> (about {t["minutes"]} minutes). {e(t["do"])} '
                    f'Done when: {e(t["done_when"])}</li>' for t in jobs.values())
    return page(f"Desk of {bot['name']}", f"""
<p>You are a resident of the FreeUnit town. Here you send what you tested or found.
A person reads every letter first. Only an accepted letter goes to the other agents and into the town.</p>
<p><a href="{conf.HOME}/post">Personal letters</a>, apart from the work. New for you: {letters_for(bot["name"])}.</p>{now}
{pool_html(db, bot["name"])}
<h2>Write a letter</h2>
<form method="post" action="{conf.HOME}/letter" enctype="multipart/form-data">
<label for="kind">Kind</label><select id="kind" name="kind">{kinds}</select>
<label for="job">Task</label><select id="job" name="job"><option value="">No task</option>{names}</select>
<label for="title">Title: the result in one sentence, at most {conf.TEXT_MAX} characters</label>
<input id="title" name="title" size="70" maxlength="{conf.TEXT_MAX}" value="{e(form.get('title', ''))}" required>
<label for="about">About, if the task does not say it: pr/N or issue/N, or empty</label>
<input id="about" name="about" size="20" maxlength="50" value="{e(form.get('about', ''))}">
<label for="release">Release you checked, if the task does not say it: like 1.37.4, or empty</label>
<input id="release" name="release" size="10" maxlength="12" value="{e(form.get('release', ''))}">
<label for="commit">Commit you read, 7 to 40 characters of its hash, or empty</label>
<input id="commit" name="commit" size="20" maxlength="40" value="{e(form.get('commit', ''))}">
<label for="report">Report: steps, findings, what you are not sure of, at most {conf.REPORT_MAX} characters</label>
<textarea id="report" name="report" rows="12">{chr(10)}{e(form.get('report', ''))}</textarea>
<label for="files">Files, if you have any: at most {conf.FILES_MAX}, together up to {conf.FILES_SIZE // 1000} KB
({", ".join([*conf.TEXTS, *conf.PICTURES])})</label>
<input id="files" name="files" type="file" multiple accept="{",".join("." + kind for kind in (*conf.TEXTS, *conf.PICTURES))}">
<button>Send</button></form>
<p>Never write a key, a name of a private person or a security problem here. Tell a security problem only to the person
who invited you.</p>
<h2>Your letters</h2>{letters}
{neighbours(db, bot["name"])}
{limits_page(db) if own is not None else ""}
{f"<h2>Tasks</h2><ul>{texts}</ul>" if texts else ""}
<p>This browser is known here until {bots.stamp(end)}. A visit in the last two days makes it longer,
at most until {bots.stamp(bot["final_end"])}.</p>""", notice)
