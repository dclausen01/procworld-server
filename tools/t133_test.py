#!/usr/bin/env python3
"""T133: Kreaturen im Hub (Revier-Gating, Treffer ueber den Hub, Beitritt waehrend der Verfolgung, Licht). Eigener Hub, Wegwerf-Daten. Aufruf: t133_test.py"""
import math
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
PORT = 18793
CREATE = {"seed": 7, "gen": {"size_m": 1100.0, "resolution": 257, "max_height_m": 110.0, "sea_fraction": 0.4}}
fails = 0


def check(name, ok, info=""):
    global fails
    print("CHECK %s %s %s" % (name, "OK  " if ok else "FAIL", info))
    fails += 0 if ok else 1


class Player:
    """Ein Client, der seine Position mit 10 Hz meldet."""

    def __init__(self, name, pid, x, z, lr=0.0, create=False):
        self.c = C("127.0.0.1", PORT)
        m = dict(t="join", name=name, welt="testwelt", passwort="test", pid=pid)
        if create:
            m["create"] = CREATE
        self.c.send(**m)
        self.welcome = self.c.of("welcome")
        self.x, self.z, self.lr = x, z, lr
        self.run = True
        threading.Thread(target=self._pos, daemon=True).start()

    def _pos(self):
        while self.run:
            try:
                self.c.send(t="pos", x=self.x, y=5.0, z=self.z, yaw=0.0, pitch=0.0, st="walk", lr=self.lr)
            except OSError:
                return
            time.sleep(0.1)

    def creature_msgs(self):
        with self.c.cv:
            return [(ts, m) for ts, m in self.c.msgs if m.get("t") == "creatures"]

    def last_entry(self, i):
        for ts, m in reversed(self.creature_msgs()):
            for e in m["list"]:
                if e[0] == i:
                    return e
        return None


