from sec_common import *
import functools, resource; print = functools.partial(print, flush=True)
import subprocess as _sp; _orig = _sp.Popen.__init__
def _pi(self, *a, **k): k["preexec_fn"] = lambda: resource.setrlimit(resource.RLIMIT_NOFILE, (64, 64)); _orig(self, *a, **k)
_sp.Popen.__init__ = _pi
p, d = start("hub", 19190)
resource.setrlimit(resource.RLIMIT_NOFILE, (128, 4096)) if False else None
try:
    a = C(19190); print("Anna join:", a.join("Anna", create={"seed": 1, "gen": {}})["t"])
    socks = []
    for i in range(110):
        try: socks.append(socket.create_connection(("127.0.0.1", 19190), timeout=2))
        except OSError as e: print("connect", i, e); break
    t0 = time.time(); time.sleep(0.2)
    c0 = sum(int(x) for x in open("/proc/%d/stat" % p.pid).read().split()[13:15])
    e = time.time() + 3
    while time.time() < e: time.sleep(0.5)
    c1 = sum(int(x) for x in open("/proc/%d/stat" % p.pid).read().split()[13:15])
    print("Hub-CPU in ~3 s (Ticks, 100/s):", c1 - c0)
    try:
        b = C(19190); r = b.join("Bob"); print("Bob join waehrend fd-Erschoepfung:", r and r.get("t"))
    except OSError as ex: print("Bob:", ex)
    a.send(t="chat", text="x"); print("Anna noch bedient:", (a.of("chat") or {}).get("t"))
finally:
    p.terminate(); p.wait()
    log = open(d + "/hub.log").read(); print("Log-Auszug:", [l for l in log.splitlines() if "Error" in l or "Too many" in l][:3])
