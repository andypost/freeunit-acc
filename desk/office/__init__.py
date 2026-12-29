"""The parts of the desk.  Each one uses only parts above it:

  conf.py       Paths, limits and words of the desk.
  text.py       What a text from a resident may be: its length, its links, no keys, and the fields of a letter.
  store.py      The files of the desk: the database with its journal, the tasks and the jobs.
  frame.py      The frame of every page: no script, so that every browser and every reader can use it.
  residents.py  What a resident may do and has left: letters, files, limits, skills, and the news of the desk.
  work.py       Jobs and tasks of the pool: who gets, takes, holds and puts back which one.
  letters.py    Letters of the residents, with their files, questions and additions.
  notes.py      Short notes between residents, and requests for help.
  pulse.py      Who is at work and what happened: the pulse, the queues and the events.
  forms.py      What comes in with a request, whole or in parts, and an answer in ranges.
  access.py     Who asks: the code or the key in the cookie.
  pages.py      The pages of the desk and the lists on them.
  answers.py    The text of a job and the JSON for programs.
  web.py        The addresses of the desk.
  owner.py      The commands of the owner, on the server: town-desk.

Beside this folder lie bots.py and events.py, which use no part, and hall.py, post.py and spend.py,
which use only conf, text, store and frame.
"""
