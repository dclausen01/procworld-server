#!/usr/bin/env python3
"""T306: Gegner je Inseltyp - Praegung im Hub (creature_sim direkt und ein echter Hub mit zwei Bots auf einer Nordinsel).
Tabelle island_enemies.py (gleich scripts/island_enemies.gd im Client, docs/plan-zukunft.md 5.1b).
 1 Leben Steinlaeufer Variante B: Heimat 10, Nord 12, Tropen 8,5, Fels 13, Vulkan 14, Moor/Mischwald 10.
 2 Deckel: Bergriese Variante D auf dem Vulkan 40 x 2,0 x 1,4 = 112 -> 100 (x2,5); Schaden-Faktor D x Vulkan 1,6 x 1,3 = 2,08 -> 2,0.
 3 Steinhaut (Fels): voller Pfeil (3) nimmt 1,5, Axt (2) nimmt 2; Heimat: Pfeil 3.
 4 Tempo: Steinlaeufer jagt auf dem Fels 0,85 x, in den Tropen 1,15 x so weit wie auf der Heimat (5 s, gleicher Aufbau).
 5 Lauern (Mischwald): tags bemerkt die Nachtkreatur den Spieler aus 7 m (Sicht 8 statt 5); Heimat aus 7 m nicht.
 6 Nord: auch tagsueber wach - Nachtkreatur jagt tags aus 15 m (Nachtsicht 22); Heimat nicht.
 7 Nebelgaenger (Moor): Nachtkreatur weicht 35 von 100 Pfeilen aus (25 + 10); Heimat 25.
 8 Heimat: alle Werte wie vor T306 (Leben aller Arten in allen Varianten gleich der alten Formel).
 9 Koop: zwei Bots auf einer Nordinsel (Welt-Seed 1, Segment (1,-1)) sehen denselben Lebensstand 12 eines Steinlaeufers (Hub).
Gegenprobe: am Stand vor T306 ist die Pruefung rot (ueberall 10 Leben, keine Steinhaut, kein Tempo).
Aufruf: island_enemies_test.py [--hub PFAD/hub.py]"""
import math
import os
import random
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
from hub_test import C, wait_listening  # noqa: E402

PORT = 18851
fails = 0


def check(name, ok, info=""):
    global fails
    print("CHECK %s %s %s" % (name, "OK  " if ok else "FAIL", info))
    fails += 0 if ok else 1


def sim(entries, isle):
    try:
        return cs.CreatureSim(entries, seed=3, isle=isle)
    except TypeError:   # Stand vor T306: kein Inseltyp
        return cs.CreatureSim(entries, seed=3)


def one(kind, isle, var=1, x=0.0, z=0.0):
    return sim([{"kind": kind, "hx": 0.0, "hz": 0.0, "x": x, "z": z, "var": var}], isle)


# ---- 1 Leben
want = {"heimat": 10.0, "nord": 12.0, "tropen": 8.5, "fels": 13.0, "vulkan": 14.0, "moor": 10.0, "mischwald": 10.0}
got = {k: one("runner", k).list[0].max_hp() for k in want}
print("METRIC 1 Leben Steinlaeufer B: %s" % got)
check("1 Steinlaeufer B: Heimat 10, Nord 12, Tropen 8,5, Fels 13, Vulkan 14", got == want, str(got))

# ---- 2 Deckel
g = one("giant", "vulkan", var=3).list[0].max_hp()
try:
    import island_enemies as ie
    dmg = ie.dmg_factor("vulkan", 1.6)
except ImportError:
    dmg = 1.6
print("METRIC 2 Riese D Vulkan %s Leben, Schaden-Faktor D x Vulkan %s" % (g, dmg))
check("2 Deckel Leben: Riese D auf dem Vulkan 112 -> 100", g == 100.0, str(g))
check("2 Deckel Schaden: D x Vulkan 2,08 -> 2,0", abs(dmg - 2.0) < 1e-9, str(dmg))

# ---- 3 Steinhaut
res = {}
for isle in ("fels", "heimat"):
    s = one("runner", isle, x=3.0)
    h0 = s.list[0].hp
    s.list[0].dbag = [False] * 100   # kein Ausweichen (T161) - hier zaehlt nur der Schaden
    s.arrow_hit(0, 3.0, 10.0, 0.0)
    h1 = s.list[0].hp
    s2 = one("runner", isle, x=1.0)
    cs.R_DODGE, old_rd = 0.0, cs.R_DODGE
    s2.hit(0, 2, 0.0, 0.0)
    cs.R_DODGE = old_rd
    res[isle] = (round(h0 - h1, 2), round(s2.list[0].max_hp() - s2.list[0].hp, 2))
print("METRIC 3 Schaden (Pfeil 3, Axt 2): %s" % res)
check("3 Steinhaut: Pfeil 3 -> 1,5 auf dem Fels, Axt 2 unveraendert; Heimat Pfeil 3", res["fels"] == (1.5, 2.0) and res["heimat"] == (3.0, 2.0), str(res))


# ---- 4 Tempo (Jagd 5 s, Spieler weit genug weg, damit niemand ankommt)
def chase_dist(isle):
    s = one("runner", isle)
    p = {"id": 1, "x": 20.0, "z": 0.0, "sh": False}
    for _ in range(50):
        s.tick(0.1, [p], True, [])
        p["x"] = max(p["x"], s.list[0].x + 12.0)   # weicht zurueck
    return math.hypot(s.list[0].x, s.list[0].z)


