#!/usr/bin/env python3
"""T332: Sumpfechse im Hub (creature_sim direkt und ein echter Hub mit zwei Bots auf einer Moorinsel). Uferkarte kuenstlich: Wasser fuer x < 0.
 1 Spieler 3 m vom Ufer -> Angriff; 6 m -> keiner (Grenze 4: 3,8 ja, 4,3 nein).
 2 Verfolgung an Land endet nach 6 +- 0,5 m, dann heim.
 3 Tempo im Wasser 4,0 +- 0,2, an Land 1,0 +- 0,1.
 4 Boot ueber der Echse: kein Treffer, auch wenn man erst waehrend des Ausholens einsteigt; schwimmend ohne Boot: Treffer.
 5 Vorwarnung: zwischen Ausholen und Treffer >= 0,5 s.
 6 Koop (echter Hub): wer am Ufer steht wird gebissen, wer im Boot sitzt nicht; Beute Echsenhaut.
Gegenprobe: am Stand ohne T332 rot (Art unbekannt).
Aufruf: swamp_lizard_test.py [--hub PFAD/hub.py]"""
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

PORT = 18857
fails = 0


def check(name, ok, info=""):
    global fails
    print("CHECK %s %s %s" % (name, "OK  " if ok else "FAIL", info))
    fails += 0 if ok else 1


def lizard(hx=-2.0, hz=0.0):
    shore = "".join(chr(48 + min(int(round(max(hx + i - 20, 0.0) * 2)), 60)) for j in range(41) for i in range(41))
    return {"kind": "lizard", "hx": hx, "hz": hz, "x": hx, "z": hz, "yaw": 0.0, "var": 1, "shore": shore}


def sim(x=-2.0):
    return cs.CreatureSim([lizard(x)], seed=3, isle="moor")


def player(x, z=0.0, boat=False, pid=1):
    return {"id": pid, "x": x, "z": z, "yaw": 0.0, "sh": False, "boat": boat}


def run(s, p, secs, dt=0.05):
    ev = []
    for k in range(int(round(secs / dt))):
        ev += [(k * dt, e[0]) for e in s.tick(dt, [p], False, [])[1]]
    return ev


def bitten(x, secs=8.0, boat=False):
    s = sim()
    return any(e == "cdamage" for _, e in run(s, player(x, boat=boat), secs)), s.list[0].state


s = sim()
print("METRIC 0 Art %r, Leben %.1f" % (s.list[0].kind(), s.list[0].hp))
check("0 Art lizard mit 12 Leben (Moor)", s.list[0].kind() == "lizard" and abs(s.list[0].hp - 12.0) < 1e-6, "%s %s" % (s.list[0].kind(), s.list[0].hp))
run(s, player(20.0), 20.0)
check("0 ohne Beute lauert sie an der Heimat", abs(s.list[0].x + 2.0) < 1e-6 and s.list[0].state in ("rest", "patrol"), "%.2f %s" % (s.list[0].x, s.list[0].state))

got = {x: bitten(x)[0] for x in (3.0, 3.8, 4.3, 6.0)}
print("METRIC 1 Biss nach Abstand zum Ufer (m): %s" % got)
check("1 3 m vom Ufer Angriff, 6 m keiner", got[3.0] and not got[6.0], str(got))
check("1 Grenze 4 m: 3,8 ja, 4,3 nein", got[3.8] and not got[4.3], str(got))

# ---- 2 Verfolgung an Land
s = sim()
c = s.list[0]
p = player(3.0)
run(s, p, 2.0)
far, t = c.x, 0.0
while t < 25.0:
    p["x"] = min(p["x"] + 1.5 * 0.05, 30.0)
    s.tick(0.05, [p], False, [])
    far = max(far, c.x)
    t += 0.05
print("METRIC 2 weitester Punkt an Land %.2f m, danach bei x=%.2f (%s)" % (far, c.x, c.state))
check("2 Verfolgung an Land endet nach 6 +- 0,5 m", 5.5 <= far <= 6.5, "%.2f" % far)
check("2 danach heim ins Wasser", c.x < 0.0 and c.state in ("return", "rest"), "%.2f %s" % (c.x, c.state))


# ---- 3 Tempo
def speed(start, target, secs=0.5):
    s = sim()
    c = s.list[0]
    c.x, c.z = start
    c.state = "chase"
    x0, z0 = c.x, c.z
    run(s, player(*target), secs)
    return math.hypot(c.x - x0, c.z - z0) / secs


