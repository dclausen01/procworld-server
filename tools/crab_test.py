#!/usr/bin/env python3
"""T330: Krabbenpanzer im Hub (creature_sim direkt und ein echter Hub mit zwei Bots auf einer Tropeninsel).
 1 Panzer: Axt (2) von vorn 0, von hinten 4, seitlich 60 Grad 2.
 2 Kegelraender: 44 Grad blockt, 46 trifft; 134 Grad normal, 136 doppelt.
 3 Pfeil (3): von vorn 0 (reizt trotzdem), von hinten 6.
 4 Drehrate 90 +- 5 Grad/s.
 5 Umlaufen mit 5 m/s (Radius 1,5 und 2,0 m): in <= 3 s im Ruecken.
 6 Zange: vorn Treffer im Takt >= 1,5 s; hinten erst, wenn sie sich herumgedreht hat.
 7 Gruppe (T313): zwei Krabben am selben Spieler - eine greift an, eine umkreist, beide drehen nicht schneller als 90 Grad/s.
 8 Koop (echter Hub, zwei Bots): vorn kein Schaden, hinten 4; Beute Panzerplatte.
Gegenprobe: am Stand ohne T330 rot (Art unbekannt: verhaelt sich wie die Nachtkreatur, 6 Leben, Axt von vorn 2).
Aufruf: crab_test.py [--hub PFAD/hub.py]"""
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

PORT = 18853
fails = 0


def check(name, ok, info=""):
    global fails
    print("CHECK %s %s %s" % (name, "OK  " if ok else "FAIL", info))
    fails += 0 if ok else 1


def crab(x=0.0, z=0.0):
    return {"kind": "crab", "hx": x, "hz": z, "x": x, "z": z, "yaw": 0.0, "grid": "1" * 361, "var": 1}


def one(n=1):
    s = cs.CreatureSim([crab(0.0, 3.0 * k) for k in range(n)], seed=3, isle="tropen")
    for c in s.list:
        c.yaw = 0.0   # Blick nach +x
    return s


def at(c, deg, r=2.0):
    """Punkt r m vor c, um deg Grad gegen die Blickrichtung gedreht."""
    a = c.yaw + math.radians(deg)
    return c.x + math.cos(a) * r, c.z + math.sin(a) * r


def off(c, x, z):
    """Winkel (Grad) zwischen Blick und Richtung nach (x, z) - eigene Rechnung, nicht die des Hubs."""
    return math.degrees(abs((math.atan2(z - c.z, x - c.x) - c.yaw + math.pi) % math.tau - math.pi))


def axe(deg, dmg=2):
    s = one()
    c = s.list[0]
    hp0 = c.hp
    res = s.hit(0, dmg, *at(c, deg))
    return round(hp0 - c.hp, 2), res


def player(x, z):
    return {"id": 1, "x": x, "z": z, "yaw": 0.0, "sh": False}


cs.DODGE_SCALE = 0.0   # Pfeilpruefung: kein Ausweichen
s = one()
c = s.list[0]
print("METRIC 0 Art %r, Leben %.1f (12 x Tropen 0,85)" % (c.kind(), c.hp))
check("0 Art crab mit 10,2 Leben auf der Tropeninsel", c.kind() == "crab" and abs(c.hp - 10.2) < 1e-6, "%s %s" % (c.kind(), c.hp))

# ---- 1/2 Panzer
got = {d: axe(d)[0] for d in (0, 180, 60, 44, 46, 134, 136, -44, -136)}
print("METRIC 1/2 Schaden je Winkel (Axt 2): %s" % got)
check("1 Axt: vorn 0, hinten 4, seitlich 60 Grad 2", got[0] == 0 and got[180] == 4 and got[60] == 2, str(got))
check("2 Kegelrand vorn: 44 Grad blockt, 46 trifft (auch links)", got[44] == 0 and got[46] == 2 and got[-44] == 0, str(got))
check("2 Kegelrand hinten: 134 Grad normal, 136 doppelt (auch links)", got[134] == 2 and got[136] == 4 and got[-136] == 4, str(got))
res = axe(0)[1]
s = one()
s.hit(0, 2, *at(s.list[0], 0))
check("1 Treffer vorn: abgelehnt mit Meldung, keine Betaeubung", not res["ok"] and res.get("deflect") and "Panzer" in res.get("reason", "") and s.list[0].state != "stun", "%s %s" % (res, s.list[0].state))

