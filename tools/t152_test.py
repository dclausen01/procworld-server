#!/usr/bin/env python3
"""T152: Pfeile im Hub. arrow wird an alle in der Naehe weitergereicht (Startpunkt + Geschwindigkeit, by_id), zu schnell / ungueltig abgelehnt;
arrow_hit: der Schuetze entscheidet, der Hub prueft Schaden (0,5..3 in halben Punkten) und Abstand (<= 90 m) und fuehrt die Lebenspunkte (Kommazahl),
Ergebnis als chit an alle in der Naehe. Eigener Hub. Aufruf: t152_test.py"""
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
PORT = 18797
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
        self.x, self.z = x, z
        self.run = True
        threading.Thread(target=self._pos, daemon=True).start()

    def _pos(self):
        while self.run:
            try:
                self.c.send(t="pos", x=self.x, y=5.0, z=self.z, yaw=0.0, pitch=0.0, st="walk", lr=0.0, sh=False)
            except OSError:
                return
            time.sleep(0.1)


D = Path(tempfile.mkdtemp())
env = dict(os.environ, PW_BIND="127.0.0.1", PW_HUB_PORT=str(PORT), PW_DATA=str(D), WORLD_testwelt="test", PW_DODGE="0")   # T161: Ausweichen aus (Treffer sicher)
hub = subprocess.Popen([sys.executable, str(HERE / "hub.py")], env=env, stderr=open(D / "hub.log", "a"))
try:
    wait_listening(PORT)
    a = Player("Anna", "aaaa1111", 90.0, 100.0, create=True)
    g = "1" * 361
    a.c.send(t="creature_init", list=[{"hx": 100.0, "hz": 100.0, "x": 100.0, "z": 100.0, "yaw": 0.0, "grid": g},
                                      {"hx": 400.0, "hz": 100.0, "x": 400.0, "z": 100.0, "yaw": 0.0, "grid": g}])
    a.c.of("creatures", timeout=2.0)
    b = Player("Ben", "bbbb2222", 95.0, 110.0)
    time.sleep(0.6)

    # ---- Flug weiterreichen ----
    a.c.send(t="arrow", x=90.0, y=6.6, z=100.0, vx=34.0, vy=8.0, vz=1.0)
    mb = b.c.of("arrow", timeout=2.0)
    check("arrow: Ben bekommt Annas Pfeil (Startpunkt + Geschwindigkeit, by_id)", mb is not None and mb["x"] == 90.0 and mb["vx"] == 34.0 and mb["by_id"] == a.welcome["id"], str(mb))
    ma = a.c.of("arrow", timeout=1.0)
    check("arrow: der Schuetze erkennt seinen eigenen (by_id = eigene Kennung, der Client zeigt ihn nicht doppelt)", ma is not None and ma["by_id"] == a.welcome["id"], str(ma))
    a.c.send(t="arrow", x=90.0, y=6.6, z=100.0, vx=50.0, vy=0.0, vz=0.0)
    e = a.c.of("error", timeout=1.0)
    check("arrow: zu schnell (50 m/s) -> abgelehnt", e is not None and "schnell" in e["reason"], str(e))
    time.sleep(0.3)
    a.c.send(t="arrow", x=90.0, y=6.6, z=100.0, vx=30.0, vy=0.0, vz=0.0)
    a.c.send(t="arrow", x=90.0, y=6.6, z=100.0, vx=30.0, vy=0.0, vz=0.0)   # sofort danach: wird nicht weitergereicht
    time.sleep(0.5)
    with b.c.cv:
        n_b = sum(1 for _, m in b.c.msgs if m.get("t") == "arrow")
    check("arrow: zwei Schuesse in 0 s -> nur einer geht weiter (hoechstens alle 0,25 s)", n_b == 1, "%d" % n_b)

    # ---- Treffer ----
    a.c.send(t="arrow_hit", i=0, dmg=1.5)
    ra = a.c.of("chit", timeout=2.0)
    rb = b.c.of("chit", timeout=2.0)
    check("arrow_hit 1,5: Hub fuehrt Leben 6 -> 4,5 (Kommazahl)", ra is not None and ra["ok"] and abs(ra["hp"] - 4.5) < 1e-9 and ra.get("arrow"), str(ra))
    check("arrow_hit: beide Clients bekommen denselben Lebensstand (Abweichung 0)", rb is not None and rb["hp"] == ra["hp"], "Anna %s, Ben %s" % (ra and ra["hp"], rb and rb["hp"]))
    time.sleep(0.7)   # Benommenheit vorbei
    a.c.send(t="arrow_hit", i=0, dmg=3)
    r3 = a.c.of("chit", timeout=2.0)
    # T314: der erste Pfeil reizt (Begegnung), Ben steht in 40 m -> Leben x1,5 anteilig: 4,5 -> 6,75; der zweite Pfeil: 6,75 -> 3,75 (vorher 4,5 -> 1,5)
    check("arrow_hit 3 (voll gespannt): 6,75 (4,5 x1,5, T314) -> 3,75", r3 is not None and r3["ok"] and abs(r3["hp"] - 3.75) < 1e-9, str(r3))
    for dmg, why in ((5.5, "zu viel"), (0.7, "keine halben Punkte"), (0, "null"), (True, "kein Wert")):
        a.c.send(t="arrow_hit", i=0, dmg=dmg)
        r = a.c.of("chit", timeout=2.0)
        check("arrow_hit %s (%s) -> abgelehnt" % (dmg, why), r is not None and not r["ok"], str(r))
    a.c.send(t="arrow_hit", i=1, dmg=3)
    rf = a.c.of("chit", timeout=2.0)
    check("arrow_hit auf eine Kreatur 310 m entfernt -> abgelehnt (hoechstens 90 m)", rf is not None and not rf["ok"] and "weit" in rf["reason"], str(rf))
    a.c.send(t="chit", i=0, dmg=2)   # Hieb aus 10 m: weiter nur in Nahkampf-Reichweite
    rm = a.c.of("chit", timeout=2.0)
    check("Gegenprobe: Hieb (chit) aus 10 m bleibt abgelehnt (der Pfeilweg oeffnet den Nahkampf nicht)", rm is not None and not rm["ok"], str(rm))
finally:
    hub.terminate()
    hub.wait(10)
tb = (D / "hub.log").read_text()
check("kein Traceback im Hub-Log", "Traceback" not in tb, tb[-300:] if "Traceback" in tb else "")
print("T152 OK" if fails == 0 else "T152 ROT (%d)" % fails)
sys.exit(1 if fails else 0)