wet, dry = speed((-14.0, 0.0), (-3.0, 0.0)), speed((3.0, -9.0), (3.0, 3.0))
print("METRIC 3 Tempo Wasser %.2f, Land %.2f m/s" % (wet, dry))
check("3 Tempo im Wasser 4,0 +- 0,2, an Land 1,0 +- 0,1", abs(wet - 4.0) <= 0.2 and abs(dry - 1.0) <= 0.1, "%.2f / %.2f" % (wet, dry))

# ---- 4 Boot
boat = bitten(-2.0, 10.0, boat=True)
swim = bitten(-2.0, 10.0)
s = sim()
p = player(-1.0)
for k in range(200):
    s.tick(0.05, [p], False, [])
    if s.list[0].atk == "windup":
        break
p["boat"] = True
late = [e for _, e in run(s, p, 3.0)]
print("METRIC 4 im Boot: Biss %s (%s); schwimmend: %s; Einsteigen beim Ausholen: %s" % (boat[0], boat[1], swim[0], late))
check("4 Boot ueber der Echse: kein Treffer (auch nicht beim Einsteigen im Ausholen); schwimmend: Treffer", not boat[0] and swim[0] and "cdamage" not in late, "%s %s %s" % (boat, swim, late))

# ---- 5 Vorwarnung
s = sim()
p = player(-1.0)
t_wind, t_hit = None, None
for k in range(300):
    ev = s.tick(0.05, [p], False, [])[1]
    if t_wind is None and s.list[0].atk == "windup":
        t_wind = k * 0.05
    if any(e[0] == "cdamage" for e in ev):
        t_hit = k * 0.05
        break
check("5 Vorwarnung: >= 0,5 s zwischen Ausholen und Biss", t_wind is not None and t_hit is not None and t_hit - t_wind >= 0.45, "%s -> %s" % (t_wind, t_hit))

# ---- 6 echter Hub
SEG = next(((i, j) for i in range(-3, 4) for j in range(-3, 4) if island_types.island_type(1, i, j, {"islands": "types1"}) == "moor"), None)


class Player:
    def __init__(self, name, pid, x, st="walk", create=None):
        self.c = C("127.0.0.1", PORT)
        self.x, self.st = x, st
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
                self.c.send(t="pos", x=self.x, y=5.25, z=500.0, yaw=0.0, pitch=0.0, st=self.st, lr=0.0, sh=False, seg=list(SEG))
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
    a = Player("Anna", "aaaa1111", 501.0, create=create)   # Ufer bei x = 500, Echse bei 498
    players.append(a)
    b = Player("Ben", "bbbb2222", 497.0, st="boat")
    players.append(b)
    ent = lizard(-2.0)
    ent.update({"hx": 498.0, "hz": 500.0, "x": 498.0, "z": 500.0})
    a.c.send(t="creature_init", seg=list(SEG), list=[ent])
    time.sleep(5.0)
    na, nb = a.bites(), b.bites()
    print("METRIC 6 Segment %s: Bisse Anna (Ufer) %d, Ben (Boot) %d" % (SEG, na, nb))
    check("6 Koop: Anna am Ufer wird gebissen, Ben im Boot nicht", na >= 1 and nb == 0, "%d / %d" % (na, nb))
    last, got = {}, {}
    for k in range(40):   # zu zweit 18 Leben, sie bewegt sich
        with a.c.cv:
            n = len(a.c.msgs)
        a.c.send(t="chit", i=0, dmg=2)
        time.sleep(0.5)
        with a.c.cv:
            last = next((m for _, m in a.c.msgs[n:] if m.get("t") == "chit"), {})
        if last.get("killed"):
            break
    lid = next(iter((last.get("loot_for") or {}).values()), last.get("loot", ""))
    if lid:
        with a.c.cv:
            en = [e for _, m in a.c.msgs if m.get("t") == "creatures" for e in m["list"] if e[0] == 0]
        a.x = float(en[-1][1]) + 0.5   # hin zur Beute
        time.sleep(0.5)
        with a.c.cv:
            n = len(a.c.msgs)
        a.c.send(t="loot_take", id=lid)
        time.sleep(1.0)
        with a.c.cv:
            got = next((m for _, m in a.c.msgs[n:] if m.get("t") == "loot"), {})
    print("METRIC 6 erlegt %s (letzte Antwort %s), Beute %s" % (last.get("killed"), last.get("reason"), got.get("item")))
    check("6 erlegt: Beute Echsenhaut", got.get("item") == "lizard_skin", str(got))
finally:
    for pl in players:
        pl.run = False
    hub.terminate()
    hub.wait()
print("ZUSAMMENFASSUNG", fails, "Fehler")
print("T332 " + ("OK" if fails == 0 else "ROT"))
sys.exit(1 if fails else 0)
