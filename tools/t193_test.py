#!/usr/bin/env python3
"""T193: Ueberfahrt ohne Gruppenregel. Zwei Bot-Clients (Anna, Ben) in (0,0), nachts. (1) Ben steht weit weg von allen und beantragt die Ueberfahrt nach
(1,0): nur er bekommt seg_switch, Anna bekommt seg_left "Ben ... Osten" und KEIN seg_switch. (2) Eine Nachtkreatur jagt Anna (6 m): ihr Antrag wird mit
seg_denied (im Kampf: Anna) abgelehnt - die Pruefung "niemand im Kampf" bleibt, aber nur fuer den Antragsteller. Aufruf: t193_test.py"""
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
PORT = 18812
CREATE = {"seed": 7, "gen": {"size_m": 1100.0, "resolution": 257, "max_height_m": 110.0, "sea_fraction": 0.4}}
G19 = "1" * (19 * 19)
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
                self.c.send(t="pos", x=self.x, y=5.0, z=self.z, yaw=0.0, pitch=0.0, st="walk", lr=0.0, sh=False, dw=False, seg=[0, 0])
            except OSError:
                return
            time.sleep(0.05)

    def of_type(self, t, since=0.0):
        with self.c.cv:
            return [(ts, m) for ts, m in self.c.msgs if m.get("t") == t and ts >= since]


def wait_for(fn, timeout):
    t0 = time.time()
    while time.time() - t0 < timeout:
        v = fn()
        if v:
            return v
        time.sleep(0.05)
    return None


D = Path(tempfile.mkdtemp())
env = dict(os.environ, PW_BIND="127.0.0.1", PW_HUB_PORT=str(PORT), PW_DATA=str(D), WORLD_testwelt="test", PW_DODGE="0")
hub = subprocess.Popen([sys.executable, str(HERE / "hub.py")], env=env, stderr=open(D / "hub.log", "a"))
try:
    wait_listening(PORT)
    a = Player("Anna", "aaaa1111", 0.0, 0.0, create=True)
    a.c.send(t="creature_init", list=[{"kind": "", "hx": 6.0, "hz": 0.0, "x": 6.0, "z": 0.0, "yaw": 0.0, "grid": G19}])
    a.c.of("creatures", timeout=2.0)
    a.c.send(t="world_request", what="time", day=0, hour=23.0)
    b = Player("Ben", "bbbb2222", 900.0, 900.0)
    time.sleep(1.0)
    # (1) Ben allein
    t0 = time.time()
    b.c.send(t="seg_req", to=[1, 0], **{"from": [0, 0]})
    sw_b = wait_for(lambda: b.of_type("seg_switch", t0), 3.0)
    left_a = wait_for(lambda: a.of_type("seg_left", t0), 3.0)
    time.sleep(0.5)
    sw_a = a.of_type("seg_switch", t0)
    check("T193 Ben setzt allein ueber: seg_switch nur an Ben", bool(sw_b) and sw_b[0][1]["to"] == [1, 0] and not sw_a, "%s / Anna %d" % (sw_b and sw_b[0][1], len(sw_a)))
    check("T193 Anna bleibt und bekommt seg_left 'Ben', Richtung Osten", bool(left_a) and left_a[0][1]["by"] == "Ben" and left_a[0][1]["dir"] == "Osten", str(left_a and left_a[0][1]))
    # (2) Anna im Kampf
    den = None
    t1 = time.time()
    while time.time() - t1 < 15 and not den:
        a.c.send(t="seg_req", to=[1, 0], **{"from": [0, 0]})
        den = wait_for(lambda: a.of_type("seg_denied", t1), 1.0)
    sw2 = a.of_type("seg_switch", t1)
    check("T193 im Kampf (Nachtkreatur jagt in 6 m): abgelehnt, im Kampf: Anna", bool(den) and den[0][1]["fight"] == ["Anna"] and den[0][1]["apart"] == [] and not sw2, str(den and den[0][1]))
    log = (D / "hub.log").read_text()
    check("T193 Hub-Log nennt die Ueberfahrt allein und die Ablehnung im Kampf", "UEBERFAHRT Ben allein nach 1/0" in log and "UEBERFAHRT Anna nach 1/0 abgelehnt - im Kampf" in log and "Traceback" not in log, "")
finally:
    hub.terminate()
    hub.wait(5)
print("ZUSAMMENFASSUNG %d Fehler" % fails)
sys.exit(1 if fails else 0)
