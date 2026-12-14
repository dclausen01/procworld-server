#!/usr/bin/env python3
"""T443: Der Hub trennt einen Spieler nicht mehr beim ersten Stoss, sondern drosselt (pos verwerfen, anderes kurz puffern) und trennt erst bei anhaltendem Missbrauch
(Schnitt > ABUSE_PER_S ueber ABUSE_WINDOW_S) - mit Meldung an den Client und den Nachrichtenarten im Hub-Log. Eigener Hub, Wegwerf-Daten. Aufruf: hub_drop_check.py"""
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from hub_test import C, wait_listening

HERE = Path(__file__).resolve().parent.parent
PORT = 18815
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


def flood(c, rate, secs, t="pos"):
    """Sendet `rate` Nachrichten je Sekunde fuer `secs` Sekunden (gleichmaessig); gibt die Zahl der gesendeten zurueck, bricht bei getrennter Leitung ab."""
    n = 0
    t0 = time.time()
    while time.time() - t0 < secs:
        due = int((time.time() - t0) * rate)
        while n < due:
            try:
                if t == "pos":
                    c.send(t="pos", x=100.0 + (n % 50) * 0.01, y=5.0, z=100.0, yaw=0.0, pitch=0.0, st="walk", lr=0.0, sh=False, dw=False)
                else:
                    c.send(t=t)
            except OSError:
                return n
            n += 1
        time.sleep(0.005)
    return n


def alive(c):
    try:
        c.send(t="lv_sync")
    except OSError:
        return False   # Leitung vom Hub getrennt
    return c.of("lv_list", timeout=4.0) is not None


def rejected(c):
    r = c.of("reject", timeout=2.0)
    return r["reason"] if r else None


D = Path(tempfile.mkdtemp())
env = dict(os.environ, PW_BIND="127.0.0.1", PW_HUB_PORT=str(PORT), PW_DATA=str(D), WORLD_testwelt="test")
hub = subprocess.Popen([sys.executable, str(HERE / "hub.py")], env=env, stderr=open(D / "hub.log", "a"))
try:
    wait_listening(PORT)
    a, _ = join("Anna", "aaaa1111", create=True)
    b, _ = join("Bert", "bbbb2222")
    # --- Nachweis: 30 pos/s (ueber der Dauergrenze 20/s) -> gedrosselt, Log nennt pos
    n = flood(a, 30, 8)
    time.sleep(0.3)
    log = (D / "hub.log").read_text()
    thr = [l for l in log.splitlines() if "gedrosselt" in l and "Anna" in l]
    check("30 pos/s ueber 8 s: nicht getrennt, Welt bleibt spielbar (lv_sync wird beantwortet)", alive(a), "%d gesendet" % n)
    check("Nachweis: das Log nennt pos als Verursacher der Drosselung (Zaehler je Nachrichtenart)", bool(thr) and "pos " in thr[0], thr[0][-100:] if thr else "keine Drosselzeile")
    # --- 40 pos/s ueber 5 s: nicht getrennt
    n = flood(a, 40, 5)
    time.sleep(0.3)
    check("40 pos/s ueber 5 s: nicht getrennt, Welt bleibt spielbar", alive(a), "%d gesendet" % n)
    # --- kurze Spitze: 100 Nachrichten in einer Sekunde, dann Ruhe
    n = flood(b, 100, 1)
    time.sleep(2.5)
    check("kurze Spitze (100 pos in 1 s): nicht getrennt", alive(b), "%d gesendet" % n)
    # --- andere Nachrichten werden gepuffert, nicht verworfen: 60 lv_sync/s ueber 3 s -> alle beantwortet (langsamer), nicht getrennt; ein anderer Client wird nicht blockiert
    a.msgs.clear()
    n = flood(a, 60, 3, t="lv_sync")
    t0 = time.time()
    ok_b = alive(b)
    dt = time.time() - t0
    time.sleep(0.5)
    got = 0
    end = time.time() + 12
    while got < n and time.time() < end:
        if a.of("lv_list", timeout=0.5):
            got += 1
    check("60 lv_sync/s ueber 3 s: nicht getrennt, nichts verloren (%d von %d beantwortet)" % (got, n), got == n and alive(a), "%d von %d" % (got, n))
    check("der Hub bleibt fuer andere ansprechbar, waehrend Anna flutet (Bert antwortet in %.2f s)" % dt, ok_b and dt < 1.5, "%.2f s" % dt)
    # --- anhaltender Missbrauch: 80 pos/s ueber 12 s -> getrennt mit Meldung, Log nennt pos
    n = flood(a, 80, 12)
    reason = rejected(a)
    time.sleep(0.4)
    log = (D / "hub.log").read_text()
    cut = [l for l in log.splitlines() if "getrennt - Arten" in l and "Anna" in l]
    check("80 pos/s ueber 12 s: getrennt MIT Meldung an den Client (reject nennt pos)", reason is not None and "pos" in reason and "getrennt" in reason, str(reason))
    check("das Log nennt beim Trennen die Nachrichtenarten mit Zaehler (pos)", bool(cut) and "pos " in cut[0], cut[0][-120:] if cut else "keine Zeile")
    check("Bert (nur 100-pos-Spitze) bleibt verbunden und spielbar", alive(b))
finally:
    hub.terminate()
    hub.wait(10)
tb = (D / "hub.log").read_text()
check("kein Traceback im Hub-Log", "Traceback" not in tb, tb[-300:] if "Traceback" in tb else "")
print("HUBDROP OK" if fails == 0 else "HUBDROP ROT (%d)" % fails)
sys.exit(1 if fails else 0)
