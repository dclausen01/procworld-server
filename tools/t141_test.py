#!/usr/bin/env python3
"""T141: Verschieben ist EINE Hub-Operation (op=move): gleiche uid/Erbauer/Zustand, nur eigene Module (Gemeinschaftsbau jeder), freie Zielzelle, Statik danach,
Verbindungsabbruch mitten im Verschieben (nie weg: entweder alt oder neu). Eigener Hub, Wegwerf-Daten. Aufruf: t141_test.py"""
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
PORT = 18798
CREATE = {"seed": 7, "gen": {"size_m": 1100.0, "resolution": 257, "max_height_m": 110.0, "sea_fraction": 0.4}}
fails = 0
procs = []


def check(name, ok, info=""):
    global fails
    print("CHECK %s %s %s" % (name, "OK  " if ok else "FAIL", info))
    fails += 0 if ok else 1


def cell(kind, x, y, z, rot=0):
    return "%s:%d:%d:%d:%d" % (kind, round(x * 2), round(y * 4), round(z * 2), rot % 2 if kind == "wall" else 0)


def start_hub(data):
    env = dict(os.environ, PW_BIND="127.0.0.1", PW_HUB_PORT=str(PORT), PW_DATA=str(data), WORLD_testwelt="test")
    p = subprocess.Popen([sys.executable, str(HERE / "hub.py")], env=env, stderr=open(Path(data) / "hub.log", "a"))
    procs.append(p)
    wait_listening(PORT)
    return p


def join(name, pid, create=False):
    c = C("127.0.0.1", PORT)
    m = dict(t="join", name=name, welt="testwelt", passwort="test", pid=pid)
    if create:
        m["create"] = CREATE
    c.send(**m)
    return c, c.of("welcome")


rid_n = [100]


def op(c, **m):
    rid_n[0] += 1
    c.send(t="module", rid=rid_n[0], **m)
    return c.of("module", rid=rid_n[0], timeout=3.0)


def place(c, mid, x, y, z, rot=0, kind=None, **extra):
    kind = kind or ("wall" if mid in ("wall", "door") else ("floor" if mid.startswith("ceiling") else "free"))
    r = op(c, op="place", id=mid, pos=[x, y, z], rot=rot, cell=cell(kind, x, y, z, rot), **extra)
    return r


