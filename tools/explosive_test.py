#!/usr/bin/env python3
"""T241: Explosivpfeil im Hub (creature_sim direkt und ein echter Hub mit zwei Bots).
 1 Drei Woelfe 1,5 / 2,8 / 5,0 m vom Einschlag: 4 / 4 / 0 Schaden (5,0 m wird abgelehnt), die Getroffenen suchen an der Einschlagstelle.
 2 Echter Hub: chit fuer beide, blast nur an den anderen, kein cdamage; Ziele ausser der Liste (hinter einer Wand) bleiben unberuehrt.
 3 Unsinn (NaN, fremde Typen, zu weit weg) laesst den Hub laufen und schadet nicht.
Gegenprobe: am Stand ohne T241 rot.
Aufruf: explosive_test.py [--hub PFAD/hub.py]"""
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

PORT = 18865
fails = 0


def check(name, ok, info=""):
    global fails
    print("CHECK %s %s %s" % (name, "OK  " if ok else "FAIL", info))
    fails += 0 if ok else 1


def giant(x, z):
    return {"kind": "giant", "hx": x, "hz": z, "x": x, "z": z, "yaw": 0.0, "var": 1}


if hasattr(cs.CreatureSim, "blast_hit"):
    lost, prov = [], []
    for d in (1.5, 2.8, 5.0):
        s = cs.CreatureSim([{"kind": "wolf", "hx": d, "hz": 0.0, "x": d, "z": 0.0, "yaw": 0.0, "var": 1}], seed=3, isle="heimat")
        c = s.list[0]
        hp = c.hp
        s.blast_hit(0, 0.0, 0.0, pid=1)
        lost.append(round(hp - c.hp, 1))
        prov.append(getattr(c, "prov", None))
    check("1 Woelfe 1,5/2,8/5,0 m: Schaden 4/4/0", lost == [4.0, 4.0, 0.0], str(lost))
    check("1 die Getroffenen suchen an der Einschlagstelle, der dritte nicht", prov[0] == (0.0, 0.0) and prov[1] == (0.0, 0.0) and prov[2] is None, str(prov))
else:
    check("1 Explosion im Hub vorhanden", False, "kein blast_hit")

D = Path(tempfile.mkdtemp())
env = dict(os.environ, PW_BIND="127.0.0.1", PW_HUB_PORT=str(PORT), PW_DATA=str(D), WORLD_testwelt="test", PW_DODGE="1")
hub = subprocess.Popen([sys.executable, str(HUB)], env=env, stderr=open(D / "hub.log", "a"))
run = [True]


def joined(name, pid, x, create=None):
    c = C("127.0.0.1", PORT)
    m = dict(t="join", name=name, welt="testwelt", passwort="test", pid=pid, seg=[0, 0])
    if create:
        m["create"] = create
    c.send(**m)
    c.of("welcome")

    def pos():
        while run[0]:
            try:
                c.send(t="pos", x=x, y=5.0, z=500.0, yaw=0.0, pitch=0.0, st="walk", lr=0.0, sh=False, seg=[0, 0])
            except OSError:
                return
            time.sleep(0.1)

    threading.Thread(target=pos, daemon=True).start()
    return c


def msgs(c, n, kind):
    with c.cv:
        return [m for _, m in c.msgs[n:] if m.get("t") == kind]


try:
    wait_listening(PORT)
    a = joined("Anna", "aaaa1111", 520.0, create={"seed": 1, "gen": {"size_m": 1100.0, "resolution": 257, "max_height_m": 110.0, "sea_fraction": 0.4}})
    b = joined("Ben", "bbbb2222", 502.0)   # Mitspieler 2 m neben dem Einschlag
    # Riesen (viel Leben, weichen nicht an Waenden): 1,5 m, 2,8 m, und einer in 2,0 m, den der Schuetze als gedeckt NICHT nennt
    a.send(t="creature_init", seg=[0, 0], list=[giant(501.5, 500.0), giant(497.2, 500.0), giant(500.0, 502.0), giant(500.0, 508.0)])
    time.sleep(0.8)
    na, nb = len(a.msgs), len(b.msgs)
    a.send(t="blast", x=500.0, y=5.0, z=500.0, ids=[0, 1, 3])
    time.sleep(1.0)
    hits = {m["i"]: float(m["hp"]) for m in msgs(a, na, "chit") if m.get("ok")}   # T314: zu zweit hat der Riese 60 Leben
    check("2 genannte Ziele im Radius je 4 (60 -> 56), gedeckt (nicht genannt) und 8 m entfernt 0", hits == {0: 56.0, 1: 56.0}, str(hits))
    check("2 der Mitspieler sieht Explosion und Treffer, der Schuetze bekommt kein Echo", len(msgs(b, nb, "blast")) == 1 and len(msgs(a, na, "blast")) == 0 and len(msgs(b, nb, "chit")) == 2, "%d %d %d" % (len(msgs(b, nb, "blast")), len(msgs(a, na, "blast")), len(msgs(b, nb, "chit"))))
    time.sleep(0.6)
    na = len(a.msgs)
    for bad in (dict(x=float("nan"), y=0.0, z=0.0, ids=[0]), dict(x="a", y=0, z=0, ids=[0]), dict(x=500.0, y=5.0, z=500.0, ids="alle"), dict(x=900.0, y=5.0, z=500.0, ids=[0])):
        a.send(t="blast", **bad)
    time.sleep(0.8)
    check("3 Unsinn schadet nicht und laesst den Hub laufen", not msgs(a, na, "chit") and hub.poll() is None and "Traceback" not in (D / "hub.log").read_text(), str(msgs(a, na, "chit"))[:100])
finally:
    run[0] = False
    hub.terminate()
    hub.wait()
print("ZUSAMMENFASSUNG", fails, "Fehler")
print("T241 " + ("OK" if fails == 0 else "ROT"))
sys.exit(1 if fails else 0)
