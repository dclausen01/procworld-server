#!/usr/bin/env python3
"""T242: Getoetete Kreatur bleibt beim Mitspieler stehen. Echter Hub, drei Spieler (A schiesst, B nah = 100 m, C fern = 200 m, jenseits von NEAR_R 150 m)
und danach die echten Spiel-Clients (tools/creature_death_sync_check.gd im Client-Repo, zwei Welten in einem Prozess).
Aufruf: creature_death_sync_check.py [--hub PFAD/hub.py] [--client PFAD/procworld] [--old]  (--old: Gegenprobe, Hub aus dem letzten Commit vor T242 = HEAD)
Abnahme (je Zahl gemessen):
 1 A erlegt den Wolf: B UND C zeigen denselben Hub-Index tot, hp 0, innerhalb 0,3 s; alive_count auf A, B, C gleich.
 2 Treffer von B auf das tote Tier: Antwort 'bereits tot' (ok false, dead true), 0 Schaden, keine Ausnahme im Hub-Log.
 3 Nach der Wiederkehr (PW_RESPAWN=6 s): alle drei sehen den Wolf lebendig (hp > 0); B erlegt ihn, A und C sehen denselben Tod (<= 0,3 s).
 4 60 s danach: 0 Kreaturen, die bei einem Spieler leben und im Hub-Stand (frischer Beitritt) tot sind - oder umgekehrt.
 5 Echte Clients: siehe creature_death_sync_check.gd (Zuordnung ohne Gegenstueck, Ausblenden nach 2 s, Treffer auf Tote)."""
import json, os, shutil, signal, subprocess, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from hub_test import C, wait_listening

HERE = Path(__file__).resolve().parent.parent
D = Path(tempfile.mkdtemp())
args = sys.argv
HUB = Path(args[args.index("--hub") + 1]) if "--hub" in args else HERE / "hub.py"
CLIENT = Path(args[args.index("--client") + 1]) if "--client" in args else Path("/root/pw-t224")
if "--old" in args:
    subprocess.run("git -C %s archive HEAD | tar -x -C %s" % (HERE, D / "old"), shell=True, check=True) if (D / "old").mkdir() is None else None
    HUB = D / "old" / "hub.py"
    cs = D / "old" / "creature_sim.py"   # nur die Wiederkehrzeit fuer den Pruefstand verkuerzen (sonst laeuft die Gegenprobe 300 s); sonst alter Stand
    cs.write_text(cs.read_text().replace("RESPAWN_S = 300.0", 'RESPAWN_S = float(os.environ.get("PW_RESPAWN", "300"))'))
PORT = 18836
CREATE = {"seed": 7, "gen": {"size_m": 1100.0, "resolution": 257, "max_height_m": 110.0, "sea_fraction": 0.4}}
GRID = "1" * (41 * 41); GRID_R = "1" * (19 * 19)
fails = 0
def check(name, ok, info=""):
    global fails
    print("CHECK %s %s %s" % (name, "OK  " if ok else "FAIL", info)); fails += 0 if ok else 1
def run(kind, hx, hz):
    return {"kind": kind, "hx": float(hx), "hz": float(hz), "x": float(hx), "z": float(hz), "yaw": 0.0, "grid": GRID_R if kind == "runner" else GRID}
LIST = [run("wolf", 4000, 4000)] + [run("runner", 100 + 30 * k, 100) for k in range(6)]

