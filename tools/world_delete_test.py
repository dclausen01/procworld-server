#!/usr/bin/env python3
"""T404: Welten auf dem Hub loeschen. Alles ueber TCP/JSON-Zeilen gegen einen echten Hub-Prozess mit Wegwerf-Daten.
 1 Welt-Passwort statt Anlege-Passwort: abgelehnt, Welt, Eintrag in hub_worlds.json und Ordner bleiben.
 2 Falscher Name / unbekannte Welt / ungueltiger Name: nichts passiert.
 3 Welt mit 2 verbundenen Clients: abgelehnt mit "Es spielen noch 2 Mitspieler"; nach dem Verlassen erlaubt.
 4 Loeschen mit Anlege-Passwort: Eintrag weg, Ordner weg, Liste ohne die Welt, andere Welten (.env und angelegte) unveraendert (Module vorher/nachher).
 5 Beitritt auf die geloeschte Welt: "Diese Welt gibt es nicht mehr", Antwort in <= 3 s (kein Timeout); Welt bleibt weg, auch nach 6 s Tickerlauf (keine Sperrdatei).
 6 Welt aus der .env: nicht loeschbar. Einzige Welt: "Das ist die letzte Welt".
 7 Neustart: geloeschte Welt bleibt weg, die uebrigen laufen. Kein Passwort im Log.
Aufruf: world_delete_test.py [--hub PFAD/hub.py]   (Gegenprobe: Hub vor T404 -> rot)"""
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
OLD = {"hauptwelt": "pw-haupt", "testwelt": "test"}
CREATE_PW = "anlegen-darf-ich"
SECRETS = ["geheim1", "pw-haupt", CREATE_PW, "falschesAnlegePw"]
fails = 0
procs = []


def check(name, ok, info=""):
    global fails
    print("CHECK %s %s %s" % (name, "OK  " if ok else "FAIL", info), flush=True)
    fails += 0 if ok else 1


def start_hub(port, d, old=OLD):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("WORLD_", "PW_"))}
    env.update(PW_BIND="127.0.0.1", PW_HUB_PORT=str(port), PW_DATA=str(d), PW_DODGE="0", PW_CREATE_PW=CREATE_PW)
    env.update({"WORLD_" + k: v for k, v in old.items()})
    log = open(Path(d) / "hub.log", "a")
    p = subprocess.Popen([sys.executable, str(HUB)], env=env, stderr=log, stdout=log, cwd=str(HUB.parent))
    procs.append(p)
    if not wait_listening(port):
        raise SystemExit("Hub startet nicht")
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
    return sorted(w["name"] for w in r["worlds"]) if r else None


def req(port, t, conn=None, **kw):
    c = conn or C("127.0.0.1", port)
    c.send(t=t, **kw)
    r = c.of(t, timeout=5.0)
    if conn is None:
        c.close()
    return r or {"ok": False, "reason": "keine Antwort", "worlds": []}


def create(port, welt, pw="geheim1"):
    return req(port, "world_create", welt=welt, passwort=pw, anlege_pw=CREATE_PW, seed=4242, gen=GEN, name="Lehrer")


def delete(port, welt, anlege=CREATE_PW):
    return req(port, "world_delete", welt=welt, anlege_pw=anlege, name="Lehrer")


def join(port, welt, pw, name, pid):
    c = C("127.0.0.1", port)
    c.send(t="join", welt=welt, passwort=pw, name=name, pid=pid)
    w = c.of("welcome", timeout=4.0)
    r = c.of("reject", timeout=0.2) if w is None else None
    return c, w, r


def modules(d, n):
    p = Path(d) / n / "save.json"
    if not p.is_file():
        return None
    return len((json.loads(p.read_text()).get("builder") or {}).get("pieces", []))


def seed_old(d):
    sys.path.insert(0, str(HERE))
    import hub as hubmod
    for i, n in enumerate(OLD):
        st = hubmod.skeleton(100 + i, GEN)
        st["builder"] = {"pieces": [{"uid": k, "seg": "0_0", "id": "floor", "pos": [4.0 + 3 * k, 3.0, 4.0], "rot": 0, "cell": "floor:%d:12:8:0" % (8 + 6 * k), "by": "Alt#alt00000"} for k in range(i + 2)], "next_uid": i + 2}
        (Path(d) / n).mkdir(parents=True)
        (Path(d) / n / "save.json").write_text(json.dumps(st))


def reg(d):
    p = Path(d) / "hub_worlds.json"
    return json.loads(p.read_text()) if p.is_file() else {}


