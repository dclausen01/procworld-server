#!/usr/bin/env python3
"""T114: Hub und HTTP-Dienst schreiben nie ueber Kreuz. Startet beide auf Wegwerf-Daten (Welt testwelt, Passwort test) und prueft:
 1. Hub laeuft -> Stufe-1-Sperre gehoert dem Hub: POST /lease -> 409 mit Hub-Meldung; GET /save bleibt erlaubt.
 2. Hub gestoppt, externer Stufe-1-Upload (Modul von 'Extern'), Hub-Neustart -> welcome enthaelt dieses Modul.
 3. Hub mit 0 Spielern, save.json wird extern geaendert, Client verbindet -> Modul ist da (Hash-Vergleich beim Uebergang 0 -> 1).
 4. Hub mit 1 Spieler, save.json extern geaendert, dann schreibt der Hub: NICHT ueberschrieben, laut im Log, Stand neu geladen (resync).
Aufruf: cross_write_test.py   (ohne Argumente)"""
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from hub_test import C, wait_listening   # Testclient

HERE = Path(__file__).resolve().parent.parent
D = Path(tempfile.mkdtemp())
HTTP_PORT, HUB_PORT = 18775, 18776
ENV = dict(os.environ, PW_BIND="127.0.0.1", PW_DATA=str(D), WORLD_testwelt="test", PW_PORT=str(HTTP_PORT), PW_HUB_PORT=str(HUB_PORT))
fails = 0
procs = {}
CREATE = {"seed": 7, "gen": {"size_m": 1100.0, "resolution": 257, "max_height_m": 110.0, "sea_fraction": 0.4}}
SAVE = D / "testwelt" / "save.json"


def check(name, ok, info=""):
    global fails
    print("CHECK %s %s %s" % (name, "OK  " if ok else "FAIL", info))
    fails += 0 if ok else 1


def start(which):
    log = open(D / (which + ".log"), "a")
    procs[which] = subprocess.Popen([sys.executable, str(HERE / (which + ".py"))], env=ENV, stderr=log, stdout=log)
    wait_listening(HTTP_PORT if which == "server" else HUB_PORT)
    time.sleep(0.3)


def stop(which):
    procs[which].terminate()
    procs[which].wait(10)


def http(method, path, body=None, token=None, extra=None):
    req = urllib.request.Request("http://127.0.0.1:%d%s?welt=testwelt" % (HTTP_PORT, path), data=body, method=method,
                                 headers={"Authorization": "Bearer test", **({"X-Lease-Token": token} if token else {}), **(extra or {})})
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def join(name, create=True):
    c = C("127.0.0.1", HUB_PORT)
    c.send(t="join", name=name, welt="testwelt", passwort="test", **({"create": CREATE} if create else {}))
    return c, c.of("welcome")


def names(mods):
    return sorted(m.get("by", "").split("#")[0] for m in mods)


def edit_save(by, uid, x):
    """Aendert save.json von aussen: haengt ein Modul an (wie ein Stufe-1-Upload oder ein Eingriff von Hand)."""
    d = json.loads(SAVE.read_text())
    d["builder"]["pieces"].append({"uid": uid, "id": "floor", "pos": [x, 3.0, 3.0], "rot": 0, "by": by})
    d["builder"]["next_uid"] = max(d["builder"]["next_uid"], uid + 1)
    return json.dumps(d).encode()


