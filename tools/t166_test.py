#!/usr/bin/env python3
"""T166: Beute im Hub. Zwei Bot-Clients (Anna, Ben). Jede der fuenf Arten laesst beim Tod genau ihre Beute (chit mit loot-Kennung, Tabelle); Anna nimmt sie
(loot ok + item/n, loot_gone an alle), Bens zweiter Versuch meldet "schon genommen"; zu weit weg wird abgelehnt; hoechstens 20 liegen (die aelteste faellt
weg). Raeucherwerk (Modul incense): eine Nachtkreatur 8 m daneben greift 60 s nicht an, danach wieder (Gegenprobe). Aufruf: t166_test.py"""
import math
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from hub_test import C, wait_listening

HERE = Path(__file__).resolve().parent.parent
PORT = 18804
CREATE = {"seed": 7, "gen": {"size_m": 1100.0, "resolution": 257, "max_height_m": 110.0, "sea_fraction": 0.4}}
G41 = "1" * (41 * 41)
G19 = "1" * (19 * 19)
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
        self.x, self.z = x, z
        self.run = True
        threading.Thread(target=self._pos, daemon=True).start()

    def _pos(self):
        while self.run:
            try:
                self.c.send(t="pos", x=self.x, y=5.0, z=self.z, yaw=0.0, pitch=0.0, st="walk", lr=0.0, sh=False, dw=False)
            except OSError:
                return
            time.sleep(0.1)   # 10 Hz wie der Client (T314: mit 20 Hz plus den Schuessen auf den skalierten Riesen reisst die Grenze RATE_PER_S)

    def of_type(self, t, since=0.0):
        with self.c.cv:
            return [(ts, m) for ts, m in self.c.msgs if m.get("t") == t and ts >= since]


def wait_for(fn, timeout):
    t0 = time.time()
    while time.time() - t0 < timeout:
        v = fn()
        if v:
            return v
        time.sleep(0.02)
    return None


