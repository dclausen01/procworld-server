#!/usr/bin/env python3
"""T137: Wandfackel (walltorch) wird vom Hub angenommen, erscheint bei allen, Abriss nur durch den Erbauer; ein Fundstueck als Modul bleibt abgelehnt."""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from hub_test import C, wait_listening

HERE = Path(__file__).resolve().parent.parent
PORT = 18792
CREATE = {"seed": 7, "gen": {"size_m": 1100.0, "resolution": 257, "max_height_m": 110.0, "sea_fraction": 0.4}}
fails = 0


def check(name, ok, info=""):
    global fails
    print("CHECK %s %s %s" % (name, "OK  " if ok else "FAIL", info))
    fails += 0 if ok else 1


D = Path(tempfile.mkdtemp())
env = dict(os.environ, PW_BIND="127.0.0.1", PW_HUB_PORT=str(PORT), PW_DATA=str(D), WORLD_testwelt="test")
hub = subprocess.Popen([sys.executable, str(HERE / "hub.py")], env=env, stderr=open(D / "hub.log", "a"))
try:
    wait_listening(PORT)
    a = C("127.0.0.1", PORT)
    a.send(t="join", name="Anna", welt="testwelt", passwort="test", pid="aaaa1111", create=CREATE)
    a.of("welcome")
    b = C("127.0.0.1", PORT)
    b.send(t="join", name="Ben", welt="testwelt", passwort="test", pid="bbbb2222")
    b.of("welcome")
    a.send(t="module", op="place", id="wall", pos=[10.0, 3.0, 10.0], rot=0, rid=1)
    w = a.of("module", rid=1)
    check("Wand steht", w is not None and w["ok"], str(w and w.get("reason")))
    a.send(t="module", op="place", id="walltorch", pos=[10.0, 4.7, 10.2], rot=0, rid=2)
    t = a.of("module", rid=2)
    check("Wandfackel wird angenommen (ok: true)", t is not None and t["ok"] and t["piece"]["id"] == "walltorch", str(t))
    tb = b.of("module", op="place", timeout=3.0)
    tb = tb if tb and tb["piece"]["id"] == "walltorch" else b.of("module", op="place", timeout=3.0)
    check("Wandfackel erscheint bei Ben", tb is not None and tb["piece"]["id"] == "walltorch" and tb["piece"]["by"].startswith("Anna#"), str(tb and tb["piece"]))
    uid = t["piece"]["uid"]
    b.send(t="module", op="remove", uid=uid, rid=9)
    rb = b.of("module", rid=9)
    check("Ben darf die Fackel nicht abreissen (nur der Erbauer)", rb is not None and not rb["ok"] and "Erbauer" in rb["reason"], str(rb and rb.get("reason")))
    a.send(t="module", op="remove", uid=uid, rid=3)
    ra = a.of("module", rid=3)
    check("Anna reisst ihre Fackel ab", ra is not None and ra["ok"], "")
    # Gegenprobe: ein Fundstueck ist kein Baumodul
    for fid in ("verwitterter_plan", "alte_werkzeugkiste", "zimmermannsplan", "verwitterte_karte"):
        a.send(t="module", op="place", id=fid, pos=[20.0, 3.0, 20.0], rot=0, rid=40)
        r = a.of("module", rid=40)
        check("Fundstueck %s als Modul abgelehnt" % fid, r is not None and not r["ok"] and "Unbekanntes Modul" in r["reason"], str(r and r.get("reason")))
finally:
    hub.terminate()
    hub.wait(10)
print("T137 OK" if fails == 0 else "T137 ROT (%d)" % fails)
sys.exit(1 if fails else 0)
