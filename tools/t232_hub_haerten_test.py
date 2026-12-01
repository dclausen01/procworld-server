#!/usr/bin/env python3
"""T232: Hub haerten (Issues #7/#8). Je Abschnitt ein eigener Hub (eigener Port, eigene Daten), alles ueber den echten Spielweg (TCP, JSON-Zeilen).
 1 Verbindungsgrenze: 1 Spieler angemeldet, dann 200 gleichzeitige Verbindungen ohne Anmeldung: Ping des Spielers <= 0,5 s, insgesamt <= 64 offen,
   der Rest sofort "Server voll", zusaetzliche Threads des Hubs (/proc) <= 64.
 2 Anmeldefenster 10 s: stumme Verbindung und tropfenweise sendende Verbindung (nie eine ganze Zeile) werden nach 10 s getrennt;
   ein Angemeldeter bleibt auch nach 12 s Stille (> Fenster) verbunden und bekommt sein Pong.
 3 Passwort-Bremse: 10 Fehlversuche in 1 s von einer IP: 1-3 "Passwort falsch", ab dem 4. "Zu viele Versuche" (auch mit RICHTIGEM Passwort),
   nach 60 s wieder erlaubt; Log: 10 ANMELDUNG-Zeilen, das Passwort steht in keiner.
 4 NaN/Infinity in pos, rot, hp, pitch: Nachricht abgewiesen (error), Verbindung bleibt, save.json danach gueltig (strenger Parser, kein NaN-Token).
 5 save.json: Grenze (hier PW_SAVE_MAX=40000 statt 8 MB, ein 8-MB-Stand waere Minuten Aufbau): ueber der Grenze wird nichts geschrieben, die Datei
   bleibt Byte fuer Byte gleich; normales Speichern hinterlaesst keine .tmp-Datei. Standardwerte der Konstanten (64, 10 s, 3/10 s/60 s, 8 MB).
 6 Statik: 2000 Module im Stand, 3 Spieler verbunden, 5 weitere Module bauen: laengste Pause der Positionsmeldungen je Client minus Takt (50 ms) <= 50 ms.
 7 Unit: deploy/procworld-hub.service hat User=procworld, ProtectSystem=strict, ReadWritePaths nur data/, LimitNOFILE=1024, NoNewPrivileges.
   Mit --live zusaetzlich systemctl show / ps (nur nach der Installation).
Aufruf: t232_hub_haerten_test.py [--hub PFAD/hub.py] [--live] [--skip-brake]   (Gegenprobe: alter Hub -> rot)"""
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from hub_test import C, wait_listening

HERE = Path(__file__).resolve().parent.parent
HUB = Path(sys.argv[sys.argv.index("--hub") + 1]) if "--hub" in sys.argv else HERE / "hub.py"
LIVE = "--live" in sys.argv
CREATE = {"seed": 7, "gen": {"size_m": 1100.0, "resolution": 257, "max_height_m": 110.0, "sea_fraction": 0.4}}
fails = 0
procs = []


def check(name, ok, info=""):
    global fails
    print("CHECK %s %s %s" % (name, "OK  " if ok else "FAIL", info), flush=True)
    fails += 0 if ok else 1


def metric(text):
    print("METRIC", text, flush=True)


