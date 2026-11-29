from sec_common import *
import sys, functools; print = functools.partial(print, flush=True)
import json as J
p, d = start("hub", 19150)
try:
    a = C(19150); w = a.join("Anna", pid="AnnaPID1", create={"seed": 1, "gen": {}}); print("Anna by:", w["by"])
    a.send(t="module", op="place", id="stonewall", pos=[1.0, 0.0, 1.0], rot=0, rid=1); m = a.of("module"); uid = m["piece"]["uid"]
    e = C(19150); we = e.join("Eve", pid="EvePID01")
    print("Eve sieht im welcome:", [(x["name"], x["by"]) for x in we["players"]], "| Modul by:", we["modules"][0]["by"])
    e.send(t="module", op="remove", uid=uid, rid=2); print("Eve remove als Eve:", e.of("module")["reason"])
    a.s.shutdown(socket.SHUT_RDWR); time.sleep(1.5)
    e2 = C(19150); e2.join("Anna", pid="AnnaPID1"); e2.send(t="module", op="remove", uid=uid, rid=3); print("Eve als Anna#AnnaPID1 remove:", e2.of("module").get("ok"))
    # Brute force Hub
    t0 = time.time(); n = 0
    while time.time() - t0 < 2:
        c = C(19150); c.send(t="join", protocol=1, welt="testwelt", name="x", passwort="g%d" % n); c.of("reject"); c.s.shutdown(socket.SHUT_RDWR); n += 1
    print("Hub Passwortversuche/s (seriell, je Verbindung einer):", n // 2)
    # Log-Injektion ueber den Namen
    f = C(19150); f.join("Mallory\n07:00:00 testwelt: FAKE Admin beigetreten", pid="MalPID01")
    # Segment-Wachstum: seg_enter in neue Segmente + creature_init mit grossem Zusatzfeld
    big = "x" * 60000
    t0 = time.time(); k = 0
    while time.time() - t0 < 6:
        i, j = 10 + k // 100, k % 100
        e2.send(t="seg_enter", seg=[i, j]); e2.raw(('{"t":"creature_init","seg":[%d,%d],"list":[{"hx":0,"hz":0,"x":0,"z":0,"pad":"%s"}]}\n' % (i, j, big)).encode())
        k += 1; time.sleep(0.1)
    time.sleep(3)
    print("Segmente angelegt:", k, "| EOF?", e2.of("EOF", 0.1) is not None)
    print("save.json Groesse nach 6 s: %.1f MB" % (os.path.getsize(d + "/testwelt/save.json") / 1e6))
    st = open("/proc/%d/status" % p.pid).read(); print([l for l in st.splitlines() if l.startswith("VmRSS")])
    # Hub-Slowloris: Verbindungen ohne join, Threads
    socks = [socket.create_connection(("127.0.0.1", 19150)) for _ in range(300)]
    time.sleep(1); print("Hub-Threads bei 300 stummen Verbindungen:", len(os.listdir("/proc/%d/task" % p.pid)))
    for s in socks: s.close()
finally:
    p.terminate(); p.wait()
    log = open(d + "/hub.log").read(); i = log.find("Mallory"); print("Log:", repr(log[i-20:i+80]))
    print("history-Dateien:", sorted(os.listdir(d + "/testwelt/history"))[:3], len(os.listdir(d + "/testwelt/history")))
