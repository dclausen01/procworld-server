#!/usr/bin/env python3
"""T335: Drache im Hub.
 A creature_sim direkt (Takt 0,1 s): Phasen 30/20 s und unter 30 % 20/15 s; Feuerschlag 9 m (8,9 m getroffen, 9,3 m nicht), Strahl 2 m breit;
   Axt im Flug 0, Pfeil trifft; 150 Stahlbogen-Treffer; 2 Spieler 1125; Flucht: bleibt im Revier, Leben bleibt.
 B echter Hub, 1 und 2 Bots: Phasen und Vorwarnung nach der Uhr, 1125 Leben, je Spieler 5 Schuppen, nach Neustart besiegt, anderer Seed lebt.
Gegenprobe: am Stand ohne T335 rot.
Aufruf: dragon_test.py [--hub PFAD/hub.py]"""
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

PORT = 18866
fails = 0
DRAGON = {"kind": "dragon", "hx": 0.0, "hz": 0.0, "x": 0.0, "z": 0.0, "yaw": 0.0}


def check(name, ok, info=""):
    global fails
    print("CHECK %s %s %s" % (name, "OK  " if ok else "FAIL", info), flush=True)
    fails += 0 if ok else 1


def player(pid, x, z=0.0):
    return {"id": pid, "x": x, "z": z}


def fresh(players):
    s = cs.CreatureSim([dict(DRAGON)], seed=1, isle="vulkan")
    s.tick(0.1, players, False, [])
    return s, s.list[0]


def phases(s, c, players, seconds):
    """Laenge der vollstaendigen Phasen (Zustand, Sekunden)."""
    out, last, t0 = [], c.state, None
    for k in range(int(seconds * 10)):
        s.tick(0.1, players, False, [])
        if c.state != last:
            if t0 is not None:
                out.append((last, round((k - t0) / 10.0, 1)))
            t0, last = k, c.state
    return out


