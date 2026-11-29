#!/usr/bin/env python3
"""T206: Module eines Hub-Spielstands je Segment auflisten und falsch einsortierte Module in ihr Segment verschieben.

Hintergrund: Bis T188a fuehrte der Hub nur die Heimat. Nach einem Wiederverbinden in einem anderen Archipel gingen dort gebaute Module an den Hub
und landeten in den HEIMAT-Daten (an den lokalen Koordinaten des anderen Archipels). In der Heimat stehen sie dann zusaetzlich zum eigenen Haus an
fremder Stelle; Bodenplatten darunter bekommen tiefe Schnittwaende. Der Code ist seit T188a richtig, alte Spielstaende koennen die Teile noch tragen.

  seg_modules.py SAVE --list [--seg 0_0] [--near=X,Z,R]       Module auflisten (uid, id, Position, Drehung, Erbauer)
  seg_modules.py SAVE --move 11,12,13 --to 1_0 [--seg 0_0]     zeigt, was verschoben wuerde (nichts wird geschrieben)
  seg_modules.py SAVE --move 11,12,13 --to 1_0 --write         verschiebt: Sicherung SAVE.vor-seg_modules-<Zeit>, neue uids im Zielsegment
  seg_modules.py SAVE --delete 11,12 [--seg 0_0] --write       entfernt Module (mit Sicherung)
  seg_modules.py SAVE --heal [--write]                          T209: in ALLEN Segmenten Module mit unbekannter id (nicht in modules.json) und
                                                                doppelte uid (das zweite) entfernen; ohne --write nur anzeigen.
                                                                T213: falsch einsortierte Saetze (Feld seg != Ablage) wandern in IHR Segment
  seg_modules.py SAVE --check                                   T213: Identitaet (Segment, uid) pruefen: falsch einsortierte Saetze (seg im
                                                                Datensatz != Segment der Ablage), doppelte (Segment, uid), Saetze ohne seg.
                                                                Exit 1, wenn etwas falsch einsortiert oder doppelt ist

T213: Ein Modul ist (Segment, uid); uids sind je Segment vergeben (uid 0 gibt es in jedem Segment). Seit T213 traegt jeder Satz sein Segment ("seg"),
damit ein falsch einsortierter Satz ERKANNT wird statt an der Lage geraten.

T209: Vergrabene Fremdmodule und Schaechte (Regeln 3/4) brauchen das Gelaende und heilt der Client beim Laden (Builder.heal); im Koop zeigt
--list --near die Kandidaten, --delete entfernt sie.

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


def known_ids(path):
    with open(path, encoding="utf-8") as f:
        return set(json.load(f)["modules"].keys())


def heal_pieces(pieces, known):
    """T209 Regeln 1/2: unbekannte id und doppelte uid entfernen. Gibt (behalten, entfernt) zurueck; die Reihenfolge bleibt."""
    keep, gone, seen = [], [], set()
    for p in pieces:
        if p.get("id") not in known or p["uid"] in seen:
            gone.append(p)
            continue
        seen.add(p["uid"])
        keep.append(p)
    return keep, gone


def misfiled(state):
    """T213: [(Ablage, Satz)] der Saetze, deren eigenes Segment (Feld seg) nicht die Ablage ist."""
    out = []
    for key in segment_keys(state):
        for p in builder_of(state, key).get("pieces", []):
            if "seg" in p and p["seg"] != key:
                out.append((key, p))
    return out


def identity_report(state):
    """T213: {misfiled, dup, noseg, per_seg} ueber alle Segmente; dup = doppelte (Segment, uid)."""
    seen, dup, noseg, per = set(), [], 0, {}
    for key in segment_keys(state):
        ps = builder_of(state, key).get("pieces", [])
        per[key] = sorted(p["uid"] for p in ps)
        for p in ps:
            ident = (p.get("seg", key), p["uid"])
            if ident in seen:
                dup.append((key, p))
            seen.add(ident)
            noseg += 0 if "seg" in p else 1
    return {"misfiled": misfiled(state), "dup": dup, "noseg": noseg, "per_seg": per}


def id_known(p, known):
    return p.get("id") in known


def segment_keys(state):
    # T213: hub_segments traegt auch "0_0" (Kreaturen, Beute der Heimat) - die Module der Heimat liegen trotzdem nur einmal oben (builder)
    return [HOME] + sorted(k for k in state.get("hub_segments", {}).keys() if k != HOME)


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
    ap.add_argument("--heal", action="store_true")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--modules", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "modules.json"))
    a = ap.parse_args(argv)
    with open(a.save, encoding="utf-8") as f:
        state = json.load(f)
    if a.check:
        r = identity_report(state)
        for key, p in r["misfiled"]:
            print("FALSCH EINSORTIERT: liegt in %s, gehoert nach %s: %s" % (key, p["seg"], fmt(p)))
        for key, p in r["dup"]:
            print("DOPPELT (%s, uid %d): %s" % (p.get("seg", key), p["uid"], fmt(p)))
        for key in r["per_seg"]:
            print("%s: %d Module, uids %s" % (key, len(r["per_seg"][key]), r["per_seg"][key]))
        print("T213: %d falsch einsortierte Module, %d doppelte (Segment, uid), %d Saetze ohne seg (vor T213, gelten fuer ihre Ablage)"
              % (len(r["misfiled"]), len(r["dup"]), r["noseg"]))
        return 1 if r["misfiled"] or r["dup"] else 0
    if a.heal:
        known = known_ids(a.modules)
        total = 0
        plan = {}
        moves = misfiled(state)   # T213: erkannt am eigenen Segment des Satzes
        for key, p in moves:
            print("%s: gehoert nach %s, verschiebe %s" % (key, p["seg"], fmt(p)))
        for key in segment_keys(state):
            bd = builder_of(state, key)
            own = [p for p in bd.get("pieces", []) if not ("seg" in p and p["seg"] != key)]   # T213: Fremdsaetze zaehlen nicht als doppelte uid
            keep, gone = heal_pieces(own, known)
            for p in gone:
                print("%s: entferne %s" % (key, fmt(p)))
            total += len(gone)
            plan[key] = keep
        print("T209: %d Module zu entfernen (unbekannte id, doppelte uid); T213: %d falsch einsortierte in ihr Segment" % (total, len(moves)))
        if total + len(moves) == 0 or not a.write:
            if total + len(moves) and not a.write:
                print("(Probelauf - mit --write wird geschrieben)")
            return 0
        backup = "%s.vor-seg_modules-%s" % (a.save, time.strftime("%Y%m%d-%H%M%S"))
        shutil.copy2(a.save, backup)
        for key, keep in plan.items():
            builder_of(state, key)["pieces"] = keep
        for key, p in moves:
            if id_known(p, known):
                dst = builder_of(state, p["seg"], create=True)
                if any(q["uid"] == p["uid"] for q in dst["pieces"]):   # uid im Zielsegment vergeben: neue uid dort
                    p["uid"] = int(dst.get("next_uid", 0))
                dst["next_uid"] = max(int(dst.get("next_uid", 0)), p["uid"] + 1)
                dst["pieces"].append(p)
        tmp = a.save + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(state, f, indent="\t")
        os.replace(tmp, a.save)
        print("geschrieben: %d Module entfernt, %d verschoben; Sicherung %s" % (total, len(moves), backup))
        return 0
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
            p["seg"] = a.to   # T213: der Satz traegt sein Segment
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
