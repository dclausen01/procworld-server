#!/usr/bin/env python3
"""T353: Lagerfeuer und Topf am Hub (hub-autoritativ wie Module). Zwei Bot-Clients (Anna, Ben) im selben Segment.
  - Topf (Modul pot) und Lagerfeuer (Modul campfire) werden gesetzt, Ben bekommt beide mit Erbauer.
  - Das Lagerfeuer traegt burn_end (Unix-Zeit) = jetzt + Brennzeit aus modules.json ("burns").
  - Nach der Brennzeit loescht der Hub es selbst: Abriss an BEIDE mit burnt=True und by_id -1 (keiner bekommt Material zurueck), der Topf bleibt.
  - Nach dem Erloeschen steht es auch im gespeicherten Stand nicht mehr (Hub neu gestartet: Lagerfeuer weg, Topf da).
Die Brennzeit wird fuer die Pruefung ueber PW_MODULES auf BURN_S Sekunden verkuerzt (Kopie von modules.json, nur "burns" geaendert).
Gegenprobe (alter Hub ohne T353): kein burn_end, kein Abriss -> rot. Aufruf: t353_test.py"""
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
PORT = 18857
BURN_S = 3.0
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
    w = c.of("welcome", timeout=10.0)
    c.send(t="pos", x=10.0, y=5.0, z=10.0, yaw=0.0, pitch=0.0, st="walk", lr=0.0, sh=False, dw=False)
    return c, w


D = Path(tempfile.mkdtemp())
mods = json.loads((HERE / "modules.json").read_text(encoding="utf-8"))
check("modules.json kennt campfire (burns) und pot", "campfire" in mods["modules"] and "pot" in mods["modules"] and float(mods["modules"].get("campfire", {}).get("burns", 0)) > 0,
      str(mods["modules"].get("campfire", {}).get("burns", "-")))
if "campfire" in mods["modules"]:
    mods["modules"]["campfire"]["burns"] = BURN_S
(D / "modules.json").write_text(json.dumps(mods), encoding="utf-8")
env = dict(os.environ, PW_BIND="127.0.0.1", PW_HUB_PORT=str(PORT), PW_DATA=str(D), WORLD_testwelt="test", PW_DODGE="0", PW_MODULES=str(D / "modules.json"))


def start():
    h = subprocess.Popen([sys.executable, str(HERE / "hub.py")], env=env, stderr=open(D / "hub.log", "a"))
    wait_listening(PORT)
    return h


hub = start()
try:
    a, wa = join("Anna", "aaaa3531", create=True)
    b, wb = join("Ben", "bbbb3532")
    time.sleep(0.5)
    a.send(t="module", op="place", id="pot", pos=[12.0, 3.0, 13.2], rot=0, cell="free:24:12:26:0", rid=1)
    pa = a.of("module", op="place")
    pb = b.of("module", op="place")
    check("Topf gesetzt, Ben bekommt ihn mit Erbauer", pa is not None and pb is not None and pb["piece"]["id"] == "pot" and pb["piece"]["by"].startswith("Anna#"), str(pb or pa))
    pot_uid = pb["piece"]["uid"] if pb else -1
    t0 = time.time()
    a.send(t="module", op="place", id="campfire", pos=[12.0, 3.0, 12.0], rot=0, cell="free:24:12:24:0", rid=2)
    fa = a.of("module", op="place")
    fb = b.of("module", op="place")
    piece = (fb or fa or {}).get("piece", {})
    be = piece.get("burn_end")
    print("METRIC lagerfeuer: %s" % piece)
    check("Lagerfeuer gesetzt, Ben bekommt es", fa is not None and fb is not None and piece.get("id") == "campfire", str(fb or fa))
    check("Lagerfeuer traegt burn_end = jetzt + Brennzeit (+-1 s)", be is not None and abs(float(be) - (t0 + BURN_S)) <= 1.0, "burn_end - jetzt %s" % (None if be is None else round(float(be) - t0, 2)))
    fire_uid = piece.get("uid", -1)
    ra = a.of("module", timeout=BURN_S + 5.0, op="remove", uid=fire_uid)
    rb = b.of("module", timeout=2.0, op="remove", uid=fire_uid)
    dt = time.time() - t0
    print("METRIC erloschen nach %.2f s (Soll %.1f): an Anna %s, an Ben %s" % (dt, BURN_S, ra, rb))
    check("Hub loescht das Lagerfeuer nach der Brennzeit, Abriss an beide", ra is not None and rb is not None, "%.2f s" % dt)
    check("Abriss mit burnt=True und by_id -1 (keine Erstattung)", bool(ra and ra.get("burnt") is True and ra.get("by_id") == -1 and rb and rb.get("burnt") is True), str(ra))
    check("nicht vor der Zeit (>= Brennzeit - 0,3 s)", ra is not None and dt >= BURN_S - 0.3, "%.2f s" % dt)
    check("Topf bleibt stehen (kein Abriss)", a.of("module", timeout=0.5, op="remove", uid=pot_uid) is None)
    for c in (a, b):
        c.close()
    time.sleep(1.5)
finally:
    hub.terminate()
    hub.wait(timeout=10)
hub = start()
try:
    c, w = join("Anna", "aaaa3531")
    ids = [p["id"] for p in (w or {}).get("modules", [])]
    print("METRIC nach Neustart: Module %s" % ids)
    check("nach Hub-Neustart: Lagerfeuer weg, Topf da", "campfire" not in ids and "pot" in ids, str(ids))
finally:
    hub.terminate()
    hub.wait(timeout=10)
print("RESULT fails=%d" % fails)
sys.exit(1 if fails else 0)
