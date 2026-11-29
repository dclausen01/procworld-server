#!/usr/bin/env python3
"""T213: Modul-Identitaet (Segment, uid) im Hub. Aufruf: t213_test.py [--hub PFAD]  (PFAD: anderes Hub-Verzeichnis, z. B. der Stand vor T213 als Gegenprobe)
(1) uid je Segment: in 0_0 und in 1_0 werden dieselben uids 0 und 1 vergeben, ohne Kollision; jeder Satz traegt sein Segment (seg).
(2) Operation traegt ihr Segment: Anna steht in 1_0 und schickt ein Bauen mit seg [0, 0] (Offline-Journal nach dem Wechsel) -> es landet in 0_0, Ben in 0_0
    bekommt es, Anna bekommt die Antwort (mit seg 0_0), in 1_0 kommt nichts dazu.
(3) Abriss mit seg [1, 0], waehrend Anna in 0_0 steht: (1_0, uid 1) ist weg, (0_0, uid 1) bleibt.
(4) Aeltere Clients ohne seg: gilt im Segment des Spielers (wie bisher).
(5) Erneutes Anwenden nach einem Fremdschreiber (T125) bildet uids je (Segment, uid) ab: eine Folgeoperation auf (1_0, u) trifft nicht die neue uid von (0_0, u).
(6) seg_modules.py --check auf dem Stand: 0 falsch einsortiert, 0 doppelt; ein eingepflanzter Fremdsatz wird erkannt (Exit 1), --heal --write legt ihn in sein Segment."""
import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from hub_test import C, wait_listening

ap = argparse.ArgumentParser()
ap.add_argument("--hub", default=str(Path(__file__).resolve().parent.parent))
A = ap.parse_args()
HUB = Path(A.hub)
TOOLS = Path(__file__).resolve().parent
PORT = 18813
CREATE = {"seed": 7, "gen": {"size_m": 1100.0, "resolution": 257, "max_height_m": 110.0, "sea_fraction": 0.4}}
fails = 0


def check(name, ok, info=""):
    global fails
    print("CHECK %s %s %s" % (name, "OK  " if ok else "FAIL", info))
    fails += 0 if ok else 1


def seg_pieces(state, key):
    if key == "0_0":
        return state["builder"]["pieces"]
    return state.get("hub_segments", {}).get(key, {}).get("builder", {}).get("pieces", [])


def place(c, rid, x, z, seg=None, mid="floor"):
    m = dict(t="module", op="place", id=mid, pos=[float(x), 3.0, float(z)], rot=0, cell="free:%d:12:%d:0" % (x * 2, z * 2) if mid != "floor" else "floor:%d:12:%d:0" % (x * 2, z * 2), rid=rid)
    if seg is not None:
        m["seg"] = seg
    c.send(**m)
    return c.of("module", rid=rid, timeout=4.0)


