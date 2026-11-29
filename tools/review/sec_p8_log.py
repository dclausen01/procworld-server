from sec_common import *
p, d = start("server", 19180)
try:
    s = socket.create_connection(("127.0.0.1", 19180)); s.sendall(b"GET /\x1b[2J\x1b[31mFAKE\rX HTTP/1.0\r\n\r\n"); print(s.recv(100)[:30]); s.close()
    time.sleep(0.3)
finally:
    p.terminate(); p.wait()
print(repr(open(d + "/server.log").read()[-200:]))
