#!/usr/bin/env python3
"""T151: Ruinenwaechter im Hub. Zwei Bot-Clients (Anna, Ben) an einem eigenen Hub: vor dem Nehmen keine Angriffe, guard_wake weckt (fuer alle),
2 Schaden je Schlag nur im Kegel, Takt 2,5 s je Waechter, zwei Waechter nie in derselben Sekunde, 45 m -> sofort heim, reglos am Posten (T254; frueher 20 s Warten),
Hieb weckt, Wachzustand aus creature_init. Aufruf: t151_test.py"""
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
PORT = 18796
CREATE = {"seed": 7, "gen": {"size_m": 1100.0, "resolution": 257, "max_height_m": 110.0, "sea_fraction": 0.4}}
GRID = "1" * (41 * 41)
fails = 0


def check(name, ok, info=""):
    global fails
    print("CHECK %s %s %s" % (name, "OK  " if ok else "FAIL", info))
    fails += 0 if ok else 1


class Player:
    def __init__(self, name, pid, x, z, create=False):
        self.yaw, self.sh = 0.0, False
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
                self.c.send(t="pos", x=self.x, y=5.0, z=self.z, yaw=self.yaw, pitch=0.0, st="walk", lr=0.0, sh=self.sh)
            except OSError:
                return
            time.sleep(0.1)

    def of_type(self, t, since=0.0):
        with self.c.cv:
            return [(ts, m) for ts, m in self.c.msgs if m.get("t") == t and ts >= since]

    def last_entry(self, i):
        for ts, m in reversed(self.of_type("creatures")):
            for e in m["list"]:
                if e[0] == i:
                    return e
        return None


def guard(site, hx, hz, gx, gz, awake=False):
    return {"kind": "guard", "site": site, "hx": hx, "hz": hz, "x": hx, "z": hz, "yaw": 0.0, "grid": GRID, "gx": gx, "gz": gz, "awake": awake}


