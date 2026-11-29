import json, os, socket, subprocess, sys, tempfile, threading, time
from pathlib import Path as _P
REPO = str(_P(__file__).resolve().parents[2])

def start(kind, port, extra_env=None, worlds={"testwelt": "test"}, py=None):
    d = tempfile.mkdtemp(prefix="sec_")
    env = {"PATH": os.environ["PATH"], "PW_BIND": "127.0.0.1", "PW_DATA": d, "PW_PORT": str(port), "PW_HUB_PORT": str(port)}
    for k, v in worlds.items():
        env["WORLD_" + k] = v
    env.update(extra_env or {})
    log = open(os.path.join(d, kind + ".log"), "wb")
    p = subprocess.Popen([py or os.environ.get("PYBIN", sys.executable), os.path.join(REPO, kind + ".py")], env=env, stderr=log, stdout=log, cwd=d)
    end = time.time() + 8
    while time.time() < end:
        try:
            socket.create_connection(("127.0.0.1", port), timeout=0.3).close(); break
        except OSError:
            time.sleep(0.1)
    return p, d

class C:
    def __init__(self, port):
        self.s = socket.create_connection(("127.0.0.1", port), timeout=5)
        self.s.settimeout(None)
        self.msgs = []; self.cv = threading.Condition()
        threading.Thread(target=self._r, daemon=True).start()
    def _r(self):
        f = self.s.makefile("rb")
        try:
            for line in f:
                try: m = json.loads(line)
                except ValueError: m = {"t": "RAW", "raw": line[:300]}
                with self.cv: self.msgs.append(m); self.cv.notify_all()
        except OSError: pass
        with self.cv: self.msgs.append({"t": "EOF"}); self.cv.notify_all()
    def raw(self, b): self.s.sendall(b)
    def send(self, **m): self.s.sendall((json.dumps(m) + "\n").encode())
    def of(self, t, timeout=3.0):
        end = time.time() + timeout
        with self.cv:
            while True:
                for i, m in enumerate(self.msgs):
                    if m.get("t") == t:
                        return self.msgs.pop(i)
                r = end - time.time()
                if r <= 0: return None
                self.cv.wait(r)
    def join(self, name="a", pw="test", **kw):
        self.send(t="join", protocol=1, welt="testwelt", name=name, passwort=pw, **kw)
        return self.of("welcome") or self.of("reject", 0.5)
