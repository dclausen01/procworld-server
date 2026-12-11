#!/usr/bin/env python3
"""T358: mehr Gegner - Regeln des Hubs (creature_sim direkt, 10 Hz wie hub.CREATURE_TICK_S).
- harte Grenze 48 je Segment,
- nur nachts vorhandene Gegner: tags verborgen und nicht treffbar, nachts da,
- hoechstens 3 Angreifende im 15-m-Umkreis eines Spielers (mit Mitspieler 4, nie mehr), freie Plaetze ruecken nach, wer getroffen wird ist dran,
- Koop-Skalierung aus T314 bleibt (Leben),
- Balance-Stichprobe: 10 Kaempfe (5 Wolf, 5 Riese) mit der Startausruestung (Axt, 2 Schaden je Hieb, 0,4 s) - keiner unter 3 s, keiner ueber 90 s,
- mit --export DATEI (Ausgabe der Client-Pruefung): die echten Listen je Segment laden, zaehlen, Tag/Nacht ticken, Startabstand.
Gegenprobe: am Stand vor T358 ist die Pruefung rot (64 statt 48, alle greifen an, nichts nur nachts).
Aufruf: enemy_density_check.py [--export renders/t358_export.json]"""
import json
import math
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
import creature_sim as cs  # noqa: E402

fails = 0
DT = 0.1


def check(name, ok, info=""):
    global fails
    print("CHECK %s %s %s" % (name, "OK  " if ok else "FAIL", info))
    fails += 0 if ok else 1


def entry(x, z, kind="", **extra):
    d = {"hx": x, "hz": z, "x": x, "z": z, "yaw": 0.0}
    if kind:
        d["kind"] = kind
    d.update(extra)
    return d


def ring(n, r, kind="", cx=0.0, cz=0.0):
    return [entry(cx + r * math.cos(i * math.tau / n), cz + r * math.sin(i * math.tau / n), kind) for i in range(n)]


def player(i, x, z):
    return {"id": i, "x": x, "z": z, "sh": False}


def engaged(c):
    """Gleichzeitig aktiv: greift an oder jagt und wartet nicht (T313-Rolle "wait" bzw. T358-ueberzaehlig)."""
    if c.state in ("dead", "hidden", "dormant", "stun"):
        return False
    return c.atk != "" or (c.state == "chase" and getattr(c, "role", "") != "wait" and not getattr(c, "crowd", False))


def near_engaged(sim, players):
    """Je Spieler ALLE Angreifenden in seinem 15-m-Umkreis (egal, wen sie jagen)."""
    return [sum(1 for c in sim.list if engaged(c) and math.hypot(p["x"] - c.x, p["z"] - c.z) <= 15.0) for p in players]


def run(sim, players, seconds, night=True):
    peak, hitters, events_all = [0] * len(players), set(), []
    for n in range(int(seconds / DT)):
        _, events = sim.tick(DT, players, night, [])
        peak = [max(a, b) for a, b in zip(peak, near_engaged(sim, players))]
        for e in events:
            events_all.append((n * DT, e))
    return peak, events_all


# ---- 1. harte Grenze
ok48 = True
try:
    cs.CreatureSim.parse(ring(48, 30.0))
except ValueError:
    ok48 = False
try:
    cs.CreatureSim.parse(ring(49, 30.0))
    ok49 = False
except ValueError:
    ok49 = True
check("Grenze je Segment: 48 Kreaturen angenommen, 49 abgelehnt", ok48 and ok49 and cs.MAX_CREATURES == 48, "MAX_CREATURES %d" % cs.MAX_CREATURES)

# ---- 2. nur nachts
lst = ring(8, 25.0) + [dict(e, nacht=True) for e in ring(2, 28.0)]
sim = cs.CreatureSim(lst, seed=3)
p = [player(1, 0.0, 0.0)]
sim.tick(DT, p, False, [])
day = sum(c.state != "hidden" for c in sim.list)
refused = sim.hit(8, 2, sim.list[8].x, sim.list[8].z, pid=1)
sim.tick(DT, p, True, [])
night = sum(c.state != "hidden" for c in sim.list)
check("nur nachts: tags 8 sichtbar, nachts 10 (+25 %)", day == 8 and night == 10, "tags %d, nachts %d" % (day, night))
check("tags verborgene Gegner sind nicht treffbar", refused.get("ok") is False, str(refused.get("reason")))
sim.tick(DT, p, False, [])
check("im Morgengrauen verschwinden sie wieder", sum(c.state == "hidden" for c in sim.list) == 2)

# ---- 3. hoechstens 3 gleichzeitig
for kind, name in (("", "Nachtkreaturen"), ("wolf", "Woelfe")):
    sim = cs.CreatureSim(ring(8, 12.0, kind), seed=5)
    peak, events = run(sim, [player(1, 0.0, 0.0)], 30.0)
    check("8 %s um einen Spieler: nie mehr als 3 Angreifende in 15 m" % name, peak[0] == 3, "Spitze %d" % peak[0])
    who = {e[1] for t, e in events if e[0] == "attack"}
    check("... und es wird trotzdem gekaempft (die drei schlagen zu)", len(events) > 0, "%d Ereignisse" % len(events))
