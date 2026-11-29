from sec_common import *
import http.client, resource
p, d = start("server", 19140, worlds={"hauptwelt": "geheim", "zweite": "x"})
def req(m, path, body=None, h={}):
    c = http.client.HTTPConnection("127.0.0.1", 19140, timeout=5); c.request(m, path, body, h); r = c.getresponse(); return r.status, r.read()[:200]
try:
    print("/health ohne Auth:", req("GET", "/health"))
    print("/meta ohne welt, ohne Auth:", req("GET", "/meta"))
    print("/meta?welt=hauptwelt ohne Auth:", req("GET", "/meta?welt=hauptwelt"))
    print("/meta?welt=gibtsnicht:", req("GET", "/meta?welt=gibtsnicht"))
    print("/save ohne Auth:", req("GET", "/save?welt=hauptwelt"))
    print("POST /lease ohne Auth:", req("POST", "/lease?welt=hauptwelt", b'{"name":"x"}'))
    print("PUT /save ohne Auth:", req("PUT", "/save?welt=hauptwelt", b'{}'))
    # Brute-Force-Rate
    t0 = time.time(); n = 0
    c = None
    while time.time() - t0 < 2:
        req("GET", "/meta?welt=hauptwelt", h={"Authorization": "Bearer rate%d" % n}); n += 1
    print("Passwortversuche/s (1 Verbindung seriell, HTTP):", n // 2)
    # Slowloris: unvollstaendige Kopfzeilen, offene Verbindungen + Threads
    socks = []
    for i in range(800):
        s = socket.create_connection(("127.0.0.1", 19140)); s.sendall(b"GET /health HTTP/1.1\r\nX-a: b\r\n"); socks.append(s)
    time.sleep(1)
    nthreads = len(os.listdir("/proc/%d/task" % p.pid))
    print("Threads im Server bei 800 halben Anfragen:", nthreads)
    time.sleep(20)
    alive = 0
    for s in socks[:50]:
        s.setblocking(False)
        try:
            r = s.recv(1); alive += (r != b"")
        except BlockingIOError:
            alive += 1
    print("nach 21 s noch offen (von 50 geprueft):", alive, "| Threads:", len(os.listdir("/proc/%d/task" % p.pid)))
    for s in socks: s.close()
finally:
    p.terminate(); p.wait()
