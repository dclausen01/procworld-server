#!/usr/bin/env python3
"""T485/T500: Briefmoewe ueber den Hub: Empfaenger mit Kasten, 250 Zeichen, Briefe ueberstehen Hub-Neustart. Gegenprobe: Hub vor T500 rot.
Aufruf: mail_test.py [--hub PFAD/hub.py]"""
import json
import os
import signal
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
ANNA, BEN, CARA, DORA = "Anna#aaaa1111", "Ben#bbbb2222", "Cara#cccc3333", "Dora#dddd4444"
fails = 0


def check(name, ok, info=""):
    global fails
    print("CHECK %s %s %s" % (name, "OK  " if ok else "FAIL", info), flush=True)
    fails += 0 if ok else 1


D = Path(tempfile.mkdtemp())


def start():
    env = dict(os.environ, PW_BIND="127.0.0.1", PW_HUB_PORT=str(PORT), PW_DATA=str(D), WORLD_testwelt="test")
    p = subprocess.Popen([sys.executable, str(HUB)], env=env, stderr=open(D / "hub.log", "a"))
    wait_listening(PORT)
    return p


def stop(p):
    p.send_signal(signal.SIGTERM)
    p.wait(15)


def join(by, create=False):
    name, pid = by.split("#")
    c = C("127.0.0.1", PORT)
    c.send(t="join", name=name, pid=pid, welt="testwelt", passwort="test", **({"create": {"seed": 1, "gen": GEN}} if create else {}))
    return c, c.of("welcome", 5.0) or {}


def box(c, by, x, seg=None):
    c.send(t="module", op="place", id="mailbox", pos=[x, 5.0, 0.0], rot=0, rid=1, **({"seg": seg} if seg else {}))
    m = c.of("module", 3.0, ok=True, op="place", rid=1, by=by) or {}
    return (m.get("piece") or {}).get("uid")


def names(lst):
    return [b.get("name") for b in (lst or [])]


def saved():
    f = next(D.rglob("save.json"), None)
    return json.loads(f.read_text(encoding="utf-8")) if f else {}


