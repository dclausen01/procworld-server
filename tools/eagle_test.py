#!/usr/bin/env python3
"""T333: Klippenadler im Hub (creature_sim direkt und ein echter Hub mit zwei Bots auf einer Felsinsel).
 1 Kreist 60 s im Band 25-40 m ueber Grund mit 9 m/s, ohne Sturz bei 45 m Abstand.
 2 Sturz: Vorwarnung 1,0 +- 0,1 s, ein Treffer, danach 1,5 +- 0,1 s am Boden.
 3 Axt in der Luft zaehlt nie (auch nicht senkrecht darunter), am Boden zaehlt sie; Pfeil trifft in der Luft.
 4 Unter einem Dach kein Sturz; Dach waehrend des Schreis: Abbruch.
 5 Gleitflieger in 30 m Hoehe: Treffer, kein Aufsetzen.
 6 Koop (echter Hub): beide sehen denselben Lebensstand; Beute Feder.
Gegenprobe: am Stand ohne T333 rot (Art unbekannt).
Aufruf: eagle_test.py [--hub PFAD/hub.py]"""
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

PORT = 18859
fails = 0


def check(name, ok, info=""):
    global fails
    print("CHECK %s %s %s" % (name, "OK  " if ok else "FAIL", info))
    fails += 0 if ok else 1


def eagle(hx=0.0, hz=0.0):
    return {"kind": "eagle", "hx": hx, "hz": hz, "x": hx + 12.0, "z": hz, "yaw": math.pi / 2, "var": 1}


def sim():
    return cs.CreatureSim([eagle()], seed=3, isle="fels")


def player(x, z=0.0, alt=0.0, roof=False, glide=False, pid=1):
    return {"id": pid, "x": x, "z": z, "yaw": 0.0, "sh": False, "alt": alt, "roof": roof, "glide": glide}


def run(s, p, secs, dt=0.05):
    """[(t, atk, alt, ereignisse)] je Schritt."""
    out = []
    for k in range(int(round(secs / dt))):
        ev = s.tick(dt, [p], False, [])[1]
        c = s.list[0]
        out.append((round((k + 1) * dt, 3), c.atk, c.alt, [e[0] for e in ev], c.x, c.z))
    return out


s = sim()
c = s.list[0]
print("METRIC 0 Art %r, Leben %.1f" % (c.kind(), c.hp))
check("0 Art eagle, 6 Leben x 1,3 (Fels) = 7,8", c.kind() == "eagle" and abs(c.hp - 7.8) < 1e-6, "%s %s" % (c.kind(), c.hp))

