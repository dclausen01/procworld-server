#!/usr/bin/env python3
"""T206: Module eines Hub-Spielstands je Segment auflisten und falsch einsortierte Module in ihr Segment verschieben.

Hintergrund: Bis T188a fuehrte der Hub nur die Heimat. Nach einem Wiederverbinden in einem anderen Archipel gingen dort gebaute Module an den Hub
und landeten in den HEIMAT-Daten (an den lokalen Koordinaten des anderen Archipels). In der Heimat stehen sie dann zusaetzlich zum eigenen Haus an
fremder Stelle; Bodenplatten darunter bekommen tiefe Schnittwaende. Der Code ist seit T188a richtig, alte Spielstaende koennen die Teile noch tragen.

  seg_modules.py SAVE --list [--seg 0_0] [--near=X,Z,R]       Module auflisten (uid, id, Position, Drehung, Erbauer)
  seg_modules.py SAVE --move 11,12,13 --to 1_0 [--seg 0_0]     zeigt, was verschoben wuerde (nichts wird geschrieben)
  seg_modules.py SAVE --move 11,12,13 --to 1_0 --write         verschiebt: Sicherung SAVE.vor-seg_modules-<Zeit>, neue uids im Zielsegment
  seg_modules.py SAVE --delete 11,12 [--seg 0_0] --write       entfernt Module (mit Sicherung)

Am besten bei angehaltenem Hub (der Hub liest eine von aussen geaenderte save.json zwar neu ein, T114, aber so ist nichts gleichzeitig offen)."""
import argparse
import json
import math
import os
import shutil
import sys
import time

HOME = "0_0"


def builder_of(state, key, create=False):
    if key == HOME:
        return state.setdefault("builder", {"pieces": [], "next_uid": 0})
    segs = state.setdefault("hub_segments", {}) if create else state.get("hub_segments", {})
    if key not in segs:
        if not create:
            return {"pieces": [], "next_uid": 0}
        segs[key] = {}
    return segs[key].setdefault("builder", {"pieces": [], "next_uid": 0})


def fmt(p):
    x, y, z = p["pos"]
    return "uid %5d  %-14s (%8.2f, %7.2f, %8.2f)  rot %d  %s" % (p["uid"], p["id"], x, y, z, p.get("rot", 0), p.get("by", ""))


def uids_of(text):
    return [int(u) for u in text.split(",") if u.strip()]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("save")
    ap.add_argument("--seg", default=HOME)
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--near", default="")
    ap.add_argument("--move", default="")
    ap.add_argument("--delete", default="")
    ap.add_argument("--to", default="")
    ap.add_argument("--write", action="store_true")
    a = ap.parse_args(argv)
    with open(a.save, encoding="utf-8") as f:
        state = json.load(f)
    src = builder_of(state, a.seg)
    if a.list or not (a.move or a.delete):
        near = [float(v) for v in a.near.split(",")] if a.near else None
        n = 0
        for p in sorted(src["pieces"], key=lambda q: q["uid"]):
            if near and math.hypot(p["pos"][0] - near[0], p["pos"][2] - near[1]) > near[2]:
                continue
            print(fmt(p))
            n += 1
        print("%d Module in %s (next_uid %d)" % (n, a.seg, src.get("next_uid", 0)))
        return 0
    want = uids_of(a.move or a.delete)
    pick = [p for p in src["pieces"] if p["uid"] in want]
    missing = sorted(set(want) - {p["uid"] for p in pick})
    if missing:
        print("FEHLER: uids nicht in %s: %s" % (a.seg, missing))
        return 2
    if a.move and (not a.to or a.to == a.seg):
        print("FEHLER: --to <Segment> (anders als --seg) fehlt")
        return 2
    for p in pick:
        print(("verschiebe nach %s: " % a.to if a.move else "entferne: ") + fmt(p))
    if not a.write:
        print("(Probelauf - mit --write wird geschrieben)")
        return 0
    backup = "%s.vor-seg_modules-%s" % (a.save, time.strftime("%Y%m%d-%H%M%S"))
    shutil.copy2(a.save, backup)
    src["pieces"] = [p for p in src["pieces"] if p["uid"] not in want]
    if a.move:
        dst = builder_of(state, a.to, create=True)
        for p in pick:
            p["uid"] = int(dst.get("next_uid", 0))
            dst["next_uid"] = p["uid"] + 1
            dst["pieces"].append(p)
    tmp = a.save + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, indent="\t")
    os.replace(tmp, a.save)
    print("geschrieben: %d Module %s; Sicherung %s" % (len(pick), "nach " + a.to if a.move else "entfernt", backup))
    return 0


if __name__ == "__main__":
    sys.exit(main())
