#!/usr/bin/env python3
"""T149: Schild im Hub (Kegel von vorn, Gegenproben ohne Schild / von der Seite, zwei Clients, Hub-Log). Eigener Hub, Wegwerf-Daten. Aufruf: t149_test.py"""
import math
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from hub_test import C, wait_listening

HERE = Path(__file__).resolve().parent.parent
PORT = 18794
CREATE = {"seed": 7, "gen": {"size_m": 1100.0, "resolution": 257, "max_height_m": 110.0, "sea_fraction": 0.4}}
fails = 0


def check(name, ok, info=""):
    global fails
    print("CHECK %s %s %s" % (name, "OK  " if ok else "FAIL", info))
    fails += 0 if ok else 1


class Player:
    """Ein Client, der seine Position mit 10 Hz meldet."""

    def __init__(self, name, pid, x, z, lr=0.0, create=False):
        self.yaw, self.sh = 0.0, False
        self.c = C("127.0.0.1", PORT)
        m = dict(t="join", name=name, welt="testwelt", passwort="test", pid=pid)
        if create:
            m["create"] = CREATE
        self.c.send(**m)
        self.welcome = self.c.of("welcome")
        self.x, self.z, self.lr = x, z, lr
        self.run = True
        threading.Thread(target=self._pos, daemon=True).start()

    def _pos(self):
        while self.run:
            try:
                self.c.send(t="pos", x=self.x, y=5.0, z=self.z, yaw=self.yaw, pitch=0.0, st="walk", lr=self.lr, sh=self.sh)
            except OSError:
                return
            time.sleep(0.1)

    def creature_msgs(self):
        with self.c.cv:
            return [(ts, m) for ts, m in self.c.msgs if m.get("t") == "creatures"]

    def last_entry(self, i):
        for ts, m in reversed(self.creature_msgs()):
            for e in m["list"]:
                if e[0] == i:
                    return e
        return None



def face(p, e, off_deg=0.0):
    """Spieler p steht 1,2 m ostlich der Kreatur (Eintrag e) und blickt (um off_deg versetzt) zu ihr."""
    p.x, p.z = e[1] + 1.2, e[2]
    p.yaw = math.atan2(1.2, 0.0) + math.radians(off_deg)


def count_damage(p, entry_of, secs):
    n = 0
    t0 = time.time()
    while time.time() - t0 < secs:
        e = entry_of()
        face(p, e, getattr(p, "off", 0.0))
        while p.c.of("cdamage", timeout=0.1) is not None:
            n += 1
    return n


