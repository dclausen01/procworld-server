#!/usr/bin/env python3
"""T312: Suchen an der letzten Sichtung, Rueckzug bei wenig Leben (Hub, creature_sim direkt, 10 Hz).
A Sichtverlust (20 Faelle, Nachtkreatur, Nacht): der Spieler weicht seitlich aus und ist dann weg (Heimstein-Sprung auf die Gegenseite, 58 m). Die Kreatur
  erreicht die letzte Sichtung (<= 2 m, Weg dorthin >= 4 m) in 20 von 20 Faellen und sucht dort 8,0 +- 0,5 s.
  Gegenprobe Wolf im tiefen Wasser (T153): Spur weg, kein Weg zur letzten Sichtung.
B Nachtkreatur auf 1 von 6 Leben: entfernt sich in 8 s >= 15 m vom Spieler; nach 60 s (Spieler weg) wieder 6 Leben.
C Grenzfall Steinlaeufer: genau 25 % (2,5 von 10) flieht, 3 nicht (Pfeil reizt wie bisher, T224).
D Waechter und Riese auf 1 Leben fliehen nicht.
E Ein fliehendes Tier, das getroffen wird, flieht weiter (kein Betaeuben, kein Angriff).
Aufruf: ai_retreat_test.py"""
import math
import os
import sys
from pathlib import Path

os.environ["PW_DODGE"] = "0"
HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
import creature_sim as cs  # noqa: E402

fails = 0
DT = 0.1


def check(name, ok, info=""):
    global fails
    print("CHECK %s %s %s" % (name, "OK  " if ok else "FAIL", info))
    fails += 0 if ok else 1


def run(sim, p, secs, fn=None):
    t = 0.0
    while t < secs - 1e-6:
        sim.tick(DT, [p] if p else [], True, [])
        t += DT
        if fn and fn(t):
            break
    return t


# ---- A: Sichtverlust
reached, durs, ways = 0, [], []
for k in range(20):
    a = k * math.tau / 20.0
    ux, uz = math.cos(a), math.sin(a)
    sim = cs.CreatureSim([{"kind": "", "hx": 0.0, "hz": 0.0, "x": 0.0, "z": 0.0}], seed=100 + k)
    c = sim.list[0]
    p = {"id": 1, "x": ux * 14.0, "z": uz * 14.0, "sh": False}
    run(sim, p, 0.5)
    for n in range(15):   # seitlich ausweichen, 1,5 s mit 4 m/s
        p["x"] += -uz * 0.4
        p["z"] += ux * 0.4
        sim.tick(DT, [p], True, [])
    last = (p["x"], p["z"])
    p["x"], p["z"] = -ux * 58.0, -uz * 58.0   # weg
    x0, z0 = c.x, c.z
    t_arr = [None]
    t_end = [None]
    mind = [1e9]

    def watch(t):
        d = math.hypot(c.x - last[0], c.z - last[1])
        mind[0] = min(mind[0], d)
        if t_arr[0] is None and c.prov_s >= 0.0:
            t_arr[0] = t
        if t_arr[0] is not None and t_end[0] is None and c.prov is None:
            t_end[0] = t
            return True
        return False
    run(sim, p, 25.0, watch)
    way = math.hypot(x0 - last[0], z0 - last[1])
    ok = mind[0] <= 2.0 and t_end[0] is not None
    reached += 1 if ok else 0
    ways.append(round(way, 1))
    if t_arr[0] is not None and t_end[0] is not None:
        durs.append(round(t_end[0] - t_arr[0], 2))
print("METRIC A erreicht %d von 20, Weg zur Sichtung %s m, Suchdauer %s s" % (reached, ways[:6], durs[:6]))
check("A Sichtverlust: letzte Sichtung (<= 2 m) in 20 von 20 Faellen erreicht", reached == 20, "%d" % reached)
check("A Weg zur Sichtung >= 4 m (nicht schon dort)", min(ways) >= 4.0, "%.1f m" % min(ways))
check("A Suchdauer 8,0 +- 0,5 s", len(durs) == 20 and all(abs(d - cs.PROV_SEARCH_S) <= 0.5 for d in durs), "%s .. %s" % (min(durs or [0]), max(durs or [0])))

# Gegenprobe der Ausnahme: Wolf, Spieler im tiefen Wasser -> Spur weg, keine Suche
sim = cs.CreatureSim([{"kind": "wolf", "hx": 0.0, "hz": 0.0, "x": 0.0, "z": 0.0}], seed=7)
w = sim.list[0]
p = {"id": 1, "x": 10.0, "z": 0.0, "sh": False}
run(sim, p, 1.0)
p["dw"] = True
went = [False]
states = set()
run(sim, p, 6.0, lambda t: went.__setitem__(0, went[0] or w.prov is not None) or states.add(w.state) or False)
check("A Wolf im tiefen Wasser: Spur weg (return), keine Suche (T153 bleibt)", not went[0] and "return" in states, "%s, Suche %s" % (sorted(states), went[0]))