class Player:
    def __init__(self, name, pid, x, z, create=False):
        self.name = name; self.c = C("127.0.0.1", PORT)
        m = dict(t="join", name=name, welt="testwelt", passwort="test", pid=pid)
        if create: m["create"] = CREATE
        self.c.send(**m); self.welcome = self.c.of("welcome")
        self.x, self.z, self.run = x, z, True
        threading.Thread(target=self._pos, daemon=True).start()
    def _pos(self):
        while self.run:
            try: self.c.send(t="pos", x=self.x, y=5.25, z=self.z, yaw=0.0, pitch=0.0, st="walk", lr=0.0, sh=False)
            except OSError: return
            time.sleep(0.1)
    def go(self, x, z): self.x, self.z = x, z
    def view(self, n, at=None):
        """Stand je Index (tot?, hp) aus welcome + allen Nachrichten bis `at`: letzter Eintrag, chit mit killed = tot."""
        v = {i: (False, None) for i in range(n)}   # wer nichts anderes hoerte, haelt alle fuer lebendig
        for e in (self.welcome.get("creatures") or []): v[e[0]] = (e[4] == "dead", e[6])
        with self.c.cv: ms = list(self.c.msgs)
        for ts, m in ms:
            if at is not None and ts > at: break
            if m.get("t") == "creatures":
                for e in m["list"]: v[e[0]] = (e[4] == "dead", e[6])
            elif m.get("t") == "chit" and m.get("ok"):
                v[m["i"]] = (bool(m["killed"]), m["hp"])
        return v
    def first_dead(self, i, since, dead=True):
        """Ankunftszeit der ersten Nachricht nach `since`, die i als tot (oder lebendig) zeigt."""
        with self.c.cv: ms = list(self.c.msgs)
        for ts, m in ms:
            if ts < since: continue
            if m.get("t") == "creatures":
                for e in m["list"]:
                    if e[0] == i and (e[4] == "dead") == dead: return ts
            elif m.get("t") == "chit" and m.get("ok") and m["i"] == i and bool(m["killed"]) == dead: return ts
        return None
    def chit(self, i, dmg=2):
        """Treffer senden und die ANTWORT darauf abwarten (nach dem Senden eingetroffen, an mich gerichtet: by_id == meine Kennung oder abgelehnt)."""
        t0 = time.time(); self.c.send(t="chit", i=i, dmg=dmg)
        while time.time() - t0 < 2.0:
            with self.c.cv: ms = list(self.c.msgs)
            for ts, m in ms:
                if ts >= t0 and m.get("t") == "chit" and m.get("i") == i and (not m.get("ok") or m.get("by_id") == self.welcome["id"]): return m
            time.sleep(0.02)
        return None

env = dict(os.environ, PW_BIND="127.0.0.1", PW_HUB_PORT=str(PORT), PW_DATA=str(D), WORLD_testwelt="test", PW_DODGE="0", PW_RESPAWN="6")
log = open(D / "hub.log", "a")
hub = subprocess.Popen([sys.executable, str(HUB)], env=env, stderr=log); wait_listening(PORT)
players = []
def kill(shooter, i):
    """Schlaege, bis erlegt; die Schuetzenposition folgt dem Tier (Rueckstoss). Gibt (Zeit des Todes beim Schuetzen, Antwort)."""
    for _ in range(14):
        r = shooter.chit(i)
        if r and r.get("ok") and r.get("killed"):
            return time.time(), r
        if r and r.get("ok"): shooter.go(r["x"] + 1.5, r["z"])
        time.sleep(0.25)
    return None, None
