"""One town is one folder, one desk and one screen, with FreeUnit or without.  Needs play/ (and UNITD for most)."""

import os
import signal
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_town import PROGRAM, ROOT, UNITD, Case                            # noqa: E402

PLAY = os.path.join(os.path.dirname(os.path.dirname(HERE)), "play", "play.py")


def ready():
    if not os.path.exists(PLAY):
        return False
    with open(PLAY, encoding="utf-8") as f:
        return "FU_PLAY_FOLDER" in f.read()


@unittest.skipUnless(UNITD and not ROOT and ready(), "needs UNITD, an ordinary user and play/play.py")
class OneTown(Case):
    def alone(self, folder):
        """The town of play.py without FreeUnit, as `unitctl town` starts it."""
        env = {**os.environ, "FU_TOWN_DIR": folder, "PYTHONUNBUFFERED": "1"}
        run = subprocess.Popen([sys.executable, PROGRAM, "play", "--no-browser"], env=env, stdout=subprocess.PIPE, text=True)
        self.addCleanup(run.stdout.close)
        self.addCleanup(run.wait)
        self.addCleanup(run.kill)
        while "http" not in (line := run.stdout.readline()):
            self.assertTrue(line, "it ended")
        return run, int(line.strip().strip("/").rsplit(":", 1)[1])

    def close(self, run):
        run.send_signal(signal.SIGINT)
        run.wait(15)

    def test_a_town_moves_to_freeunit_with_its_bots(self):
        run, port = self.alone(self.folder)
        other, other_port = self.alone(self.folder + "2")
        self.assertNotEqual(port, other_port)
        for folder, at in ((self.folder, port), (self.folder + "2", other_port)):
            self.folder = folder
            self.assertIn(f"open: http://127.0.0.1:{at}/", self.town("play", "--no-browser"))
        self.folder = self.folder[:-1]
        self.assertIn("close it in its window", self.town("up", "--port", str(self.port), "--unitd", UNITD, good=False))
        self.assertFalse(os.path.exists(os.path.join(self.folder, "town.json")))
        self.close(run)
        env = {**os.environ, "CONTROL_BOT_DB": os.path.join(self.folder, "bots.db"), "DESK_JOBS": os.path.join(self.folder, "jobs.json")}
        subprocess.run([sys.executable, os.path.join(os.path.dirname(PLAY), "..", "desk", "bots.py"), "invite", "pia"], env=env, check=True,
                       capture_output=True)

        self.town("up", "--port", str(self.port), "--unitd", UNITD)
        self.addCleanup(self.town, "down", good=None)
        self.assertIn("pia", self.town("bot", "list"))
        self.assertIn(self.folder, self.get("/now")[1])
        self.assertEqual(self.get("/control/bot/desk")[0], 200)
        self.assertIn(f"open: http://127.0.0.1:{self.port}/\n", self.town("play", "--no-browser"))
        self.assertIn("without options", self.town("play", "--port", "1", good=False))
        self.town("down")
        self.assertIn(f"open: http://127.0.0.1:{self.port}/\n", self.town("play", "--no-browser"))      # it starts again


class Home(unittest.TestCase):
    def test_a_town_that_is_there_is_found(self):
        with tempfile.TemporaryDirectory() as home:
            def folder():
                env = {**{k: v for k, v in os.environ.items() if k != "FU_TOWN_DIR"}, "HOME": home}
                return subprocess.run([sys.executable, PROGRAM, "status"], env=env, capture_output=True, text=True).stderr
            self.assertIn("fu-town,", folder())
            for name in ("fu-play", "fu-town"):
                os.makedirs(os.path.join(home, ".local/share", name))
                open(os.path.join(home, ".local/share", name, "bots.db"), "w").close()
                self.assertIn(name + ",", folder())


if __name__ == "__main__":
    unittest.main()
