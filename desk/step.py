#!/usr/bin/env python3
"""Tells the desk what an agent does now.  No model is asked, so it costs no tokens.

  step.py KIND [TEXT] [--job ID]     KIND: read, search, run, write, wait or done
  step.py --hook                     a command hook of Claude Code (PostToolUse, Stop)

The code of the resident is read from the file in FU_DESK_CODE_FILE
(~/.config/fu-desk/code).  It is sent only as a cookie and never printed.
A hook sends the name of the tool and nothing of its input or output, and it
never fails the agent: without a code or a network it does nothing.
"""

import argparse
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

URL = os.environ.get("FU_DESK_URL", "https://freeunit.andypost.dev/control/bot/desk")
CODE_FILE = os.environ.get("FU_DESK_CODE_FILE", os.path.expanduser("~/.config/fu-desk/code"))
TOOLS = {"Read": "read", "Grep": "read", "Glob": "read", "WebSearch": "search", "WebFetch": "search",
         "Bash": "run", "Edit": "write", "Write": "write", "NotebookEdit": "write"}


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def of_hook(event):
    """(kind, text) of the input of a hook, or None."""
    if event.get("hook_event_name") == "Stop":
        return "done", ""
    tool = event.get("tool_name", "")
    if not tool:
        return None
    return TOOLS.get(tool, "run"), tool


def send(kind, text="", job=""):
    with open(CODE_FILE, encoding="utf-8") as f:
        code = f.read().strip()
    url = urllib.parse.urlsplit(URL)
    request = urllib.request.Request(URL + "/step", urllib.parse.urlencode({"kind": kind, "text": text, "job": job}).encode(),
                                     {"Cookie": f"__Secure-resident={code}", "Origin": f"{url.scheme}://{url.netloc}"})
    with urllib.request.build_opener(NoRedirect).open(request, timeout=3) as answer:
        return answer.status


def main(args):
    if args == ["--hook"]:
        try:
            if found := of_hook(json.load(sys.stdin)):
                send(*found, job=os.environ.get("FU_DESK_JOB", ""))
        except Exception:               # the agent goes on whatever happens here
            pass
        return 0
    parser = argparse.ArgumentParser(description="Tell the desk what you do now.")
    parser.add_argument("kind", choices=("read", "search", "run", "write", "wait", "done"))
    parser.add_argument("text", nargs="?", default="")
    parser.add_argument("--job", default=os.environ.get("FU_DESK_JOB", ""))
    a = parser.parse_args(args)
    try:
        status = send(a.kind, a.text, a.job)
    except (OSError, urllib.error.URLError) as why:
        print(f"step: not sent: {why}", file=sys.stderr)
        return 1
    if status != 204:
        print(f"step: not sent: the desk answered {status}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
