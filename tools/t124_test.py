#!/usr/bin/env python3
"""T124: protocol ist Pflicht (fehlt/null/kein Integer = sauberes reject, kein Traceback im Hub-Log). Aufruf: t124_test.py"""
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from hub_test import C, wait_listening

HERE = Path(__file__).resolve().parent.parent
PORT = 18789
fails = 0


def check(name, ok, info=""):
    global fails
    print("CHECK %s %s %s" % (name, "OK  " if ok else "FAIL", info))
    fails += 0 if ok else 1


D = Path(tempfile.mkdtemp())
env = dict(os.environ, PW_BIND="127.0.0.1", PW_HUB_PORT=str(PORT), PW_DATA=str(D), WORLD_testwelt="test")
log = D / "hub.log"
hub = subprocess.Popen([sys.executable, str(HERE / "hub.py")], env=env, stderr=open(log, "a"))
try:
    wait_listening(PORT)
    CREATE = {"seed": 7, "gen": {"size_m": 1100.0, "resolution": 257, "max_height_m": 110.0, "sea_fraction": 0.4}}
    base = {"t": "join", "name": "Anna", "welt": "testwelt", "passwort": "test", "create": CREATE, "pid": "aaaa1111"}
    cases = [("fehlt", {}), ("null", {"protocol": None}), ("Text", {"protocol": "1"}), ("Wahrheitswert", {"protocol": True}), ("Kommazahl", {"protocol": 1.5}), ("falsche Version", {"protocol": 2})]
    for label, extra in cases:
        c = C("127.0.0.1", PORT)
        c.s.sendall((json.dumps(dict(base, **extra)) + "\n").encode())
        r = c.of("reject", timeout=3.0)
        want = "Protokoll fehlt" if label in ("fehlt", "null") else "Protokollversion"
        check("protocol %s -> reject '%s'" % (label, want), r is not None and want in r.get("reason", ""), str(r))
    time.sleep(0.3)
    txt = log.read_text()
    check("kein Traceback im Hub-Log", "Traceback" not in txt, txt[-300:] if "Traceback" in txt else "")
    ok = C("127.0.0.1", PORT)
    ok.s.sendall((json.dumps(dict(base, protocol=1)) + "\n").encode())
    check("protocol 1 -> welcome", ok.of("welcome", timeout=3.0) is not None, "")
finally:
    hub.terminate()
    hub.wait(timeout=10)
print("T124 OK" if fails == 0 else "T124 ROT (%d)" % fails)
sys.exit(1 if fails else 0)