# ---- 3 Pfeil
s = one()
c = s.list[0]
px, pz = at(c, 0, 18.0)
r = s.arrow_hit(0, 3, px, pz)
front = 10.2 - c.hp
prov = c.prov is not None
s = one()
r2 = s.arrow_hit(0, 3, *at(s.list[0], 180, 18.0))
back = 10.2 - s.list[0].hp
print("METRIC 3 Pfeil 3: vorn %.1f (gereizt %s), hinten %.1f" % (front, prov, back))
check("3 Pfeil vorn 0 und reizt (aus 18 m), hinten 6", abs(front) < 1e-6 and prov and abs(back - 6.0) < 1e-6, "%.1f %s %.1f" % (front, prov, back))

# ---- 4 Drehrate
s = one()
c = s.list[0]
px, pz = at(c, 170, 8.0)
s.tick(0.1, [player(px, pz)], False, [])
rates = []
for k in range(10):
    y0 = c.yaw
    s.tick(0.1, [player(px, pz)], False, [])
    rates.append(math.degrees(abs((c.yaw - y0 + math.pi) % math.tau - math.pi)) / 0.1)
print("METRIC 4 Drehrate Grad/s je Schritt: %s" % [round(v, 1) for v in rates])
check("4 Drehrate 90 +- 5 Grad/s (Spieler 170 Grad hinten, 8 m)", all(85.0 <= v <= 95.0 for v in rates), "%.1f..%.1f" % (min(rates), max(rates)))


# ---- 5 Umlaufen
def circle(radius, dt=0.05):
    s = one()
    c = s.list[0]
    ang = 0.0
    t = 0.0
    while t < 8.0:
        ang += 5.0 / radius * dt
        px, pz = c.x + math.cos(ang) * radius, c.z + math.sin(ang) * radius
        s.tick(dt, [player(px, pz)], False, [])
        t += dt
        if off(c, px, pz) >= 135.0:
            return round(t, 2)
    return None


times = {r: circle(r) for r in (1.5, 2.0)}
print("METRIC 5 Umlaufen mit 5 m/s: im Ruecken nach %s s" % times)
check("5 Umlaufen: bei 1,5 und 2,0 m in <= 3 s im Ruecken", all(v is not None and v <= 3.0 for v in times.values()), str(times))


# ---- 6 Zange
def bites(deg, secs=8.0, dt=0.05):
    s = one()
    c = s.list[0]
    px, pz = at(c, deg, 1.2)
    out, t = [], 0.0
    while t < secs:
        _, ev = s.tick(dt, [player(px, pz)], False, [])
        t += dt
        out += [round(t, 2) for e in ev if e[0] == "cdamage"]
    return out


f, b = bites(0), bites(180)
gaps = [y - x for x, y in zip(f, f[1:])]
print("METRIC 6 Zange vorn %s (Abstaende %s), hinten %s" % (f, [round(g, 2) for g in gaps], b[:3]))
check("6 Zange vorn: erster Kniff <= 1 s, danach Takt >= 1,5 s", len(f) >= 2 and f[0] <= 1.0 and min(gaps) >= 1.5 - 0.051, "%s" % f[:4])
check("6 Zange nach hinten greift nicht: erster Kniff erst nach der Drehung (>= 1 s)", len(b) >= 1 and b[0] >= 1.0, str(b[:3]))

# ---- 7 Gruppe
s = cs.CreatureSim([crab(0.0, 0.0), crab(0.0, 1.5), crab(0.0, -1.5)], seed=3, isle="tropen")
p = player(5.0, 0.0)
roles, worst = set(), 0.0
for k in range(120):
    y0 = [c.yaw for c in s.list]
    s.tick(0.1, [p], False, [])
    roles |= {c.role for c in s.list}
    worst = max(worst, max(math.degrees(abs((c.yaw - y + math.pi) % math.tau - math.pi)) / 0.1 for c, y in zip(s.list, y0)))
print("METRIC 7 Rollen %s, groesste Drehrate %.1f Grad/s" % (sorted(roles), worst))
check("7 Gruppe: Angreifer und Flankierer, keine dreht schneller als 90 Grad/s", {"atk", "flank"} <= roles and worst <= 95.0, "%s %.1f" % (sorted(roles), worst))

