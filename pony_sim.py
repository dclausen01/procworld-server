"""T134: Ponys im Hub (Stufe 3). Wie die Kreaturen (creature_sim) zweidimensional und revierweise: der Hub kennt kein Gelaende, die Clients liefern beim Start je Pony
Heimat, Startpunkt und ein Begehbarkeitsraster. Je Pony fuehrt der Hub Position, Zustand, Zutraulichkeit (0..1), Futterzaehler und Reiter.
Zutraulichkeit steigt EINMAL (nicht je Client): jeder Spieler in der Naehe zaehlt, der Hub rechnet die Kurve aus T130. Gesimult wird ein Pony nur, solange ein Spieler
in ACTIVE_R um seine Heimat ist (oder es geritten wird)."""
import math
import random

HOME_R = 20.0
STRAY_R = 6.0          # T509: so weit ausserhalb des Heimatkreises gilt ein Pony als abgestellt
RESUME_WAIT_S = 3.0
DISMOUNT_SLACK = 5.0   # T509: so weit darf der gemeldete Abstellort von der letzten Stellung abweichen
ACTIVE_R = 60.0
TRUST_START = 0.30
TRUST_CAP_UNFED = 0.65      # ohne Fuettern hoechstens 0,65: Naehe schafft Vertrauen, die Bindung kommt vom Futter
TRUST_RATE_NEAR = 0.30 / 15.0   # T169: je Sekunde bei Aufenthalt < 8 m und Tempo < 2,5 m/s -> 0,30 bis 0,60 in 15 s
TAME_AT = 0.60          # T169: einmal erreicht -> dauerhaft zahm (keine Flucht, kein Verlust durch Sprint/Weggehen)
SHY_S, SHY_R = 60.0, 6.0   # T169: Werkzeugtreffer erschreckt auch ein zahmes Pony (60 s Abstand), zahm bleibt es
FEED_MAX, FEED_DECAY_S = 5, 600.0   # T169: Zaehler 0..5, verfaellt um 1 je 10 min
NEAR_R, NEAR_SPEED = 8.0, 2.5
SPRINT_R, SPRINT_SPEED, SPRINT_DROP, SPRINT_COOLDOWN = 5.0, 6.5, 0.30, 3.0
HIT_DROP = 0.50
FAR_R, FAR_RATE = 20.0, 0.10 / 60.0   # -0,10 je 60 s jenseits 20 m (vom naechsten Spieler)
FLEE_TRUST, FLEE_R, FLEE_SPEED_MIN = 0.6, 16.0, 3.0
FLEE_PACE, WANDER_PACE = 5.0, 0.8
FEED_MIN_TRUST, FEED_REACH, FEED_GAIN = 0.55, 2.5 + 1.0, 0.10   # Reichweite mit Schlupf fuer Netzverzoegerung
MOUNT_MIN_TRUST, MOUNT_MIN_FEEDS, MOUNT_REACH = 0.6, 3, 2.5 + 1.0   # T169: reitbar (einmal 5 Gaben) und Zaehler >= 3
HIT_REACH = 3.0 + 1.5
GRID_N = 19
GRID_CELL = 2.0
MAX_PONIES = 64


def _dist(ax, az, bx, bz):
    return math.hypot(ax - bx, az - bz)