D = Path(tempfile.mkdtemp())
env = dict(os.environ, PW_BIND="127.0.0.1", PW_HUB_PORT=str(PORT), PW_DATA=str(D), WORLD_testwelt="test")
hub = subprocess.Popen([sys.executable, str(HERE / "hub.py")], env=env, stderr=open(D / "hub.log", "a"))
try:
    wait_listening(PORT)
    a = Player("Anna", "aaaa1111", 3000.0, 3000.0, create=True)
    a.c.send(t="creature_init", list=[{"hx": 100.0, "hz": 100.0, "x": 105.0, "z": 100.0, "yaw": 0.0}, {"hx": 500.0, "hz": 500.0, "x": 505.0, "z": 500.0}])
    a.c.of("creatures", timeout=2.0)
    a.x, a.z = 100.0, 120.0
    time.sleep(1.5)
    e0 = lambda: a.last_entry(0)
    # 1) Schild oben, frontal: 8 s lang Schlaege, kein Schaden; Hub meldet "blockt"
    a.sh = True
    time.sleep(0.3)
    a.off = 0.0
    n_front = count_damage(a, e0, 8.0)
    log = (D / "hub.log").read_text()
    blocks = log.count("blockt Kreatur 0")
    print("METRIC schild_frontal cdamage %d blockt_im_log %d" % (n_front, blocks))
    check("Schild oben, frontal: 0 Schaden in 8 s", n_front == 0, "%d cdamage" % n_front)
    check("... und der Hub hat Schlaege geblockt (Gegenbeleg: es wurde wirklich angegriffen)", blocks >= 2, "%d Blocks im Log" % blocks)
    check("Hub-Log nennt den Zustand (hebt das Schild)", "Anna hebt das Schild" in log, "")
    # 2) Gegenprobe: Schild unten -> Schaden
    a.sh = False
    time.sleep(0.3)
    n_down = count_damage(a, e0, 6.0)
    print("METRIC schild_unten cdamage %d" % n_down)
    check("Gegenprobe ohne Schild: Schaden kommt an (>= 1)", n_down >= 1, "%d cdamage" % n_down)
    # 3) Seite: Schild oben, 60 Grad versetzt -> Schaden trotz Schild
    a.sh = True
    a.off = 60.0
    time.sleep(0.3)
    n_side = count_damage(a, e0, 6.0)
    print("METRIC schild_seite_60 cdamage %d" % n_side)
    check("Seite (60 Grad versetzt) mit Schild: Schaden trotz Schild (>= 1)", n_side >= 1, "%d cdamage" % n_side)
    # 3b) Kegelrand: 10 Grad blockt, 20 Grad nicht
    a.off = 10.0
    time.sleep(0.3)
    n10 = count_damage(a, e0, 5.0)
    a.off = 20.0
    time.sleep(0.3)
    n20 = count_damage(a, e0, 6.0)
    check("Kegelrand: 10 Grad (innen) 0 Schaden, 20 Grad (aussen) Schaden", n10 == 0 and n20 >= 1, "10 Grad: %d, 20 Grad: %d" % (n10, n20))
    # 4) Zwei Clients: Anna blockt am Revier 0, Ben ungeschuetzt am Revier 1
    b = Player("Ben", "bbbb2222", 500.0, 480.0)
    time.sleep(1.5)
    e1 = lambda: b.last_entry(1)
    a.sh, a.off = True, 0.0
    b.sh = False
    face(a, e0(), 0.0)
    time.sleep(1.0)
    while a.c.of("cdamage", timeout=0.2) is not None:   # Reste aus dem Schritt davor (20 Grad) verwerfen
        pass
    while b.c.of("cdamage", timeout=0.2) is not None:
        pass
    res = {}
    def run_b():
        res["b"] = count_damage(b, e1, 8.0)
    th = threading.Thread(target=run_b)
    th.start()
    res["a"] = count_damage(a, e0, 8.0)
    th.join()
    log = (D / "hub.log").read_text()
    print("METRIC zwei_clients anna_cdamage %d ben_cdamage %d" % (res["a"], res["b"]))
    check("Zwei Clients: der blockende (Anna) 0 Schaden, der ungeschuetzte (Ben) >= 1", res["a"] == 0 and res["b"] >= 1, "Anna %d, Ben %d" % (res["a"], res["b"]))
    check("Hub-Log: Zustand der Spieler steht drin, Ben hat nie das Schild gehoben", "Anna hebt das Schild" in log and "Ben hebt" not in log and "Ben blockt" not in log, "")
    check("Hub-Log: Block-Zeilen nennen nur Anna", "Anna blockt Kreatur" in log, "")
    # 5) Ungueltiger Zustand (sh nicht bool) zaehlt nicht als Schild
    b.sh = "ja"
    time.sleep(0.4)
    check("sh nicht boolesch: kein Schild (kein 'hebt' fuer Ben)", "Ben hebt" not in (D / "hub.log").read_text(), "")
finally:
    hub.terminate()
    hub.wait(10)
tb = (D / "hub.log").read_text()
check("kein Traceback im Hub-Log", "Traceback" not in tb, tb[-300:] if "Traceback" in tb else "")
print("T149 OK" if fails == 0 else "T149 ROT (%d)" % fails)
sys.exit(1 if fails else 0)
