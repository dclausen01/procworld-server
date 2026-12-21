#!/usr/bin/env python3
"""T456: Zustand "sled" (Mitspieler auf dem Schlitten) geht ueber den Hub; Unbekanntes wird weiter zu "walk". Gegenprobe: Stand master (ohne "sled") rot. Aufruf: marks_test.py [--hub PFAD/hub.py]"""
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

PORT = 18869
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
    def st_seen(state):
        """Anna sendet wiederholt `state`; liefert den Zustand, den Ben fuer Anna zuletzt sieht."""
        got = None
        for k in range(12):
            a.send(t="pos", seg=[0, 0], x=1.0 + 0.1 * k, y=2.0, z=3.0, yaw=0.5, st=state)
            time.sleep(0.25)
            while True:
                m = b.of("pos", 0.05)
                if m is None:
                    break
                for p in m.get("players", []):
                    if p.get("id") == wa["id"]:
                        got = p.get("st")
            if got == state or (state == "unsinn" and got == "walk"):
                break
        return got

    got = st_seen("sled")
    check("Ben sieht Anna auf dem Schlitten (st = sled)", got == "sled", str(got))
    got = st_seen("unsinn")
    check("Unbekannter Zustand wird zu walk", got == "walk", str(got))
    check("Hub ohne Fehler", "Traceback" not in (D / "hub.log").read_text())
finally:
    hub.terminate()
    hub.wait()
print("ZUSAMMENFASSUNG", fails, "Fehler")
print("T456 " + ("OK" if fails == 0 else "ROT"))
sys.exit(1 if fails else 0)