class Pony:
    def __init__(self, i, d, seed):
        self.i = i
        self.hx, self.hz = float(d["hx"]), float(d["hz"])
        self.x, self.z = float(d.get("x", d["hx"])), float(d.get("z", d["hz"]))
        self.yaw = float(d.get("yaw", 0.0))
        grid = d.get("grid")
        self.grid = grid if isinstance(grid, str) and len(grid) == GRID_N * GRID_N and set(grid) <= {"0", "1"} else None
        self.trust = float(d.get("trust", TRUST_START))
        self.feeds = min(int(d.get("feeds", 0)), FEED_MAX)
        self.tame = bool(d.get("tame", self.trust >= TAME_AT))          # T169 (aeltere Staende: zahm, wer schon 0,60 hatte)
        self.rideable = bool(d.get("rideable", int(d.get("feeds", 0)) >= FEED_MAX))
        self.fd_t = float(d.get("fd_t", 0.0))
        self.shy = 0.0
        self.rider = 0            # Spieler-id; wird nicht gespeichert
        self.wait = 0.0           # T509: so lange darf der Reiter noch ohne Stellung sein
        self.state = "graze"      # graze | wander | flee | calm | ridden
        self.t = 2.0
        self.sprint_cd = 0.0
        self.rng = random.Random(seed * 7919 + i)
        if _dist(self.x, self.z, self.hx, self.hz) > HOME_R + STRAY_R:
            self.settle()   # T509: Staende davor: weit weg abgestellt

    def settle(self, grid=None):
        """T509: Der Abstellort wird Heimat. Ohne Raster vom Client (Abriss, aelterer Client) kennt der Hub das Gelaende dort nicht: es bleibt stehen."""
        ok = isinstance(grid, str) and len(grid) == GRID_N * GRID_N and set(grid) <= {"0", "1"}
        self.hx, self.hz = self.x, self.z
        self.grid = grid if ok else "0" * (GRID_N * GRID_N)

    def leave(self, grid=None):
        """T509: Reiter weg. Nah der Heimat bleibt es bei ihr."""
        self.rider, self.state, self.wait = 0, "calm", 0.0
        if _dist(self.x, self.z, self.hx, self.hz) > (0.5 if grid is not None else HOME_R):
            self.settle(grid)

    def entry(self):
        return [self.i, round(self.x, 2), round(self.z, 2), round(self.yaw, 3), self.state, round(self.trust, 3), self.feeds, self.rider, int(self.tame), int(self.rideable)]

    def saved(self):
        d = {"hx": self.hx, "hz": self.hz, "x": round(self.x, 2), "z": round(self.z, 2), "yaw": round(self.yaw, 3), "trust": round(self.trust, 4), "feeds": self.feeds,
             "tame": self.tame, "rideable": self.rideable, "fd_t": round(self.fd_t, 1)}
        if self.grid:
            d["grid"] = self.grid
        return d

    def walkable(self, x, z):
        if self.grid is None:
            return True
        cx = int((x - self.hx) / GRID_CELL + GRID_N / 2.0)
        cz = int((z - self.hz) / GRID_CELL + GRID_N / 2.0)
        return 0 <= cx < GRID_N and 0 <= cz < GRID_N and self.grid[cz * GRID_N + cx] == "1"

    def walk(self, ang, dist):
        nx, nz = self.x + math.cos(ang) * dist, self.z + math.sin(ang) * dist
        ox, oz = nx - self.hx, nz - self.hz
        r = math.hypot(ox, oz)
        reach = max(HOME_R, _dist(self.x, self.z, self.hx, self.hz))   # T509: nur bremsen, nicht an den Heimatkreis springen
        if r > reach:
            nx, nz = self.hx + ox / r * reach, self.hz + oz / r * reach
        if not self.walkable(nx, nz):
            return False
        self.x, self.z, self.yaw = nx, nz, ang
        return True

    def set_trust(self, v):
        cap = 1.0 if (self.feeds > 0 or self.rideable) else TRUST_CAP_UNFED
        self.trust = min(max(v, 0.0), cap)
        if self.trust >= TAME_AT - 1e-9:
            self.tame = True

    def decay(self, dt):
        """T169: Futterzaehler -1 je FEED_DECAY_S (laeuft fuer alle Ponys, auch ohne Spieler in der Naehe). True, wenn sich etwas geaendert hat."""
        if self.feeds <= 0:
            self.fd_t = 0.0
            return False
        self.fd_t += dt
        ch = False
        while self.fd_t >= FEED_DECAY_S and self.feeds > 0:
            self.fd_t -= FEED_DECAY_S
            self.feeds -= 1
            ch = True
        return ch


