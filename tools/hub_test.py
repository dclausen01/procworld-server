#!/usr/bin/env python3
"""Abnahme T109: Hub gegen einen laufenden Hub. Aufruf: hub_test.py host:port welt passwort [datenverzeichnis]
Mit Datenverzeichnis (Ablage des Hubs, z. B. data) wird am Ende auch save.json geprueft.
Achtung: baut/entfernt Module in der Welt; fuer die testwelt gedacht."""
import json
import socket
import statistics
import threading
import sys
import time
from pathlib import Path


def cell_key(place, pos, rot):
    """Zellschluessel wie Builder.cell_key im Spiel (Art + Zelle in 0,5/0,25 m + Drehung mod 2, nur Waende). Testpositionen liegen nie auf einer Rundungskante."""
    return "%s:%d:%d:%d:%d" % (place, round(pos[0] * 2), round(pos[1] * 4), round(pos[2] * 2), (rot % 2) if place == "wall" else 0)


def fire_together(pairs):
    """Schickt je Client eine Nachricht im selben Takt (Barriere, danach sofort send auf beiden Sockets)."""
    barrier = threading.Barrier(len(pairs))

    def go(c, msg):
        barrier.wait()
        c.send(**msg)
    ts = [threading.Thread(target=go, args=p) for p in pairs]
    for t in ts:
        t.start()
    for t in ts:
        t.join()


def wait_listening(port, timeout=8.0):
    """Wartet, bis ein Dienst auf 127.0.0.1:port annimmt (statt fest zu schlafen: unter Last startet der Hub langsamer)."""
    end = time.time() + timeout
    while time.time() < end:
        try:
            socket.create_connection(("127.0.0.1", port), timeout=0.3).close()
            return True
        except OSError:
            time.sleep(0.1)
    return False


class C:
    """Testclient: ein Leser-Thread sammelt alle Nachrichten mit Ankunftszeit."""

    def __init__(self, host, port):
        self.s = socket.create_connection((host, port), timeout=5)
        self.s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.s.settimeout(None)
        self.msgs = []
        self.cv = threading.Condition()
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        f = self.s.makefile("rb")
        try:
            for line in f:
                with self.cv:
                    self.msgs.append((time.time(), json.loads(line)))
                    self.cv.notify_all()
        except (OSError, ValueError):
            pass
        with self.cv:
            self.msgs.append((time.time(), {"t": "EOF"}))
            self.cv.notify_all()

    def close(self):
        self.s.shutdown(socket.SHUT_RDWR)   # close() allein reicht nicht: der Leser-Thread haelt den Socket offen
        self.s.close()

    def send(self, **m):
        if m.get("t") == "join" and "protocol" not in m:
            m["protocol"] = 1   # T124: Pflichtfeld
        self.s.sendall((json.dumps(m) + "\n").encode())

    def of(self, t, timeout=3.0, **kw):
        """Naechste Nachricht vom Typ t (mit Feldern kw); entfernt sie aus dem Puffer. None bei Zeitueberschreitung."""
        end = time.time() + timeout
        with self.cv:
            while True:
                for i, (_, m) in enumerate(self.msgs):
                    if m.get("t") == t and all(m.get(k) == v for k, v in kw.items()):
                        return self.msgs.pop(i)[1]
                left = end - time.time()
                if left <= 0:
                    return None
                self.cv.wait(left)

    def drain(self, t):
        with self.cv:
            out = [x for x in self.msgs if x[1].get("t") == t]
            self.msgs = [x for x in self.msgs if x[1].get("t") != t]
        return out


fails = 0
metrics = {}


def check(name, ok, info=""):
    global fails
    print("CHECK %s %s %s" % (name, "OK  " if ok else "FAIL", info))
    if not ok:
        fails += 1