try:
    start("server")
    start("hub")
    # --- 1. Hub haelt die Sperre ---
    c, w = join("Anna")
    c.send(t="module", op="place", id="floor", pos=[1.0, 3.0, 1.0], rot=0, cell="floor:2:12:2:0", rid=1)
    c.of("module", op="place")
    time.sleep(2.6)   # Speichern (2 s Verzoegerung)
    code, body = http("POST", "/lease", json.dumps({"name": "Stufe1-Spieler", "minuten": 5}).encode())
    msg = json.loads(body).get("error", "")
    check("Stufe-1-Sperre bei laufendem Hub -> 409 mit Hub-Hinweis", code == 409 and "im Hub" in msg and "Mitspielen" in msg, "%d %s" % (code, msg))
    code, body = http("GET", "/meta")
    check("meta zeigt: gesperrt von Hub", json.loads(body).get("gesperrt_von") == "Hub", body.decode()[:120])
    code, body = http("GET", "/save")
    check("GET /save bleibt erlaubt (Backup)", code == 200 and json.loads(body)["builder"]["pieces"], "%d, %d Module" % (code, len(json.loads(body)["builder"]["pieces"])))
    code, _ = http("PUT", "/save", body, token="gefaelscht")
    check("PUT /save ohne Hub-Sperre -> 403", code == 403, str(code))
    c.close()
    time.sleep(0.8)

    # --- 2. Hub gestoppt -> externer Stufe-1-Upload -> Neustart ---
    stop("hub")
    code, body = http("POST", "/lease", json.dumps({"name": "Stufe1-Spieler", "minuten": 5}).encode())
    token = json.loads(body).get("token")
    check("Hub gestoppt: Sperre wieder frei, Stufe 1 bekommt sie", code == 200 and token, str(code))
    rev = json.loads(http("GET", "/meta")[1])["rev"]
    code, _ = http("PUT", "/save", edit_save("Extern", 50, 20.0), token=token, extra={"If-Match": str(rev)})
    http("DELETE", "/lease", token=token)
    check("externer Stufe-1-Upload ok", code == 200, str(code))
    start("hub")
    c, w = join("Anna", create=False)
    by = names(w["modules"])
    check("nach Hub-Neustart enthaelt welcome die Module des Uploads", "Extern" in by and "Anna" in by, "Module von %s" % by)
    c.close()
    time.sleep(0.8)

    # --- 3. Hub mit 0 Spielern, Datei extern geaendert, Client verbindet ---
    SAVE.write_bytes(edit_save("Von-Hand", 60, 30.0))
    c, w = join("Anna", create=False)
    by = names(w["modules"])
    check("0 Spieler, externe Aenderung, dann Beitritt: Modul ist da", "Von-Hand" in by, "Module von %s" % by)
    log = (D / "hub.log").read_text()
    check("Hub meldet das Neulesen im Log", "extern veraendert - neu gelesen" in log, "")

    # --- 4. Hub mit 1 Spieler, Datei extern geaendert, Hub schreibt ---
    ext = edit_save("Fremd", 70, 40.0)
    SAVE.write_bytes(ext)
    c.send(t="module", op="place", id="floor", pos=[9.0, 3.0, 9.0], rot=0, cell="floor:18:12:18:0", rid=9)
    c.of("module", op="place")
    rs = c.of("resync", timeout=6.0)
    time.sleep(0.5)
    merged = json.loads(SAVE.read_text())["builder"]["pieces"]
    check("fremde Aenderung bleibt UND Annas Modul ist enthalten (T118: Operationen erneut angewandt)", any(m.get("by") == "Fremd" for m in merged) and any(m["pos"] == [9.0, 3.0, 9.0] for m in merged), "%d Module, von %s" % (len(merged), names(merged)))
    check("laut im Log: FREMDER SCHREIBZUGRIFF", "FREMDER SCHREIBZUGRIFF" in (D / "hub.log").read_text(), "")
    check("Stand neu geladen und an Clients geschickt (resync mit fremdem Modul und Annas Modul)", rs is not None and "Fremd" in names(rs["modules"]) and any(m["pos"] == [9.0, 3.0, 9.0] for m in rs["modules"]), str(names(rs["modules"])) if rs else "kein resync")
    c.close()
    time.sleep(1.0)
    stop("hub")
    check("Hub gibt seine Sperre beim Beenden frei", not (D / "testwelt" / "lease.json").exists(), "")
finally:
    for p in procs.values():
        if p.poll() is None:
            p.terminate()
print("ALLES OK" if not fails else "FEHLER: %d  (Logs in %s)" % (fails, D))
sys.exit(1 if fails else 0)