class PonySim:
    def __init__(self, entries, seed=0):
        self.list = [Pony(i, d, seed) for i, d in enumerate(entries[:MAX_PONIES])]
        self.changed = False     # fuer das Speichern

    @staticmethod
    def parse(entries):
        if not isinstance(entries, list) or not 0 < len(entries) <= MAX_PONIES:
            raise ValueError("ponies: 1..%d Eintraege" % MAX_PONIES)
        for d in entries:
            if not isinstance(d, dict):
                raise ValueError("ponies: Eintrag ist kein Objekt")
            for k in ("hx", "hz"):
                v = d.get(k)
                if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v or abs(v) > 1e6:
                    raise ValueError("ponies: %s ungueltig" % k)
        return entries

    def snapshot(self):
        return [p.entry() for p in self.list]

    def to_saved(self):
        return [p.saved() for p in self.list]

    def rider_of(self, pid):
        for p in self.list:
            if p.rider == pid:
                return p
        return None

    def release_rider(self, pid):
        p = self.rider_of(pid)
        if p is not None:
            p.leave()
            self.changed = True
            return p
        return None

    def tick(self, dt, players):
        """players: [{id, x, z, speed}]. Gibt die Eintraege der aktiven Ponys."""
        out = []
        by_id = {p["id"]: p for p in players}
        for p in self.list:
            if p.decay(dt):
                self.changed = True
            if p.rider:
                r = by_id.get(p.rider)
                if r is None and p.wait > 0.0:
                    p.wait -= dt   # T509: gerade wieder verbunden, noch keine Stellung gemeldet
                    continue
                if r is None:
                    p.leave()
                else:
                    p.x, p.z = r["x"], r["z"]
                    p.state = "ridden"
                    out.append(p.entry())
                    continue
            near_pl = [q for q in players if _dist(q["x"], q["z"], p.hx, p.hz) <= ACTIVE_R]
            if not near_pl:
                continue
            self._step(p, dt, players, near_pl)
            out.append(p.entry())
        return out

    def _step(self, p, dt, players, near_pl):
        p.sprint_cd = max(p.sprint_cd - dt, 0.0)
        dmin = min(_dist(q["x"], q["z"], p.x, p.z) for q in near_pl)
        # --- Zutraulichkeit (einmal, nicht je Client) ---
        v = p.trust
        if any(_dist(q["x"], q["z"], p.x, p.z) < NEAR_R and q.get("speed", 0.0) < NEAR_SPEED for q in near_pl):
            v += TRUST_RATE_NEAR * dt
        if not p.tame:   # T169: zahm verliert nichts mehr durch Sprint und Weggehen
            if p.sprint_cd <= 0.0 and any(_dist(q["x"], q["z"], p.x, p.z) < SPRINT_R and q.get("speed", 0.0) > SPRINT_SPEED for q in near_pl):
                v -= SPRINT_DROP
                p.sprint_cd = SPRINT_COOLDOWN
            if dmin > FAR_R:
                v -= FAR_RATE * dt
        before = p.trust
        p.set_trust(v)
        if abs(p.trust - before) > 1e-9:
            self.changed = True
        # --- Verhalten ---
        if p.shy > 0.0:   # T169: erschrocken: haelt SHY_R Abstand, bleibt zahm
            p.shy = max(p.shy - dt, 0.0)
            p.state = "shy"
            q = min(near_pl, key=lambda s: _dist(s["x"], s["z"], p.x, p.z))
            if _dist(q["x"], q["z"], p.x, p.z) < SHY_R:
                p.walk(math.atan2(p.z - q["z"], p.x - q["x"]), FLEE_PACE * 0.6 * dt)
            return
        scary = [q for q in near_pl if _dist(q["x"], q["z"], p.x, p.z) < FLEE_R and q.get("speed", 0.0) > FLEE_SPEED_MIN]
        if not p.tame and p.trust < FLEE_TRUST and scary:
            q = min(scary, key=lambda s: _dist(s["x"], s["z"], p.x, p.z))
            p.state = "flee"
            p.walk(math.atan2(p.z - q["z"], p.x - q["x"]), FLEE_PACE * dt)
            return
        if p.tame or p.trust >= FLEE_TRUST:
            if p.state in ("flee", "wander", "graze", "shy"):
                p.state = "calm"   # bleibt stehen, laesst bis 1,5 m heran
            return
        p.t -= dt
        if p.t <= 0.0:
            if p.state == "wander":
                p.state, p.t = "graze", 4.0 + p.rng.random() * 6.0
            else:
                p.state, p.t = "wander", 2.0 + p.rng.random() * 3.0
                ox, oz = p.x - p.hx, p.z - p.hz
                p.yaw = math.atan2(-oz, -ox) if math.hypot(ox, oz) > HOME_R * 0.8 else p.rng.random() * math.tau
        if p.state == "wander":
            if not p.walk(p.yaw, WANDER_PACE * dt):
                p.yaw += 1.9

    # --- Operationen der Spieler ---
    def feed(self, i, pid, px, pz):
        p = self._get(i)
        if isinstance(p, str):
            return {"ok": False, "reason": p}
        if px is None or _dist(px, pz, p.x, p.z) > FEED_REACH:
            return {"ok": False, "reason": "Pony ist zu weit weg"}
        if not p.tame:   # T169: Fuettern setzt zahm voraus
            return {"ok": False, "reason": "Das Pony traut dir noch nicht"}
        if p.shy > 0.0:
            return {"ok": False, "reason": "Das Pony ist erschrocken"}
        if p.feeds <= 0:
            p.fd_t = 0.0
        p.feeds = min(p.feeds + 1, FEED_MAX)
        if p.feeds >= FEED_MAX:
            p.rideable = True   # T169: dauerhaft reitbar
        p.set_trust(p.trust + FEED_GAIN)
        self.changed = True
        return {"ok": True, "feeds": p.feeds, "trust": round(p.trust, 3), "rideable": p.rideable}

    def mount(self, i, pid, px, pz, resume=False):
        """resume (T509): nach einem Verbindungsabriss weiterreiten - Abstand und Futterzaehler sind dann kein Grund, frei und reitbar muss es sein."""
        p = self._get(i)
        if isinstance(p, str):
            return {"ok": False, "reason": p}
        if self.rider_of(pid) is not None:
            return {"ok": False, "reason": "Du sitzt schon auf einem Pony"}
        if p.rider:
            return {"ok": False, "reason": "Pony ist schon besetzt"}
        if not resume and (px is None or _dist(px, pz, p.x, p.z) > MOUNT_REACH):
            return {"ok": False, "reason": "Pony ist zu weit weg"}
        if not p.rideable:
            return {"ok": False, "reason": "Das Pony traut dir noch nicht genug (%d/%d gefuettert)" % (p.feeds, FEED_MAX)}
        if p.feeds < MOUNT_MIN_FEEDS and not resume:
            return {"ok": False, "reason": "Das Pony braucht erst einen Flachs"}
        p.rider, p.state, p.wait = pid, "ridden", RESUME_WAIT_S if resume else 0.0
        return {"ok": True, "rider": pid}

    def dismount(self, pid, x=None, z=None, grid=None):
        p = self.rider_of(pid)
        if p is None:
            return {"ok": False, "reason": "Du sitzt auf keinem Pony"}
        num = all(isinstance(v, (int, float)) and not isinstance(v, bool) and v == v for v in (x, z))
        if num and _dist(x, z, p.x, p.z) <= DISMOUNT_SLACK:
            p.x, p.z = float(x), float(z)   # T509: der Client weiss es genauer (pos kommt 10-mal je s)
        else:
            grid = None   # das Raster gehoert zu einer anderen Stelle
        p.leave(grid)
        self.changed = True
        return {"ok": True, "i": p.i}

    def hit(self, i, pid, px, pz):
        """Treffer mit einem Werkzeug: -0,50 Zutraulichkeit."""
        p = self._get(i)
        if isinstance(p, str):
            return {"ok": False, "reason": p}
        if px is None or _dist(px, pz, p.x, p.z) > HIT_REACH:
            return {"ok": False, "reason": "zu weit weg"}
        if p.tame:   # T169: erschrickt 60 s, bleibt zahm
            p.shy = SHY_S
        else:
            p.set_trust(p.trust - HIT_DROP)
        self.changed = True
        return {"ok": True, "trust": round(p.trust, 3)}

    def _get(self, i):
        if isinstance(i, bool) or not isinstance(i, int) or not 0 <= i < len(self.list):
            return "Pony gibt es nicht"
        return self.list[i]
