#!/usr/bin/env python3
"""T367: geteilte Kartenmarkierungen im Hub.
Anna sendet; Ben bekommt sie (Steuerzeichen und Ueberlaenge gefiltert, hoechstens 20); Cleo sieht sie beim Beitritt im welcome;
Anna selbst bekommt kein Echo; leer nimmt zurueck. Gegenprobe: am Stand ohne T367 rot. Aufruf: marks_test.py [--hub PFAD/hub.py]"""
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
HUB = Path(sys.argv[sys.argv.index("--hub") + 1]) if "--hub" in sys.argv else HERE / "hub.py"
sys.path.insert(0, str(Path(__file__).resolve().parent))
from hub_test import C, wait_listening  # noqa: E402

PORT = 18868
GEN = {"size_m": 1100.0, "resolution": 257, "max_height_m": 240.0, "sea_fraction": 0.4}
fails = 0


def check(name, ok, info=""):
    global fails
    print("CHECK %s %s %s" % (name, "OK  " if ok else "FAIL", info), flush=True)
    fails += 0 if ok else 1


D = Path(tempfile.mkdtemp())


def join(name, pid, create=False):
    c = C("127.0.0.1", PORT)
    c.send(t="join", name=name, pid=pid, welt="testwelt", passwort="test", **({"create": {"seed": 1, "gen": GEN}} if create else {}))
    return c, c.of("welcome", 5.0)


env = dict(os.environ, PW_BIND="127.0.0.1", PW_HUB_PORT=str(PORT), PW_DATA=str(D), WORLD_testwelt="test")
hub = subprocess.Popen([sys.executable, str(HUB)], env=env, stderr=open(D / "hub.log", "a"))
try:
    wait_listening(PORT)
    a, wa = join("Anna", "aaaa1111", True)
    b, wb = join("Ben", "bbbb2222")
    check("Beitritt beider", bool(wa) and bool(wb))
    a.send(t="marks", list=[[0, 0, 10.5, -3.0, 2, "Haus\u0007\u202eam Fluss mit sehr langem Namen"], [1, 0, 5.0, 6.0, 9, ""], ["x", 0, 0, 0, 0, "kaputt"], [0, 0, 1]])
    m = b.of("marks", 3.0)
    got = m["list"] if m else []
    check("Ben bekommt Annas 2 gueltige Eintraege", bool(m) and m["id"] == wa["id"] and len(got) == 2, str(got))
    check("Name ohne Steuerzeichen, hoechstens 16", bool(got) and got[0][5] == "Hausam Fluss mit", repr(got[0][5]) if got else "")
    check("Symbol auf 0..3 begrenzt", len(got) == 2 and got[1][4] == 3, "")
    check("Anna bekommt kein Echo", a.of("marks", 0.5) is None)
    c, wc = join("Cleo", "cccc3333")
    wm = (wc or {}).get("marks", [])
    check("Cleo sieht sie beim Beitritt", len(wm) == 1 and wm[0]["id"] == wa["id"] and len(wm[0]["list"]) == 2, str(wm)[:80])
    a.send(t="marks", list=[[0, 0, float(i), 0.0, 0, "m%d" % i] for i in range(30)])
    m = b.of("marks", 3.0)
    check("hoechstens 20", bool(m) and len(m["list"]) == 20, str(len(m["list"]) if m else None))
    a.send(t="marks", list=[])
    m = b.of("marks", 3.0)
    d, wd = join("Dora", "dddd4444")
    check("leer nimmt zurueck", bool(m) and m["list"] == [] and (wd or {}).get("marks") == [], str((wd or {}).get("marks")))
    check("Hub ohne Fehler", "Traceback" not in (D / "hub.log").read_text())
finally:
    hub.terminate()
    hub.wait()
print("ZUSAMMENFASSUNG", fails, "Fehler")
print("T367 " + ("OK" if fails == 0 else "ROT"))
sys.exit(1 if fails else 0)
