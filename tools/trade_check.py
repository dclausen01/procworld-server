#!/usr/bin/env python3
"""T420: Koop-Handel im Hub. Drei Clients gegen einen eigenen Hub (Wegwerf-Daten). Die Waren-Buchhaltung der Spieler ist hier ein Modell des Client-Protokolls
(Pfand beim Bestaetigen, Rueckgabe bei jedem Abbruch; dasselbe Protokoll wie scripts/trade.gd) - die Summen zeigen, dass der Hub nie dupliziert oder verliert.
Aufruf: trade_check.py"""
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from hub_test import C, wait_listening

HERE = Path(__file__).resolve().parent.parent
PORT = 18814
CREATE = {"seed": 7, "gen": {"size_m": 1100.0, "resolution": 257, "max_height_m": 110.0, "sea_fraction": 0.4}}
fails = 0


def check(name, ok, info=""):
    global fails
    print("CHECK %s %s %s" % (name, "OK  " if ok else "FAIL", info))
    fails += 0 if ok else 1


class P:
    """Ein Spieler: Verbindung + Inventar-Modell mit Pfand (Protokoll wie scripts/trade.gd: Pfand beim Bestaetigen, zurueck bei jedem Abbruch/Angebotswechsel)."""
    def __init__(self, name, pid, inv, x, z, create=False):
        self.c = C("127.0.0.1", PORT)
        m = dict(t="join", name=name, welt="testwelt", passwort="test", pid=pid)
        if create:
            m["create"] = CREATE
        self.c.send(**m)
        self.id = self.c.of("welcome")["id"]
        self.name = name
        self.inv = dict(inv)
        self.esc = None
        self.esc_rev = -1
        self.rev = 0
        self.mine = None
        self.done = []
        self.ends = []
        self.naks = []
        self.state = None
        self.moveto(x, z)

    def moveto(self, x, z):
        self.c.send(t="pos", x=x, y=5.0, z=z, yaw=0.0, pitch=0.0, st="walk", lr=0.0, sh=False, dw=False)
        time.sleep(0.15)

    def total(self):
        t = dict(self.inv)
        if self.esc:
            t[self.esc[0]] = t.get(self.esc[0], 0) + self.esc[1]
        return t

    def give_back(self):
        if self.esc:
            self.inv[self.esc[0]] = self.inv.get(self.esc[0], 0) + self.esc[1]
            self.esc = None

    def offer(self, item, n):
        self.mine = (item, n)
        self.c.send(t="trade_offer", item=item, n=n)

    def confirm(self, rev=None):
        item, n = self.mine
        can = self.inv.get(item, 0) >= n
        if can and self.esc is None:
            self.inv[item] -= n
            self.esc = (item, n)
            self.esc_rev = self.rev if rev is None else rev
        self.c.send(t="trade_confirm", item=item, n=n, rev=self.rev if rev is None else rev, can=can)

    def pump(self, wait=0.5):
        time.sleep(wait)
        with self.c.cv:
            msgs = [m for _, m in self.c.msgs if str(m.get("t", "")).startswith("trade_")]
            self.c.msgs = [x for x in self.c.msgs if not str(x[1].get("t", "")).startswith("trade_")]
        for m in msgs:
            t = m["t"]
            if t == "trade_state":
                self.rev = m["rev"]
                self.state = m
                if self.esc and m["rev"] > self.esc_rev:
                    self.give_back()
            elif t == "trade_nak":
                self.naks.append(m["reason"])
                self.give_back()
            elif t == "trade_done":
                self.inv[m["get"]["item"]] = self.inv.get(m["get"]["item"], 0) + m["get"]["n"]
                self.esc = None
                self.done.append(m)
            elif t == "trade_end":
                self.ends.append(m)
                if not m["ok"]:
                    self.give_back()
            else:
                self.extra = getattr(self, "extra", []) + [m]
        return msgs

    def last(self, t):
        return None


def start(D):
    env = dict(os.environ, PW_BIND="127.0.0.1", PW_HUB_PORT=str(PORT), PW_DATA=str(D), WORLD_testwelt="test")
    h = subprocess.Popen([sys.executable, str(HERE / "hub.py")], env=env, stderr=open(D / "hub.log", "a"))
    wait_listening(PORT)
    return h


