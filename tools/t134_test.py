#!/usr/bin/env python3
"""T134: Ponys im Hub (Zutraulichkeit einmal, Fuettern, exklusives Reiten, Herden im Hub-Stand). Eigener Hub; PW_SIM_SPEED=10 laesst die Ponyzeit 10x schneller laufen
(120 s Pony-Zeit = 12 s Wartezeit). Aufruf: t134_test.py"""
import json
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
SPEED = 10.0
CREATE = {"seed": 7, "gen": {"size_m": 1100.0, "resolution": 257, "max_height_m": 110.0, "sea_fraction": 0.4}}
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
        self.id = self.welcome["id"]
        self.x, self.z, self.speed_x = x, z, 0.0
        self.follow = None       # (i, dx, dz): Spieler bleibt neben dem Pony i (es streift umher)
        self.run = True
        threading.Thread(target=self._pos, daemon=True).start()

    def _pos(self):
        while self.run:
            try:
                if self.follow is not None:
                    e = self.entry(self.follow[0])
                    if e is not None:
                        self.x, self.z = e[1] + self.follow[1], e[2] + self.follow[2]
                self.x += self.speed_x * 0.1
                self.c.send(t="pos", x=self.x, y=5.0, z=self.z, yaw=0.0, pitch=0.0, st="walk")
            except OSError:
                return
            time.sleep(0.1)

    def entry(self, i):
        with self.c.cv:
            msgs = list(self.c.msgs)
        for ts, m in reversed(msgs):
            if m.get("t") == "ponies":
                for e in m["list"]:
                    if e[0] == i:
                        return e
        return None

    def stop(self):
        self.run = False


procs = []


def start_hub(data):
    env = dict(os.environ, PW_BIND="127.0.0.1", PW_HUB_PORT=str(PORT), PW_DATA=str(data), WORLD_testwelt="test", PW_SIM_SPEED=str(SPEED))
    p = subprocess.Popen([sys.executable, str(HERE / "hub.py")], env=env, stderr=open(Path(data) / "hub.log", "a"))
    procs.append(p)
    wait_listening(PORT)
    return p


