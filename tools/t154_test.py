#!/usr/bin/env python3
"""T154: Farbvarianten im Hub. creature_init mit var (0..3) -> Leben = Grundleben x 0,7 / 1,0 / 1,4 / 2,0; ungueltige var -> B; Pfeiltreffer ziehen davon ab.
Eigener Hub. Aufruf: t154_test.py"""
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
PORT = 18799
CREATE = {"seed": 7, "gen": {"size_m": 1100.0, "resolution": 257, "max_height_m": 110.0, "sea_fraction": 0.4}}
fails = 0


def check(name, ok, info=""):
    global fails
    print("CHECK %s %s %s" % (name, "OK  " if ok else "FAIL", info))
    fails += 0 if ok else 1


D = Path(tempfile.mkdtemp())
env = dict(os.environ, PW_BIND="127.0.0.1", PW_HUB_PORT=str(PORT), PW_DATA=str(D), WORLD_testwelt="test", PW_DODGE="0")   # T161: Ausweichen aus (Treffer sicher)
hub = subprocess.Popen([sys.executable, str(HERE / "hub.py")], env=env, stderr=open(D / "hub.log", "a"))
try:
    wait_listening(PORT)
    a = C("127.0.0.1", PORT)
    a.send(t="join", name="Anna", welt="testwelt", passwort="test", pid="aaaa1111", create=CREATE)
    a.of("welcome")
    g, gb = "1" * 361, "1" * 1681
    lst = [{"hx": 100.0 + 20 * k, "hz": 100.0, "x": 100.0 + 20 * k, "z": 100.0, "yaw": 0.0, "grid": g, "var": k} for k in range(4)]
    lst.append({"kind": "giant", "hx": 300.0, "hz": 100.0, "x": 300.0, "z": 100.0, "yaw": 0.0, "grid": gb, "var": 3})
    lst.append({"hx": 400.0, "hz": 100.0, "x": 400.0, "z": 100.0, "yaw": 0.0, "grid": g, "var": 9})
    a.send(t="creature_init", list=lst)
    full = a.of("creatures", timeout=2.0)
    hp = [e[6] for e in full["list"]] if full else []
    print("METRIC hub_leben je variante %s" % hp)
    check("Nachtkreatur A/B/C/D im Hub: 4,2 / 6 / 8,4 / 12", hp[:4] == [4.2, 6.0, 8.4, 12.0], str(hp[:4]))
    check("Bergriese D im Hub: 80", len(hp) > 4 and hp[4] == 80.0, str(hp[4:5]))
    check("ungueltige Variante (9) -> B (6)", len(hp) > 5 and hp[5] == 6.0, str(hp[5:6]))
    stop = False

    def pos():
        while not stop:
            a.send(t="pos", x=100.0, y=5.0, z=110.0, yaw=0.0, pitch=0.0, st="walk", lr=0.0, sh=False)
            time.sleep(0.1)
    threading.Thread(target=pos, daemon=True).start()
    time.sleep(0.4)
    a.send(t="arrow_hit", i=0, dmg=3)
    r1 = a.of("chit", timeout=2.0)
    time.sleep(0.7)
    a.send(t="arrow_hit", i=0, dmg=3)
    r2 = a.of("chit", timeout=2.0)
    check("A (4,2 Leben): zwei volle Pfeile erlegen sie (4,2 -> 1,2 -> tot)", r1 and abs(r1["hp"] - 1.2) < 1e-9 and r2 and r2["killed"], "%s / %s" % (r1, r2))
    stop = True
finally:
    hub.terminate()
    hub.wait(10)
tb = (D / "hub.log").read_text()
check("kein Traceback im Hub-Log", "Traceback" not in tb, tb[-300:] if "Traceback" in tb else "")
print("T154 OK" if fails == 0 else "T154 ROT (%d)" % fails)
sys.exit(1 if fails else 0)
