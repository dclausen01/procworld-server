#!/usr/bin/env python3
"""T458: Gatter im Hub. Zwei Clients gegen einen eigenen Hub: Zaun setzen, durch das Gatter ersetzen, auf/zu; der zweite Client sieht jede Aenderung. Aufruf: t458_test.py"""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from hub_test import C, wait_listening

HERE = Path(__file__).resolve().parent.parent
PORT = 18817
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
    c.of("welcome")
    return c


def main():
    with tempfile.TemporaryDirectory() as td:
        d = Path(td)
        env = dict(os.environ, PW_BIND="127.0.0.1", PW_HUB_PORT=str(PORT), PW_DATA=str(d), WORLD_testwelt="test")
        hub = subprocess.Popen([sys.executable, str(HERE / "hub.py")], env=env, stderr=open(d / "hub.log", "a"))
        try:
            wait_listening(PORT)
            a = join("Anna", "aaaa1111", True)
            b = join("Bert", "bbbb2222")
            a.send(t="module", op="place", id="fence", pos=[10.0, 0.0, 10.0], rot=0, rid=1)
            r = a.of("module", timeout=3.0, rid=1)
            fence = r["piece"]["uid"] if r and r.get("ok") else None
            check("Zaun gesetzt", fence is not None, str(r))
            b.of("module", timeout=3.0, op="place")
            a.send(t="module", op="replace", uid=fence, id="gate", rid=2)
            r = a.of("module", timeout=3.0, rid=2)
            ok = bool(r and r.get("ok") and r.get("piece", {}).get("id") == "gate")
            check("Gatter ersetzt das Zaunstueck", ok, str(r and (r.get("reason") or r.get("old_id"))))
            seen = b.of("module", timeout=3.0, op="replace")
            check("zweiter Client sieht das Gatter", bool(seen and seen["piece"]["id"] == "gate"), "")
            gate = r["piece"]["uid"] if ok else -1
            for want, rid in ((True, 3), (False, 4)):
                a.send(t="module", op="set", uid=gate, open=want, rid=rid)
                got = b.of("module", timeout=3.0, op="set")
                check("zweiter Client sieht %s" % ("offen" if want else "zu"), bool(got and got.get("uid") == gate and got.get("set", {}).get("open") is want), str(got))
        finally:
            hub.terminate()
            hub.wait(timeout=10)
    print("T458 %s" % ("OK" if fails == 0 else "ROT"))
    sys.exit(1 if fails else 0)


main()
