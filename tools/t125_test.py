#!/usr/bin/env python3
"""T125: erneutes Anwenden nach einem Konflikt bildet uids ab (alt -> neu) fuer Folgeoperationen. Aufruf: t125_test.py
Der Fremdstand legt ein Gemeinschaftsmodul mit GENAU Annas alter uid auf die Platte - ohne Abbildung wuerde remove/set dieses fremde Modul treffen."""
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from hub_test import C, wait_listening

HERE = Path(__file__).resolve().parent.parent
PORT = 18791
CREATE = {"seed": 7, "gen": {"size_m": 1100.0, "resolution": 257, "max_height_m": 110.0, "sea_fraction": 0.4}}
fails = 0
procs = []


def check(name, ok, info=""):
    global fails
    print("CHECK %s %s %s" % (name, "OK  " if ok else "FAIL", info))
    fails += 0 if ok else 1


def scenario(label, with_remove):
    D = Path(tempfile.mkdtemp())
    SAVE = D / "testwelt" / "save.json"
    env = dict(os.environ, PW_BIND="127.0.0.1", PW_HUB_PORT=str(PORT), PW_DATA=str(D), WORLD_testwelt="test")
    hub = subprocess.Popen([sys.executable, str(HERE / "hub.py")], env=env, stderr=open(D / "hub.log", "a"))
    procs.append(hub)
    wait_listening(PORT)
    try:
        a = C("127.0.0.1", PORT)
        a.send(t="join", name="Anna", welt="testwelt", passwort="test", pid="aaaa1111", create=CREATE)
        a.of("welcome")
        time.sleep(3.0)   # Ausgangsstand auf der Platte
        a.send(t="module", op="place", id="beehive", pos=[30.0, 3.0, 30.0], rot=0, cell="free:60:12:60:0", rid=1)
        pa = a.of("module", rid=1)
        uid_a = pa["piece"]["uid"]
        a.send(t="module", op="set", uid=uid_a, wax=0.5, rid=2)
        sa = a.of("module", rid=2)
        ok_removed = True
        if with_remove:
            a.send(t="module", op="remove", uid=uid_a, rid=3)
            ok_removed = a.of("module", rid=3)["ok"]
        check("[%s] Annas Operationen bestaetigt (A hat uid %d)" % (label, uid_a), pa["ok"] and sa["ok"] and ok_removed, "")
        # fremder Schreiber: Gemeinschaftsmodul (ohne Erbauer) mit GENAU Annas alter uid, vor der 2-s-Verzoegerung
        d = json.loads(SAVE.read_text())
        d["builder"]["pieces"].append({"uid": uid_a, "id": "floor", "pos": [90.0, 3.0, 90.0], "rot": 0, "cell": "floor:180:12:180:0"})
        d["builder"]["next_uid"] = max(d["builder"]["next_uid"], uid_a + 1)
        SAVE.write_bytes(json.dumps(d).encode())
        rs = a.of("resync", timeout=8.0)
        time.sleep(0.5)
        pieces = json.loads(SAVE.read_text())["builder"]["pieces"]
        summary = [(p["uid"], p["id"], p.get("by", ""), p.get("wax")) for p in pieces]
        print("INFO [%s] Platte nach dem Replay (uid, id, by, wax): %s" % (label, summary))
        foreign = [p for p in pieces if p["id"] == "floor"]
        bees = [p for p in pieces if p["id"] == "beehive"]
        check("[%s] fremdes Modul (uid %d) unveraendert da" % (label, uid_a), len(foreign) == 1 and foreign[0]["uid"] == uid_a and "wax" not in foreign[0], str(foreign))
        if with_remove:
            check("[%s] von A ist nichts mehr da (place+set+remove)" % label, len(bees) == 0, str(bees))
        else:
            new_uid = bees[0]["uid"] if bees else None
            check("[%s] set landet auf dem NEUEN A (neue uid %s, wax 0.5)" % (label, new_uid), len(bees) == 1 and new_uid != uid_a and bees[0].get("wax") == 0.5, str(bees))
        check("[%s] resync verschickt, Konflikt gemeldet" % label, rs is not None and "wende" in (D / "hub.log").read_text(), "")
        a.close()
    finally:
        hub.terminate()
        hub.wait(10)


try:
    scenario("place,set,remove", True)
    scenario("place,set", False)
finally:
    for p in procs:
        if p.poll() is None:
            p.terminate()
print("T125 OK" if fails == 0 else "T125 ROT (%d)" % fails)
sys.exit(1 if fails else 0)
