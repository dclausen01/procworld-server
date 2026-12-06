#!/usr/bin/env python3
"""T314: Koop-Skalierung - allein machbar, zusammen leichter. Echter Hub, 1 bis 5 Bot-Clients, Riese (Grundwert 40 Leben, Variante 1 = x1,0).
Je Fall ein eigener Riese an eigener Stelle; die Bots stellen sich hin (12 m: in der Witterung GI_SCENT 25 m), der Hub zaehlt beim Aggro die Spieler im
Umkreis 40 m um den Riesen.
 A 1 / 2 / 3 Spieler -> 40 / 60 / 80 Leben.
 B Spieler 2 kommt dazu, als der Riese (allein gejagt) auf 20 von 40 steht -> 30 von 60 (Anteil 50 % bleibt).
 C Grenzfall: zweiter Spieler 41 m entfernt zaehlt nicht (40); Gegenstueck 39 m zaehlt (60). 5 Spieler -> wie 4 (100 = x2,5).
 D Beute: zwei Spieler mit je >= 1 Treffer -> je 1 Felsherz (eigene Kennung, der andere darf sie nicht nehmen); ein dritter ohne Treffer -> 0.
 E Gruppen-Obergrenze (creature_sim direkt, die Rollen fuehrt nur der Hub): 5 Woelfe gegen 1 Spieler -> 3 aktiv, 2 warten; gegen 2 Spieler
   (der zweite 6 m hinter dem ersten, alle jagen den ersten) -> 4 aktiv (3 + 1 je weiterem Spieler), 1 wartet.
Aufruf: coop_scaling_test.py [--hub PFAD/hub.py] (Gegenprobe: Hub vor T314 -> rot, Riese bei 3 Spielern 40)."""
import math
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from hub_test import C, wait_listening  # noqa: E402

HERE = Path(__file__).resolve().parent.parent
HUB = Path(sys.argv[sys.argv.index("--hub") + 1]) if "--hub" in sys.argv else HERE / "hub.py"
PORT = 18841
CREATE = {"seed": 7, "gen": {"size_m": 1100.0, "resolution": 257, "max_height_m": 110.0, "sea_fraction": 0.4}}
GRID = "1" * (41 * 41)
Y = 5.0
fails = 0


def check(name, ok, info=""):
    global fails
    print("CHECK %s %s %s" % (name, "OK  " if ok else "FAIL", info))
    fails += 0 if ok else 1


class Player:
    def __init__(self, name, pid, create=False):
        self.c = C("127.0.0.1", PORT)
        m = dict(t="join", name=name, welt="testwelt", passwort="test", pid=pid)
        if create:
            m["create"] = CREATE
        self.c.send(**m)
        self.welcome = self.c.of("welcome")
        self.id = self.welcome["id"]
        self.x, self.z = 9000.0 + len(name) * 50.0, 9000.0
        self.run = True
        threading.Thread(target=self._pos, daemon=True).start()

    def _pos(self):
        while self.run:
            try:
                self.c.send(t="pos", x=self.x, y=Y + 0.25, z=self.z, yaw=0.0, pitch=0.0, st="walk", lr=0.0, sh=False)
            except OSError:
                return
            time.sleep(0.1)

    def go(self, x, z):
        self.x, self.z = x, z

    def away(self):
        self.go(9000.0 + self.id * 80.0, 9000.0)

    def last_entry(self, i):
        with self.c.cv:
            en = [e for ts, m in self.c.msgs if m.get("t") == "creatures" for e in m["list"] if e[0] == i]
        return en[-1] if en else None


def hp_of(i):
    e = P[0].last_entry(i)
    return e[6] if e else None


def place(i, who, dists, angles=None):
    """Spieler who in den Abstaenden dists um Riese i (Heimat GIANTS[i]), die anderen weg."""
    hx, hz = GIANTS[i]
    for p in P:
        if p not in who:
            p.away()
    for k, p in enumerate(who):
        ang = (angles[k] if angles else 0.15 * k)
        p.go(hx + math.cos(ang) * dists[k], hz + math.sin(ang) * dists[k])