# gemischt (die Rudelregel aus T313 gilt nur je Art)
sim = cs.CreatureSim(ring(3, 10.0) + ring(3, 11.0, "wolf") + ring(2, 9.0, "runner"), seed=5)
peak, _ = run(sim, [player(1, 0.0, 0.0)], 30.0)
check("gemischte Arten: zusammen hoechstens 3", peak[0] == 3, "Spitze %d" % peak[0])
# Nachruecken
sim = cs.CreatureSim(ring(6, 10.0), seed=7)
pl = [player(1, 0.0, 0.0)]
run(sim, pl, 5.0)
for c in sim.list:
    if engaged(c):
        c.state, c.atk, c.respawn, c.hp = "dead", "", 300.0, 0
        break
peak, _ = run(sim, pl, 8.0)
check("faellt einer, rueckt ein Wartender nach (wieder 3)", near_engaged(sim, pl)[0] == 3, "jetzt %d" % near_engaged(sim, pl)[0])
# wer angegriffen wird, ist dran
sim = cs.CreatureSim(ring(6, 10.0), seed=7)
run(sim, pl, 5.0)
idle = [c for c in sim.list if not engaged(c)]
ok = False
if idle:
    c = idle[0]
    sim.hit(c.i, 2, c.x, c.z, pid=1)
    for n in range(60):
        sim.tick(DT, [player(1, c.x, c.z - 1.5)], True, [])
        if engaged(c):
            ok = True
            break
check("ein angegriffener Wartender wehrt sich", bool(idle) and ok, "%d Wartende" % len(idle))
# Koop
for n_pl, want in ((2, 4), (3, 4)):
    sim = cs.CreatureSim(ring(10, 12.0), seed=9)
    pls = [player(1 + i, i * 1.0, 0.0) for i in range(n_pl)]
    peak, _ = run(sim, pls, 30.0)
    check("Koop %d Spieler beisammen: im Umkreis jedes Spielers nie mehr als %d" % (n_pl, want), peak == [want] * n_pl, "Spitzen %s" % peak)
sim = cs.CreatureSim(ring(6, 10.0) + ring(6, 10.0, cx=100.0), seed=9)
pls = [player(1, 0.0, 0.0), player(2, 100.0, 0.0)]
peak, _ = run(sim, pls, 30.0)
check("Koop weit auseinander: jeder hat seine eigenen 3", peak == [3, 3], str(peak))

# ---- 4. T314 bleibt
hp = []
for n_pl in (1, 2, 3):
    sim = cs.CreatureSim([entry(0.0, 8.0, "giant")], seed=3)
    pls = [player(1 + i, i * 1.0, 0.0) for i in range(n_pl)]
    run(sim, pls, 3.0)
    hp.append(sim.list[0].hp)
check("T314 bleibt: Riese hat bei 1/2/3 Spielern 40/60/80 Leben", hp == [40, 60, 80], str(hp))


# ---- 5. Balance: 10 Kaempfe mit der Axt
def fight(kind, seed, var):
    sim = cs.CreatureSim([entry(0.0, 20.0, kind, var=var)], seed=seed)
    c = sim.list[0]
    px, pz = 0.0, 0.0
    start, swing, t, taken = None, 0.0, 0.0, 0
    while t < 150.0:
        _, events = sim.tick(DT, [player(1, px, pz)], True, [])
        t += DT
        taken += sum(1 for e in events if e[0] == "damage")
        if start is None and engaged(c):
            start = t
        d = math.hypot(c.x - px, c.z - pz)
        if d > 1.8:   # herangehen (Spieler 5 m/s)
            step = min(5.0 * DT, d - 1.8)
            px, pz = px + (c.x - px) / d * step, pz + (c.z - pz) / d * step
        swing -= DT
        if swing <= 0.0 and d <= 2.6 and c.state != "dead":
            sim.hit(0, 2, px, pz, pid=1)
            swing = 0.4
        if c.state == "dead":
            return t - (start if start is not None else 0.0)
    return 999.0


times = {k: [fight(k, 11 + i, i % 4) for i in range(5)] for k in ("wolf", "giant")}
for k, name in (("wolf", "Wolf"), ("giant", "Riese")):
    print("METRIC Balance %s: %s s" % (name, ", ".join("%.1f" % t for t in times[k])))
flat = times["wolf"] + times["giant"]
check("Balance: kein Kampf unter 3 s", min(flat) >= 3.0, "kuerzester %.1f s" % min(flat))
check("Balance: kein Kampf ueber 90 s", max(flat) <= 90.0, "laengster %.1f s" % max(flat))

# ---- 6. echte Listen aus dem Client
if "--export" in sys.argv:
    data = json.loads(Path(sys.argv[sys.argv.index("--export") + 1]).read_text())
    for seg in data:
        entries = cs.CreatureSim.parse(seg["list"])
        sim = cs.CreatureSim(entries, seed=seg["seed"], isle=seg["isle"])
        sx, sz = seg["spawn"]
        day = len(sim.list) - sum(bool(c.nacht) for c in sim.list)
        total = len(sim.list)
        closest = min(math.hypot(c.hx - sx, c.hz - sz) for c in sim.list)
        want_day = min(int(seg["base"] * 1.6 + 0.5), 48)   # wie roundi (nicht Pythons Rundung zur geraden Zahl)
        want_night = min(int(want_day * 1.25 + 0.5), 48)
        check("%s (%s): %d -> tags %d, nachts %d; naechste Heimat %.0f m vom Start" % (seg["name"], seg["isle"], seg["base"], day, total, closest),
              day == want_day and total == want_night and total <= 48 and closest >= 25.0, "Soll %d/%d" % (want_day, want_night))

print("ZUSAMMENFASSUNG %d Fehler" % fails)
sys.exit(1 if fails else 0)
