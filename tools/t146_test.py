#!/usr/bin/env python3
"""T146: Weltregie nur mit Zustimmung aller Spieler. Allein -> sofort; 2 Ja + 1 Nein -> abgelehnt; 3 Ja -> geaendert bei allen;
Schweigen -> nach Countdown abgelehnt; zweiter Antrag waehrend einer Abstimmung abgelehnt; Antragsteller geht -> verfaellt. Eigener Hub, Wegwerf-Daten."""
import os, subprocess, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from hub_test import C, wait_listening

HERE = Path(__file__).resolve().parent.parent
PORT = 18799
CREATE = {"seed": 7, "gen": {"size_m": 1100.0, "resolution": 257, "max_height_m": 110.0, "sea_fraction": 0.4}}
fails = 0

def check(name, ok, info=""):
    global fails
    print("CHECK %s %s %s" % (name, "OK  " if ok else "FAIL", info))
    fails += 0 if ok else 1

def join(name, pid, create=False):
    c = C("127.0.0.1", PORT)
    m = dict(t="join", name=name, welt="testwelt", passwort="test", pid=pid)
    if create:
        m["create"] = CREATE
    c.send(**m)
    return c, c.of("welcome")

def hour_of(c):
    c.msgs.clear()
    return c.of("time", timeout=3.0)

D = Path(tempfile.mkdtemp())
env = dict(os.environ, PW_BIND="127.0.0.1", PW_HUB_PORT=str(PORT), PW_DATA=str(D), WORLD_testwelt="test", PW_VOTE_S="3")
p = subprocess.Popen([sys.executable, str(HERE / "hub.py")], env=env, stderr=open(D / "hub.log", "a"))
try:
    wait_listening(PORT)
    a, _ = join("Anna", "aaaa1111", create=True)
    # allein: sofort
    a.send(t="world_request", what="time", day=0, hour=20.0)
    r = a.of("world_result"); s = a.of("world_set")
    t = a.of("time")
    check("allein verbunden: sofort geaendert, keine Rueckfrage", r and r["ok"] and s and s["what"] == "time" and t and abs(t["hour"] - 20.0) < 0.1, str(t))
    b, _ = join("Ben", "bbbb2222"); c, _ = join("Cleo", "cccc3333")
    for x in (a, b, c):
        x.msgs.clear()
    # 2 Ja, 1 Nein
    a.send(t="world_request", what="time", day=0, hour=6.0)
    va, vb, vc = b.of("world_vote"), c.of("world_vote"), None
    check("Rueckfrage an die anderen (Text, Name, Countdown)", va and "06:00" in va["text"] and va["by"] == "Anna" and va["secs"] == 3.0 and a.of("world_wait") is not None, str(va))
    b.send(t="world_answer", vid=va["vid"], yes=True)
    c.send(t="world_answer", vid=vb["vid"], yes=False)
    ra = a.of("world_result")
    t = hour_of(a)
    check("ein Nein -> abgelehnt mit Namen, Zeit unveraendert", ra and not ra["ok"] and "Cleo" in ra["reason"] and t["hour"] > 19.0, str(ra))
    check("auch die anderen erfahren das Ergebnis", b.of("world_result") is not None)
    # drei Ja
    for x in (a, b, c):
        x.msgs.clear()
    b.send(t="world_request", what="season", i=0, day=3, hour=9.0)
    v1, v2 = a.of("world_vote"), c.of("world_vote")
    # zweiter Antrag waehrend offener Abstimmung
    c.send(t="world_request", what="weather", kind="rain")
    rr = c.of("world_result")
    check("zweiter Antrag waehrend einer Abstimmung abgelehnt", rr and not rr["ok"] and "schon eine Abstimmung" in rr["reason"], str(rr))
    a.send(t="world_answer", vid=v1["vid"], yes=True); c.send(t="world_answer", vid=v2["vid"], yes=True)
    res = [x.of("world_result") for x in (a, b, c)]
    sets = [x.of("world_set") for x in (a, b, c)]
    check("alle Ja -> bei allen gesetzt (Jahreszeit)", all(r and r["ok"] for r in res) and all(s and s["what"] == "season" and s["i"] == 0 for s in sets), str(res))
    t = hour_of(c)
    check("Hub-Zeit auf Tag 3, 9 Uhr gesetzt", t["day"] == 3 and abs(t["hour"] - 9.0) < 0.2, str(t))
    # Schweigen
    for x in (a, b, c):
        x.msgs.clear()
    a.send(t="world_request", what="weather", kind="snow")
    b.of("world_vote"); c.of("world_vote")
    b.send(t="world_answer", vid=a.of("world_wait")["vid"], yes=True)
    ra = a.of("world_result", timeout=6.0)
    check("keine Antwort -> nach Countdown abgelehnt (Name genannt)", ra and not ra["ok"] and "keine Antwort von Cleo" in ra["reason"], str(ra))
    # Antragsteller geht
    for x in (b, c):
        x.msgs.clear()
    b.send(t="world_request", what="weather", kind="clear")
    c.of("world_vote"); b.close()
    rc = c.of("world_result")
    check("Antragsteller geht -> Antrag verfaellt", rc and not rc["ok"], str(rc))
    # Unsinn
    c.send(t="world_request", what="weather", kind="lava")
    check("ungueltiges Wetter abgelehnt", (c.of("world_result") or {}).get("ok") is False)
finally:
    p.terminate(); p.wait()
    log = (D / "hub.log").read_text()
    check("Hub-Log nennt Namen (WELTREGIE)", "WELTREGIE Anna beantragt" in log and "Cleo lehnt ab" in log and "Ben stimmt zu" in log, log[-300:])
sys.exit(1 if fails else 0)