D = Path(tempfile.mkdtemp())
try:
    hub = start_hub(D)
    a, wa = join("Anna", "aaaa1111", create=True)
    b, wb = join("Ben", "bbbb2222")
    # --- Wand 4 m verschieben ---
    r = place(a, "wall", 10.0, 0.0, 10.0)
    w = r["piece"]
    b.msgs.clear()
    mv = op(a, op="move", uid=w["uid"], pos=[14.0, 0.0, 10.0], rot=0, cell=cell("wall", 14.0, 0.0, 10.0))
    seen = b.of("module", op="move", timeout=3.0)
    check("Wand 4 m verschoben: gleiche uid, gleicher Erbauer, neue Stelle", mv["ok"] and mv["op"] == "move" and mv["uid"] == w["uid"] and mv["piece"]["uid"] == w["uid"] and mv["piece"]["by"] == w["by"] and mv["piece"]["pos"] == [14.0, 0.0, 10.0], str(mv.get("piece", mv)))
    check("Ben sieht dieselbe Verschiebung mit derselben uid", seen is not None and seen["uid"] == w["uid"] and seen["piece"]["pos"] == [14.0, 0.0, 10.0], str(seen and seen["piece"]))
    c0, w0 = join("Cleo", "cccc3333")
    cnt = [p for p in w0["modules"] if p["uid"] == w["uid"]]
    check("Spaeter beitretender Spieler: das Modul steht genau einmal, an der neuen Stelle (kein remove+place-Doppel)", len(cnt) == 1 and cnt[0]["pos"] == [14.0, 0.0, 10.0] and cnt[0]["cell"] == cell("wall", 14.0, 0.0, 10.0), str(cnt))
    c0.close()
    # --- Zustand wandert mit (Bienenkorb: Wachs) ---
    hv = place(a, "beehive", 30.0, 0.0, 30.0)["piece"]
    op(a, op="set", uid=hv["uid"], wax=0.5, honey=0.25)
    mv2 = op(a, op="move", uid=hv["uid"], pos=[34.0, 0.0, 30.0], rot=1, cell=cell("free", 34.0, 0.0, 30.0, 1))
    check("Bienenkorb verschoben: Wachs 0,5 / Honig 0,25 und Drehung 1 bleiben (Zustand wandert mit)", mv2["ok"] and mv2["piece"]["wax"] == 0.5 and mv2["piece"]["honey"] == 0.25 and mv2["piece"]["rot"] == 1 and mv2["piece"]["uid"] == hv["uid"], str(mv2.get("piece", mv2)))
    # --- Regeln ---
    rj = op(b, op="move", uid=w["uid"], pos=[18.0, 0.0, 10.0], rot=0, cell=cell("wall", 18.0, 0.0, 10.0))
    check("Ben darf Annas Modul nicht verschieben (Grund nennt den Erbauer)", rj is not None and not rj["ok"] and "Anna" in rj["reason"] and "verschieben" in rj["reason"], str(rj and rj["reason"]))
    other = place(a, "wall", 20.0, 0.0, 20.0)["piece"]
    rj = op(a, op="move", uid=w["uid"], pos=[20.0, 0.0, 20.0], rot=0, cell=cell("wall", 20.0, 0.0, 20.0))
    check("Zielzelle belegt: abgelehnt", rj is not None and not rj["ok"] and "belegt" in rj["reason"], str(rj and rj["reason"]))
    rj = op(a, op="move", uid=9999, pos=[1.0, 0.0, 1.0], rot=0)
    check("unbekannte uid: abgelehnt", rj is not None and not rj["ok"], str(rj and rj["reason"]))
    # --- Statik ---
    sw = place(a, "wall", 60.0, 0.0, 60.0)["piece"]
    cl = place(a, "ceiling", 60.0, 3.0, 60.0)
    check("Ausgangslage Wand + Decke steht", cl["ok"], str(cl.get("reason")))
    rj = op(a, op="move", uid=sw["uid"], pos=[70.0, 0.0, 60.0], rot=0, cell=cell("wall", 70.0, 0.0, 60.0))
    check("Deckenstuetze verschieben: abgelehnt 'Die Decke darueber verliert ihre Wand'", rj is not None and not rj["ok"] and "Decke darueber verliert ihre Wand" in rj["reason"], str(rj and rj["reason"]))
    rj = op(a, op="move", uid=cl["piece"]["uid"], pos=[80.0, 3.0, 80.0], rot=0, cell=cell("floor", 80.0, 3.0, 80.0))
    check("Decke dorthin verschieben, wo keine Wand steht: abgelehnt (Statik)", rj is not None and not rj["ok"] and "Statik" in rj["reason"], str(rj and rj["reason"]))
    ok_wall = op(a, op="move", uid=sw["uid"], pos=[60.0, 0.0, 60.0], rot=0, cell=cell("wall", 60.0, 0.0, 60.0))
    check("dieselbe Stelle (Wand bleibt unter der Decke): erlaubt", ok_wall is not None and ok_wall["ok"], str(ok_wall and ok_wall.get("reason")))

    # --- Verbindungsabbruch mitten im Verschieben ---
    tgt = place(a, "wall", 40.0, 0.0, 40.0)["piece"]
    old_pos, new_pos = [40.0, 0.0, 40.0], [44.0, 0.0, 40.0]
    # (a) halbe Zeile, dann Abbruch: der Hub sieht keine ganze Nachricht
    a.s.sendall(('{"t": "module", "op": "move", "uid": %d, "pos": [44.0, 0.0, 40.0], "rot": 0, "ce' % tgt["uid"]).encode())
    time.sleep(0.2)
    a.close()
    time.sleep(0.6)
    a, wa = join("Anna", "aaaa1111")
    cnt = [p for p in wa["modules"] if p["uid"] == tgt["uid"]]
    check("Abbruch MITTEN in der Nachricht: Modul steht genau einmal am ALTEN Platz", len(cnt) == 1 and cnt[0]["pos"] == old_pos, str(cnt))
    # (b) ganze Zeile gesendet, Verbindung sofort danach gekappt: entweder alt oder neu, nie weg
    a.send(t="module", op="move", uid=tgt["uid"], pos=new_pos, rot=0, cell=cell("wall", 44.0, 0.0, 40.0), rid=900)
    a.close()
    time.sleep(0.6)
    a, wa = join("Anna", "aaaa1111")
    cnt = [p for p in wa["modules"] if p["uid"] == tgt["uid"]]
    check("Abbruch NACH dem Senden: Modul steht genau einmal, alt oder neu, nie weg (Stelle %s)" % (cnt[0]["pos"] if cnt else None), len(cnt) == 1 and cnt[0]["pos"] in (old_pos, new_pos), str(cnt))
    print("INFO Fall (a) alt: %s, Fall (b): %s" % (old_pos, cnt[0]["pos"] if cnt else None))
    for x in (a, b):
        x.close()
    time.sleep(1.0)
    hub.terminate(); hub.wait(10)
    # --- Gemeinschaftsbau (ohne Erbauer): jeder darf verschieben ---
    save = D / "testwelt" / "save.json"
    d = json.loads(save.read_text())
    d["builder"]["pieces"].append({"uid": 500, "id": "wall", "pos": [90.0, 0.0, 90.0], "rot": 0, "cell": cell("wall", 90.0, 0.0, 90.0)})
    d["builder"]["next_uid"] = max(d["builder"]["next_uid"], 501)
    save.write_text(json.dumps(d))
    hub = start_hub(D)
    b, wb = join("Ben", "bbbb2222")
    r = op(b, op="move", uid=500, pos=[94.0, 0.0, 90.0], rot=0, cell=cell("wall", 94.0, 0.0, 90.0))
    check("Gemeinschaftsbau (ohne Erbauer): Ben darf verschieben", r is not None and r["ok"] and r["piece"]["pos"] == [94.0, 0.0, 90.0], str(r and r.get("reason")))
    b.close()
    time.sleep(0.8)
    hub.terminate(); hub.wait(10)
finally:
    for p in procs:
        if p.poll() is None:
            p.terminate()
tb = (D / "hub.log").read_text()
check("kein Traceback im Hub-Log", "Traceback" not in tb, tb[-300:] if "Traceback" in tb else "")
print("T141 OK" if fails == 0 else "T141 ROT (%d)" % fails)
sys.exit(1 if fails else 0)
