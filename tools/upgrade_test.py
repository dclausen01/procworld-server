#!/usr/bin/env python3
"""T325: Veredelungen im Hub.
 A creature_sim direkt: Hieb 5; Nachbrennen +1 nach 2,0 s; Frostsehne 2,5 m/s fuer 3 s; Schild 18 Grad nur mit Panzerplatte; Feuerschild am Drachen.
 B echter Hub, zwei Bots frontal vor dem Glutgeist: Anna mit Feuerschild 0, Ben ohne 2 (cdamage); von der Seite (60 Grad) trifft er auch Anna; chit mit burn.
Gegenprobe: am Stand ohne T325 rot.
Aufruf: upgrade_test.py [--hub PFAD/hub.py]"""
import math
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
HUB = Path(sys.argv[sys.argv.index("--hub") + 1]) if "--hub" in sys.argv else HERE / "hub.py"
sys.path.insert(0, str(HUB.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import creature_sim as cs  # noqa: E402
from hub_test import C, wait_listening  # noqa: E402

PORT = 18867
fails = 0


def check(name, ok, info=""):
    global fails
    print("CHECK %s %s %s" % (name, "OK  " if ok else "FAIL", info), flush=True)
    fails += 0 if ok else 1


def one(kind, **kw):
    s = cs.CreatureSim([dict({"kind": kind, "hx": 0.0, "hz": 0.0, "x": 0.0, "z": 0.0, "yaw": 0.0}, **kw)], seed=1, isle="heimat")
    return s, s.list[0]


def part_a():
    if not hasattr(cs, "BURN_S"):
        check("A Veredelungen im Hub bekannt", False, "unbekannt, MAX_DMG %s" % cs.MAX_DMG)
        return
    s, c = one("giant")
    hp = c.hp
    r = s.hit(0, 5, 1.0, 0.0, pid=1)
    check("A Stahlaxt mit Obsidianschneide: Hieb 5 wird angenommen", r["ok"] and hp - c.hp == 5, str(r.get("reason", hp - c.hp)))
    s, c = one("giant")
    hp = c.hp
    s.hit(0, 2, 1.0, 0.0, pid=1)
    s.ignite(0, 1)
    t_burn, ev_n = None, 0
    for k in range(40):
        _, ev = s.tick(0.1, [], False, [])
        n = sum(1 for e in ev if e[0] == "cburn")
        ev_n += n
        if n and t_burn is None:
            t_burn = (k + 1) * 0.1
    check("A Glutklinge: Treffer 2, nach 2,0 +- 0,1 s noch 1 (genau einmal)", t_burn is not None and abs(t_burn - 2.0) <= 0.1 + 1e-9 and ev_n == 1 and hp - c.hp == 3, "%s s, %d, Schaden %s" % (t_burn, ev_n, hp - c.hp))

    def speed(slow):
        s, c = one("wolf", grid="0" * (cs.GRID_NG * cs.GRID_NG))
        c.grid = None
        if slow:
            s.chill(0)
        out = []
        for _ in range(2):
            x0 = c.x
            for k in range(10):
                c.walk(0.0, cs.W_SPEED * 0.1, [])
                s._effects(c, 0.1, [])
            out.append(round(c.x - x0, 2))
        for _ in range(12):
            s._effects(c, 0.1, [])
        x0 = c.x
        for k in range(10):
            c.walk(0.0, cs.W_SPEED * 0.1, [])
        out.append(round(c.x - x0, 2))
        return out

    a, b = speed(True), speed(False)
    check("A Frostsehne: Wolf 2,5 +- 0,15 m/s fuer 3 s, danach 5,0", abs(a[0] - 2.5) <= 0.15 and abs(a[1] - 2.5) <= 0.15 and abs(a[2] - 5.0) <= 0.15 and abs(b[0] - 5.0) <= 0.15, "%s ohne %s" % (a, b))
    d = math.radians(18.0)
    me = {"x": 0.0, "z": 0.0, "yaw": 0.0, "sh": True, "sl": 0}
    at = (math.sin(d) * 3.0, -math.cos(d) * 3.0)
    check("A Panzerplatte: 18 Grad geblockt, ohne nicht", cs.shield_blocks(dict(me, sp=True), *at) and not cs.shield_blocks(me, *at), "")


D = Path(tempfile.mkdtemp())
run = [True]
GEN = {"size_m": 1100.0, "resolution": 257, "max_height_m": 240.0, "sea_fraction": 0.4}


def joined(name, pid, fire, seed=None):
    c = C("127.0.0.1", PORT)
    m = dict(t="join", name=name, welt="testwelt", passwort="test", pid=pid, seg=[0, 0])
    if seed is not None:
        m["create"] = {"seed": seed, "gen": GEN}
    c.send(**m)
    c.of("welcome")
    c.px, c.pz, c.yaw = 2.5, 0.0, math.pi / 2.0   # Blick nach -X, zum Glutgeist

    def pos():
        while run[0]:
            try:
                c.send(t="pos", x=c.px, y=5.0, z=c.pz, yaw=c.yaw, pitch=0.0, st="walk", lr=0.0, sh=True, sl=0, fs=fire, seg=[0, 0])
            except OSError:
                return
            time.sleep(0.1)

    threading.Thread(target=pos, daemon=True).start()
    return c


def count(c, n, kind):
    with c.cv:
        return sum(1 for _, m in c.msgs[n:] if m.get("t") == kind)


def part_b():
    env = dict(os.environ, PW_BIND="127.0.0.1", PW_HUB_PORT=str(PORT), PW_DATA=str(D), WORLD_testwelt="test")
    hub = subprocess.Popen([sys.executable, str(HUB)], env=env, stderr=open(D / "hub.log", "a"))
    try:
        wait_listening(PORT)
        a = joined("Anna", "aaaa1111", True, seed=1)
        b = joined("Ben", "bbbb2222", False)
        time.sleep(0.5)
        na, nb = len(a.msgs), len(b.msgs)
        a.send(t="creature_init", seg=[0, 0], list=[{"kind": "ember", "hx": 0.0, "hz": 0.0, "x": 0.0, "z": 0.0, "yaw": 0.0}])
        time.sleep(3.0)
        check("B Koop, beide frontal vor dem Glutgeist: Anna (Feuerschild) 0, Ben getroffen", count(a, na, "cdamage") == 0 and count(b, nb, "cdamage") >= 1, "%d / %d" % (count(a, na, "cdamage"), count(b, nb, "cdamage")))
        a.yaw = math.pi / 2.0 + math.radians(60.0)
        time.sleep(0.5)
        na = len(a.msgs)
        time.sleep(5.5)
        check("B von der Seite (60 Grad) trifft er auch mit Feuerschild", count(a, na, "cdamage") >= 1, str(count(a, na, "cdamage")))
        na = len(a.msgs)
        a.send(t="chit", i=0, dmg=2, burn=True)
        time.sleep(3.0)
        with a.cv:
            hits = [m for _, m in a.msgs[na:] if m.get("t") == "chit" and m.get("ok")]
        check("B Glutklinge im Netz: zwei chit, 15 (zu zweit) -> 13 -> 12", [m["hp"] for m in hits] == [13.0, 12.0], str([m.get("hp") for m in hits]))
        check("B Hub ohne Fehler", "Traceback" not in (D / "hub.log").read_text(), "")
    finally:
        run[0] = False
        hub.terminate()
        hub.wait()


part_a()
part_b()
print("ZUSAMMENFASSUNG", fails, "Fehler")
print("T325 " + ("OK" if fails == 0 else "ROT"))
sys.exit(1 if fails else 0)
