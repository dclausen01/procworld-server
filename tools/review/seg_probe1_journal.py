"""Probe 1: Offline-Journal (T121) traegt kein Segment. Nachgespielt wird im Segment, in dem der Client beim Wiederverbinden steht."""
import sys, time
sys.path.insert(0, __import__("os").path.dirname(__file__))
from seg_common import *
PORT = 20411
hub, D = start(PORT)
try:
    a, w = join(PORT, create=True)
    r = place(a, 10.0, 10.0, 1)                       # Heimat-Haus (0_0) -> uid 0
    print("0_0 place:", r["ok"], "uid", r["piece"]["uid"])
    a.send(t="seg_enter", seg=[1, 0]); st = a.of("seg_state")
    print("seg_state 1_0 next_uid", st["next_uid"])
    r = place(a, 50.0, 50.0, 2)                       # Haus in 1_0 -> uid 0 (gleiche Nummer!)
    print("1_0 place:", r["ok"], "uid", r["piece"]["uid"], "seg tag", r.get("seg"))
    a.close(); time.sleep(0.5)
    # Offline (Client): in 1_0 eigenes Modul uid 0 abgerissen -> journal {op: remove, uid: 0}; offline platziert -> {op: place, pos aus 1_0};
    # dann offline zurueck nach 0_0 gesegelt (segment_group_online()=false -> lokales switch_to), hub.seg = [0,0]. Wiederverbinden:
    a, w = join(PORT, seg=[0, 0])
    print("welcome seg", w["seg"], "modules", [(p["uid"], p["pos"]) for p in w["modules"]])
    # _replay_journal (world.gd:1549-1562): Nachrichten OHNE seg
    a.send(t="module", op="remove", uid=0, rid=10); print("replay remove uid 0 ->", a.of("module", rid=10))
    pos = [77.0, 1.0, 77.0]
    a.send(t="module", op="place", id="floor", pos=pos, rot=0, cell=cell_key("floor", pos, 0), rid=11); r = a.of("module", rid=11)
    print("replay place (offline in 1_0 gebaut) ->", r["ok"], "seg tag", r.get("seg"), "uid", r["piece"]["uid"])
    # Gegenprobe: mit seg-Tag waere es abgelehnt worden
    a.send(t="module", op="place", id="floor", pos=[88.0, 1.0, 88.0], rot=0, cell=cell_key("floor", [88.0, 1.0, 88.0], 0), rid=12, seg=[1, 0])
    print("mit seg=[1,0] in 0_0 ->", a.of("module", rid=12))
    a.close(); time.sleep(3.5)
    print("save.json:", summary(save_json(D)))
finally:
    hub.terminate(); hub.wait()
