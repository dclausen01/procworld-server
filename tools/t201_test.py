#!/usr/bin/env python3
"""T201: Ruinenwaechter an der Reviergrenze (Hub). Ein Bot (Anna) steht 6 m ausserhalb des Reviers (G_AGGRO_R um die Ruine), ein wacher Waechter
steht 0,5 m innerhalb der Grenze. Annas Pfeil weckt die Aggro (Treffer, kurz benommen); danach dreht er an der Grenze sofort um: Zustand "retreat",
Bewegung zum Posten mit 1,5-fachem Tempo; ein Pfeil im Rueckzug prallt ab ("Der Waechter zieht sich zurueck", Lebenspunkte unveraendert);
nach 2 s wieder "chase" und er kommt Anna nicht nach. Aufruf: t201_test.py"""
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
sys.path.insert(0, str(HERE))
import creature_sim as cs

PORT = 18814
CREATE = {"seed": 7, "gen": {"size_m": 1100.0, "resolution": 257, "max_height_m": 110.0, "sea_fraction": 0.4}}
GRID = "1" * (41 * 41)
fails = 0


def check(name, ok, info=""):
    global fails
    print("CHECK %s %s %s" % (name, "OK  " if ok else "FAIL", info))
    fails += 0 if ok else 1


class Player:
    def __init__(self, name, pid, x, z, create=False):
        self.c = C("127.0.0.1", PORT)
        m = dict(t="join", name=name, welt="testwelt", passwort="test", pid=pid)
        if create:
            m["create"] = CREATE
        self.c.send(**m)
        self.welcome = self.c.of("welcome")
        self.x, self.z = x, z
        self.run = True
        threading.Thread(target=self._pos, daemon=True).start()

    def _pos(self):
        while self.run:
            try:
                self.c.send(t="pos", x=self.x, y=5.0, z=self.z, yaw=0.0, pitch=0.0, st="walk", lr=0.0, sh=False, seg=[0, 0])
            except OSError:
                return
            time.sleep(0.05)

    def of_type(self, t, since=0.0):
        with self.c.cv:
            return [(ts, m) for ts, m in self.c.msgs if m.get("t") == t and ts >= since]

    def entries(self, i, since=0.0):
        out = []
        for ts, m in self.of_type("creatures", since):
            for e in m["list"]:
                if e[0] == i:
                    out.append((ts, e))
        return out


def wait_for(fn, timeout):
    t0 = time.time()
    while time.time() - t0 < timeout:
        v = fn()
        if v:
            return v
        time.sleep(0.02)
    return None


D = Path(tempfile.mkdtemp())
env = dict(os.environ, PW_BIND="127.0.0.1", PW_HUB_PORT=str(PORT), PW_DATA=str(D), WORLD_testwelt="test", PW_DODGE="0")
hub = subprocess.Popen([sys.executable, str(HERE / "hub.py")], env=env, stderr=open(D / "hub.log", "a"))
try:
    wait_listening(PORT)
    R = cs.G_AGGRO_R
    a = Player("Anna", "aaaa1111", R + 6.0, 0.0, create=True)
    g = {"kind": "guard", "site": "r1", "hx": 30.0, "hz": 0.0, "x": R - 0.5, "z": 0.0, "yaw": 0.0, "grid": GRID, "gx": 0.0, "gz": 0.0, "awake": True}
    a.c.send(t="creature_init", list=[g])
    a.c.of("creatures", timeout=2.0)
    time.sleep(0.5)
    t0 = time.time()
    a.c.send(t="arrow_hit", i=0, dmg=1)   # weckt die Aggro der Gruppe (Treffer, benommen)
    hit1 = wait_for(lambda: [m for ts, m in a.of_type("chit", t0) if m.get("i") == 0], 2.0)
    ret = wait_for(lambda: [(ts, e) for ts, e in a.entries(0, t0) if e[4] == "retreat"], 3.0)
    t_ret = ret[0][0] if ret else None
    x_ret = ret[0][1][1] if ret else None
    hp_ret = ret[0][1][6] if ret else None
    t1 = time.time()
    a.c.send(t="arrow_hit", i=0, dmg=3)
    den = wait_for(lambda: [m for ts, m in a.of_type("chit", t1) if m.get("i") == 0], 2.0)
    time.sleep(2.6)
    es = a.entries(0, t_ret or 0)
    rs = [(ts, e) for ts, e in es if e[4] == "retreat"]
    speed = None
    if len(rs) >= 2:
        (ta, ea), (tb, eb) = rs[0], rs[-1]
        speed = math.hypot(eb[1] - ea[1], eb[2] - ea[2]) / max(tb - ta, 1e-3)
    last = es[-1][1] if es else None
    print("METRIC Hub: erster Treffer %s; Rueckzug %s bei x %.2f (Grenze %.1f), Tempo %.2f m/s (Soll %.2f = 1,5 x %.2f); Pfeil im Rueckzug -> %s; danach %s" % (
        hit1 and hit1[0].get("ok"), bool(ret), x_ret if x_ret is not None else -1, R, speed or -1, cs.G_SPEED * cs.G_RETREAT_X, cs.G_SPEED, den and den[0], last))
    check("T201 Hub: an der Grenze Rueckzug zum Posten", bool(ret) and x_ret is not None and x_ret < R, str(x_ret))
    check("T201 Hub: Tempo im Rueckzug 1,5 x G_SPEED (+-10 %, 10-Hz-Raster)", speed is not None and abs(speed - cs.G_SPEED * cs.G_RETREAT_X) <= 0.18, "%.2f m/s" % (speed or -1))
    check("T201 Hub: Pfeil im Rueckzug prallt ab ('Der Waechter zieht sich zurueck'), Lebenspunkte unveraendert", bool(den) and not den[0].get("ok") and den[0].get("reason") == "Der Waechter zieht sich zurueck" and last is not None and last[6] == hp_ret, str(den and den[0]))
    # T224: der Pfeil reizt; an der Leine gibt der Waechter auf - nach dem Rueckzug geht er heim (return) statt an der Grenze zu stehen. T201 bleibt: er kommt
    # nicht nach (steht oder entfernt sich vom Schuetzen, x faellt).
    check("T201 Hub: nach 2 s kommt er nicht nach (T224: Pfeil-Reiz endet an der Leine -> return, x faellt)", last is not None and (
        (last[4] == "chase" and abs(last[1] - es[-2][1][1]) < 0.01) or (last[4] == "return" and last[1] <= es[-2][1][1] + 1e-6)) if len(es) >= 2 else False, str(last))
    log = (D / "hub.log").read_text()
    check("T201 Hub: kein Traceback", "Traceback" not in log, "")
finally:
    hub.terminate()
    hub.wait(5)
print("ZUSAMMENFASSUNG %d Fehler" % fails)
sys.exit(1 if fails else 0)
