#!/usr/bin/env python3
"""T224: Ein Pfeiltreffer macht jede Kreatur feindlich gegen den Schuetzen, auch ausserhalb von Sicht und Revier - im Hub (der Hub fuehrt die
Lebenspunkte und die KI). Zwei Bot-Clients (Anna schiesst, Ben steht daneben) an einem eigenen Hub, nachts; Treffer ueber die echte Nachricht arrow_hit
(der Hub nimmt die zuletzt gemeldete Stelle des Schuetzen).
 1 Schuss aus 60 m auf Waechter, Wolf, Steinlaeufer: binnen 0,5 s chase, in 2 s Weg in Richtung Schuetze (Winkel <= 30 Grad; Wolf/Steinlaeufer
   >= 3 m, Waechter >= 2 m: G_SPEED 1,2 m/s), Weg bis zum Aufgeben <= 60 m, danach return/retreat und weiter heim (kein Stehenbleiben).
   Der Schuetze weicht nach dem Schuss 20 m zurueck (sonst kaeme er dem Wolf an der Leine in Sichtweite, dann gilt die normale Verfolgung).
   Waechtergruppe: nach dem Pfeil auf EINEN laufen BEIDE los (Zaehlung).
 2 Schuetze aus 30 m, dann ausser Sicht (45 m quer): Wolf erreicht die Stelle, sucht <= 8 s, gibt auf (return). Zweiter Wolf: zweiter Treffer
   waehrend der Suche (von einer neuen Stelle 40 m weiter) - er laeuft dorthin und sucht dort erneut volle 8 s (erfrischt).
 3 Haus dazwischen: Schuetze und Ben im geschlossenen Haus, Schuss auf einen Wolf aus 25 m: 0 Eindringlinge, 0 Schaden.
 Koop: Anna und Ben sehen dieselben Stellen (<= 0,05 m) und denselben Zustand.
Aufruf: t224_test.py [--hub PFAD/hub.py] (Gegenprobe: alter Hub -> rot, 0,00 m)."""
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
PORT = 18825
CREATE = {"seed": 7, "gen": {"size_m": 1100.0, "resolution": 257, "max_height_m": 110.0, "sea_fraction": 0.4}}
GRID = "1" * (41 * 41)
GRID_R = "1" * (19 * 19)
Y = 5.0
HOUT, HIN = 2.125, 1.875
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

    def go(self, x, z):
        self.x, self.z = x, z

    def of_type(self, t, since=0.0):
        with self.c.cv:
            return [(ts, m) for ts, m in self.c.msgs if m.get("t") == t and ts >= since]

    def entries(self, i, since=0.0):
        return [(ts, e) for ts, m in self.of_type("creatures", since) for e in m["list"] if e[0] == i]

    def last_entry(self, i):
        en = self.entries(i)
        return en[-1][1] if en else None


def shoot(i, dmg=1.0):
    t = time.time()
    a.c.send(t="arrow_hit", i=i, dmg=dmg)
    r = a.c.of("chit", timeout=2.0, i=i)
    return t, r


def track(i, t0, home, sx, sz, until):
    """Verlauf von Kreatur i ab t0 (Annas Strom): Zeit bis chase, Weg in 2 s (in Richtung Schuetze sx/sz, Winkel), Weg bis zum Aufgeben, Aufgeben."""
    en = a.entries(i, t0)
    if not en:
        return {"chase": None, "d2": 0.0, "ang": 180.0, "path": 0.0, "gave": None, "home_gain": 0.0, "n": 0}
    x0, z0 = en[0][1][1], en[0][1][2]
    for ts, e in a.entries(i, 0.0):
        if ts < t0:
            x0, z0 = e[1], e[2]
    t_chase = next((ts - t0 for ts, e in en if e[4] == "chase"), None)
    at2 = [e for ts, e in en if ts - t0 <= 2.0]
    x2, z2 = (at2[-1][1], at2[-1][2]) if at2 else (x0, z0)
    mx, mz = x2 - x0, z2 - z0
    tx, tz = sx - x0, sz - z0
    m, tn = math.hypot(mx, mz), math.hypot(tx, tz)
    toward = (mx * tx + mz * tz) / tn if tn > 0 else 0.0
    ang = math.degrees(math.acos(max(-1.0, min(1.0, toward / m)))) if m > 1e-6 else 180.0
    path, gave, px, pz = 0.0, None, x0, z0
    for ts, e in en:
        if gave is None:
            path += math.hypot(e[1] - px, e[2] - pz)
            if e[4] in ("return", "retreat", "patrol") and ts - t0 > 0.3:
                gave = (ts - t0, e[4], e[1], e[2])
        px, pz = e[1], e[2]
    gain = 0.0
    if gave is not None:
        later = [e for ts, e in en if ts - t0 >= gave[0] + 3.0]
        if later:
            gain = math.hypot(gave[2] - home[0], gave[3] - home[1]) - math.hypot(later[0][1] - home[0], later[0][2] - home[1])
    return {"chase": t_chase, "d2": toward, "ang": ang, "path": path, "gave": gave, "home_gain": gain, "n": len(en)}