D = Path(tempfile.mkdtemp())
SAVE = D / "testwelt" / "save.json"
env = dict(os.environ, PW_BIND="127.0.0.1", PW_HUB_PORT=str(PORT), PW_DATA=str(D), WORLD_testwelt="test")
hub = subprocess.Popen([sys.executable, str(HUB / "hub.py")], env=env, stderr=open(D / "hub.log", "a"))
try:
    wait_listening(PORT)
    a = C("127.0.0.1", PORT)
    a.send(t="join", name="Anna", welt="testwelt", passwort="test", pid="aaaa1111", create=CREATE)
    a.of("welcome")
    b = C("127.0.0.1", PORT)
    b.send(t="join", name="Ben", welt="testwelt", passwort="test", pid="bbbb2222")
    b.of("welcome")
    # (1) uid je Segment
    r00 = [place(a, 1, 10, 10, [0, 0]), place(a, 2, 14, 10, [0, 0])]
    a.send(t="seg_enter", seg=[1, 0])
    a.of("seg_state", timeout=4.0)
    r10 = [place(a, 3, 10, 10, [1, 0]), place(a, 4, 14, 10, [1, 0])]
    u00 = [r["piece"]["uid"] for r in r00 if r and r.get("ok")]
    u10 = [r["piece"]["uid"] for r in r10 if r and r.get("ok")]
    segs = [r["piece"].get("seg") for r in r00 + r10 if r and r.get("ok")]
    print("INFO (1) uids 0_0 %s, 1_0 %s; seg im Satz %s" % (u00, u10, segs))
    check("(1) uid je Segment: 0_0 und 1_0 vergeben dieselben uids %s, jeder Satz traegt sein Segment" % u00, u00 == [0, 1] and u10 == [0, 1] and segs == ["0_0", "0_0", "1_0", "1_0"], "%s %s" % (u00, u10))
    # (2) Anna in 1_0, Operation aus 0_0
    b.msgs.clear()
    r = place(a, 5, 30, 30, [0, 0])
    bev = b.of("module", op="place", timeout=3.0)
    print("INFO (2) Antwort an Anna: ok %s seg %s uid %s; Ben (0_0) bekommt %s" % (r and r.get("ok"), r and r.get("seg"), r and r.get("piece", {}).get("uid"), bev and bev.get("piece", {}).get("pos")))
    check("(2) Bau mit seg [0, 0] aus 1_0: landet in 0_0 (uid 2), Ben in 0_0 sieht ihn, Anna bekommt die Antwort mit seg 0_0",
          r is not None and r.get("ok") and r.get("seg") == [0, 0] and r["piece"]["uid"] == 2 and bev is not None and bev["piece"]["pos"][0] == 30.0, str(r)[:200])
    # (3) Abriss aus 1_0, waehrend Anna in 0_0 steht
    a.send(t="seg_enter", seg=[0, 0])
    a.of("seg_state", timeout=4.0)
    a.send(t="module", op="remove", uid=1, seg=[1, 0], rid=6)
    rr = a.of("module", rid=6, timeout=4.0)
    bgone = b.of("module", op="remove", timeout=1.5)
    check("(3) Abriss (1_0, uid 1) aus 0_0: bestaetigt mit seg 1_0, Ben in 0_0 bekommt KEIN remove", rr is not None and rr.get("ok") and rr.get("seg") == [1, 0] and bgone is None, str(rr)[:160])
    # (4) aelterer Client ohne seg
    r4 = place(a, 7, 40, 40)
    check("(4) ohne seg: gilt im Segment des Spielers (0_0, uid 3)", r4 is not None and r4.get("ok") and r4.get("seg") == [0, 0] and r4["piece"]["uid"] == 3, str(r4)[:160])
    time.sleep(3.5)   # Stand auf der Platte
    st = json.loads(SAVE.read_text())
    p00 = sorted((p["uid"], p["pos"][0]) for p in seg_pieces(st, "0_0"))
    p10 = sorted((p["uid"], p["pos"][0]) for p in seg_pieces(st, "1_0"))
    print("INFO save.json: 0_0 (uid, x) %s; 1_0 %s" % (p00, p10))
    check("save.json: 0_0 = uids 0,1,2,3 (x 10,14,30,40), 1_0 = uid 0 (x 10); (0_0, uid 1) steht noch", p00 == [(0, 10.0), (1, 14.0), (2, 30.0), (3, 40.0)] and p10 == [(0, 10.0)], "")
    # (5) erneutes Anwenden nach einem Fremdschreiber: (seg, uid)
    # Anna steht fuer jede Operation in deren Segment (so geht es auch mit dem Hub vor T213 - die Gegenprobe prueft nur die Abbildung)
    hb0 = place(a, 8, 60, 60, [0, 0], "beehive")
    u0 = hb0["piece"]["uid"] if hb0 and hb0.get("ok") else -1
    a.send(t="seg_enter", seg=[1, 0])
    a.of("seg_state", timeout=4.0)
    rid, u1 = 20, -1
    while rid < 40:   # 1_0 auf denselben Zaehler wie 0_0 bringen, dann der Bienenkorb mit derselben uid
        rid += 1
        r = place(a, rid, 50 + rid * 4, 10, [1, 0])
        if r is None or not r.get("ok") or r["piece"]["uid"] >= u0 - 1:
            break
    hb1 = place(a, 9, 60, 60, [1, 0], "beehive")
    u1 = hb1["piece"]["uid"] if hb1 and hb1.get("ok") else -1
    a.send(t="module", op="set", uid=u1, wax=0.5, seg=[1, 0], rid=10)
    sw = a.of("module", rid=10, timeout=4.0)
    d = json.loads(SAVE.read_text())   # Fremdschreiber vor der Speicherverzoegerung: Gemeinschaftsmodul mit GENAU uid u0 in 0_0
    d["builder"]["pieces"].append({"uid": u0, "seg": "0_0", "id": "floor", "pos": [90.0, 3.0, 90.0], "rot": 0, "cell": "floor:180:12:180:0"})
    d["builder"]["next_uid"] = max(int(d["builder"]["next_uid"]), u0 + 1)
    SAVE.write_text(json.dumps(d))
    a.of("resync", timeout=8.0)
    time.sleep(0.5)
    st = json.loads(SAVE.read_text())
    bees0 = [(p["uid"], p.get("wax")) for p in seg_pieces(st, "0_0") if p["id"] == "beehive"]
    bees1 = [(p["uid"], p.get("wax")) for p in seg_pieces(st, "1_0") if p["id"] == "beehive"]
    print("INFO (5) Bienenkoerbe vor dem Fremdschreiber: (0_0, %d), (1_0, %d), set wax auf (1_0, %d) ok %s; danach 0_0 %s, 1_0 %s" % (u0, u1, u1, sw and sw.get("ok"), bees0, bees1))
    check("(5) erneutes Anwenden: (0_0, %d) bekommt eine neue uid, wax 0.5 bleibt auf (1_0, %d)" % (u0, u1), u0 == u1 and len(bees0) == 1 and bees0[0][0] != u0 and bees1 == [(u1, 0.5)], "%s %s" % (bees0, bees1))
    a.close()
    b.close()
