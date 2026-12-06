#!/usr/bin/env python3
"""T313: Gruppen stimmen sich ab - einer greift an, die anderen flankieren (Hub, creature_sim direkt, 10 Hz wie hub.CREATURE_TICK_S).
Abnahme ueber ai_metrics.py (gleicher Lauf wie T310/T311, Seed 1) plus Grenzfaelle:
- Nachtkreatur, 3 Kreaturen: kleinster Winkelabstand der drei um den Spieler im Mittel >= 90 Grad (alter Stand 14,5 Grad),
- Nachtkreatur/Steinlaeufer/Wolf: hoechstens 2 verschiedene Kreaturen treffen in derselben Sekunde (100 % der Sekunden; alter Stand 3),
- Rollenwechsel nach Zeit alle 4-6 s (Zeitstempel in CreatureSim.role_log),
- Angreifer getroffen -> ein anderer ist <= 1 s spaeter Angreifer und kommt naeher,
- Grenzfall zwei Arten: 2 Woelfe + 2 Nachtkreaturen um einen Spieler -> zwei Gruppen, keine Rolle quer ueber die Arten,
- Koop: zwei Spieler 16 m auseinander, vier Woelfe -> zwei Gruppen (je Spieler), jede <= 3 aktiv; 4 Woelfe gegen 1 Spieler: 1 Angreifer, 2 Flankierer,
  1 wartet, 60 s lang nie mehr als 2 Treffer in derselben Sekunde,
- Grenzfall Wand: Spieler mit dem Ruecken an einer 8-m-Wand, drei Nachtkreaturen, 30 s: keine Kreatur > 1 s an der Wand (Platz hinter der Wand
  wird auf den naechsten freien Platz verlegt),
- deterministisch (zweimal derselbe Verlauf).
Gegenprobe: am alten Stand (ohne Gruppen) ist die Pruefung rot (Winkel, Treffer, Rollen).
Aufruf: t313_test.py"""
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


def roles(sim):
    return [getattr(c, "role", "") for c in sim.list]


# ---- 1. Messstand (Seed 1)
rows = {r["kind"]: r for r in ai_metrics.run(1)}
night = rows["-"]
print("METRIC Nachtkreatur: Winkel der drei %.1f Grad (n=%d), Treffer je s hoechstens %d, Rollenwechsel %s" % (
    night.get("sep3", float("nan")), night.get("n_sep3", 0), night.get("hit_max", -1), night.get("sw", [])[:5]))
check("Nachtkreatur: Winkelabstand der drei im Mittel >= 90 Grad", night.get("sep3", 0.0) >= 90.0, "%.1f Grad" % night.get("sep3", 0.0))
for k in ("-", "runner", "wolf"):
    r = rows[k]
    check("%s: hoechstens 2 Kreaturen treffen in derselben Sekunde (100 %% der Sekunden)" % r["name"],
          r.get("hit_max", 99) <= 2 and r.get("hit_ok", 0.0) >= 100.0 - 1e-9, "max %d, %.1f %% von %d s" % (r.get("hit_max", -1), r.get("hit_ok", 0.0), r.get("hit_secs", 0)))
    sw = r.get("sw", [])
    check("%s: Rollenwechsel nach Zeit alle 4-6 s (Log)" % r["name"], len(sw) >= 10 and all(4.0 - 1e-6 <= s <= 6.0 + 0.1 + 1e-6 for s in sw),
          ("%d Wechsel, %.2f-%.2f s" % (len(sw), min(sw), max(sw))) if sw else "keine")


def sim_with(entries, seed=3):
    return cs.CreatureSim(entries, seed=seed)


def night_at(x, z, kind=""):
    return {"kind": kind, "hx": x, "hz": z, "x": x, "z": z, "yaw": 0.0}


# ---- 2. Angreifer getroffen -> ein anderer rueckt nach (<= 1 s)
sim = sim_with([night_at(0.0, 6.0), night_at(1.5, 6.5), night_at(-1.5, 6.5)])
pl = {"id": 1, "x": 0.0, "z": 0.0, "sh": False}
atk = None
for n in range(80):   # anlaufen lassen, bis der Angreifer in Schlagweite ist
    sim.tick(0.1, [pl], True, [])
    rl = roles(sim)
    if "atk" in rl:
        a = sim.list[rl.index("atk")]
        if math.hypot(a.x, a.z) <= cs.ATTACK_R + 0.3:
            atk = a.i
            break
check("Treffer: ein Angreifer steht in Schlagweite (Aufbau)", atk is not None, "")
stepped, closer = None, False
if atk is not None:
    sim.list[atk].hp = 99   # nicht toeten, nicht fliehen lassen
    res = sim.hit(atk, 1, pl["x"], pl["z"])
    d0 = {c.i: math.hypot(c.x, c.z) for c in sim.list}
    for n in range(10):   # 1 s
        sim.tick(0.1, [pl], True, [])
        rl = roles(sim)
        if "atk" in rl and rl.index("atk") != atk and stepped is None:
            stepped = (n + 1) * 0.1
            new = rl.index("atk")
    if stepped is not None:
        for n in range(10):
            sim.tick(0.1, [pl], True, [])
        closer = math.hypot(sim.list[new].x, sim.list[new].z) < d0[new] - 0.3 or sim.list[new].atk != ""
check("Treffer: ein anderer ist <= 1 s spaeter Angreifer und rueckt naeher", stepped is not None and stepped <= 1.0 + 1e-6 and closer,
      ("nach %.1f s" % stepped) if stepped is not None else "kein Wechsel")

