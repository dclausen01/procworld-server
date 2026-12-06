#!/usr/bin/env python3
"""T150: Steinlaeufer im Hub (Sprung: Weite/Dauer/Schaden, zwei Clients sehen denselben Sprung, Erholung, Ausweichen, Verlust auf ebenem Boden). Eigener Hub. Aufruf: t150_test.py"""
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
PORT = 18795
CREATE = {"seed": 7, "gen": {"size_m": 1100.0, "resolution": 257, "max_height_m": 110.0, "sea_fraction": 0.4}}
fails = 0


def check(name, ok, info=""):
    global fails
    print("CHECK %s %s %s" % (name, "OK  " if ok else "FAIL", info))
    fails += 0 if ok else 1


class Player:
    """Ein Client, der seine Position mit 10 Hz meldet."""

    def __init__(self, name, pid, x, z, lr=0.0, create=False):
        self.yaw, self.sh = 0.0, False
        self.c = C("127.0.0.1", PORT)
        m = dict(t="join", name=name, welt="testwelt", passwort="test", pid=pid)
        if create:
            m["create"] = CREATE
        self.c.send(**m)
        self.welcome = self.c.of("welcome")
        self.x, self.z, self.lr = x, z, lr
        self.run = True
        threading.Thread(target=self._pos, daemon=True).start()

    def _pos(self):
        while self.run:
            try:
                self.c.send(t="pos", x=self.x, y=5.0, z=self.z, yaw=self.yaw, pitch=0.0, st="walk", lr=self.lr, sh=self.sh)
            except OSError:
                return
            time.sleep(0.1)

    def creature_msgs(self):
        with self.c.cv:
            return [(ts, m) for ts, m in self.c.msgs if m.get("t") == "creatures"]

    def last_entry(self, i):
        for ts, m in reversed(self.creature_msgs()):
            for e in m["list"]:
                if e[0] == i:
                    return e
        return None




GRID_SLOPE = "2" * 361
GRID_FLAT = "1" * 361
D = Path(tempfile.mkdtemp())
env = dict(os.environ, PW_BIND="127.0.0.1", PW_HUB_PORT=str(PORT), PW_DATA=str(D), WORLD_testwelt="test")
hub = subprocess.Popen([sys.executable, str(HERE / "hub.py")], env=env, stderr=open(D / "hub.log", "a"))


def entries(p, i):
    out = []
    for ts, m in p.creature_msgs():
        for e in m["list"]:
            if e[0] == i:
                out.append((ts, e))
    return out


