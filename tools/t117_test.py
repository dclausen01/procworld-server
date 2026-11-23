#!/usr/bin/env python3
"""T117: Hub prueft so streng wie das Spiel: Belegung per Zellschluessel, Ersetzen atomar, Statik, Feldtypen, Eigentum name#kurzid.
Startet eigene Hubs auf Wegwerf-Daten (Welt testwelt, Passwort test). Aufruf: t117_test.py"""
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from hub_test import C, wait_listening

HERE = Path(__file__).resolve().parent.parent
PORT = 18786
fails = 0
CREATE = {"seed": 7, "gen": {"size_m": 1100.0, "resolution": 257, "max_height_m": 110.0, "sea_fraction": 0.4}}
procs = []


def check(name, ok, info=""):
    global fails
    print("CHECK %s %s %s" % (name, "OK  " if ok else "FAIL", info))
    fails += 0 if ok else 1


def start_hub(data, modules=None):
    env = dict(os.environ, PW_BIND="127.0.0.1", PW_HUB_PORT=str(PORT), PW_DATA=str(data), WORLD_testwelt="test")
    if modules:
        env["PW_MODULES"] = str(modules)
    p = subprocess.Popen([sys.executable, str(HERE / "hub.py")], env=env, stderr=open(Path(data) / "hub.log", "a"))
    procs.append(p)
    wait_listening(PORT)
    return p


def stop(p):
    p.terminate()
    p.wait(10)


def join(name, pid=None, create=True):
    c = C("127.0.0.1", PORT)
    m = dict(t="join", name=name, welt="testwelt", passwort="test")
    if pid:
        m["pid"] = pid
    if create:
        m["create"] = CREATE
    c.send(**m)
    return c, c.of("welcome")


def place(c, mid, pos, rot=0, cell=None, rid=1, **kw):
    cell = cell or "%s:%d:%d:%d:%d" % (kw.pop("kind", "x"), round(pos[0] * 2), round(pos[1] * 4), round(pos[2] * 2), rot % 2)
    c.send(t="module", op="place", id=mid, pos=list(pos), rot=rot, cell=cell, rid=rid, **kw)


def res(c, timeout=3.0, rid=None):
    """Naechste module-Antwort (ok oder abgelehnt); mit rid die Antwort auf genau diese Anfrage (fremde Bestaetigungen werden uebersprungen)."""
    if rid is None:
        return c.of("module", timeout=timeout)
    return c.of("module", timeout=timeout, rid=rid)