D = Path(tempfile.mkdtemp())
env = dict(os.environ, PW_BIND="127.0.0.1", PW_HUB_PORT=str(PORT), PW_DATA=str(D), WORLD_testwelt="test", PW_DODGE="0")
hub = subprocess.Popen([sys.executable, str(HUB)], env=env, stderr=open(D / "hub.log", "a"))
try:
    wait_listening(PORT)
    a = Player("Anna", "aaaa1111", 9000.0, 9000.0, create=True)
    a.c.send(t="world_request", what="time", day=0, hour=22.0)   # Nacht (allein: sofort), fuer den Wolf
    time.sleep(0.5)
    # 0, 1: Waechter (schlafend) der Ruine um 1000/1000; 2: Wolf; 3: Steinlaeufer; 4, 5: Woelfe fuer Suchen/Erfrischen; 6: Wolf am Haus
    a.c.send(t="creature_init", list=[
        {"kind": "guard", "site": "ruin_p", "hx": 1001.0, "hz": 1002.5, "x": 1001.0, "z": 1002.5, "yaw": 0.0, "grid": GRID, "gx": 1000.0, "gz": 1000.0, "awake": False},
        {"kind": "guard", "site": "ruin_p", "hx": 998.5, "hz": 1002.5, "x": 998.5, "z": 1002.5, "yaw": 0.0, "grid": GRID, "gx": 1000.0, "gz": 1000.0, "awake": False},
        {"kind": "wolf", "hx": 2000.0, "hz": 2000.0, "x": 2000.0, "z": 2000.0, "yaw": 0.0, "grid": GRID},
        {"kind": "runner", "hx": 3000.0, "hz": 3000.0, "x": 3000.0, "z": 3000.0, "yaw": 0.0, "grid": GRID_R},
        {"kind": "wolf", "hx": 4000.0, "hz": 4000.0, "x": 4000.0, "z": 4000.0, "yaw": 0.0, "grid": GRID},
        {"kind": "wolf", "hx": 5000.0, "hz": 5000.0, "x": 5000.0, "z": 5000.0, "yaw": 0.0, "grid": GRID},
        {"kind": "wolf", "hx": 6000.0, "hz": 6000.0, "x": 6000.0, "z": 6000.0, "yaw": 0.0, "grid": GRID}])
    a.c.of("creatures", timeout=2.0)
    b = Player("Ben", "bbbb2222", 9000.0, 9000.0)
    time.sleep(0.3)

    # ---- 1: Schuss aus 60 m (Schuetze nach Norden: +z), danach 20 m zurueck ----
    res = {}
    for name, i, home in (("Waechter", 0, (1001.0, 1002.5)), ("Wolf", 2, (2000.0, 2000.0)), ("Steinlaeufer", 3, (3000.0, 3000.0))):
        sx, sz = home[0], home[1] + 60.0
        a.go(sx, sz)
        b.go(sx + 1.0, sz)
        time.sleep(0.6)   # Stelle beim Hub angekommen
        t0, r = shoot(i)
        a.go(sx, sz + 20.0)
        b.go(sx + 1.0, sz + 20.0)
        t_end = time.time() + 45.0
        while time.time() < t_end:
            tr = track(i, t0, home, sx, sz, t_end)
            if tr["gave"] is not None and time.time() - t0 > tr["gave"][0] + 3.5:
                break
            time.sleep(0.2)
        tr = track(i, t0, home, sx, sz, t_end)
        res[name] = tr
        if i == 0:
            tr1 = track(1, t0, (998.5, 1002.5), sx, sz, t_end)
            res["Waechter2"] = tr1
        ea, eb = a.last_entry(i), b.last_entry(i)
        dd = math.hypot(ea[1] - eb[1], ea[2] - eb[2]) if ea and eb else (0.0 if not ea and not eb else 9e9)
        print("METRIC hub_%s treffer %s, chase_nach %s s, weg_2s_richtung_schuetze %.2f m (Winkel %.0f Grad), weg_bis_aufgeben %.1f m, aufgeben %s, danach_3s_naeher_heim %.2f m, koop_unterschied %.3f m" % (
            name, "ok" if r and r.get("ok") else r, "%.2f" % tr["chase"] if tr["chase"] is not None else "-", tr["d2"], tr["ang"], tr["path"],
            "%.1f s %s" % tr["gave"][:2] if tr["gave"] else "-", tr["home_gain"], dd))
        need = 2.0 if i == 0 else 3.0
        check("Hub %s aus 60 m: binnen 0,5 s chase" % name, tr["chase"] is not None and tr["chase"] <= 0.5, "%s s" % tr["chase"])
        check("Hub %s: in 2 s >= %.0f m in Richtung Schuetze (Winkel <= 30 Grad)" % (name, need), tr["d2"] >= need and tr["ang"] <= 30.0, "%.2f m, %.0f Grad" % (tr["d2"], tr["ang"]))
        check("Hub %s: Leine haelt (Weg bis zum Aufgeben <= 60 m), danach heim statt stehen (>= 1 m in 3 s)" % name,
              tr["gave"] is not None and tr["path"] <= 60.0 and tr["home_gain"] >= 1.0, "%.1f m, %s, %.2f m" % (tr["path"], tr["gave"][:2] if tr["gave"] else "-", tr["home_gain"]))
        check("Koop %s: Anna und Ben sehen dieselbe Stelle (<= 0,05 m)" % name, dd <= 0.05, "%.3f m" % dd)
    w1, w2 = res["Waechter"], res["Waechter2"]
    awake = sum(1 for t in (w1, w2) if t["d2"] >= 1.0)
    print("METRIC hub_waechtergruppe losgelaufen %d von 2 (Weg in 2 s: %.2f / %.2f m)" % (awake, w1["d2"], w2["d2"]))
    check("Hub Waechtergruppe: nach einem Pfeil auf EINEN laufen BEIDE los (>= 1 m in 2 s)", awake == 2, "%d von 2" % awake)

    # ---- 2: Suchen und Erfrischen (Woelfe 4 und 5): Schuss aus 30 m (Osten), dann 45 m quer ausser Sicht ----
    def hide_run(i, home, refresh):
        s1 = (home[0] + 30.0, home[1])
        a.go(*s1)
        b.go(s1[0], s1[1] + 1.0)
        time.sleep(0.6)
        t0, r0 = shoot(i)
        print("INFO Wolf %d Schuss aus 30 m: %s" % (i, r0))
        a.go(s1[0], s1[1] + 45.0)   # versteckt: ausser Sicht (W_LOSE 35 m)
        b.go(s1[0] + 1.0, s1[1] + 45.0)
        goal, t_arr, t_arr2, t_gave, s2 = s1, None, None, None, None
        t_end = time.time() + 50.0
        while time.time() < t_end and t_gave is None:
            e = a.last_entry(i)
            now = time.time() - t0
            if e is not None:
                d = math.hypot(e[1] - goal[0], e[2] - goal[1])
                if t_arr is None and d <= 2.1:
                    t_arr = now
                elif s2 is not None and t_arr2 is None and d <= 2.1:
                    t_arr2 = now
                if e[4] == "return" and t_arr is not None:
                    t_gave = now
                if refresh and t_arr is not None and s2 is None and now >= t_arr + 4.0:
                    s2 = (home[0] - 10.0, home[1])   # 40 m von der ersten Stelle: ausser Sicht
                    a.go(*s2)
                    b.go(s2[0], s2[1] + 1.0)
                    time.sleep(0.6)
                    print("INFO Wolf %d zweiter Schuss (%.1f s): %s" % (i, time.time() - t0, shoot(i)[1]))
                    a.go(s2[0], s2[1] - 45.0)
                    b.go(s2[0] + 1.0, s2[1] - 45.0)
                    goal = s2
            time.sleep(0.05)
        if t_arr is None or t_gave is None:
            en = a.entries(i, t0)
            print("INFO Wolf %d Verlauf (%d Eintraege): %s" % (i, len(en), [(round(ts - t0, 1), e[1], e[2], e[4]) for ts, e in en[::10]]))
        return t_arr, t_arr2, t_gave
    arr, _, gave = hide_run(4, (4000.0, 4000.0), False)
    search = gave - arr if arr is not None and gave is not None else None
    print("METRIC hub_suche wolf an_der_stelle_nach %s s, aufgegeben_nach %s s, suche %s s" % (arr and round(arr, 2), gave and round(gave, 2), search and round(search, 2)))
    check("Hub Wolf erreicht die Stelle des Schuetzen, sucht <= 8 s und gibt auf (7,5..8,6 s, Takt 0,1 s)", search is not None and 7.5 <= search <= 8.6, "%s s" % (search and round(search, 2)))
    arr1, arr2, gave2 = hide_run(5, (5000.0, 5000.0), True)
    search2 = gave2 - arr2 if arr2 is not None and gave2 is not None else None
    print("METRIC hub_erfrischt wolf erste_stelle %s s, zweite_stelle %s s, aufgegeben %s s, suche_an_der_zweiten %s s, ab_erster_ankunft %s s" % (
        arr1 and round(arr1, 2), arr2 and round(arr2, 2), gave2 and round(gave2, 2), search2 and round(search2, 2), gave2 and arr1 and round(gave2 - arr1, 2)))
    check("Hub zweiter Treffer erfrischt: Wolf laeuft zur neuen Stelle und sucht dort wieder volle 8 s (ab erster Ankunft > 12 s)",
          search2 is not None and 7.5 <= search2 <= 8.6 and gave2 - arr1 > 12.0, "%s s, %s s" % (search2 and round(search2, 2), gave2 and arr1 and round(gave2 - arr1, 2)))

    # ---- 3: Haus dazwischen (Wolf 6, Haus 25 m noerdlich) ----
    HX, HZ = 6000.0, 6025.0
    rid = [0]

    def module(**m):
        rid[0] += 1
        a.c.send(t="module", rid=rid[0], **m)
        return a.c.of("module", rid=rid[0], timeout=4.0)
    us = [module(op="place", id="floor", pos=[HX, Y, HZ], rot=0),
          module(op="place", id="wall", pos=[HX, Y + 0.25, HZ - 2.0], rot=0), module(op="place", id="wall", pos=[HX, Y + 0.25, HZ + 2.0], rot=0),
          module(op="place", id="wall", pos=[HX - 2.0, Y + 0.25, HZ], rot=1), module(op="place", id="wall", pos=[HX + 2.0, Y + 0.25, HZ], rot=1),
          module(op="place", id="ceiling", pos=[HX, Y + 3.25, HZ], rot=0)]
    check("Aufbau Haus (Boden, 4 Waende, Decke) vom Hub angenommen", all(u and u.get("ok") for u in us), str([u and u.get("ok") for u in us]))
    a.go(HX - 0.4, HZ + HIN - 0.4)   # an der Rueckwand: der Wolf muesste herein
    b.go(HX + 0.4, HZ + HIN - 0.4)
    time.sleep(0.6)
    t3, r3 = shoot(6)
    time.sleep(14.0)
    en = a.entries(6, t3)
    intr = sum(1 for ts, e in en if abs(e[1] - HX) < HOUT and abs(e[2] - HZ) < HOUT)
    near = min((math.hypot(e[1] - HX, e[2] - HZ) for ts, e in en), default=9e9)
    dmg = a.of_type("cdamage", t3) + b.of_type("cdamage", t3)
    print("METRIC hub_haus treffer %s, eindringlinge %d in %d Takten, naechster_zur_hausmitte %.2f m, schaden %d" % (r3 and r3.get("ok"), intr, len(en), near, len(dmg)))
    check("Hub Haus dazwischen: gereizter Wolf kommt ans Haus (<= 4 m zur Mitte), 0 Eindringlinge, 0 Schaden", near <= 4.0 and intr == 0 and not dmg, "%.2f m, %d, %d" % (near, intr, len(dmg)))
    log = (D / "hub.log").read_text()
    check("Hub-Log ohne Traceback", "Traceback" not in log, log[-600:] if "Traceback" in log else "")
finally:
    hub.terminate()
    hub.wait(timeout=5)
print("ZUSAMMENFASSUNG %d Fehler" % fails)
sys.exit(1 if fails else 0)