# ---- 3. Zwei Arten: keine gemeinsame Gruppe
sim = sim_with([night_at(0.0, 7.0), night_at(2.0, 7.0), night_at(0.0, -7.0, "wolf"), night_at(2.0, -7.0, "wolf")])
pl = {"id": 1, "x": 0.0, "z": 0.0, "sh": False}
mixed = 0
seen = set()
for n in range(100):
    sim.tick(0.1, [pl], True, [])
    for key in getattr(sim, "packs", {}):
        seen.add(key)
    for k in ("", "wolf"):
        rl = [c.role for c in sim.list if c.kind() == k and getattr(c, "role", "")]
        if rl and rl.count("atk") != 1:
            mixed += 1
kinds = sorted({k[1] for k in seen})
check("Zwei Arten: je Art eine eigene Gruppe mit genau einem Angreifer", kinds == ["", "wolf"] and mixed == 0, "Gruppen %s, Takte ohne genau einen Angreifer je Art %d" % (kinds, mixed))


# ---- 4. Koop: zwei Spieler, vier Woelfe
def wolves(pos):
    return [night_at(x, z, "wolf") for x, z in pos]


sim = sim_with(wolves([(-8.0, 6.0), (-6.0, 6.0), (8.0, 6.0), (6.0, 6.0)]))
p1, p2 = {"id": 1, "x": -8.0, "z": 0.0, "sh": False}, {"id": 2, "x": 8.0, "z": 0.0, "sh": False}
max_active, groups_seen = 0, set()
for n in range(150):
    sim.tick(0.1, [p1, p2], True, [])
    for key in getattr(sim, "packs", {}):
        groups_seen.add(key[0])
    for pid in (1, 2):
        act = [c for c in sim.list if getattr(c, "pack", None) and c.pack[0] == pid and c.role in ("atk", "flank")]
        max_active = max(max_active, len(act))
check("Koop: vier Woelfe, zwei Spieler -> zwei Gruppen, jede <= 3 aktiv", groups_seen == {1, 2} and 0 < max_active <= 3, "Gruppen je Spieler %s, aktiv hoechstens %d" % (sorted(groups_seen), max_active))

sim = sim_with(wolves([(0.0, 8.0), (3.0, 8.0), (-3.0, 8.0), (0.0, 11.0)]))
pl = {"id": 1, "x": 0.0, "z": 0.0, "sh": False}
hits, mix = [], set()
t = 0.0
for n in range(600):
    res = sim.tick(0.1, [pl], True, [])
    t += 0.1
    for ev in res[1]:
        if ev[0] in ("cdamage", "cblock"):
            hits.append((t, ev[1]))
    rl = sorted(r for r in roles(sim) if r)
    if len(rl) == 4:
        mix.add(tuple(rl))
    for c in sim.list:   # Leben auffuellen: 60 s Dauerangriff ohne Tod und ohne Flucht
        c.hp = max(c.hp, 6)
worst = max([len({i for (th, i) in hits if t0 <= th < t0 + 1.0 - 1e-9}) for t0, _ in hits] or [0])
check("Rudel 4 Woelfe gegen 1 Spieler: 1 Angreifer, 2 Flankierer, 1 wartet", ("atk", "flank", "flank", "wait") in mix, "Rollen %s" % sorted(mix)[:3])
check("Rudel 4 Woelfe gegen 1 Spieler: 60 s nie mehr als 2 Treffer in derselben Sekunde", 0 < len(hits) and worst <= 2, "%d Treffer, hoechstens %d je s" % (len(hits), worst))

# ---- 5. Wand: Platz hinter der Wand wird verlegt, niemand steht fest
MODS = json.load(open(HERE / "modules.json"))["modules"]
walls = creature_walls.Walls([{"id": "wall", "pos": [-2.0, 0.0, 0.0], "rot": 0}, {"id": "wall", "pos": [2.0, 0.0, 0.0], "rot": 0}], MODS)


def wall_run(seed):
    sim = sim_with([night_at(0.0, 10.0), night_at(3.0, 10.0), night_at(-3.0, 10.0)], seed)
    sim.walls = walls
    pl = {"id": 1, "x": 0.0, "z": 0.6, "sh": False}
    stuck, worst, last, trace = [0.0] * 3, [0.0] * 3, [(c.x, c.z) for c in sim.list], []
    for n in range(300):
        sim.tick(0.1, [pl], True, [])
        for k, c in enumerate(sim.list):
            near = abs(c.z) < 0.125 + c.body_r() + 0.1 and abs(c.x) < 4.0 + c.body_r()
            moved = math.hypot(c.x - last[k][0], c.z - last[k][1])
            stuck[k] = stuck[k] + 0.1 if near and moved < 0.005 and not c.atk else 0.0
            worst[k] = max(worst[k], stuck[k])
            last[k] = (c.x, c.z)
            trace.append((round(c.x, 3), round(c.z, 3), c.atk, getattr(c, "role", "")))
            behind = c.z < -0.2   # hinter die Wand kommt keiner (der Weg ginge 4 m um das Wandende)
            if behind:
                worst[k] = max(worst[k], 99.0)
    return worst, trace


w1, t1 = wall_run(5)
w2, t2 = wall_run(5)
check("Wand: keine Kreatur > 1 s an der Wand, keine dahinter", max(w1) <= 1.0 + 1e-6, "%.1f / %.1f / %.1f s" % tuple(w1))
check("Wand: deterministisch (zweimal derselbe Verlauf)", t1 == t2, "")
print("ZUSAMMENFASSUNG", fails, "Fehler")
sys.exit(1 if fails else 0)