D = Path(tempfile.mkdtemp())
env = dict(os.environ, PW_BIND="127.0.0.1", PW_HUB_PORT=str(PORT), PW_DATA=str(D), WORLD_testwelt="test")
hub = subprocess.Popen([sys.executable, str(HERE / "hub.py")], env=env, stderr=open(D / "hub.log", "a"))
try:
    wait_listening(PORT)
    a = Player("Anna", "aaaa1111", 3000.0, 3000.0, create=True)
    a.c.send(t="creature_init", list=[
        guard("ruin_1", 100.0, 97.5, 100.0, 100.0), guard("ruin_1", 100.0, 102.5, 100.0, 100.0),      # 0, 1: Sockel bei (100, 100)
        guard("tower_0", 400.0, 397.5, 400.0, 400.0, awake=True), guard("tower_0", 400.0, 402.5, 400.0, 400.0),   # 2, 3: im Spielstand schon genommen
        guard("workshop_0", -300.0, -302.5, -300.0, -300.0), guard("workshop_0", -300.0, -297.5, -300.0, -300.0)])  # 4, 5
    full = a.c.of("creatures", timeout=2.0)
    st = [e[4] for e in full["list"]] if full else []
    check("creature_init mit kind guard: 6 Eintraege, Leben 14", full is not None and len(full["list"]) == 6 and all(e[6] == 14 for e in full["list"]), str(full and [e[6] for e in full["list"]]))
    check("Wachzustand aus creature_init: genommen -> idle (beide der Ruine), sonst dormant", st == ["dormant", "dormant", "idle", "idle", "dormant", "dormant"], str(st))
    b = Player("Ben", "bbbb2222", 3000.0, 3000.0)

    # ---- vor dem Nehmen: beide stehen 10 s daneben ----
    a.x, a.z = 100.0, 100.0      # am Sockel, zwischen beiden Waechtern (je 2,5 m)
    b.x, b.z = 108.0, 100.0      # Ben 8 m daneben
    t0 = time.time()
    time.sleep(10.0)
    pre_atk = [e for ts, m in a.of_type("creatures", t0) for e in m["list"] if e[0] in (0, 1) and e[5] != ""]
    pre_dmg = a.of_type("cdamage", t0) + b.of_type("cdamage", t0)
    pre_st = {e[4] for ts, m in a.of_type("creatures", t0) for e in m["list"] if e[0] in (0, 1)}
    check("vor dem Nehmen: 10 s daneben -> 0 Angriffe, 0 Schaden, Zustand dormant", not pre_atk and not pre_dmg and pre_st == {"dormant"}, "%d Angriffsphasen, %d cdamage, Zustaende %s" % (len(pre_atk), len(pre_dmg), pre_st))

    # ---- Anna nimmt das Fundstueck: guard_wake ----
    t_wake = time.time()
    a.c.send(t="guard_wake", site="ruin_1")
    time.sleep(10.5)
    dmg = a.of_type("cdamage", t_wake)
    per = {0: [], 1: []}
    for ts, m in dmg:
        per.setdefault(m["i"], []).append(ts)
    gaps = [per[k][j] - per[k][j - 1] for k in (0, 1) for j in range(1, len(per[k]))]
    allts = sorted((ts, m["i"]) for ts, m in dmg)
    cross = min([allts[j][0] - allts[j - 1][0] for j in range(1, len(allts)) if allts[j][1] != allts[j - 1][1]] or [99.0])
    print("METRIC hub_takt schlaege %d, je Waechter %s, Abstaende %s, kleinster Abstand zweier Waechter %.2f s" % (
        len(dmg), {k: len(v) for k, v in per.items()}, [round(g, 2) for g in gaps], cross))
    check("nach guard_wake: beide Waechter treffen Anna (cdamage von 0 und 1)", len(per[0]) >= 2 and len(per[1]) >= 2, str({k: len(v) for k, v in per.items()}))
    check("Takt je Waechter 2,5 s +-0,2 (Hub, 10-Hz-Raster)", gaps and all(2.3 <= g <= 2.7 for g in gaps), str([round(g, 2) for g in gaps]))
    check("kein Doppelangriff: zwei Waechter nie in derselben Sekunde (>= 1,0 s)", 1.0 <= cross < 99.0, "%.2f s" % cross)
    check("Ben 8 m daneben (ausserhalb des 3-m-Kegels) bekommt keinen Schaden", not b.of_type("cdamage", t_wake), "%d" % len(b.of_type("cdamage", t_wake)))
    ea, eb = a.last_entry(0), b.last_entry(0)
    check("beide Clients sehen denselben Waechter-Zustand (Ben ohne eigenen Fund)", ea is not None and eb is not None and ea[4] == eb[4] and ea[4] in ("chase", "stun"), "Anna %s, Ben %s" % (ea and ea[4], eb and eb[4]))

    # ---- beide gehen auf 45 m: sofort heim und reglos (T254) ----
    a.x, a.z = 145.0, 100.0
    b.x, b.z = 100.0, 145.0
    t_out = time.time()
    t_idle = None
    while time.time() - t_out < 30.0:
        e0, e1 = a.last_entry(0), a.last_entry(1)
        if e0 and e1 and e0[4] == "idle" and e1[4] == "idle":
            t_idle = time.time() - t_out
            break
        time.sleep(0.05)
    e0 = a.last_entry(0)
    dpost = math.hypot(e0[1] - 100.0, e0[2] - 97.5) if e0 else -1
    print("METRIC hub_verlassen reglos nach %s s, Abstand zum Posten %.2f m" % (("%.2f" % t_idle) if t_idle else "nie", dpost))
    check("45 m entfernt: sofort heim, reglos am Posten nach <= 5 s (T254 ersetzt die 20 s Warten; Waechter stand 3-4 m vom Posten, T311 umkreist)", t_idle is not None and t_idle <= 5.0 and dpost < 0.6, "%s s, %.2f m" % (t_idle, dpost))
    t1 = time.time()
    time.sleep(3.0)
    still = [e for ts, m in a.of_type("creatures", t1) for e in m["list"] if e[0] in (0, 1) and (e[4] != "idle" or e[5] != "")]
    check("reglos: 3 s lang idle, keine Angriffsphase", not still, "%d abweichende Eintraege" % len(still))
    check("Hub-Log: Waechter erwacht mit Namen", "WAECHTER ruin_1 erwacht (Fundstueck genommen von Anna)" in (D / "hub.log").read_text(), "")

    # ---- Hieb weckt (Ruine ohne Nehmen) ----
    a.x, a.z = -300.0, -301.0
    time.sleep(0.6)
    a.c.send(t="chit", i=4, dmg=2)
    r = a.c.of("chit", timeout=2.0)
    time.sleep(0.6)
    e5 = a.last_entry(5)
    check("Hieb auf einen schlafenden Waechter weckt beide (Auslegung): 14 -> 12, Partner nicht mehr dormant", r is not None and r.get("ok") and r.get("hp") == 12 and e5 is not None and e5[4] != "dormant", "%s / %s" % (r, e5 and e5[4]))
finally:
    hub.terminate()
    hub.wait(10)
tb = (D / "hub.log").read_text()
check("kein Traceback im Hub-Log", "Traceback" not in tb, tb[-300:] if "Traceback" in tb else "")
print("T151 OK" if fails == 0 else "T151 ROT (%d)" % fails)
sys.exit(1 if fails else 0)