try:
    wait_listening(PORT)
    a = Player("Anna", "aaaa1111", 3000.0, 3000.0, create=True)
    a.c.send(t="creature_init", list=[
        {"kind": "runner", "hx": 100.0, "hz": 100.0, "x": 100.0, "z": 100.0, "yaw": 0.0, "grid": GRID_SLOPE},
        {"kind": "runner", "hx": 500.0, "hz": 500.0, "x": 500.0, "z": 500.0, "yaw": 0.0, "grid": GRID_FLAT},
        {"kind": "runner", "hx": -300.0, "hz": -300.0, "x": -300.0, "z": -300.0, "yaw": 0.0, "grid": GRID_SLOPE},
        {"kind": "runner", "hx": 100.0, "hz": 600.0, "x": 100.0, "z": 600.0, "yaw": 0.0, "grid": GRID_SLOPE}])
    full = a.c.of("creatures", timeout=2.0)
    check("creature_init mit kind runner: 4 Eintraege, Leben 10", full is not None and len(full["list"]) == 4 and all(e[6] == 10 for e in full["list"]), str(full and [e[6] for e in full["list"]]))
    b = Player("Ben", "bbbb2222", 3000.0, 3000.0)

    # ---- Sprung, zwei Clients ----
    a.x, a.z = 103.5, 100.0     # 3,5 m ostlich des Laeufers 0 (der noch ruht, auf seinem Startpunkt)
    b.x, b.z = 100.0, 108.0     # Ben 8 m noerdlich, im selben Revier, ausserhalb des Treffers
    got_dmg = None
    t0 = time.time()
    while time.time() - t0 < 5.0 and got_dmg is None:
        got_dmg = a.c.of("cdamage", timeout=0.2)
    check("Landung trifft Anna (cdamage kommt an, Treffer bei Stillstand im Landepunkt)", got_dmg is not None, str(got_dmg))
    time.sleep(0.5)
    ea, eb = entries(a, 0), entries(b, 0)
    ja = [(ts, e) for ts, e in ea if e[5] == "jump"]
    jb = [(ts, e) for ts, e in eb if e[5] == "jump"]
    check("beide Clients bekommen den Sprung (jump-Eintraege)", len(ja) >= 2 and len(jb) >= 2, "Anna %d, Ben %d Eintraege" % (len(ja), len(jb)))
    sa, la = (ja[0][1][9], ja[0][1][10]), (ja[0][1][7], ja[0][1][8])
    sb, lb = (jb[0][1][9], jb[0][1][10]), (jb[0][1][7], jb[0][1][8])
    jdist = math.hypot(la[0] - sa[0], la[1] - sa[1])
    dev = max(math.hypot(sa[0] - sb[0], sa[1] - sb[1]), math.hypot(la[0] - lb[0], la[1] - lb[1]))
    print("METRIC sprung hub: weite %.2f m, start Anna %s Ben %s, landung Anna %s Ben %s, abweichung %.3f m" % (jdist, sa, sb, la, lb, dev))
    check("Sprungweite im Hub 3,5 m +-0,3", abs(jdist - 3.5) <= 0.3, "%.2f m" % jdist)
    check("Zwei Clients: Start- und Landepunkt des Sprungs weichen < 0,3 m ab", dev < 0.3, "%.3f m" % dev)
    # Verlaufspunkte (mittlere Eintraege) bei beiden gleich
    n = min(len(ja), len(jb))
    mdev = max(math.hypot(ja[k][1][1] - jb[k][1][1], ja[k][1][2] - jb[k][1][2]) for k in range(n))
    check("Zwei Clients: Positionen waehrend des Sprungs weichen < 0,3 m ab", mdev < 0.3, "%d Punkte, max %.3f m" % (n, mdev))
    # Dauer: erster jump-Eintrag bis erster recover-Eintrag (10-Hz-Raster, daher +-0,1 s Rasterfehler)
    rec = [ts for ts, e in ea if e[5] == "recover"]
    dur = rec[0] - ja[0][0] if rec else -1.0
    print("METRIC sprung hub: dauer %.2f s (Raster 0,1 s)" % dur)
    check("Sprungdauer im Hub 0,5 s (0,35 .. 0,75 s wegen 10-Hz-Raster; lokal exakt 0,52 s)", 0.35 <= dur <= 0.75, "%.2f s" % dur)
    check("Ben (8 m daneben) bekam keinen Schaden", b.c.of("cdamage", timeout=0.3) is None, "")

    # ---- Erholungsfenster: Hieb landet, nie ausgewichen ----
    lands = 0
    seen_recover = 0
    for k in range(4):
        a.x, a.z = 103.5, 100.0
        e = None
        t0 = time.time()
        # auf einen recover-Eintrag warten
        base = len(entries(a, 0))
        while time.time() - t0 < 8.0:
            ee = entries(a, 0)
            if len(ee) > base and ee[-1][1][5] == "recover":
                e = ee[-1][1]
                break
            time.sleep(0.02)
        if e is None:
            continue
        seen_recover += 1
        a.x, a.z = e[1] + 1.0, e[2]
        a.c.send(t="chit", i=0, dmg=1)
        r = a.c.of("chit", timeout=1.5)
        if r and r["ok"] and not r["dodged"] and r["hp"] < e[6]:   # T314: Leben skaliert mit der Spielerzahl - gelandet = weniger als vorher
            lands += 1
        while a.c.of("cdamage", timeout=0.05) is not None:
            pass
        time.sleep(1.0)
    check("Erholungsfenster: Hiebe landen alle (kein Ausweichen)", seen_recover >= 3 and lands == seen_recover, "%d von %d" % (lands, seen_recover))

    # ---- Ausweichen ausserhalb der Erholung (Laeufer 2, Spieler daneben) ----
    a.x, a.z = -296.0, -300.0
    time.sleep(1.0)
    d_ok = d_no = 0
    for k in range(14):
        e2 = a.last_entry(2)
        a.x, a.z = e2[1] + 2.0, e2[2]
        time.sleep(0.12)
        e3 = a.last_entry(2)
        if e3[5] in ("recover",) or e3[4] == "stun":
            time.sleep(1.4)
            continue
        a.c.send(t="chit", i=2, dmg=1)
        r = a.c.of("chit", timeout=1.0)
        if r is None or not r["ok"]:
            continue
        if r["dodged"]:
            d_no += 1
        else:
            d_ok += 1
        if r["killed"]:
            break
        time.sleep(0.7)
    print("METRIC ausweichen_hub traf %d ausgewichen %d" % (d_ok, d_no))
    check("Ausserhalb der Erholung: er weicht manchmal aus (>= 1) und manchmal trifft es (>= 1)", d_no >= 1 and d_ok >= 1, "%d trafen, %d ausgewichen" % (d_ok, d_no))

    # ---- ebener Boden: Verfolgung endet nach 8 s; Gegenprobe am Hang ----
    a.x, a.z = 3000.0, 3000.0
    time.sleep(1.0)
    def flee(idx, hx, hz, secs):
        """Anna haelt sich 7 m ostlich des Laeufers (er springt nie an). Gibt (Zeit bis return oder None, Abstand zum Zentrum dabei)."""
        a.x, a.z = hx + 7.0, hz
        t0 = None
        t_start = time.time()
        while time.time() - t_start < secs:
            e = a.last_entry(idx)
            if e is None:
                time.sleep(0.05)
                continue
            if e[4] == "chase" and t0 is None:
                t0 = time.time()
            a.x, a.z = e[1] + 7.0, e[2]
            if e[4] == "return" and t0 is not None:
                return time.time() - t0, math.hypot(e[1] - hx, e[2] - hz)
            time.sleep(0.05)
        return None, 0.0
    t_lost, d_lost = flee(1, 500.0, 500.0, 14.0)
    print("METRIC flachland_hub verfolgung_endet nach %s s, Abstand zum Zentrum %.1f m" % (("%.2f" % t_lost) if t_lost else "nie", d_lost))
    check("Flachland (Hub): Verfolgung endet nach 8 s (7,3 .. 9,0 s)", t_lost is not None and 7.3 <= t_lost <= 9.0, "%s s" % t_lost)
    # Rueckkehr: Abstand sinkt
    ds = []
    a.x, a.z = 545.0, 500.0   # in ACTIVE_R (60 m) bleiben, sonst steht die Simulation still; weit ausserhalb der Sicht
    for k in range(4):
        time.sleep(1.5)
        e = a.last_entry(1)
        ds.append(math.hypot(e[1] - 500.0, e[2] - 500.0) if e else -1)
    check("Rueckkehr ins Revier (Hub): Abstand zum Zentrum nimmt ab", ds[-1] < d_lost - 1.0 or ds[-1] < 3.5, "%.1f -> %s" % (d_lost, [round(v, 1) for v in ds]))
    a.x, a.z = 3000.0, 3000.0
    time.sleep(1.0)
    t_lost2, _ = flee(3, 100.0, 600.0, 12.0)
    check("Gegenprobe Hang (Hub, Gitter '2'): Verfolgung endet in 12 s nicht", t_lost2 is None, "%s" % t_lost2)
finally:
    hub.terminate()
    hub.wait(10)
tb = (D / "hub.log").read_text()
check("kein Traceback im Hub-Log", "Traceback" not in tb, tb[-300:] if "Traceback" in tb else "")
print("T150 OK" if fails == 0 else "T150 ROT (%d)" % fails)
sys.exit(1 if fails else 0)
