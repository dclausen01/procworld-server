#!/usr/bin/env python3
"""T310: Messstand Gegner-KI (Hub, creature_sim.py direkt, 10 Hz wie hub.CREATURE_TICK_S). Je Art 20 Begegnungen mit einem Bot-Spieler, festes Muster:
  anlaufen (3 m/s bis 10 m vor die Heimat) -> seitlich (3 m/s, 4 s) -> zurueckweichen (2 m/s, 4 s) -> stehen (5 s) -> wegsprinten (7 m/s, 2 s) -> Sichtverlust
  (Sprung auf die Gegenseite, 58 m von der Heimat: ausserhalb jeder Verfolgung, aber innerhalb ACTIVE_R, die Kreatur bleibt also aktiv) -> 10 s beobachten.
Je Begegnung 3 Kreaturen der Art um eine Heimat (Waechter: 2, eine Ruine), Nacht (Schattenwolf ist nur nachts da), keine Module, Raster frei.
Messgroessen je Art:
  1 Geradheit des Anlaufs (Weglaenge / Luftlinie vom Beginn der Verfolgung bis in Reichweite) und Anteil Zeit in direkter Linie (Bewegung < 10 Grad zum Spieler),
    zusaetzlich nur abseits des Revierrands (am Rand gleitet die Kreatur an der Grenze entlang - krumm, aber kein Bogen)
  2 Zeit zwischen zwei Angriffen (Beginn zu Beginn, je Kreatur) und Anteil der Verfolgungszeit im Nahkampfabstand (Reichweite + 0,5 m)
  3 Winkelverteilung: kleinster Winkelabstand zweier Angreifer um den Spieler (beide verfolgend, <= 8 m)
  3b (T313) dasselbe nur, solange der Spieler im Revier der Angreifer steht (draussen haengen alle am Revierrand auf einer Seite - Geometrie, keine KI)
     und nur Takte, in denen alle drei Kreaturen dabei sind (Abnahme T313: "Winkelabstand der drei")
  3c (T313) Treffer je Sekunde: hoechste Zahl verschiedener Kreaturen, die den Spieler in einem gleitenden 1-s-Fenster treffen (cdamage/cblock), und Anteil der
     Sekunden mit Treffern, in denen es hoechstens 2 sind; Rollenwechsel (Abstand zweier Wechsel derselben Gruppe, aus CreatureSim.role_log, falls vorhanden)
  4 Sichtverlust: Anteil Begegnungen, in denen eine Kreatur zur letzten Sichtung laeuft (<= 2,5 m oder halbe Strecke dorthin)
Aufruf: ai_metrics.py [--md DATEI] [--seed N] [--selbsttest] (--selbsttest nur am geraden Stand T310 aussagekraeftig: seit T311 laufen die Kreaturen
schon im Bogen, ein zusaetzlicher Bogen senkt die direkte Linie nicht mehr um 30 Punkte). Deterministisch (gleicher Seed -> gleiche Tabelle). PW_DODGE spielt keine Rolle (kein Pfeil)."""
import math
import os
import random
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
import creature_sim as cs  # noqa: E402

DT = 0.1
N_ENC = 20
KINDS = [("", "Nachtkreatur"), ("runner", "Steinlaeufer"), ("guard", "Waechter"), ("wolf", "Schattenwolf"), ("giant", "Bergriese")]
# Reichweite je Art (ab hier "in Reichweite": Ende des Anlaufs; Nahkampfabstand = + 0,5 m)
REACH = {"": cs.ATTACK_R, "runner": cs.R_JUMP_FROM, "guard": cs.G_HIT_R, "wolf": cs.W_BITE_R, "giant": cs.GI_TRIGGER}
DIRECT_DEG = 10.0
PACK_R = 8.0


def entries(kind, rng):
    n = 2 if kind == "guard" else 3
    out = []
    for k in range(n):
        if kind == "guard":
            hx, hz = (cs.G_POST if hasattr(cs, "G_POST") else 2.5) * (1 if k == 0 else -1), 0.0
            out.append({"kind": "guard", "site": "r1", "hx": hx, "hz": hz, "x": hx, "z": hz, "yaw": 0.0, "gx": 0.0, "gz": 0.0, "awake": True})
        else:
            hx, hz = rng.uniform(-3.0, 3.0), rng.uniform(-3.0, 3.0)
            out.append({"kind": kind, "hx": hx, "hz": hz, "x": hx, "z": hz, "yaw": rng.uniform(0, math.tau)})
    return out


def ang_diff(a, b):
    d = (a - b) % math.tau
    return min(d, math.tau - d)