try:
    P = 18961
    d = Path(tempfile.mkdtemp())
    seed_old(d)
    hp = start_hub(P, d)
    check("0 Ausgang: Neuland und Zweitwelt angelegt", create(P, "Neuland").get("ok") and create(P, "Zweitwelt").get("ok") and names(P) == ["Neuland", "Zweitwelt", "hauptwelt", "testwelt"], str(names(P)))
    mods_before = {n: modules(d, n) for n in ["hauptwelt", "testwelt", "Zweitwelt"]}
    check("0 Messbasis: Module in hauptwelt/testwelt (2/3), Zweitwelt 0", mods_before == {"hauptwelt": 2, "testwelt": 3, "Zweitwelt": None} or mods_before["hauptwelt"] == 2 and mods_before["testwelt"] == 3, str(mods_before))

    # 1 Welt-Passwort
    r = delete(P, "Neuland", anlege="geheim1")
    check("1 mit Welt-Passwort abgelehnt (Rechte fehlen)", r.get("ok") is False and "Rechte fehlen" in r.get("reason", ""), r.get("reason", ""))
    check("1 Welt, Eintrag und Ordner bleiben", "Neuland" in (names(P) or []) and "Neuland" in reg(d) and (d / "Neuland" / "save.json").is_file(), "")
    # 2 Grenzfaelle
    for welt, want in [("../boese", "ungueltig"), ("Gibtsnicht", "gibt es nicht"), ("ab", "ungueltig")]:
        r = delete(P, welt)
        check("2 '%s' ohne Wirkung (%s)" % (welt, want), r.get("ok") is False and want in r.get("reason", ""), r.get("reason", ""))
    check("2 Liste und Ordner unveraendert", names(P) == ["Neuland", "Zweitwelt", "hauptwelt", "testwelt"] and sorted(reg(d)) == ["Neuland", "Zweitwelt"], str(names(P)))
    # 3 Mitspieler
    a, wa, ra = join(P, "Neuland", "geheim1", "Anna", "aaaa1111")
    b, wb, rb = join(P, "Neuland", "geheim1", "Ben", "bbbb2222")
    check("3 zwei Clients in Neuland", wa is not None and wb is not None, str(ra or rb))
    r = delete(P, "Neuland")
    check("3 abgelehnt: 'Es spielen noch 2 Mitspieler'", r.get("ok") is False and "Es spielen noch 2 Mitspieler" in r.get("reason", ""), r.get("reason", ""))
    check("3 Welt noch da (Eintrag, Ordner, Liste)", "Neuland" in reg(d) and (d / "Neuland").is_dir() and "Neuland" in (names(P) or []), "")
    a.close()
    time.sleep(0.8)
    r = delete(P, "Neuland")
    check("3 mit einem Mitspieler: noch immer abgelehnt (1 Mitspieler)", r.get("ok") is False and "1 Mitspieler" in r.get("reason", ""), r.get("reason", ""))
    b.close()
    time.sleep(1.2)
    # 4 Loeschen
    r = delete(P, "Neuland")
    check("4 nach dem Verlassen: geloescht", r.get("ok") is True and r.get("welt") == "Neuland", r.get("reason", ""))
    check("4 Eintrag in hub_worlds.json weg, Ordner weg", "Neuland" not in reg(d) and not (d / "Neuland").exists(), str(sorted(reg(d))))
    check("4 Liste ohne Neuland (Antwort und neue Verbindung)", "Neuland" not in [w["name"] for w in r.get("worlds", [])] and names(P) == ["Zweitwelt", "hauptwelt", "testwelt"], str(names(P)))
    mods_after = {n: modules(d, n) for n in ["hauptwelt", "testwelt", "Zweitwelt"]}
    check("4 andere Welten unveraendert (Module vorher/nachher)", mods_after == mods_before and "Zweitwelt" in reg(d), "%s -> %s" % (mods_before, mods_after))
    # 5 Beitritt
    t0 = time.time()
    c = C("127.0.0.1", P)
    c.send(t="join", welt="Neuland", passwort="geheim1", name="Anna", pid="aaaa1111")
    rj = c.of("reject", timeout=4.0)
    dt = time.time() - t0
    w = None
    check("5 Beitritt: 'Diese Welt gibt es nicht mehr' in <= 3 s", w is None and rj is not None and "gibt es nicht mehr" in rj["reason"] and dt <= 3.0, "%.2f s, %s" % (dt, rj and rj["reason"]))
    c.close()
    time.sleep(6.0)
    check("5 nach 6 s Tickerlauf: Ordner bleibt weg (keine Sperrdatei, kein Speichern)", not (d / "Neuland").exists(), "")
    # 6 .env-Welt, letzte Welt
    r = delete(P, "testwelt")
    check("6 .env-Welt nicht loeschbar", r.get("ok") is False and ".env" in r.get("reason", "") and (d / "testwelt" / "save.json").is_file(), r.get("reason", ""))
    stop_hub(hp)
    d2 = Path(tempfile.mkdtemp())
    seed_old(d2)
    hp2 = start_hub(P + 1, d2, old={"hauptwelt": "pw-haupt"})
    r = delete(P + 1, "hauptwelt")
    check("6 einzige Welt: 'Das ist die letzte Welt', nichts gelöscht".replace("ö", "oe"), r.get("ok") is False and "letzte Welt" in r.get("reason", "") and (d2 / "hauptwelt" / "save.json").is_file(), r.get("reason", ""))
    stop_hub(hp2)
    # 7 Neustart
    hp = start_hub(P, d)
    check("7 nach Neustart: Neuland bleibt weg, die uebrigen laufen", names(P) == ["Zweitwelt", "hauptwelt", "testwelt"], str(names(P)))
    z, wz, rz = join(P, "Zweitwelt", "geheim1", "Anna", "aaaa1111")
    check("7 Zweitwelt: Passwort greift weiter", wz is not None, str(rz))
    z.close()
    stop_hub(hp)
    log = (d / "hub.log").read_text(errors="replace") + (d2 / "hub.log").read_text(errors="replace")
    leaked = [s for s in SECRETS if s in log]
    check("7 kein Passwort im Log, Loeschen steht im Log", not leaked and "WELT GELOESCHT Neuland" in log, str(leaked))
    shutil.rmtree(d, ignore_errors=True)
    shutil.rmtree(d2, ignore_errors=True)
finally:
    for p in procs:
        if p.poll() is None:
            p.kill()

print("WELT-LOESCHEN %s (%d Fehler)" % ("OK" if fails == 0 else "ROT", fails))
sys.exit(1 if fails else 0)
