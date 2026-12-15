"""T300: Inseltyp je Segment aus dem Welt-Seed (rein rechnerisch, gleiche Formel wie scripts/island_types.gd im Client).

Typen: heimat | mischwald | nord | tropen | fels | moor | vulkan (docs/plan-zukunft.md 3.1/3.2).
- (0,0) heimat, (1,0) mischwald (fest, Plaene aus T198).
- Ring 1 (Chebyshev 1, ohne (1,0), 7 Segmente): die drei kleinsten Schluessel bekommen nord, tropen, fels (in dieser Reihenfolge),
  der Rest gewichtet 40/20/20/10/10 (mischwald/nord/tropen/fels/moor).
- Ring 2 (16 Segmente): der kleinste Schluessel bekommt vulkan (genau einer je Welt), der Rest gewichtet 20/20/20/15/15 (ohne vulkan).
T448: Version types2 (neue Welten): Ring 1 ohne gleiche orthogonale Nachbarn, mindestens 4 Typen. Die vier uebrigen Segmente werden in
Schluesselreihenfolge gezogen (gewichtet wie types1); hat ein orthogonaler Nachbar (auch (1,0) und die festen drei) den Zug schon, oder
(Wunsch) ein diagonaler, kommt der erste Typ der Gewichtungsliste, den kein orthogonaler Nachbar hat. types1 rechnet unveraendert.
Gleiche Formel wie scripts/island_types.gd im Client (Gleichheit prueft tools/island_neighbors_check.sh dort).
Schluessel = splitmix64(segment_seed(base, i, j) + SALT) auf 62 Bit (positiv in GDScript und Python), Gleichstand nach (i, j).
"""

MASK64 = (1 << 64) - 1
MASK62 = (1 << 62) - 1
MAX_IJ = 2                      # wie scripts/segments.gd:21
SALT = 0x15A1D                  # trennt den Inselschluessel vom Segment-Seed
VERSION = "types2"              # Versionsschluessel neuer Welten im gen (gen["islands"])
LEGACY = "types1"               # aeltere Welten: Ring 1 ohne Nachbarschaftsregel (unveraendert)

TYPES = ("heimat", "mischwald", "nord", "tropen", "fels", "moor", "vulkan")
RING1_FORCED = ("nord", "tropen", "fels")
RING1_WEIGHTS = (("mischwald", 40), ("nord", 20), ("tropen", 20), ("fels", 10), ("moor", 10))
RING2_WEIGHTS = (("mischwald", 20), ("nord", 20), ("tropen", 20), ("fels", 15), ("moor", 15))
FIXED = {(0, 0): "heimat", (1, 0): "mischwald"}


def splitmix64(x):
    """Wie Segments.splitmix64 (64 Bit, modulo 2^64)."""
    z = (x + 0x9E3779B97F4A7C15) & MASK64
    z = ((z ^ (z >> 30)) * 0xBF58476D1CE4E5B9) & MASK64
    z = ((z ^ (z >> 27)) * 0x94D049BB133111EB) & MASK64
    return z ^ (z >> 31)


def _u64(x):
    return x & MASK64


def segment_seed(base, i, j):
    """Wie Segments.segment_seed: (0,0) = Grund-Seed, sonst splitmix64 ueber (base, i, j) auf 31 Bit."""
    if i == 0 and j == 0:
        return base
    h = splitmix64(_u64(base))
    h = splitmix64(_u64(h + i))
    h = splitmix64(_u64(h + j))
    return h & 0x7FFFFFFF


def key(base, i, j):
    return splitmix64(_u64(segment_seed(base, i, j) + SALT)) & MASK62


def _weighted(k, weights):
    total = sum(w for _, w in weights)
    r = (k >> 8) % total
    for name, w in weights:
        if r < w:
            return name
        r -= w
    return weights[-1][0]


def _ring1_pick(k, i, j, out):
    """T448: Zug fuer das Ring-1-Segment (i, j) gegen die schon vergebenen Typen in out. Der Zug gilt, wenn weder ein orthogonaler noch ein
    diagonaler Nachbar ihn hat; sonst der erste Typ der Gewichtungsliste, den kein orthogonaler Nachbar hat (Diagonalen sind nur Wunsch)."""
    drawn = _weighted(k, RING1_WEIGHTS)
    orth = [out.get((i + a, j + b)) for a, b in ((1, 0), (-1, 0), (0, 1), (0, -1))]
    diag = [out.get((i + a, j + b)) for a, b in ((1, 1), (1, -1), (-1, 1), (-1, -1))]
    if drawn not in orth and drawn not in diag:
        return drawn
    for name, _w in RING1_WEIGHTS:
        if name not in orth:
            return name
    return drawn


def all_types(base, version=VERSION):
    """Dict (i, j) -> Typ fuer alle (2*MAX_IJ+1)^2 Segmente. version: VERSION (types2) oder LEGACY (types1)."""
    out = dict(FIXED)
    ring1, ring2 = [], []
    for i in range(-MAX_IJ, MAX_IJ + 1):
        for j in range(-MAX_IJ, MAX_IJ + 1):
            if (i, j) in FIXED:
                continue
            ring = max(abs(i), abs(j))
            (ring1 if ring == 1 else ring2).append((key(base, i, j), i, j))
    ring1.sort()
    ring2.sort()
    for n, (k, i, j) in enumerate(ring1):
        if n < len(RING1_FORCED):
            out[(i, j)] = RING1_FORCED[n]
        elif version == LEGACY:
            out[(i, j)] = _weighted(k, RING1_WEIGHTS)
        else:
            out[(i, j)] = _ring1_pick(k, i, j, out)
    for n, (k, i, j) in enumerate(ring2):
        out[(i, j)] = "vulkan" if n == 0 else _weighted(k, RING2_WEIGHTS)
    return out


def island_type(base, i, j, gen=None):
    """Typ des Segments (i, j). Alte Welt (gen ohne 'islands'): ueberall 'heimat' wie vor T300."""
    version = VERSION if gen is None else gen.get("islands")
    if version not in (VERSION, LEGACY):
        return "heimat"
    if max(abs(i), abs(j)) > MAX_IJ:
        return "heimat"
    return all_types(base, version)[(i, j)]
