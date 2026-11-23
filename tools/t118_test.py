#!/usr/bin/env python3
"""T118: bestaetigte Module ueberleben einen Konflikt (pending_ops), der Ticker stirbt nicht.
Startet eigene Hubs auf Wegwerf-Daten (Welt testwelt, Passwort test). Aufruf: t118_test.py"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from hub_test import C, wait_listening

HERE = Path(__file__).resolve().parent.parent
PORT = 18787
fails = 0
CREATE = {"seed": 7, "gen": {"size_m": 1100.0, "resolution": 257, "max_height_m": 110.0, "sea_fraction": 0.4}}
procs = []


def check(name, ok, info=""):
    global fails
    print("CHECK %s %s %s" % (name, "OK  " if ok else "FAIL", info))
    fails += 0 if ok else 1


def start_hub(data, **env):
    e = dict(os.environ, PW_BIND="127.0.0.1", PW_HUB_PORT=str(PORT), PW_DATA=str(data), WORLD_testwelt="test", **env)
    p = subprocess.Popen([sys.executable, str(HERE / "hub.py")], env=e, stderr=open(Path(data) / "hub.log", "a"))
    procs.append(p)
    wait_listening(PORT)
    return p


def join(name, pid, create=True):
    c = C("127.0.0.1", PORT)
    m = dict(t="join", name=name, welt="testwelt", passwort="test", pid=pid)
    if create:
        m["create"] = CREATE
    c.send(**m)
    return c, c.of("welcome")


def place(c, mid, pos, cell, rid, rot=0):
    c.send(t="module", op="place", id=mid, pos=list(pos), rot=rot, cell=cell, rid=rid)


def with_module(save, by, uid, pos, cell):
    d = json.loads(save.read_text())
    d["builder"]["pieces"].append({"uid": uid, "id": "floor", "pos": list(pos), "rot": 0, "cell": cell, "by": by})
    d["builder"]["next_uid"] = max(d["builder"]["next_uid"], uid + 1)
    return json.dumps(d).encode()


def pending_ops():
    D = Path(tempfile.mkdtemp())
    SAVE = D / "testwelt" / "save.json"
    hub = start_hub(D)
    a, wa = join("Anna", "aaaa1111")
    time.sleep(3.0)   # Ausgangsstand ist geschrieben
    check("Ausgangsstand auf der Platte", SAVE.is_file(), "")
    # --- Anna setzt [9,3,9]; INNERHALB der 2-s-Verzoegerung aendert jemand save.json von aussen ---
    place(a, "floor", (9.0, 3.0, 9.0), "floor:18:12:18:0", 1)
    pa = a.of("module", rid=1)
    SAVE.write_bytes(with_module(SAVE, "Fremd#ffff0000", 70, (40.0, 3.0, 40.0), "floor:80:12:80:0"))
    rs = a.of("resync", timeout=6.0)
    time.sleep(0.5)
    pieces = json.loads(SAVE.read_text())["builder"]["pieces"]
    cells = sorted(p["cell"] for p in pieces)
    check("nach dem Schreiben: Annas Modul ist enthalten (Zelle %s)" % "floor:18:12:18:0", pa["ok"] and "floor:18:12:18:0" in cells, str(cells))
    check("... und der fremde Stand ebenso", "floor:80:12:80:0" in cells, str(cells))
    check("resync enthaelt beide", rs is not None and sorted(p["cell"] for p in rs["modules"]) == cells, str(len(rs["modules"])) if rs else "kein resync")
    hist = [f.read_text() for f in (D / "testwelt" / "history").glob("save-*.json")]
    check("History hat die fremde Fassung (ohne Annas Modul) gesichert", any("floor:80:12:80:0" in h and "floor:18:12:18:0" not in h for h in hist), "%d Staende" % len(hist))
    check("Log: erneut angewandt", "wende 1 Operation(en) erneut an" in (D / "hub.log").read_text(), "")
    # --- Kollision: fremde Aenderung belegt dieselbe Zelle wie Annas bestaetigtes Modul ---
    place(a, "floor", (20.0, 3.0, 20.0), "floor:40:12:40:0", 2)
    pb = a.of("module", rid=2)
    SAVE.write_bytes(with_module(SAVE, "Fremd#ffff0000", 71, (20.0, 3.0, 20.0), "floor:40:12:40:0"))
    ret = a.of("module", ok=False, timeout=6.0)
    rs = a.of("resync", timeout=6.0)
    time.sleep(0.5)
    pieces = json.loads(SAVE.read_text())["builder"]["pieces"]
    at_cell = [p for p in pieces if p["cell"] == "floor:40:12:40:0"]
    check("Kollision: Anna bekommt ok:false mit Grund, retracted, ihre uid", ret is not None and ret.get("retracted") is True and ret["uid"] == pb["piece"]["uid"] and "Konflikt" in ret["reason"], str(ret))
    check("Kollision: in der Zelle steht nur der fremde Stand", len(at_cell) == 1 and at_cell[0]["by"].startswith("Fremd"), str(at_cell))
    check("Kollision: resync ohne Annas verlorenes Modul", rs is not None and sum(1 for p in rs["modules"] if p["cell"] == "floor:40:12:40:0") == 1, "")
    a.close()
    hub.terminate(); hub.wait(10)


def ticker():
    D = Path(tempfile.mkdtemp())
    hub = start_hub(D, PW_LEASE_REFRESH="1")
    a, wa = join("Anna", "aaaa1111")
    b, wb = join("Ben", "bbbb2222", create=False)
    time.sleep(1.5)
    lease = D / "testwelt" / "lease.json"
    check("Hub haelt die Sperre (lease.json)", lease.is_file(), "")
    # atomic_write zum Scheitern bringen: lease.json wird zu einem (nicht leeren) Verzeichnis -> os.replace schlaegt fehl
    lease.unlink()
    lease.mkdir()
    (lease / "x").write_text("x")
    time.sleep(4.5)
    log = (D / "hub.log").read_text()
    check("Log: Fehler bei ensure_lease gezaehlt", log.count("ensure_lease fehlgeschlagen") >= 3, "%d Eintraege" % log.count("ensure_lease fehlgeschlagen"))
    check("Log: laute Warnung nach 3 Fehlschlaegen", "WARNUNG testwelt" in log and "KEINE neuen Joins" in log, "")
    c, wc = join("Cleo", "cccc3333", create=False)
    rj = c.of("reject", timeout=2.0)
    check("keine neuen Joins mehr", wc is None and rj is not None and "gestoert" in rj["reason"], str(rj))
    # Positionen werden weiter verteilt (Ticker lebt)
    b.of("pos", timeout=0.01)
    a.send(t="pos", x=1.0, y=2.0, z=3.0, yaw=0.0, pitch=0.0, st="walk")
    p = b.of("pos", timeout=2.0)
    check("Positionen werden weiter verteilt", p is not None and p["players"][0]["x"] == 1.0, str(p))
    t1 = b.of("time", timeout=2.5)
    check("Spielzeit wird weiter verteilt", t1 is not None, "")
    # Reparatur: danach wieder Sperre und Joins
    shutil.rmtree(lease)
    time.sleep(2.5)
    log = (D / "hub.log").read_text()
    c2, wc2 = join("Cleo", "cccc3333", create=False)
    check("nach der Reparatur: Sperre wieder da, Joins wieder frei", lease.is_file() and wc2 is not None and "Joins wieder freigegeben" in log, "")
    for x in (a, b, c2):
        x.close()
    hub.terminate(); hub.wait(10)


try:
    pending_ops()
    ticker()
finally:
    for p in procs:
        if p.poll() is None:
            p.terminate()
print("ALLES OK" if not fails else "FEHLER: %d" % fails)
sys.exit(1 if fails else 0)
