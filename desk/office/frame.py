"""The frame of every page: no script, so that every browser and every reader can use it."""

import html

from office import conf


def page(title, body, notice=""):
    e = html.escape
    notice = f'<p role="status"><strong>{e(notice)}</strong></p>' if notice else ""
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><title>{e(title)}</title>'
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
            f"<style>{conf.STYLE}</style></head><body><main><h1>{e(title)}</h1>{notice}{body}</main></body></html>")
