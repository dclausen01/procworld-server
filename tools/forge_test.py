#!/usr/bin/env python3
"""T239: Aufgewertete Waffen im Hub (creature_sim direkt und ein echter Hub).
 1 Schildstufe 0/1/2: Kegel 15/20/25 Grad (8/18/22/30 Grad zur Blickrichtung).
 2 Hiebschaden bis 4 wird angenommen, 5 abgelehnt; Pfeil bis 5,0, 5,5 abgelehnt.
 3 Echter Hub: ein Bot hebt das Schild mit Stufe 2, ein Hieb mit 4 Schaden kommt als chit mit 4 Leben weniger an; unsinnige Stufe zaehlt als 0.
Gegenprobe: am Stand ohne T239 rot.
Aufruf: forge_test.py [--hub PFAD/hub.py]"""
import math
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
HUB = Path(sys.argv[sys.argv.index("--hub") + 1]) if "--hub" in sys.argv else HERE / "hub.py"
sys.path.insert(0, str(HUB.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import creature_sim as cs  # noqa: E402
from hub_test import C, wait_listening  # noqa: E402

PORT = 18863
fails = 0


def check(name, ok, info=""):
    global fails
    print("CHECK %s %s %s" % (name, "OK  " if ok else "FAIL", info))
    fails += 0 if ok else 1


def blocks(level, deg):
    t = {"x": 0.0, "z": 0.0, "yaw": 0.0, "sh": True, "sl": level}   # Blick -Z
    a = math.radians(deg)
    return cs.shield_blocks(t, -2.0 * math.sin(a), -2.0 * math.cos(a))


table = [[blocks(l, d) for d in (8, 18, 22, 30)] for l in range(3)]
check("1 Kegel 15/20/25 Grad", table == [[True, False, False, False], [True, True, False, False], [True, True, True, False]], str(table))


def sim():
    return cs.CreatureSim([{"kind": "giant", "hx": 0.0, "hz": 0.0, "x": 0.0, "z": 0.0, "yaw": 0.0, "var": 1}], seed=3, isle="heimat")


res = {}
for d in (5, 6):   # T325: Stahlaxt 4 + Obsidianschneide 1
    s = sim()
    hp = s.list[0].hp
    r = s.hit(0, d, 0.5, 0.0)
    res[d] = (r["ok"], round(hp - s.list[0].hp, 1))
check("2 Hieb: 5 kostet 5 Leben, 6 wird abgelehnt", res[5] == (True, 5.0) and res[6] == (False, 0.0), str(res))
res = {}
for d in (5.0, 5.5):
    s = sim()
    hp = s.list[0].hp
    r = s.arrow_hit(0, d, 8.0, 0.0)
    res[d] = (r["ok"], round(hp - s.list[0].hp, 1))
check("2 Pfeil: 5,0 wird angenommen, 5,5 abgelehnt", res[5.0][0] and res[5.5] == (False, 0.0), str(res))

# ---- 3 echter Hub
D = Path(tempfile.mkdtemp())
env = dict(os.environ, PW_BIND="127.0.0.1", PW_HUB_PORT=str(PORT), PW_DATA=str(D), WORLD_testwelt="test", PW_DODGE="0")
hub = subprocess.Popen([sys.executable, str(HUB)], env=env, stderr=open(D / "hub.log", "a"))
run = [True]
try:
    wait_listening(PORT)
    c = C("127.0.0.1", PORT)
    c.send(t="join", name="Anna", welt="testwelt", passwort="test", pid="aaaa1111", seg=[0, 0], create={"seed": 1, "gen": {"size_m": 1100.0, "resolution": 257, "max_height_m": 110.0, "sea_fraction": 0.4}})
    c.of("welcome")
    state = {"sl": 2}

    def pos():
        while run[0]:
            try:
                c.send(t="pos", x=502.0, y=5.0, z=500.0, yaw=math.pi / 2, pitch=0.0, st="walk", lr=0.0, sh=True, sl=state["sl"], seg=[0, 0])   # Blick zum Riesen (-x)
            except OSError:
                return
            time.sleep(0.1)

    threading.Thread(target=pos, daemon=True).start()
    c.send(t="creature_init", seg=[0, 0], list=[{"kind": "giant", "hx": 500.0, "hz": 500.0, "x": 500.0, "z": 500.0, "yaw": 0.0, "var": 1}])
    time.sleep(0.8)
    with c.cv:
        n = len(c.msgs)
    c.send(t="chit", i=0, dmg=4)
    time.sleep(0.8)
    with c.cv:
        hit = next((m for _, m in c.msgs[n:] if m.get("t") == "chit"), {})
    check("3 echter Hub: Hieb 4 angenommen, Leben 40 -> 36", hit.get("ok") is True and abs(float(hit.get("hp", 0)) - 36.0) < 1e-6, str(hit))
    state["sl"] = 99
    time.sleep(0.6)
    log = (D / "hub.log").read_text()
    check("3 unsinnige Schildstufe laesst den Hub laufen", hub.poll() is None and "Traceback" not in log, "")
finally:
    run[0] = False
    hub.terminate()
    hub.wait()
print("ZUSAMMENFASSUNG", fails, "Fehler")
print("T239 " + ("OK" if fails == 0 else "ROT"))
sys.exit(1 if fails else 0)
