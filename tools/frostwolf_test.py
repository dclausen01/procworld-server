#!/usr/bin/env python3
"""T331: Frostwolf-Rudel im Hub (creature_sim direkt und ein echter Hub mit zwei Bots auf einer Nordinsel).
 1 Heulen: Mitglieder bis 60 m vom Leitwolf jagen in <= 1 s und kommen naeher; der Wolf in 61 m nicht.
 2 Gruppe: Winkelabstand im Rudel um den Spieler >= 90 Grad (Angreifer gegen Flankierer).
 3 Leitwolf besiegt: die uebrigen fliehen 10 s (Abstand waechst), danach nicht mehr.
 4 Tags Sicht 15 +- 1 m (14 jagt, 16 nicht), nachts 22; Schattenwolf tags: 0.
 5 Rudel mit 4 Woelfen + Leitwolf gegen 1 Spieler: nie mehr als 2 Treffer je Sekunde.
 6 Koop (echter Hub, zwei Bots): beide sehen dasselbe Rudel jagen; Beute Frostfell.
Gegenprobe: am Stand ohne T331 rot (Art unbekannt).
Aufruf: frostwolf_test.py [--hub PFAD/hub.py]"""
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

PORT = 18855
fails = 0


def check(name, ok, info=""):
    global fails
    print("CHECK %s %s %s" % (name, "OK  " if ok else "FAIL", info))
    fails += 0 if ok else 1


def w(kind, x, z=0.0, pid=0):
    return {"kind": kind, "hx": x, "hz": z, "x": x, "z": z, "yaw": 0.0, "grid": "1" * 1681, "var": 1, "pid": pid}


def sim(entries):
    return cs.CreatureSim(entries, seed=3, isle="nord")


def player(x, z=0.0, pid=1):
    return {"id": pid, "x": x, "z": z, "yaw": 0.0, "sh": False}


def run(s, p, secs, night=False, dt=0.1):
    ev = []
    for _ in range(int(round(secs / dt))):
        ev += s.tick(dt, [p] if isinstance(p, dict) else p, night, [])[1]
    return ev


def d(c, p):
    return math.hypot(c.x - p["x"], c.z - p["z"])


s = sim([w("alpha", 0.0), w("frostwolf", 30.0), w("frostwolf", 59.0), w("frostwolf", 61.0), w("frostwolf", 0.0, 40.0, pid=1)])
p = player(-14.0)
kinds = [c.kind() for c in s.list]
print("METRIC 0 Arten %s, Leben %s" % (kinds, [c.hp for c in s.list]))
check("0 Arten alpha/frostwolf, Leben 12x1,2 = 14,4 und 8x1,2 = 9,6", kinds[0] == "alpha" and kinds[1] == "frostwolf" and abs(s.list[0].hp - 14.4) < 1e-6 and abs(s.list[1].hp - 9.6) < 1e-6, str(kinds))
run(s, p, 1.0)
states = [c.state for c in s.list]
d0 = [d(c, p) for c in s.list]
run(s, p, 3.0)
d1 = [d(c, p) for c in s.list]
print("METRIC 1 nach 1 s: %s; Abstand zum Spieler 1 s -> 4 s: %s -> %s" % (states, [round(v) for v in d0], [round(v) for v in d1]))
check("1 Heulen: 30 und 59 m jagen in <= 1 s und kommen naeher", states[1] == "chase" and states[2] == "chase" and d1[1] < d0[1] - 8 and d1[2] < d0[2] - 8, str(states))
check("1 Grenzfall: 61 m und ein fremdes Rudel (40 m) hoeren nicht", states[3] != "chase" and states[4] != "chase", "%s %s" % (states[3], states[4]))

# ---- 2/5 Gruppe und Treffer je Sekunde
s = sim([w("alpha", 10.0), w("frostwolf", 11.0, 2.0), w("frostwolf", 11.0, -2.0), w("frostwolf", 13.0, 1.0), w("frostwolf", 13.0, -1.0)])
p = player(0.0)
hits, angles = [], []
t = 0.0
for k in range(300):
    _, ev = s.tick(0.1, [p], True, [])
    t += 0.1
    hits += [(t, e[1]) for e in ev if e[0] == "cdamage"]
    act = [c for c in s.list if c.role in ("atk", "flank") and d(c, p) < 8.0]
    if len(act) >= 2 and t > 6.0:
        th = [math.atan2(c.z, c.x) for c in act]
        angles.append(min(math.degrees(abs((a - b + math.pi) % math.tau - math.pi)) for i, a in enumerate(th) for b in th[i + 1:]))
