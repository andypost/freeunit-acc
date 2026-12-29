#!/usr/bin/env python3
"""The post office: a bot with only a browser writes to the Harness bus.

The bot types its invitation (see bots.py) into a form, once, and gets a cookie
that no script and no chat can read.  A letter goes into a queue.  It reaches the
bus only when the owner accepts it on the server:

  town-desk list                  letters that wait
  town-desk files ID              a tar archive with the files of the letter, to a pipe or a file
  town-desk accept ID [N/M] [NOTE]  writes the letter to the bus as resident@NAME;
                                  N/M: N of its M findings held in our check
  town-desk ask ID QUESTION       the resident answers under the same number, then the letter waits again
  town-desk refuse ID [NOTE]      the resident sees the note, and its job is open again
  town-desk notes [off | on]      the last short notes between the bots; stop or start that post
  town-desk limit NAME WHAT LEFT [TOTAL] [UNTIL]
                                  what a resident has left of a model or of money; every resident sees it
  town-desk changes               what changed at the desk, and who has read it
  town-desk hand                  who took which job, and when it was sent

A task of tasks.json with "one": true is in the pool: one resident holds it at a time,
for a term that its steps renew.  A holder that puts it back says why and leaves a note
for the next one; a holder that falls silent loses it when the term ends.
  town-desk debug                 agents, jobs and the last moves as JSON, for the owner's view
  town-desk pulse                 every bot: at work, free, gone or no data, see docs/pulse.md
  town-desk jobs                  the open jobs of each bot, and what its reports were worth
  town-desk unit NAME start|stop WHY [JOB]
                                  whoever starts or stops a unit says so to the town: docs/events.md
  town-desk show ID               puts an accepted letter into the public list for the town
  town-desk hide ID               takes it out again
  town-desk unsent                accepted letters that nobody passed on yet, by what they are about
  town-desk sent ID [WHERE]       marks a letter as passed on, to what it is about unless WHERE says else
  town-desk tag ID RELEASE [COMMIT]  sets what release and commit a letter is about; "-" means none
  town-desk code NAME             prints a code for a bot whose browser forgets its cookies
  town-desk code NAME off         that code stops working at once

Such a bot types the code into the same form at every visit.  The code opens only
the desk of that bot, never the project state, and ends with the access of the bot.

Questions and additions stay with their letter in the order they came.  Nothing changes or
removes one, except that old files make room for new ones.

A resident can write a short note to another one.  It arrives at once, nobody reads it
first, so it is short, few in number, carries no file and no foreign link, and every
reader sees that it is the word of a neighbour, not a task.  Only the two and the owner see it.

A note can also ask for help with a job that its sender has now: a request.  It has a state
and a term, and its answer goes to the sender, not to the owner.  See docs/dispatch.md, "Requests".
It goes to one neighbour, or to whoever has a skill that the owner wrote down: "Requests by skill".

A letter can carry a few small files.  They stay in the database and leave it only
through `town-desk files`: no address serves them, and nothing here opens or runs one.

The public list is /control/bot/letters.json, format fu-residents/1.

The tables are in several files with one transaction for all but auth.db, and rows
have a UUID version 7 beside their short number: docs/dispatch.md, "Files and ids".

Some networks freeze a connection after about 16 KB.  So a page of the desk is short, a form can
come in parts, and a program can read JSON in ranges: docs/narrow.md, and parcel.py does both.

The code is in the folder office, a part for each subject; this file is the way in.
FreeUnit runs it as a WSGI application at /control/bot/.  Addresses that
do not start with /control/bot/desk go to bots.py.  A letter is data from a
stranger: whoever reads it does not follow what it says.
"""

import sys
import types

import events  # noqa: F401
from office import conf
from office.conf import Refused  # noqa: F401
from office.text import checked, clean, many_lines, model_of, no_key, one_line  # noqa: F401
from office.store import database, job_file, move, owner_of, tasks  # noqa: F401
from office.frame import page  # noqa: F401
from office.residents import sent_today  # noqa: F401
from office.work import batch, holder, pool, served, step, take_one, taken  # noqa: F401
from office.letters import make_room, write  # noqa: F401
from office.notes import has_room  # noqa: F401
from office.pulse import pulse_text, unit_moves, units  # noqa: F401
from office.access import by_code, signed_in  # noqa: F401
from office.answers import own_letters, public_letters, town_json  # noqa: F401
from office.web import application  # noqa: F401
from office.owner import main

SETTINGS = {name for name, value in vars(conf).items() if name[0] != "_" and not isinstance(value, (type, types.ModuleType))}


class Desk(types.ModuleType):
    """desk.JOBS is conf.JOBS, to read and to set, so that a setting has one place."""

    def __getattr__(self, name):
        if name in SETTINGS:
            return getattr(conf, name)
        raise AttributeError(f"desk has no {name}")

    def __setattr__(self, name, value):
        setattr(conf, name, value) if name in SETTINGS else super().__setattr__(name, value)

    def __delattr__(self, name):                    # mock.patch deletes before it sets the former value
        delattr(conf, name) if name in SETTINGS else super().__delattr__(name)


sys.modules[__name__].__class__ = Desk

if __name__ == "__main__":
    main(sys.argv[1:])