def encounter(kind, seed):
    rng = random.Random(seed)
    sim = cs.CreatureSim(entries(kind, rng), seed=seed)
    a0 = rng.uniform(0, math.tau)
    ux, uz = math.cos(a0), math.sin(a0)
    tx, tz = -uz, ux   # seitlich
    side = 1.0 if rng.random() < 0.5 else -1.0
    start_r = 45.0 if kind == "guard" else 32.0
    p = {"id": 1, "x": ux * start_r, "z": uz * start_r, "yaw": 0.0, "sh": False}
    n = len(sim.list)
    prev = [(c.x, c.z) for c in sim.list]
    prev_atk = ["" for _ in range(n)]
    chase0 = [None] * n           # Ort zu Beginn der Verfolgung
    path = [0.0] * n
    approach = []                 # (Weg, Luftlinie)
    done_app = [False] * n
    mv_ticks = direct_ticks = 0
    mv_in = direct_in = 0         # dasselbe nur abseits des Revierrands (dort gleitet die Kreatur an der Grenze entlang, das ist kein Bogen)
    chase_ticks = melee_ticks = 0
    atk_t = [[] for _ in range(n)]
    seps = []
    seps_in = []
    seps3 = []                    # T313: nur Takte, in denen alle drei dabei sind
    hits = []                     # (Zeit, Kreatur) - cdamage/cblock am Spieler
    t = 0.0
    phase = "anlauf"
    ph_t = 0.0
    last_seen = None
    lost_t = None
    gap0 = None
    went = False

    def step_player():
        nonlocal phase, ph_t, last_seen, lost_t
        r = math.hypot(p["x"], p["z"])
        if phase == "anlauf":
            if r > 10.0 and ph_t < 12.0:
                p["x"] -= ux * 3.0 * DT
                p["z"] -= uz * 3.0 * DT
            else:
                phase, ph_t = "seitlich", 0.0
        elif phase == "seitlich":
            p["x"] += tx * side * 3.0 * DT
            p["z"] += tz * side * 3.0 * DT
            if ph_t >= 4.0:
                phase, ph_t = "zurueck", 0.0
        elif phase == "zurueck":
            p["x"] += ux * 2.0 * DT
            p["z"] += uz * 2.0 * DT
            if ph_t >= 4.0:
                phase, ph_t = "stehen", 0.0
        elif phase == "stehen":
            if ph_t >= 5.0:
                phase, ph_t = "sprint", 0.0
        elif phase == "sprint":
            dx, dz = p["x"], p["z"]
            d = math.hypot(dx, dz) or 1.0
            p["x"] += dx / d * 7.0 * DT
            p["z"] += dz / d * 7.0 * DT
            if ph_t >= 2.0:
                last_seen = (p["x"], p["z"])
                d = math.hypot(p["x"], p["z"]) or 1.0
                p["x"], p["z"] = -p["x"] / d * 58.0, -p["z"] / d * 58.0   # Sichtverlust: Gegenseite
                lost_t = t
                phase, ph_t = "verloren", 0.0
        ph_t += DT

    while phase != "ende":
        step_player()
        if phase == "verloren" and ph_t > 10.0:
            phase = "ende"
            break
        res = sim.tick(DT, [p], True, [])
        evs = res[1] if isinstance(res, tuple) and len(res) > 1 else []
        t += DT
        for ev in evs:
            if len(ev) >= 3 and ev[0] in ("cdamage", "cblock") and ev[2] == p["id"]:
                hits.append((t, ev[1]))
        for k, c in enumerate(sim.list):
            dx, dz = c.x - prev[k][0], c.z - prev[k][1]
            m = math.hypot(dx, dz)
            dpl = math.hypot(p["x"] - c.x, p["z"] - c.z)
            chasing = c.state == "chase" and phase != "verloren"
            if c.atk and not prev_atk[k]:
                atk_t[k].append(t)
            prev_atk[k] = c.atk
            if chasing:
                chase_ticks += 1
                if dpl <= REACH[kind] + 0.5:
                    melee_ticks += 1
                if chase0[k] is None:
                    chase0[k] = (prev[k][0], prev[k][1])
                if getattr(c, "role", "") in ("flank", "wait"):
                    done_app[k] = True   # T313: Flankierer laufen absichtlich im Kreis - kein Anlauf, wird nicht gezaehlt
                if not done_app[k]:
                    path[k] += m
                    if dpl <= REACH[kind]:
                        done_app[k] = True
                        chord = math.hypot(c.x - chase0[k][0], c.z - chase0[k][1])
                        if chord > 1.0:
                            approach.append((path[k], chord))
                if m > 1e-3 and not c.atk:
                    mv_ticks += 1
                    to_p = math.atan2(p["z"] - prev[k][1], p["x"] - prev[k][0])
                    is_direct = math.degrees(ang_diff(math.atan2(dz, dx), to_p)) < DIRECT_DEG
                    direct_ticks += 1 if is_direct else 0
                    if math.hypot(c.x - c.hx, c.z - c.hz) < c.revier_r() - 0.3:
                        mv_in += 1
                        direct_in += 1 if is_direct else 0
            prev[k] = (c.x, c.z)
        # Winkelverteilung: Angreifer (verfolgend, <= PACK_R) um den Spieler
        if phase != "verloren":
            pk = [c for c in sim.list if c.state == "chase" and math.hypot(c.x - p["x"], c.z - p["z"]) <= PACK_R]
            angs = [math.atan2(c.z - p["z"], c.x - p["x"]) for c in pk]
            if len(angs) >= 2:
                sep = min(math.degrees(ang_diff(angs[i], angs[j])) for i in range(len(angs)) for j in range(i + 1, len(angs)))
                seps.append(sep)
                if all(math.hypot(p["x"] - c.hx, p["z"] - c.hz) <= c.revier_r() for c in pk):
                    seps_in.append(sep)
                    if len(pk) >= 3:
                        seps3.append(sep)
        # Sichtverlust: laeuft eine Kreatur zur letzten Sichtung?
        if phase == "verloren" and last_seen is not None:
            ds = [math.hypot(c.x - last_seen[0], c.z - last_seen[1]) for c in sim.list if c.state != "dead"]
            if gap0 is None:
                gap0 = ds
            elif any(d <= 2.5 or (g > 2.5 and d <= g * 0.5) for d, g in zip(ds, gap0)):
                went = True
    gaps = [b - a for ts in atk_t for a, b in zip(ts, ts[1:])]
    hit_max, hit_secs, hit_ok = 0, 0, 0
    for k in range(int(t) + 1):   # Sekundenfenster [k, k+1) und gleitend (Start bei jedem Treffer)
        inwin = {i for (th, i) in hits if k <= th < k + 1}
        if inwin:
            hit_secs += 1
            hit_ok += 1 if len(inwin) <= 2 else 0
    for th0, _ in hits:
        hit_max = max(hit_max, len({i for (th, i) in hits if th0 <= th < th0 + 1.0 - 1e-9}))
    log = getattr(sim, "role_log", [])
    switches = []
    last = {}
    for e in log:   # (Uhr, Spieler, Art, Index, Grund): Takt nur zwischen zwei Wechseln derselben Gruppe, deren zweiter nach Zeit kam
        clk, key, why = e[0], (e[1], e[2]), (e[4] if len(e) > 4 else "zeit")
        if key in last and why == "zeit":
            switches.append(clk - last[key])
        last[key] = clk
    return {"seps3": seps3, "seps_in": seps_in, "hit_max": hit_max, "hit_secs": hit_secs, "hit_ok": hit_ok, "switches": switches,"approach": approach, "mv": mv_ticks, "direct": direct_ticks, "mv_in": mv_in, "direct_in": direct_in, "chase": chase_ticks, "melee": melee_ticks, "gaps": gaps, "seps": seps,
            "went": went, "lost": lost_t is not None}


