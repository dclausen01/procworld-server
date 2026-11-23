#!/usr/bin/env python3
"""T135: Grenzen und Kosten der Stufe 3: 3 Clients, 2 bespielte Reviere, 60 s: Hub-CPU und Nachrichtenrate; Verbindungsverlust eines Clients (die anderen bleiben konsistent);
Reconnect uebernimmt den Hub-Zustand (Positionen, HP, Reiter) bei geaendertem Stand waehrend der Trennung. Eigener Hub. Aufruf: t135_test.py [Sekunden=60]"""
import math
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from hub_test import C, wait_listening

HERE = Path(__file__).resolve().parent.parent
PORT = 18797
DURATION = float(sys.argv[1]) if len(sys.argv) > 1 else 60.0
CREATE = {"seed": 7, "gen": {"size_m": 1100.0, "resolution": 257, "max_height_m": 110.0, "sea_fraction": 0.4}}
fails = 0


def check(name, ok, info=""):
    global fails
    print("CHECK %s %s %s" % (name, "OK  " if ok else "FAIL", info))
    fails += 0 if ok else 1


class Player:
    def __init__(self, name, pid, x, z, create=False):
        self.c = C("127.0.0.1", PORT)
        m = dict(t="join", name=name, welt="testwelt", passwort="test", pid=pid)
        if create:
            m["create"] = CREATE
        self.c.send(**m)
        self.welcome = self.c.of("welcome")
        self.id = self.welcome["id"]
        self.x, self.z, self.vx, self.vz = x, z, 0.0, 0.0
        self.run = True
        self.chat = 0
        threading.Thread(target=self._loop, daemon=True).start()

    def _loop(self):
        k = 0
        while self.run:
            try:
                self.x += self.vx * 0.1
                self.z += self.vz * 0.1
                self.c.send(t="pos", x=self.x, y=5.0, z=self.z, yaw=0.0, pitch=0.0, st="walk")
                k += 1
                if k % 10 == 0:   # 1 Chatzeile je Sekunde
                    self.c.send(t="chat", text="hallo %d" % k)
            except OSError:
                return
            time.sleep(0.1)

    def count(self, kind):
        with self.c.cv:
            return sum(1 for _, m in self.c.msgs if m.get("t") == kind)

    def last_entry(self, kind, i):
        with self.c.cv:
            msgs = list(self.c.msgs)
        for ts, m in reversed(msgs):
            if m.get("t") == kind:
                for e in m["list"]:
                    if e[0] == i:
                        return e
        return None

    def stop(self):
        self.run = False


def cpu_seconds(pid):
    f = open("/proc/%d/stat" % pid).read().split(")")[-1].split()
    return (int(f[11]) + int(f[12])) / os.sysconf("SC_CLK_TCK")