try:
    A = Player("Anna", "aaaa1111", 4010.0, 4000.0, create=True)
    A.c.send(t="world_request", what="time", day=0, hour=22.0); time.sleep(0.5)
    A.c.send(t="creature_init", list=LIST); A.c.of("creatures", timeout=3.0); time.sleep(0.5)
    B = Player("Ben", "bbbb2222", 4100.0, 4000.0); C_ = Player("Cleo", "cccc3333", 4200.0, 4000.0)
    players = [A, B, C_]; time.sleep(1.0)
    # --- 1 Tod ---
    t_kill, r = kill(A, 0)
    check("A erlegt den Wolf (Hub-Index 0)", t_kill is not None, "hp %s" % (r or {}).get("hp"))
    time.sleep(0.6)
    for P in (B, C_):
        ts = P.first_dead(0, t_kill - 0.05)
        dt = (ts - t_kill) if ts else None
        check("%s zeigt Index 0 tot (hp 0) innerhalb 0,3 s nach dem Tod%s" % (P.name, " (jenseits NEAR_R)" if P is C_ else ""), dt is not None and dt <= 0.3 and P.view(len(LIST))[0] == (True, 0), "%s s" % ("%.3f" % dt if dt is not None else "nie"))
    counts = [sum(1 for i, (d, h) in P.view(len(LIST)).items() if not d) for P in (A, B, C_)]
    check("alive_count auf A, B, C gleich", len(set(counts)) == 1, str(counts))
    # --- 2 Treffer auf Tote ---
    B.go(4005.0, 4000.0); time.sleep(0.4)
    r = B.chit(0, 2)
    check("Treffer von B auf das tote Tier: ok false, 'bereits tot', 0 Schaden", r is not None and r.get("ok") is False and r.get("reason") == "bereits tot" and r.get("dead") is True and "hp" not in r, str(r))
    hub_ok = A.c.send(t="ping", ts=time.time()) or True
    check("Hub lebt, keine Ausnahme im Log", hub.poll() is None and "Traceback" not in (D / "hub.log").read_text(), "")
    # --- 3 Wiederkehr, zweiter Tod durch B ---
    t_dead = time.time(); time.sleep(8.5)
    A.go(4010.0, 4000.0); B.go(4005.0, 4000.0); time.sleep(1.0)
    alive = [P.view(len(LIST))[0] for P in (A, B, C_)]
    check("nach der Wiederkehr (6 s) sehen A, B, C den Wolf lebendig (hp > 0)", all((not v[0]) and (v[1] or 0) > 0 for v in alive), str(alive))
    t2, r2 = kill(B, 0)
    check("B erlegt den wiedergekehrten Wolf", t2 is not None, "")
    time.sleep(0.6)
    for P in (A, C_):
        ts = P.first_dead(0, t2 - 0.05)
        check("%s sieht denselben Tod innerhalb 0,3 s" % P.name, ts is not None and ts - t2 <= 0.3, "%s s" % ("%.3f" % (ts - t2) if ts else "nie"))
    # --- 4 60 s danach: Ghosts ---
    time.sleep(60.0)
    Dd = Player("Dora", "dddd4444", 4000.0, 4000.0)   # frischer Beitritt = Wahrheit des Hubs
    time.sleep(0.5)
    truth = {e[0]: (e[4] == "dead", e[6]) for e in Dd.welcome["creatures"]}
    ghosts = 0
    for P in (A, B, C_):
        v = P.view(len(LIST))
        ghosts += sum(1 for i in truth if v.get(i, (None,))[0] != truth[i][0])
    check("60 s danach: 0 Geister (Stand je Spieler gegen frischen Beitritt)", ghosts == 0, "%d abweichend" % ghosts)
    players.append(Dd)
finally:
    for P in players: P.run = False
    hub.send_signal(signal.SIGINT)
    try: hub.wait(8)
    except subprocess.TimeoutExpired: hub.kill()

# --- 5 echte Clients ---
gd = CLIENT / "tools" / "creature_death_sync_check.gd"
if gd.exists() and "--no-client" not in args:
    env2 = dict(os.environ, GODOT_SILENCE_ROOT_WARNING="1")
    hd = Path(tempfile.mkdtemp()); (hd / "data").mkdir(); (hd / "ua").mkdir()
    hub2 = subprocess.Popen([sys.executable, str(HUB)], env=dict(env, PW_DATA=str(hd / "data"), PW_HUB_PORT=str(PORT + 1)), stderr=open(hd / "hub.log", "w")); wait_listening(PORT + 1)
    try:
        p = subprocess.run(["godot", "--headless", "--path", str(CLIENT), "--audio-driver", "Dummy", "--script", "res://tools/creature_death_sync_check.gd", "--", "--seed", "1337", "--hub", "127.0.0.1:%d" % (PORT + 1), "--join-welt", "testwelt", "--join-pw", "test"],
                           capture_output=True, text=True, timeout=240, env=dict(env2, XDG_DATA_HOME=str(hd / "ua")))
        out = p.stdout + p.stderr
        for l in out.splitlines():
            if l.startswith(("CHECK", "METRIC", "INFO")): print(l)
            if l.startswith("CHECK") and " FAIL " in l: fails += 1
        check("Godot-Client-Pruefung rc=0, kein SCRIPT ERROR", p.returncode == 0 and "SCRIPT ERROR" not in out, "rc=%d" % p.returncode)
        check("Hub-Log (Client-Lauf) ohne Traceback", "Traceback" not in (hd / "hub.log").read_text(), "")
    except subprocess.TimeoutExpired:
        check("Godot-Client-Pruefung (Zeitgrenze 240 s)", False, "Zeitueberschreitung")
    finally:
        hub2.send_signal(signal.SIGINT)
        try: hub2.wait(8)
        except subprocess.TimeoutExpired: hub2.kill()
print("CREATURE-DEATH-SYNC OK" if fails == 0 else "CREATURE-DEATH-SYNC ROT (%d FAIL)" % fails)
sys.exit(0 if fails == 0 else 1)