def mean(xs):
    return sum(xs) / len(xs) if xs else float("nan")


def run(seed):
    rows = []
    for kind, name in KINDS:
        acc = {"seps3": [], "seps_in": [], "hit_max": 0, "hit_secs": 0, "hit_ok": 0, "switches": [], "approach": [], "mv": 0, "direct": 0, "mv_in": 0, "direct_in": 0, "chase": 0, "melee": 0, "gaps": [], "seps": [], "went": 0, "lost": 0}
        for e in range(N_ENC):
            r = encounter(kind, seed * 7919 + e * 31 + len(kind))
            acc["approach"] += r["approach"]
            for key in ("mv", "direct", "mv_in", "direct_in", "chase", "melee"):
                acc[key] += r[key]
            acc["gaps"] += r["gaps"]
            acc["seps"] += r["seps"]
            acc["seps_in"] += r["seps_in"]
            acc["seps3"] += r["seps3"]
            acc["switches"] += r["switches"]
            acc["hit_max"] = max(acc["hit_max"], r["hit_max"])
            acc["hit_secs"] += r["hit_secs"]
            acc["hit_ok"] += r["hit_ok"]
            acc["went"] += 1 if r["went"] else 0
            acc["lost"] += 1 if r["lost"] else 0
        straight = mean([w / c for w, c in acc["approach"]])
        straight_max = max([w / c for w, c in acc["approach"]] or [float("nan")])
        rows.append({
            "kind": kind or "-", "name": name, "n_app": len(acc["approach"]),
            "straight": straight, "straight_max": straight_max, "direct": 100.0 * acc["direct"] / acc["mv"] if acc["mv"] else float("nan"),
            "direct_in": 100.0 * acc["direct_in"] / acc["mv_in"] if acc["mv_in"] else float("nan"),
            "gap": mean(acc["gaps"]), "n_gap": len(acc["gaps"]),
            "melee": 100.0 * acc["melee"] / acc["chase"] if acc["chase"] else float("nan"),
            "sep": mean(acc["seps"]), "n_sep": len(acc["seps"]),
            "went": acc["went"], "lost": acc["lost"],
            "sep3": mean(acc["seps3"]), "n_sep3": len(acc["seps3"]),
            "sep_in": mean(acc["seps_in"]), "n_sep_in": len(acc["seps_in"]), "hit_max": acc["hit_max"],
            "hit_ok": 100.0 * acc["hit_ok"] / acc["hit_secs"] if acc["hit_secs"] else float("nan"), "hit_secs": acc["hit_secs"],
            "sw": acc["switches"],
        })
    return rows


