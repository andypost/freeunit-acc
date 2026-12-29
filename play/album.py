"""The page of the owner: a photo album or a story, made without a model and without the internet.

Everything is in the folder `page` of the town: page.json with the versions, and photos/ID.jpg.  A photo never
changes, so a version is only a list of them, and going back is a step in the list of versions.

The browser makes a photo smaller and writes it anew (album.js).  clean() below does not rely on that: of a JPEG it
keeps only what is needed to draw it, so the place, the time and the camera do not get here in any case.
"""

import base64
import html
import json
import os
import re
import secrets
import threading
import time

import receipt

TITLE, TEXT, CAPTION = 80, 3000, 120                # characters
TEXT_BYTES = 7000                                   # of the text as it is in the page, which has to fit into 16 KB
PHOTOS, PHOTO_BYTES, SIDE = 40, 3_000_000, 4000
VERSIONS = 50
TOGETHER = 30                                       # seconds: changes of the same field without a longer pause are one step back
ADA = "ada"
HERE = os.path.dirname(os.path.abspath(__file__))
EXAMPLE = [("sea", "Утро у моря"), ("hills", "Дорога в горы"), ("pie", "Яблочный пирог")]
STEPS = {"title": "правка названия", "text": "правка рассказа", "caption": "правка подписи", "edit": "правка странички",
         "photos": "новые фотографии", "drop": "удаление фотографии", "new": "чистая страничка"}


class Refused(Exception):
    """The text is for the owner."""


def clean(data):
    """(JPEG without anything but the picture, width, height).

    A JPEG is a row of parts.  Kept are the tables, the size, the scans and the mark of Adobe about its colours;
    Exif, XMP, comments, small previews and whatever follows the picture are not."""
    bad = Refused("Это не похоже на фотографию в формате JPEG.")
    if data[:2] != b"\xff\xd8":
        raise bad
    out, at, size, scans = [b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"], 2, None, 0
    while True:
        while data[at:at + 2] == b"\xff\xff":       # filling
            at += 1
        if len(data) < at + 2 or data[at] != 0xFF:
            raise bad
        mark = data[at + 1]
        if mark == 0xD9:
            break
        length = int.from_bytes(data[at + 2:at + 4], "big")
        part = data[at:at + 2 + length]
        if length < 2 or len(part) != length + 2:
            raise bad
        at += len(part)
        if mark in (0xC0, 0xC1, 0xC2):              # the size
            if size or length < 8:
                raise bad
            size = int.from_bytes(part[7:9], "big"), int.from_bytes(part[5:7], "big")
        if mark in (0xC0, 0xC1, 0xC2, 0xC4, 0xDB, 0xDD, 0xDA):
            out.append(part)
        elif mark == 0xEE and part[4:9] == b"Adobe" and length == 14:
            out.append(part)
        elif not (0xE0 <= mark <= 0xEF or mark == 0xFE):
            raise bad
        if mark == 0xDA:                            # the picture itself, up to the next mark
            scans += 1
            end = re.compile(rb"\xff[^\x00\xd0-\xd7\xff]", re.S).search(data, at)
            if not size or not end:
                raise bad
            out.append(data[at:end.start()])
            at = end.start()
    if not scans or not size or not all(1 <= n <= SIDE for n in size):
        raise bad
    return b"".join(out) + b"\xff\xd9", *size


def photos_word(n):
    if n % 10 == 1 and n % 100 != 11:
        return f"{n} фотография"
    return f"{n} фотографии" if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14) else f"{n} фотографий"


