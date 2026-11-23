#!/usr/bin/env python3
"""Hilfsclient fuer die Abnahme: tritt bei, schreibt einmal in den Chat, haelt eine Position (dauerhaft 10 Hz) und/oder setzt ein Modul.
Aufruf: hub_bot.py host:port welt passwort name [--pos x y z] [--pos-file datei dx dz] [--chat text] [--place id x y z rot] [--hold sek]"""
import argparse
import json
import socket
import time
from pathlib import Path

ap = argparse.ArgumentParser()
ap.add_argument("addr"); ap.add_argument("welt"); ap.add_argument("pw"); ap.add_argument("name")
ap.add_argument("--pos", nargs=3, type=float)
ap.add_argument("--pos-file", nargs=3)           # Datei "x y z", Versatz dx dz
ap.add_argument("--chat")
ap.add_argument("--place", nargs=5)
ap.add_argument("--hold", type=float, default=0.0)
ap.add_argument("--burst", type=int, default=0)       # N Module + N Chatzeilen "n=i" im Abstand --gap (nach --go-file), Sendezeiten nach --sent-file
ap.add_argument("--gap", type=float, default=0.15)
ap.add_argument("--go-file")
ap.add_argument("--sent-file")
ap.add_argument("--lat-file")                     # Datei "uid x y z rot t_call_ms": Netzverzoegerung der ersten place-Bestaetigung messen
a = ap.parse_args()
host, port = a.addr.rsplit(":", 1)
s = socket.create_connection((host, int(port)), timeout=5)
s.sendall((json.dumps({"t": "join", "name": a.name, "welt": a.welt, "passwort": a.pw, "protocol": 1}) + "\n").encode())
f = s.makefile("rb")
w = json.loads(f.readline())
if w.get("t") != "welcome":
    raise SystemExit("abgelehnt: %s" % w)
s.settimeout(None)
if a.chat:
    s.sendall((json.dumps({"t": "chat", "text": a.chat}) + "\n").encode())
if a.place:
    pid, x, y, z, rot = a.place
    s.sendall((json.dumps({"t": "module", "op": "place", "id": pid, "pos": [float(x), float(y), float(z)], "rot": int(rot), "cell": "%s:%d:%d:%d:%d" % (pid, round(float(x) * 2), round(float(y) * 4), round(float(z) * 2), int(rot) % 2), "rid": 1}) + "\n").encode())
import threading


def reader():
    for line in f:
        arrival = time.time() * 1000.0
        try:
            m = json.loads(line)
        except ValueError:
            continue
        if a.lat_file and m.get("t") == "module" and m.get("op") == "place" and m.get("ok"):
            lf = Path(a.lat_file)
            end = time.time() + 5
            while not (lf.exists() and lf.read_text().strip()) and time.time() < end:
                time.sleep(0.01)
            t_call = float(lf.read_text().split()[5])
            print("LATENCY_MS %.1f" % (arrival - t_call), flush=True)
            return


threading.Thread(target=reader, daemon=True).start()
pos = a.pos
if a.pos_file:
    p = Path(a.pos_file[0])
    while not p.exists():
        time.sleep(0.1)
    time.sleep(0.2)
    x, y, z = map(float, p.read_text().split())
    pos = [x + float(a.pos_file[1]), y, z + float(a.pos_file[2])]
if a.burst:
    gf = Path(a.go_file)
    while not gf.exists():
        time.sleep(0.05)
    sent = []
    for i in range(a.burst):
        t = time.time() * 1000.0
        sent.append("%d %.3f" % (i, t))
        s.sendall((json.dumps({"t": "module", "op": "place", "id": "floor", "pos": [600.0 + 4 * i, 5.0, 600.0], "rot": 0, "cell": "floor:%d:20:1200:0" % (1200 + 8 * i), "rid": i}) + "\n").encode())
        s.sendall((json.dumps({"t": "chat", "text": "n=%d" % i}) + "\n").encode())
        time.sleep(a.gap)
    Path(a.sent_file).write_text("\n".join(sent))
end = time.time() + a.hold
while time.time() < end:
    if pos:
        s.sendall((json.dumps({"t": "pos", "x": pos[0], "y": pos[1], "z": pos[2], "yaw": 0.0, "pitch": 0.0, "st": "walk"}) + "\n").encode())
    time.sleep(0.1)
print("bot %s fertig" % a.name)
