#!/usr/bin/env python3
"""T419: Tierzucht im Hub. Zwei Clients gegen einen eigenen Hub: Zaehmen (nur einer legt das Tier an), Fuettern (Trog-Grenze 8), Ertrag je Spieltag mit Maximum 3,
Einsammeln (zwei Spieler sammeln nicht doppelt: 3 insgesamt, nicht 6), Hunger (nach 4 Tagen ohne Futter nichts mehr), Winter (Wolle weniger), Muell, Neustart.
Die Spielzeit wird ueber world_request gesetzt (allein verbunden: sofort). Aufruf: t419_test.py"""
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from hub_test import C, wait_listening

HERE = Path(__file__).resolve().parent.parent
PORT = 18813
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
    return c, c.of("welcome")


def at(c, x, z):
    c.send(t="pos", x=x, y=5.0, z=z, yaw=0.0, pitch=0.0, st="walk", lr=0.0, sh=False, dw=False)
    time.sleep(0.15)


def set_time(c, day, hour):
    c.send(t="world_request", what="time", day=day, hour=hour)
    c.of("world_result")
    time.sleep(0.1)


def start(D):
    env = dict(os.environ, PW_BIND="127.0.0.1", PW_HUB_PORT=str(PORT), PW_DATA=str(D), WORLD_testwelt="test")
    h = subprocess.Popen([sys.executable, str(HERE / "hub.py")], env=env, stderr=open(D / "hub.log", "a"))
    wait_listening(PORT)
    return h


def place_trough(c, x, z, rid):
    c.send(t="module", op="place", id="trough", pos=[x, 0.0, z], rot=0, cell="trough:%d:0:%d:0" % (round(x * 2), round(z * 2)), rid=rid)
    r = c.of("module", timeout=3.0, rid=rid)
    if r and not r.get("ok"):
        print("INFO Trog abgelehnt:", r.get("reason"))
    return r["piece"]["uid"] if r and r.get("ok") and "piece" in r else None


def sync(c):
    c.send(t="lv_sync")
    return c.of("lv_list", timeout=3.0)


def stock_of(lst, key):
    for e in lst["animals"]:
        if e["key"] == key:
            return e["stock"]
    return None