GRID_BOX = "".join("1" if (r == 9 and c == 9) else "0" for r in range(19) for c in range(19))   # sperrt das Pony auf eine Zelle
D = Path(tempfile.mkdtemp())
env = dict(os.environ, PW_BIND="127.0.0.1", PW_HUB_PORT=str(PORT), PW_DATA=str(D), WORLD_testwelt="test", PW_STAT_S="10", PW_SIM_SPEED="20")
hub = subprocess.Popen([sys.executable, str(HERE / "hub.py")], env=env, stderr=open(D / "hub.log", "a"))
log = D / "hub.log"
try:
    wait_listening(PORT)
    # Revier 1 bei (100, 100), Revier 2 bei (400, 400); Anna und Ben im ersten, Cleo im zweiten
    a = Player("Anna", "aaaa1111", 100.0, 100.0, create=True)
    b = Player("Ben", "bbbb2222", 103.0, 100.0)
    c = Player("Cleo", "cccc3333", 400.0, 400.0)
    a.c.send(t="creature_init", list=[{"hx": 100.0, "hz": 100.0, "x": 100.0, "z": 104.0}, {"hx": 400.0, "hz": 400.0, "x": 400.0, "z": 404.0}])
    a.c.send(t="pony_init", list=[{"hx": 100.0, "hz": 110.0, "x": 100.0, "z": 110.0, "grid": GRID_BOX}])
    time.sleep(1.0)
    # Spieler laufen im Revier hin und her (Kreaturen jagen sie, Angriffe laufen)
    for p, (vx, vz) in ((a, (1.2, 0.0)), (b, (0.0, 1.2)), (c, (-1.0, 0.0))):
        p.vx, p.vz = vx, vz
    cpu0, t0 = cpu_seconds(hub.pid), time.time()
    n0 = {p.id: (p.count("creatures"), p.count("pos"), p.count("ponies")) for p in (a, b, c)}
    end = t0 + DURATION
    k = 0
    while time.time() < end:
        time.sleep(1.0)
        k += 1
        for p, x0, z0 in ((a, 100.0, 100.0), (b, 103.0, 100.0), (c, 400.0, 400.0)):   # zurueck an den Anfang, damit sie im Revier bleiben
            if abs(p.x - x0) > 12 or abs(p.z - z0) > 12:
                p.vx, p.vz = -p.vx, -p.vz
    cpu1, t1 = cpu_seconds(hub.pid), time.time()
    wall = t1 - t0
    cpu_pct = (cpu1 - cpu0) / wall * 100.0
    ncpu = os.cpu_count() or 1
    stats = [ln for ln in log.read_text().splitlines() if "STAT testwelt" in ln]
    out_rates = [float(re.search(r"aus (\d+)/s", ln).group(1)) for ln in stats[-int(DURATION // 10):] if re.search(r"aus (\d+)/s", ln)]
    in_rates = [float(re.search(r"ein (\d+)/s", ln).group(1)) for ln in stats[-int(DURATION // 10):] if re.search(r"ein (\d+)/s", ln)]
    per_client = {p.id: (p.count("creatures") - n0[p.id][0], p.count("pos") - n0[p.id][1], p.count("ponies") - n0[p.id][2]) for p in (a, b, c)}
    print("METRIC dauer_s %.1f hub_cpu_prozent_eines_kerns %.2f (von %d Kernen: %.2f %%)" % (wall, cpu_pct, ncpu, cpu_pct / ncpu))
    print("METRIC nachrichten_aus_pro_s %s ein_pro_s %s (aus dem Hub-Log, STAT-Zeilen)" % (out_rates, in_rates))
    print("METRIC je_client_creatures/pos/ponies_in_%ds %s" % (DURATION, per_client))
    for ln in stats[-3:]:
        print("INFO " + ln)
    check("Hub-CPU unter 5 %% (eines Kerns) ueber %.0f s mit 3 Clients und 2 bespielten Revieren" % DURATION, cpu_pct < 5.0, "%.2f %%" % cpu_pct)
    check("Nachrichtenrate aus dem Hub unter 200/s (Log-Zaehlung, alle Clients zusammen)", bool(out_rates) and max(out_rates) < 200.0, "max %.0f/s" % (max(out_rates) if out_rates else -1))
    check("beide Reviere liefen (Creatures bei allen drei Clients angekommen)", all(v[0] > DURATION * 5 for v in per_client.values()), str(per_client))

    # --- Verbindungsverlust: Cleo bricht abrupt ab (ohne leave) ---
    ea0 = a.last_entry("creatures", 0)
    c.stop()
    c.c.close()     # abrupt (ohne leave-Nachricht)
    time.sleep(1.5)
    before = a.count("creatures")
    time.sleep(2.0)
    after = a.count("creatures")
    check("Cleo weg: Revier 1 laeuft fuer Anna und Ben weiter (kein Einfrieren)", after - before >= 15, "%d Meldungen in 2 s" % (after - before))
    with a.c.cv:
        recent = [m for _, m in a.c.msgs[-40:] if m.get("t") == "creatures"]
    dup = any(len({e[0] for e in m["list"]}) != len(m["list"]) for m in recent)
    check("kein Doppel: je Meldung hoechstens ein Eintrag je Kreatur", not dup, "")
    roster = [m for _, m in a.c.msgs if m.get("t") == "players" and m.get("event") == "leave"]
    check("Cleos Austritt bei Anna gemeldet", bool(roster) and roster[-1]["player"]["name"] == "Cleo", "")

    # --- Reconnect uebernimmt den Hub-Zustand ---
    # Zustand aendern, waehrend Anna getrennt ist: Ben haut zu (HP), steigt auf ein Pony (Reiter)
    a.stop()
    a.c.close()
    time.sleep(1.0)
    b.vx = b.vz = 0.0
    time.sleep(0.4)
    e = b.last_entry("creatures", 0)
    b.x, b.z = e[1] + 1.0, e[2]
    time.sleep(0.5)
    b.c.msgs.clear()
    b.c.send(t="chit", i=0, dmg=2)
    h1 = b.c.of("chit", timeout=2.0)
    hp_mid = h1["hp"] if h1 and h1["ok"] else None
    # Pony: Ben geht hin, bleibt ruhig (PW_SIM_SPEED=20: 15 s Wartezeit = 5 min Ponyzeit), fuettert 5x, steigt auf und reitet 5 m weiter
    time.sleep(0.5)
    pe = b.last_entry("ponies", 0)
    b.x, b.z = pe[1] + 1.0, pe[2]
    time.sleep(15.0)
    fed = 0
    for k in range(5):
        b.c.send(t="pfeed", i=0)
        r = b.c.of("pfeed", timeout=2.0, i=0)
        fed += 1 if r and r["ok"] else 0
        time.sleep(0.1)
    b.c.send(t="pmount", i=0)
    mnt = b.c.of("pride", timeout=2.0, rider=b.id)
    b.vx = 2.0
    time.sleep(2.5)
    b.vx = 0.0
    time.sleep(0.6)
    print("INFO waehrend der Trennung: Kreatur hp %s, Pony gefuettert %d, Reiter Ben %s, Ben/Pony bei (%.1f, %.1f)" % (hp_mid, fed, bool(mnt), b.x, b.z))
    a2 = Player("Anna", "aaaa1111", 100.0, 100.0)   # Reconnect mit derselben Kennung
    ws = {e[0]: e for e in a2.welcome["creatures"]}
    live = b.last_entry("creatures", 0)
    print("METRIC reconnect_welcome_kreatur0 %s live_bei_ben %s hp_nach_treffer %s" % (ws[0], live, hp_mid))
    check("Reconnect: Anna sieht die waehrend der Trennung geaenderte HP der Kreatur (hp %s)" % hp_mid, hp_mid == 4 and ws[0][6] == 4, "welcome hp %s" % ws[0][6])
    check("Reconnect: Position der Kreatur aus welcome weicht von der Live-Stelle <= 1,0 m ab", live is not None and math.hypot(ws[0][1] - live[1], ws[0][2] - live[2]) <= 1.0, "%s gegen %s" % (ws[0][1:3], live[1:3] if live else None))
    pw0 = a2.welcome["ponies"][0]
    live_p = b.last_entry("ponies", 0)
    print("METRIC reconnect_welcome_pony %s live_bei_ben %s" % (pw0, live_p))
    check("Reconnect: Anna sieht den Reiter (Ben), Futterzaehler 5 und die Stelle des Ponys (<= 1,0 m von der Live-Stelle)", mnt is not None and pw0[7] == b.id and pw0[6] == 5 and live_p is not None and math.hypot(pw0[1] - live_p[1], pw0[2] - live_p[2]) <= 1.0, "welcome %s" % (pw0,))
    a2.stop(); b.stop()
finally:
    hub.terminate()
    hub.wait(10)
tb = log.read_text()
check("kein Traceback im Hub-Log", "Traceback" not in tb, tb[-300:] if "Traceback" in tb else "")
print("T135 OK" if fails == 0 else "T135 ROT (%d)" % fails)
sys.exit(1 if fails else 0)