# ---- B: Nachtkreatur auf 1 von 6 Leben
sim = cs.CreatureSim([{"kind": "", "hx": 0.0, "hz": 0.0, "x": 2.0, "z": 0.0}], seed=11)
c = sim.list[0]
p = {"id": 1, "x": 0.0, "z": 0.0, "sh": False}
c.state, c.hp = "chase", 2.0
r = sim.hit(0, 1, 0.0, 0.0)
st0 = c.state
run(sim, p, 8.0)
d8 = math.hypot(c.x - p["x"], c.z - p["z"])
p2 = {"id": 1, "x": 100.0, "z": 0.0, "sh": False}   # Spieler geht weg
hp_t = []
run(sim, p2, 60.0, lambda t: hp_t.append((round(t, 1), c.hp)) and False)
print("METRIC B Treffer %s -> Zustand %s; nach 8 s %.2f m vom Spieler; Leben nach 60 s %.1f (Verlauf %s)" % (r.get("hp"), st0, d8, c.hp, [h for t, h in hp_t if t % 10 == 0][:7]))
check("B 1 von 6 Leben: flieht", st0 == "flee", st0)
check("B entfernt sich in 8 s >= 15 m vom Spieler", d8 >= 15.0, "%.2f m" % d8)
check("B nach 60 s wieder 6 Leben (1 je 10 s)", c.hp == 6.0, "%.1f" % c.hp)

# ---- C: Grenzfall genau 25 %
for hp0, dmg, want in ((3.5, 1.0, "flee"), (4.0, 1.0, "chase")):   # Pfeil: kein Betaeuben (T224), also Verfolgung
    sim = cs.CreatureSim([{"kind": "runner", "hx": 0.0, "hz": 0.0, "x": 3.0, "z": 0.0}], seed=13)
    c = sim.list[0]
    c.hp = hp0
    r = sim.arrow_hit(0, dmg, 15.0, 0.0)
    print("METRIC C Steinlaeufer %.1f - %.1f = %s -> %s" % (hp0, dmg, r.get("hp"), c.state))
    check("C Steinlaeufer auf %.1f von 10: %s" % (hp0 - dmg, "flieht" if want == "flee" else "flieht nicht"), c.state == want, c.state)

# ---- D: Waechter und Riese fliehen nicht
sim = cs.CreatureSim([{"kind": "guard", "site": "r", "hx": 0.0, "hz": 0.0, "x": 0.0, "z": 0.0, "gx": 0.0, "gz": 0.0, "awake": True},
                      {"kind": "giant", "hx": 50.0, "hz": 0.0, "x": 50.0, "z": 0.0}], seed=17)
g, gi = sim.list
g.hp, gi.hp = 2.0, 2.0
sim.hit(0, 1, 1.0, 0.0)
sim.arrow_hit(1, 1.0, 60.0, 0.0)
run(sim, {"id": 1, "x": 2.0, "z": 0.0, "sh": False}, 3.0)
print("METRIC D Waechter %.1f Leben -> %s, Riese %.1f -> %s" % (g.hp, g.state, gi.hp, gi.state))
check("D Waechter auf 1 Leben flieht nicht", g.state != "flee" and g.hp == 1.0, g.state)
check("D Riese auf 1 Leben flieht nicht", gi.state != "flee" and gi.hp == 1.0, gi.state)

# ---- E: getroffen auf der Flucht
sim = cs.CreatureSim([{"kind": "wolf", "hx": 0.0, "hz": 0.0, "x": 2.0, "z": 0.0}], seed=19)
c = sim.list[0]
c.hp = 3.0
p = {"id": 1, "x": 0.0, "z": 0.0, "sh": False}
sim.hit(0, 1, 0.0, 0.0)   # 2 von 8 = 25 % -> flieht
run(sim, p, 1.0)
s1 = c.state
r = sim.arrow_hit(0, 0.5, 0.0, 0.0)
atk = [0]
run(sim, p, 2.0, lambda t: atk.__setitem__(0, atk[0] + (1 if c.atk else 0)) or False)
print("METRIC E Wolf %s, Pfeil -> %s Leben, Zustand %s, Angriffsphasen %d" % (s1, r.get("hp"), c.state, atk[0]))
check("E getroffen auf der Flucht: flieht weiter, kein Angriff", s1 == "flee" and c.state == "flee" and atk[0] == 0 and r.get("hp") == 1.5, c.state)
print("ZUSAMMENFASSUNG", fails, "Fehler")
sys.exit(1 if fails else 0)
