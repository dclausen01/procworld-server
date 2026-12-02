"""T223: gebaute Module als Hindernis fuer Kreaturen im Hub - dieselbe Regel wie Builder.creature_push / creature_contact / creature_line_blocked im Spiel.

Ein Quader haelt eine Kreatur auf, wenn er das Band Boden + FOOT .. Boden + HEAD schneidet; begehbare Module (Boden, Treppe, Steg) bis STEP ueber dem Boden
werden betreten. Tuerblatt zu = fest (Kreaturen oeffnen nicht), offen = Durchgang. Der Hub kennt kein Gelaende: als Bodenhoehe eines Moduls gilt die
Unterkante seines Stapels (kleinste pos.y aller Module, deren Grundflaeche es ueberdeckt - Wand auf Boden: der Boden; Wand im Obergeschoss: der Boden
darunter). Grundplatten (Boden ohne 'elevated') reichen bis ins Gelaende (Unterbau im Spiel)."""
import heapq
import math

HEAD, STEP, FOOT = 1.0, 0.3, 0.1
CELL = 4.0      # Rasterzelle des Index (nach Modulmitte)
FCELL = 8.0     # Rasterzelle des Grundflaechen-Index (T232)
REACH = 5.0     # Modulmitte bis Rand eines Quaders hoechstens so weit
PLAN_CELL, PLAN_MARGINS, PLAN_MAX, PLAN_SLACK = 0.5, (4.0, 9.0), 28.0, 0.1   # Wegsuche: Raster, Rand um a und b (kein Weg: der groessere), groesstes Feld je Achse, Planradius kleiner um


def _rot(x, z, a):
    """Wie Vector2(x, z).rotated(a) in Godot."""
    c, s = math.cos(a), math.sin(a)
    return x * c - z * s, x * s + z * c


def seg_hits_rect(ax, az, bx, bz, hx, hz):
    """Strecke a -> b gegen das offene Rechteck |x| < hx, |z| < hz (Plattenverfahren), wie Builder.seg_hits_rect."""
    t0, t1 = 0.0, 1.0
    for o, s, h in ((ax, bx - ax, hx), (az, bz - az, hz)):
        if abs(s) < 1e-9:
            if abs(o) >= h:
                return False
            continue
        ta, tb = (-h - o) / s, (h - o) / s
        if ta > tb:
            ta, tb = tb, ta
        t0, t1 = max(t0, ta), min(t1, tb)
        if t0 >= t1:
            return False
    return True


