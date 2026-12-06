#!/usr/bin/env python3
"""T153: Schattenwolf und Bergriese im Hub. Zwei Bot-Clients (Anna, Ben) an einem eigenen Hub. Wolf: tags verborgen (kein Aggro, nicht zu treffen),
nachts Aggro ab 22 m, Tempo 5,0, Biss; Spieler meldet dw (tiefes Wasser) -> Spur weg nach 3 s (Gegenprobe ohne dw). Riese: Vorwarnung 1,5 s, dann
Schaden fuer ALLE in 6 m (zwei Clients), Schild hilft nicht, in 7 m nichts. Aufruf: t153_test.py"""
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
PORT = 18798
CREATE = {"seed": 7, "gen": {"size_m": 1100.0, "resolution": 257, "max_height_m": 110.0, "sea_fraction": 0.4}}
GRID = "1" * (41 * 41)
fails = 0


def check(name, ok, info=""):
    global fails
    print("CHECK %s %s %s" % (name, "OK  " if ok else "FAIL", info))
    fails += 0 if ok else 1


class Player:
    def __init__(self, name, pid, x, z, create=False):
        self.yaw, self.sh, self.dw = 0.0, False, False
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
                self.c.send(t="pos", x=self.x, y=5.0, z=self.z, yaw=self.yaw, pitch=0.0, st="walk", lr=0.0, sh=self.sh, dw=self.dw)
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


def wait_state(p, i, states, timeout):
    t0 = time.time()
    while time.time() - t0 < timeout:
        e = p.last_entry(i)
        if e is not None and e[4] in states:
            return time.time() - t0
        time.sleep(0.03)
    return None


