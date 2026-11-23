#!/usr/bin/env python3
"""T123: Ratenbegrenzung je Client (Token-Eimer 20/s, Spitze 50). Eigener Hub auf Wegwerf-Daten. Aufruf: t123_test.py"""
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
PORT = 18788
CREATE = {"seed": 7, "gen": {"size_m": 1100.0, "resolution": 257, "max_height_m": 110.0, "sea_fraction": 0.4}}
fails = 0


def check(name, ok, info=""):
    global fails
    print("CHECK %s %s %s" % (name, "OK  " if ok else "FAIL", info))
    fails += 0 if ok else 1


D = Path(tempfile.mkdtemp())
env = dict(os.environ, PW_BIND="127.0.0.1", PW_HUB_PORT=str(PORT), PW_DATA=str(D), WORLD_testwelt="test")
hub = subprocess.Popen([sys.executable, str(HERE / "hub.py")], env=env, stderr=open(D / "hub.log", "a"))
try:
    wait_listening(PORT)

    def join(name, pid, create=False):
        c = C("127.0.0.1", PORT)
        m = dict(t="join", name=name, welt="testwelt", passwort="test", pid=pid)
        if create:
            m["create"] = CREATE
        c.send(**m)
        return c, c.of("welcome")

    b, _ = join("Ben", "bbbb2222", create=True)
    a, _ = join("Anna", "aaaa1111")
    n0 = sum(1 for _, m in b.msgs if m.get("t") == "chat")
    # 5000 Chatzeilen in einem Rutsch (schneller als jede Grenze): A muss getrennt werden
    t0 = time.time()
    sent = 0
    try:
        for i in range(5000):
            a.send(t="chat", text="flut %d" % i)
            sent += 1
    except OSError:
        pass
    rej = a.of("reject", timeout=3.0)
    eof = a.of("EOF", timeout=3.0)
    t_cut = (eof_time := next((ts for ts, m in a.msgs if m.get("t") == "EOF"), time.time())) - t0
    check("Flut: Absender bekommt reject mit Grund", rej is not None and "Zu viele" in rej.get("reason", ""), str(rej))
    check("Flut: Absender wird getrennt", eof is not None, "nach %.0f ms, %d von 5000 Zeilen abgeschickt" % (t_cut * 1000, sent))
    time.sleep(0.5)
    chats_b = sum(1 for _, m in b.msgs if m.get("t") == "chat") - n0
    print("METRIC getrennt_nach_ms %.0f" % (t_cut * 1000))
    print("METRIC chat_beim_nachbarn %d" % chats_b)
    check("Nachbar bekommt keine Flut (<= Spitze 50 + Nachfuellung)", chats_b <= 60, "%d Zeilen" % chats_b)
    b.send(t="ping", ts=1)
    check("Nachbar bleibt verbunden (pong kommt)", b.of("pong", timeout=2.0) is not None, "")
    # Normales Spielen wird nicht getrennt: 10 Hz Position + 5 Chat/s + Module-Takt ueber 6 s
    c, _ = join("Cleo", "cccc3333")
    t0 = time.time()
    n = 0
    while time.time() - t0 < 6.0:
        c.send(t="pos", x=1.0, y=2.0, z=3.0, yaw=0.0, pitch=0.0, st="walk")
        n += 1
        if n % 2 == 0:
            c.send(t="chat", text="hallo %d" % n)
            n += 1
        time.sleep(0.1)
    c.send(t="ping", ts=2)
    check("normales Spielen (%d Nachrichten in 6 s, ~%d/s) bleibt verbunden" % (n, n / 6), c.of("pong", timeout=2.0) is not None, "")
    # Spitze: 40 Nachrichten auf einmal sind erlaubt (z. B. Nachspielen nach Offline-Bauten)
    d, _ = join("Dora", "dddd4444")
    for i in range(40):
        d.send(t="ping", ts=i)
    got = 0
    t1 = time.time()
    while got < 40 and time.time() - t1 < 3.0:
        got = sum(1 for _, m in d.msgs if m.get("t") == "pong")
        time.sleep(0.05)
    check("Spitze von 40 Nachrichten auf einmal wird nicht getrennt", got == 40, "%d von 40 pong" % got)
finally:
    hub.terminate()
    hub.wait(timeout=10)
print("T123 OK" if fails == 0 else "T123 ROT (%d)" % fails)
sys.exit(1 if fails else 0)
