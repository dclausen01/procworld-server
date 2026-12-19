#!/usr/bin/env python3
"""T477: PvP im Hub (echter Hub, zwei Testspieler).
 1 Standard aus; Schalten steht im Spieler-Register beider (roster).
 2 Hieb: beide an -> Schaden beim Getroffenen, Treffermarke beim Angreifer; einer aus (beide Richtungen) und beide aus -> nichts.
 3 Gefaelschter Treffer an einen Spieler mit PvP aus wird abgelehnt; Unsinn laesst den Hub laufen.
 4 Abstand, anderes Gebiet, Wand, Fenster: kein Schaden; Pfeil und Explosion ebenso.
 5 Schonzeit 1 s; nach dem Sturz 5 s unverwundbar; Ausschalten beendet sofort.
Gegenprobe: am Stand ohne T477 rot.
Aufruf: pvp_test.py [--hub PFAD/hub.py]"""
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
HUB = Path(sys.argv[sys.argv.index("--hub") + 1]) if "--hub" in sys.argv else HERE / "hub.py"
sys.path.insert(0, str(Path(__file__).resolve().parent))
from hub_test import C, wait_listening  # noqa: E402

PORT = 18877
fails = 0


def check(name, ok, info=""):
    global fails
    print("CHECK %s %s %s" % (name, "OK  " if ok else "FAIL", info), flush=True)
    fails += 0 if ok else 1


D = Path(tempfile.mkdtemp())
env = dict(os.environ, PW_BIND="127.0.0.1", PW_HUB_PORT=str(PORT), PW_DATA=str(D), WORLD_testwelt="test")
hub = subprocess.Popen([sys.executable, str(HUB)], env=env, stderr=open(D / "hub.log", "a"))


def joined(name, pid, create=None):
    c = C("127.0.0.1", PORT)
    m = dict(t="join", name=name, welt="testwelt", passwort="test", pid=pid, seg=[0, 0])
    if create:
        m["create"] = create
    c.send(**m)
    w = c.of("welcome", timeout=5)
    c.id, c.welcome = w["id"], w
    return c


def at(c, x, z, y=0.0, seg=(0, 0)):
    c.send(t="pos", x=x, y=y, z=z, yaw=0.0, seg=list(seg))


def hit(a, b, kind="axe", wait=1.15, **kw):
    """Treffer von a auf b; wait = Abstand zum vorigen (Schonzeit 1 s). Antwort: (Schaden bei b, Antwort an a)."""
    time.sleep(wait)
    with a.cv:   # alte Antworten (z. B. auf den Unsinn) nicht mitzaehlen
        a.msgs = [m for m in a.msgs if m[1].get("t") not in ("pvp_ok", "pvp_no")]
    a.send(t="pvp_hit", to=b.id, kind=kind, **kw)
    dmg = b.of("pvp_dmg", timeout=0.6)
    ans = a.of("pvp_ok", timeout=0.3 if dmg else 0.05) or a.of("pvp_no", timeout=0.3)
    return dmg, ans


def why(r):
    return "Schaden=%s Antwort=%s %s" % (bool(r[0]), r[1] and r[1]["t"], (r[1] or {}).get("reason", ""))


def pvp(c, on):
    c.send(t="pvp", on=on)


