"""Measures what the town takes on this computer, and writes it down: docs/meter.md, ../desk/series.py.

Memory comes from /proc, so only Linux tells it.  It is the PSS: memory that several processes share is
divided between them, so the parts add up.  What the system moved to the swap counts too: else a part that
sleeps on a full computer would shrink, and seem to grow when it wakes up.  Nothing else is started for it, except `docker buildx du` once an hour
where there is a Docker.
"""

import http.client
import json
import os
import re
import shutil
import socket
import subprocess
import time
from contextlib import closing

import desk
import meter_page
import series

EVERY, SELDOM = 60, 3600                            # seconds between two looks at the memory, and at the disk
SIZES = {"B": 1, "KB": 1e3, "MB": 1e6, "GB": 1e9, "TB": 1e12}
APP = re.compile(r'unit: "(.+)" (?:application|prototype)')


# ---------- memory ----------

def processes():
    """{pid: parent} of this computer."""
    found = {}
    for pid in filter(str.isdigit, os.listdir("/proc")):
        try:
            with open(f"/proc/{pid}/stat", encoding="utf-8", errors="replace") as f:
                found[int(pid)] = int(f.read().rpartition(")")[2].split()[1])
        except (OSError, IndexError, ValueError):   # it ended meanwhile
            pass
    return found


def pss(pid):
    """KB, or None for a process that ended or is not ours."""
    try:
        with open(f"/proc/{pid}/smaps_rollup", encoding="ascii") as f:
            return sum(int(line.split()[1]) for line in f if line.startswith(("Pss:", "SwapPss:"))) or None
    except OSError:
        return None


def title(pid):
    try:
        with open(f"/proc/{pid}/cmdline", encoding="utf-8", errors="replace") as f:
            return f.read().replace("\0", " ").strip()
    except OSError:
        return ""


def memory(root):
    """{part: KB} of this process and all below it.  A part is FreeUnit itself, one of its applications, or the units that the town runs."""
    try:
        parents = processes()
    except OSError:                                 # no /proc here
        return {}
    below = {}
    for pid, parent in parents.items():
        below.setdefault(parent, []).append(pid)
    found, todo = {}, [(root, "")]
    while todo:
        pid, above = todo.pop()
        name = title(pid)
        if app := APP.match(name):
            part = app[1]
        elif name.startswith("unit: ") or not above and name:
            part = "FreeUnit" if name.startswith("unit: ") else "town"
        else:                                       # not of FreeUnit: somebody started it
            part = "units" if above in ("town-desk", "town") else above
        if part and (size := pss(pid)) is not None:
            found[part] = found.get(part, 0) + size
        todo += [(child, part) for child in below.get(pid, ())]
    return found


# ---------- disk ----------

def folder_size(path):
    """KB that the files take.  Links are not followed."""
    total, todo = 0, [path]
    while todo:
        try:
            with os.scandir(todo.pop()) as entries:
                for entry in entries:
                    try:
                        total += entry.stat(follow_symlinks=False).st_blocks
                        if entry.is_dir(follow_symlinks=False):
                            todo.append(entry.path)
                    except OSError:
                        pass
        except OSError:                             # gone, or closed to us
            pass
    return total // 2


def build_cache():
    """KB of the cache that Docker keeps of its builds, or None."""
    program = shutil.which("docker")
    if not program or not os.environ.get("DOCKER_HOST", "unix:").startswith("unix:"):
        return None                                 # another computer is not ours to measure
    try:
        said = subprocess.run([program, "buildx", "du"], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return None
    found = re.search(r"^Total:\s*([0-9.]+)\s*([kKMGT]?B)\s*$", said.stdout, re.M)
    return int(float(found[1]) * SIZES[found[2].upper()] / 1024) if said.returncode == 0 and found else None


# ---------- the town ----------

def settings(folder):
    try:
        with open(os.path.join(folder, "town.json"), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


class Control(http.client.HTTPConnection):
    def __init__(self, path):
        super().__init__("localhost", timeout=5)
        self.file = path

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX)
        self.sock.settimeout(self.timeout)
        self.sock.connect(self.file)


def version(path):
    """The version that FreeUnit says of itself, or ""."""
    try:
        with closing(Control(path)) as connection:
            connection.request("GET", "/config/listeners")
            return (connection.getresponse().getheader("Server") or "").partition("/")[2]
    except (OSError, http.client.HTTPException):
        return ""


class Meter:
    def __init__(self, folder):
        self.folder, self.seldom, self.version = folder, None, None
        self.took = {}                              # microseconds of the last answer of each site; play.py puts them here

    def root(self):
        """The main process of the town's own FreeUnit, or this one when Python runs alone."""
        try:
            with open(os.path.join(self.folder, "unit", "unit.pid"), encoding="ascii") as f:
                pid = int(f.read())
            if title(pid).startswith("unit: main"):
                return pid
        except (OSError, ValueError):
            pass
        return os.getpid()

    def begin(self):
        """What may explain a change of the numbers later."""
        self.version = now = version(town["socket"]) if (town := settings(self.folder)).get("socket") else ""
        with closing(desk.events.database()) as db:
            desk.events.add(db, "town", "starts", thing="town")
            before = desk.events.last(db, "town", thing="FreeUnit")
            if now and (before is None or before["kind"] != now):
                desk.events.add(db, "town", "version", thing="FreeUnit", kind=now)
            db.execute("COMMIT")

    def disk(self):
        found = {("town", "disk", "blocks"): folder_size(self.folder), ("computer", "free", "statvfs"): shutil.disk_usage(self.folder).free // 1024}
        for name in settings(self.folder).get("sites", {}):
            found["site-" + name, "disk", "blocks"] = folder_size(os.path.join(self.folder, "sites", name))
        if (cache := build_cache()) is not None:
            found["docker", "cache", "buildx du"] = cache
        return found

    def look(self):
        if self.version is None:
            self.begin()
        found = {(part, "memory", "pss+swap"): size for part, size in memory(self.root()).items()}
        took, self.took = self.took, {}
        found.update({("site-" + name, "time", "head"): us for name, us in took.items()})
        if self.seldom is None or time.monotonic() - self.seldom >= SELDOM:
            self.seldom = time.monotonic()
            found.update(self.disk())
        series.add(found)
        series.tell(series.read(), meter_page.grew)
