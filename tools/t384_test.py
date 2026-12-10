#!/usr/bin/env python3
"""T384: geteiltes Brot. Drei Bot-Clients; Anna isst Brot ("meal").
  - Ben (4 m neben ihr) bekommt die Nachricht mit ihrem Namen, Cara (9 m) nicht, Anna selbst nicht.
  - Grenze: 5,9 m ja, 6,1 m nein. Die Hoehe zaehlt mit (4 m daneben, 6 m hoeher: nein).
  - Zweimal kurz nacheinander: nur einmal (Sperre 5 s). Anderes Essen ("stew") wird nicht verteilt.
Gegenprobe (alter Hub): "Unbekannter Typ" -> rot. Aufruf: t384_test.py"""
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from hub_test import C, wait_listening

HERE = Path(__file__).resolve().parent.parent
PORT = 18885
CREATE = {"seed": 7, "gen": {"size_m": 1100.0, "resolution": 257, "max_height_m": 110.0, "sea_fraction": 0.4}}
fails = 0


def check(name, ok, info=""):
    global fails
    print("CHECK %s %s %s" % (name, "OK  " if ok else "FAIL", info))
    fails += 0 if ok else 1


def at(c, x, y=5.0):
    c.send(t="pos", x=x, y=y, z=10.0, yaw=0.0, pitch=0.0, st="walk", lr=0.0, sh=False, dw=False)


def join(name, pid, create=False):
    c = C("127.0.0.1", PORT)
    m = dict(t="join", name=name, welt="testwelt", passwort="test", pid=pid)
    if create:
        m["create"] = CREATE
    c.send(**m)
    c.of("welcome", timeout=10.0)
    return c


D = Path(tempfile.mkdtemp())
env = dict(os.environ, PW_BIND="127.0.0.1", PW_HUB_PORT=str(PORT), PW_DATA=str(D), WORLD_testwelt="test", PW_DODGE="0")
hub = subprocess.Popen([sys.executable, str(HERE / "hub.py")], env=env, stderr=open(D / "hub.log", "a"))
try:
    wait_listening(PORT)
    a = join("Anna", "aaaa3841", create=True)
    b = join("Ben", "bbbb3842")
    c = join("Cara", "cccc3843")

    def meal(bx, cx, by=5.0, food="bread", pause=5.3):
        time.sleep(pause)
        at(a, 10.0)
        at(b, bx, by)
        at(c, cx)
        time.sleep(0.4)
        a.send(t="meal", food=food)
        return b.of("meal", timeout=1.5), c.of("meal", timeout=0.5)

    rb, rc = meal(14.0, 19.0, pause=0.3)
    check("4 m: Ben bekommt das Brot mit Annas Namen", rb is not None and rb.get("name") == "Anna" and rb.get("food") == "bread", str(rb))
    check("9 m: Cara bekommt nichts", rc is None, str(rc))
    check("Anna selbst bekommt keine Nachricht", a.of("meal", timeout=0.3) is None)
    rb, rc = meal(15.9, 16.1)
    check("Grenze: 5,9 m ja, 6,1 m nein", rb is not None and rc is None, "%s / %s" % (rb is not None, rc is not None))
    rb, rc = meal(14.0, 30.0, by=11.0)
    check("Die Hoehe zaehlt mit (4 m daneben, 6 m hoeher: nein)", rb is None, str(rb))
    rb, _ = meal(14.0, 30.0)
    a.send(t="meal", food="bread")
    check("Zweimal kurz nacheinander: nur einmal", rb is not None and b.of("meal", timeout=1.0) is None)
    rb, _ = meal(14.0, 30.0, food="stew")
    check("Eintopf wird nicht verteilt", rb is None, str(rb))
    err = a.of("error", timeout=0.3)
    check("keine Fehlermeldung des Hubs", err is None, str(err))
finally:
    hub.terminate()
    hub.wait(timeout=10)
log = (D / "hub.log").read_text(errors="replace")
check("kein Traceback im Hub", "Traceback" not in log, log[-300:] if "Traceback" in log else "")
print("RESULT fails=%d" % fails)
sys.exit(1 if fails else 0)
