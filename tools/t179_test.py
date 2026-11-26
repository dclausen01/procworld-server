#!/usr/bin/env python3
"""T179: Tuer-Rahmen in der Art seiner Wand - der Hub setzt beim Ersetzen das Feld "frame" (stonewall, timberwall; Holzwand: keins), das Tuerblatt erbt
es vom Rahmen; die Fachwerkwand ist ersetzbar (modules.json aus den Rezepten). Echter Hub auf 127.0.0.1, Wegwerf-Daten."""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from hub_test import C, wait_listening

HERE = Path(__file__).resolve().parent.parent
PORT = 18791
CREATE = {"seed": 7, "gen": {"size_m": 1100.0, "resolution": 257, "max_height_m": 110.0, "sea_fraction": 0.4}}
fails = 0


def check(name, ok, info=""):
    global fails
    print("CHECK %s %s %s" % (name, "OK  " if ok else "FAIL", info))
    fails += 0 if ok else 1


def run():
    D = Path(tempfile.mkdtemp())
    env = dict(os.environ, PW_BIND="127.0.0.1", PW_HUB_PORT=str(PORT), PW_DATA=str(D), WORLD_testwelt="test")
    hub = subprocess.Popen([sys.executable, str(HERE / "hub.py")], env=env, stderr=open(D / "hub.log", "a"))
    try:
        wait_listening(PORT)
        a = C("127.0.0.1", PORT)
        a.send(t="join", name="Anna", welt="testwelt", passwort="test", pid="aaaa1111", create=CREATE)
        a.of("welcome")
        rows = []
        for k, (wall, want) in enumerate([("wall", ""), ("stonewall", "stonewall"), ("timberwall", "timberwall")]):
            pos = [100.0 + k * 12.0, 0.0, 100.0]
            cell = "wall:%d:0:200:0" % (200 + k * 24)
            a.send(t="module", op="place", id=wall, pos=pos, rot=0, cell=cell, rid=10 + k)
            r = a.of("module", rid=10 + k)
            if not r["ok"]:
                check("Wand %s gesetzt" % wall, False, r.get("reason", ""))
                continue
            a.send(t="module", op="replace", uid=r["piece"]["uid"], id="door", cell=cell, rid=20 + k)
            rd = a.of("module", rid=20 + k)
            rl = {"ok": False}
            if rd["ok"]:
                a.send(t="module", op="replace", uid=rd["piece"]["uid"], id="doorleaf", cell=cell, rid=30 + k)
                rl = a.of("module", rid=30 + k)
            fd = rd.get("piece", {}).get("frame", "") if rd["ok"] else "-(%s)" % rd.get("reason", "")
            fl = rl.get("piece", {}).get("frame", "") if rl["ok"] else "-(%s)" % rl.get("reason", "")
            rows.append("%s: Rahmen '%s', Tuerblatt '%s'" % (wall, fd, fl))
            check("%s -> Tuer-Rahmen und Tuerblatt mit Wandart '%s'" % (wall, want), rd["ok"] and rl["ok"] and fd == want and fl == want, rows[-1])
        print("INFO " + "; ".join(rows))
    finally:
        hub.terminate()
        hub.wait(10)
    print("ALLES OK" if fails == 0 else "%d FEHLER" % fails)
    return fails


if __name__ == "__main__":
    sys.exit(1 if run() else 0)
