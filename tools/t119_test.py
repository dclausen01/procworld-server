#!/usr/bin/env python3
"""T119: Hub-Identitaet am Token, ehrliche Meldung, meta.json wird fortgeschrieben. Startet HTTP-Dienst und Hubs auf Wegwerf-Daten (testwelt/test)."""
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
from hub_test import C, wait_listening

HERE = Path(__file__).resolve().parent.parent
D = Path(tempfile.mkdtemp())
HTTP, HUB1, HUB2 = 18795, 18796, 18797
fails = 0
procs = []
CREATE = {"seed": 7, "gen": {"size_m": 1100.0, "resolution": 257, "max_height_m": 110.0, "sea_fraction": 0.4}}


def check(name, ok, info=""):
    global fails
    print("CHECK %s %s %s" % (name, "OK  " if ok else "FAIL", info))
    fails += 0 if ok else 1


def start(script, **env):
    e = dict(os.environ, PW_BIND="127.0.0.1", PW_DATA=str(D), WORLD_testwelt="test", PW_PORT=str(HTTP), PW_LEASE_REFRESH="1", **env)
    p = subprocess.Popen([sys.executable, str(HERE / script)], env=e, stderr=open(D / (script + ".log"), "a"))
    procs.append(p)
    wait_listening(int(env.get("PW_HUB_PORT", HTTP)) if script == "hub.py" else HTTP)
    time.sleep(0.3)
    return p


def http(method, path, body=None):
    req = urllib.request.Request("http://127.0.0.1:%d%s?welt=testwelt" % (HTTP, path), data=body, method=method, headers={"Authorization": "Bearer test"})
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def join(port, name, pid, create=True):
    c = C("127.0.0.1", port)
    m = dict(t="join", name=name, welt="testwelt", passwort="test", pid=pid)
    if create:
        m["create"] = CREATE
    c.send(**m)
    return c, c.of("welcome", timeout=2.0)


try:
    start("server.py")
    hub1 = start("hub.py", PW_HUB_PORT=str(HUB1))
    lease = D / "testwelt" / "lease.json"
    l1 = json.loads(lease.read_text())
    check("Hub-Sperre traegt owner=hub und Token", l1.get("owner") == "hub" and len(l1.get("token", "")) >= 16, "name=%s owner=%s" % (l1["name"], l1.get("owner")))
    code, meta = http("GET", "/meta")
    check("/meta liefert hub: true", code == 200 and meta.get("hub") is True, str({k: meta.get(k) for k in ("gesperrt", "gesperrt_von", "hub")}))
    code, body = http("POST", "/lease", json.dumps({"name": "Stufe1", "minuten": 5}).encode())
    check("Stufe-1-Sperre gegen Hub-Welt: 409, Text nennt Mitspielen, keine Minutenzahl im Text", code == 409 and "Mitspielen" in body["error"] and not any(ch.isdigit() for ch in body["error"]), body["error"])
    code, body = http("POST", "/lease", json.dumps({"name": "Hub", "minuten": 5}).encode())
    check("Name 'Hub' ist in Stufe 1 reserviert (400)", code == 400, "%d %s" % (code, body.get("error")))
    code, body = http("POST", "/lease", json.dumps({"name": "hUb", "minuten": 5}).encode())
    check("... auch in anderer Schreibweise", code == 400, str(code))

    # --- zweiter Hub auf denselben Daten ---
    hub2 = start("hub.py", PW_HUB_PORT=str(HUB2))
    time.sleep(3.0)   # mehrere Erneuerungs-Takte (1 s)
    l2 = json.loads(lease.read_text())
    check("zweiter Hub nimmt die Sperre nicht (Token unveraendert)", l2["token"] == l1["token"], "")
    c2, w2 = join(HUB2, "Cleo", "cccc3333")
    rj = c2.of("reject", timeout=2.0)
    check("zweiter Hub meldet belegt", w2 is None and rj is not None and "anderen Hub" in rj["reason"], str(rj))
    c1, w1 = join(HUB1, "Anna", "aaaa1111")
    check("erster Hub nimmt weiter Spieler", w1 is not None, "")

    # --- meta.json wird fortgeschrieben ---
    rev0 = http("GET", "/meta")[1]["rev"]
    c1.send(t="module", op="place", id="floor", pos=[5.0, 3.0, 5.0], rot=0, cell="floor:10:12:10:0", rid=1)
    c1.of("module", rid=1)
    time.sleep(2.6)
    code, meta = http("GET", "/meta")
    check("meta.json: zuletzt_von = Hub, zuletzt_zeit aktuell, rev gestiegen", meta.get("zuletzt_von") == "Hub" and abs(meta.get("zuletzt_zeit", 0) - time.time()) < 15 and meta["rev"] > rev0,
          "von %s, vor %.0f s, rev %d -> %d" % (meta.get("zuletzt_von"), time.time() - meta.get("zuletzt_zeit", 0), rev0, meta["rev"]))
    c1.close()
    time.sleep(0.5)
    # --- sauberes Ende gibt NUR die eigene Sperre frei ---
    hub1.terminate(); hub1.wait(10)
    check("erster Hub gibt beim Beenden seine Sperre frei (Token stimmte)", not lease.exists(), "")
    time.sleep(2.5)
    l3 = json.loads(lease.read_text()) if lease.exists() else None
    check("zweiter Hub uebernimmt danach die freie Sperre", l3 is not None and l3.get("owner") == "hub" and l3["token"] != l1["token"], "")
    c3, w3 = join(HUB2, "Cleo", "cccc3333", create=False)
    check("und nimmt Spieler", w3 is not None, "")
finally:
    for p in procs:
        if p.poll() is None:
            p.terminate()
print("ALLES OK" if not fails else "FEHLER: %d (Logs in %s)" % (fails, D))
sys.exit(1 if fails else 0)
