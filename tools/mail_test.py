#!/usr/bin/env python3
"""T485: Briefmoewe ueber den Hub. Gegenprobe: Stand master (ohne "mail") rot. Aufruf: mail_test.py [--hub PFAD/hub.py]"""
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

PORT = 18871
GEN = {"size_m": 1100.0, "resolution": 257, "max_height_m": 240.0, "sea_fraction": 0.4}
fails = 0


def check(name, ok, info=""):
    global fails
    print("CHECK %s %s %s" % (name, "OK  " if ok else "FAIL", info), flush=True)
    fails += 0 if ok else 1


D = Path(tempfile.mkdtemp())


def join(name, pid, create=False):
    c = C("127.0.0.1", PORT)
    c.send(t="join", name=name, pid=pid, welt="testwelt", passwort="test", **({"create": {"seed": 1, "gen": GEN}} if create else {}))
    return c, c.of("welcome", 5.0)


env = dict(os.environ, PW_BIND="127.0.0.1", PW_HUB_PORT=str(PORT), PW_DATA=str(D), WORLD_testwelt="test")
hub = subprocess.Popen([sys.executable, str(HUB)], env=env, stderr=open(D / "hub.log", "a"))
try:
    wait_listening(PORT)
    a, wa = join("Anna", "aaaa1111", True)
    a.send(t="mail", text="Hallo?")
    m = a.of("mail_no", 3.0)
    check("Allein: kein Mitspieler", bool(m) and m.get("reason") == "alone", str(m))
    b, wb = join("Ben", "bbbb2222")
    cc, wc = join("Cara", "cccc3333")
    check("Beitritt dreier", bool(wa) and bool(wb) and bool(wc))
    a.send(t="mail", text="x" * 61)
    m = a.of("mail_no", 3.0)
    check("61 Zeichen abgelehnt", bool(m) and m.get("reason") == "long", str(m))
    text = "Komm zum Hafen - genau 60 Zeichen mit Ae oe ss: ".ljust(60, "y")
    t0 = time.monotonic()
    a.send(t="mail", text=text)
    got = b.of("mail", 5.0)
    check("Brief beim Naechsten (< 5 s), Text woertlich, Absender", bool(got) and len(text) == 60 and got.get("text") == text and got.get("name") == "Anna" and got.get("from") == wa["id"] and time.monotonic() - t0 < 5.0, str(got))
    ok = a.of("mail_sent", 3.0)
    check("Absender erfaehrt den Empfaenger", bool(ok) and ok.get("to") == wb["id"] and ok.get("name") == "Ben", str(ok))
    check("Dritter bekommt nichts", cc.of("mail", 1.0) is None)
    a.send(t="mail", text="zweiter")
    m = a.of("mail_no", 3.0)
    check("Zweiter Brief in 60 s abgelehnt", bool(m) and m.get("reason") == "wait" and 50 <= m.get("secs", 0) <= 60, str(m))
    check("und nicht zugestellt", b.of("mail", 1.0) is None)
    cc.send(t="mail", text="von Cara")
    got = a.of("mail", 3.0)
    check("Nach dem letzten kommt wieder der erste (Kreis); Sperre gilt je Spieler", bool(got) and got.get("name") == "Cara", str(got))
    b.send(t="mail", text="zurueck", to=wa["id"])
    got = a.of("mail", 3.0)
    check("Antwort geht an den genannten Empfaenger", bool(got) and got.get("name") == "Ben" and cc.of("mail", 1.0) is None, str(got))
    a.close() if hasattr(a, "close") else a.s.close()
    time.sleep(0.5)
    a2, _ = join("Anna", "aaaa1111")
    a2.send(t="mail", text="nach Neuverbinden")
    m = a2.of("mail_no", 3.0)
    check("Neu verbinden hebt die Sperre nicht auf", bool(m) and m.get("reason") == "wait", str(m))
    check("Hub ohne Fehler", "Traceback" not in (D / "hub.log").read_text())
finally:
    hub.terminate()
    hub.wait()
print("ZUSAMMENFASSUNG", fails, "Fehler")
print("T485 " + ("OK" if fails == 0 else "ROT"))
sys.exit(1 if fails else 0)
