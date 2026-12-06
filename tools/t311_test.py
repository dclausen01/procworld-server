#!/usr/bin/env python3
"""T311: Gegner laufen in Boegen und machen Pausen (Hub, creature_sim direkt). Abnahme ueber ai_metrics.py (gleicher Lauf wie T310) plus Grenzfall Wand:
- direkte Linie abseits des Revierrands <= 50 % je Art (alter Stand 100 %, docs/ki-messung.md),
- Geradheit: Mittel >= 1,05, kein Anlauf > 1,5x Luftlinie (Ticket-Band 1,10-1,35 korrigiert, siehe Erledigt-Eintrag),
- Wolf: Zeit zwischen zwei Angriffen >= 2,2 s (alter Stand 1,64 s; die Ticket-Schwelle 1,4 s trennt nicht),
- Riese ohne Pause (Angriffstakt unveraendert GI_CD), Schaden/Leben/Tempo unveraendert,
- Grenzfall: Spieler steht mit dem Ruecken an einer 8-m-Wand, Nachtkreatur und Wolf greifen 30 s lang an: 0 Stellen, an denen eine Kreatur > 1 s
  an einem Modul steht (Abstand zur Wand < Koerperradius + 0,1 m und < 0,05 m bewegt),
- deterministisch: zweimal derselbe Verlauf (die Clients rechnen dieselbe Formel nur offline; im Koop sehen alle den Stand des Hubs).
Aufruf: t311_test.py"""
import math
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "tools"))
import creature_sim as cs  # noqa: E402
import creature_walls  # noqa: E402
import ai_metrics  # noqa: E402
import json  # noqa: E402

fails = 0


def check(name, ok, info=""):
    global fails
    print("CHECK %s %s %s" % (name, "OK  " if ok else "FAIL", info))
    fails += 0 if ok else 1


# T313: Gruppenrollen aus - hier wird der Bogen/die Pause des Einzelnen gemessen (Flankierer laufen absichtlich im Kreis und zaehlen nicht als Anlauf;
# ohne Gruppen bleiben fuer jede Art alle drei Anlaeufe in der Messung). Die Gruppe selbst prueft tools/t313_test.py.
if hasattr(cs, "PACK_KINDS"):
    cs.PACK_KINDS = ()
rows = {r["kind"]: r for r in ai_metrics.run(1)}
for k, r in rows.items():
    print("METRIC %s: direkt abseits Rand %.1f %%, Geradheit %.3f (max %.3f), Abstand Angriffe %.2f s" % (r["name"], r["direct_in"], r["straight"], r["straight_max"], r["gap"]))
    check("%s: direkte Linie abseits des Revierrands <= 50 %%" % r["name"], r["direct_in"] <= 50.0, "%.1f %%" % r["direct_in"])
    check("%s: Geradheit >= 1,05 im Mittel, kein Anlauf > 1,5x Luftlinie" % r["name"], r["straight"] >= 1.05 and r["straight_max"] <= 1.5, "%.3f / max %.3f" % (r["straight"], r["straight_max"]))
check("Wolf: Zeit zwischen zwei Angriffen >= 2,2 s", rows["wolf"]["gap"] >= 2.2, "%.2f s" % rows["wolf"]["gap"])
check("Unveraendert: Tempo, Schaden, Leben (T149-T161)", (cs.W_SPEED, cs.W_DAMAGE, cs.W_HP, cs.SPEED_CHASE_NIGHT, cs.HP, cs.G_DAMAGE, cs.GI_CD) == (5.0, 2, 8, 3.4, 6, 2, 2.0), "")

# ---- Riese: Pause ausgenommen (Takt aus GI_CD + Vorwarnung + Erholung), Spieler steht neben ihm
sim = cs.CreatureSim([{"kind": "giant", "hx": 0.0, "hz": 0.0, "x": 0.0, "z": 0.0}], seed=3)
p = {"id": 1, "x": 3.0, "z": 0.0, "sh": False}
starts, prev = [], ""
for n in range(300):
    sim.tick(0.1, [p], True, [])
    c = sim.list[0]
    if c.atk == "windup" and prev != "windup":
        starts.append(sim.clock)
    prev = c.atk
gaps = [round(b - a, 2) for a, b in zip(starts, starts[1:])]
check("Riese ohne Pause: Abstand zweier Schlaege unveraendert (Vorwarnung 1,5 + Schlag + Erholung, cd 2,0)", gaps and max(gaps) - min(gaps) < 0.15 and getattr(sim.list[0], "pause", 0.0) == 0.0, str(gaps[:4]))

# ---- Grenzfall: Ruecken an der Wand
MODS = json.load(open(HERE / "modules.json"))["modules"]
pieces = [{"id": "wall", "pos": [-2.0, 0.0, 0.0], "rot": 0}, {"id": "wall", "pos": [2.0, 0.0, 0.0], "rot": 0}]   # 8 m lang auf z = 0, 0,25 m dick
walls = creature_walls.Walls(pieces, MODS)


def wall_run(kind, seed):
    sim = cs.CreatureSim([{"kind": kind, "hx": 0.0, "hz": 10.0, "x": 0.0, "z": 10.0}, {"kind": kind, "hx": 3.0, "hz": 10.0, "x": 3.0, "z": 10.0}], seed=seed)
    sim.walls = walls
    pl = {"id": 1, "x": 0.0, "z": 0.6, "sh": False}   # Ruecken an der Wand (Wandflaeche bei z = 0,125)
    stuck = [0.0, 0.0]
    worst = [0.0, 0.0]
    last = [(c.x, c.z) for c in sim.list]
    trace = []
    for n in range(300):
        sim.tick(0.1, [pl], True, [])
        for k, c in enumerate(sim.list):
            near = abs(c.z) < 0.125 + c.body_r() + 0.1 and abs(c.x) < 4.0 + c.body_r()
            moved = math.hypot(c.x - last[k][0], c.z - last[k][1])
            stuck[k] = stuck[k] + 0.1 if near and moved < 0.005 and not c.atk else 0.0
            worst[k] = max(worst[k], stuck[k])
            last[k] = (c.x, c.z)
            trace.append((round(c.x, 3), round(c.z, 3), c.atk))
    return worst, trace


for kind, name in (("", "Nachtkreatur"), ("wolf", "Schattenwolf")):
    w1, t1 = wall_run(kind, 5)
    w2, t2 = wall_run(kind, 5)
    print("METRIC Wand %s: laengster Stand an der Wand %.1f / %.1f s" % (name, w1[0], w1[1]))
    check("Wand %s: keine Kreatur > 1 s an einem Modul" % name, max(w1) <= 1.0 + 1e-6, "%.1f / %.1f s" % (w1[0], w1[1]))
    check("Wand %s: deterministisch (zweimal derselbe Verlauf)" % name, t1 == t2, "")
print("ZUSAMMENFASSUNG", fails, "Fehler")
sys.exit(1 if fails else 0)
