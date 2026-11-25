#!/usr/bin/env python3
"""T161: Gegner reagieren auf den Bogen. Teil 1 (CreatureSim direkt): Ausweichquote je Art ueber 200 Pfeile (Tabelle +-5 Prozentpunkte), kein Ausweichen
im Schlaf (dormant) und in der Erholung (0 von 50), Gegenprobe wach/erholt. Teil 2 (echter Hub, zwei Bot-Clients): Riese aus 20 m getroffen -> Wurf mit
Ziel = Anna, Einschlag nach 1,2 s +-0,2 als cdamage(rock) an Anna; Gegenprobe: Anna geht 2,5 m zur Seite -> nichts; Ben neben dem Ziel nimmt mit;
unter 12 m kein Wurf; hoechstens ein Wurf je 4 s. Aufruf: t161_test.py"""
import math
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from hub_test import C, wait_listening
import creature_sim as cs

HERE = Path(__file__).resolve().parent.parent
PORT = 18799
CREATE = {"seed": 7, "gen": {"size_m": 1100.0, "resolution": 257, "max_height_m": 110.0, "sea_fraction": 0.4}}
GRID = "1" * (41 * 41)
GRID19 = "1" * (19 * 19)
fails = 0


def check(name, ok, info=""):
    global fails
    print("CHECK %s %s %s" % (name, "OK  " if ok else "FAIL", info))
    fails += 0 if ok else 1


# ---------------- Teil 1: Ausweichquote ----------------
def sim_of(kind):
    g = GRID if kind in ("guard", "wolf", "giant") else GRID19
    d = {"kind": kind, "hx": 0.0, "hz": 0.0, "x": 0.0, "z": 0.0, "yaw": 0.0, "grid": g}
    if kind == "guard":
        d.update(site="r1", gx=0.0, gz=0.0, awake=True)
    return cs.CreatureSim([d], seed=161)


def shoot(sim, n, state="chase", atk="", dist=15.0):
    c = sim.list[0]
    dodged = 0
    for k in range(n):
        c.x, c.z, c.hp, c.state, c.atk, c.at = 0.0, 0.0, c.max_hp(), state, atk, 0.0
        ang = k * 0.37
        r = sim.arrow_hit(0, 0.5, math.cos(ang) * dist, math.sin(ang) * dist)
        assert r["ok"], r
        if r.get("dodged"):
            dodged += 1
            step = math.hypot(r["x"], r["z"])
            assert abs(step - cs.DODGE_STEP) < 1e-6, step
    return dodged


TABLE = {"": 25, "runner": 33, "guard": 25, "wolf": 45, "giant": 0}
NAMES = {"": "Nachtkreatur", "runner": "Steinlaeufer", "guard": "Waechter", "wolf": "Schattenwolf", "giant": "Bergriese"}
for kind, want in TABLE.items():
    n = shoot(sim_of(kind), 200)
    q = n / 2.0
    print("METRIC ausweichen %s %d von 200 = %.1f %% (Tabelle %d %%)" % (NAMES[kind], n, q, want))
    check("T161 Ausweichquote %s %d %% +-5" % (NAMES[kind], want), abs(q - want) <= 5.0, "%.1f %%" % q)

s = sim_of("guard")
s.list[0].state = "dormant"
s.groups["r1"]["awake"] = False
n_sleep = 0
for k in range(50):
    c = s.list[0]
    c.state, c.hp = "dormant", c.max_hp()
    s.groups["r1"]["awake"] = False
    r = s.arrow_hit(0, 0.5, 15.0, 0.0)
    n_sleep += 1 if r.get("dodged") else 0
n_rec = shoot(sim_of("runner"), 50, atk="recover")
n_awake = shoot(sim_of("guard"), 50)
n_fresh = shoot(sim_of("runner"), 50)
print("METRIC ausweichen schlaf %d/50, erholung %d/50; gegenprobe wach %d/50, erholt %d/50" % (n_sleep, n_rec, n_awake, n_fresh))
check("T161 kein Ausweichen im Schlaf (Waechter dormant): 0 von 50", n_sleep == 0, "%d" % n_sleep)
check("T161 kein Ausweichen in der Erholung (Steinlaeufer): 0 von 50", n_rec == 0, "%d" % n_rec)
check("Gegenprobe: wach (Waechter) und erholt (Steinlaeufer) -> Ausweichen kommt vor", n_awake > 0 and n_fresh > 0, "%d / %d" % (n_awake, n_fresh))
w = sim_of("")
w.list[0].state = "rest"
n_far = 0
for k in range(50):
    c = w.list[0]
    c.x, c.z, c.state, c.hp = 0.0, 0.0, "rest", c.max_hp()
    n_far += 1 if w.arrow_hit(0, 0.5, 30.0, 0.0).get("dodged") else 0
check("T161 sieht den Schuetzen nicht (30 m, ruhend, Sicht 22 m): kein Ausweichen", n_far == 0, "%d" % n_far)


# ---------------- Teil 2: Felswurf im Hub ----------------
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
                self.c.send(t="pos", x=self.x, y=5.0, z=self.z, yaw=0.0, pitch=0.0, st="walk", lr=0.0, sh=False, dw=False)
            except OSError:
                return
            time.sleep(0.05)

    def of_type(self, t, since=0.0):
        with self.c.cv:
            return [(ts, m) for ts, m in self.c.msgs if m.get("t") == t and ts >= since]

    def entries(self, i, since=0.0):
        return [(ts, e) for ts, m in self.of_type("creatures", since) for e in m["list"] if e[0] == i]


def wait_for(fn, timeout):
    t0 = time.time()
    while time.time() - t0 < timeout:
        v = fn()
        if v:
            return v
        time.sleep(0.01)
    return None


