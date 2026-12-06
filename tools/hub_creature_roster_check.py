#!/usr/bin/env python3
"""T234: Kreaturenliste von Hub und Client weichen ab (gemessen im Spiel: 25 gegen 27). Der Client wendet Hub-Staende ueber den Index an - bei
verschobener Liste trifft er das falsche Tier. Abnahme (Aufruf: hub_creature_roster_check.py [--hub PFAD/hub.py], Gegenprobe: Stand 2919 -> rot):
 1 Hub-Spielstand mit 25 Kreaturen (ein Wolf verletzt), Client bringt 27 (zwei Tiere VOR dem verletzten eingefuegt, wie im Spiel Index 12):
   nach dem Beitritt haben beide Clients 27, je Index gleiche Art/Heimat, HP der 25 bekannten unveraendert (Abweichung 0, der verletzte Wolf behaelt
   seine HP), Hub-Log nennt "25 -> 27".
 2 Pfeil (1 Schaden) auf den neuen Wolf aus 15 m: HP sinkt genau um 1 BEIM GETROFFENEN Tier (Index des Clients); die anderen Tiere bleiben.
   Der Wolf bewegt sich (>= 1 m in 2 s).
 3 Riese (Variante 2, 56 HP): bewegt sich in 2 s >= 1 m, zwei Pfeile -> 54.
 4 Zweiter Client mit 26: Meldung 'andere Kreaturenliste', er bekommt den Hub-Stand (27), Ping <= 0,5 s, Hub laeuft, Liste des Hubs unveraendert.
 5 Treffer-Zuordnung: ein Index-Treffer eines Clients mit der Hub-Liste landet beim Tier, das der Schuetze sieht (roster in der Antwort stimmt mit
   den Eintraegen ueberein: je Index [Art, Heimat])."""
import json
import math
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from hub_test import C, wait_listening

HERE = Path(__file__).resolve().parent.parent
HUB = Path(sys.argv[sys.argv.index("--hub") + 1]) if "--hub" in sys.argv else HERE / "hub.py"
PORT = 18834
CREATE = {"seed": 7, "gen": {"size_m": 1100.0, "resolution": 257, "max_height_m": 110.0, "sea_fraction": 0.4}}
GRID = "1" * (41 * 41)
GRID_R = "1" * (19 * 19)
fails = 0


def check(name, ok, info=""):
    global fails
    print("CHECK %s %s %s" % (name, "OK  " if ok else "FAIL", info))
    fails += 0 if ok else 1


def run(kind, hx, hz, var=None):
    e = {"kind": kind, "hx": float(hx), "hz": float(hz), "x": float(hx), "z": float(hz), "yaw": 0.0, "grid": GRID_R if kind == "runner" else GRID}
    if var is not None:
        e["var"] = var
    return e


def runner(k):
    return run("runner", 100 + 30 * k, 100)


# Hub-Liste (25): 10 Laeufer, Wolf A, Wolf B, Wolf C (verletzt, Index 12), 12 Laeufer
HUBLIST = [runner(k) for k in range(10)] + [run("wolf", 2000, 2000), run("wolf", 2100, 2000), run("wolf", 4000, 4000)] + [runner(k) for k in range(10, 22)]
# Client-Liste (27): vor Wolf C kommen ein neuer Wolf und ein Riese (Variante 2 = 56 HP) hinzu - Index 12 zeigt zwei verschiedene Tiere
CLIENTLIST = HUBLIST[:12] + [run("wolf", 3000, 3000), run("giant", 3100, 3000, var=2)] + HUBLIST[12:]
assert len(HUBLIST) == 25 and len(CLIENTLIST) == 27