def part_a():
    p = [player(1, 7.0)]
    s, c = fresh(p)
    if not getattr(c, "dragon", False):
        check("A Drache im Hub bekannt", False, "Art unbekannt: %s Leben %s" % (c.kind() or "-", c.hp))
        return
    check("A allein 750 Leben (ohne Vulkan-Faktor)", c.hp == 750, str(c.hp))
    ph = phases(s, c, p, 130)
    check("A Phasen Boden 30 +- 1 s / Flug 20 +- 1 s", len(ph) >= 3 and all(abs(d - (20 if st == "fly" else 30)) <= 1 for st, d in ph), str(ph))
    s, c = fresh(p)
    c.hp = 200.0
    ph = phases(s, c, p, 90)
    check("A unter 30 %: 20 +- 1 s / 15 +- 1 s", len(ph) >= 3 and all(abs(d - (15 if st == "fly" else 20)) <= 1 for st, d in ph), str(ph))
    # Feuerschlag
    p = [player(1, 7.0), player(2, 8.9), player(3, 9.3), player(4, 0.0, -9.3)]
    s, c = fresh(p)
    t_w, t_f, got = None, None, set()
    for k in range(100):
        _, ev = s.tick(0.1, p, False, [])
        if t_w is None and c.atk == "windup":
            t_w = k
        hit = {e[2] for e in ev if e[0] == "cdamage"}
        if hit:
            t_f, got = k, hit
            break
    check("A Feuerschlag: Vorwarnung 1,8 +- 0,1 s, 7 und 8,9 m getroffen, 9,3 m nicht", t_w is not None and t_f is not None and abs((t_f - t_w) / 10.0 - 1.8) <= 0.1 + 1e-9 and got == {1, 2},
          "Warnung %s s, getroffen %s" % ((t_f - t_w) / 10.0 if t_f is not None and t_w is not None else None, sorted(got)))
    # Strahl im Flug
    p = [player(1, 12.0)]
    s, c = fresh(p)
    t_w, got = None, None
    for k in range(600):
        others = list(p)
        if t_w is not None:
            ax, az, bx, bz = c.beam
            n = ((bx - ax) ** 2 + (bz - az) ** 2) ** 0.5
            mx, mz, px, pz = (ax + bx) / 2, (az + bz) / 2, -(bz - az) / n, (bx - ax) / n
            others = [player(1, mx + px * 0.8, mz + pz * 0.8), player(2, mx + px * 1.3, mz + pz * 1.3)]
        _, ev = s.tick(0.1, others, False, [])
        if c.state == "fly" and t_w is None and c.atk == "windup":
            t_w = k
        if t_w is not None and any(e[0] == "cdamage" for e in ev):
            got = ({e[2] for e in ev if e[0] == "cdamage"}, (k - t_w) / 10.0, ((c.beam[2] - c.beam[0]) ** 2 + (c.beam[3] - c.beam[1]) ** 2) ** 0.5)
            break
    check("A Feuerstrahl: 15 m lang, Vorwarnung 1,5 s, 0,8 m daneben getroffen, 1,3 m nicht", got is not None and got[0] == {1} and abs(got[1] - 1.5) <= 0.1 + 1e-9 and abs(got[2] - 15) < 0.01, str(got))
    hp = c.hp
    r1 = s.hit(0, 4, c.x, c.z, pid=1)
    r2 = s.arrow_hit(0, 5.0, c.x, c.z, pid=1)
    check("A in der Luft (%.0f m): Axt 0, Pfeil trifft" % c.alt, c.state == "fly" and not r1["ok"] and r2["ok"] and c.hp == hp - 5, "%s / %s -> %s" % (r1.get("reason"), hp, c.hp))
    # Balance
    p = [player(1, 7.0)]
    s, c = fresh(p)
    n, st = 0, set()
    while c.state != "dead" and n < 400:
        r = s.arrow_hit(0, 5.0, 20.0, 0.0, pid=1)
        n += 1
        st.add(c.state)
    check("A allein mit Stahlbogen (5 Schaden): 150 +- 5 Treffer, keine Betaeubung", abs(n - 150) <= 5 and "stun" not in st and r["killed"], "%d Treffer" % n)
    for k in range(20000):
        s.tick(0.1, p, False, []) if k < 100 else None
    check("A besiegt bleibt besiegt (auch nach der Wiederkehrzeit)", s.tick(100000.0, p, False, []) is not None and c.state == "dead", c.state)
    s2 = cs.CreatureSim(cs.CreatureSim.parse(s.to_saved()), seed=1, isle="vulkan")
    s2.tick(100000.0, p, False, [])
    check("A aus dem gespeicherten Stand weiter besiegt", s2.list[0].state == "dead", s2.list[0].state)
    p2 = [player(1, 7.0), player(2, -7.0)]
    s, c = fresh(p2)
    s.tick(0.1, p2, False, [])
    check("A zwei Spieler: 1125 Leben", c.hp == 1125, str(c.hp))
    # Flucht
    p = [player(1, 7.0)]
    s, c = fresh(p)
    s.arrow_hit(0, 5.0, 7.0, 0.0, pid=1)
    far = 0.0
    for k in range(600):
        d = 7.0 + k * 0.8   # Boot: 8 m/s
        s.tick(0.1, [player(1, d)], False, [])
        far = max(far, (c.x ** 2 + c.z ** 2) ** 0.5)
    check("A Flucht: hoechstens 60 m vom Krater, zurueck in Ruhe, Leben bleibt 745", far <= 60.0 + 1e-6 and c.state == "rest" and (c.x ** 2 + c.z ** 2) ** 0.5 < 1 and c.hp == 745 and c.alt == 0, "weitest %.1f m, %s, %.1f" % (far, c.state, c.hp))


D = Path(tempfile.mkdtemp())
ENV = dict(os.environ, PW_BIND="127.0.0.1", PW_HUB_PORT=str(PORT), PW_DATA=str(D), WORLD_testwelt="test", WORLD_zweite="test")
run = [True]
GEN = {"size_m": 1100.0, "resolution": 257, "max_height_m": 240.0, "sea_fraction": 0.4}


def joined(name, pid, x, welt="testwelt", seed=None):
    c = C("127.0.0.1", PORT)
    m = dict(t="join", name=name, welt=welt, passwort="test", pid=pid, seg=[0, 0])
    if seed is not None:
        m["create"] = {"seed": seed, "gen": GEN}
    c.send(**m)
    w = c.of("welcome")
    c.me = (w if isinstance(w, dict) else w[1]).get("id")
    c.stop = False
    c.px, c.pz = x, 0.0

    def pos():
        while run[0] and not c.stop:
            try:
                c.send(t="pos", x=c.px, y=200.0, z=c.pz, yaw=0.0, pitch=0.0, st="walk", lr=0.0, sh=False, seg=[0, 0])
            except OSError:
                return
            time.sleep(0.1)

    threading.Thread(target=pos, daemon=True).start()
    return c


def msgs(c, n, kind):
    with c.cv:
        return [(t, m) for t, m in c.msgs[n:] if m.get("t") == kind]


def rows(c, n=0):
    return [(t, r) for t, m in msgs(c, n, "creatures") for r in m["list"] if r[0] == 0]