def run():
    D = Path(tempfile.mkdtemp())
    # Altstand ohne Erbauer ("Gemeinschaftsbau", Stufe 1)
    (D / "testwelt").mkdir()
    legacy = {"version": 2, "seed": 7, "gen": CREATE["gen"], "player": {"pos": [0, 0, 0], "yaw": 0, "pitch": 0}, "hour": 9, "day": 0, "inventory": {},
              "builder": {"pieces": [{"uid": 5, "id": "wall", "pos": [100.0, 0.0, 100.0], "rot": 0}], "next_uid": 6}, "gathering": {"nodes": 0, "regrow": [], "regrow_keys": []},
              "poi": {"discovered": []}, "funde": [], "quest": {}}
    (D / "testwelt" / "save.json").write_text(json.dumps(legacy))
    hub = start_hub(D)
    mods = json.loads((HERE / "modules.json").read_text())["modules"]

    # --- Eigentum ---
    a, wa = join("Spieler", pid="aaaa1111")
    b, wb = join("Spieler", pid="bbbb2222")
    n, wn = join("Spieler")   # ohne Kennung
    check("drei Spieler mit gleichem Namen: Anzeigenamen unterscheidbar", sorted([wa["name"], wb["name"], wn["name"]]) == ["Spieler", "Spieler (2)", "Spieler (3)"], str([wa["name"], wb["name"], wn["name"]]))
    check("by = name#kurzid (stabil)", wa["by"] == "Spieler#aaaa1111" and wb["by"] == "Spieler#bbbb2222" and wn["by"].startswith("Spieler#s"), "%s %s %s" % (wa["by"], wb["by"], wn["by"]))
    place(a, "floor", (10.0, 0.0, 10.0), kind="floor", rid=1)
    pa = res(a, rid=1)
    check("A setzt Modul mit by Spieler#aaaa1111", pa["ok"] and pa["piece"]["by"] == "Spieler#aaaa1111", str(pa["piece"]["by"]))
    uid = pa["piece"]["uid"]
    for who, c in (("B (gleicher Name, andere Kennung)", b), ("N (ohne Kennung)", n)):
        c.send(t="module", op="remove", uid=uid, rid=2)
        r = res(c, rid=2)
        check("%s darf fremdes Modul nicht abreissen" % who, r["ok"] is False and "Fremdes Modul von Spieler" in r["reason"], r["reason"])
    c2, w2 = join("Spieler", pid="aaaa1111", create=False)   # A in neuer Sitzung (a verbunden -> erst trennen)
    check("gleiche Kennung zweimal gleichzeitig abgelehnt", w2 is None, "")
    a.close()
    time.sleep(0.3)
    a2, wa2 = join("Spieler", pid="aaaa1111", create=False)
    a2.send(t="module", op="remove", uid=uid, rid=3)
    r = a2.of("module", ok=True, rid=3)
    check("A darf sein Modul in einer neuen Sitzung abreissen (Kennung stabil)", r is not None and r["op"] == "remove", "")
    # Gemeinschaftsbau
    b.send(t="module", op="remove", uid=5, rid=4)
    r = b.of("module", ok=True, rid=4)
    check("Modul ohne by (Stufe-1-Stand) = Gemeinschaftsbau: jeder darf es abreissen", r is not None and r["uid"] == 5 and r.get("community") is True, str(r))

    # --- Belegung: zwei Sockets im selben Takt, derselbe Zellschluessel, verschiedene Module ---
    cell = "wall:20:0:20:0"
    ga, gb = threading.Barrier(2), threading.Barrier(2)

    def fire(c, mid, rid):
        ga.wait()
        c.send(t="module", op="place", id=mid, pos=[10.0, 0.0, 10.0], rot=0, cell=cell, rid=rid)
    t1 = threading.Thread(target=fire, args=(a2, "wall", 11))
    t2 = threading.Thread(target=fire, args=(b, "stonewall", 12))
    t1.start(); t2.start(); t1.join(); t2.join()
    ra, rb = res(a2, rid=11), res(b, rid=12)
    oks = [x for x in (ra, rb) if x and x["ok"]]
    check("gleicher Zellschluessel (wall + stonewall, rot 0) im selben Takt: genau ein OK", len(oks) == 1 and any(x and not x["ok"] and "belegt" in x["reason"] for x in (ra, rb)), "%s / %s" % (ra["ok"], rb["ok"]))
    cell2 = "wall:20:0:20:0"   # rot 2 teilt den Schluessel mit rot 0 (rot % 2)
    place(a2, "wall", (10.0, 0.0, 10.0), rot=2, cell=cell2, rid=13)
    r = a2.of("module", ok=False, rid=13)
    check("rot 2 an derselben Kante (rot % 2) ebenfalls belegt", r is not None and "belegt" in r["reason"], str(r))

    # --- Feldtypen ---
    cases = [
        ("open als Text", dict(id="doorleaf", pos=(30.0, 0.0, 30.0), open="ja"), "open"),
        ("open auf Modul ohne Tuerblatt", dict(id="wall", pos=(32.0, 0.0, 30.0), open=True), "Tuerblatt"),
        ("wax als Text", dict(id="beehive", pos=(34.0, 0.0, 30.0), wax="viel"), "wax"),
        ("wax ausserhalb des Bereichs", dict(id="beehive", pos=(36.0, 0.0, 30.0), wax=1e9), "wax"),
        ("honey bool", dict(id="beehive", pos=(38.0, 0.0, 30.0), honey=True), "honey"),
        ("wax auf Modul ohne Wachs", dict(id="wall", pos=(40.0, 0.0, 30.0), wax=1.0), "wax"),
        ("unbekannte id", dict(id="zauberturm", pos=(42.0, 0.0, 30.0)), "Unbekannt"),
        ("Fahrzeug ist kein Modul", dict(id="boat", pos=(44.0, 0.0, 30.0)), "Unbekannt"),
        ("rot ausserhalb", dict(id="wall", pos=(46.0, 0.0, 30.0), rot=9), "rot"),
        ("pos mit NaN-Text", dict(id="wall", pos=("a", 0, 0)), "Zahl"),
    ]
    for k, (name, spec, word) in enumerate(cases):
        mid = spec.pop("id"); pos = spec.pop("pos"); rot = spec.pop("rot", 0)
        a2.send(t="module", op="place", id=mid, pos=list(pos), rot=rot, cell="f%d" % k, rid=100 + k, **spec)
        r = res(a2, rid=100 + k)
        check("Feldtyp: %s -> refuse mit Grund" % name, r["ok"] is False and word.lower() in r["reason"].lower(), r["reason"])
    place(a2, "beehive", (50.0, 0.0, 30.0), cell="bee:100:0:60:0", rid=120, wax=3.5, honey=1)
    r = res(a2, rid=120)
    check("gueltige Felder (wax/honey als Zahl) gehen durch", r["ok"] and r["piece"]["wax"] == 3.5 and r["piece"]["honey"] == 1.0, str(r.get("piece")))
    bee = r["piece"]["uid"]
    a2.send(t="module", op="set", uid=bee, wax=999999, rid=121)
    r = res(a2, rid=121)
    check("set mit Wert ausserhalb des Bereichs abgelehnt", r["ok"] is False, r["reason"])
    a2.send(t="module", op="set", uid=bee, wax=7, rid=122)
    check("set mit gueltigem Wert ok", res(a2, rid=122)["ok"])

    # --- T120: Clients ohne cell (aelterer Build): der Hub rechnet den Schluessel selbst; ungueltiges cell bleibt ein Fehler ---
    from hub_test import cell_key, fire_together
    old_pos = (80.0, 0.0, 80.0)
    a2.send(t="module", op="place", id="wall", pos=list(old_pos), rot=0, rid=300)   # keine cell: alter Client
    r = res(a2, rid=300)
    check("T120: alte Nachricht (ohne cell) auf freie Zelle -> ok", r["ok"] and r["piece"]["cell"] == cell_key("wall", old_pos, 0), str(r.get("piece", r)))
    a2.send(t="module", op="place", id="stonewall", pos=list(old_pos), rot=2, cell=cell_key("wall", old_pos, 2), rid=301)   # neuer Client, gleiche Kante
    r = res(a2, rid=301)
    check("T120: dieselbe Stelle mit neuem Client -> abgelehnt (gleicher Schluessel)", r["ok"] is False and "belegt" in r["reason"], r["reason"])
    pos2 = (82.0, 0.0, 80.0)
    fire_together([(a2, dict(t="module", op="place", id="wall", pos=list(pos2), rot=0, rid=302)),
                   (b, dict(t="module", op="place", id="stonewall", pos=list(pos2), rot=0, cell=cell_key("wall", pos2, 0), rid=303))])
    ra, rb = res(a2, rid=302), res(b, rid=303)
    check("T120: alte und neue Nachricht, gleiche Zelle, selber Takt -> genau ein ok", [ra["ok"], rb["ok"]].count(True) == 1, "alt %s / neu %s" % (ra["ok"], rb["ok"]))
    for k, bad in enumerate(["WALL:1", "wall 1", "", 5, None, "x" * 65, "wall:1;2"]):
        a2.send(t="module", op="place", id="wall", pos=[90.0 + 2 * k, 0.0, 80.0], rot=0, cell=bad, rid=310 + k)
        r = res(a2, rid=310 + k)
        check("T120: ungueltiges cell %r bleibt Fehler (wird nicht ersetzt)" % (bad,), r["ok"] is False and "cell" in r["reason"], r["reason"])
    pos3 = (120.0, 0.0, 120.0)
    a2.send(t="module", op="place", id="wall", pos=list(pos3), rot=0, rid=330)
    w3 = res(a2, rid=330)["piece"]
    a2.send(t="module", op="replace", uid=w3["uid"], id="door", rid=331)   # replace ohne cell: Schluessel aus Stelle und Drehung des alten Moduls
    r = res(a2, rid=331)
    check("T120: replace ohne cell rechnet den Schluessel aus der alten Stelle", r["ok"] and r["piece"]["cell"] == cell_key("wall", pos3, 0), str(r.get("piece", r)))

    # --- Statik: Decke braucht eine Wand darunter ---
    place(a2, "ceiling", (60.0, 3.0, 60.0), cell="floor:120:12:120:0", rid=130)
    r = res(a2, rid=130)
    check("Decke ohne Wand darunter abgelehnt (Statik)", r["ok"] is False and "Statik" in r["reason"], r["reason"])
    place(a2, "wall", (60.0, 0.0, 60.0), cell="wall:120:0:120:0", rid=131)
    wall = res(a2, rid=131)["piece"]
    place(a2, "ceiling", (60.0, 3.0, 60.0), cell="floor:120:12:120:0", rid=132)
    r = res(a2, rid=132)
    check("Decke mit Wand darunter (Oberkante 3 m) ok", r["ok"], r.get("reason", ""))
    # --- Ersetzen: eine Nachricht, atomar ---
    a2.send(t="module", op="replace", uid=wall["uid"], id="door", cell="wall:120:0:120:0", rid=140)
    r = res(a2, rid=140)
    check("replace Wand -> Tuer-Rahmen in EINER Nachricht (neue uid, gleiche Stelle)", r["ok"] and r["op"] == "replace" and r["uid"] == wall["uid"] and r["piece"]["pos"] == wall["pos"] and r["piece"]["id"] == "door", str(r.get("piece")))
    new_uid = r["piece"]["uid"]
    b.send(t="module", op="replace", uid=new_uid, id="doorleaf", cell="wall:120:0:120:0", rid=141)
    r = res(b, rid=141)
    check("B darf A's Modul nicht ersetzen (Erbauer)", r["ok"] is False and "Erbauer" in r["reason"], r["reason"])
    a2.send(t="module", op="replace", uid=99999, id="doorleaf", cell="wall:120:0:120:0", rid=142)
    r = res(a2, rid=142)
    check("replace auf nicht vorhandenes Ziel abgelehnt", r["ok"] is False and "nicht" in r["reason"], r["reason"])
    a2.send(t="module", op="replace", uid=new_uid, id="floor", cell="wall:120:0:120:0", rid=143)
    r = res(a2, rid=143)
    check("replace in nicht erlaubte Art (floor ersetzt kein door) abgelehnt", r["ok"] is False and "ersetzt kein" in r["reason"], r["reason"])
    a2.send(t="module", op="replace", uid=new_uid, id="doorleaf", cell="wall:120:0:120:0", rid=144)
    r = res(a2, rid=144)
    check("Tuer-Blatt ersetzt Tuer-Rahmen", r["ok"] and r["piece"]["id"] == "doorleaf", str(r.get("reason", "")))

    # --- Statik nach replace: Testliste mit einem Ersatzmodul, das KEINE Wand ist ---
    for c in (a2, b, n):
        c.close()
    time.sleep(0.5)
    stop(hub)
    D2 = Path(tempfile.mkdtemp())
    m2 = json.loads((HERE / "modules.json").read_text())
    m2["modules"]["fakedoor"] = dict(m2["modules"]["door"], place="free", replaces=["wall"])
    (D2 / "mods.json").write_text(json.dumps(m2))
    hub2 = start_hub(D2, D2 / "mods.json")
    s, ws = join("Statiker", pid="cccc3333")
    place(s, "wall", (0.0, 0.0, 0.0), cell="wall:0:0:0:0", rid=1)
    w1 = res(s, rid=1)["piece"]
    place(s, "ceiling", (0.0, 3.0, 0.0), cell="floor:0:12:0:0", rid=2)
    check("Ausgangslage Wand + Decke", res(s, rid=2)["ok"])
    s.send(t="module", op="replace", uid=w1["uid"], id="fakedoor", cell="free:0:0:0:0", rid=3)
    r = res(s, rid=3)
    check("replace, nach dem die Decke schwebt, abgelehnt (Statik danach)", r["ok"] is False and "Statik" in r["reason"], r["reason"])
    s.close()
    stop(hub2)


try:
    run()
finally:
    for p in procs:
        if p.poll() is None:
            p.terminate()
print("ALLES OK" if not fails else "FEHLER: %d" % fails)
sys.exit(1 if fails else 0)
