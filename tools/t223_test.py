#!/usr/bin/env python3
"""T223: Kreaturen im Hub laufen nicht durch gebaute Waende. Zwei Bot-Clients (Anna, Ben) an einem eigenen Hub; Module ueber die echte Moduloperation.
 1 geschlossenes Haus (Boden, 4 Waende, Decke): Waechter und Wolf (nachts) bleiben draussen - 12 s mit dem Ziel an der Rueckwand (sie muessten
   herein), 6 s mit dem Ziel 0,6 m hinter der Wand (Schlag durch die Wand): 0 Eindringlinge je Takt, Abstand zur Wand >= 0,30 m, 0 Schaden (cdamage),
   obwohl beide zuschlagen; beide Clients sehen dieselben Stellen (<= 0,05 m).
 2 Gegenprobe: zweites Haus mit Tor-Bogen statt der Suedwand -> der Waechter kommt in <= 6 s herein (Abstand zur Hausmitte < 2 m).
 3 an einer 8 m langen Wand entlang: >= 6 m Weg in 10 s, Bewegung je Takt > 0,01 m solange er laeuft, keine Kehrtwende.
Aufruf: t223_test.py [--hub PFAD/hub.py] (Gegenprobe: alter Hub -> rot)."""
import math
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from hub_test import C, wait_listening

HERE = Path(__file__).resolve().parent.parent
HUB = Path(sys.argv[sys.argv.index("--hub") + 1]) if "--hub" in sys.argv else HERE / "hub.py"
PORT = 18823
CREATE = {"seed": 7, "gen": {"size_m": 1100.0, "resolution": 257, "max_height_m": 110.0, "sea_fraction": 0.4}}
GRID = "1" * (41 * 41)
HOUT, HIN = 2.125, 1.875   # Haus 4 x 4 m um (HX, HZ): Wandmitte 2 m, Wand 0,25 m
HX, HZ, Y = 100.0, 100.0, 5.0
fails = 0


def check(name, ok, info=""):
    global fails
    print("CHECK %s %s %s" % (name, "OK  " if ok else "FAIL", info))
    fails += 0 if ok else 1


class Player:
    def __init__(self, name, pid, x, z, create=False):
        self.c = C("127.0.0.1", PORT)
        m = dict(t="join", name=name, welt="testwelt", passwort="test", pid=pid)
        if create:
            m["create"] = CREATE
        self.c.send(**m)
        self.welcome = self.c.of("welcome")
        self.x, self.z = x, z
        self.run = True
        threading.Thread(target=self._pos, daemon=True).start()

    def _pos(self):
        while self.run:
            try:
                self.c.send(t="pos", x=self.x, y=Y + 0.25, z=self.z, yaw=0.0, pitch=0.0, st="walk", lr=0.0, sh=False)
            except OSError:
                return
            time.sleep(0.1)

    def of_type(self, t, since=0.0):
        with self.c.cv:
            return [(ts, m) for ts, m in self.c.msgs if m.get("t") == t and ts >= since]

    def entries(self, i, since=0.0):
        return [(ts, e) for ts, m in self.of_type("creatures", since) for e in m["list"] if e[0] == i]

    def last_entry(self, i):
        en = self.entries(i)
        return en[-1][1] if en else None


rid_n = [0]


def module(c, **m):
    rid_n[0] += 1
    c.send(t="module", rid=rid_n[0], **m)
    return c.of("module", rid=rid_n[0], timeout=4.0)


def place(c, mid, x, y, z, rot=0):
    r = module(c, op="place", id=mid, pos=[x, y, z], rot=rot)
    return r["piece"]["uid"] if r and r.get("ok") and "piece" in r else (r.get("uid") if r and r.get("ok") else None)


def gap(x, z):
    """Abstand zur Aussenkante des Hauses (0 = in der Wand oder drinnen)."""
    qx, qz = abs(x - HX), abs(z - HZ)
    if qx <= HOUT and qz <= HOUT:
        return 0.0
    return math.hypot(max(qx - HOUT, 0.0), max(qz - HOUT, 0.0))


def inside(x, z):
    return abs(x - HX) < HOUT and abs(z - HZ) < HOUT