def shoot(p, i, dmg):
    p.c.send(t="arrow_hit", i=i, dmg=dmg)
    return p.c.of("chit", timeout=2.0, i=i)


GIANTS = [(1000.0 * (k + 1), 1000.0) for k in range(8)]
WOLF_HOME = (1000.0, 5000.0)
D = Path(tempfile.mkdtemp())
env = dict(os.environ, PW_BIND="127.0.0.1", PW_HUB_PORT=str(PORT), PW_DATA=str(D), WORLD_testwelt="test", PW_DODGE="0")
hub = subprocess.Popen([sys.executable, str(HUB)], env=env, stderr=open(D / "hub.log", "a"))
try:
    wait_listening(PORT)
    P = [Player("Anna", "aaaa1111", create=True)]
    P[0].c.send(t="world_request", what="time", day=0, hour=22.0)   # Nacht (Woelfe fuer E)
    time.sleep(0.5)
    init = [{"kind": "giant", "hx": x, "hz": z, "x": x, "z": z, "yaw": 0.0, "grid": GRID, "var": 1} for x, z in GIANTS]
    init += [{"kind": "wolf", "hx": WOLF_HOME[0] + 2.0 * k, "hz": WOLF_HOME[1], "x": WOLF_HOME[0] + 2.0 * k, "z": WOLF_HOME[1], "yaw": 0.0, "grid": GRID, "var": 1}
             for k in range(5)]
    P[0].c.send(t="creature_init", list=init)
    P[0].c.of("creatures", timeout=2.0)
    for name, pid in (("Ben", "bbbb2222"), ("Cara", "cccc3333"), ("Dora", "dddd4444"), ("Emil", "eeee5555")):
        P.append(Player(name, pid))
    for p in P:
        p.away()
    time.sleep(0.8)
    a, b, c3 = P[0], P[1], P[2]

    # ---- A: 1 / 2 / 3 Spieler
    got = []
    for n, gi in ((1, 0), (2, 1), (3, 2)):
        place(gi, P[:n], [12.0] * n)
        time.sleep(1.5)
        got.append(hp_of(gi))
    print("METRIC A Leben bei 1/2/3 Spielern: %s" % got)
    check("A Riese bei 1 / 2 / 3 Spielern 40 / 60 / 80 Leben", got == [40, 60, 80] or got == [40.0, 60.0, 80.0], str(got))

    # ---- B: Spieler 2 kommt bei 20/40 dazu
    gi = 3
    place(gi, [a], [8.0])
    time.sleep(1.0)
    for dmg in [3.0] * 6 + [2.0]:
        r = shoot(a, gi, dmg)
    time.sleep(0.4)
    before = hp_of(gi)
    place(gi, [a, b], [8.0, 20.0])
    time.sleep(1.2)
    after = hp_of(gi)
    print("METRIC B vor dem Dazukommen %s, danach %s" % (before, after))
    check("B Spieler 2 kommt bei 20/40 dazu -> 30 (Anteil 50 % bleibt)", before is not None and abs(before - 20.0) < 1e-6 and after is not None and abs(after - 30.0) < 1e-6,
          "%s -> %s" % (before, after))

    # ---- C: 41 m zaehlt nicht, 39 m zaehlt; 5 Spieler wie 4
    place(4, [a, b], [12.0, 41.0], [0.0, math.pi])
    time.sleep(1.5)
    h41 = hp_of(4)
    place(5, [a, b], [12.0, 39.0], [0.0, math.pi])
    time.sleep(1.5)
    h39 = hp_of(5)
    place(6, P[:5], [12.0] * 5)
    time.sleep(1.5)
    h5 = hp_of(6)
    print("METRIC C zweiter Spieler 41 m: %s, 39 m: %s, 5 Spieler: %s" % (h41, h39, h5))
    check("C Spieler 41 m entfernt zaehlt nicht (40)", h41 is not None and abs(h41 - 40.0) < 1e-6, str(h41))
    check("C Spieler 39 m entfernt zaehlt (60)", h39 is not None and abs(h39 - 60.0) < 1e-6, str(h39))
    check("C 5 Spieler wie 4 (100 = x2,5)", h5 is not None and abs(h5 - 100.0) < 1e-6, str(h5))

    # ---- D: Beute je Beteiligtem
    gi = 7
    place(gi, [a, b, c3], [8.0, 8.5, 9.0])
    time.sleep(1.0)
    shoot(b, gi, 1.0)   # Ben: ein Treffer
    kill = None
    for k in range(60):
        r = shoot(a, gi, 3.0)
        if r and r.get("killed"):
            kill = r
            break
    lf = (kill or {}).get("loot_for") or {}
    print("METRIC D Todesmeldung loot_for %s, loot %s" % (lf, (kill or {}).get("loot")))
    gx, gz = (kill or {}).get("x", 0.0), (kill or {}).get("z", 0.0)
    for p in (a, b, c3):
        p.go(gx + 0.5, gz)
    time.sleep(0.5)
    took = {}
    for p in (a, b, c3):
        lid = lf.get(str(p.id))
        if lid:
            p.c.send(t="loot_take", id=lid)
            m = p.c.of("loot", timeout=2.0, id=lid)
            took[p.welcome["name"]] = (m or {}).get("item") if m and m.get("ok") else None
        else:
            took[p.welcome["name"]] = None
    print("METRIC D genommen: %s" % took)
    check("D zwei Beteiligte -> je 1 Felsherz", took.get("Anna") == "rock_heart" and took.get("Ben") == "rock_heart", str(took))
    check("D Spieler ohne Treffer -> keine Beute", took.get("Cara") is None and str(c3.id) not in lf and len(lf) == 2, "%s, Kennungen %d" % (took.get("Cara"), len(lf)))

