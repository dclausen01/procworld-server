from sec_common import *
import functools; print = functools.partial(print, flush=True)
p, d = start("hub", 19170)
try:
    a = C(19170); a.join("Anna", create={"seed": 1, "gen": {}})
    b = C(19170); b.join("Bob")
    for line in ('{"t":"module","op":"place","id":"stonewall","pos":[1,0,1],"rot":1e999}', '{"t":"pos","x":0,"y":0,"z":0,"seg":[1e999,0]}', '{"t":"module","op":"remove","uid":1e999}'):
        e = C(19170); e.join("Eve%d" % len(line))
        e.raw((line + "\n").encode())
        print(line[:60], "-> Eve:", (e.of("EOF", 2) or {}).get("t"))
    a.send(t="chat", text="hallo"); print("Bob bekommt Chat danach:", (b.of("chat") or {}).get("text"))
    e = C(19170); e.raw(b'{"t":"join","protocol":1,"welt":"testwelt","name":"Zed","passwort":"test","seg":[1e999,0]}\n'); print("join mit seg 1e999:", (e.of("welcome", 1) or e.of("EOF", 1) or {}).get("t"))
    # seed Infinity: nur beim Anlegen; hier Kreaturen ohne Seed-Fehler
finally:
    p.terminate(); p.wait()
    log = open(d + "/hub.log").read(); print("Tracebacks im Log:", log.count("Traceback"), [l for l in log.splitlines() if l.startswith("OverflowError")][:3])
