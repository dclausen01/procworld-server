from sec_common import *
p, d = start("hub", 19101)
try:
    c = C(19101)
    c.send(t="ping"); print("vor join ping:", c.of("error"))
    c.send(t="module", op="place", id="stonewall", pos=[0,0,0]); print("vor join module:", c.of("error"))
    c.send(t="join", protocol=1, welt="gibtsnicht", name="x", passwort="x"); print("unbek. welt:", c.of("reject"), c.of("EOF"))
    c = C(19101); c.send(t="join", protocol=1, welt="testwelt", name="x", passwort="falsch"); print("falsches pw:", c.of("reject"), c.of("EOF"))
    c = C(19101); c.raw(b"[" * 60000 + b"\n"); print("tiefe Verschachtelung:", c.of("EOF", 3))
    c = C(19101); c.raw(b'{"t":"join","x":' + b"1"*50000 + b'}\n'); print("riesige Zahl:", c.of("error"))
    c = C(19101); c.raw(b"A" * (100*1024*1024 // 1000)); c.raw(b"A"*70000); print("lange Zeile:", c.of("error"), c.of("EOF"))
    # Hub lebt noch?
    c = C(19101); print("join danach:", (c.join() or {}).get("t"))
    # create world
finally:
    p.terminate(); p.wait()
    print("---- log ----"); print(open(d + "/hub.log").read()[-2500:])