D = Path(tempfile.mkdtemp())
env = dict(os.environ, PW_BIND="127.0.0.1", PW_HUB_PORT=str(PORT), PW_DATA=str(D), WORLD_testwelt="test", PW_DODGE="0")
hub = subprocess.Popen([sys.executable, str(HERE / "hub.py")], env=env, stderr=open(D / "hub.log", "a"))
KINDS = [("", "Nachtkreatur", "shadow_tooth", 1), ("wolf", "Schattenwolf", "wolf_pelt", 1), ("runner", "Steinlaeufer", "stone_shard", 2), ("guard", "Waechter", "old_coin", 1), ("giant", "Bergriese", "rock_heart", 1)]
try:
    wait_listening(PORT)
    a = Player("Anna", "aaaa1111", 3000.0, 3000.0, create=True)
    lst = []
    for k, (kind, _, _, _) in enumerate(KINDS):
        d = {"kind": kind, "hx": 200.0 * k, "hz": 0.0, "x": 200.0 * k, "z": 0.0, "yaw": 0.0, "grid": G41 if kind in ("guard", "wolf", "giant") else G19}
        if kind == "guard":
            d.update(site="r1", gx=200.0 * k, gz=0.0, awake=True)
        lst.append(d)
    lst.append({"kind": "", "hx": 1208.0, "hz": 0.0, "x": 1208.0, "z": 0.0, "yaw": 0.0, "grid": G19})   # 5: fuer das Raeucherwerk (8 m daneben)
    lst.append({"kind": "", "hx": 1500.0, "hz": 0.0, "x": 1500.0, "z": 0.0, "yaw": 0.0, "grid": G19})   # 6: fuer "zu weit weg"
    a.c.send(t="creature_init", list=lst)
    a.c.of("creatures", timeout=2.0)
    a.c.send(t="world_request", what="time", day=0, hour=22.0)   # nachts (Wolf sichtbar)
    time.sleep(1.0)
    b = Player("Ben", "bbbb2222", 3000.0, 3010.0)
    time.sleep(0.5)
    table = []
    for k, (kind, name, item, n) in enumerate(KINDS):
        a.x, a.z = 200.0 * k + 6.0, 3.0
        b.x, b.z = 200.0 * k + 6.0, 6.0
        time.sleep(0.4)
        t0 = time.time()
        killed = None
        for shot in range(30):
            a.c.send(t="arrow_hit", i=k, dmg=3)
            r = wait_for(lambda: [m for ts, m in a.of_type("chit", t0) if m.get("i") == k and m.get("killed")], 0.3)
            if r:
                killed = r[0]
                break
        lid = killed.get("loot") if killed else None
        if killed:   # beide gehen zur Beute
            a.x, a.z = killed["x"] + 0.5, killed["z"]
            b.x, b.z = killed["x"] - 0.5, killed["z"]
            time.sleep(0.3)
        bseen = wait_for(lambda: [m for ts, m in b.of_type("chit", t0) if m.get("i") == k and m.get("loot") == lid], 1.0) if lid else None
        t1 = time.time()
        a.c.send(t="loot_take", id=lid)
        ra = wait_for(lambda: [m for ts, m in a.of_type("loot", t1) if m.get("id") == lid], 2.0)
        gone_b = wait_for(lambda: [m for ts, m in b.of_type("loot_gone", t1) if m.get("id") == lid], 2.0)
        b.c.send(t="loot_take", id=lid)
        rb = wait_for(lambda: [m for ts, m in b.of_type("loot", t1) if m.get("id") == lid], 2.0)
        got = (ra[0]["item"], ra[0]["n"]) if ra and ra[0].get("ok") else None
        table.append("%s -> %s" % (name, got))
        check("T166 %s laesst %s x%d fallen, Ben sieht dieselbe Kennung, Anna nimmt sie" % (name, item, n), killed is not None and bool(bseen) and got == (item, n), "%s / %s" % (lid, got))
        check("T166 %s: Ben bekommt den Wegfall, sein zweiter Versuch meldet 'schon genommen'" % name, bool(gone_b) and rb and not rb[0]["ok"] and rb[0]["reason"] == "schon genommen", str(rb and rb[0]))
    print("METRIC beute je art: %s" % "; ".join(table))

    # zu weit weg: Anna 30 m von einer frischen Beute (Kreatur 6)
    a.x, a.z = 1506.0, 3.0
    time.sleep(0.4)
    t0 = time.time()
    r = None
    while time.time() - t0 < 8:
        a.c.send(t="arrow_hit", i=6, dmg=3)
        r = wait_for(lambda: [m for ts, m in a.of_type("chit", t0) if m.get("i") == 6 and m.get("killed")], 0.4)
        if r:
            break
    lid = r[0].get("loot") if r else None
    a.x = (r[0]["x"] if r else 1500.0) + 30.0
    time.sleep(0.4)
    t1 = time.time()
    a.c.send(t="loot_take", id=lid)
    rf = wait_for(lambda: [m for ts, m in a.of_type("loot", t1) if m.get("id") == lid], 2.0)
    a.x = r[0]["x"] if r else 1500.0
    a.z = r[0]["z"] if r else 0.0
    time.sleep(0.4)
    t2 = time.time()
    a.c.send(t="loot_take", id=lid)
    rn = wait_for(lambda: [m for ts, m in a.of_type("loot", t2) if m.get("id") == lid], 2.0)
    check("T166 zu weit weg (30 m): abgelehnt, die Beute bleibt liegen (danach aus der Naehe genommen)", lid is not None and rf and not rf[0]["ok"] and rf[0]["reason"] == "zu weit weg" and rn and rn[0]["ok"], "%s / %s" % (rf and rf[0], rn and rn[0]))
    # hoechstens 20 liegen: Beutebuch direkt (21 Tote)
    sys.path.insert(0, str(HERE))
    import hub as hubmod
    import creature_sim as csm
    class W:
        pass
    fw = W()
    fw.creatures = csm.CreatureSim([{"hx": 0.0, "hz": 0.0, "x": 0.0, "z": 0.0}])
    fw.loot, fw.loot_seq = {}, 0
    ids = [hubmod.Seg.drop_loot(fw, 0, float(k), 0.0) for k in range(21)]
    print("METRIC hoechstens 20: nach 21 Toten liegen %d, die aelteste (%s) ist weg: %s" % (len(fw.loot), ids[0], ids[0] not in fw.loot))
    check("T166 hoechstens 20 liegen, die aelteste verschwindet", len(fw.loot) == 20 and ids[0] not in fw.loot and ids[-1] in fw.loot, "%d" % len(fw.loot))

    # ---- Raeucherwerk: Nachtkreatur 5 (Heimat 1200, 0), Anna steht neben dem Raeucherwerk, die Kreatur 8 m daneben ----
    a.x, a.z = 1200.0, 0.0
    b.x, b.z = 3000.0, 3010.0
    time.sleep(0.3)
    a.c.send(t="module", op="place", id="incense", pos=[1200.0, 5.0, 0.0], rot=0, rid=1)
    pm = a.c.of("module", timeout=2.0)
    check("Raeucherwerk gesetzt (Modul incense im Hub)", pm is not None and pm.get("ok") and pm["piece"]["id"] == "incense", str(pm))
    t_inc = time.time()
    a.x, a.z = 1200.5, 0.0   # Anna am Raeucherwerk, die Kreatur 8 m daneben
    t0 = time.time()
    while time.time() - t_inc < 58.0:
        time.sleep(0.5)
    dmg_in = [m for ts, m in a.of_type("cdamage", t0)]
    near = [m for ts, m in a.of_type("creatures", t0) for e in m["list"] if e[0] == 5 and math.hypot(e[1] - 1200.0, e[2]) < 12.0 - 0.5]
    print("METRIC raeucherwerk: in %.0f s neben dem Raeucherwerk %d Schaden, Kreatur %d mal naeher als 11,5 m" % (time.time() - t0, len(dmg_in), len(near)))
    check("T166 Raeucherwerk: 58 s lang kein Angriff der Nachtkreatur", not dmg_in, "%d" % len(dmg_in))
    t1 = time.time()
    d2 = wait_for(lambda: a.of_type("cdamage", t1), 20.0)
    print("METRIC raeucherwerk: erster Angriff %.1f s nach dem Setzen" % ((d2[0][0] - t_inc) if d2 else -1))
    check("Gegenprobe: nach Ablauf (60 s) greift sie wieder an", bool(d2) and d2[0][0] - t_inc >= 59.0, "")
    a.run = b.run = False
finally:
    hub.terminate()
    hub.wait()
log = (D / "hub.log").read_text()
check("kein Traceback im Hub-Log", "Traceback" not in log, "")
print("T166 OK" if fails == 0 else "T166 ROT (%d)" % fails)
sys.exit(1 if fails else 0)
