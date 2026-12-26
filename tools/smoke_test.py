#!/usr/bin/env python3
"""T552: Rauchzeichen im Hub: Weiterreichen an die anderen, kein Echo, hoechstens eines je Sekunde und Client, Unbrauchbares faellt weg, kein Zustand.
Gegenprobe: am Stand ohne T552 rot. Aufruf: smoke_test.py [--hub PFAD/hub.py]"""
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

PORT = 18872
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
    a.send(t="smoke", seg=[1, 0], x=10.5, y=20.0, z=-3.0, s=118.5)
    m = b.of("smoke", 3.0)
    check("Ben bekommt Annas Rauchzeichen (Segment, Ort, Rest)", bool(m) and m["id"] == wa["id"] and m["seg"] == [1, 0] and [m["x"], m["y"], m["z"], m["s"]] == [10.5, 20.0, -3.0, 118.5], str(m))
    check("Anna bekommt kein Echo", a.of("smoke", 0.5) is None)
    time.sleep(1.1)
    a.send(t="smoke", seg=[1, 0], x=1.0, y=1.0, z=1.0, s=100.0)
    a.send(t="smoke", seg=[1, 0], x=2.0, y=1.0, z=1.0, s=100.0)
    first = b.of("smoke", 3.0)
    check("zwei in derselben Sekunde: nur eines geht weiter", bool(first) and first["x"] == 1.0 and b.of("smoke", 0.7) is None, str(first))
    time.sleep(1.1)
    bad = [dict(seg=[0, 0], x="kaputt", y=1.0, z=1.0, s=5.0), dict(seg=[0, 0], x=1.0, y=1.0, z=1.0, s=9999.0), dict(seg="x", x=1.0, y=1.0, z=1.0, s=5.0), dict(seg=[0, 0], s=5.0)]
    for k in bad:
        a.send(t="smoke", **k)
    check("Unbrauchbares (Ort, 9999 s, Segment) geht nicht weiter", b.of("smoke", 1.0) is None)
    a.send(t="chat", text="noch da")
    m = b.of("chat", 3.0)
    check("Anna ist danach noch verbunden", bool(m) and m["text"] == "noch da", str(m))
    c, wc = join("Cleo", "cccc3333")
    check("wer spaeter kommt, bekommt keins (kein Zustand im Hub)", bool(wc) and c.of("smoke", 0.7) is None)
    check("Hub ohne Fehler", "Traceback" not in (D / "hub.log").read_text())
finally:
    hub.terminate()
    hub.wait()
print("ZUSAMMENFASSUNG", fails, "Fehler")
print("T552 " + ("OK" if fails == 0 else "ROT"))
sys.exit(1 if fails else 0)