D = Path(tempfile.mkdtemp())
env = dict(os.environ, PW_BIND="127.0.0.1", PW_HUB_PORT=str(PORT), PW_DATA=str(D), WORLD_testwelt="test")
hub = subprocess.Popen([sys.executable, str(HERE / "hub.py")], env=env, stderr=open(D / "hub.log", "a"))
try:
    wait_listening(PORT)
    a = Player("Anna", "aaaa1111", 420.0, 100.0, create=True)   # Riese bei (400, 100): Anna 20 m entfernt (ausserhalb der Witterung? nein, 25 m: er kommt)
    a.c.send(t="creature_init", list=[{"kind": "giant", "hx": 400.0, "hz": 100.0, "x": 400.0, "z": 100.0, "yaw": 0.0, "grid": GRID}])
    a.c.of("creatures", timeout=2.0)
    b = Player("Ben", "bbbb2222", 421.5, 101.0)   # Ben 1,8 m neben Anna
    time.sleep(0.5)

    def giant_x():
        return a.entries(0)[-1][1][1]

    # 1) Treffer aus 20 m: Wurf, Ziel Anna, Einschlag nach 1,2 s an Anna und Ben
    a.x = giant_x() + 20.0
    b.x, b.z = a.x + 1.5, 101.0
    time.sleep(0.3)
    t0 = time.time()
    a.c.send(t="arrow_hit", i=0, dmg=3)
    r = a.c.of("chit", timeout=2.0)
    t_hit = time.time()
    th = wait_for(lambda: [e for ts, e in a.entries(0, t0) if e[5] == "throw"], 1.0)
    tgt = (th[0][7], th[0][8]) if th else None
    da = wait_for(lambda: a.of_type("cdamage", t0), 2.5)
    db = b.of_type("cdamage", t0)
    warn = da[0][0] - t_hit if da else -1
    print("METRIC wurf ziel %s (Anna %.1f, %.1f), einschlag nach %.2f s, anna %s, ben %s" % (tgt, a.x, a.z, warn, da and da[0][1], db and db[0][1]))
    check("T161 Riese aus 20 m getroffen -> Felswurf (atk throw), Ziel = Ort der Schuetzin", r and r["ok"] and tgt is not None and math.hypot(tgt[0] - a.x, tgt[1] - a.z) < 0.6, str(tgt))
    check("T161 Einschlag nach 1,20 s +-0,2 als cdamage(rock) an Anna", da and da[0][1].get("rock") is True and abs(warn - 1.2) <= 0.2, "%.2f s" % warn)
    check("T161 Ben 1,8 m neben dem Ziel nimmt mit (Flaeche 2,5 m)", bool(db) and db[0][1].get("rock") is True, str(db))
    t_first = t_hit

    # 2) Gegenprobe: Anna schiesst und geht 2,5 m zur Seite; Ben weit weg
    time.sleep(4.2 - (time.time() - t_first))
    b.x, b.z = a.x, 140.0
    a.x = giant_x() + 20.0
    time.sleep(0.3)
    t0 = time.time()
    a.c.send(t="arrow_hit", i=0, dmg=3)
    a.c.of("chit", timeout=2.0)
    t_second = time.time()
    th2 = wait_for(lambda: [e for ts, e in a.entries(0, t0) if e[5] == "throw"], 1.0)
    a.z += 2.5
    time.sleep(1.8)
    da2 = a.of_type("cdamage", t0)
    print("METRIC gegenprobe wurf %s, anna 2,5 m zur seite: %d Schaden" % (bool(th2), len(da2)))
    check("Gegenprobe: 2,5 m zur Seite -> 0 Schaden (Wurf kam trotzdem)", th2 and not da2, "%d" % len(da2))
    a.z -= 2.5

    # 3) hoechstens ein Wurf je 4 s: drei Treffer im Abstand 1 s
    time.sleep(max(0.0, 4.2 - (time.time() - t_second)))
    throws = []
    t0 = time.time()
    a.x = giant_x() + 20.0
    time.sleep(0.2)
    for k in range(6):
        a.c.send(t="arrow_hit", i=0, dmg=0.5)
        time.sleep(1.0)
    starts = []
    last = ""
    for ts, e in a.entries(0, t0):
        if e[5] == "throw" and last != "throw":
            starts.append(ts - t0)
        last = e[5]
    gaps = [round(starts[k + 1] - starts[k], 2) for k in range(len(starts) - 1)]
    print("METRIC wuerfe bei 6 Treffern im Sekundentakt: Beginn %s s, Abstaende %s" % ([round(x, 2) for x in starts], gaps))
    check("T161 hoechstens ein Wurf je 4 s (6 Treffer in 6 s -> 2 Wuerfe, Abstand >= 3,9 s)", len(starts) == 2 and all(g >= 3.9 for g in gaps), str(gaps))

    # 4) unter 12 m kein Wurf
    time.sleep(4.2)
    t0 = time.time()
    a.x = giant_x() + 8.0
    time.sleep(0.3)
    a.c.send(t="arrow_hit", i=0, dmg=0.5)
    a.c.of("chit", timeout=2.0)
    time.sleep(1.0)
    near_throw = [e for ts, e in a.entries(0, t0) if e[5] == "throw"]
    check("T161 unter 12 m (8 m) kein Wurf (Nahkampf)", not near_throw, "%d" % len(near_throw))
    a.run = b.run = False
finally:
    hub.terminate()
    hub.wait()
log = (D / "hub.log").read_text()
check("kein Traceback im Hub-Log", "Traceback" not in log, "")
print("T161 OK" if fails == 0 else "T161 ROT (%d)" % fails)
sys.exit(1 if fails else 0)
