#!/usr/bin/env python3
"""T418 Teil B: Erzadern im Hub. Zwei Clients ernten dieselbe Ader: der Hub zaehlt 3 Ernten insgesamt (nicht 6), meldet den Rest an den anderen,
lehnt Muell ab und behaelt den Stand ueber einen Neustart. Eigener Hub, Wegwerf-Daten. Aufruf: t418_test.py"""
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from hub_test import C, wait_listening

HERE = Path(__file__).resolve().parent.parent
PORT = 18812
CREATE = {"seed": 7, "gen": {"size_m": 1100.0, "resolution": 257, "max_height_m": 110.0, "sea_fraction": 0.4}}
fails = 0


def check(name, ok, info=""):
    global fails
    print("CHECK %s %s %s" % (name, "OK  " if ok else "FAIL", info))
    fails += 0 if ok else 1


def join(name, pid, create=False):
    c = C("127.0.0.1", PORT)
    m = dict(t="join", name=name, welt="testwelt", passwort="test", pid=pid)
    if create:
        m["create"] = CREATE
    c.send(**m)
    wel = c.of("welcome")
    return c, wel


def start(D):
    env = dict(os.environ, PW_BIND="127.0.0.1", PW_HUB_PORT=str(PORT), PW_DATA=str(D), WORLD_testwelt="test")
    h = subprocess.Popen([sys.executable, str(HERE / "hub.py")], env=env, stderr=open(D / "hub.log", "a"))
    wait_listening(PORT)
    return h


D = Path(tempfile.mkdtemp())
hub = start(D)
try:
    a, wa = join("Anna", "aaaa1111", create=True)
    b, wb = join("Bert", "bbbb2222")
    ok_a = ok_b = no_a = no_b = 0
    lefts = []
    for i in range(3):   # abwechselnd, je 3 Versuche: zusammen 6 Anfragen an dieselbe Ader
        a.send(t="ore_mine", cave=0, vein=0)
        ra = a.of("ore", timeout=3.0)
        b.send(t="ore_mine", cave=0, vein=0)
        rb = b.of("ore", timeout=3.0)
        if ra and ra.get("ok"):
            ok_a += 1
            lefts.append(ra["left"])
        else:
            no_a += 1
        if rb and rb.get("ok"):
            ok_b += 1
            lefts.append(rb["left"])
        else:
            no_b += 1
    check("zwei Clients, je 3 Versuche an derselben Ader: der Hub zaehlt 3 Ernten insgesamt, nicht 6", ok_a + ok_b == 3 and no_a + no_b == 3, "Anna %d ok / %d abgelehnt, Bert %d ok / %d abgelehnt" % (ok_a, no_a, ok_b, no_b))
    check("Rest zaehlt herunter 2, 1, 0", lefts == [2, 1, 0], str(lefts))
    st = [m for ts, m in a.msgs if m.get("t") == "ore_state"] if hasattr(a, "msgs") else []
    st_b = [m for ts, m in b.msgs if m.get("t") == "ore_state"]
    check("der jeweils andere erfaehrt den neuen Stand (ore_state)", len(st) + len(st_b) == 3, "Anna %d, Bert %d Meldungen" % (len(st), len(st_b)))
    a.send(t="ore_mine", cave=0, vein=1)
    r = a.of("ore", timeout=3.0)
    check("eine andere Ader derselben Hoehle ist unberuehrt (3 Ernten, hier die erste: Rest 2)", bool(r) and r.get("ok") and r["left"] == 2, str(r))
    for bad in [dict(cave=-1, vein=0), dict(cave=0, vein=999), dict(cave="x", vein=0), dict(cave=True, vein=0), dict(cave=1.5, vein=0)]:
        a.send(t="ore_mine", **bad)
        rr = a.of("ore", timeout=3.0)
        check("Muell %s wird abgewiesen" % str(bad), bool(rr) and not rr.get("ok"), str(rr and rr.get("reason")))
    time.sleep(0.5)
    b.send(t="chat", text="x")
    a.close() if hasattr(a, "close") else None
    b.close() if hasattr(b, "close") else None
finally:
    hub.terminate()
    hub.wait(10)
# Neustart: der Stand bleibt (Speichern beim Beenden)
hub = start(D)
try:
    c3, w3 = join("Cora", "cccc3333")
    ore = w3.get("ore")
    check("nach Hub-Neustart: Stand bleibt (Ader 0 erschoepft, Ader 1 Rest 2)", isinstance(ore, list) and {(e["cave"], e["vein"], e["left"]) for e in ore} == {(0, 0, 0), (0, 1, 2)}, str(ore))
    c3.send(t="ore_mine", cave=0, vein=0)
    r3 = c3.of("ore", timeout=3.0)
    check("erschoepfte Ader gibt auch nach dem Neustart nichts mehr", bool(r3) and not r3.get("ok") and r3.get("left") == 0, str(r3))
finally:
    hub.terminate()
    hub.wait(10)
tb = (D / "hub.log").read_text()
check("kein Traceback im Hub-Log", "Traceback" not in tb, tb[-300:] if "Traceback" in tb else "")
print("T418 OK" if fails == 0 else "T418 ROT (%d)" % fails)
sys.exit(1 if fails else 0)
