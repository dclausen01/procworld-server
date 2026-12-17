#!/usr/bin/env python3
"""T334: Glutgeist im Hub (creature_sim direkt und ein echter Hub mit zwei Bots auf einer Vulkaninsel).
 1 Feuerstoss trifft jeden im 4-m-Radius (zwei: beide), 4,2 m: nichts. Vorwarnung 1,2 s.
 2 Schild oben, frontal: trotzdem Schaden (Gegenprobe: eine Nachtkreatur wird geblockt).
 3 Im Wasser 0,7 m: nichts; 0,5 m: Schaden.
 4 Regen: nach 20 +- 1 s tot; Regenpause setzt die Uhr zurueck.
 5 Koop (echter Hub): beide bekommen cdamage; Regen -> Todesmeldung mit Glutstein, abholbar.
Gegenprobe: am Stand ohne T334 rot.
Aufruf: ember_test.py [--hub PFAD/hub.py]"""
import math
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
HUB = Path(sys.argv[sys.argv.index("--hub") + 1]) if "--hub" in sys.argv else HERE / "hub.py"
sys.path.insert(0, str(HUB.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import creature_sim as cs  # noqa: E402
import island_types  # noqa: E402
from hub_test import C, wait_listening  # noqa: E402

PORT = 18861
fails = 0


def check(name, ok, info=""):
    global fails
    print("CHECK %s %s %s" % (name, "OK  " if ok else "FAIL", info))
    fails += 0 if ok else 1


def ember():
    return {"kind": "ember", "hx": 0.0, "hz": 0.0, "x": 0.0, "z": 0.0, "yaw": 0.0, "var": 1}


def sim():
    return cs.CreatureSim([ember()], seed=3, isle="vulkan")


def player(x, z=0.0, wet=0.0, sh=False, rain=False, pid=1):
    return {"id": pid, "x": x, "z": z, "yaw": math.pi / 2, "sh": sh, "wet": wet, "rain": rain}   # yaw: Blick zum Geist (-x)


def burst(players, stand=0.0):
    """Ein Feuerstoss: Ausholen erzwingen, Treffer-Ereignisse einsammeln. Gibt (Sekunden bis zum Stoss, {pid: n}, blocks)."""
    s = sim()
    c = s.list[0]
    c.state, c.atk, c.at = "chase", "windup", 0.0
    hits, blocks, t = {}, 0, None
    for k in range(40):
        for e in s.tick(0.05, players, False, [])[1]:
            if e[0] == "cdamage":
                hits[e[2]] = hits.get(e[2], 0) + 1
                t = t or round((k + 1) * 0.05, 2)
            blocks += e[0] == "cblock"
        if c.atk == "strike" and t is None:
            t = round((k + 1) * 0.05, 2)
    return t, hits, blocks


s = sim()
c = s.list[0]
print("METRIC 0 Art %r, Leben %.1f" % (c.kind(), c.hp))
check("0 Art ember mit 10 Leben (ohne Vulkanfaktor)", c.kind() == "ember" and abs(c.hp - 10.0) < 1e-6, "%s %s" % (c.kind(), c.hp))
s = sim()
log = []
p = player(8.0)
for k in range(300):
    s.tick(0.05, [p], False, [])
    log.append((s.list[0].atk, s.list[0].x))
first = next((k for k, r in enumerate(log) if r[0] == "windup"), None)
strike = next((k for k, r in enumerate(log) if r[0] == "strike"), None)
spd = (log[30][1] - log[10][1]) / 1.0
print("METRIC 1 Anflug %.2f m/s, Aufgluehen %.2f s" % (spd, (strike - first) * 0.05 if first is not None else -1))
check("1 schwebt mit 2,0 m/s heran, Vorwarnung 1,2 +- 0,1 s", abs(spd - 2.0) <= 0.1 and first is not None and abs((strike - first) * 0.05 - 1.2) <= 0.1, "%.2f" % spd)
t, two, _ = burst([player(3.0), player(-3.9, pid=2)])
_, far, _ = burst([player(3.0), player(4.2, pid=2)])
print("METRIC 1 Stoss: beide im Radius %s, 4,2 m %s" % (two, far))
check("1 im 4-m-Radius alle (beide je 1 Treffer), in 4,2 m nichts", two == {1: 1, 2: 1} and far == {1: 1}, "%s %s" % (two, far))
_, sh, blocks = burst([player(1.5, sh=True)])
n = cs.CreatureSim([{"hx": 0.0, "hz": 0.0, "x": 0.0, "z": 0.0, "yaw": 0.0, "var": 1}], seed=3, isle="heimat")
night_blocks = 0
p = player(1.5, sh=True)
for k in range(400):
    night_blocks += sum(e[0] == "cblock" for e in n.tick(0.05, [p], True, [])[1])
print("METRIC 2 Schild: Glutgeist %s (geblockt %d); Nachtkreatur geblockt %d" % (sh, blocks, night_blocks))
check("2 Schild hilft nicht (Gegenprobe: die Nachtkreatur blockt es)", sh == {1: 1} and blocks == 0 and night_blocks >= 1, "%s %d" % (sh, night_blocks))
deep, shallow = burst([player(3.0, wet=0.7)])[1], burst([player(3.0, wet=0.5)])[1]
print("METRIC 3 Wasser 0,7 m %s, 0,5 m %s" % (deep, shallow))
check("3 im Wasser 0,7 m nichts, 0,5 m Treffer", deep == {} and shallow == {1: 1}, "%s %s" % (deep, shallow))
s = sim()
p = player(20.0, rain=True)
dead = None
for k in range(600):
    ev = s.tick(0.05, [p], False, [])[1]
    if any(e[0] == "cdied" for e in ev):
        dead = round((k + 1) * 0.05, 2)
        break
s2 = sim()
p2 = player(20.0, rain=True)
for k in range(1200):
    p2["rain"] = (k * 0.05) % 16.0 < 15.0   # alle 16 s eine Sekunde trocken
    s2.tick(0.05, [p2], False, [])
print("METRIC 4 Regen: tot nach %s s; mit Pausen nach 60 s: %s" % (dead, s2.list[0].state))
check("4 im Regen nach 20 +- 1 s tot, eine Pause setzt die Uhr zurueck", dead is not None and abs(dead - 20.0) <= 1.0 and s2.list[0].state != "dead", "%s %s" % (dead, s2.list[0].state))

# ---- 6 echter Hub
SEG = next(((i, j) for i in range(-3, 4) for j in range(-3, 4) if island_types.island_type(1, i, j, {"islands": "types1"}) == "vulkan"), None)


class Player:
    def __init__(self, name, pid, x, st="walk", create=None):
        self.c = C("127.0.0.1", PORT)
        self.x, self.z, self.st, self.sh, self.rain = x, 500.0, st, False, False
        m = dict(t="join", name=name, welt="testwelt", passwort="test", pid=pid, seg=list(SEG))
        if create:
            m["create"] = create
        self.c.send(**m)
        self.c.of("welcome")
        self.run = True
        threading.Thread(target=self._pos, daemon=True).start()

    def _pos(self):
        while self.run:
            try:
                self.c.send(t="pos", x=self.x, y=5.25, z=self.z, yaw=0.0, pitch=0.0, st=self.st, lr=0.0, sh=self.sh, wd=0.0, rn=self.rain, seg=list(SEG))
            except OSError:
                return
            time.sleep(0.1)

    def bites(self):
        with self.c.cv:
            return sum(1 for _, m in self.c.msgs if m.get("t") == "cdamage")


D = Path(tempfile.mkdtemp())
env = dict(os.environ, PW_BIND="127.0.0.1", PW_HUB_PORT=str(PORT), PW_DATA=str(D), WORLD_testwelt="test", PW_DODGE="0")
hub = subprocess.Popen([sys.executable, str(HUB)], env=env, stderr=open(D / "hub.log", "a"))
players = []
try:
    wait_listening(PORT)
    create = {"seed": 1, "gen": {"size_m": 1100.0, "resolution": 257, "max_height_m": 110.0, "sea_fraction": 0.4, "islands": "types1"}}
    a = Player("Anna", "aaaa1111", 502.5, create=create)
    players.append(a)
    b = Player("Ben", "bbbb2222", 497.5)
    b.sh = True
    players.append(b)
    ent = ember()
    ent.update({"hx": 500.0, "hz": 500.0, "x": 500.0, "z": 500.0})
    a.c.send(t="creature_init", seg=list(SEG), list=[ent])
    t0 = time.time()
    while time.time() - t0 < 12.0 and (a.bites() == 0 or b.bites() == 0):
        time.sleep(0.1)
    print("METRIC 5 Segment %s: cdamage Anna %d, Ben (Schild) %d" % (SEG, a.bites(), b.bites()))
    check("5 Koop: beide werden vom selben Stoss getroffen, auch mit Schild", a.bites() >= 1 and a.bites() == b.bites(), "%d %d" % (a.bites(), b.bites()))
    with a.c.cv:
        n = len(a.c.msgs)
    a.rain = True
    t0 = time.time()
    death = {}
    while time.time() - t0 < 30.0 and not death:
        time.sleep(0.2)
        with a.c.cv:
            death = next((m for _, m in a.c.msgs[n:] if m.get("t") == "chit" and m.get("killed")), {})
    took = time.time() - t0
    got = {}
    if death.get("loot"):
        a.x, a.z = float(death["x"]) + 0.5, float(death["z"])
        time.sleep(0.6)
        with a.c.cv:
            n = len(a.c.msgs)
        a.c.send(t="loot_take", id=death["loot"])
        time.sleep(0.8)
        with a.c.cv:
            got = next((m for _, m in a.c.msgs[n:] if m.get("t") == "loot"), {})
    print("METRIC 5 Regen: Todesmeldung nach %.1f s, Beute %s" % (took, got.get("item")))
    check("5 Regen: nach 20 +- 1,5 s erloschen, Glutstein faellt und ist abholbar", bool(death) and abs(took - 20.0) <= 1.5 and got.get("item") == "ember_stone", "%.1f %s" % (took, got))
finally:
    for pl in players:
        pl.run = False
    hub.terminate()
    hub.wait()
print("ZUSAMMENFASSUNG", fails, "Fehler")
print("T334 " + ("OK" if fails == 0 else "ROT"))
sys.exit(1 if fails else 0)
