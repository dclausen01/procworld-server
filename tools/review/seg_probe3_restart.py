"""Probe 3: Hub-Neustart - next_uid je Segment, Module und Segment des Clients rekonstruierbar? Entfernen des letzten Moduls: uid wieder vergeben?"""
import sys, time, os, signal, subprocess
sys.path.insert(0, os.path.dirname(__file__))
from seg_common import *
PORT = 20413
hub, D = start(PORT)
a, w = join(PORT, create=True, seg=[1, 0])
print("welcome seg", w["seg"])
r1 = place(a, 10.0, 10.0, 1); r2 = place(a, 12.0, 10.0, 2)
a.send(t="module", op="remove", uid=r2["piece"]["uid"], rid=3); a.of("module", rid=3)
print("1_0 uids", r1["piece"]["uid"], r2["piece"]["uid"], "(uid 1 entfernt)")
hub.send_signal(signal.SIGTERM); hub.wait(); a.close()
env = dict(os.environ, PW_BIND="127.0.0.1", PW_HUB_PORT=str(PORT), PW_DATA=str(D), WORLD_testwelt="test", PW_DODGE="0")
hub = subprocess.Popen([sys.executable, HUB], env=env, stderr=open(D / "hub.log", "a"), cwd=REPO); wait_listening(PORT)
a, w = join(PORT, seg=[1, 0])
print("nach Neustart welcome seg", w["seg"], "next_uid", w["next_uid"], "modules", [p["uid"] for p in w["modules"]])
r = place(a, 14.0, 10.0, 4); print("neues Modul in 1_0 uid", r["piece"]["uid"], "(erwartet 2)")
a.close(); hub.terminate(); hub.wait()