D = Path(tempfile.mkdtemp())
env = dict(os.environ, PW_BIND="127.0.0.1", PW_HUB_PORT=str(PORT), PW_DATA=str(D), WORLD_testwelt="test", PW_DODGE="0")   # T161: Ausweichen aus (Treffer sicher)
hub = subprocess.Popen([sys.executable, str(HERE / "hub.py")], env=env, stderr=open(D / "hub.log", "a"))
try:
    wait_listening(PORT)
    a = Player("Anna", "aaaa1111", 3000.0, 3000.0, create=True)
    a.c.send(t="creature_init", list=[
        {"kind": "wolf", "hx": 100.0, "hz": 100.0, "x": 100.0, "z": 100.0, "yaw": 0.0, "grid": GRID},
        {"kind": "giant", "hx": 400.0, "hz": 100.0, "x": 400.0, "z": 100.0, "yaw": 0.0, "grid": GRID}])
    full = a.c.of("creatures", timeout=2.0)
    check("creature_init mit wolf/giant: Leben 8 und 40", full is not None and [e[6] for e in full["list"]] == [8, 40], str(full and [e[6] for e in full["list"]]))

    # ---- Wolf tags (Hub-Uhr 9:00) ----
    a.x, a.z = 115.0, 100.0
    t0 = time.time()
    time.sleep(6.0)
    en = a.entries(0, t0)
    atk = [e for ts, e in en if e[5] != "" or e[4] == "chase"]
    check("Wolf tags: verborgen, 6 s in 15 m -> kein Aggro, kein Schaden", en and en[-1][1][4] == "hidden" and not atk and not a.of_type("cdamage", t0), "Zustand %s, %d Angriffseintraege" % (en[-1][1][4] if en else "-", len(atk)))
    a.c.send(t="arrow_hit", i=0, dmg=3)
    r = a.c.of("chit", timeout=2.0)
    check("Wolf tags nicht zu treffen (Pfeil abgelehnt)", r is not None and not r["ok"] and "nicht zu sehen" in r.get("reason", ""), str(r))

    # ---- Nacht (allein: sofort) ----
    a.x, a.z = 3000.0, 3000.0
    a.c.send(t="world_request", what="time", day=0, hour=22.0)
    time.sleep(1.5)
    a.x, a.z = 123.0, 100.0   # 23 m
    t0 = time.time()
    time.sleep(2.0)
    c23 = [e for ts, e in a.entries(0, t0) if e[4] == "chase"]
    a.x, a.z = 121.0, 100.0   # 21 m
    tc = wait_state(a, 0, ("chase",), 3.0)
    check("Wolf nachts: 23 m kein Aggro, 21 m Aggro", not c23 and tc is not None, "23 m: %d chase, 21 m nach %s s" % (len(c23), tc))
    # Tempo: Anna weicht auf 30 m zurueck (Verfolgung bleibt bis 35 m), Strecke ueber 1 s
    e0 = a.last_entry(0)
    a.x = e0[1] + 30.0
    time.sleep(0.25)
    s0 = a.entries(0)[-1]
    time.sleep(1.0)
    s1 = a.entries(0)[-1]
    spd = math.hypot(s1[1][1] - s0[1][1], s1[1][2] - s0[1][2]) / (s1[0] - s0[0]) if s1[0] > s0[0] else 0.0
    print("METRIC hub_wolf_tempo %.2f m/s" % spd)
    check("Wolf-Tempo 5,0 +-0,5 (Hub, 10-Hz-Raster)", abs(spd - 5.0) <= 0.5, "%.2f m/s" % spd)
    # Biss: Anna bleibt stehen, der Wolf kommt heran
    a.x, a.z = s1[1][1] + 6.0, s1[1][2]
    t0 = time.time()
    d = None
    while time.time() - t0 < 5.0 and d is None:
        d = a.c.of("cdamage", timeout=0.2)
    check("Wolf beisst (cdamage an Anna)", d is not None and d["i"] == 0, str(d))
    # Spur: dw
    a.dw = True
    t_dw = time.time()
    tl = wait_state(a, 0, ("return",), 6.0)
    a.dw = False
    print("METRIC hub_wolf_spur verloren nach %s s" % (("%.2f" % tl) if tl else "nie"))
    check("Spieler im tiefen Wasser (dw) -> Spur weg nach 3 s +-0,5", tl is not None and abs(tl - 3.0) <= 0.5, "%s s" % tl)
    time.sleep(0.2)
    # Gegenprobe: neue Verfolgung ohne dw -> 5 s keine Rueckkehr
    wait_state(a, 0, ("rest", "patrol"), 30.0)
    e = a.last_entry(0)
    a.x, a.z = e[1] + 15.0, e[2]
    wait_state(a, 0, ("chase",), 3.0)
    t0 = time.time()
    time.sleep(5.0)
    ret = [x for ts, x in a.entries(0, t0) if x[4] == "return"]
    check("Gegenprobe: ohne tiefes Wasser 5 s Verfolgung, keine Rueckkehr", not ret, "%d" % len(ret))
    a.x, a.z = 3000.0, 3000.0

    # ---- Riese, zwei Clients ----
    b = Player("Ben", "bbbb2222", 3000.0, 3000.0)
    time.sleep(0.5)
    a.x, a.z = 403.0, 100.0   # 3 m
    b.x, b.z = 400.0, 105.0   # 5 m
    a.sh, a.yaw = True, math.pi * 0.5   # Schild oben, Blick zum Riesen (-x): hilft beim Flaechenschlag nicht
    t0 = time.time()
    da = db = None
    t_dmg = None
    while time.time() - t0 < 6.0 and (da is None or db is None):   # Puffer nur lesen (nicht entnehmen): Empfangszeit bleibt erhalten
        ha = [(ts, m) for ts, m in a.of_type("cdamage", t0) if m.get("i") == 1]
        hb = [(ts, m) for ts, m in b.of_type("cdamage", t0) if m.get("i") == 1]
        if ha and da is None:
            t_dmg, da = ha[0]
        if hb and db is None:
            db = hb[0][1]
        time.sleep(0.02)
    wind = [ts for ts, e in a.entries(1, t0) if e[5] == "windup"]
    warn = (t_dmg - wind[0]) if wind and t_dmg else -1.0
    print("METRIC hub_riese vorwarnung %.2f s, schaden anna %s ben %s" % (warn, da is not None, db is not None))
    check("Riese: Vorwarnung 1,5 s +-0,2 (erster windup-Eintrag bis cdamage)", abs(warn - 1.5) <= 0.2, "%.2f s" % warn)
    check("Riese: Flaechenschlag trifft beide Clients im 6-m-Radius (Anna mit Schild)", da is not None and db is not None and da["i"] == 1 and db["i"] == 1, "Anna %s, Ben %s" % (da, db))
    log = (D / "hub.log").read_text()
    check("Hub-Log: kein Schild-Block beim Riesen", "blockt Kreatur 1" not in log, "")
    # Gegenprobe: Ben in 7 m
    a.sh = False
    b.x, b.z = 400.0, 107.0
    time.sleep(0.4)
    t1 = time.time()
    da2 = db2 = None
    while time.time() - t1 < 6.0 and da2 is None:
        h2 = [m for ts, m in a.of_type("cdamage", t1) if m.get("i") == 1]
        da2 = h2[0] if h2 else None
        time.sleep(0.02)
    time.sleep(0.3)
    db2 = [m for ts, m in b.of_type("cdamage", t1)]
    check("Gegenprobe: Ben in 7 m bekommt nichts, Anna in 3 m schon", da2 is not None and not db2, "Ben %d" % len(db2))
    # Nebenbefund: ein verspaetetes creature_init (Wettlauf beim Beitritt) bekommt den vollen Stand statt nichts
    b.c.send(t="creature_init", list=[{"hx": 0.0, "hz": 0.0, "x": 0.0, "z": 0.0, "yaw": 0.0, "grid": "1" * 361}])
    fb = b.c.of("creatures", timeout=2.0, full=True)
    check("verspaetetes creature_init: Ben bekommt den vollen Hub-Stand (2 Kreaturen), nichts wird ersetzt", fb is not None and len(fb["list"]) == 2 and fb["list"][1][6] <= 40 * 1.5, str(fb and len(fb["list"])))   # T314: zwei Spieler in 40 m -> Riese bis 60
finally:
    hub.terminate()
    hub.wait(10)
tb = (D / "hub.log").read_text()
check("kein Traceback im Hub-Log", "Traceback" not in tb, tb[-300:] if "Traceback" in tb else "")
print("T153 OK" if fails == 0 else "T153 ROT (%d)" % fails)
sys.exit(1 if fails else 0)