# Raster, das Pony 0 auf die Mittelzelle (2 x 2 m) sperrt: es kann nicht fortstreifen, ruhige Spieler bleiben dauerhaft in 8 m
GRID_BOX = "".join("1" if (r == 9 and c == 9) else "0" for r in range(19) for c in range(19))
D = Path(tempfile.mkdtemp())
try:
    hub = start_hub(D)
    a = Player("Anna", "aaaa1111", 101.5, 100.0, create=True)   # von Anfang an neben Pony 0: kein Sprung, der als Sprint zaehlt
    check("welcome ohne Ponys (None): Client soll pony_init schicken", a.welcome["ponies"] is None, "")
    a.c.send(t="pony_init", list=[{"hx": "x"}])
    err = a.c.of("error", timeout=2.0)
    check("pony_init ungueltig -> error, Hub lebt", err is not None, str(err and err.get("reason")))
    a.c.send(t="pony_init", list=[{"hx": 100.0, "hz": 100.0, "x": 100.0, "z": 100.0, "grid": GRID_BOX}, {"hx": 600.0, "hz": 600.0, "x": 600.0, "z": 600.0}])
    full = a.c.of("ponies", timeout=2.0)
    check("pony_init: Hub verteilt den Stand (2 Ponys, Zutraulichkeit 0,30, Futter 0, kein Reiter)", full is not None and full["full"] and full["list"][0][5] == 0.3 and full["list"][0][6] == 0 and full["list"][0][7] == 0, str(full and full["list"][0]))
    b = Player("Ben", "bbbb2222", 100.0, 101.5)
    # --- Zutraulichkeit: beide stehen ruhig in 8 m (hier 5 m) -> einmal, nicht doppelt gezaehlt ---
    # T169: 0,30 -> 0,60 in 15 s Pony-Zeit (0,02/s). Gemessen wird die Zeit bis 0,60 aus dem Zustandsstrom: einmal gezaehlt ~15 s, je Spieler doppelt ~7,5 s.
    t0 = time.time()
    t60 = None
    while time.time() - t0 < 40.0 / SPEED + 2.0:
        e0 = a.entry(0)
        if t60 is None and e0 is not None and e0[5] >= 0.60 - 1e-6:
            t60 = (time.time() - t0) * SPEED
        time.sleep(0.02)
    ea, eb = a.entry(0), b.entry(0)
    print("METRIC zutraulichkeit_060_nach %s s Pony-Zeit (anna=%s ben=%s, danach Deckel)" % (t60 and round(t60, 1), ea and ea[5], eb and eb[5]))
    check("Zutraulichkeit bei beiden gleich (±0,02)", ea is not None and eb is not None and abs(ea[5] - eb[5]) <= 0.02, "A %.3f, B %.3f" % (ea[5], eb[5]))
    check("T169 0,30 -> 0,60 nach 15 s Pony-Zeit ±3 (10-Hz-Takt bei zehnfacher Hub-Zeit) - EINMAL gezaehlt, nicht je Spieler (doppelt waeren es 7,5 s)", t60 is not None and abs(t60 - 15.0) <= 3.0, "%s s" % t60)
    check("T169 zahm im Hub-Stand (Eintrag Feld 8)", ea is not None and len(ea) >= 10 and ea[8] == 1, str(ea))
    check("ohne Fuettern hoechstens 0,65", ea[5] <= 0.65 + 1e-6, "")
    # --- Fuettern ist eine Hub-Operation ---
    time.sleep(0.3)
    p0 = a.entry(0)
    b.c.msgs.clear()
    ok_feeds = 0
    for k in range(5):
        a.c.send(t="pfeed", i=0)
        r = a.c.of("pfeed", timeout=2.0)
        rb = b.c.of("pfeed", timeout=2.0)
        if r and r["ok"]:
            ok_feeds += 1
        time.sleep(0.15)
    time.sleep(0.4)
    eb = b.entry(0)
    print("METRIC fuetterzaehler_a %d b_sieht %s zutraulichkeit_b %.3f" % (ok_feeds, eb and eb[6], eb[5]))
    check("A fuettert 5x: Hub bestaetigt jede Gabe, Futterzaehler bei B = 5", ok_feeds == 5 and eb is not None and eb[6] == 5, "B sieht %s" % (eb and eb[6]))
    check("Zutraulichkeit stieg mit dem Futter (+0,10 je Gabe, Deckel 1,0)", eb[5] > 0.65, "%.3f" % eb[5])
    far = Player("Dora", "dddd4444", 3000.0, 3000.0)
    far.c.send(t="pfeed", i=0)
    rf = far.c.of("pfeed", timeout=2.0)
    check("Fuettern aus 4000 m: abgelehnt (kein Verbrauch beim Client)", rf is not None and not rf["ok"] and "zu weit" in rf["reason"], str(rf))
    # --- Reiten ist exklusiv ---
    time.sleep(0.4)
    a.c.msgs.clear()
    b.c.msgs.clear()
    a.c.send(t="pmount", i=0)
    ra = a.c.of("pride", timeout=2.0)
    rbb = b.c.of("pride", timeout=2.0)
    check("A steigt auf: pride an alle (Reiter = A)", ra is not None and ra["rider"] == a.id and rbb is not None and rbb["rider"] == a.id, str(ra))
    b.c.send(t="pmount", i=0)
    rj = b.c.of("pmount", timeout=2.0)
    check("B versucht aufzusteigen: abgelehnt 'Pony ist schon besetzt'", rj is not None and not rj["ok"] and rj["reason"] == "Pony ist schon besetzt", str(rj))
    # Pony faehrt mit A: A laeuft 12 m, B sieht das Pony an A's Position (+-0,3 m)
    a.speed_x = 4.0
    time.sleep(3.0)
    a.speed_x = 0.0
    time.sleep(0.6)
    eb = b.entry(0)
    dd = math.hypot(eb[1] - a.x, eb[2] - a.z)
    print("METRIC reiter_pos=(%.2f, %.2f) pony_bei_b=(%.2f, %.2f) abstand_m=%.3f zustand=%s reiter=%s" % (a.x, a.z, eb[1], eb[2], dd, eb[4], eb[7]))
    check("B sieht das Pony mit A darauf an dessen Position (±0,3 m)", dd <= 0.3 and eb[4] == "ridden" and eb[7] == a.id, "%.3f m, %s, Reiter %s" % (dd, eb[4], eb[7]))
    # Absteigen: Position bleibt, frei
    a.c.send(t="pdismount")
    rd = a.c.of("pride", timeout=2.0)
    time.sleep(0.5)
    eb2 = b.entry(0)
    check("A steigt ab: pride rider 0, Pony bleibt stehen (Position ±0,3 m)", rd is not None and rd["rider"] == 0 and math.hypot(eb2[1] - eb[1], eb2[2] - eb[2]) <= 0.3 and eb2[7] == 0, "%s" % eb2)
    b.speed_x = 4.0     # B laeuft zum Pony (kein Sprung, Tempo 4 m/s unter der Sprintschwelle)
    t1 = time.time()
    while time.time() - t1 < 6.0 and abs(b.x - eb2[1]) > 1.5:
        time.sleep(0.1)
    b.speed_x = 0.0
    b.z = eb2[2]
    time.sleep(0.3)
    b.c.send(t="pmount", i=0)
    rb2 = b.c.of("pride", timeout=2.0, rider=b.id)
    check("nach dem Absteigen kann B aufsteigen", rb2 is not None and rb2["rider"] == b.id, str(rb2))
    b.c.send(t="pdismount")
    b.c.of("pride", timeout=2.0, rider=0)
    # Aufsteigen ohne Futter: zweites Pony
    eve = Player("Eve", "eeee5555", 601.0, 600.0)   # steht von Anfang an neben Pony 1 (nie gefuettert)
    time.sleep(0.5)
    eve.c.send(t="pmount", i=1)
    rn = eve.c.of("pmount", timeout=2.0, i=1)
    check("Pony 1 (nie gefuettert): Aufsteigen abgelehnt mit Grund", rn is not None and not rn["ok"] and "gefuettert" in rn["reason"], str(rn and rn["reason"]))
    eve.stop()
    eve.c.close()
    # --- Treffer / Sprint senken Zutraulichkeit ---
    a.speed_x = 0.0
    a.x, a.z = b.x + 0.5, b.z + 1.0
    time.sleep(1.0)
    before = b.entry(0)[5]
    a.c.msgs.clear()
    a.c.send(t="phit", i=0)
    rh = a.c.of("phit", timeout=2.0)
    time.sleep(0.5)
    eh = b.entry(0)
    check("T169 Treffer auf ein zahmes Pony: erschrickt (Zustand shy), Zutraulichkeit %.2f bleibt (%s), zahm bleibt" % (before, rh.get("trust") if rh else None),
          rh is not None and rh.get("ok") and abs(before - rh["trust"]) < 0.06 and eh is not None and eh[4] == "shy" and eh[8] == 1, str(eh))
    # Speicher: Stand im Hub-Stand
    for p in (a, b, far):
        p.stop()
    time.sleep(0.5)
    a.c.close(); b.c.close(); far.c.close()
    time.sleep(1.0)
    hub.terminate(); hub.wait(10)
    save = json.loads((D / "testwelt" / "save.json").read_text())
    ponies = save.get("ponies")
    print("METRIC save_ponies %s" % ([(round(p["trust"], 3), p["feeds"]) for p in ponies] if ponies else None))
    check("T169 Hub-Stand traegt zahm und reitbar (Pony 0 nach 5 Gaben)", ponies is not None and ponies[0].get("tame") is True and ponies[0].get("rideable") is True, str(ponies and ponies[0]))
    check("Herden stehen im Hub-Stand (save.json 'ponies': Zutraulichkeit, Futter, Stellen)", ponies is not None and len(ponies) == 2 and ponies[0]["feeds"] == 5, str(ponies and [(round(p["trust"], 3), p["feeds"]) for p in ponies]))
    # --- Neustart: Herden kommen aus dem Hub-Stand ---
    hub = start_hub(D)
    c2 = Player("Cleo", "cccc3333", 300.0, 300.0)
    ws = c2.welcome["ponies"]
    check("nach Hub-Neustart: welcome enthaelt die Herden mit Futterzaehler 5", ws is not None and ws[0][6] == 5 and ws[1][6] == 0, str(ws))
    c2.stop()
    hub.terminate(); hub.wait(10)
finally:
    for p in procs:
        if p.poll() is None:
            p.terminate()
tb = (D / "hub.log").read_text()
check("kein Traceback im Hub-Log", "Traceback" not in tb, tb[-300:] if "Traceback" in tb else "")
print("T134 OK" if fails == 0 else "T134 ROT (%d)" % fails)
sys.exit(1 if fails else 0)