# ---- 8 echter Hub, zwei Bots
SEG = next(((i, j) for i in range(-2, 3) for j in range(-2, 3) if island_types.island_type(1, i, j, {"islands": "types1"}) == "tropen"), None)


class Player:
    def __init__(self, name, pid, dx, create=None):
        self.c = C("127.0.0.1", PORT)
        self.dx = dx   # Platz relativ zur Krabbe (sie laeuft und wird zurueckgestossen)
        m = dict(t="join", name=name, welt="testwelt", passwort="test", pid=pid, seg=list(SEG))
        if create:
            m["create"] = create
        self.c.send(**m)
        self.c.of("welcome")
        self.run = True
        threading.Thread(target=self._pos, daemon=True).start()

    def _pos(self):
        while self.run:
            with self.c.cv:
                en = [e for _, m in self.c.msgs if m.get("t") == "creatures" for e in m["list"] if e[0] == 0]
            x, z = (en[-1][1], en[-1][2]) if en else (500.0, 500.0)
            try:
                self.c.send(t="pos", x=x + self.dx, y=5.25, z=z, yaw=0.0, pitch=0.0, st="walk", lr=0.0, sh=False, seg=list(SEG))
            except OSError:
                return
            time.sleep(0.1)

    def ask(self, typ, **m):
        """Anfrage schicken, die erste Antwort dieser Art danach (chit: nur meine)."""
        with self.c.cv:
            n = len(self.c.msgs)
        self.c.send(**m)
        end = time.time() + 5.0
        while time.time() < end:
            with self.c.cv:
                for _, got in self.c.msgs[n:]:
                    if got.get("t") == typ:
                        return got
            time.sleep(0.02)
        return {}


D = Path(tempfile.mkdtemp())
env = dict(os.environ, PW_BIND="127.0.0.1", PW_HUB_PORT=str(PORT), PW_DATA=str(D), WORLD_testwelt="test", PW_DODGE="0")
hub = subprocess.Popen([sys.executable, str(HUB)], env=env, stderr=open(D / "hub.log", "a"))
players = []
try:
    wait_listening(PORT)
    create = {"seed": 1, "gen": {"size_m": 1100.0, "resolution": 257, "max_height_m": 110.0, "sea_fraction": 0.4, "islands": "types1"}}
    a = Player("Anna", "aaaa1111", 1.2, create)   # vorn (naeher: die Krabbe wendet sich ihr zu)
    players.append(a)
    a.c.send(t="creature_init", seg=list(SEG), list=[crab(500.0, 500.0)])
    b = Player("Ben", "bbbb2222", -1.6)             # hinten
    players.append(b)
    time.sleep(2.5)
    r1 = a.ask("chit", t="chit", i=0, dmg=2)
    r2 = b.ask("chit", t="chit", i=0, dmg=2)
    print("METRIC 8 Segment %s: Anna (vorn) %s / Ben (hinten) %s" % (SEG, {k: r1.get(k) for k in ("ok", "reason", "hp")}, {k: r2.get(k) for k in ("ok", "reason", "hp")}))
    check("8 Koop: vorn kein Schaden, hinten 4 (zu zweit 10,2 x 1,5 = 15,3 -> 11,3)", r1.get("ok") is False and r2.get("ok") is True and abs(float(r2.get("hp", -1)) - 11.3) < 1e-6, "%s / %s" % (r1.get("reason"), r2.get("hp")))
    last = r2
    for k in range(4):
        if last.get("killed"):
            break
        time.sleep(1.0)
        last = b.ask("chit", t="chit", i=0, dmg=2)
        print("METRIC 8 Nachschlag %s" % {kk: last.get(kk) for kk in ("ok", "reason", "hp", "killed")})
    lid = (last.get("loot_for") or {}).get(next(iter(last.get("loot_for") or {}), ""), last.get("loot", ""))
    got = b.ask("loot", t="loot_take", id=lid) if last.get("killed") else {}
    print("METRIC 8 erlegt %s, Beute %s x%s" % (last.get("killed"), got.get("item"), got.get("n")))
    check("8 erlegt: Beute Panzerplatte x1", bool(last.get("killed")) and got.get("item") == "armor_plate" and got.get("n") == 1, "%s" % got)
finally:
    for p in players:
        p.run = False
    hub.terminate()
    hub.wait()
print("ZUSAMMENFASSUNG", fails, "Fehler")
print("T330 " + ("OK" if fails == 0 else "ROT"))
sys.exit(1 if fails else 0)
