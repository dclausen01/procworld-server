import sys, time, tempfile, os
REPO = str(__import__("pathlib").Path(__file__).resolve().parents[2]); sys.path.insert(0, REPO)
import hub, server as stage1
from pathlib import Path
mods = hub.load_modules(REPO + "/modules.json")
d = tempfile.mkdtemp()
w = hub.HubWorld(stage1.World("t", "pw", Path(d)), mods)
w.state = hub.skeleton(1, {})
W, F = int(sys.argv[1]), int(sys.argv[2])
by = "Eve#EvePID01"
t0 = time.time()
for k in range(W):   # ferne Waende, Oberkante 3.0
    r = w.apply_op(by, 1, {"op": "place", "id": "stonewall", "pos": [5000.0 + (k % 100) * 5, 0.0, 5000.0 + (k // 100) * 5], "rot": 0})
    assert r["ok"], r
for k in range(F):   # je Decke eine eigene tragende Wand, Decke darauf
    x, z = (k % 100) * 6.0, (k // 100) * 6.0
    assert w.apply_op(by, 1, {"op": "place", "id": "stonewall", "pos": [x, 0.0, z], "rot": 0})["ok"]
    r = w.apply_op(by, 1, {"op": "place", "id": "ceiling", "pos": [x, 3.0, z], "rot": 0}); assert r["ok"], r
print("Aufbau %d Teile: %.1f s" % (len(w.pieces()), time.time() - t0))
t0 = time.time()
r = w.apply_op(by, 1, {"op": "move", "uid": 0, "pos": [5000.0, 0.0, 4990.0], "rot": 0})
print("EIN move (W=%d, F=%d): %.2f s, ok=%s" % (W, F, time.time() - t0, r["ok"]))
