#!/usr/bin/env python3
"""T206: seg_modules.py auf einem nachgebauten verunreinigten Spielstand: Heimat mit eigenem Haus (uids 0-2) und drei Modulen aus (1,0) (uids 3-5),
(1,0) mit eigenen Modulen. Probelauf schreibt nichts; --write verschiebt mit Sicherung, neue uids im Ziel, Heimat behaelt genau ihr Haus."""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
fails = 0


def check(name, ok, info=""):
    global fails
    print("CHECK %s %s %s" % (name, "OK  " if ok else "FAIL", info))
    fails += 0 if ok else 1


def run(*args):
    r = subprocess.run([sys.executable, str(HERE / "seg_modules.py"), *args], capture_output=True, text=True)
    return r.returncode, r.stdout


D = Path(tempfile.mkdtemp())
save = D / "save.json"
home = [{"uid": i, "id": "stonewall", "pos": [10.0 + i, 5.0, 3.0], "rot": i % 2, "cell": "c%d" % i, "by": "Dennis"} for i in range(3)]
stray = [{"uid": 3 + i, "id": "stonefloor", "pos": [-32.0 - i, 34.7, 210.0], "rot": 1, "cell": "s%d" % i, "by": "Dennis"} for i in range(3)]
state = {"version": 3, "builder": {"pieces": home + stray, "next_uid": 6},
         "hub_segments": {"1_0": {"builder": {"pieces": [{"uid": 0, "id": "floor", "pos": [1.0, 2.0, 3.0], "rot": 0}], "next_uid": 1}}}}
save.write_text(json.dumps(state))
rc, out = run(str(save), "--list", "--near=-33,210,5")
check("Liste mit --near zeigt genau die drei fremden Module", rc == 0 and out.count("stonefloor") == 3 and "stonewall" not in out, out.splitlines()[-1] if out else "")
before = save.read_text()
rc, out = run(str(save), "--move", "3,4,5", "--to", "1_0")
check("Probelauf schreibt nichts", rc == 0 and save.read_text() == before and "Probelauf" in out, "")
rc, out = run(str(save), "--move", "3,4,5", "--to", "1_0", "--write")
st = json.loads(save.read_text())
hp = st["builder"]["pieces"]
tp = st["hub_segments"]["1_0"]["builder"]["pieces"]
backups = list(D.glob("save.json.vor-seg_modules-*"))
check("Heimat behaelt genau ihr Haus (uids 0-2, unveraendert)", [p["uid"] for p in hp] == [0, 1, 2] and hp == home, str([p["uid"] for p in hp]))
check("(1,0) bekommt die drei Module mit neuen uids 1-3, Position/Drehung/Wandart unveraendert", [p["uid"] for p in tp] == [0, 1, 2, 3] and st["hub_segments"]["1_0"]["builder"]["next_uid"] == 4 and all(p["pos"][2] == 210.0 and p["rot"] == 1 for p in tp[1:]), str([p["uid"] for p in tp]))
check("Sicherung angelegt und gleich dem alten Stand", len(backups) == 1 and backups[0].read_text() == before, str(backups))
rc, out = run(str(save), "--move", "99", "--to", "1_0")
check("Unbekannte uid: Fehler, nichts geschrieben", rc == 2 and "FEHLER" in out, out.strip())
print("ZUSAMMENFASSUNG %d Fehler" % fails)
sys.exit(1 if fails else 0)