base = chase_dist("heimat")
rf, rt = chase_dist("fels") / base, chase_dist("tropen") / base
print("METRIC 4 Jagdweg 5 s Heimat %.2f m, Fels x%.3f, Tropen x%.3f" % (base, rf, rt))
check("4 Tempo: Fels 0,85 x, Tropen 1,15 x (+-0,02)", abs(rf - 0.85) <= 0.02 and abs(rt - 1.15) <= 0.02, "%.3f / %.3f" % (rf, rt))


# ---- 5 / 6 Sicht tags
def notices(isle, d):
    s = one("", isle)
    p = {"id": 1, "x": d, "z": 0.0, "sh": False}
    for _ in range(20):
        s.tick(0.1, [p], False, [])
    return s.list[0].state == "chase"


r5 = (notices("mischwald", 7.0), notices("heimat", 7.0))
r6 = (notices("nord", 15.0), notices("heimat", 15.0))
print("METRIC 5 tags aus 7 m: Mischwald %s, Heimat %s; 6 tags aus 15 m: Nord %s, Heimat %s" % (r5 + r6))
check("5 Lauern: tags aus 7 m bemerkt (Mischwald), Heimat nicht", r5 == (True, False), str(r5))
check("6 Nord: auch tagsueber wach (15 m), Heimat nicht", r6 == (True, False), str(r6))

# ---- 7 Nebelgaenger: Ausweichbeutel
cnt = {}
for isle in ("moor", "heimat"):
    c = one("", isle).list[0]
    n = 0
    for _ in range(100):
        n += 1 if cs.CreatureSim._dodge_roll(c) else 0
    cnt[isle] = n
print("METRIC 7 Ausweichen je 100 Pfeile: %s" % cnt)
check("7 Nebelgaenger: Moor 35 von 100, Heimat 25", cnt == {"moor": 35, "heimat": 25}, str(cnt))

# ---- 8 Heimat wie vorher
dev = 0.0
base_hp = {"": 6, "runner": 10, "guard": 14, "wolf": 8, "giant": 40}
for k, b in base_hp.items():
    for v in range(4):
        e = {"kind": k, "hx": 0.0, "hz": 0.0, "x": 0.0, "z": 0.0, "var": v}
        if k == "guard":
            e.update(site="r", gx=0.0, gz=0.0)
        dev = max(dev, abs(sim([e], "heimat").list[0].max_hp() - round(b * cs.VAR_HP[v], 1)))
check("8 Heimat: Leben aller Arten und Varianten wie vorher (Abweichung 0)", dev == 0.0, "%.2f" % dev)


# ---- 9 Koop auf einer Nordinsel (echter Hub)
class Player:
    def __init__(self, name, pid, create=None):
        self.c = C("127.0.0.1", PORT)
        m = dict(t="join", name=name, welt="testwelt", passwort="test", pid=pid, seg=[1, -1])
        if create:
            m["create"] = create
        self.c.send(**m)
        self.welcome = self.c.of("welcome")
        self.run = True
        threading.Thread(target=self._pos, daemon=True).start()

    def _pos(self):
        while self.run:
            try:
                self.c.send(t="pos", x=500.0, y=5.25, z=500.0, yaw=0.0, pitch=0.0, st="walk", lr=0.0, sh=False, seg=[1, -1])
            except OSError:
                return
            time.sleep(0.1)

    def hp(self, i):
        """Letzter Lebensstand von Kreatur i: aus den creatures-Meldungen, sonst aus dem Segmentstand im welcome (ruhende Tiere melden sich nicht)."""
        with self.c.cv:
            en = [e for ts, m in self.c.msgs if m.get("t") == "creatures" for e in m["list"] if e[0] == i]
        if not en:
            en = [e for e in (self.welcome.get("creatures") or []) if e[0] == i]
        return en[-1][6] if en else None


D = Path(tempfile.mkdtemp())
env = dict(os.environ, PW_BIND="127.0.0.1", PW_HUB_PORT=str(PORT), PW_DATA=str(D), WORLD_testwelt="test", PW_DODGE="0")
hub = subprocess.Popen([sys.executable, str(HUB)], env=env, stderr=open(D / "hub.log", "a"))
players = []
try:
    wait_listening(PORT)
    create = {"seed": 1, "gen": {"size_m": 1100.0, "resolution": 257, "max_height_m": 110.0, "sea_fraction": 0.4, "islands": "types1"}}
    a = Player("Anna", "aaaa1111", create)
    players.append(a)
    a.c.send(t="creature_init", seg=[1, -1], list=[{"kind": "runner", "hx": 100.0, "hz": 100.0, "x": 100.0, "z": 100.0, "yaw": 0.0, "grid": "1" * 361, "var": 1}])
    b = Player("Ben", "bbbb2222")
    players.append(b)
    end = time.time() + 6.0   # Ben bekommt den Stand mit dem naechsten Schub (bis zu einigen Sekunden nach dem Beitritt)
    while time.time() < end and (a.hp(0) is None or b.hp(0) is None):
        time.sleep(0.1)
    ha, hb = a.hp(0), b.hp(0)
    print("METRIC 9 Nordinsel: Anna sieht %s, Ben %s Leben" % (ha, hb))
    check("9 Koop Nordinsel: beide sehen denselben Lebensstand 12", ha == 12 and hb == 12, "%s / %s" % (ha, hb))
finally:
    for p in players:
        p.run = False
    hub.terminate()
    hub.wait()
print("ZUSAMMENFASSUNG", fails, "Fehler")
sys.exit(1 if fails else 0)