try:
    wait_listening(PORT)
    a = joined("Anna", "a1", {"seed": 5, "gen": {"size": 1100}})
    b = joined("Bert", "b1")
    at(a, 0.0, 0.0)
    at(b, 0.0, 2.0)
    check("1 Hub meldet PvP-Faehigkeit und Standard aus", a.welcome.get("pvp") is True and b.welcome["players"][0].get("pvp") is False,
          "welcome.pvp=%s roster=%s" % (a.welcome.get("pvp"), [p.get("pvp") for p in b.welcome["players"]]))

    r = hit(a, b, wait=0.2)
    check("2 beide aus: Hieb ohne Schaden", not r[0], why(r))
    pvp(a, True)
    st = b.of("pvp_state", timeout=2)
    check("1 Schalten sofort im Register des anderen", bool(st) and {p["name"]: p["pvp"] for p in st["players"]} == {"Anna": True, "Bert": False}, str(st and [(p["name"], p["pvp"]) for p in st["players"]]))
    r = hit(a, b)
    check("2 nur Angreifer an: kein Schaden (gefaelschter Treffer an PvP-aus abgelehnt)", not r[0] and bool(r[1]) and r[1]["t"] == "pvp_no", why(r))
    r = hit(b, a, wait=0.1)
    check("2 nur Ziel an: Unbeteiligter teilt nichts aus", not r[0] and bool(r[1]) and r[1]["t"] == "pvp_no", why(r))
    pvp(b, True)
    for kind, kw in (("axe", {}), ("arrow", {}), ("blast", {"x": 0.0, "z": 2.0})):
        r = hit(a, b, kind, **kw)
        check("2 beide an: %s -> Schaden und Treffermarke" % kind, bool(r[0]) and r[0]["by"] == "Anna" and r[1]["t"] == "pvp_ok", why(r))

    r = hit(a, b)
    r2 = hit(a, b, wait=0.5)
    check("5 Schonzeit: zweiter Treffer nach 0,5 s zaehlt nicht", bool(r[0]) and not r2[0], why(r2))

    at(b, 0.0, 4.0)
    r = hit(a, b)
    at(b, 0.0, 4.4)
    r2 = hit(a, b)
    check("4 Hieb-Reichweite: 4,0 m zaehlt, 4,4 m nicht (Grenze 4,1 m)", bool(r[0]) and not r2[0], why(r2))
    at(b, 0.0, 2.0, y=3.5)
    r = hit(a, b)
    check("4 Hieb nicht 3,5 m nach oben", not r[0], why(r))
    at(b, 0.0, 60.0)
    r, r2 = hit(a, b, "arrow"), hit(a, b, "axe", wait=0.5)
    check("4 auf 60 m: Pfeil trifft, Axt nicht", bool(r[0]) and not r2[0], why(r) + " / " + why(r2))
    r = hit(a, b, "blast", x=0.0, z=50.0)
    check("4 Explosion 10 m neben dem Ziel: kein Schaden", not r[0], why(r))
    at(b, 0.0, 2.0, seg=(1, 0))
    r = hit(a, b, "arrow")
    check("4 anderes Gebiet: kein Schaden", not r[0], why(r))
    at(b, 0.0, 2.0)

    for mid, x in (("wall", 40.0), ("window", 60.0)):
        a.send(t="module", op="place", id=mid, pos=[x, 0.0, 41.0], rot=0, cell="wall:%d:0:82:0" % int(2 * x), rid=int(x))
        m = a.of("module", op="place", timeout=3)
        at(a, x, 40.0)
        at(b, x, 42.0)
        r, r2, r3 = hit(a, b), hit(a, b, "arrow", wait=0.6), hit(a, b, "blast", wait=0.6, x=x, z=40.2)
        check("4 %s dazwischen: Axt, Pfeil, Explosion ohne Schaden" % mid, bool(m and m.get("ok")) and not (r[0] or r2[0] or r3[0]), "gesetzt=%s %s" % (m and m.get("ok"), why(r)))
        at(b, x + 2.6, 40.0)
        r = hit(a, b)
        check("4 %s daneben vorbei: Hieb zaehlt wieder" % mid, bool(r[0]), why(r))
    at(a, 0.0, 0.0)
    at(b, 0.0, 2.0)

    for bad in ({"to": "2", "kind": "axe"}, {"to": b.id, "kind": "nuke"}, {"to": 999, "kind": "axe"}, {"to": a.id, "kind": "axe"}, {"to": b.id, "kind": "blast", "x": "a", "z": 1}):
        a.send(t="pvp_hit", **bad)
    check("3 Unsinn: kein Schaden, Hub laeuft", b.of("pvp_dmg", timeout=0.8) is None and a.of("pvp_dmg", timeout=0.1) is None and hub.poll() is None)

    r = hit(a, b)
    down = time.time()
    b.send(t="pvp_down")   # wie im Spiel: direkt nach dem Treffer, noch in der Schonzeit
    check("5 letzter Treffer vor dem Sturz zaehlt", bool(r[0]), why(r))
    r2 = hit(b, a, wait=0.5)   # der Bewusstlose greift an
    r = hit(a, b, wait=0.7)    # ~1,2 s: ausserhalb der 1-s-Schonzeit - nur der Sturzschutz kann ablehnen
    check("5 bewusstlos: nimmt nichts und teilt nichts aus", not r[0] and not r2[0] and (r[1] or {}).get("reason") == "geschuetzt" and (r2[1] or {}).get("reason") == "bewusstlos", why(r) + " / " + why(r2))
    time.sleep(max(down + 4.3 - time.time(), 0.0))
    r = hit(a, b, wait=0.0)   # 4,3 s nach dem Sturz
    time.sleep(max(down + 5.4 - time.time(), 0.0))
    r2 = hit(a, b, wait=0.0)  # 5,4 s
    check("5 nach dem Sturz 2 + 3 s geschuetzt, danach wieder verwundbar", not r[0] and bool(r2[0]), why(r) + " / " + why(r2))

    at(b, 0.0, 2.0)
    pvp(b, False)
    r = hit(a, b)
    check("5 ausgeschaltet: sofort kein Schaden mehr", not r[0] and bool(r[1]) and r[1].get("reason") == "PvP ist nicht bei beiden an", why(r))
    b.close()
    a.close()
finally:
    hub.terminate()
    hub.wait(5)
print("PVP-HUB %s (%d fails)" % ("OK" if fails == 0 else "ROT", fails))
sys.exit(1 if fails else 0)