class Player:
    def __init__(self, name, pid, x, z, create=False):
        self.c = C("127.0.0.1", PORT)
        m = dict(t="join", name=name, welt="testwelt", passwort="test", pid=pid)
        if create:
            m["create"] = CREATE
        self.c.send(**m)
        self.welcome = self.c.of("welcome")
        self.x, self.z, self.run = x, z, True
        import threading
        threading.Thread(target=self._pos, daemon=True).start()

    def _pos(self):
        while self.run:
            try:
                self.c.send(t="pos", x=self.x, y=5.25, z=self.z, yaw=0.0, pitch=0.0, st="walk", lr=0.0, sh=False)
            except OSError:
                return
            time.sleep(0.1)

    def go(self, x, z):
        self.x, self.z = x, z

    def msgs(self, t, since=0.0):
        with self.c.cv:
            return [(ts, m) for ts, m in self.c.msgs if m.get("t") == t and ts >= since]

    def entry(self, i, since=0.0):
        """Letzter Eintrag von Kreatur i im Strom (full oder Teilmeldung)."""
        last = None
        for ts, m in self.msgs("creatures", since):
            for e in m["list"]:
                if e[0] == i:
                    last = (ts, e)
        return last

    def last_full(self):
        f = [m for ts, m in self.msgs("creatures") if m.get("full")]
        return f[-1] if f else None

    def arrow(self, i, dmg=1.0):
        self.c.send(t="arrow_hit", i=i, dmg=dmg)
        return self.c.of("chit", timeout=2.0, i=i)

    def ping(self):
        t0 = time.time()
        self.c.send(t="ping", ts=t0)
        return (time.time() - t0) if self.c.of("pong", timeout=3.0) else None


D = Path(tempfile.mkdtemp())
env = dict(os.environ, PW_BIND="127.0.0.1", PW_HUB_PORT=str(PORT), PW_DATA=str(D), WORLD_testwelt="test", PW_DODGE="0")


def start_hub(tag):
    p = subprocess.Popen([sys.executable, str(HUB)], env=env, stderr=open(D / ("hub_%s.log" % tag), "a"))
    wait_listening(PORT)
    return p


def stop_hub(p):
    p.send_signal(signal.SIGINT)
    try:
        p.wait(8)
    except subprocess.TimeoutExpired:
        p.kill()