class Walls:
    """Feste Quader eines Segments. Neu bauen, wenn sich die Module aendern (signature)."""

    def __init__(self, pieces, mods):
        self.boxes = []   # (px, pz, rot, cx, cz, hx, hz, begehbar)
        self.grid = {}
        rows = []
        for p in pieces:
            m = mods.get(p.get("id"))
            if m is None or m.get("vehicle"):
                continue
            boxes = list(m["boxes"])
            if m.get("leaf"):
                lb = m.get("leaf_boxes")
                if lb:
                    boxes.append(lb["open"] if p.get("open") else lb["closed"])
            rows.append((p, m, boxes))
        # Bodenhoehe je Modul: Unterkante des Stapels (Grundflaechen ueberdecken sich in xz)
        foot = [self._footprint(p, boxes) for p, m, boxes in rows]
        # T232: Rasterindex der Grundflaechen statt Paarvergleich aller Module (war O(n^2): 2000 Module = 0,45 s)
        fgrid = {}
        for j, (bx0, bz0, bx1, bz1) in enumerate(foot):
            for gx in range(math.floor(bx0 / FCELL), math.floor(bx1 / FCELL) + 1):
                for gz in range(math.floor(bz0 / FCELL), math.floor(bz1 / FCELL) + 1):
                    fgrid.setdefault((gx, gz), []).append(j)
        for k, (p, m, boxes) in enumerate(rows):
            g = p["pos"][1]
            ax0, az0, ax1, az1 = foot[k]
            cand = set()
            for gx in range(math.floor(ax0 / FCELL), math.floor(ax1 / FCELL) + 1):
                for gz in range(math.floor(az0 / FCELL), math.floor(az1 / FCELL) + 1):
                    cand.update(fgrid.get((gx, gz), ()))
            for j in cand:
                bx0, bz0, bx1, bz1 = foot[j]
                if rows[j][0]["pos"][1] < g and ax0 < bx1 and bx0 < ax1 and az0 < bz1 and bz0 < az1:
                    g = rows[j][0]["pos"][1]
            walk = bool(m.get("walk"))
            ground_floor = m.get("place") == "floor" and m.get("shape") == "box" and not m.get("elevated")
            rot = int(p.get("rot", 0)) * math.pi * 0.5
            px, py, pz = p["pos"]
            for b in boxes:
                lo = py + b["c"][1] - b["s"][1] * 0.5
                hi = lo + b["s"][1]
                if ground_floor:
                    lo = min(lo, g - 1.0)   # Unterbau bis ins Gelaende
                if walk and hi <= g + STEP + 0.001:
                    continue
                if lo >= g + HEAD or hi <= g + FOOT:
                    continue
                self.boxes.append((px, pz, rot, b["c"][0], b["c"][2], b["s"][0] * 0.5, b["s"][2] * 0.5, walk))
        for i, e in enumerate(self.boxes):
            self.grid.setdefault((math.floor(e[0] / CELL), math.floor(e[1] / CELL)), []).append(i)

    @staticmethod
    def _footprint(p, boxes):
        """Achsenparalleles Rechteck (Welt) um alle Quader des Moduls."""
        rot = int(p.get("rot", 0)) * math.pi * 0.5
        xs, zs = [], []
        for b in boxes:
            for sx in (-0.5, 0.5):
                for sz in (-0.5, 0.5):
                    x, z = _rot(b["c"][0] + sx * b["s"][0], b["c"][2] + sz * b["s"][2], -rot)   # lokal -> Welt
                    xs.append(p["pos"][0] + x)
                    zs.append(p["pos"][2] + z)
        e = 0.01
        return min(xs) + e, min(zs) + e, max(xs) - e, max(zs) - e

    @staticmethod
    def signature(pieces):
        return hash(tuple((p.get("uid"), p.get("id"), tuple(p["pos"]), p.get("rot"), bool(p.get("open"))) for p in pieces))

    def _near(self, x0, z0, x1, z1):
        if not self.grid:
            return []
        out = []
        for cx in range(math.floor((x0 - REACH) / CELL), math.floor((x1 + REACH) / CELL) + 1):
            for cz in range(math.floor((z0 - REACH) / CELL), math.floor((z1 + REACH) / CELL) + 1):
                out.extend(self.grid.get((cx, cz), ()))
        return out

    def _push_once(self, near, x, z, r):
        for i in near:
            px, pz, rot, cx, cz, hx, hz, walk = self.boxes[i]
            qx, qz = _rot(x - px, z - pz, rot)
            qx, qz = qx - cx, qz - cz
            clx, clz = min(max(qx, -hx), hx), min(max(qz, -hz), hz)
            dx, dz = qx - clx, qz - clz
            d = math.hypot(dx, dz)
            if d >= r:
                continue
            if d > 1e-5:
                tx, tz = clx + dx / d * r, clz + dz / d * r
            elif hx - abs(qx) < hz - abs(qz):
                tx, tz = (math.copysign(hx + r, qx) if qx != 0.0 else hx + r), qz
            else:
                tx, tz = qx, (math.copysign(hz + r, qz) if qz != 0.0 else hz + r)
            wx, wz = _rot(tx + cx, tz + cz, -rot)
            x, z = px + wx, pz + wz
        return x, z

    def push(self, x, z, r):
        """Kreis (x, z, r) aus den Quadern schieben (zweimal: Ecken)."""
        near = self._near(x - r, z - r, x + r, z + r)
        if not near:
            return x, z
        x, z = self._push_once(near, x, z, r)
        return self._push_once(near, x, z, r)

    def line_blocked(self, ax, az, bx, bz, r=0.0, solid_only=False):
        """Schneidet die Strecke a -> b einen festen Quader (um r verbreitert)? r = 0: Sichtlinie fuer Schlaege; solid_only: begehbare zaehlen nicht."""
        for i in self._near(min(ax, bx) - r, min(az, bz) - r, max(ax, bx) + r, max(az, bz) + r):
            px, pz, rot, cx, cz, hx, hz, walk = self.boxes[i]
            if walk and solid_only:
                continue
            pax, paz = _rot(ax - px, az - pz, rot)
            pbx, pbz = _rot(bx - px, bz - pz, rot)
            if seg_hits_rect(pax - cx, paz - cz, pbx - cx, pbz - cz, hx + r, hz + r):
                return True
        return False


    def path(self, ax, az, bx, bz, r):
        """Weg um die Module (A* auf PLAN_CELL-Raster, 8 Nachbarn, keine Ecken schneiden), wie Builder.creature_grid_path. [] = kein Weg / Feld zu gross."""
        for m in PLAN_MARGINS:
            p = self._path_in(ax, az, bx, bz, r, m)
            if p:
                return p
        return []

    def _path_in(self, ax, az, bx, bz, r, margin):
        lox, loz = min(ax, bx) - margin, min(az, bz) - margin
        hix, hiz = max(ax, bx) + margin, max(az, bz) + margin
        if hix - lox > PLAN_MAX or hiz - loz > PLAN_MAX:
            return []
        cell = PLAN_CELL
        nx, nz = math.ceil((hix - lox) / cell), math.ceil((hiz - loz) / cell)
        blocked = bytearray(nx * nz)
        rp = max(r - PLAN_SLACK, 0.05)
        for i in self._near(lox, loz, hix, hiz):
            px, pz, rot, cx, cz, hx, hz, walk = self.boxes[i]
            ext = math.hypot(hx, hz) + rp
            wx, wz = _rot(cx, cz, -rot)
            wx, wz = px + wx, pz + wz
            for ix in range(max(0, math.floor((wx - ext - lox) / cell)), min(nx, math.ceil((wx + ext - lox) / cell) + 1)):
                for iz in range(max(0, math.floor((wz - ext - loz) / cell)), min(nz, math.ceil((wz + ext - loz) / cell) + 1)):
                    qx, qz = _rot(lox + (ix + 0.5) * cell - px, loz + (iz + 0.5) * cell - pz, rot)
                    if math.hypot(max(abs(qx - cx) - hx, 0.0), max(abs(qz - cz) - hz, 0.0)) < rp:
                        blocked[iz * nx + ix] = 1
        sx, sz = min(max(math.floor((ax - lox) / cell), 0), nx - 1), min(max(math.floor((az - loz) / cell), 0), nz - 1)
        gx, gz = min(max(math.floor((bx - lox) / cell), 0), nx - 1), min(max(math.floor((bz - loz) / cell), 0), nz - 1)
        start, goal = sz * nx + sx, gz * nx + gx
        blocked[start] = blocked[goal] = 0
        g = [math.inf] * (nx * nz)
        parent = [-1] * (nx * nz)
        done = bytearray(nx * nz)
        g[start] = 0.0
        heap = [(_octile(sx, sz, gx, gz), start)]
        found = False
        while heap:
            _, cur = heapq.heappop(heap)
            if done[cur]:
                continue
            done[cur] = 1
            if cur == goal:
                found = True
                break
            cx_, cz_ = cur % nx, cur // nx
            for dx, dz in ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1)):
                mx, mz = cx_ + dx, cz_ + dz
                if mx < 0 or mz < 0 or mx >= nx or mz >= nz:
                    continue
                m = mz * nx + mx
                if blocked[m] or done[m]:
                    continue
                step = 1.0
                if dx and dz:
                    if blocked[cz_ * nx + mx] or blocked[mz * nx + cx_]:
                        continue   # keine Ecke schneiden
                    step = 1.41421356
                ng = g[cur] + step
                if ng < g[m]:
                    g[m], parent[m] = ng, cur
                    heapq.heappush(heap, (ng + _octile(mx, mz, gx, gz), m))
        if not found:
            return []
        out = [(bx, bz)]
        k = parent[goal]
        while k not in (-1, start):
            out.append((lox + (k % nx + 0.5) * cell, loz + (k // nx + 0.5) * cell))
            k = parent[k]
        out.reverse()
        return out


def _octile(ax, az, bx, bz):
    dx, dz = abs(ax - bx), abs(az - bz)
    return max(dx, dz) + 0.41421356 * min(dx, dz)


NONE = Walls([], {})