class Album:
    def __init__(self, folder):
        self.folder = os.path.join(folder, "page")
        self.file, self.photos = os.path.join(self.folder, "page.json"), os.path.join(self.folder, "photos")
        self.lock = threading.RLock()

    # ---------- the file ----------

    def read(self):
        try:
            with open(self.file, encoding="utf-8") as f:
                return json.load(f)
        except FileNotFoundError:
            return {"format": "fu-page/1", "all": False, "later": False, "at": -1, "versions": []}

    def write(self, kept):
        os.makedirs(self.photos, mode=0o700, exist_ok=True)
        with open(self.file + ".new", "w", encoding="utf-8") as f:
            json.dump(kept, f, ensure_ascii=False, indent=1)
        os.replace(self.file + ".new", self.file)
        used = {p["id"] for v in kept["versions"] for p in v["page"]["photos"]}
        for name in os.listdir(self.photos):        # no version has it any more
            if name.partition(".")[0] not in used:
                os.unlink(os.path.join(self.photos, name))

    def now(self):
        """The page with its receipt, or None before the first evening."""
        with self.lock:
            kept = self.read()
        if kept["at"] < 0:
            return None
        v, at = kept["versions"][kept["at"]], kept["at"]
        return {**v["page"], "version": v["n"], "later": kept["later"],
                "receipt": receipt.make(v["who"], "script" if v["who"] else "person", v["what"], v["at"], v["changed"], internet="no", model="", cost=0,
                                        told_by="town", version=v["n"], back="/page" if at else None),
                "back": STEPS.get(v["step"].partition(" ")[0], "") if at else "",
                "forward": at + 1 < len(kept["versions"]), "older": len(kept["versions"]) > 1}

    def whole_town(self):
        with self.lock:
            return self.read()["all"]

    def mark(self, **what):
        """all: the owner wants the whole town on the first page; later: more photos another day."""
        with self.lock:
            kept = self.read()
            if any(kept[k] != v for k, v in what.items()):
                self.write({**kept, **what})

    def put(self, kept, page, step, who, what, changed):
        """The next version.  What was undone before is gone then.  A field that is still being written stays one step."""
        now, before = time.time(), kept["versions"][:kept["at"] + 1]
        last = before[-1] if before else None
        same = last and last["step"] == step and step.partition(" ")[0] in ("title", "text", "caption", "photos") and now - last["at"] < TOGETHER
        if same and step == "photos":
            changed = last["changed"] + changed
            what = f"добавлено: {photos_word(len(changed))}"
        version = {"n": last["n"] if same else max([v["n"] for v in kept["versions"]], default=0) + 1, "at": now, "step": step, "who": who,
                   "what": what, "changed": changed, "page": page}
        versions = ((before[:-1] if same else before) + [version])[-VERSIONS:]
        self.write({**kept, "versions": versions, "at": len(versions) - 1})

    # ---------- what the owner does ----------

    def start(self, how):
        """The first page, or a new one in its place; the one before stays a step back."""
        title = {"example": "Мой альбом: пример", "about": "Немного обо мне"}.get(how, "Мой альбом")
        page = {"title": title, "text": "", "photos": [], "example": how == "example"}
        with self.lock:
            kept = self.read()
            if how == "example":
                page["text"] = "Это пример. Поменяйте здесь любые слова: они сохранятся сами."
                os.makedirs(self.photos, mode=0o700, exist_ok=True)
                for name, caption in EXAMPLE:
                    with open(os.path.join(HERE, "example", name + ".jpg"), "rb") as f:
                        page["photos"].append(self.keep(f.read(), caption))
            what = "собран пример альбома" if how == "example" else "готова чистая страничка"
            self.put(kept, page, "new", ADA, what, [("page", "made", f"страничка «{title}»" + (f", {photos_word(len(EXAMPLE))}" if how == "example" else ""))])

    def keep(self, data, caption=""):
        """Write a photo.  Return its line in the page."""
        data, width, height = clean(data)
        name = secrets.token_hex(8)
        with open(os.path.join(self.photos, name + ".jpg"), "wb") as f:
            f.write(data)
        return {"id": name, "caption": caption, "width": width, "height": height}

    def add(self, data):
        with self.lock:
            kept = self.read()
            if kept["at"] < 0:
                self.start("album")
                kept = self.read()
            page = kept["versions"][kept["at"]]["page"]
            if len(page["photos"]) >= PHOTOS:
                raise Refused(f"На страничке уже {photos_word(PHOTOS)}, больше не поместится.")
            os.makedirs(self.photos, mode=0o700, exist_ok=True)
            photo = self.keep(data)
            self.put({**kept, "later": False}, {**page, "photos": page["photos"] + [photo]}, "photos", ADA,
                     f"добавлено: {photos_word(1)}", [("photo " + photo["id"], "made", f"фото {len(page['photos']) + 1}")])

    def edit(self, form):
        """Write the fields that came and differ.  Those that did not come stay as they are."""
        with self.lock:
            kept = self.read()
            if kept["at"] < 0:
                raise Refused("Странички ещё нет.")
            before = kept["versions"][kept["at"]]["page"]
            page, changed, steps = {**before, "photos": [dict(p) for p in before["photos"]]}, [], []
            if "title" in form and (title := " ".join(form["title"].split())) != page["title"]:
                if len(title) > TITLE:
                    raise Refused(f"Название длиннее {TITLE} знаков. Оно пока не сохранено.")
                page["title"] = title
                changed.append(("title", "changed", f"название теперь «{title}»" if title else "название убрано"))
                steps.append("title")
            if "text" in form and (text := form["text"].replace("\r\n", "\n").strip()) != page["text"]:
                if len(text) > TEXT or len(html.escape(text).encode()) > TEXT_BYTES:
                    raise Refused(f"Рассказ длиннее {TEXT} знаков. Последняя правка пока не сохранена.")
                page["text"] = text
                changed.append(("text", "changed", "рассказ"))
                steps.append("text")
            for number, photo in enumerate(page["photos"], 1):
                if (caption := form.get("caption-" + photo["id"])) is not None and (caption := " ".join(caption.split())) != photo["caption"]:
                    if len(caption) > CAPTION:
                        raise Refused(f"Подпись к фото {number} длиннее {CAPTION} знаков. Она пока не сохранена.")
                    photo["caption"] = caption
                    changed.append(("photo " + photo["id"], "changed", f"подпись к фото {number}"))
                    steps.append("caption " + photo["id"])
            if changed:
                self.put(kept, page, steps[0] if len(steps) == 1 else "edit", None, "правка странички", changed)

    def drop(self, name):
        with self.lock:
            kept = self.read()
            page = kept["versions"][kept["at"]]["page"] if kept["at"] >= 0 else {"photos": []}
            number = next((n for n, p in enumerate(page["photos"], 1) if p["id"] == name), None)
            if number is None:
                raise Refused("Этой фотографии на страничке уже нет.")
            self.put(kept, {**page, "photos": [p for p in page["photos"] if p["id"] != name]}, "drop", None,
                     "убрана фотография", [("photo " + name, "removed", f"фото {number}")])

    def move(self, step):
        """One version back (-1) or forward (1)."""
        with self.lock:
            kept = self.read()
            if not 0 <= kept["at"] + step < len(kept["versions"]):
                raise Refused("Более ранней версии нет." if step < 0 else "Более новой версии нет.")
            self.write({**kept, "at": kept["at"] + step})

    def forget(self):
        """Keep only the page as it is now; photos that are not on it leave the disk."""
        with self.lock:
            kept = self.read()
            self.write({**kept, "versions": kept["versions"][max(kept["at"], 0):][:1], "at": min(kept["at"], 0)})

    # ---------- what goes out ----------

    def photo(self, name):
        try:
            with open(os.path.join(self.photos, name + ".jpg"), "rb") as f:
                return f.read()
        except FileNotFoundError:
            return None

    def alone(self):
        """The page as one file that opens without the town.  It may load nothing and tells nothing about this computer."""
        page, e = self.now(), html.escape
        if page is None:
            return None
        title = e(page["title"] or "Страничка")
        found = [f'<!doctype html><html lang="ru"><head><meta charset="utf-8"><title>{title}</title>'
                 '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; img-src data:; style-src \'unsafe-inline\'">'
                 '<meta name="viewport" content="width=device-width, initial-scale=1"><style>'
                 ':root{color-scheme:light dark}body{font:19px/1.55 system-ui,sans-serif;max-width:46rem;margin:2rem auto;padding:0 1rem;overflow-wrap:anywhere}'
                 'h1{font-size:2rem;line-height:1.2}p{white-space:pre-line}figure{margin:2rem 0}img{max-width:100%;height:auto}figcaption{margin-top:.4rem}'
                 f'</style></head><body><main><h1>{title}</h1>', f"<p>{e(page['text'])}</p>" if page["text"] else ""]
        for number, p in enumerate(page["photos"], 1):
            data = base64.b64encode(self.photo(p["id"]) or b"").decode()
            # With a caption under it, the same words in alt would be read aloud twice.
            alt = "" if p["caption"] else f"Фото {number}"
            found.append(f'<figure><img src="data:image/jpeg;base64,{data}" width="{p["width"]}" height="{p["height"]}" alt="{alt}">'
                         + (f"<figcaption>{e(p['caption'])}</figcaption>" if p["caption"] else "") + "</figure>")
        return "".join(found) + "</main></body></html>\n"
