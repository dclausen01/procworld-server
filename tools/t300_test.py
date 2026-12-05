#!/usr/bin/env python3
"""T300: Inseltyp je Segment. Prueft Pflichttypen, genau einen Vulkan, Verteilung, Determinismus, alte Welten,
splitmix64 gegen bekannte Werte (Referenz Steele/Lea/Flood) und schreibt eine Referenztabelle fuer den GDScript-Abgleich."""
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import island_types as it  # noqa: E402

fails = 0


def check(name, ok, info=""):
    global fails
    print(("OK   " if ok else "FAIL ") + name + (" - " + info if info else ""))
    if not ok:
        fails += 1


# splitmix64: Referenz-Folge fuer Zustand 1234567 (erste drei Ausgaben der Original-Implementierung)
st, outs = 1234567, []
for _ in range(3):
    st = (st + 0x9E3779B97F4A7C15) & it.MASK64
    outs.append(it.splitmix64((st - 0x9E3779B97F4A7C15) & it.MASK64))
check("splitmix64 Referenz", outs == [6457827717110365317, 3203168211198807973, 9817491932198370423], str(outs))

SEEDS = list(range(1, 201))
ring1_ok = vulkan_ok = fixed_ok = 0
ring2_rest = Counter()
for s in SEEDS:
    t = it.all_types(s)
    if len(t) != 25:
        check(f"25 Segmente Seed {s}", False, str(len(t)))
    fixed_ok += t[(0, 0)] == "heimat" and t[(1, 0)] == "mischwald"
    r1 = [v for (i, j), v in t.items() if max(abs(i), abs(j)) == 1 and (i, j) != (1, 0)]
    ring1_ok += all(x in r1 for x in ("nord", "tropen", "fels")) and "vulkan" not in r1
    r2 = [v for (i, j), v in t.items() if max(abs(i), abs(j)) == 2]
    vulkan_ok += r2.count("vulkan") == 1 and list(t.values()).count("vulkan") == 1
    ring2_rest.update(x for x in r2 if x != "vulkan")
check("(0,0) heimat und (1,0) mischwald", fixed_ok == 200, f"{fixed_ok}/200")
check("Ring 1 je ein nord/tropen/fels, kein vulkan", ring1_ok == 200, f"{ring1_ok}/200")
check("genau ein vulkan, in Ring 2", vulkan_ok == 200, f"{vulkan_ok}/200")
n = sum(ring2_rest.values())
want = dict(it.RING2_WEIGHTS)
tot = sum(want.values())
for name, w in want.items():
    p, soll = 100.0 * ring2_rest[name] / n, 100.0 * w / tot
    check(f"Ring 2 Anteil {name}", abs(p - soll) <= 4.0, f"{p:.1f} % (Soll {soll:.1f} +-4)")

check("deterministisch", all(it.all_types(s) == it.all_types(s) for s in SEEDS[:50]))
check("Seeds unterscheiden sich", len({tuple(sorted(it.all_types(s).items())) for s in SEEDS}) >= 190)
check("alte Welt ohne islands -> heimat", all(it.island_type(1337, i, j, {}) == "heimat" for i in range(-2, 3) for j in range(-2, 3)))
check("neue Welt mit islands -> Tabelle", it.island_type(1337, 1, 0, {"islands": it.VERSION}) == "mischwald")
check("ausserhalb des Gitters -> heimat", it.island_type(1337, 3, 0) == "heimat")

# Grenzfall aus dem Ticket: (1,0) haette den kleinsten Ring-1-Schluessel -> Pflichttypen trotzdem in Ring 1
edge = None
for s in range(1, 20000):
    ks = {(i, j): it.key(s, i, j) for i in (-1, 0, 1) for j in (-1, 0, 1) if (i, j) != (0, 0)}
    if min(ks, key=ks.get) == (1, 0):
        edge = s
        break
t = it.all_types(edge)
r1 = [v for (i, j), v in t.items() if max(abs(i), abs(j)) == 1 and (i, j) != (1, 0)]
check(f"Grenzfall Seed {edge}: kleinster Schluessel auf (1,0)", t[(1, 0)] == "mischwald" and all(x in r1 for x in ("nord", "tropen", "fels")))

ref = {str(s): {f"{i}_{j}": v for (i, j), v in sorted(it.all_types(s).items())} for s in (1, 42, 1337, 2921, 123456789)}
out = Path(__file__).resolve().parent / "t300_reference.json"
out.write_text(json.dumps(ref, indent=1, sort_keys=True) + "\n")
print("Referenz fuer den GDScript-Abgleich:", out.name)
print("rc", 1 if fails else 0)
sys.exit(1 if fails else 0)