angles.sort()
worst = max([sum(1 for u, _ in hits if a <= u < a + 1.0) for a, _ in hits] or [0])
med = angles[len(angles) // 2] if angles else 0.0
print("METRIC 2 Winkelabstand aktive Woelfe: Median %.0f Grad aus %d Schritten; 5 Treffer %d in 30 s, hoechstens %d je Sekunde" % (med, len(angles), len(hits), worst))
check("2 Flanke: Winkelabstand im Rudel >= 90 Grad (Median)", med >= 90.0, "%.0f" % med)
check("5 Rudel gegen 1 Spieler: trifft, aber nie mehr als 2 Treffer je Sekunde", len(hits) >= 5 and worst <= 2, "%d Treffer, %d je s" % (len(hits), worst))

# ---- 3 Leitwolf faellt
s = sim([w("alpha", 0.0), w("frostwolf", 2.0, 2.0), w("frostwolf", 2.0, -2.0)])
p = player(-6.0)
run(s, p, 2.0)
s.list[0].hp = 1.0
res = s.hit(0, 2, s.list[0].x - 1.0, s.list[0].z)
d0 = [d(c, p) for c in s.list[1:]]
track = [d0]
for k in range(10):
    run(s, p, 1.0)
    track.append([d(c, p) for c in s.list[1:]])
states = [c.state for c in s.list[1:]]
grow = all(track[k + 1][i] > track[k][i] for k in range(9) for i in range(2))
print("METRIC 3 erlegt %s; Abstand je s: %s; danach %s" % (res.get("killed"), [[round(v) for v in row] for row in track], states))
check("3 Leitwolf besiegt: die uebrigen fliehen, der Abstand waechst 10 s lang", bool(res.get("killed")) and grow and track[10][0] - track[0][0] > 25, str([round(v) for v in track[10]]))
run(s, p, 1.0)
check("3 danach ist die Flucht vorbei", all(c.state != "flee" for c in s.list[1:]), str([c.state for c in s.list[1:]]))


# ---- 4 Sicht
def sees(kind, dist, night):
    s = sim([w(kind, 0.0)])
    run(s, player(dist), 0.3, night)
    return s.list[0].state == "chase"


got = {"tag14": sees("frostwolf", 14.0, False), "tag16": sees("frostwolf", 16.0, False), "nacht21": sees("frostwolf", 21.0, True), "nacht23": sees("frostwolf", 23.0, True), "schattenwolf_tag": sees("wolf", 5.0, False)}
print("METRIC 4 Sicht: %s" % got)
check("4 Tags Sicht 15 +- 1 m, nachts 22; Schattenwolf tags blind", got == {"tag14": True, "tag16": False, "nacht21": True, "nacht23": False, "schattenwolf_tag": False}, str(got))

# ---- 6 echter Hub
SEG = next(((i, j) for i in range(-3, 4) for j in range(-3, 4) if island_types.island_type(1, i, j, {"islands": "types1"}) == "nord"), None)


class Player:
    def __init__(self, name, pid, x, create=None):
        self.c = C("127.0.0.1", PORT)
        self.x, self.z = x, 500.0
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
                self.c.send(t="pos", x=self.x, y=5.25, z=self.z, yaw=0.0, pitch=0.0, st="walk", lr=0.0, sh=False, seg=list(SEG))
            except OSError:
                return
            time.sleep(0.1)

    def last(self, i):
        with self.c.cv:
            en = [e for _, m in self.c.msgs if m.get("t") == "creatures" for e in m["list"] if e[0] == i]
        return en[-1] if en else None


D = Path(tempfile.mkdtemp())
env = dict(os.environ, PW_BIND="127.0.0.1", PW_HUB_PORT=str(PORT), PW_DATA=str(D), WORLD_testwelt="test", PW_DODGE="0")
hub = subprocess.Popen([sys.executable, str(HUB)], env=env, stderr=open(D / "hub.log", "a"))
players = []
try:
    wait_listening(PORT)
    create = {"seed": 1, "gen": {"size_m": 1100.0, "resolution": 257, "max_height_m": 110.0, "sea_fraction": 0.4, "islands": "types1"}}
    a = Player("Anna", "aaaa1111", 488.0, create)
    players.append(a)
    b = Player("Ben", "bbbb2222", 470.0)
    players.append(b)
    a.c.send(t="creature_init", seg=list(SEG), list=[w("alpha", 500.0, 500.0), w("frostwolf", 530.0, 500.0)])
    time.sleep(2.5)
    sa, sb = a.last(1), b.last(1)
    print("METRIC 6 Segment %s: Rudelwolf bei Anna %s, bei Ben %s" % (SEG, sa and sa[4], sb and sb[4]))
    check("6 Koop: beide sehen den gerufenen Wolf jagen", sa is not None and sb is not None and sa[4] == "chase" and sb[4] == "chase", "%s / %s" % (sa, sb))
    end, last, items = time.time() + 30.0, {}, None
    while time.time() < end and not last.get("killed"):
        e = a.last(0)
        if e:
            a.x, a.z = e[1] - 1.5, e[2]
        time.sleep(0.6)
        with a.c.cv:
            n = len(a.c.msgs)
        a.c.send(t="chit", i=0, dmg=2)
        time.sleep(0.3)
        with a.c.cv:
            for _, m in a.c.msgs[n:]:
                if m.get("t") == "chit" and not m.get("ok"):
                    print("METRIC 6 abgelehnt: %s" % m.get("reason"))
                if m.get("t") == "chit" and m.get("i") == 0 and m.get("ok"):
                    last = m
                if m.get("t") == "chit" and m.get("killed"):
                    last = m
    lid = next(iter((last.get("loot_for") or {}).values()), last.get("loot", ""))
    with a.c.cv:
        n = len(a.c.msgs)
    if lid:
        a.c.send(t="loot_take", id=lid)
        time.sleep(1.0)
        with a.c.cv:
            items = next((m for _, m in a.c.msgs[n:] if m.get("t") == "loot"), None)
    print("METRIC 6 erlegt %s, Beute %s" % (last.get("killed"), items))
    check("6 Leitwolf erlegt: Beute Frostfell", bool(last.get("killed")) and bool(items) and items.get("item") == "frost_pelt", str(items))
finally:
    for pl in players:
        pl.run = False
    hub.terminate()
    hub.wait()
print("ZUSAMMENFASSUNG", fails, "Fehler")
print("T331 " + ("OK" if fails == 0 else "ROT"))
sys.exit(1 if fails else 0)
