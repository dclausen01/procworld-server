#!/usr/bin/env python3
"""T509: Abstellort, Verbindungsabriss und Weiterreiten in der Pony-Simulation des Hubs (ohne Netz). Aufruf: t509_test.py"""
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.dont_write_bytecode = True
import pony_sim

G = "1" * (pony_sim.GRID_N ** 2)
fails = 0


def check(name, ok, info=""):
    global fails
    print("CHECK %s %s %s" % (name, "OK  " if ok else "FAIL", info))
    fails += 0 if ok else 1


def sim(**kw):
    d = dict(hx=0.0, hz=0.0, trust=0.9, tame=True, rideable=True, feeds=5, grid=G)
    d.update(kw)
    return pony_sim.PonySim([d], seed=1)


def pl(pid, x, z):
    return {"id": pid, "x": x, "z": z, "speed": 0.0}


def scare(s, x, z, secs=2.0):
    """Hieb und `secs` Sekunden: [Weg gesamt, groesster Schritt]"""
    p = s.list[0]
    s.hit(0, 1, x, z)
    a, big = (p.x, p.z), 0.0
    for _ in range(int(secs * 10)):
        b = (p.x, p.z)
        s.tick(0.1, [pl(1, x, z)])
        big = max(big, math.dist(b, (p.x, p.z)))
    return math.dist(a, (p.x, p.z)), big


s = sim()
p = s.list[0]
check("aufsteigen", s.mount(0, 1, 1.0, 0.0)["ok"])
s.tick(0.1, [pl(1, 300.0, 0.0)])
check("absteigen 300 m entfernt", s.dismount(1, 301.0, 0.0, G)["ok"] and p.x == 301.0, "x %.1f" % p.x)
way, big = scare(s, 300.0, 0.0)
check("erschreckt: weicht aus, kein Sprung zur Herde", way > 1.0 and big < 1.0, "Weg %.1f m, groesster Schritt %.2f m" % (way, big))
q = pony_sim.PonySim(s.to_saved(), seed=1).list[0]
check("Heimat nach dem Speichern am Abstellort", math.dist((q.hx, q.hz), (301.0, 0.0)) < 0.1, "%.0f/%.0f" % (q.hx, q.hz))

s = sim()
s.mount(0, 1, 1.0, 0.0)
s.tick(0.1, [pl(1, 300.0, 0.0)])
s.dismount(1)
way, big = scare(s, 299.0, 0.0)
check("aelterer Client ohne Raster: bleibt stehen, kein Sprung", way < 0.01 and abs(s.list[0].x - 300.0) < 0.1, "Weg %.2f m" % way)
s.mount(0, 1, 300.0, 0.0)
r = s.dismount(1, 9000.0, 0.0, "x" * 5)
check("unsinniger Abstellort und Raster: Stellung unveraendert", r["ok"] and abs(s.list[0].x - 300.0) < 0.1)
s.mount(0, 1, 300.0, 0.0)
check("Abstellort als Text oder NaN: kein Fehler", s.dismount(1, "a", float("nan"), 7)["ok"])

s = sim(x=300.0, z=0.0)
way, big = scare(s, 299.0, 0.0)
check("alter Stand, 300 m entfernt abgestellt: kein Sprung", abs(s.list[0].x - 300.0) < 1.0, "x %.0f" % s.list[0].x)

s = sim()
s.mount(0, 1, 1.0, 0.0)
s.tick(0.1, [pl(1, 200.0, 0.0)])
s.release_rider(1)
check("Abriss: Reiter frei", s.list[0].rider == 0 and s.list[0].state == "calm")
check("Weiterreiten mit neuer Kennung, ohne Stellung", s.mount(0, 2, None, None, resume=True)["ok"])
s.tick(0.1, [pl(3, 0.0, 0.0)])
check("die Stellung darf einen Moment fehlen", s.list[0].rider == 2)
check("zweiter Reiter abgelehnt", not s.mount(0, 3, 200.0, 0.0)["ok"] and not s.mount(0, 3, None, None, resume=True)["ok"])
for _ in range(40):
    s.tick(0.1, [pl(3, 0.0, 0.0)])
check("ohne Stellung nach 4 s wieder frei", s.list[0].rider == 0)
check("Weiterreiten nur auf einem reitbaren Pony", not sim(rideable=False).mount(0, 2, None, None, resume=True)["ok"])
check("Aufsteigen ohne Abriss braucht weiter die Naehe", not s.mount(0, 2, 900.0, 0.0)["ok"])
s = sim()
s.mount(0, 1, 1.0, 0.0)
s.dismount(1, 0.0, 0.0, None)
check("Absteigen an der Herde: Heimat bleibt", (s.list[0].hx, s.list[0].hz) == (0.0, 0.0) and s.list[0].grid == G)
print("T509 %s" % ("OK" if not fails else "ROT (%d)" % fails))
sys.exit(1 if fails else 0)
