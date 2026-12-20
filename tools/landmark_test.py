#!/usr/bin/env python3
"""T323: Leuchttuerme im Hub. Anna baut auf Insel (1, 0): Ben (Heimat) erfaehrt es, Cleo beim Beitritt; Ben sieht das Modul beim Wechsel an
derselben Stelle; der Aussichtsturm zaehlt nicht als Licht; Abriss nimmt es zurueck. Gegenprobe: am Stand ohne T323 rot.
Aufruf: landmark_test.py [--hub PFAD/hub.py]"""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
HUB = Path(sys.argv[sys.argv.index("--hub") + 1]) if "--hub" in sys.argv else HERE / "hub.py"
sys.path.insert(0, str(Path(__file__).resolve().parent))
from hub_test import C, wait_listening  # noqa: E402

PORT = 18873
GEN = {"size_m": 1100.0, "resolution": 257, "max_height_m": 240.0, "sea_fraction": 0.4}
D = Path(tempfile.mkdtemp())
fails = 0


def check(name, ok, info=""):
    global fails
    print("CHECK %s %s %s" % (name, "OK  " if ok else "FAIL", info), flush=True)
    fails += 0 if ok else 1


def join(name, pid, seg, create=False):
    c = C("127.0.0.1", PORT)
    c.send(t="join", name=name, pid=pid, seg=seg, welt="testwelt", passwort="test", **({"create": {"seed": 1, "gen": GEN}} if create else {}))
    return c, c.of("welcome", 5.0) or {}


env = dict(os.environ, PW_BIND="127.0.0.1", PW_HUB_PORT=str(PORT), PW_DATA=str(D), WORLD_testwelt="test")
hub = subprocess.Popen([sys.executable, str(HUB)], env=env, stderr=open(D / "hub.log", "a"))
try:
    wait_listening(PORT)
    a, wa = join("Anna", "aaaa1111", [1, 0], True)
    b, wb = join("Ben", "bbbb2222", [0, 0])
    check("anfangs keine Lichter", wb.get("lights") == [], str(wb.get("lights")))
    a.send(t="module", op="place", id="lookout", pos=[40.0, 5.0, 40.0], rot=0, rid=1, seg=[1, 0])
    a.of("module", 5.0)
    check("Aussichtsturm ist kein Licht", b.of("lights", 1.0) is None)
    a.send(t="module", op="place", id="lighthouse", pos=[12.0, 5.0, -7.0], rot=1, rid=2, seg=[1, 0])
    r = a.of("module", 5.0) or {}
    m = b.of("lights", 3.0) or {}
    check("Ben auf der Heimat erfaehrt das Licht", m.get("list") == [[1, 0, 12.0, 5.0, -7.0]], str(m.get("list")) + " " + str(r.get("reason", "")))
    c, wc = join("Cleo", "cccc3333", [0, 0])
    check("Cleo hat es beim Beitritt", wc.get("lights") == [[1, 0, 12.0, 5.0, -7.0]], str(wc.get("lights")))
    b.send(t="seg_enter", seg=[1, 0])
    st = b.of("seg_state", 5.0) or {}
    got = [p for p in st.get("modules", []) if p["id"] == "lighthouse"]
    check("zweiter Client sieht das Bauwerk im Segment, Abweichung 0", len(got) == 1 and got[0]["pos"] == [12.0, 5.0, -7.0] and got[0]["rot"] == 1, str(got))
    if r.get("piece"):
        a.send(t="module", op="remove", uid=r["piece"]["uid"], rid=3, seg=[1, 0])
    m = c.of("lights", 3.0) or {}
    check("Abriss: Liste wieder leer", m.get("list") == [], str(m.get("list")))
    check("Hub ohne Fehler", "Traceback" not in (D / "hub.log").read_text())
finally:
    hub.terminate()
    hub.wait()
print("ZUSAMMENFASSUNG", fails, "Fehler")
print("T323 " + ("OK" if fails == 0 else "ROT"))
sys.exit(1 if fails else 0)