def main():
    host, port = sys.argv[1].rsplit(":", 1)
    port = int(port)
    welt, pw = sys.argv[2], sys.argv[3]
    data = Path(sys.argv[4]) if len(sys.argv) > 4 else None
    create = {"seed": 1337, "gen": {"size_m": 1100.0, "resolution": 257, "max_height_m": 110.0, "sea_fraction": 0.4}}

    # --- join: falsches Passwort ---
    x = C(host, port)
    x.send(t="join", name="X", welt=welt, passwort="falsch")
    r = x.of("reject")
    gone = x.of("EOF", timeout=2.0)
    check("falsches Passwort: Ablehnung mit Grund, Verbindung zu", r and "Passwort" in r["reason"] and gone is not None, str(r))

    # --- join A, B ---
    a = C(host, port)
    a.send(t="join", name="Anna", welt=welt, passwort=pw, create=create)
    wa = a.of("welcome")
    check("A: welcome mit ID, Seed, Modulen, Mitspielern", wa and wa["id"] >= 1 and "seed" in wa and isinstance(wa["modules"], list) and wa["players"] == [], str({k: wa[k] for k in ("id", "seed", "players")}) if wa else "kein welcome")
    base_modules = len(wa["modules"])
    b = C(host, port)
    b.send(t="join", name="Ben", welt=welt, passwort=pw)
    wb = b.of("welcome")
    check("B: welcome nennt A als Mitspieler", wb and [p["name"] for p in wb["players"]] == ["Anna"], str(wb["players"]) if wb else "")
    pa = a.of("players", event="join")
    check("A bekommt B in players", pa and pa["player"]["name"] == "Ben" and len(pa["players"]) == 2, str(pa["player"]) if pa else "")
    dup = C(host, port)
    dup.send(t="join", name="anna", welt=welt, passwort=pw)
    r = dup.of("reject", timeout=0.5)
    wd = dup.of("welcome")
    check("gleicher Anzeigename erlaubt, wird unterscheidbar (Name (2))", r is None and wd is not None and wd["name"] == "anna (2)" and wd["by"] != wa["by"], str(wd["name"]) if wd else "")
    dup.close()

    # --- Positionen: 10 Hz, Verzoegerung (Ankunftszeit bei B minus Sendezeit bei A) ---
    for i in range(40):
        a.send(t="pos", x=10.0 + i * 0.5, y=2.0, z=-5.0, yaw=1.5, pitch=0.1, st="walk", ts=time.time())
        time.sleep(0.1)
    time.sleep(0.2)
    lat = []
    for arrival, m in b.drain("pos"):
        for p in m["players"]:
            if p["id"] == wa["id"] and "ts" in p:
                lat.append((arrival - p["ts"]) * 1000.0)
    check("Positionen kommen bei B an (10 Hz, 4 s)", len(lat) >= 36, "%d von 40" % len(lat))
    if lat:
        metrics["pos_latenz_ms_mittel"] = statistics.mean(lat)
        metrics["pos_latenz_ms_max"] = max(lat)
        check("Positionsverzoegerung <= 150 ms", max(lat) <= 150.0, "mittel %.1f ms, max %.1f ms" % (statistics.mean(lat), max(lat)))
    check("A bekommt eigene Position nicht zurueck", not any(p["id"] == wa["id"] for _, m in a.drain("pos") for p in m["players"]))
    a.send(t="pos", x=99.5, y=3.0, z=7.25, yaw=0.5, pitch=0.0, st="swim")
    time.sleep(0.3)
    got = [p for _, m in b.drain("pos") for p in m["players"] if p["id"] == wa["id"]]
    check("Positionswerte und Zustand unverfaelscht", got and got[-1]["x"] == 99.5 and got[-1]["z"] == 7.25 and got[-1]["st"] == "swim", str(got[-1:]))

    # --- Chat ---
    a.send(t="chat", text="Hallo Ben")
    m = b.of("chat")
    check("Chat von A bei B mit Name und Zeit", m and m["name"] == "Anna" and m["text"] == "Hallo Ben" and abs(m["time"] - time.time()) < 5, str(m))
    b.send(t="chat", text="x" * 201)
    e = b.of("error")
    check("200-Zeichen-Grenze greift (Fehler, nicht verteilt)", e is not None and a.of("chat", timeout=0.5, text="x" * 201) is None, str(e))
    b.send(t="chat", text="y" * 200)
    check("200 Zeichen gehen durch", a.of("chat") is not None)

    # --- Module ---
    a.send(t="module", op="place", id="floor", pos=[12.0, 3.0, -4.0], rot=1, cell="floor:24:12:-8:1", rid=1)
    ma = a.of("module", op="place")
    mb = b.of("module", op="place")
    check("A setzt Modul, B bekommt es mit Erbauer", ma and mb and mb["piece"]["by"].startswith("Anna#") and mb["piece"]["pos"] == [12.0, 3.0, -4.0] and mb["piece"]["rot"] == 1 and mb["rid"] == 1, str(mb))
    uid = mb["piece"]["uid"] if mb else -1
    b.send(t="module", op="place", id="floor", pos=[12.0, 3.0, -4.0], rot=1, cell="floor:24:12:-8:1", rid=2)
    r = b.of("module", ok=False)
    check("Zelle doppelt -> Ablehnung", r and "belegt" in r["reason"] and r["rid"] == 2, str(r))
    check("Ablehnung geht nur an den Absender", a.of("module", timeout=0.3, ok=False) is None)
    b.send(t="module", op="remove", uid=uid, rid=3)
    r = b.of("module", ok=False)
    check("B darf A's Modul nicht abreissen (mit Grund)", r and "Anna" in r["reason"], str(r))
    a.send(t="module", op="place", id="doorleaf", pos=[30.0, 0.0, 30.0], rot=0, cell="wall:60:0:60:0", rid=20)
    md = a.of("module", op="place"); b.of("module", op="place")
    a.send(t="module", op="set", uid=md["piece"]["uid"], open=True)
    check("Tuer-/Zustandswechsel geht an alle", b.of("module", op="set") is not None)
    a.send(t="module", op="remove", uid=md["piece"]["uid"], rid=21)
    a.of("module", op="remove"); b.of("module", op="remove")
    a.send(t="module", op="place", id="wall", pos=[1.0, 0.0, 1.0], rot=0, cell="wall:2:0:2:0", rid=4)
    a.of("module", op="place"); b.of("module", op="place")
    b.send(t="module", op="place", id="stonewall", pos=[2.0, 0.0, 2.0], rot=0, cell="wall:4:0:4:0", rid=5)
    mb2 = b.of("module", op="place")
    b.send(t="module", op="remove", uid=mb2["piece"]["uid"], rid=6)
    check("B darf sein eigenes abreissen", b.of("module", op="remove", ok=True) is not None and a.of("module", op="remove") is not None)
    a.send(t="module", op="remove", uid=uid, rid=7)
    check("A darf sein eigenes abreissen", a.of("module", op="remove", ok=True) is not None and b.of("module", op="remove") is not None)
    a.send(t="module", op="place", id="floor", pos=[20.0, 3.0, 20.0], rot=2, cell="floor:40:12:40:0", rid=8)
    a.of("module", op="place"); b.of("module", op="place")
    a.send(t="module", op="place", id="floor", pos="kaputt", cell="floor:x", rid=9)
    ru = a.of("module", ok=False)
    check("Unsinn im Feld wird abgewiesen (mit Grund), Hub lebt", ru is not None and "Ungueltig" in ru["reason"], str(ru))

    # --- T117-Nachtrag: verschiedene Module der gleichen Art auf derselben Zelle (der Fall aus dem Review, nicht nur floor gegen floor) ---
    def race(rid_a, msg_a, rid_b, msg_b):
        fire_together([(a, dict(t="module", op="place", rid=rid_a, **msg_a)), (b, dict(t="module", op="place", rid=rid_b, **msg_b))])
        ra, rb = a.of("module", rid=rid_a), b.of("module", rid=rid_b)
        return ra, rb

    p1 = (70.0, 0.0, 70.0)
    ra, rb = race(200, dict(id="wall", pos=list(p1), rot=0, cell=cell_key("wall", p1, 0)), 201, dict(id="stonewall", pos=list(p1), rot=0, cell=cell_key("wall", p1, 0)))
    oks = [r["ok"] for r in (ra, rb)]
    check("wall (Holz) gegen stonewall (Stein), rot 0, gleiche Zelle, selber Takt: genau ein ok", oks.count(True) == 1, "A %s / B %s" % tuple(oks))
    p2 = (72.0, 0.0, 70.0)
    ra, rb = race(202, dict(id="wall", pos=list(p2), rot=0, cell=cell_key("wall", p2, 0)), 203, dict(id="wall", pos=list(p2), rot=2, cell=cell_key("wall", p2, 2)))
    oks = [r["ok"] for r in (ra, rb)]
    check("Gegenprobe: wall rot 0 gegen wall rot 2 (gleiche Kante): genau ein ok", oks.count(True) == 1 and cell_key("wall", p2, 0) == cell_key("wall", p2, 2), "A %s / B %s" % tuple(oks))
    p3 = (74.0, 0.0, 70.0)
    ra, rb = race(204, dict(id="wall", pos=list(p3), rot=0, cell=cell_key("wall", p3, 0)), 205, dict(id="wall", pos=list(p3), rot=1, cell=cell_key("wall", p3, 1)))
    oks = [r["ok"] for r in (ra, rb)]
    check("Gegenprobe zur Gegenprobe: wall rot 0 und rot 1 (rechtwinklig): beide ok, verschiedene Schluessel", oks == [True, True] and cell_key("wall", p3, 0) != cell_key("wall", p3, 1), "A %s / B %s" % tuple(oks))
    # --- Spielzeit ---
    ta = a.of("time")
    tb = b.of("time")
    check("time kommt an alle", ta and tb, "")
    if ta and tb:
        dt = abs((ta["day"] * 24 + ta["hour"]) - (tb["day"] * 24 + tb["hour"])) * 7200.0 / 24.0
        metrics["zeit_abweichung_s"] = dt
        check("Spielzeit-Abweichung < 1 s", dt < 1.0, "%.3f s Spielzeit" % dt)
    a.drain("time")
    time.sleep(3.2)
    n = len(a.drain("time"))
    check("time etwa 1 Hz", 2 <= n <= 4, "%d in 3,2 s" % n)

    # --- Austritt ---
    b.close()
    pl = None
    for _ in range(3):
        pl = a.of("players", event="leave")
        if pl and pl["player"]["name"] == "Ben":
            break
    check("Austritt von B bei A gemeldet", pl and pl["player"]["name"] == "Ben" and len(pl["players"]) == 1, str(pl))
    a.close()
    time.sleep(0.8)
    if data:
        sp = data / welt / "save.json"
        ok = sp.is_file()
        d = json.loads(sp.read_text()) if ok else {}
        pieces = d.get("builder", {}).get("pieces", [])
        check("nach letztem Austritt: save.json mit A's Modul", any(p.get("by", "").startswith("Anna#") and p["pos"] == [20.0, 3.0, 20.0] for p in pieces), "%d Module, seed %s" % (len(pieces), d.get("seed")))
        check("save.json im Stufe-1-Format (Pflichtfelder)", all(k in d for k in ["seed", "gen", "player", "hour", "inventory", "builder", "gathering", "poi", "funde", "quest"]), "")
    for k, v in metrics.items():
        print("METRIC %s %.3f" % (k, v))
    print("ALLES OK" if not fails else "FEHLER: %d" % fails)
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