def open_trade(a, b):
    a.c.send(t="trade_req", to=b.id)
    time.sleep(0.2)
    b.c.send(t="trade_answer", yes=True)
    a.pump(0.4)
    b.pump(0.1)


def grab(p, t):
    with p.c.cv:
        out = [m for _, m in p.c.msgs if m.get("t") == t]
        p.c.msgs = [x for x in p.c.msgs if x[1].get("t") != t]
    return out


D = Path(tempfile.mkdtemp())
hub = start(D)
try:
    anna = P("Anna", "aaaa1111", {"wood": 12, "bread": 1}, 100.0, 100.0, create=True)
    bert = P("Bert", "bbbb2222", {"wood": 3, "bread": 7}, 103.0, 100.0)
    cleo = P("Cleo", "cccc3333", {"stone": 4}, 105.0, 100.0)   # 5 m von Anna, 2 m von Bert
    tot0 = {"wood": 15, "bread": 8}
    # --- Anfrage: 3 m ja, 5 m nein; Ablehnen bewegt nichts
    anna.c.send(t="trade_req", to=cleo.id)
    time.sleep(0.3)
    e = grab(anna, "trade_end")
    ask_c = grab(cleo, "trade_ask")
    check("Anfrage in 5 m: abgewiesen (Meldung 'zu weit weg'), bei Cleo kommt keine Anfrage an", len(e) == 1 and not e[0]["ok"] and "weit" in e[0]["reason"].lower() and not ask_c, str(e[0]["reason"] if e else None))
    anna.c.send(t="trade_req", to=bert.id)
    time.sleep(0.3)
    ask = grab(bert, "trade_ask")
    wait = grab(anna, "trade_wait")
    check("Anfrage in 3 m: Bert bekommt trade_ask (Name Anna, 15 s), Anna trade_wait", len(ask) == 1 and ask[0]["name"] == "Anna" and ask[0]["secs"] == 15.0 and len(wait) == 1, str(ask))
    cleo.c.send(t="trade_req", to=anna.id)
    time.sleep(0.3)
    eb = grab(cleo, "trade_end")
    check("Anna ist schon im Handel: Cleo wird abgewiesen (beschaeftigt)", len(eb) == 1 and "eschaeftigt" in eb[0]["reason"], str(eb[0]["reason"] if eb else None))
    bert.c.send(t="trade_answer", yes=False)
    time.sleep(0.3)
    ea, eb2 = grab(anna, "trade_end"), grab(bert, "trade_end")
    check("Esc/Ablehnen: beide erfahren das Ende, nichts bewegt sich", len(ea) == 1 and len(eb2) == 1 and not ea[0]["ok"] and anna.total() == {"wood": 12, "bread": 1} and bert.total() == {"wood": 3, "bread": 7}, str(ea[0]["reason"] if ea else None))
    # --- Tausch: 5 Holz gegen 2 Brot
    open_trade(anna, bert)
    anna.offer("wood", 5)
    bert.offer("bread", 2)
    anna.pump(0.4); bert.pump(0.1)
    check("beide Angebote sind in trade_state sichtbar, noch nichts bestaetigt", anna.state is not None and anna.state["offers"][str(anna.id)] == {"item": "wood", "n": 5} and anna.state["offers"][str(bert.id)] == {"item": "bread", "n": 2} and anna.state["ok"] == [], str(anna.state))
    anna.confirm()
    anna.pump(0.4)
    check("nur Anna bestaetigt: kein Tausch (trade_done fehlt), Anna hat Pfand 5 Holz", not anna.done and anna.esc == ("wood", 5) and anna.state["ok"] == [anna.id], "ok %s" % anna.state["ok"])
    bert.pump(0.1)
    bert.confirm()
    anna.pump(0.5); bert.pump(0.2)
    check("beide bestaetigt: Tausch in einem Schritt - Anna -5 Holz +2 Brot, Bert +5 Holz -2 Brot (exakt)", anna.inv == {"wood": 7, "bread": 3} and bert.inv == {"wood": 8, "bread": 5} and anna.esc is None and bert.esc is None, "Anna %s, Bert %s" % (anna.inv, bert.inv))
    tot = {k: anna.inv.get(k, 0) + bert.inv.get(k, 0) for k in ("wood", "bread")}
    check("Summen vorher/nachher identisch (keine Duplikate, nichts verloren)", tot == tot0, "%s -> %s" % (tot0, tot))
    check("beide bekommen genau ein trade_done (keine Doppelbuchung)", len(anna.done) == 1 and len(bert.done) == 1 and anna.done[0]["with"] == "Bert", "%d / %d" % (len(anna.done), len(bert.done)))
    a_inv, b_inv = dict(anna.inv), dict(bert.inv)
    # --- Abbruch nach Bestaetigung: Esc
    open_trade(anna, bert)
    anna.offer("wood", 2); bert.offer("bread", 1)
    anna.pump(0.3); bert.pump(0.1)
    anna.confirm(); anna.pump(0.3)
    held = anna.esc
    bert.c.send(t="trade_cancel")
    anna.pump(0.4); bert.pump(0.2)
    check("Abbruch (Bert Esc) nach Annas Bestaetigung: Annas Pfand kommt zurueck, 0 Aenderung bei beiden", held == ("wood", 2) and anna.inv == a_inv and bert.inv == b_inv and anna.esc is None and len(anna.done) == 1, "Anna %s, Bert %s" % (anna.inv, bert.inv))
    # --- Abbruch: einer geht auf 5 m
    open_trade(anna, bert)
    anna.offer("wood", 2); bert.offer("bread", 1)
    anna.pump(0.3); bert.pump(0.1)
    anna.confirm(); anna.pump(0.3)   # Anna hat ihr Pfand gegeben, Bert noch nicht bestaetigt
    held2 = anna.esc
    bert.moveto(105.5, 100.0)   # 5,5 m
    time.sleep(0.4)
    anna.pump(0.3); bert.pump(0.2)
    check("Abbruch (Bert geht auf 5,5 m): Anna hatte Pfand, jetzt zurueck, kein Tausch, 0 Aenderung bei beiden", held2 == ("wood", 2) and anna.inv == a_inv and bert.inv == b_inv and len(anna.done) == 1 and anna.ends and "weit" in anna.ends[-1]["reason"].lower(), "Anna %s, Bert %s, %s" % (anna.inv, bert.inv, anna.ends[-1]["reason"] if anna.ends else None))
    bert.moveto(103.0, 100.0)
    # --- Abbruch: Verbindung weg
    open_trade(anna, bert)
    anna.offer("wood", 2); bert.offer("bread", 1)
    anna.pump(0.3); bert.pump(0.1)
    anna.confirm(); anna.pump(0.3)
    bert.c.close()
    time.sleep(0.5)
    anna.pump(0.4)
    check("Abbruch (Bert verliert die Verbindung): Anna bekommt das Ende, Pfand zurueck, 0 Aenderung", anna.inv == a_inv and anna.esc is None and anna.ends and not anna.ends[-1]["ok"] and "Verbindung" in anna.ends[-1]["reason"], str(anna.ends[-1]["reason"] if anna.ends else None))
    bert = P("Bert", "bbbb2222", b_inv, 103.0, 100.0)
    # --- Bestand: Angebot ueber dem Bestand
    open_trade(anna, bert)
    anna.offer("wood", 50); bert.offer("bread", 1)
    anna.pump(0.3); bert.pump(0.1)
    anna.confirm(); anna.pump(0.4); bert.pump(0.1)
    check("Angebot ueber dem Bestand (50 Holz, Bestand 7): kein Pfand, Hub meldet 'Bestand stimmt nicht', keine Buchung", anna.inv == a_inv and anna.esc is None and anna.naks and "Bestand" in anna.naks[-1] and len(anna.done) == 1, str(anna.naks))
    # --- verbotene Waren und Muell
    bad = [("pickaxe", 1), ("wool_coat", 1), ("fund_1", 1), ("", 3), ("wood", 0), ("wood", -4), ("wood", 1000), ("wood", "5"), (None, 2), ("../etc", 1), ("axe", 1)]
    naks = 0
    for it, n in bad:
        anna.c.send(t="trade_offer", item=it, n=n)
        time.sleep(0.12)
    anna.pump(0.5)
    naks = len([x for x in anna.naks if "tauschen" in x])
    cur = anna.state["offers"][str(anna.id)] if anna.state else None
    check("Verboten: Werkzeug, Kleidung, Fundstueck, Muell (11 Faelle) lassen sich nicht anbieten - 11 Absagen, Angebot unveraendert", naks >= 11 and cur == {"item": "wood", "n": 50}, "%d Absagen, Angebot %s" % (naks, cur))
    # --- veraltete Bestaetigung (Angebotswechsel dazwischen)
    anna.give_back(); anna.naks.clear()
    anna.offer("wood", 2); anna.pump(0.3); bert.pump(0.1)
    old_rev = anna.rev
    bert.offer("bread", 3)   # Angebotswechsel: rev steigt, Bestaetigungen fallen
    time.sleep(0.3)
    anna.confirm(rev=old_rev)   # Annas Bestaetigung ist schon veraltet
    anna.pump(0.5); bert.pump(0.2)
    check("veraltete Bestaetigung (Bert hat das Angebot geaendert): abgewiesen, Annas Pfand zurueck, kein Tausch", anna.esc is None and anna.inv == a_inv and len(anna.done) == 1 and anna.naks, str(anna.naks))
    bert.pump(0.2)
    bert.confirm(); anna.pump(0.3); bert.pump(0.1)
    check("Bert bestaetigt allein auf dem neuen Stand: weiter kein Tausch (Anna fehlt)", len(anna.done) == 1 and len(bert.done) == 0 and bert.esc == ("bread", 3), "done %d/%d esc %s naks %s rev %s inv %s" % (len(anna.done), len(bert.done), bert.esc, bert.naks, bert.rev, bert.inv))
    anna.pump(0.1)
    anna.confirm(); anna.pump(0.5); bert.pump(0.3)
    check("jetzt beide auf demselben Stand: genau ein Tausch (Anna -2 Holz +3 Brot, Bert +2 Holz -3 Brot)", anna.inv == {"wood": a_inv["wood"] - 2, "bread": a_inv["bread"] + 3} and bert.inv == {"wood": b_inv["wood"] + 2, "bread": b_inv["bread"] - 3} and len(anna.done) == 2, "Anna %s, Bert %s" % (anna.inv, bert.inv))
    a_inv, b_inv = dict(anna.inv), dict(bert.inv)
    # --- doppeltes Bestaetigen
    open_trade(anna, bert)
    anna.offer("wood", 1); bert.offer("bread", 1)
    anna.pump(0.3); bert.pump(0.1)
    anna.confirm()
    anna.c.send(t="trade_confirm", item="wood", n=1, rev=anna.rev, can=True)   # zweite Bestaetigung ohne weiteres Pfand
    bert.pump(0.2); bert.confirm()
    anna.pump(0.5); bert.pump(0.3)
    sums = {k: anna.inv.get(k, 0) + bert.inv.get(k, 0) + (anna.esc[1] if anna.esc and anna.esc[0] == k else 0) for k in ("wood", "bread")}
    check("doppelt bestaetigt: trotzdem nur ein Tausch, Summen gleich (wood %d, bread %d)" % (a_inv["wood"] + b_inv["wood"], a_inv["bread"] + b_inv["bread"]), sums == {"wood": a_inv["wood"] + b_inv["wood"], "bread": a_inv["bread"] + b_inv["bread"]} and len(anna.done) == 3, str(sums))
    # --- Zeitablauf der Anfrage (15 s)
    anna.c.send(t="trade_req", to=bert.id)
    time.sleep(16.2)
    ea = grab(anna, "trade_end")
    check("keine Antwort in 15 s: Anfrage verfaellt bei beiden", len(ea) == 1 and "keine Antwort" in ea[0]["reason"] and len(grab(bert, "trade_end")) == 1, str(ea[0]["reason"] if ea else None))
finally:
    hub.terminate()
    hub.wait(10)
tb = (D / "hub.log").read_text()
check("kein Traceback im Hub-Log", "Traceback" not in tb, tb[-400:] if "Traceback" in tb else "")
print("TRADE OK" if fails == 0 else "TRADE ROT (%d)" % fails)
sys.exit(1 if fails else 0)
