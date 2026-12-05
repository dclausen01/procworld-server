#!/usr/bin/env python3
"""T254: Waechter kehrt von der Reviergrenze an den Posten zurueck (Hub, zwei Spieler). Gegenstueck zu procworld/tools/guard_retreat_check.gd.
A Herausgelockt (Waechter 27,5 m vor der Ruine bei Anna), Anna geht auf 45 m: <= 2 s sichtbar zurueck, <= 25 s idle am Posten (<= 1 m),
  nie > 3 s an derselben Stelle; Ben (45 m auf der anderen Seite) sieht denselben Zustand.
B Gereizt (Pfeil aus 50 m, T224): <= 25 s nach dem Aufgeben an der Leine idle am Posten, nie > 3 s Stand.
Aufruf: t254_test.py (laeuft ~70 s in Echtzeit)"""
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

PORT = 18854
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


def track(p, since):
    """Zeitreihe (t, x, z, state) fuer Waechter 0 aus Sicht von p."""
    return [(ts, e[1], e[2], e[4]) for ts, e in p.entries(0, since)]


def longest_stand(series, hx, hz, win=3.0, eps=0.3):
    """Laengster Stand: Fenster >= win s mit weniger als eps m Bewegung, solange nicht am Posten (<= 1 m)."""
    best, j = 0.0, 0
    for k in range(len(series)):
        while series[k][0] - series[j][0] > win + 0.15:
            j += 1
        if series[k][0] - series[j][0] < win - 0.15 or math.hypot(series[k][1] - hx, series[k][2] - hz) <= 1.0:
            continue
        span = max(math.hypot(series[q][1] - series[j][1], series[q][2] - series[j][2]) for q in range(j, k + 1))
        if span < eps:
            s0 = j
            while s0 > 0 and math.hypot(series[s0 - 1][1] - series[k][1], series[s0 - 1][2] - series[k][2]) < eps:
                s0 -= 1
            best = max(best, series[k][0] - series[s0][0])
    return best


def run_case(name, a, b, setup, t_max):
    """setup() stellt den Fall her und gibt den Zeitpunkt zurueck, ab dem die 25 s zaehlen. Wartet auf idle am Posten."""
    hx, hz = 2.5, 0.0
    t0 = setup()
    idle_t = wait_for(lambda: next((ts for ts, x, z, st in track(a, t0) if st == "idle" and math.hypot(x - hx, z - hz) <= 1.0), None), t_max)
    time.sleep(0.5)
    sa, sb = track(a, t0), track(b, t0)
    x0 = sa[0][1] if sa else 0.0
    back = next((ts - t0 for ts, x, z, st in sa if math.hypot(x - hx, z - hz) < math.hypot(x0 - hx, sa[0][2] - hz) - 0.25), None) if sa else None
    stand = longest_stand(sa, hx, hz)
    la, lb = (sa[-1] if sa else None), (sb[-1] if sb else None)
    dt_home = (idle_t - t0) if idle_t else None
    print("METRIC %s: Start %.2f m vom Posten, sichtbar zurueck nach %s s, idle am Posten nach %s s, laengster Stand %.2f s, Anna %s, Ben %s" % (
        name, math.hypot(x0 - hx, (sa[0][2] if sa else 0.0) - hz), back and round(back, 2), dt_home and round(dt_home, 2), stand, la and la[3], lb and lb[3]))
    return back, dt_home, stand, la, lb


try:
    wait_listening(PORT)
    R = cs.G_AGGRO_R
    a = Player("Anna", "aaaa1111", 30.0, 0.0, create=True)
    b = Player("Ben", "bbbb2222", -45.0, 0.0)
    g = {"kind": "guard", "site": "r1", "hx": 2.5, "hz": 0.0, "x": 27.5, "z": 0.0, "yaw": 0.0, "grid": GRID, "gx": 0.0, "gz": 0.0, "awake": True}
    a.c.send(t="creature_init", list=[g])
    a.c.of("creatures", timeout=2.0)

    # ---- A: herausgelockt (Anna 30 m, der Waechter steht bei ihr), dann geht Anna auf 45 m
    def lure():
        wait_for(lambda: [1 for ts, x, z, st in track(a, 0) if st == "chase"], 3.0)
        time.sleep(1.5)
        a.x = R + 5.0
        return time.time()
    back, home, stand, la, lb = run_case("A herausgelockt", a, b, lure, 30.0)
    check("A Hub: innerhalb 2 s sichtbar zurueck", back is not None and back <= 2.0, str(back))
    check("A Hub: nach <= 25 s idle am Posten (<= 1 m)", home is not None and home <= 25.0, str(home))
    check("A Hub: nie > 3 s an derselben Stelle", stand <= 3.0 + 0.2, "%.2f s" % stand)
    check("A Koop: Anna und Ben sehen am Ende denselben Zustand (idle)", la is not None and lb is not None and la[3] == lb[3] == "idle", "%s / %s" % (la and la[3], lb and lb[3]))

    # ---- B: gereizt (Pfeil aus 50 m), die 25 s zaehlen ab dem Aufgeben an der Leine
    def provoke():
        a.x = 50.0
        time.sleep(1.0)
        t1 = time.time()
        a.c.send(t="arrow_hit", i=0, dmg=1)
        # Aufgeben = erster Eintrag, der nicht mehr "chase" ist (retreat/return an der Leine)
        gu = wait_for(lambda: next((ts for ts, x, z, st in track(a, t1 + 0.5) if st in ("retreat", "return")), None), 45.0)
        return gu or time.time()
    back, home, stand, la, lb = run_case("B gereizt", a, b, provoke, 30.0)
    check("B Hub gereizt: <= 25 s nach dem Aufgeben idle am Posten", home is not None and home <= 25.0, str(home))
    check("B Hub gereizt: nie > 3 s an derselben Stelle", stand <= 3.0 + 0.2, "%.2f s" % stand)
    check("B Koop: beide sehen idle", la is not None and lb is not None and la[3] == lb[3] == "idle", "%s / %s" % (la and la[3], lb and lb[3]))
    log = (D / "hub.log").read_text()
    check("kein Traceback im Hub-Log", "Traceback" not in log, "")
finally:
    hub.terminate()
print("ZUSAMMENFASSUNG", fails, "Fehler")
sys.exit(1 if fails else 0)