def part_b():
    hub = subprocess.Popen([sys.executable, str(HUB)], env=ENV, stderr=open(D / "hub.log", "a"))
    try:
        wait_listening(PORT)
        a = joined("Anna", "aaaa1111", 7.0, seed=1)
        a.send(t="creature_init", seg=[0, 0], list=[dict(DRAGON)])
        time.sleep(66)
        r = rows(a)
        changes = [(t, x[4]) for (t, x), (_, y) in zip(r[1:], r) if x[4] != y[4]]
        durs = [(changes[k][1], round(changes[k + 1][0] - changes[k][0], 1)) for k in range(len(changes) - 1)]
        if changes and r:
            durs.insert(0, (r[0][1][4], round(changes[0][0] - r[0][0], 1)))
        durs = [d for d in durs if d[0] != "rest"]
        check("B echter Hub: Boden 30 +- 1 s, Flug 20 +- 1 s", len(durs) >= 2 and durs[0][0] == "chase" and abs(durs[0][1] - 30) <= 1 and durs[1][0] == "fly" and abs(durs[1][1] - 20) <= 1, str(durs[:3]))
        wind = next((t for (t, x), (_, y) in zip(r[1:], r) if x[5] == "windup" and y[5] != "windup" and x[4] == "chase"), None)
        dmg = next((t for t, m in msgs(a, 0, "cdamage") if wind is not None and t > wind), None)
        check("B Feuerschlag nach 1,8 +- 0,1 s", wind is not None and dmg is not None and abs(dmg - wind - 1.8) <= 0.1 + 0.05, "%.2f s" % (dmg - wind) if dmg and wind else "-")
        check("B Strahl kommt in der Flugphase mit (Hoehe und Enden)", any(x[4] == "fly" and len(x) == 12 and x[7] > 13 and x[5] == "windup" for _, x in r), "")
        b = joined("Ben", "bbbb2222", -7.0)
        time.sleep(1.5)
        last = rows(b)
        hp = last[-1][1][6] if last else None
        check("B zweiter Spieler: 1125 Leben", hp == 1125, str(hp))
        na, nb = len(a.msgs), len(b.msgs)
        for k in range(225):
            (a if k % 2 == 0 else b).send(t="arrow_hit", i=0, dmg=5.0)
            time.sleep(0.02)
        time.sleep(2.0)
        chits = [m for _, m in msgs(a, na, "chit") if m.get("ok")]
        dead = [m for m in chits if m.get("killed")]
        check("B zu zweit nach 225 Treffern besiegt (nicht vorher)", len(dead) == 1 and dead[0]["hp"] == 0, "%d Treffer gemeldet, %d tot" % (len(chits), len(dead)))
        got = []
        for c, pid in ((a, 1), (b, 2)):
            if not dead:
                break
            c.px, c.pz = dead[0]["x"], dead[0]["z"]   # hingehen und aufheben
            time.sleep(0.5)
            n = len(c.msgs)
            c.send(t="loot_take", id=dead[0].get("loot_for", {}).get(str(c.me), ""))
            time.sleep(0.5)
            got += [(m.get("item"), m.get("n")) for _, m in msgs(c, n, "loot") if m.get("ok")]
        check("B je Spieler 5 Drachenschuppen", got == [("dragon_scale", 5)] * 2, str(got))
        time.sleep(4)
        a.stop = b.stop = True
        hub.terminate()
        hub.wait()
        hub = subprocess.Popen([sys.executable, str(HUB)], env=ENV, stderr=open(D / "hub.log", "a"))
        wait_listening(PORT)
        a = joined("Anna", "aaaa1111", 7.0)
        a.send(t="creature_init", seg=[0, 0], list=[dict(DRAGON)])
        time.sleep(3)
        full = [x for _, m in msgs(a, 0, "creatures") if m.get("full") for x in m["list"]]
        check("B nach Neustart des Hubs bleibt er besiegt", bool(full) and full[-1][4] == "dead" and not msgs(a, 0, "cdamage"), str(full[-1][4:7] if full else None))
        o = joined("Olga", "cccc3333", 7.0, welt="zweite", seed=2)
        o.send(t="creature_init", seg=[0, 0], list=[dict(DRAGON)])
        time.sleep(3)
        r = rows(o)
        check("B andere Welt (anderer Seed): der Drache lebt", bool(r) and r[-1][1][4] == "chase" and r[-1][1][6] == 750, str(r[-1][1][4:7] if r else None))
        check("B Hub ohne Fehler", "Traceback" not in (D / "hub.log").read_text(), "")
    finally:
        run[0] = False
        hub.terminate()
        hub.wait()


part_a()
part_b()
print("ZUSAMMENFASSUNG", fails, "Fehler")
print("T335 " + ("OK" if fails == 0 else "ROT"))
sys.exit(1 if fails else 0)