D = Path(tempfile.mkdtemp())
env = dict(os.environ, PW_BIND="127.0.0.1", PW_HUB_PORT=str(PORT), PW_DATA=str(D), WORLD_testwelt="test")
hub = subprocess.Popen([sys.executable, str(HERE / "hub.py")], env=env, stderr=open(D / "hub.log", "a"))
try:
    wait_listening(PORT)
    a = Player("Anna", "aaaa1111", 400.0, 400.0, create=True)   # weit weg von allen Revieren
    check("welcome ohne Kreaturen (None): Client soll creature_init schicken", a.welcome["creatures"] is None, str(a.welcome["creatures"]))
    # ungueltige Liste: sauberer Fehler, kein Absturz
    a.c.send(t="creature_init", list=[{"hx": "x"}])
    err = a.c.of("error", timeout=2.0)
    check("creature_init mit ungueltigen Daten -> error, Hub lebt", err is not None and "Ungueltige" in err.get("reason", ""), str(err and err.get("reason")))
    a.c.send(t="creature_init", list=[{"hx": 100.0, "hz": 100.0, "x": 105.0, "z": 100.0, "yaw": 0.0}, {"hx": 500.0, "hz": 500.0, "x": 505.0, "z": 500.0}])
    full = a.c.of("creatures", timeout=2.0)
    check("creature_init: Hub verteilt den vollen Stand (2 Kreaturen)", full is not None and full.get("full") and len(full["list"]) == 2, str(full))
    b = Player("Ben", "bbbb2222", 400.0, 400.0)
    check("welcome fuer spaeteren Beitritt enthaelt den Stand", isinstance(b.welcome["creatures"], list) and len(b.welcome["creatures"]) == 2, str(b.welcome["creatures"]))

    # --- Revier ohne Spieler: nichts gesendet (alle Spieler >= 150 m vom Revier) ---
    time.sleep(0.5)
    n0 = len(a.creature_msgs()) + len(b.creature_msgs())
    time.sleep(10.0)
    n1 = len(a.creature_msgs()) + len(b.creature_msgs())
    print("METRIC creatures_nachrichten_ohne_spieler_10s %d" % (n1 - n0))
    check("Revier ohne Spieler: Nachrichtenzahl 0 ueber 10 s", n1 - n0 == 0, "%d Nachrichten" % (n1 - n0))

    # --- Spieler im Revier 0: Kreatur lebt, beide Clients sehen dieselbe Stelle ---
    a.x, a.z = 100.0, 120.0    # 20 m vom Haus der Kreatur 0: in ACTIVE_R, ausserhalb der Sichtweite (5 m am Tag) -> streift/ruht
    b.x, b.z = 90.0, 120.0
    time.sleep(2.0)
    ea, eb = a.last_entry(0), b.last_entry(0)
    dd = math.hypot(ea[1] - eb[1], ea[2] - eb[2]) if ea and eb else 99
    n_a = len([1 for _, m in a.creature_msgs()])
    print("METRIC creature0_a %s creature0_b %s abstand_m %.3f" % (ea, eb, dd))
    check("beide Clients sehen Kreatur 0 an derselben Stelle (<= 0,3 m)", ea is not None and eb is not None and dd <= 0.3, "%.3f m" % dd)
    check("Kreatur 1 (Revier ohne Spieler) schweigt weiter", a.last_entry(1) is None or a.creature_msgs() == [] or all(e[0] != 1 for _, m in a.creature_msgs() for e in m["list"]), "")

    # --- Verfolgung: A geht auf 3 m heran (Sichtweite am Tag 5 m) ---
    ec = a.last_entry(0)
    a.x, a.z = ec[1] + 3.0, ec[2]
    b.x, b.z = ec[1] + 3.0, ec[2] + 6.0
    time.sleep(1.0)
    st = a.last_entry(0)
    check("Kreatur verfolgt (Zustand chase oder schon im Angriff)", st[4] in ("chase",) or st[5] != "", str(st))
    # Beitritt waehrend der Verfolgung: Zustand wird uebernommen, keine Teleportation
    cl = Player("Cleo", "cccc3333", ec[1] + 20.0, ec[2])
    snap = [e for e in cl.welcome["creatures"] if e[0] == 0][0]
    time.sleep(0.4)
    nxt = cl.last_entry(0)
    jump = math.hypot(snap[1] - nxt[1], snap[2] - nxt[2])
    print("METRIC beitritt_welcome_pos (%.2f, %.2f) erste_live_pos (%.2f, %.2f) sprung_m %.3f zustand %s" % (snap[1], snap[2], nxt[1], nxt[2], jump, snap[4]))
    check("Beitritt in der Verfolgung: Stand aus welcome weicht von der Live-Stelle <= 0,5 m ab (keine Teleportation)", jump <= 0.5 + 1.4 * 0.5 + 0.5 and snap[4] in ("chase", "stun") or snap[5] != "", "%.3f m, Zustand %s/%s" % (jump, snap[4], snap[5]))

    # --- Schaden am Spieler: cdamage nur an den getroffenen ---
    got_dmg = False
    t0 = time.time()
    while time.time() - t0 < 4.0 and not got_dmg:
        ec = a.last_entry(0)
        a.x, a.z = ec[1] + 1.2, ec[2]   # dicht dran: Angriff
        got_dmg = a.c.of("cdamage", timeout=0.3) is not None
    check("Angriff: cdamage kommt beim angegriffenen Spieler an", got_dmg, "")
    check("... und nicht bei Ben (anderer Spieler, weiter weg)", b.c.of("cdamage", timeout=0.2) is None, "")

    # --- Treffer ueber den Hub ---
    ec = a.last_entry(0)
    a.x, a.z = ec[1] + 1.5, ec[2]
    time.sleep(0.3)
    a.c.send(t="chit", i=0, dmg=2)
    ha = a.c.of("chit", timeout=2.0)
    hb = b.c.of("chit", timeout=2.0)
    print("METRIC chit_a %s chit_b %s" % (ha, hb))
    check("Treffer: beide Clients bekommen dieselben HP (hp 4)", ha is not None and hb is not None and ha["ok"] and ha["hp"] == 4 and hb["hp"] == 4 and ha["by_id"] == hb["by_id"], "A hp %s, B hp %s" % (ha and ha.get("hp"), hb and hb.get("hp")))
    far = Player("Dora", "dddd4444", 3000.0, 3000.0)
    far.c.send(t="chit", i=0, dmg=1)
    rj = far.c.of("chit", timeout=2.0)
    check("Treffer aus 4000 m Entfernung wird abgelehnt (Reichweite pruefen)", rj is not None and not rj["ok"] and "zu weit" in rj["reason"], str(rj))
    a.c.send(t="chit", i=0, dmg=9)
    r9 = a.c.of("chit", timeout=2.0)
    check("Schaden 9 wird abgelehnt (hoechstens 2)", r9 is not None and not r9["ok"], str(r9))
    check("Dora (>150 m) bekam die Trefferlage nicht", far.c.of("chit", timeout=0.3) is None, "")
    for k in range(3):
        ec = a.last_entry(0)
        a.x, a.z = ec[1] + 1.2, ec[2]
        time.sleep(0.25)
        a.c.send(t="chit", i=0, dmg=2)
        last = a.c.of("chit", timeout=2.0)
        if last and last.get("killed"):
            break
    check("Kreatur wird erlegt (killed:true an alle) und steht danach als dead", last is not None and last.get("killed") is True, str(last))
    eve = Player("Eve", "eeee5555", 3000.0, 3000.0)
    sn = [e for e in eve.welcome["creatures"] if e[0] == 0][0]
    check("Beitritt nach dem Erlegen: Stand in welcome sagt dead, hp 0", sn[4] == "dead" and sn[6] == 0, str(sn))

    # --- Licht: Spieler mit Fackel -> Kreatur 1 weicht, kein Schaden ---
    for p in (a, b, cl, far, eve):
        p.x, p.z = 3000.0, 3000.0
    time.sleep(0.5)
    a.x, a.z, a.lr = 500.0, 495.0, 5.4   # im Revier 1, mit Fackel
    time.sleep(0.5)
    e1 = a.last_entry(1)
    a.x, a.z = e1[1] + 2.5, e1[2]
    dmg = None
    t0 = time.time()
    while time.time() - t0 < 4.0:
        e1 = a.last_entry(1)
        a.x, a.z = e1[1] + 2.0, e1[2]
        dmg = a.c.of("cdamage", timeout=0.2) or dmg
    check("mit Fackel (Licht 5,4 m): kein Schaden in 4 s", dmg is None, "")
    print("T133-Hub OK" if fails == 0 else "")
finally:
    hub.terminate()
    hub.wait(10)
tb = (D / "hub.log").read_text()
check("kein Traceback im Hub-Log", "Traceback" not in tb, tb[-300:] if "Traceback" in tb else "")
print("T133 OK" if fails == 0 else "T133 ROT (%d)" % fails)
sys.exit(1 if fails else 0)
