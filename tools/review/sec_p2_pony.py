from sec_common import *
import json as J
p, d = start("hub", 19102, {"PW_LEASE_REFRESH": "1"}, worlds={"testwelt": "test", "zweite": "z"})
try:
    a = C(19102); print("join A:", a.join("Anna", create={"seed": 1, "gen": {}})["t"])
    b = C(19102); b.send(t="join", protocol=1, welt="zweite", name="Bob", passwort="z", create={"seed": 2, "gen": {}}); print("join B (andere Welt):", b.of("welcome")["t"])
    a.send(t="pos", x=0, y=0, z=0); b.send(t="pos", x=0, y=0, z=0)
    time.sleep(1.5)
    print("vorher: time-Nachrichten A,B:", sum(m.get("t")=="time" for m in a.msgs), sum(m.get("t")=="time" for m in b.msgs))
    print("lease vorher:", open(d+"/zweite/lease.json").read()[:80])
    # Pony mit x = 1e999 (JSON -> inf), Raster gesetzt; hx/hz sind gueltig (nur sie prueft parse)
    line = '{"t":"pony_init","list":[{"hx":0,"hz":0,"x":1e999,"z":0,"grid":"%s"}]}\n' % ("1"*361)
    a.raw(line.encode())
    print("pony_init Antwort:", J.dumps(a.of("ponies"))[:200])
    for m in list(a.msgs): pass
    a.msgs.clear(); b.msgs.clear()
    for k in range(8):
        a.send(t="pos", x=0.1*k, y=0, z=0); b.send(t="pos", x=0, y=0, z=0); time.sleep(0.5)
    print("nachher (4 s): time-Nachrichten A,B:", sum(m.get("t")=="time" for m in a.msgs), sum(m.get("t")=="time" for m in b.msgs))
    print("ponies-Nachrichten an A:", [m for m in a.msgs if m.get("t")=="ponies"][:2])
    l1 = J.load(open(d+"/zweite/lease.json"))["expires"]; time.sleep(2.5); l2 = J.load(open(d+"/zweite/lease.json"))["expires"]
    print("Sperre Welt 'zweite' erneuert in 2.5 s?", l2 != l1)
    a.close = None
    a.s.close(); b.s.close(); time.sleep(1.0)
    s = open(d+"/testwelt/save.json").read()
    i = s.find('"ponies"'); print("save.json ponies:", s[i:i+120])
finally:
    p.terminate(); p.wait()
    log = open(d + "/hub.log").read()
    print("---- log (Auszug) ----"); print("\n".join(l for l in log.splitlines() if "FEHLER" in l or "Error" in l or "line" in l and "pony" in l)[:1500])