finally:
    hub.terminate()
    hub.wait(10)

# (6) seg_modules.py --check
def sm(*args):
    r = subprocess.run([sys.executable, str(TOOLS / "seg_modules.py"), *args], capture_output=True, text=True)
    return r.returncode, r.stdout

st = json.loads(SAVE.read_text())
st.setdefault("hub_segments", {}).setdefault("0_0", {})["creatures"] = []   # wie im echten Hub: die Heimat hat auch einen hub_segments-Eintrag
SAVE.write_text(json.dumps(st))
rc, out = sm(str(SAVE), "--check")
last = out.strip().splitlines()[-1] if out.strip() else ""
print("INFO (6) " + last)
check("(6) seg_modules.py --check auf dem Hub-Stand: 0 falsch einsortiert, 0 doppelte (Segment, uid)", rc == 0 and last.startswith("T213: 0 falsch einsortierte Module, 0 doppelte"), last)
st = json.loads(SAVE.read_text())
stray = {"uid": 0, "seg": "1_0", "id": "floor", "pos": [-5.0, 3.0, 7.0], "rot": 0, "cell": "floor:-10:12:14:0"}
st["builder"]["pieces"].append(stray)   # Satz aus 1_0 in der Heimat (uid 0 gibt es dort schon - nur mit Segment unterscheidbar)
SAVE.write_text(json.dumps(st))
rc, out = sm(str(SAVE), "--check")
print("INFO (6) eingepflanzt: " + out.strip().splitlines()[-1])
check("(6) eingepflanzter Satz (seg 1_0, uid 0) in 0_0: erkannt (1 falsch einsortiert, Exit 1)", rc == 1 and "T213: 1 falsch einsortierte" in out and "gehoert nach 1_0" in out, "")
rc, out = sm(str(SAVE), "--heal", "--write")
rc2, out2 = sm(str(SAVE), "--check")
st = json.loads(SAVE.read_text())
moved = [p for p in seg_pieces(st, "1_0") if p["pos"][0] == -5.0]
print("INFO (6) nach --heal: " + out2.strip().splitlines()[-1] + "; in 1_0 als uid %s" % [p["uid"] for p in moved])
check("(6) --heal --write legt ihn in sein Segment (neue uid in 1_0, weil uid 0 dort belegt), danach 0 falsch einsortiert", rc == 0 and rc2 == 0 and len(moved) == 1 and moved[0]["uid"] != 0
      and not any(p["pos"][0] == -5.0 for p in seg_pieces(st, "0_0")), "")
print("ZUSAMMENFASSUNG %d Fehler" % fails)
sys.exit(1 if fails else 0)