log = run(s, player(48.0), 60.0)
alts = [r[2] for r in log]
speeds = [math.hypot(b[4] - a[4], b[5] - a[5]) / 0.05 for a, b in zip(log[100:], log[101:])]
v = sorted(speeds)[len(speeds) // 2]
print("METRIC 1 Hoehe %.1f..%.1f m, Tempo (Median) %.2f m/s" % (min(alts), max(alts), v))
check("1 Flughoehe 25-40 m ueber 60 s, 9 m/s, kein Sturz bei Abstand > 30 m", min(alts) >= 25.0 and max(alts) <= 40.0 and abs(v - 9.0) <= 0.3 and all(r[1] == "" for r in log),
      "%.1f..%.1f %.2f" % (min(alts), max(alts), v))

s = sim()
log = run(s, player(5.0), 12.0)
first = {}
for r in log:
    first.setdefault(r[1], r[0])
t_hit = next((r[0] for r in log if "cdamage" in r[3]), None)
warn = first.get("dive", 0) - first.get("windup", 0)
ground = [r for r in log if r[1] == "ground"]
g_s = first.get("rise", 0) - first.get("ground", 0)
print("METRIC 2 Vorwarnung %.2f s, Treffer bei %s, am Boden %.2f s (Hoehe %.2f)" % (warn, t_hit, g_s, max((r[2] for r in ground), default=-1)))
check("2 Vorwarnung 1,0 +- 0,1 s, dann Treffer", abs(warn - 1.0) <= 0.1 and t_hit is not None and t_hit > first["dive"], "%.2f %s" % (warn, t_hit))
check("2 genau ein Treffer, danach 1,5 +- 0,1 s am Boden", sum("cdamage" in r[3] for r in log) == 1 and abs(g_s - 1.5) <= 0.1, "%.2f" % g_s)

s = sim()
c = s.list[0]
air = s.hit(0, 2, c.x, c.z)
p = player(5.0)
for k in range(400):
    s.tick(0.05, [p], False, [])
    if c.atk == "ground":
        break
on = s.hit(0, 2, p["x"], p["z"])
hp_after = c.hp
run(s, player(48.0), 5.0)
up = s.hit(0, 2, c.x, c.z)
for k in range(6):   # Ausweichen (0,25) ist Zufall: bis ein Pfeil nicht ausgewichen wird
    arrow = s.arrow_hit(0, 3, c.x + 10.0, c.z)
    if not arrow.get("dodged"):
        break
print("METRIC 3 Axt in der Luft %s / %s; am Boden %s; Pfeil in der Luft %s" % (air["reason"] if not air["ok"] else "ok", up.get("reason"), on.get("hp"), arrow.get("hp")))
check("3 Axt in der Luft zaehlt nie, am Boden schon", not air["ok"] and not up["ok"] and on["ok"] and hp_after < 7.8, "%s %s" % (air, on))
check("3 Pfeil trifft in der Luft (Steinhaut: halber Schaden)", arrow["ok"] and not arrow.get("dodged") and abs(arrow["hp"] - (hp_after - 1.5)) < 1e-6, str(arrow))

s = sim()
log = run(s, player(5.0, roof=True), 30.0)
ctl = run(sim(), player(5.0), 30.0)
s = sim()
p = player(5.0)
for k in range(100):
    s.tick(0.05, [p], False, [])
    if s.list[0].atk == "windup":
        break
p["roof"] = True
late = run(s, p, 20.0)
n_roof = sum(r[1] != "" for r in log)
print("METRIC 4 unter Dach %d Angriffsschritte, frei %d; Dach beim Schrei: %s" % (n_roof, sum(r[1] != "" for r in ctl), sorted({r[1] for r in late})))
check("4 unter einem Dach kein Sturz (frei schon), Dach beim Schrei bricht ab",
      n_roof == 0 and any(r[1] == "dive" for r in ctl) and not any("cdamage" in r[3] or r[1] == "dive" for r in late), "")

s = sim()
log = run(s, player(5.0, alt=30.0, glide=True), 6.0)
hits = sum("cdamage" in r[3] for r in log)
print("METRIC 5 Gleiter: %d Treffer, tiefster Punkt %.1f m" % (hits, min(r[2] for r in log)))
check("5 Gleitflieger in 30 m: Treffer, kein Aufsetzen", hits == 1 and min(r[2] for r in log) > 20.0 and not any(r[1] == "ground" for r in log), "%d" % hits)

# ---- 6 echter Hub
SEG = next(((i, j) for i in range(-3, 4) for j in range(-3, 4) if island_types.island_type(1, i, j, {"islands": "types1"}) == "fels"), None)


class Player:
    def __init__(self, name, pid, x, st="walk", create=None):
        self.c = C("127.0.0.1", PORT)
        self.x, self.z, self.st = x, 500.0, st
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
                self.c.send(t="pos", x=self.x, y=5.25, z=self.z, yaw=0.0, pitch=0.0, st=self.st, lr=0.0, sh=False, seg=list(SEG))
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
    a = Player("Anna", "aaaa1111", 505.0, create=create)
    players.append(a)
    b = Player("Ben", "bbbb2222", 530.0)
    players.append(b)
    ent = eagle()
    ent.update({"hx": 500.0, "hz": 500.0, "x": 512.0, "z": 500.0})
    a.c.send(t="creature_init", seg=list(SEG), list=[ent])

    def last(pl):
        with pl.c.cv:
            en = [e for _, m in pl.c.msgs if m.get("t") == "creatures" for e in m["list"] if e[0] == 0]
        return en[-1] if en else None

    def reply(pl, **msg):
        with pl.c.cv:
            n = len(pl.c.msgs)
        pl.c.send(**msg)
        time.sleep(0.4)
        with pl.c.cv:
            return next((m for _, m in pl.c.msgs[n:] if m.get("t") in ("chit", "loot")), {})

    t0 = time.time()
    while time.time() - t0 < 12.0 and (a.bites() == 0 or last(a) is None):
        time.sleep(0.1)
    time.sleep(2.0)
    hit = reply(a, t="arrow_hit", i=0, dmg=2)
    time.sleep(0.5)
    ea, eb = last(a), last(b)
    print("METRIC 6 Segment %s: Bisse Anna %d, Ben %d; Pfeil %s; Stand Anna %s, Ben %s" % (SEG, a.bites(), b.bites(), hit.get("hp"), ea and ea[6], eb and eb[6]))
    check("6 Koop: Sturz trifft, beide sehen denselben Lebensstand (gesunken) und die Hoehe", a.bites() + b.bites() >= 1 and ea and eb and ea[6] == eb[6] == hit.get("hp") and len(ea) >= 8, str((ea, eb, hit)))
    lst = {}
    for k in range(40):
        r = reply(a, t="arrow_hit", i=0, dmg=3)
        lst = r or lst
        if r.get("killed"):
            break
    lid = next(iter((lst.get("loot_for") or {}).values()), lst.get("loot", ""))
    got = {}
    if lid:
        a.x = float(lst.get("x", a.x)) + 0.5
        a.z = float(lst.get("z", 500.0))
        time.sleep(0.6)
        got = reply(a, t="loot_take", id=lid)
    print("METRIC 6 erlegt %s, Beute %s" % (lst.get("killed"), got.get("item")))
    check("6 erlegt: Beute Feder", got.get("item") == "feather", str(got))
finally:
    for pl in players:
        pl.run = False
    hub.terminate()
    hub.wait()
print("ZUSAMMENFASSUNG", fails, "Fehler")
print("T333 " + ("OK" if fails == 0 else "ROT"))
sys.exit(1 if fails else 0)
