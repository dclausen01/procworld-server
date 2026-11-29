#!/usr/bin/env python3
"""T209: seg_modules.py --heal auf einem verschmutzten Hub-Spielstand: Heimat mit eigenem Haus, einem Modul mit unbekannter id und einer doppelten uid,
(1,0) mit einer doppelten uid. Probelauf schreibt nichts; --write entfernt genau diese drei (mit Sicherung); zweiter Lauf findet nichts (idempotent);
sauberer Stand: 0 Module, nichts geschrieben."""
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
home = [{"uid": i, "id": "stonewall", "pos": [10.0 + i * 4, 5.0, 3.0], "rot": 0, "by": "Dennis"} for i in range(3)]
dirty_home = home + [{"uid": 7, "id": "altes_teil", "pos": [1.0, 2.0, 3.0], "rot": 0}, dict(home[1])]
seg = [{"uid": 0, "id": "floor", "pos": [1.0, 2.0, 3.0], "rot": 0}, {"uid": 0, "id": "floor", "pos": [1.0, 2.0, 3.0], "rot": 0}]
state = {"version": 3, "builder": {"pieces": dirty_home, "next_uid": 8}, "inventory": {"stone": 5},
         "hub_segments": {"1_0": {"builder": {"pieces": seg, "next_uid": 1}, "discovered": ["x"]}}}
save.write_text(json.dumps(state))
before = save.read_text()
rc, out = run(str(save), "--heal")
check("Probelauf zeigt 3 Module und schreibt nichts", rc == 0 and "3 Module zu entfernen" in out and save.read_text() == before and "Probelauf" in out, out.splitlines()[-2:] if out else "")
rc, out = run(str(save), "--heal", "--write")
st = json.loads(save.read_text())
hp = st["builder"]["pieces"]
sp = st["hub_segments"]["1_0"]["builder"]["pieces"]
backups = list(D.glob("save.json.vor-seg_modules-*"))
check("--write: Heimat genau das Haus (uids 0-2, Reihenfolge), (1,0) einmal uid 0, Sicherung da",
      rc == 0 and hp == home and sp == seg[:1] and len(backups) == 1 and json.loads(backups[0].read_text()) == state, str([p["uid"] for p in hp]))
check("Nichts anderes angefasst (Gepaeck, Aufdeckung, next_uid)",
      st["inventory"] == {"stone": 5} and st["hub_segments"]["1_0"]["discovered"] == ["x"] and st["builder"]["next_uid"] == 8, "")
after = save.read_text()
rc, out = run(str(save), "--heal", "--write")
check("Zweiter Lauf: 0 Module, nichts geschrieben (idempotent)", rc == 0 and "0 Module zu entfernen" in out and save.read_text() == after and len(list(D.glob("save.json.vor-seg_modules-*"))) == 1, out.strip().splitlines()[-1])
print("ZUSAMMENFASSUNG %d Fehler" % fails)
sys.exit(1 if fails else 0)