hub = None
try:
    # ---- Vorlauf: Hub fuehrt 25 Kreaturen, Wolf C (Index 12) ist verletzt, dann Neustart (Stand kommt aus save.json) ----
    hub = start_hub("1")
    a = Player("Anna", "aaaa1111", 4015.0, 4000.0, create=True)
    a.c.send(t="world_request", what="time", day=0, hour=22.0)
    time.sleep(0.5)
    a.c.send(t="creature_init", list=HUBLIST)
    a.c.of("creatures", timeout=3.0)
    time.sleep(0.5)
    r = a.arrow(12, 3.0)
    print("INFO Vorlauf: Pfeil 3 auf Wolf C (Index 12 im Hub): %s" % r)
    a.go(9000.0, 9000.0)   # weg, damit nichts mehr hinter ihm herlaeuft
    time.sleep(2.0)
    a.run = False
    time.sleep(0.3)
    a.c.close()
    time.sleep(6.0)   # Speichern abwarten
    stop_hub(hub)
    save = json.loads((D / "testwelt" / "save.json").read_text()) if (D / "testwelt" / "save.json").exists() else None
    if save is None:
        cand = list(D.rglob("save.json"))
        save = json.loads(cand[0].read_text())
    saved = save["hub_segments"]["0_0"]["creatures"]
    hp_saved = {(c.get("kind", ""), c["hx"], c["hz"]): c["hp"] for c in saved}
    print("METRIC Spielstand: %d Kreaturen, Wolf C hp %s" % (len(saved), hp_saved.get(("wolf", 4000.0, 4000.0))))
    check("Vorlauf: Spielstand fuehrt 25, Wolf C verletzt", len(saved) == 25 and hp_saved.get(("wolf", 4000.0, 4000.0), 8) < 8, "%d, hp %s" % (len(saved), hp_saved.get(("wolf", 4000.0, 4000.0))))

    # ---- 1: Hub mit 25 aus dem Stand, Client bringt 27 ----
    hub = start_hub("2")
    a = Player("Anna", "aaaa1111", 3015.0, 3000.0)
    n_welcome = len(a.welcome.get("creatures") or [])
    print("METRIC welcome des Hubs: %d Kreaturen" % n_welcome)
    a.c.send(t="creature_init", list=CLIENTLIST)
    time.sleep(1.0)
    b = Player("Ben", "bbbb2222", 3015.0, 3001.0)
    fa, fb = a.last_full(), None
    fb_list = b.welcome.get("creatures") or []
    na = len(fa["list"]) if fa else 0
    print("METRIC nach Beitritt: Anna %d, Ben (welcome) %d Kreaturen" % (na, len(fb_list)))
    check("Hub-Stand hatte 25 (Ausgangslage)", n_welcome == 25, str(n_welcome))
    check("Nach dem Beitritt haben beide 27", na == 27 and len(fb_list) == 27, "Anna %d, Ben %d" % (na, len(fb_list)))
    log = (D / "hub_2.log").read_text()
    check("Hub-Log nennt 25 -> 27", "25 -> 27" in log, [l for l in log.splitlines() if "Kreaturenliste" in l][:1])
    # je Index gleiche Art/Heimat: Hub-roster gegen Client-Liste
    ro = (fa or {}).get("roster") or b.welcome.get("roster") or []
    bad = [i for i in range(min(len(ro), 27)) if ro[i][0] != CLIENTLIST[i]["kind"] or abs(ro[i][1] - CLIENTLIST[i]["hx"]) > 5 or abs(ro[i][2] - CLIENTLIST[i]["hz"]) > 5]
    check("Je Index gleiche Art und Heimat wie beim Client", len(ro) == 27 and not bad, "roster %d, abweichend %s" % (len(ro), bad))
    # HP der 25 bekannten: je (Art, Heimat) gegen Spielstand
    dev, n_cmp, hurt = 0.0, 0, None
    if fa:
        for e in fa["list"]:
            c = CLIENTLIST[e[0]]
            key = (c["kind"], c["hx"], c["hz"])
            if key in hp_saved:
                n_cmp += 1
                dev = max(dev, abs(e[6] - hp_saved[key]))
                if key == ("wolf", 4000.0, 4000.0):
                    hurt = e[6]
    check("HP der 25 bekannten Tiere erhalten (Abweichung 0), verletzter Wolf behaelt HP", n_cmp == 25 and dev < 0.01 and hurt is not None and hurt < 8,
          "%d verglichen, groesste Abweichung %.2f, Wolf C %s" % (n_cmp, dev, hurt))

    # ---- 2: Pfeil auf den neuen Wolf (Client-Index 12) aus 15 m ----
    before = {e[0]: e[6] for e in fa["list"]} if fa else {}
    e0 = a.entry(12)
    r = a.arrow(12, 1.0)
    time.sleep(2.0)
    e1 = a.entry(12)
    print("METRIC Wolf (Index 12): vorher hp %s, Antwort %s, nachher %s" % (before.get(12), r, e1[1][6] if e1 else None))
    check("Pfeil auf den Wolf: HP sinkt genau um 1 beim getroffenen Tier", r is not None and r.get("ok") and abs(r["hp"] - (before.get(12, 0) - 1.0)) < 0.01 and e1 is not None and min(abs(e1[1][6] - (before.get(12, 0) - 1.0) * f) for f in (1.0, 1.5)) < 0.01,   # T314: im Stand danach x1,5 (zwei Spieler in 40 m)
          "%s -> %s" % (before.get(12), e1[1][6] if e1 else None))
    others = {i: a.entry(i) for i in range(27) if i != 12}
    changed = [i for i, v in others.items() if v and abs(v[1][6] - before.get(i, v[1][6])) > 0.01]
    check("Nur dieses Tier verlor HP", not changed, str(changed))
    # Bewegung: Wolf jagt den Schuetzen
    a.go(3015.0, 3000.0)
    pts = [(ts, e[1], e[2]) for ts, m in a.msgs("creatures") for e in m["list"] if e[0] == 12]
    t_hit = time.time() - 2.0
    after = [p for p in pts if p[0] >= t_hit]
    mv = math.hypot(after[-1][1] - after[0][1], after[-1][2] - after[0][2]) if len(after) >= 2 else 0.0
    path = sum(math.hypot(after[k + 1][1] - after[k][1], after[k + 1][2] - after[k][2]) for k in range(len(after) - 1)) if len(after) >= 2 else 0.0
    check("Wolf bewegt sich (>= 1 m in 2 s)", path >= 1.0, "%.2f m (Meldungen %d)" % (path, len(after)))

    # ---- 3: Riese (Index 13) ----
    a.go(3085.0, 3000.0)
    time.sleep(1.0)
    e0 = a.entry(13)
    t0 = time.time()
    r1 = a.arrow(13, 1.0)
    time.sleep(0.4)
    r2 = a.arrow(13, 1.0)
    time.sleep(2.0)
    pts = [(ts, e[1], e[2]) for ts, m in a.msgs("creatures", t0 - 1.0) for e in m["list"] if e[0] == 13]
    path = sum(math.hypot(pts[k + 1][1] - pts[k][1], pts[k + 1][2] - pts[k][2]) for k in range(len(pts) - 1)) if len(pts) >= 2 else 0.0
    e1 = a.entry(13)
    hp0 = e0[1][6] if e0 else None
    print("METRIC Riese: hp %s -> %s (Antworten %s / %s), Weg %.2f m" % (hp0, e1[1][6] if e1 else None, r1 and r1.get("hp"), r2 and r2.get("hp"), path))
    check("Riese: zwei Pfeile 56 -> 54", hp0 is not None and abs(hp0 - 56.0) < 0.01 and e1 is not None and abs(e1[1][6] - 54.0) < 0.01, "%s -> %s" % (hp0, e1[1][6] if e1 else None))
    check("Riese bewegt sich (>= 1 m in 2 s)", path >= 1.0, "%.2f m" % path)

    # ---- 4: zweiter Client mit 26 ----
    hubn = len(a.last_full()["list"])
    cc = Player("Carl", "cccc3333", 3015.0, 3000.0)
    cc.c.send(t="creature_init", list=CLIENTLIST[:26])
    err = cc.c.of("error", timeout=3.0)
    time.sleep(0.5)
    fc = cc.last_full()
    pg = cc.ping()
    print("METRIC Carl (26): Meldung %s, Stand %s, Ping %s" % (err and err.get("reason"), len(fc["list"]) if fc else None, "%.3f s" % pg if pg else None))
    check("Zweiter Client mit 26: Meldung 'andere Kreaturenliste'", err is not None and "andere Kreaturenliste" in err.get("reason", ""), str(err))
    check("... er bekommt den Hub-Stand (27), der Hub behaelt seine Liste", fc is not None and len(fc["list"]) == 27 and len((a.last_full() or {"list": []})["list"]) == hubn == 27,
          "Carl %s, Anna %s" % (len(fc["list"]) if fc else None, hubn))
    check("Welt laeuft weiter (Ping <= 0,5 s), Hub lebt", pg is not None and pg <= 0.5 and hub.poll() is None, str(pg))
    # ---- 5: Treffer ueber das Roster ----
    rc = (fc or {}).get("roster") or []
    check("Treffer-Zuordnung: Roster je Index [Art, Heimat] stimmt (Index 12 Wolf, 13 Riese, 14 verletzter Wolf C)",
          len(rc) == 27 and rc[12][0] == "wolf" and rc[13][0] == "giant" and rc[14][0] == "wolf" and abs(rc[14][1] - 4000.0) < 1, str(rc[12:15]))
finally:
    if hub is not None and hub.poll() is None:
        stop_hub(hub)
    print("hub_creature_roster_check: %d Fehler" % fails)
    shutil.rmtree(D, ignore_errors=True)
sys.exit(1 if fails else 0)
