from sec_common import *
import sys
port = 19110
for n in (9990, 9992, 9993, 9994, 9995, 9996):
    p, d = start("hub", port)
    try:
        a = C(port); a.join("Anna", create={"seed": 1, "gen": {}})
        line = '{"t":"creature_init","list":[{"hx":0,"hz":0,"x":0,"z":0,"foo":%s}]}\n' % ("["*n + "]"*n)
        a.raw(line.encode())
        r = a.of("creatures", 2)
        time.sleep(3.0)   # SAVE_DELAY_S = 2
        log = open(d + "/hub.log").read()
        print(n, "init:", "ok" if r else ("EOF" if a.of("EOF", 0.2) else "?"), "| Speicherfehler:", log.count("Speichern fehlgeschlagen"), "| gespeichert:", log.count("gespeichert"), "| RecursionError im log:", log.count("RecursionError"))
    finally:
        p.terminate(); p.wait()
    port += 1