# Jahreszeiten (Jahr 12 Tage, Jahrestag = Tag + Stunde/24 + 1,5): Sommer Tag mod 12 in 2..4, Winter 8..10. Alle Zeitmarken stehen auf 10 Uhr (eine Stunde nach dem Zaehmen: die
# Echtzeit zwischen Zaehmen und Setzen der Zeit soll keinen Wert knapp verfehlen lassen).
D = Path(tempfile.mkdtemp())
hub = start(D)
try:
    a, wa = join("Anna", "aaaa1111", create=True)
    at(a, 100.0, 100.0)
    set_time(a, 4, 9.0)
    b, wb = join("Bert", "bbbb2222")
    at(b, 101.0, 100.0)
    a.msgs.clear()
    b.msgs.clear()
    # --- Zaehmen: beide wollen dasselbe Tier -> nur einer legt es an
    a.send(t="lv_tame", key="3_1_0", k="hen", x=100.0, z=100.0, pen="10_10")
    b.send(t="lv_tame", key="3_1_0", k="hen", x=100.0, z=100.0, pen="10_10")
    ra, rb = a.of("lv_tamed", timeout=3.0), b.of("lv_tamed", timeout=3.0)
    oks = [bool(r and r.get("ok")) for r in (ra, rb)]
    check("zwei Clients zaehmen dasselbe Tier: genau einer legt es an", sorted(oks) == [False, True], "Anna %s, Bert %s (%s)" % (oks[0], oks[1], (ra if not oks[0] else rb) and (ra if not oks[0] else rb).get("reason")))
    time.sleep(0.2)
    others = [x for x in (a.drain("lv_state") + b.drain("lv_state"))]
    check("der andere Client erfaehrt das Tier (lv_state)", len(others) == 1, str(len(others)))
    # Weitere Tiere: Ziege, Schaf
    a.send(t="lv_tame", key="3_1_1", k="goat", x=100.0, z=100.0, pen="10_10")
    a.send(t="lv_tame", key="3_1_2", k="sheep", x=100.0, z=100.0, pen="10_10")
    a.of("lv_tamed"); a.of("lv_tamed")
    # Muell
    bad = [dict(key="x" * 99, k="hen", x=1.0, z=1.0), dict(key="9_9_9", k="drache", x=1.0, z=1.0), dict(key="9_9_9", k="hen", x="a", z=1.0), dict(key=5, k="hen", x=1.0, z=1.0),
           dict(key="9_9_9", k="hen", x=float("inf"), z=1.0), dict(key="9_9_9", k="hen", x=1e9, z=1.0)]
    rej = 0
    for m in bad:
        a.send(t="lv_tame", **m)
        r = a.of("lv_tamed", timeout=1.0)
        rej += 1 if (r is None or not r.get("ok")) else 0   # ungueltiges JSON (Infinity) beantwortet das Protokoll gar nicht - gebucht darf trotzdem nichts sein
    nbook = len(sync(a)["animals"])
    check("Muell beim Zaehmen wird abgewiesen (6 Faelle), nichts gebucht (weiter nur 3 Tiere)", rej == 6 and nbook == 3, "%d abgewiesen, %d Tiere" % (rej, nbook))
    a.send(t="lv_tame", key="7_7_7", k="hen", x=900.0, z=900.0, pen="")
    rfar = a.of("lv_tamed", timeout=3.0)
    check("Zaehmen weit weg vom Spieler wird abgewiesen", rfar and not rfar.get("ok") and rfar.get("reason") == "zu weit weg", str(rfar and rfar.get("reason")))
    # --- Trog setzen, fuettern: zwei Clients je 8 -> Trog fasst 8
    trough = place_trough(a, 101.0, 101.0, 1)
    check("Trog als Modul im Hub gesetzt", trough is not None, str(trough))
    a.send(t="lv_feed", uid=trough, n=8)
    b.send(t="lv_feed", uid=trough, n=8)
    fa, fb = a.of("lv_trough", timeout=3.0), b.of("lv_trough", timeout=3.0)
    taken = (fa or {}).get("taken", -1) + (fb or {}).get("taken", -1)
    check("zwei Clients fuettern je 8 Korn: der Trog nimmt zusammen 8 (Limit), nicht 16", taken == 8 and max((fa or {}).get("korn", 0), (fb or {}).get("korn", 0)) == 8, "Anna %s, Bert %s" % ((fa or {}).get("taken"), (fb or {}).get("taken")))
    a.send(t="lv_feed", uid=9999, n=1)
    rn = a.of("lv_trough", timeout=3.0)
    check("Korn in einen Trog, den es nicht gibt: abgewiesen, nichts gebucht", rn and not rn.get("ok") and rn.get("taken") == 0, str(rn and rn.get("reason")))
    # --- Ertrag: 1 je Spieltag, Maximum 3
    a.drain("lv_state"); b.drain("lv_state")
    lst = sync(a)
    check("frisch gezaehmt: Bestand 0", all(e["stock"] == 0 for e in lst["animals"]) and len(lst["animals"]) == 3, str([(e["key"], e["stock"]) for e in lst["animals"]]))
    # Spieler b geht, damit Zeit gesetzt werden darf ohne Abstimmung (allein)
    b.close()
    time.sleep(0.3)
    seq = []
    for dd in (1, 2, 3, 4, 5):
        set_time(a, 4 + dd, 10.0)
        seq.append([stock_of(sync(a), k) for k in ("3_1_0", "3_1_1", "3_1_2")])
    check("Ertrag: je Spieltag +1 (Tage 1-3), Maximum 3 (Tage 4-5 bleiben 3); Huhn/Ziege/Schaf gleich (Sommer)", [r[0] for r in seq] == [1, 2, 3, 3, 3] and [r[1] for r in seq] == [1, 2, 3, 3, 3] and [r[2] for r in seq] == [1, 2, 3, 3, 3], str(seq))
    lst = sync(a)
    fed = {e["key"]: e["fed_h"] for e in lst["animals"]}
    check("Futter: aus dem Trog gefressen (8 -> 4 nach 5 Tagen: Mahlzeiten bei 0, 2, 4 Tagen je Tier = 3 Tiere x 3 = 9 Korn, nur 8 da)", lst["trough"].get(str(trough)) == 0, str(lst["trough"]))
    # --- Einsammeln: zwei Spieler sammeln nicht doppelt
    b, wb = join("Bert", "bbbb2222")
    at(b, 101.0, 100.0)
    a.msgs.clear(); b.msgs.clear()
    a.send(t="lv_collect", key="3_1_0")
    b.send(t="lv_collect", key="3_1_0")
    ca, cb = a.of("lv_collected", timeout=3.0), b.of("lv_collected", timeout=3.0)
    got = (ca or {}).get("n", 0) + (cb or {}).get("n", 0)
    check("zwei Clients sammeln dasselbe Huhn: zusammen 3 Eier, nicht 6", got == 3 and {(ca or {}).get("item"), (cb or {}).get("item")} <= {"egg", None}, "Anna %s, Bert %s" % ((ca or {}).get("n"), (cb or {}).get("n")))
    a.send(t="lv_collect", key="nix")
    rx = a.of("lv_collected", timeout=3.0)
    check("Einsammeln bei unbekanntem Tier: abgewiesen", rx and not rx.get("ok"), str(rx and rx.get("reason")))
    # --- Hunger: der Trog ist leer. Nach 4 Spieltagen ohne Futter gibt es keinen Ertrag mehr: abholen, 3 Tage warten -> 0
    b.close(); time.sleep(0.3)
    for k in ("3_1_1", "3_1_2"):
        a.send(t="lv_collect", key=k); a.of("lv_collected")
    set_time(a, 14, 10.0)
    a.send(t="lv_tame", key="4_4_1", k="sheep", x=100.0, z=100.0, pen="10_10")
    a.of("lv_tamed")
    set_time(a, 15, 10.0)
    hen15 = [e for e in sync(a)["animals"] if e["key"] == "3_1_0"][0]
    a.send(t="lv_collect", key="3_1_0")
    c15 = a.of("lv_collected", timeout=3.0)
    set_time(a, 16, 10.0)
    l16 = sync(a)
    set_time(a, 18, 10.0)
    hen18 = [e for e in sync(a)["animals"] if e["key"] == "3_1_0"][0]
    check("Hunger: nach 4 Spieltagen ohne Futter (%.0f h) wird abgeholt, 3 Tage danach 0 Ertrag (Trog leer)" % hen15["starve_h"], hen15["starve_h"] >= 96.0 and hen18["stock"] == 0 and hen18["starve_h"] >= 96.0, "Hunger %.1f h bei Abholung (%s Stueck), 3 Tage danach Bestand %d, Hunger %.1f h" % (hen15["starve_h"], (c15 or {}).get("n"), hen18["stock"], hen18["starve_h"]))
    summer = stock_of(l16, "4_4_1")
    set_time(a, 20, 10.0)
    a.send(t="lv_tame", key="4_4_2", k="sheep", x=100.0, z=100.0, pen="10_10")
    a.of("lv_tamed")
    set_time(a, 22, 10.0)
    winter = stock_of(sync(a), "4_4_2")
    check("Jahreszeit: Wolle im Winter weniger (2 Tage ohne Futter: Sommer 2, Winter 1)", summer == 2 and winter == 1, "Sommer %s, Winter %s" % (summer, winter))
    st_before = sync(a)
    a.close(); time.sleep(0.5)
finally:
    hub.terminate()
    hub.wait(10)
hub = start(D)
try:
    c, wc = join("Cora", "cccc3333")
    at(c, 100.0, 100.0)
    lv = (wc or {}).get("lv")
    check("nach Hub-Neustart: Welcome traegt die 5 Tiere und den Trog", isinstance(lv, list) and len(lv) == 5 and "trough" in wc, "%d Tiere" % (len(lv) if isinstance(lv, list) else -1))
    l3 = sync(c)
    check("nach Hub-Neustart: Tiere und Besitzer (own) bleiben", {e["key"] for e in l3["animals"]} == {"3_1_0", "3_1_1", "3_1_2", "4_4_1", "4_4_2"} and all(e["own"] > 0 for e in l3["animals"]), str([(e["key"], e["own"]) for e in l3["animals"]]))
finally:
    hub.terminate()
    hub.wait(10)
tb = (D / "hub.log").read_text()
check("kein Traceback im Hub-Log", "Traceback" not in tb, tb[-300:] if "Traceback" in tb else "")
print("T419 OK" if fails == 0 else "T419 ROT (%d)" % fails)
sys.exit(1 if fails else 0)