def start_hub(port, extra=None, seed_pieces=0):
    d = Path(tempfile.mkdtemp())
    if seed_pieces:   # Stand mit vielen Modulen vorab auf die Platte (wie ein gewachsener Bau)
        sys.path.insert(0, str(HUB.parent))
        import hub as hubmod
        st = hubmod.skeleton(7, CREATE["gen"])
        pcs = []
        for k in range(seed_pieces):
            x, z = (k % 26) * 4.0, (k // 26) * 4.0
            pcs.append({"uid": k, "seg": "0_0", "id": "floor", "pos": [x, 3.0, z], "rot": 0, "cell": "floor:%d:12:%d:0" % (x * 2, z * 2), "by": "Seed#seed0000"})
        st["builder"] = {"pieces": pcs, "next_uid": seed_pieces}
        (d / "testwelt").mkdir()
        (d / "testwelt" / "save.json").write_text(json.dumps(st))
    env = dict(os.environ, PW_BIND="127.0.0.1", PW_HUB_PORT=str(port), PW_DATA=str(d), WORLD_testwelt="test", PW_DODGE="0", **(extra or {}))
    log = open(d / "hub.log", "a")
    p = subprocess.Popen([sys.executable, str(HUB)], env=env, stderr=log, stdout=log, cwd=str(HUB.parent))
    procs.append(p)
    if not wait_listening(port):
        raise SystemExit("Hub startet nicht (%s)" % (d / "hub.log"))
    return p, d


def stop_hub(p):
    p.terminate()
    try:
        p.wait(8)
    except subprocess.TimeoutExpired:
        p.kill()


def login(port, name, pid, create=False, pw="test"):
    c = C("127.0.0.1", port)
    m = dict(t="join", name=name, welt="testwelt", passwort=pw, pid=pid)
    if create:
        m["create"] = CREATE
    c.send(**m)
    return c, c.of("welcome", timeout=4.0)


def ping(c, timeout=3.0):
    t0 = time.time()
    try:
        c.send(t="ping", ts=t0)
    except OSError:
        return None   # Verbindung weg
    r = c.of("pong", timeout=timeout)
    return (time.time() - t0) if r else None


def threads_of(p):
    for line in open("/proc/%d/status" % p.pid):
        if line.startswith("Threads:"):
            return int(line.split()[1])


try:
    # ---------- 1 Verbindungsgrenze ----------
    P = 18901
    hp, d = start_hub(P)
    a, wa = login(P, "Anna", "aaaa1111", create=True)
    time.sleep(0.5)
    base_thr = threads_of(hp)
    socks = []
    for _ in range(200):
        s = socket.socket()
        s.settimeout(3)
        try:
            s.connect(("127.0.0.1", P))
        except OSError:
            pass
        socks.append(s)
    time.sleep(0.8)
    full = openn = closed = 0
    for s in socks:
        s.settimeout(0.02)
        try:
            data = s.recv(4096)
            if b"Server voll" in data:
                full += 1
            elif data == b"":
                closed += 1
            else:
                openn += 1
        except socket.timeout:
            openn += 1
        except OSError:
            closed += 1
    rtt = ping(a)
    thr = threads_of(hp) - base_thr
    metric("200 Verbindungen: offen %d, 'Server voll' %d, sonst zu %d, Ping %s s, zusaetzliche Threads %d (Hub-Thread je Verbindung + Schreib-Thread)"
           % (openn, full, closed, "%.3f" % rtt if rtt is not None else "Zeitueberschreitung", thr))
    check("200 Verbindungen: Ping des Angemeldeten <= 0,5 s", rtt is not None and rtt <= 0.5, "%s" % rtt)
    check("200 Verbindungen: insgesamt <= 64 offen (mit dem Angemeldeten)", openn + 1 <= 64, "%d + 1" % openn)
    check("200 Verbindungen: Rest sofort 'Server voll' (>= 136)", full >= 136, str(full))
    check("200 Verbindungen: zusaetzliche Threads <= 64", thr <= 64, str(thr))
    for s in socks:
        s.close()
    a.close()
    stop_hub(hp)

    # ---------- 2 Anmeldefenster ----------
    P = 18902
    hp, d = start_hub(P)
    a, wa = login(P, "Anna", "aaaa1111", create=True)
    mute = socket.socket()
    mute.connect(("127.0.0.1", P))
    drip = socket.socket()
    drip.connect(("127.0.0.1", P))
    t0 = time.time()
    res = {}

    def watch(name, s, drip_bytes):
        s.settimeout(0.5)
        while time.time() - t0 < 16:
            if drip_bytes:
                try:
                    s.sendall(b" ")   # nie ein Zeilenende: die Anmeldung wird nie vollstaendig
                except OSError:
                    res[name] = time.time() - t0
                    return
            try:
                if s.recv(100) == b"":
                    res[name] = time.time() - t0
                    return
            except socket.timeout:
                pass
            except OSError:
                res[name] = time.time() - t0
                return
            if drip_bytes:
                time.sleep(1.5)
        res[name] = None
    th = [threading.Thread(target=watch, args=("stumm", mute, False)), threading.Thread(target=watch, args=("tropfend", drip, True))]
    for t in th:
        t.start()
    time.sleep(12.0)   # Anna schweigt 12 s (> Anmeldefenster)
    rtt = ping(a)
    for t in th:
        t.join()
    metric("Anmeldefenster: stumm getrennt nach %s s, tropfend nach %s s; Angemeldeter nach 12 s Stille: Pong %s s"
           % (("%.1f" % res["stumm"]) if res.get("stumm") else "nie", ("%.1f" % res["tropfend"]) if res.get("tropfend") else "nie", ("%.3f" % rtt) if rtt is not None else "keins"))
    check("stumme Verbindung: nach 9-11 s getrennt", res.get("stumm") is not None and 9.0 <= res["stumm"] <= 11.0, str(res.get("stumm")))
    check("tropfende Verbindung (nie eine Zeile): nach 9-11 s getrennt", res.get("tropfend") is not None and 9.0 <= res["tropfend"] <= 11.5, str(res.get("tropfend")))
    check("Angemeldeter bleibt nach 12 s Stille verbunden (Pong)", rtt is not None, str(rtt))
    a.close()
    stop_hub(hp)

    # ---------- 3 Passwort-Bremse ----------
    if "--skip-brake" not in sys.argv:
        P = 18903
        hp, d = start_hub(P)
        c0, w0 = login(P, "Anna", "aaaa1111", create=True)
        c0.close()
        time.sleep(0.3)
        reasons = []
        t0 = time.time()
        for k in range(10):
            x = C("127.0.0.1", P)
            x.send(t="join", name="Mallory%d" % k, welt="testwelt", passwort="geheim-falsch-XYZ%d" % k, pid="mmmm%04d" % k)
            r = x.of("reject", timeout=2.0)
            reasons.append(r["reason"] if r else "(keine Antwort)")
            time.sleep(0.1)
        dt = time.time() - t0
        wrong = [i + 1 for i, r in enumerate(reasons) if "Passwort falsch" in r]
        brake = [i + 1 for i, r in enumerate(reasons) if "Zu viele Versuche" in r]
        metric("10 Fehlversuche in %.1f s: 'Passwort falsch' bei %s, 'Zu viele Versuche' bei %s" % (dt, wrong, brake))
        check("Bremse: Versuche 1-3 'Passwort falsch', 4-10 'Zu viele Versuche'", wrong == [1, 2, 3] and brake == list(range(4, 11)), "%s / %s" % (wrong, brake))
        x, w = login(P, "Anna", "aaaa1111", pw="test")
        check("Bremse: auch das RICHTIGE Passwort wird waehrend der Sperre abgewiesen", w is None, str(w and w.get("t")))
        log = (d / "hub.log").read_text()
        lines = [ln for ln in log.splitlines() if "ANMELDUNG" in ln]
        metric("Log: %d ANMELDUNG-Zeilen (10 Fehlversuche + 1 gesperrter Versuch mit richtigem Passwort), erste: %s" % (len(lines), lines[0] if lines else "-"))
        check("Bremse: Log hat 11 Zeilen (10 + 1) mit Zeit und IP", len(lines) == 11 and all("ip=127.0.0.1" in ln and ln[:2].isdigit() for ln in lines), str(len(lines)))
        check("Bremse: kein Passwort im Log", "geheim-falsch" not in log and "passwort=test" not in log and "XYZ" not in log)
        time.sleep(max(0.0, 61.0 - (time.time() - t0)))
        x, w = login(P, "Anna", "aaaa1111", pw="test")
        check("Bremse: nach 60 s wieder erlaubt", w is not None and w.get("t") == "welcome", str(w and w.get("t")))
        x.close()
        stop_hub(hp)

    # ---------- 4 NaN / Infinity ----------
    P = 18904
    hp, d = start_hub(P)
    a, wa = login(P, "Anna", "aaaa1111", create=True)
    b, wb = login(P, "Ben", "bbbb2222")
    time.sleep(0.3)
    a.msgs.clear()
    b.msgs.clear()
    bad = {
        "pos x NaN": '{"t":"pos","x":NaN,"y":1.0,"z":2.0,"yaw":0.0,"pitch":0.0,"st":"walk"}',
        "pos y Infinity": '{"t":"pos","x":1.0,"y":Infinity,"z":2.0,"yaw":0.0,"pitch":0.0,"st":"walk"}',
        "pos pitch -Infinity": '{"t":"pos","x":1.0,"y":1.0,"z":2.0,"yaw":0.0,"pitch":-Infinity,"st":"walk"}',
        "module rot Infinity": '{"t":"module","op":"place","id":"floor","pos":[8.0,3.0,8.0],"rot":Infinity,"rid":1}',
        "module pos NaN": '{"t":"module","op":"place","id":"floor","pos":[NaN,3.0,8.0],"rot":0,"rid":2}',
        "creature hp NaN": '{"t":"creature_init","list":[{"kind":"wolf","hx":50.0,"hz":50.0,"x":50.0,"z":50.0,"yaw":0.0,"hp":NaN,"grid":"1"}]}',
    }
    alive = True
    for name, raw in bad.items():
        a.msgs.clear()
        try:
            a.s.sendall((raw + "\n").encode())
        except OSError:
            alive = False
        err = a.of("error", timeout=1.5)
        eof = any(m.get("t") == "EOF" for _, m in a.msgs)
        rtt = ping(a, timeout=1.5) if not eof else None
        check("NaN/Infinity (%s): abgewiesen (error), Verbindung bleibt" % name, err is not None and not eof and rtt is not None,
              "error=%s eof=%s pong=%s" % (err and err.get("reason"), eof, rtt))
    seen = [m for _, m in b.msgs if m.get("t") == "pos"]
    check("NaN/Infinity: Ben bekommt keine einzige Positionsmeldung von Anna", not seen, str(seen[:1]))
    try:
        a.send(t="module", op="place", id="floor", pos=[8.0, 3.0, 8.0], rot=0, rid=3)
        ok = a.of("module", rid=3, timeout=3.0)
    except OSError:   # Verbindung vom Hub getrennt (alter Stand: OverflowError im Handler-Thread)
        ok = None
    check("danach normales Bauen geht", ok is not None and ok.get("ok") is True, str(ok and ok.get("reason")))
    for c_ in (a, b):
        try:
            c_.close()
        except OSError:
            pass
    time.sleep(1.0)   # letzter Austritt speichert sofort
    raw = (d / "testwelt" / "save.json").read_bytes()

    def strict(x):
        raise ValueError(x)
    try:
        st = json.loads(raw, parse_constant=strict)
        okjson = True
        info = "%d Module, %d Bytes" % (len(st["builder"]["pieces"]), len(raw))
    except ValueError as e:
        okjson, info = False, "ungueltig: %s" % e
    check("save.json gueltig (strenger Parser) und ohne NaN/Infinity", okjson and b"NaN" not in raw and b"Infinity" not in raw, info)
    stop_hub(hp)

    # ---------- 5 save.json ----------
    P = 18905
    hp, d = start_hub(P, {"PW_SAVE_MAX": "40000"})
    a, wa = login(P, "Anna", "aaaa1111", create=True)
    sp = d / "testwelt" / "save.json"

    def build(n0, n1):
        for k in range(n0, n1):
            a.send(t="module", op="place", id="floor", pos=[float(k % 20 * 4), 3.0, float(k // 20 * 4)], rot=0,
                   cell="floor:%d:12:%d:0|%s" % (k % 20 * 8, k // 20 * 8, "x" * 30), rid=1000 + k)
            if k % 10 == 9:
                time.sleep(0.6)   # unter der Nachrichtengrenze (20/s)
        time.sleep(3.0)
    build(0, 40)
    ok_size = sp.stat().st_size
    st = json.loads(sp.read_text())
    check("normales Speichern: Stand geschrieben (40 Module)", len(st["builder"]["pieces"]) == 40 and ok_size < 40000, "%d Module, %d Bytes" % (len(st["builder"]["pieces"]), ok_size))
    check("normales Speichern: keine .tmp-Datei", not list(sp.parent.glob("*.tmp")), str(list(sp.parent.glob("*.tmp"))))
    build(40, 260)    # irgendwo hier wird die Grenze ueberschritten; bis dahin wird noch normal geschrieben
    log = (d / "hub.log").read_text()
    before = sp.read_bytes()
    build(260, 300)   # ab jetzt ist der Stand ueber der Grenze: die Datei darf sich nicht mehr aendern
    after = sp.read_bytes()
    log = (d / "hub.log").read_text()
    metric("Grenze 40000 Bytes: save.json mit 40 Modulen %d Bytes, bei Ablehnung %d Bytes, nach 40 weiteren Modulen %d Bytes, Log: %s"
           % (ok_size, len(before), len(after), [ln for ln in log.splitlines() if "abgelehnt" in ln][:1]))
    check("ueber der Grenze: save.json unveraendert (Byte fuer Byte), Datei <= Grenze", before == after and len(after) <= 40000, "%d -> %d Bytes" % (len(before), len(after)))
    check("ueber der Grenze: Meldung im Log", "Speichern abgelehnt" in log)
    check("ueber der Grenze: keine .tmp-Datei", not list(sp.parent.glob("*.tmp")))
    a.close()
    stop_hub(hp)
    code = ("import hub;print(hub.MAX_CONN,hub.LOGIN_S,hub.BRAKE_N,hub.BRAKE_WINDOW_S,hub.BRAKE_LOCK_S,hub.SAVE_MAX)")
    env0 = {k: v for k, v in os.environ.items() if not k.startswith("PW_")}
    r = subprocess.run([sys.executable, "-c", code], cwd=str(HUB.parent), env=env0, capture_output=True, text=True)
    check("Standardwerte: 64 Verbindungen, 10 s Fenster, 3 Versuche / 10 s / 60 s Sperre, 8 MB", r.stdout.split() == ["64", "10.0", "3", "10.0", "60.0", str(8 * 1024 * 1024)],
          r.stdout.strip() or r.stderr.strip().splitlines()[-1:].__str__())

    # ---------- 6 Statik ausserhalb der Sperre ----------
    P = 18906
    hp, d = start_hub(P, seed_pieces=2000)
    pl = []
    for i, n in enumerate(("Anna", "Ben", "Cora")):
        c, w = login(P, n, "%s%04d" % (n[0].lower() * 4, i), create=(i == 0))
        pl.append(c)
    a = pl[0]
    stopf = False
    arr = [[] for _ in pl]

    def feeder(i, c):
        k = 0
        while not stopf:
            k += 1
            try:
                c.send(t="pos", x=3000.0 + i * 5 + (k % 7) * 0.1, y=5.0, z=3000.0, yaw=0.0, pitch=0.0, st="walk", lr=0.0, sh=False)
            except OSError:
                return
            time.sleep(0.05)

    def reader(i, c):
        seen = 0
        while not stopf:
            time.sleep(0.005)
            with c.cv:
                n = len(c.msgs)
                for ts, m in c.msgs[seen:n]:
                    if m.get("t") == "pos":
                        arr[i].append(ts)
                seen = n
    ths = [threading.Thread(target=f, args=(i, c), daemon=True) for i, c in enumerate(pl) for f in (feeder, reader)]
    for t in ths:
        t.start()
    a.send(t="creature_init", list=[{"kind": "wolf", "hx": 3100.0, "hz": 3100.0, "x": 3100.0, "z": 3100.0, "yaw": 0.0, "grid": "1" * (41 * 41)}])
    time.sleep(3.0)    # Aufwaermen: erster Aufbau der Hindernisse (520 Module) und Pegel
    q0 = time.time()
    time.sleep(2.0)    # Ruhe: Vergleichswert
    q1 = time.time()
    for k in range(5):
        a.send(t="module", op="place", id="floor", pos=[400.0 + 4 * k, 3.0, 400.0], rot=0, rid=7000 + k)
        r = a.of("module", rid=7000 + k, timeout=3.0)
        time.sleep(0.6)
    time.sleep(1.5)
    q2 = time.time()
    stopf = True

    def maxgap(lo, hi):
        g = 0.0
        for xs in arr:
            w = [t for t in xs if lo <= t <= hi]
            g = max([g] + [b - a_ for a_, b in zip(w, w[1:])])
        return g
    quiet, busy = maxgap(q0, q1), maxgap(q1, q2)
    metric("Statik: laengste Pause je Client in Ruhe %.0f ms, beim Bauen von 5 Modulen (2000 im Stand) %.0f ms (Takt 50 ms, Pause = Abstand - 50 ms)" % (quiet * 1000, busy * 1000))
    check("Statik: laengste Pause beim Bauen minus Takt <= 50 ms", busy - 0.05 <= 0.05, "%.0f ms" % (busy * 1000))
    for c in pl:
        c.close()
    stop_hub(hp)

    # ---------- 7 Unit ----------
    unit = HUB.parent / "deploy" / "procworld-hub.service"
    txt = unit.read_text()
    kv = {}
    for ln in txt.splitlines():
        if "=" in ln and not ln.lstrip().startswith("#"):
            k, v = ln.split("=", 1)
            kv[k.strip()] = v.strip()
    check("Unit: User=procworld, Group=procworld", kv.get("User") == "procworld" and kv.get("Group") == "procworld", "User=%s" % kv.get("User", ""))
    check("Unit: ProtectSystem=strict, NoNewPrivileges, PrivateTmp, ProtectHome=read-only", kv.get("ProtectSystem") == "strict" and kv.get("NoNewPrivileges") == "true"
          and kv.get("PrivateTmp") == "true" and kv.get("ProtectHome") == "read-only", "ProtectSystem=%s" % kv.get("ProtectSystem"))
    check("Unit: ReadWritePaths nur data/, LimitNOFILE=1024", kv.get("ReadWritePaths", "").endswith("/data") and " " not in kv.get("ReadWritePaths", "") and kv.get("LimitNOFILE") == "1024",
          "%s / %s" % (kv.get("ReadWritePaths"), kv.get("LimitNOFILE")))
    if LIVE:
        r = subprocess.run(["systemctl", "show", "procworld-hub", "-p", "User"], capture_output=True, text=True).stdout.strip()
        pid = subprocess.run(["systemctl", "show", "procworld-hub", "-p", "MainPID", "--value"], capture_output=True, text=True).stdout.strip()
        who = subprocess.run(["ps", "-o", "user=", "-p", pid], capture_output=True, text=True).stdout.strip()
        check("live: systemctl show User=procworld, Prozess nicht als root", r == "User=procworld" and who == "procworld", "%s / ps %s" % (r, who))
finally:
    for p in procs:
        if p.poll() is None:
            p.kill()

print("T232 %s (%d Fehler)" % ("ROT" if fails else "GRUEN", fails))
sys.exit(1 if fails else 0)