D = Path(tempfile.mkdtemp())
env = dict(os.environ, PW_BIND="127.0.0.1", PW_HUB_PORT=str(PORT), PW_DATA=str(D), WORLD_testwelt="test", PW_DODGE="0")
hub = subprocess.Popen([sys.executable, str(HUB)], env=env, stderr=open(D / "hub.log", "a"))
try:
    wait_listening(PORT)
    a = Player("Anna", "aaaa1111", 3000.0, 3000.0, create=True)
    a.c.send(t="world_request", what="time", day=0, hour=22.0)   # Nacht (allein: sofort), fuer den Wolf
    time.sleep(0.5)
    # 0, 1: Waechter suedlich des Hauses (Ruine bei 100/88); 2: Wolf noerdlich; 3: Waechter an der 8-m-Wand (Ruine bei 300/290);
    # 4, 5: Waechter vor dem zweiten Haus mit Tor-Bogen (Ruine bei 200/188)
    a.c.send(t="creature_init", list=[
        {"kind": "guard", "site": "ruin_t", "hx": 101.0, "hz": 93.5, "x": 101.0, "z": 93.5, "yaw": 0.0, "grid": GRID, "gx": 100.0, "gz": 88.0, "awake": True},
        {"kind": "guard", "site": "ruin_t", "hx": 98.5, "hz": 93.0, "x": 98.5, "z": 93.0, "yaw": 0.0, "grid": GRID, "gx": 100.0, "gz": 88.0, "awake": True},
        {"kind": "wolf", "hx": 101.0, "hz": 107.5, "x": 101.0, "z": 107.5, "yaw": 0.0, "grid": GRID},
        {"kind": "guard", "site": "ruin_w", "hx": 300.5, "hz": 297.0, "x": 300.5, "z": 297.0, "yaw": 0.0, "grid": GRID, "gx": 300.0, "gz": 290.0, "awake": True},
        {"kind": "guard", "site": "ruin_a", "hx": 201.0, "hz": 193.5, "x": 201.0, "z": 193.5, "yaw": 0.0, "grid": GRID, "gx": 200.0, "gz": 188.0, "awake": True},
        {"kind": "guard", "site": "ruin_a", "hx": 198.5, "hz": 193.0, "x": 198.5, "z": 193.0, "yaw": 0.0, "grid": GRID, "gx": 200.0, "gz": 188.0, "awake": True}])
    a.c.of("creatures", timeout=2.0)
    b = Player("Ben", "bbbb2222", 3000.0, 3000.0)
    # Haus ueber die echte Moduloperation
    uf = place(a.c, "floor", HX, Y, HZ)
    walls = {"s": place(a.c, "wall", HX, Y + 0.25, HZ - 2.0, 0), "n": place(a.c, "wall", HX, Y + 0.25, HZ + 2.0, 0),
             "w": place(a.c, "wall", HX - 2.0, Y + 0.25, HZ, 1), "e": place(a.c, "wall", HX + 2.0, Y + 0.25, HZ, 1)}
    uc = place(a.c, "ceiling", HX, Y + 3.25, HZ)
    check("Aufbau: Boden, 4 Waende, Decke vom Hub angenommen", uf is not None and all(v is not None for v in walls.values()) and uc is not None, "%s %s %s" % (uf, walls, uc))
    time.sleep(0.5)

    # ---- 1: geschlossenes Haus. Jede Kreatur greift den naechsten Spieler an. 1a (9 s): beide an der Nordwand innen - die Waechter (Sueden)
    # muessten durchs Haus (sie holen erst aus 2,4 m aus), der Wolf (Norden) beisst durch die Nordwand; 1b (9 s): beide an der Suedwand innen -
    # umgekehrt. ----
    intr = {0: 0, 1: 0, 2: 0}
    mgap = {0: 9e9, 1: 9e9, 2: 9e9}
    near = {0: 9e9, 1: 9e9, 2: 9e9}
    atk = {0: 0, 1: 0, 2: 0}
    dmg = []
    for phase, zin in enumerate((HZ + HIN - 0.4, HZ - HIN + 0.4)):
        a.x, a.z = HX - 0.4, zin
        b.x, b.z = HX + 0.4, zin
        t0 = time.time()
        time.sleep(9.0)
        for i in (0, 1, 2):
            last_atk = ""
            for ts, e in a.entries(i, t0):
                intr[i] += inside(e[1], e[2])
                mgap[i] = min(mgap[i], gap(e[1], e[2]))
                if (i == 2) == (phase == 0):   # Schlag durch die Wand: Wolf in 1a, Waechter in 1b
                    near[i] = min(near[i], math.hypot(e[1] - HX, e[2] - zin))
                    if e[5] == "windup" and last_atk != "windup":
                        atk[i] += 1
                last_atk = e[5]
        dmg += a.of_type("cdamage", t0) + b.of_type("cdamage", t0)
    print("METRIC hub_haus eindringlinge %s, kleinster_abstand_zur_wand %s, naechster_am_ziel %s, angriffe durch die Wand %s, schaden %d" % (
        intr, {k: round(v, 2) for k, v in mgap.items()}, {k: round(v, 2) for k, v in near.items()}, atk, len(dmg)))
    check("Hub Waechter: 18 s lang 0 Eindringlinge je Takt, Abstand zur Wand >= 0,30 m", intr[0] == 0 and intr[1] == 0 and min(mgap[0], mgap[1]) >= 0.30, "%s, %.2f m" % (intr, min(mgap[0], mgap[1])))
    check("Hub Wolf (nachts): 0 Eindringlinge, Abstand >= 0,30 m", intr[2] == 0 and mgap[2] >= 0.30, "%d, %.2f m" % (intr[2], mgap[2]))
    check("Hub: Waechter und Wolf schlagen an der Wand zu, Spieler in Reichweite (sonst saehe der Test keinen Schlag)", atk[0] + atk[1] >= 2 and atk[2] >= 2 and min(near[0], near[1]) < 3.0 and near[2] < 2.2, "%s, %.2f / %.2f m" % (atk, min(near[0], near[1]), near[2]))
    check("Hub: 0 Schaden durch die Wand (cdamage an Anna und Ben)", not dmg, "%d" % len(dmg))
    ea, eb = [a.last_entry(i) for i in (0, 1, 2)], [b.last_entry(i) for i in (0, 1, 2)]
    dd = max(math.hypot(x[1] - y[1], x[2] - y[2]) for x, y in zip(ea, eb)) if all(ea) and all(eb) else 9e9
    check("Koop: beide Clients sehen dieselben Stellen (<= 0,05 m), dasselbe Ergebnis", dd <= 0.05, "%.3f m" % dd)

    # ---- 2: Gegenprobe zweites Haus (200/200) mit Tor-Bogen statt der Suedwand, frische Waechter 4 und 5 davor ----
    X2, Z2 = 200.0, 200.0
    u2 = [place(a.c, "floor", X2, Y, Z2), place(a.c, "stonearch", X2, Y + 0.25, Z2 - 2.0, 0), place(a.c, "wall", X2, Y + 0.25, Z2 + 2.0, 0),
          place(a.c, "wall", X2 - 2.0, Y + 0.25, Z2, 1), place(a.c, "wall", X2 + 2.0, Y + 0.25, Z2, 1), place(a.c, "ceiling", X2, Y + 3.25, Z2 + 1.8)]
    check("Gegenprobe Aufbau: Haus mit Tor-Bogen (Boden, Bogen, 3 Waende, Decke)", all(u is not None for u in u2), str(u2))
    a.x, a.z = X2 - 0.4, Z2 + HIN - 0.4   # an der Rueckwand (der Waechter bleibt 2,4 m vor dem Ziel stehen)
    b.x, b.z = X2 + 0.4, Z2 + HIN - 0.4
    t1 = time.time()
    t_in = None
    while time.time() - t1 < 8.0 and t_in is None:
        for i in (4, 5):
            e = a.last_entry(i)
            if e and math.hypot(e[1] - X2, e[2] - Z2) < 2.0:
                t_in = time.time() - t1
        time.sleep(0.05)
    print("METRIC hub_torbogen waechter_drin_nach %s s" % (round(t_in, 2) if t_in is not None else "-"))
    check("Gegenprobe Tor-Bogen: Waechter kommt in <= 6 s herein (Abstand zur Hausmitte < 2 m)", t_in is not None and t_in <= 6.0, "%s s" % (round(t_in, 2) if t_in else "-"))

    # ---- 3: an einer 8 m langen Wand entlang (Waechter 3) ----
    w1 = place(a.c, "wall", 298.0, Y, 300.0, 0)
    w2 = place(a.c, "wall", 302.0, Y, 300.0, 0)
    check("Aufbau 8-m-Wand (zwei Waende)", w1 is not None and w2 is not None, "%s %s" % (w1, w2))
    a.x, a.z = 300.0, 303.0
    b.x, b.z = 3000.0, 3000.0
    t2 = time.time()
    time.sleep(10.0)
    en = a.entries(3, t2)
    path, slow, flips, moving, reached = 0.0, 0, 0, 0, None
    lv = None
    for k in range(1, len(en)):
        p0, p1 = en[k - 1][1], en[k][1]
        dist = math.hypot(p1[1] - a.x, p1[2] - a.z)
        if reached is None and dist <= 3.0 * 0.8 + 0.05:
            reached = en[k][0] - t2
        if reached is not None or p1[5] != "":
            continue
        mx, mz = p1[1] - p0[1], p1[2] - p0[2]
        m = math.hypot(mx, mz)
        moving += 1
        path += m
        slow += m <= 0.01
        if lv and m > 0.001 and (mx * lv[0] + mz * lv[1]) / m < -0.5:
            flips += 1
        if m > 0.001:
            lv = (mx / m, mz / m)
    print("METRIC hub_wand_entlang weg %.2f m in %d Takten, Takte <= 0,01 m %d, Kehrtwenden %d, am Ziel nach %s s" % (path, moving, slow, flips, round(reached, 2) if reached else "-"))
    check("Hub an der 8-m-Wand entlang: >= 6 m Weg in 10 s (oder vorher am Ziel hinter der Wand)", path >= 6.0 or (reached is not None and path >= 4.0), "%.2f m" % path)
    check("Hub kein Zittern: Bewegung je Takt > 0,01 m solange er laeuft, 0 Kehrtwenden", moving > 0 and slow == 0 and flips == 0, "%d langsam, %d Kehrtwenden" % (slow, flips))
    log = (D / "hub.log").read_text()
    check("Hub-Log ohne Traceback", "Traceback" not in log, log[-400:] if "Traceback" in log else "")
finally:
    hub.terminate()
    hub.wait(timeout=5)
print("ZUSAMMENFASSUNG %d Fehler" % fails)
sys.exit(1 if fails else 0)