hub = start()
try:
    a, wa = join(ANNA, True)
    b, wb = join(BEN)
    cc, wc = join(CARA)
    check("Beitritt dreier, noch keine Kaesten", bool(wc) and wc.get("mailboxes") == [], str(wc.get("mailboxes")))
    a.send(t="mail", text="Hallo?", to=BEN)
    m = a.of("mail_no", 2.0)
    check("Ben hat keinen Kasten: abgelehnt", bool(m) and m.get("reason") == "none", str(m))
    box(a, ANNA, 1.0)
    ub = box(b, BEN, 11.0, [1, 0])
    time.sleep(0.3)
    lst = None
    while (m := cc.of("mailboxes", 0.5)) is not None:
        lst = m["list"]
    check("Liste an alle: Anna und Ben (Ben auf einer anderen Insel), Cara nicht", names(lst) == ["Anna", "Ben"], str(lst))
    a.send(t="mail", text="x" * 251, to=BEN)
    m = a.of("mail_no", 2.0)
    check("251 Zeichen abgelehnt", bool(m) and m.get("reason") == "long", str(m))
    a.send(t="mail", text="an mich", to=ANNA)
    m = a.of("mail_no", 2.0)
    check("Brief an sich selbst abgelehnt", bool(m) and m.get("reason") == "self", str(m))
    text = "Grüße vom Hügel: Öl, Äpfel & „Brot“ – 5 €! ".ljust(249, "ß") + "?"
    t0 = time.monotonic()
    a.send(t="mail", text=text, to=BEN)
    got = b.of("mail", 5.0) or {}
    check("250 Zeichen mit Umlauten kommen woertlich an (< 5 s), Ablehnungen kosten keine Sperre",
          len(text) == 250 and got.get("text") == text and got.get("name") == "Anna" and got.get("by") == ANNA and time.monotonic() - t0 < 5.0, str(got)[:120])
    ok = a.of("mail_sent", 3.0) or {}
    check("Absender erfaehrt den Empfaenger", ok.get("name") == "Ben" and ok.get("to") == BEN, str(ok))
    check("Dritte bekommt nichts", cc.of("mail", 1.0) is None)
    a.send(t="mail", text="zweiter", to=BEN)
    m = a.of("mail_no", 2.0)
    check("Zweiter Brief in 60 s abgelehnt und nicht zugestellt", bool(m) and m.get("reason") == "wait" and 50 <= m.get("secs", 0) <= 60 and b.of("mail", 1.0) is None, str(m))
    b.send(t="mail_got", id=got.get("id"))
    cc.send(t="mail_got", id="gibtsnicht")
    time.sleep(3.0)
    check("Bestaetigter Brief ist aus dem Weltstand weg", not saved().get("mail"), str(saved().get("mail"))[:120])

    # --- Ben ist weg: Brief wartet, uebersteht den Neustart
    b.close()
    time.sleep(0.5)
    cc.send(t="mail", text="Zeile 1\nZeile\t2\x07", to=BEN)
    ok = cc.of("mail_sent", 3.0) or {}
    check("Ben offline: angenommen", ok.get("name") == "Ben", str(ok))
    stop(hub)
    on_disk = saved().get("mail", {}).get(BEN, [])
    check("Brief liegt in save.json", len(on_disk) == 1, str(on_disk))
    hub = start()
    b, wb = join(BEN)
    got = b.of("mail", 5.0) or {}
    check("nach Neustart und Beitritt woertlich da (Umbruch und Tab werden Leerzeichen, Steuerzeichen weg)", got.get("text") == "Zeile 1 Zeile 2" and got.get("name") == "Cara", str(got))
    check("und nur einmal", b.of("mail", 1.0) is None)
    check("Empfaengerliste steht nach dem Neustart im welcome", names(wb.get("mailboxes")) == ["Anna", "Ben"], str(wb.get("mailboxes")))
    b.close()   # nicht bestaetigt (Absturz beim Laden)
    time.sleep(0.5)
    b, wb = join(BEN)
    again = b.of("mail", 5.0) or {}
    check("Grenzfall: ohne Bestaetigung kommt derselbe Brief wieder (Absturz beim Laden verliert nichts)", bool(got) and again.get("id") == got.get("id"), str(again))
    b.send(t="mail_got", id=again.get("id"))
    time.sleep(0.3)
    b.close()
    time.sleep(0.5)
    b, wb = join(BEN)
    check("nach der Bestaetigung nicht mehr", b.of("mail", 1.5) is None)
    b.close()
    time.sleep(0.5)

    # --- voller Kasten: 20 Briefe von 20 Absendern (Sperre je Absender), der 21. wird abgelehnt
    last = None
    sent = 0
    for i in range(21):
        s, _ = join("S%02d#%08d" % (i, i))
        s.send(t="mail", text="Brief %02d" % i, to=BEN)
        end = time.monotonic() + 3.0
        while time.monotonic() < end:
            if s.of("mail_sent", 0.05):
                sent += 1
                break
            last = s.of("mail_no", 0.05)
            if last:
                break
        s.close()
    check("20 Briefe passen, der 21. wird abgelehnt (Kasten voll, mit Namen)", sent == 20 and bool(last) and last.get("reason") == "full" and last.get("name") == "Ben", "%d, %s" % (sent, last))
    seen = []
    counts = []
    for r in range(5):
        b, wb = join(BEN)
        n = 0
        while (m := b.of("mail", 1.0)) is not None:
            seen.append(m["text"])
            b.send(t="mail_got", id=m["id"])
            n += 1
        counts.append(n)
        time.sleep(0.2)
        b.close()
        time.sleep(0.3)
    check("je Beitritt hoechstens 5, alle 20 in Reihenfolge, keiner doppelt", counts == [5, 5, 5, 5, 0] and seen == ["Brief %02d" % i for i in range(20)], str(counts))

    # --- Kasten abreissen
    b, wb = join(BEN)
    b.send(t="module", op="remove", uid=ub, rid=2, seg=[1, 0])
    m = b.of("mailboxes", 3.0) or {}
    check("Kasten abgerissen: Ben steht nicht mehr in der Liste", names(m.get("list")) == ["Anna"], str(m))
    d, wd = join(DORA)
    d.send(t="mail", text="noch da?", to=BEN)
    m = d.of("mail_no", 2.0)
    check("und bekommt keine Briefe mehr", bool(m) and m.get("reason") == "none", str(m))
    d.send(t="mail", text="alter Client", to=1)
    m = d.of("mail_no", 2.0)
    check("Grenzfall: Zahl statt Kennung als Empfaenger wird sauber abgelehnt", bool(m) and m.get("reason") == "none", str(m))
    check("Hub ohne Fehler", "Traceback" not in (D / "hub.log").read_text())
finally:
    stop(hub)
print("ZUSAMMENFASSUNG", fails, "Fehler")
print("T500 " + ("OK" if fails == 0 else "ROT"))
sys.exit(1 if fails else 0)
