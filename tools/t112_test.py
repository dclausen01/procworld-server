#!/usr/bin/env python3
"""T112: Welt-Server portabel. (1) keine fest verdrahteten Pfade/Adressen im Code, (2) .gitignore schuetzt .env und data/,
(3) Start ohne systemd aus fremdem Arbeitsverzeichnis, (4) ein zweiter Server uebernimmt eine Kopie einer Welt (nur save.json, anderer Weltname und anderes Passwort):
Seed, Weltform, Module, naechste uid und Spielzeit sind beim Beitritt identisch. Wegwerf-Daten, eigene Ports. Aufruf: t112_test.py"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from hub_test import C, wait_listening

HERE = Path(__file__).resolve().parent.parent
PORT_A, PORT_B = 18811, 18812
fails = 0
procs = []


def check(name, ok, info=""):
    global fails
    print("CHECK %s %s %s" % (name, "OK  " if ok else "FAIL", info))
    fails += 0 if ok else 1


def cell(kind, x, y, z, rot=0):
    return "%s:%d:%d:%d:%d" % (kind, round(x * 2), round(y * 4), round(z * 2), rot % 2 if kind == "wall" else 0)


def start_hub(port, data, world, pw, cwd):
    env = dict(os.environ, PW_BIND="127.0.0.1", PW_HUB_PORT=str(port), PW_DATA=str(data), **{"WORLD_" + world: pw})
    for k in [k for k in env if k.startswith("WORLD_") and k != "WORLD_" + world]:
        del env[k]
    # direkter Aufruf (ohne systemd) mit absolutem Pfad, aus einem FREMDEN Arbeitsverzeichnis
    p = subprocess.Popen([sys.executable, str(HERE / "hub.py")], env=env, cwd=str(cwd), stderr=open(Path(data) / ("hub%d.log" % port), "a"))
    procs.append(p)
    wait_listening(port)
    return p


def stop(p):
    p.terminate()
    p.wait(timeout=10)


def join(port, world, pw, name, pid, create=None):
    c = C("127.0.0.1", port)
    m = dict(t="join", name=name, welt=world, passwort=pw, pid=pid)
    if create:
        m["create"] = create
    c.send(**m)
    return c, c.of("welcome")


# --- (1) keine fest verdrahteten Pfade / Adressen ---
bad = []
for f in HERE.rglob("*"):
    if not f.is_file() or f.suffix not in (".py", ".sh", ".json") or "data" in f.relative_to(HERE).parts or f.name == "t112_test.py":
        continue
    txt = f.read_text(encoding="utf-8", errors="ignore")
    for pat in ("100.73.221.90", "/root/", "hermes-server"):
        if pat in txt:
            bad.append("%s: %s" % (f.relative_to(HERE), pat))
check("kein fest verdrahteter Pfad/Rechnername/IP in Code, Skripten, JSON (grep 100.73.221.90, /root/, hermes-server)", not bad, str(bad))
units = [f for f in (HERE / "deploy").glob("*.service")]
check("Unit-Vorlagen enthalten nur den Platzhalter @INSTALL_DIR@ (kein /root/)", units and all("@INSTALL_DIR@" in f.read_text() and "/root/" not in f.read_text() for f in units), str([f.name for f in units]))
readme = (HERE / "README.md").read_text().lower() if (HERE / "README.md").is_file() else ""
check("README.md mit Voraussetzungen, Start (mit/ohne systemd), Mitspieler einladen", all(h in readme for h in ("## 1. voraussetzungen", "## 2. start", "## 3. mitspieler einladen", "ohne systemd", "mit systemd")), "")

# --- (2) .gitignore ---
ign = subprocess.run(["git", "check-ignore", ".env", "data/hauptwelt/save.json"], cwd=HERE, capture_output=True, text=True)
check(".gitignore schliesst .env und data/ aus", set(ign.stdout.split()) == {".env", "data/hauptwelt/save.json"}, ign.stdout.replace("\n", " "))

# --- (3)+(4) zweiter Server uebernimmt eine Weltkopie ---
DA = Path(tempfile.mkdtemp())
DB = Path(tempfile.mkdtemp())
CWD = Path(tempfile.mkdtemp())
try:
    ha = start_hub(PORT_A, DA, "altwelt", "alt-pw", CWD)
    check("Hub startet ohne systemd aus fremdem Arbeitsverzeichnis (%s)" % CWD, ha.poll() is None, "")
    a, wa = join(PORT_A, "altwelt", "alt-pw", "Anna", "aaaa1111", create={"seed": 4242, "gen": {"size_m": 1100.0, "resolution": 257, "max_height_m": 110.0, "sea_fraction": 0.4}})
    rid = 0
    placed = []
    for mid, x, y, z, rot, kind in [("floor", 10.0, 0.0, 10.0, 0, "floor"), ("wall", 12.0, 0.25, 10.0, 0, "wall"), ("workbench", 20.0, 0.0, 20.0, 1, "free")]:
        rid += 1
        a.send(t="module", rid=rid, op="place", id=mid, pos=[x, y, z], rot=rot, cell=cell(kind, x, y, z, rot))
        r = a.of("module", rid=rid, timeout=3.0)
        placed.append(r and r.get("ok"))
    check("Ausgangswelt: 3 Module gesetzt", all(placed), str(placed))
    a.close()
    time.sleep(0.5)
    _, w_alt = join(PORT_A, "altwelt", "alt-pw", "Ben", "bbbb2222")
    time.sleep(1.0)
    stop(ha)   # beendet: Stand wird geschrieben
    saved = json.loads((DA / "altwelt" / "save.json").read_text())
    # Kopie: NUR save.json, anderer Weltname, anderes Passwort, anderer Datenordner
    (DB / "neuwelt").mkdir()
    shutil.copy(DA / "altwelt" / "save.json", DB / "neuwelt" / "save.json")
    hb = start_hub(PORT_B, DB, "neuwelt", "neu-pw", CWD)
    _, w_neu = join(PORT_B, "neuwelt", "neu-pw", "Cleo", "cccc3333")
    key = lambda ms: sorted((m["uid"], m["id"], tuple(m["pos"]), m["rot"], m.get("by"), m.get("cell")) for m in ms)
    check("Seed identisch (4242)", w_neu["seed"] == w_alt["seed"] == 4242, "%s / %s" % (w_alt["seed"], w_neu["seed"]))
    check("Weltform identisch", w_neu["gen"] == w_alt["gen"], str(w_neu["gen"]))
    check("Module identisch (3 Stueck: Kennung, Stelle, Drehung, Erbauer, Zelle, uid)", key(w_neu["modules"]) == key(w_alt["modules"]) and len(w_neu["modules"]) == 3, "%d / %d" % (len(w_alt["modules"]), len(w_neu["modules"])))
    check("naechste uid identisch", w_neu["next_uid"] == w_alt["next_uid"], "%s / %s" % (w_alt["next_uid"], w_neu["next_uid"]))
    t_saved = saved["day"] * 24.0 + saved["hour"]
    t_neu = w_neu["time"]["day"] * 24.0 + w_neu["time"]["hour"]
    check("Spielzeit uebernommen (Tag/Stunde aus dem Spielstand; Abweichung in Spielstunden <= 0,05)", abs(t_neu - t_saved) <= 0.05, "Spielstand Tag %d %.4f h, neuer Server Tag %d %.4f h, Abw. %.4f h" % (saved["day"], saved["hour"], w_neu["time"]["day"], w_neu["time"]["hour"], t_neu - t_saved))
    wrong = C("127.0.0.1", PORT_B)
    wrong.send(t="join", name="X", welt="neuwelt", passwort="alt-pw", pid="dddd4444")
    rej = wrong.of("reject", timeout=3.0) or wrong.of("error", timeout=0.5)
    check("das alte Passwort gilt auf dem neuen Server nicht (eigenes Passwort)", rej is not None, str(rej))
    check("Daten blieben ausserhalb des Repos (Repo-Ordner data/ unveraendert)", not any((HERE / "data").glob("neuwelt*")) and not any((HERE / "data").glob("altwelt*")), "")
finally:
    for p in procs:
        if p.poll() is None:
            p.kill()
    for d in (DA, DB, CWD):
        shutil.rmtree(d, ignore_errors=True)
print("T112 OK" if fails == 0 else "T112 ROT (%d)" % fails)
sys.exit(1 if fails else 0)
