#!/usr/bin/env python3
"""T116: Revision (If-Match), Verlaengern != Holen (410), zeitbasiertes Ausduennen von history/. Startet einen eigenen Server (Wegwerf-Daten, testwelt/test).
Aufruf: rev_test.py"""
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
D = Path(tempfile.mkdtemp())
PORT = 18795
fails = 0


def check(name, ok, info=""):
    global fails
    print("CHECK %s %s %s" % (name, "OK  " if ok else "FAIL", info))
    fails += 0 if ok else 1


def call(method, path, body=None, headers=None):
    req = urllib.request.Request("http://127.0.0.1:%d%s?welt=testwelt" % (PORT, path), data=body, method=method,
                                 headers={"Authorization": "Bearer test", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, r.read(), r.headers
    except urllib.error.HTTPError as e:
        return e.code, e.read(), e.headers


def lease(name):
    code, body, _ = call("POST", "/lease", json.dumps({"name": name, "minuten": 5}).encode())
    return code, json.loads(body)


def state(n_modules):
    return json.dumps({"version": 2, "seed": 1, "gen": {}, "builder": {"pieces": [{"uid": i, "id": "floor", "pos": [i, 0, 0], "rot": 0} for i in range(n_modules)], "next_uid": n_modules}}).encode()


srv = subprocess.Popen([sys.executable, str(HERE / "server.py")], env=dict(os.environ, PW_BIND="127.0.0.1", PW_PORT=str(PORT), PW_DATA=str(D), WORLD_testwelt="test"),
                       stderr=open(D / "srv.log", "w"))
time.sleep(1.0)
try:
    code, body, _ = call("GET", "/meta")
    check("leere Welt: rev 0", json.loads(body)["rev"] == 0, body.decode()[:80])
    # Ausgangslage: Stand mit 1 Modul (rev 1)
    c, a = lease("Start")
    code, body, _ = call("PUT", "/save", state(1), {"X-Lease-Token": a["token"], "If-Match": "0"})
    check("erster PUT mit If-Match 0 -> rev 1", code == 200 and json.loads(body)["rev"] == 1, body.decode())
    call("DELETE", "/lease", headers={"X-Lease-Token": a["token"]})

    # --- A laedt (rev 1), B laedt und speichert (rev 2), A speichert mit If-Match: 1 -> 409 ---
    _, ta = lease("A")
    code, body, hdr = call("GET", "/save")
    check("A: GET /save liefert X-Rev 1", hdr.get("X-Rev") == "1", str(hdr.get("X-Rev")))
    call("DELETE", "/lease", headers={"X-Lease-Token": ta["token"]})   # A gibt frei (z. B. Netzabbruch), behaelt aber seinen Stand
    _, tb = lease("B")
    code, body, hdr = call("GET", "/save")
    code, body, _ = call("PUT", "/save", state(2), {"X-Lease-Token": tb["token"], "If-Match": hdr.get("X-Rev")})
    check("B: PUT If-Match 1 -> rev 2", code == 200 and json.loads(body)["rev"] == 2, body.decode())
    call("DELETE", "/lease", headers={"X-Lease-Token": tb["token"]})
    _, ta2 = lease("A")   # A holt die Sperre wieder, OHNE neu zu laden
    code, body, _ = call("PUT", "/save", state(3), {"X-Lease-Token": ta2["token"], "If-Match": "1"})
    check("A: PUT mit If-Match 1 -> 409 Stand veraltet", code == 409 and "veraltet" in json.loads(body)["error"], "%d %s" % (code, body.decode()))
    code, body, _ = call("GET", "/save")
    check("B's Stand bleibt unveraendert (2 Module)", len(json.loads(body)["builder"]["pieces"]) == 2, "%d Module, rev %s" % (len(json.loads(body)["builder"]["pieces"]), _.get("X-Rev")))
    code, body, _ = call("PUT", "/save", state(3), {"X-Lease-Token": ta2["token"]})
    check("PUT ohne If-Match -> 428", code == 428, str(code))
    code, body, _ = call("GET", "/meta")
    check("meta nennt rev 2", json.loads(body)["rev"] == 2, str(json.loads(body)["rev"]))

    # --- Verlaengern != Holen ---
    code, body, _ = call("POST", "/lease/renew", json.dumps({"name": "A", "minuten": 5}).encode(), {"X-Lease-Token": ta2["token"]})
    check("renew mit gueltigem Token -> 200", code == 200, str(code))
    code, body, _ = call("POST", "/lease/renew", json.dumps({"name": "A", "minuten": 5}).encode(), {"X-Lease-Token": "falsch"})
    check("renew mit falschem Token -> 410", code == 410 and "abgelaufen" in json.loads(body)["error"], "%d %s" % (code, body.decode()))
    code, body, _ = call("POST", "/lease/renew", json.dumps({"name": "A", "minuten": 5}).encode())
    check("renew ohne Token -> 410", code == 410, str(code))
    code, body = lease("Dritter")
    check("POST /lease verlaengert nie (auch nicht mit eigenem Token): 409", code == 409, str(code))
    code, body, _ = call("POST", "/lease", json.dumps({"name": "A", "minuten": 5}).encode(), {"X-Lease-Token": ta2["token"]})
    check("POST /lease mit eigenem Token -> 409 (kein stilles Neuholen)", code == 409, str(code))
    call("DELETE", "/lease", headers={"X-Lease-Token": ta2["token"]})
    code, body, _ = call("POST", "/lease/renew", json.dumps({"name": "A", "minuten": 5}).encode(), {"X-Lease-Token": ta2["token"]})
    check("renew nach Freigabe -> 410 (kein Token-Neubezug)", code == 410, str(code))

    # --- history: zeitbasiert ausduennen ---
    import server
    h = D / "hist"
    h.mkdir()
    # 24 Staende in 3 Stunden (je 8): hoechstens 10, jede Stunde bleibt vertreten
    n = 0
    for hour in ("20261123-08", "20261123-09", "20261123-10"):
        for k in range(8):
            (h / ("save-%s%02d00-%d.json" % (hour, k * 5, n))).write_text("{}")
            n += 1
    server.prune_history(h)
    left = sorted(f.name for f in h.glob("save-*.json"))
    hours = sorted({f[5:16] for f in left})
    check("24 Staende in 3 Stunden -> hoechstens 10, jede Stunde bleibt", len(left) == 10 and hours == ["20261123-08", "20261123-09", "20261123-10"], "%d Staende, Stunden %s" % (len(left), hours))
    check("juengster Stand je Stunde bleibt", all(any(f.startswith("save-%s3500-" % hh) for f in left) for hh in hours), "")
    h2 = D / "hist2"
    h2.mkdir()
    for k in range(13):   # 13 verschiedene Stunden, je einer: der aelteste faellt
        (h2 / ("save-20261122-%02d0000-%d.json" % (k + 1, k))).write_text("{}")
    server.prune_history(h2)
    left2 = sorted(f.name[5:16] for f in h2.glob("save-*.json"))
    check("13 Stunden je 1 Stand -> 10 juengste bleiben", len(left2) == 10 and left2[0] == "20261122-04", "%d, aeltester %s" % (len(left2), left2[0]))
    # 12 Saves in einer Minute (Dauerspeichern): die Stunde davor bleibt erhalten
    h3 = D / "hist3"
    h3.mkdir()
    (h3 / "save-20261123-080000-0.json").write_text("{}")
    for k in range(14):
        (h3 / ("save-20261123-09%02d00-%d.json" % (k, k + 1))).write_text("{}")
    server.prune_history(h3)
    left3 = sorted(f.name for f in h3.glob("save-*.json"))
    check("Dauerspeichern verdraengt die Vorstunde nicht", len(left3) == 10 and any(f.startswith("save-20261123-08") for f in left3), "%d Staende, 08-Uhr-Stand %s" % (len(left3), any(f.startswith("save-20261123-08") for f in left3)))
finally:
    srv.terminate()
print("ALLES OK" if not fails else "FEHLER: %d (Logs in %s)" % (fails, D))
sys.exit(1 if fails else 0)
