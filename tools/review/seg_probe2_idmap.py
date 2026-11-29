"""Probe 2: replay_pending (T118/T125) bildet alte->neue uid ohne Segment ab (idmap/dead nur nach uid)."""
import sys, time, json
sys.path.insert(0, __import__("os").path.dirname(__file__))
from seg_common import *
PORT = 20412
hub, D = start(PORT)
try:
    a, w = join(PORT, create=True)
    time.sleep(2.8)                                   # Skeleton gespeichert, pending leer
    sp = D / "testwelt" / "save.json"
    st = json.loads(sp.read_text())
    # Fremder Schreibzugriff (T114, z. B. seg_modules.py --move oder ein zweites Werkzeug): 0_0 bekommt ein Modul uid 7 von Anna, Zaehler 8; 1_0 Zaehler 7
    st["builder"]["pieces"].append({"uid": 7, "id": "floor", "pos": [200.0, 1.0, 200.0], "rot": 0, "cell": cell_key("floor", [200.0, 1.0, 200.0], 0), "by": "Anna#anna1234"})
    st["builder"]["next_uid"] = 8
    st.setdefault("hub_segments", {})["1_0"] = {"builder": {"pieces": [], "next_uid": 7}}
    sp.write_text(json.dumps(st))
    r = place(a, 10.0, 10.0, 1); print("0_0 place A uid", r["piece"]["uid"])
    a.send(t="seg_enter", seg=[1, 0]); a.of("seg_state")
    r = place(a, 50.0, 50.0, 2); print("1_0 place B uid", r["piece"]["uid"])
    a.send(t="seg_enter", seg=[0, 0]); a.of("seg_state")
    a.send(t="module", op="remove", uid=0, rid=3); print("0_0 remove A (uid 0):", a.of("module", rid=3)["ok"])
    rs = a.of("resync", timeout=6)
    print("resync 0_0 modules:", [(p["uid"], p["pos"]) for p in rs["modules"]] if rs else None)
    time.sleep(0.5)
    print("save.json:", summary(json.loads(sp.read_text())))
    print("ERWARTET: 0_0 = [uid 7 @200] (A entfernt, Fremdmodul bleibt), 1_0 = [B]")
finally:
    hub.terminate(); hub.wait()
    print(open(D / "hub.log").read()[-900:])
