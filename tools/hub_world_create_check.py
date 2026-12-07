#!/usr/bin/env python3
"""T350: Welten auf dem Hub anlegen. Der Client fragt an ("world_create"), der HUB legt an (Ordner, save.json, Zugang als Hash).
Alles ueber den echten Spielweg (TCP, JSON-Zeilen) gegen einen echten Hub-Prozess mit eigenen Wegwerf-Daten.
 1 Liste: "worlds" vor dem Beitritt nennt die Welten aus der .env (hauptwelt, testwelt, klasse2, klasse3), ohne Passwoerter.
 2 Anlegen "Neuland": ok, data/Neuland/save.json mit Seed und Weltform; hub_worlds.json chmod 600 ohne Klartext-Passwort;
   die Welt steht OHNE Neustart in der Liste (gleiche und neue Verbindung).
 3 Passwort greift: zwei Clients kommen mit dem gesetzten Passwort hinein (Seed wie angelegt), ein falsches wird abgelehnt.
 4 Grenzfaelle (jeder aendert nichts: Liste und Datenordner wie vorher): "../boese", 2 und 25 Zeichen, "Testwelt" (Dublette zu testwelt),
   "neuland" (Dublette zu Neuland), Passwort mit 5 Zeichen, falsches Anlege-Passwort, Hub ohne PW_CREATE_PW (Rechte fehlen).
 5 Grenze 8 Welten: bis 8 anlegen geht, die 9. wird mit klarer Meldung abgelehnt.
 6 Neustart des Hubs: angelegte Welten bleiben, ihr Passwort greift weiter.
 7 Kein Passwort im Log; die vorhandenen Welten (save.json) sind inhaltlich unveraendert (Module, Kreaturen); .env des Repos unberuehrt.
Aufruf: hub_world_create_check.py [--hub PFAD/hub.py]   (Gegenprobe: Hub vor T350 -> rot)"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from hub_test import C, wait_listening

HERE = Path(__file__).resolve().parent.parent
HUB = Path(sys.argv[sys.argv.index("--hub") + 1]) if "--hub" in sys.argv else HERE / "hub.py"
GEN = {"size_m": 1100.0, "resolution": 257, "max_height_m": 110.0, "sea_fraction": 0.4, "islands": "types1"}
OLD = {"hauptwelt": "pw-haupt", "testwelt": "test", "klasse2": "pw-k2", "klasse3": "pw-k3"}
CREATE_PW = "anlegen-darf-ich"
SECRETS = ["geheim1", "pw-haupt", "pw-k2", "pw-k3", CREATE_PW, "falschesAnlegePw"]
fails = 0
procs = []


def check(name, ok, info=""):
    global fails
    print("CHECK %s %s %s" % (name, "OK  " if ok else "FAIL", info), flush=True)
    fails += 0 if ok else 1


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest() if Path(p).is_file() else None


def tree(d):
    """Welten-Bestand unter d: Ordner der obersten Ebene und der Zugang (hub_worlds.json). Staende in den Ordnern schreibt der Hub laufend
    (Uhrzeit, Verlauf); ob die alten Welten inhaltlich gleich bleiben, prueft Abschnitt 7 ueber Module und Kreaturen."""
    return {"dirs": sorted(p.name for p in Path(d).iterdir() if p.is_dir()), "zugang": sha(Path(d) / "hub_worlds.json")}


def content(p):
    """Module und Kreaturen eines Stands (das, was Spieler gebaut und erlebt haben)."""
    st = json.loads(Path(p).read_text())
    return json.dumps([st.get("builder"), st.get("creatures"), st.get("hub_segments"), st.get("ponies"), st.get("seed"), st.get("gen")], sort_keys=True)


def start_hub(port, d, create_pw=CREATE_PW):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("WORLD_", "PW_"))}
    env.update(PW_BIND="127.0.0.1", PW_HUB_PORT=str(port), PW_DATA=str(d), PW_DODGE="0")
    env.update({"WORLD_" + k: v for k, v in OLD.items()})
    if create_pw:
        env["PW_CREATE_PW"] = create_pw
    log = open(Path(d) / "hub.log", "a")
    p = subprocess.Popen([sys.executable, str(HUB)], env=env, stderr=log, stdout=log, cwd=str(HUB.parent))
    procs.append(p)
    if not wait_listening(port):
        raise SystemExit("Hub startet nicht (%s)" % (Path(d) / "hub.log"))
    return p


def stop_hub(p):
    p.terminate()
    try:
        p.wait(8)
    except subprocess.TimeoutExpired:
        p.kill()


def names(port):
    c = C("127.0.0.1", port)
    c.send(t="worlds")
    r = c.of("worlds")
    c.close()
    return [w["name"] for w in r["worlds"]] if r else None


def create(port, welt, pw="geheim1", anlege=CREATE_PW, seed=4242, conn=None):
    c = conn or C("127.0.0.1", port)
    c.send(t="world_create", welt=welt, passwort=pw, anlege_pw=anlege, seed=seed, gen=GEN, name="Lehrer")
    r = c.of("world_create", timeout=5.0)
    if conn is None:
        c.close()
    return r or {"ok": False, "reason": "keine Antwort", "worlds": []}


def join(port, welt, pw, name, pid):
    c = C("127.0.0.1", port)
    c.send(t="join", welt=welt, passwort=pw, name=name, pid=pid)
    w = c.of("welcome", timeout=4.0)
    r = c.of("reject", timeout=0.2) if w is None else None
    return c, w, r


def seed_old_worlds(d):
    """Vorhandene Welten mit Stand (wie auf dem Hub): Module und Kreaturen, damit 'unveraendert' etwas pruefen kann."""
    sys.path.insert(0, str(HERE))
    import hub as hubmod
    for i, n in enumerate(OLD):
        st = hubmod.skeleton(100 + i, GEN)
        st["builder"] = {"pieces": [{"uid": 0, "seg": "0_0", "id": "floor", "pos": [4.0, 3.0, 4.0], "rot": 0, "cell": "floor:8:12:8:0", "by": "Alt#alt00000"}], "next_uid": 1}
        (Path(d) / n).mkdir(parents=True)
        (Path(d) / n / "save.json").write_text(json.dumps(st))


env_file = HERE / ".env"
env_before = sha(env_file)
try:
    P = 18951
    d = Path(tempfile.mkdtemp())
    seed_old_worlds(d)
    old_hash = {n: content(d / n / "save.json") for n in OLD}
    hp = start_hub(P, d)

    # ---------- 1 Liste ----------
    c0 = C("127.0.0.1", P)
    c0.send(t="worlds")
    lst = c0.of("worlds")
    check("1 Liste vor dem Beitritt: die vier Welten aus der .env", lst is not None and sorted(w["name"] for w in lst["worlds"]) == sorted(OLD), str(lst)[:200])
    check("1 Liste ohne Passwoerter", lst is not None and not any(s in json.dumps(lst) for s in SECRETS), "")

    # ---------- 2 Anlegen ----------
    r = create(P, "Neuland", conn=c0)
    check("2 Neuland angelegt", r.get("ok") is True, r.get("reason", ""))
    sj = d / "Neuland" / "save.json"
    st = json.loads(sj.read_text()) if sj.is_file() else {}
    check("2 Datei auf dem Hub: data/Neuland/save.json mit Seed 4242 und Weltform", st.get("seed") == 4242 and st.get("gen") == GEN, str(st.get("seed")))
    reg = d / "hub_worlds.json"
    mode = oct(reg.stat().st_mode & 0o777) if reg.is_file() else "-"
    txt = reg.read_text() if reg.is_file() else ""
    check("2 Zugang in hub_worlds.json, chmod 600, ohne Klartext-Passwort", mode == "0o600" and "Neuland" in txt and "geheim1" not in txt, mode)
    check("2 Antwort nennt die neue Liste", "Neuland" in [w["name"] for w in r.get("worlds", [])], "")
    c0.send(t="worlds")
    again = c0.of("worlds")
    check("2 ohne Neustart in der Liste (gleiche Verbindung)", again is not None and "Neuland" in [w["name"] for w in again["worlds"]], "")
    check("2 ohne Neustart in der Liste (neue Verbindung)", "Neuland" in (names(P) or []), "")
    c0.close()

    # ---------- 3 Passwort greift ----------
    a, wa, ra = join(P, "Neuland", "geheim1", "Anna", "aaaa1111")
    check("3 erster Client kommt mit dem gesetzten Passwort hinein, Seed wie angelegt", wa is not None and wa.get("seed") == 4242, str(ra))
    b, wb, rb = join(P, "Neuland", "geheim1", "Ben", "bbbb2222")
    check("3 zweiter Client (Mitspieler) kommt hinein und sieht den ersten", wb is not None and [p["name"] for p in wb["players"]] == ["Anna"], str(rb))
    x, wx, rx = join(P, "Neuland", "geheim2", "Xaver", "xxxx3333")
    check("3 falsches Passwort abgelehnt", wx is None and rx is not None and "Passwort falsch" in rx["reason"], str(rx))
    for cc in (a, b, x):
        cc.close()

    # ---------- 4 Grenzfaelle ----------
    before_list = names(P)
    before_tree = tree(d)
    for welt, pw, anlege, want in [("../boese", "geheim1", CREATE_PW, "nur Buchstaben"), ("ab", "geheim1", CREATE_PW, "3 bis 24"),
                                   ("a" * 25, "geheim1", CREATE_PW, "3 bis 24"), ("Testwelt", "geheim1", CREATE_PW, "vergeben"),
                                   ("neuland", "geheim1", CREATE_PW, "vergeben"), ("Kurzpass", "12345", CREATE_PW, "zu kurz"),
                                   ("Fremdwelt", "geheim1", "falschesAnlegePw", "Rechte fehlen")]:
        r = create(P, welt, pw=pw, anlege=anlege)
        check("4 '%s' abgelehnt mit Meldung (%s)" % (welt[:12], want), r.get("ok") is False and want in r.get("reason", ""), r.get("reason", ""))
    check("4 nach allen Ablehnungen: Liste unveraendert", names(P) == before_list, str(names(P)))
    check("4 nach allen Ablehnungen: Datenordner unveraendert (nichts angelegt, auch nicht ausserhalb)", tree(d) == before_tree and not (d.parent / "boese").exists(), "")

    # ---------- 5 Grenze 8 ----------
    made = [create(P, "Welt %d" % k).get("ok") for k in range(1, 4)]   # 4 alt + Neuland + 3 = 8
    check("5 bis 8 Welten anlegen geht", made == [True, True, True] and len(names(P)) == 8, str(names(P)))
    before_tree = tree(d)
    r9 = create(P, "Welt neun")
    check("5 9. Welt abgelehnt mit klarer Meldung", r9.get("ok") is False and "hoechstens 8" in r9.get("reason", ""), r9.get("reason", ""))
    check("5 nach der Ablehnung: 8 Welten, Ordner unveraendert", len(names(P)) == 8 and tree(d) == before_tree, "")

    # ---------- 6 Neustart ----------
    stop_hub(hp)
    hp = start_hub(P, d)
    check("6 nach Neustart: angelegte Welten in der Liste", all(n in (names(P) or []) for n in ["Neuland", "Welt 1", "Welt 3"]), str(names(P)))
    a, wa, ra = join(P, "Neuland", "geheim1", "Anna", "aaaa1111")
    check("6 nach Neustart: Passwort greift weiter", wa is not None and wa.get("seed") == 4242, str(ra))
    a.close()
    stop_hub(hp)

    # ---------- 4b Hub ohne Anlege-Freigabe ----------
    d2 = Path(tempfile.mkdtemp())
    seed_old_worlds(d2)
    hp2 = start_hub(P + 1, d2, create_pw="")
    t2 = tree(d2)
    r = create(P + 1, "Sowieso")
    check("4 Hub ohne PW_CREATE_PW: Rechte fehlen, nichts angelegt", r.get("ok") is False and "Rechte fehlen" in r.get("reason", "") and tree(d2) == t2, r.get("reason", ""))
    stop_hub(hp2)

    # ---------- 7 Log, alte Welten, .env ----------
    log = (d / "hub.log").read_text(errors="replace") + (d2 / "hub.log").read_text(errors="replace")
    leaked = [s for s in SECRETS if s in log]
    check("7 kein Passwort im Log", not leaked and "WELT ANGELEGT Neuland" in log, str(leaked))
    same = {n: content(d / n / "save.json") == old_hash[n] for n in OLD}
    check("7 hauptwelt, testwelt, klasse2, klasse3: Module, Kreaturen, Ponys, Seed und Weltform unveraendert", all(same.values()), str(same))
    check("7 .env des Repos unberuehrt", sha(env_file) == env_before, str(env_before))
    shutil.rmtree(d, ignore_errors=True)
    shutil.rmtree(d2, ignore_errors=True)
finally:
    for p in procs:
        if p.poll() is None:
            p.kill()

print("HUB-WORLD-CREATE %s (%d Fehler)" % ("OK" if fails == 0 else "ROT", fails))
sys.exit(1 if fails else 0)