def fmt(v, f="%.2f"):
    return "-" if v != v else (f % v).replace(".", ",")


def table(rows):
    lines = ["| Art | Geradheit Anlauf (Weg/Luftlinie) | direkte Linie (< 10°) | davon abseits des Revierrands | Zeit zwischen Angriffen | Zeit im Nahkampfabstand | kleinster Winkel zweier Angreifer | zur letzten Sichtung |",
             "|---|---|---|---|---|---|---|---|"]
    for r in rows:
        lines.append("| %s (`%s`) | %s (n=%d) | **%s %%** | %s %% | %s s (n=%d) | %s %% | %s° (n=%d Takte) | %d von %d |" % (
            r["name"], r["kind"], fmt(r["straight"], "%.3f"), r["n_app"], fmt(r["direct"], "%.1f"), fmt(r["direct_in"], "%.1f"), fmt(r["gap"]), r["n_gap"], fmt(r["melee"], "%.1f"),
            fmt(r["sep"], "%.1f"), r["n_sep"], r["went"], r["lost"]))
    return "\n".join(lines)


if __name__ == "__main__":
    seed = 1
    md = None
    args = sys.argv[1:]
    if "--seed" in args:
        seed = int(args[args.index("--seed") + 1])
    if "--md" in args:
        md = args[args.index("--md") + 1]
    if "--selbsttest" in args:
        # Gegenprobe des Messstands: ein kuenstlicher Bogen (+25 Grad auf jeden Schritt mit Ziel) muss "direkte Linie" deutlich senken und die Geradheit
        # erhoehen - sonst misst der Stand nichts. Danach wieder Original (gleiche Tabelle wie ohne --selbsttest).
        base = run(seed)
        orig = cs.Creature.walk
        cs.Creature.walk = lambda self, ang, dist, lights, goal=None, *a: orig(self, ang + (0.436 if goal is not None else 0.0), dist, lights, goal, *a)
        bent = run(seed)
        cs.Creature.walk = orig
        fails = 0
        for a, b in zip(base, bent):
            ok = b["direct_in"] <= a["direct_in"] - 30.0 and b["straight"] > a["straight"]
            fails += 0 if ok else 1
            print("CHECK Selbsttest %s: Bogen +25 Grad senkt direkte Linie %.1f -> %.1f %%, Geradheit %.3f -> %.3f %s" % (
                a["name"], a["direct_in"], b["direct_in"], a["straight"], b["straight"], "OK" if ok else "FAIL"))
        again = run(seed)
        same = table(again) == table(base)
        fails += 0 if same else 1
        print("CHECK Selbsttest: nach dem Zuruecksetzen dieselbe Tabelle (deterministisch) %s" % ("OK" if same else "FAIL"))
        sys.exit(1 if fails else 0)
    t0 = time.time()
    rows = run(seed)
    secs = time.time() - t0
    tab = table(rows)
    print(tab)
    for r in rows:
        print("METRIC %s geradheit %.3f (max %.3f) direkt %.1f %% (abseits Rand %.1f %%) abstand_angriffe %.2f s nahkampf %.1f %% winkel %.1f grad sichtung %d/%d" % (
            r["name"], r["straight"], r["straight_max"], r["direct"], r["direct_in"], r["gap"], r["melee"], r["sep"], r["went"], r["lost"]))
        sw = r["sw"]
        print("METRIC %s winkel_drei %.1f grad (n=%d) winkel_im_revier %.1f grad (n=%d) treffer_max %d je s, <=2 in %.1f %% von %d s, rollenwechsel %s" % (
            r["name"], r["sep3"], r["n_sep3"], r["sep_in"], r["n_sep_in"], r["hit_max"], r["hit_ok"], r["hit_secs"],
            ("%d, %.2f-%.2f s" % (len(sw), min(sw), max(sw))) if sw else "keine"))
    print("METRIC Laufzeit %.1f s, Seed %d, %d Begegnungen je Art" % (secs, seed, N_ENC))
    if md:
        Path(md).write_text(tab + "\n")