finally:
    for p in globals().get("P", []):
        p.run = False
    hub.terminate()
    hub.wait()
# ---- E: Gruppen-Obergrenze 3 + 1 je weiterem Spieler (Rollen fuehrt nur der Hub: creature_sim direkt, gleicher Code)
sys.path.insert(0, str(HUB.parent))
import creature_sim as cs  # noqa: E402
for n_pl, want in ((1, (3, 2)), (2, (4, 1))):
    sim = cs.CreatureSim([{"kind": "wolf", "hx": 2.0 * k, "hz": 8.0, "x": 2.0 * k, "z": 8.0} for k in range(5)], seed=4)
    pls = [{"id": k + 1, "x": 4.0, "z": -6.0 * k, "sh": False} for k in range(n_pl)]   # der zweite 6 m hinter dem ersten: alle Woelfe jagen den ersten
    best = (0, 0)   # groesste Gruppe: (aktiv, wartend)
    for t in range(60):
        sim.tick(0.1, pls, True, [])
        for key in sim.packs:
            rl = [c.role for c in sim.list if getattr(c, "pack", None) == key and c.role]
            cnt = (rl.count("atk") + rl.count("flank"), rl.count("wait"))
            if sum(cnt) > sum(best) or (sum(cnt) == sum(best) and cnt[0] > best[0]):
                best = cnt
    print("METRIC E %d Spieler, 5 Woelfe, groesste Gruppe: aktiv %d, wartend %d" % (n_pl, best[0], best[1]))
    check("E %d Spieler (6 m hintereinander), 5 Woelfe: %d aktiv, %d wartet" % (n_pl, want[0], want[1]), best == want, "%d / %d" % best)
print("ZUSAMMENFASSUNG", fails, "Fehler")
sys.exit(1 if fails else 0)
