"""T133: Kreaturen im Hub (Revier-Gating). Zweidimensional (x, z): der Hub kennt kein Gelaende. Die Clients liefern beim Start je Kreatur Heimat, Startpunkt
und ein Begehbarkeitsraster (2-m-Zellen um die Heimat, aus Wasser/Gefaelle/Ruinen); die Hoehe setzt jeder Client aus seinem Gelaende.
Simuliert wird eine Kreatur NUR, solange ein Spieler in ACTIVE_R (m) um ihre Heimat ist; sonst steht sie still und kostet nichts (nur die Wiederbelebung laeuft
mit der Uhr weiter). Treffer prueft der Hub (Reichweite, Schaden); Schaden an Spielern meldet er dem getroffenen Client (cdamage), der Lebenspunkte bleiben lokal."""
import math
import random

REVIER_R = 18.0
ACTIVE_R = 60.0          # Spieler in diesem Abstand zur Heimat weckt die Kreatur (Sichtweite 22/30 + Revier 18, mit Luft)
HP = 6
SIGHT_NIGHT, SIGHT_DAY, LOSE = 22.0, 5.0, 30.0
SPEED_DAY, SPEED_NIGHT, SPEED_CHASE_NIGHT, SPEED_CHASE_DAY = 0.7, 1.8, 3.4, 1.4
ATTACK_R, ATTACK_CD, STRIKE_REACH = 1.7, 1.3, 1.3
WINDUP_S, STRIKE_S, RECOVER_S = 0.5, 0.12, 0.25
STUN_S, KNOCKBACK = 0.6, 1.5
RESPAWN_S = 300.0
REACH_HIT = 2.6 + 1.5    # Spieler-Hieb: REACH des Clients + Schlupf fuer Netzverzoegerung und Bewegung
MAX_DMG = 2
GRID_N = 19              # 19 x 19 Zellen a 2 m: +-19 m um die Heimat
GRID_CELL = 2.0
MAX_CREATURES = 64
# T150: Steinlaeufer (kind "runner"); gleiche Zahlen wie scripts/creatures.gd
R_HP = 10
R_SPEED_DAY, R_SPEED_NIGHT = 1.5, 3.0
R_SIGHT_DAY, R_SIGHT_NIGHT = 10.0, 22.0
R_REVIER = 25.0
R_WINDUP_S, R_JUMP_S, R_JUMP_DIST, R_JUMP_FROM = 0.4, 0.5, 3.5, 4.0
R_HIT_R = 1.6
R_RECOVER_S, R_CD = 1.2, 1.0
R_DODGE = 0.4
R_LOSE_S = 8.0


def _dist(ax, az, bx, bz):
    return math.hypot(ax - bx, az - bz)


class Creature:
    def __init__(self, i, d, seed):
        self.i = i
        self.hx, self.hz = float(d["hx"]), float(d["hz"])
        self.x, self.z = float(d["x"]), float(d["z"])
        self.yaw = float(d.get("yaw", 0.0))
        grid = d.get("grid")
        self.runner = d.get("kind") == "runner"
        self.grid = grid if isinstance(grid, str) and len(grid) == GRID_N * GRID_N and set(grid) <= {"0", "1", "2"} else None
        self.flat_t = 0.0
        self.lx = self.lz = self.jx = self.jz = 0.0
        self.state = "rest"      # rest | patrol | chase | stun | dead
        self.atk = ""            # "" | windup | strike | recover
        self.t = 2.0
        self.cd = 0.0
        self.at = 0.0
        self.hp = R_HP if self.runner else HP
        self.respawn = 0.0
        self.active = False
        self.rng = random.Random(seed * 1000003 + i)

    def entry(self):
        e = [self.i, round(self.x, 2), round(self.z, 2), round(self.yaw, 3), self.state, self.atk, self.hp]
        if self.runner and self.atk in ("jump", "recover"):
            e += [round(self.lx, 2), round(self.lz, 2), round(self.jx, 2), round(self.jz, 2)]   # T150: Landepunkt und Startpunkt des Sprungs
        return e

    def cell(self, x, z):
        if self.grid is None:
            return "1"
        cx = int((x - self.hx) / GRID_CELL + GRID_N / 2.0)
        cz = int((z - self.hz) / GRID_CELL + GRID_N / 2.0)
        if not (0 <= cx < GRID_N and 0 <= cz < GRID_N):
            return "0"
        return self.grid[cz * GRID_N + cx]

    def walkable(self, x, z):
        if self.grid is None:
            return True
        cx = int((x - self.hx) / GRID_CELL + GRID_N / 2.0)
        cz = int((z - self.hz) / GRID_CELL + GRID_N / 2.0)
        if not (0 <= cx < GRID_N and 0 <= cz < GRID_N):
            return False
        return self.grid[cz * GRID_N + cx] in ("1", "2")

    def walk(self, ang, dist, lights):
        nx, nz = self.x + math.cos(ang) * dist, self.z + math.sin(ang) * dist
        offx, offz = nx - self.hx, nz - self.hz
        r = math.hypot(offx, offz)
        rr = R_REVIER if self.runner else REVIER_R
        if r > rr:   # am Rand des Reviers entlang gleiten
            nx, nz = self.hx + offx / r * rr, self.hz + offz / r * rr
        if not self.walkable(nx, nz):
            return False
        if in_light(nx, nz, lights) and not in_light(self.x, self.z, lights):
            return False
        self.x, self.z, self.yaw = nx, nz, ang
        return True


SHIELD_HALF_DEG = 15.0   # T149: Schild blockt nur den Kegel von vorn (halber Winkel)


def shield_blocks(target, cx, cz):
    """T149: True, wenn der Spieler das Schild oben hat und die Kreatur (cx, cz) im Kegel vor ihm steht."""
    if not target.get("sh"):
        return False
    dx, dz = cx - target["x"], cz - target["z"]
    d = math.hypot(dx, dz)
    if d < 1e-6:
        return True
    yaw = target.get("yaw", 0.0)
    fx, fz = -math.sin(yaw), -math.cos(yaw)   # Godot: Blick = -Z, um yaw gedreht
    cosang = (dx * fx + dz * fz) / d
    return cosang >= math.cos(math.radians(SHIELD_HALF_DEG))


def in_light(x, z, lights):
    return any(_dist(x, z, lx, lz) < r for lx, lz, r in lights)


class CreatureSim:
    def __init__(self, entries, seed=0):
        self.list = [Creature(i, d, seed) for i, d in enumerate(entries[:MAX_CREATURES])]
        self.seq = 0

    @staticmethod
    def parse(entries):
        """Prueft die Liste vom Client; gibt sie zurueck oder wirft ValueError."""
        if not isinstance(entries, list) or not 0 < len(entries) <= MAX_CREATURES:
            raise ValueError("creatures: 1..%d Eintraege" % MAX_CREATURES)
        for d in entries:
            if not isinstance(d, dict):
                raise ValueError("creatures: Eintrag ist kein Objekt")
            for k in ("hx", "hz", "x", "z"):
                v = d.get(k)
                if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v or abs(v) > 1e6:
                    raise ValueError("creatures: %s ungueltig" % k)
        return entries

    def snapshot(self):
        return [c.entry() for c in self.list]

    def tick(self, dt, players, night, lights):
        """Einen Schritt. players: [{id, x, z}], night: bool, lights: [(x, z, r)]. Gibt (aktive Eintraege, Ereignisse [(art, i, spieler_id)])."""
        events = []
        out = []
        sight = SIGHT_NIGHT if night else SIGHT_DAY
        for c in self.list:
            if c.state == "dead":
                c.respawn -= dt   # die Uhr laeuft auch ohne Spieler weiter
                if c.respawn <= 0.0:
                    c.x, c.z = c.hx + (0.0 if c.runner else 5.0), c.hz
                    c.hp, c.state, c.atk, c.t, c.cd = (R_HP if c.runner else HP), "rest", "", 2.0, 1.0
                    c.active = False
                continue
            near = [p for p in players if _dist(p["x"], p["z"], c.hx, c.hz) <= ACTIVE_R]
            c.active = bool(near)
            if not near:
                continue
            self._step(c, dt, near, night, sight, lights, events)
            out.append(c.entry())
        return out, events

    def _step(self, c, dt, near, night, sight, lights, events):
        c.cd = max(c.cd - dt, 0.0)
        target = min(near, key=lambda p: _dist(p["x"], p["z"], c.x, c.z))   # der naechste Spieler wird angegriffen
        dist = _dist(target["x"], target["z"], c.x, c.z)
        # aus dem Licht weichen
        if in_light(c.x, c.z, lights):
            bx = bz = 0.0
            for lx, lz, r in lights:
                d = _dist(c.x, c.z, lx, lz)
                if d < r:
                    bx += (c.x - lx) / d if d > 0.01 else 1.0
                    bz += (c.z - lz) / d if d > 0.01 else 0.0
            n = math.hypot(bx, bz)
            if n > 0:
                c.x, c.z = c.x + bx / n * 3.0 * dt, c.z + bz / n * 3.0 * dt
                c.state, c.t, c.atk = "rest", 0.5, ""
                return
        if c.state == "stun":
            c.t -= dt
            if c.t <= 0.0:
                c.state, c.t = "rest", 1.0
            return
        if c.runner:
            self._runner(c, dt, target, dist, night, lights, events)
            return
        if c.atk:
            self._attack(c, dt, target, lights, events)
            return
        chasing = c.state == "chase"
        if dist < sight or (chasing and dist < LOSE):
            c.state = "chase"
            ang = math.atan2(target["z"] - c.z, target["x"] - c.x)
            c.yaw = ang
            spd = SPEED_CHASE_NIGHT if night else SPEED_CHASE_DAY
            if dist > ATTACK_R * 0.9:
                for off in (0.0, 0.7, -0.7, 1.4, -1.4):
                    if c.walk(ang + off, spd * dt, lights):
                        break
            elif c.cd <= 0.0 and not in_light(target["x"], target["z"], lights):
                c.atk, c.at = "windup", 0.0
            return
        if chasing:
            c.state, c.t = "rest", 1.5
        c.t -= dt
        if c.t <= 0.0:
            if c.state == "patrol":
                c.state = "rest"
                c.t = (1.0 + c.rng.random() * 2.0) if night else (6.0 + c.rng.random() * 6.0)
            else:
                c.state = "patrol"
                c.t = 2.0 + c.rng.random() * 3.0
                offx, offz = c.x - c.hx, c.z - c.hz
                c.yaw = math.atan2(-offz, -offx) if math.hypot(offx, offz) > REVIER_R * 0.8 else c.rng.random() * math.tau
        if c.state == "patrol":
            if not c.walk(c.yaw, (SPEED_NIGHT if night else SPEED_DAY) * dt, lights):
                c.yaw += 1.9

    def _runner(self, c, dt, target, dist, night, lights, events):
        """T150: Steinlaeufer. Verfolgen -> Ducken -> Sprung (feste Strecke) -> Erholung. Auf ebenem Grund (Zelle "1") verliert er den Spieler nach R_LOSE_S."""
        if c.atk == "windup":
            c.at += dt
            c.yaw = math.atan2(target["z"] - c.z, target["x"] - c.x)
            if c.at >= R_WINDUP_S:
                reach = min(dist, R_JUMP_DIST)
                c.jx, c.jz = c.x, c.z
                c.lx, c.lz = c.x + math.cos(c.yaw) * reach, c.z + math.sin(c.yaw) * reach
                c.atk, c.at = "jump", 0.0
            return
        if c.atk == "jump":
            c.at += dt
            t = min(c.at / R_JUMP_S, 1.0)
            c.x, c.z = c.jx + (c.lx - c.jx) * t, c.jz + (c.lz - c.jz) * t
            if c.at >= R_JUMP_S:
                if _dist(target["x"], target["z"], c.lx, c.lz) <= R_HIT_R and not in_light(target["x"], target["z"], lights):
                    if shield_blocks(target, c.lx, c.lz):
                        events.append(("cblock", c.i, target["id"]))
                    else:
                        events.append(("cdamage", c.i, target["id"]))
                c.atk, c.at, c.cd = "recover", 0.0, R_CD
            return
        if c.atk == "recover":
            c.at += dt
            if c.at >= R_RECOVER_S:
                c.atk, c.at = "", 0.0
            return
        if c.state == "return":
            dh = _dist(c.hx, c.hz, c.x, c.z)
            if dh < 3.0:
                c.state, c.t, c.flat_t = "rest", 2.0, 0.0
            else:
                c.walk(math.atan2(c.hz - c.z, c.hx - c.x), (R_SPEED_NIGHT if night else R_SPEED_DAY) * dt, lights)
            return
        sight = R_SIGHT_NIGHT if night else R_SIGHT_DAY
        chasing = c.state == "chase"
        if dist < sight or (chasing and dist < LOSE):
            c.state = "chase"
            ang = math.atan2(target["z"] - c.z, target["x"] - c.x)
            c.yaw = ang
            if c.cell(c.x, c.z) == "1":
                c.flat_t += dt
                if c.flat_t >= R_LOSE_S:
                    c.state, c.flat_t = "return", 0.0
                    return
            else:
                c.flat_t = 0.0
            if dist <= R_JUMP_FROM:
                if c.cd <= 0.0 and not in_light(target["x"], target["z"], lights):
                    c.atk, c.at = "windup", 0.0
                return
            spd = R_SPEED_NIGHT if night else R_SPEED_DAY
            for off in (0.0, 0.7, -0.7, 1.4, -1.4):
                if c.walk(ang + off, spd * dt, lights):
                    break
            return
        if chasing:
            c.state, c.t = "rest", 1.5
        c.flat_t = 0.0
        c.t -= dt
        if c.t <= 0.0:
            if c.state == "patrol":
                c.state = "rest"
                c.t = (1.0 + c.rng.random() * 2.0) if night else (6.0 + c.rng.random() * 6.0)
            else:
                c.state = "patrol"
                c.t = 2.0 + c.rng.random() * 3.0
                offx, offz = c.x - c.hx, c.z - c.hz
                c.yaw = math.atan2(-offz, -offx) if math.hypot(offx, offz) > R_REVIER * 0.8 else c.rng.random() * math.tau
        if c.state == "patrol":
            if not c.walk(c.yaw, (SPEED_NIGHT if night else SPEED_DAY) * dt, lights):
                c.yaw += 1.9

    def _attack(self, c, dt, target, lights, events):
        c.at += dt
        if c.atk == "windup":
            c.yaw = math.atan2(target["z"] - c.z, target["x"] - c.x)
            if c.at >= WINDUP_S:
                if _dist(target["x"], target["z"], c.x, c.z) <= ATTACK_R * STRIKE_REACH and not in_light(target["x"], target["z"], lights):
                    if shield_blocks(target, c.x, c.z):
                        events.append(("cblock", c.i, target["id"]))   # T149: geblockt, kein Schaden
                    else:
                        events.append(("cdamage", c.i, target["id"]))   # der getroffene Client zieht das Herz ab (Licht und Lebenspunkte kennt nur er)
                c.atk, c.at, c.cd = "strike", 0.0, ATTACK_CD
        elif c.atk == "strike":
            if c.at >= STRIKE_S:
                c.atk, c.at = "recover", 0.0
        elif c.atk == "recover":
            if c.at >= RECOVER_S:
                c.atk, c.at = "", 0.0

    def hit(self, i, dmg, px, pz):
        """Treffer eines Spielers (px, pz = seine zuletzt gemeldete Position). {ok, reason, hp, killed, x, z}."""
        if not isinstance(i, int) or isinstance(i, bool) or not 0 <= i < len(self.list):
            return {"ok": False, "reason": "Kreatur gibt es nicht"}
        if isinstance(dmg, bool) or not isinstance(dmg, int) or not 1 <= dmg <= MAX_DMG:
            return {"ok": False, "reason": "Schaden muss 1..%d sein" % MAX_DMG}
        c = self.list[i]
        if c.state == "dead":
            return {"ok": False, "reason": "schon erledigt"}
        if px is None or _dist(px, pz, c.x, c.z) > REACH_HIT:
            return {"ok": False, "reason": "zu weit weg (%.1f m, hoechstens %.1f)" % (_dist(px, pz, c.x, c.z) if px is not None else -1, REACH_HIT)}
        if c.runner and c.atk != "recover" and c.state != "stun" and c.rng.random() < R_DODGE:
            return {"ok": True, "hp": c.hp, "killed": False, "dodged": True, "x": c.x, "z": c.z}   # T150: ausgewichen
        c.hp -= dmg
        if c.hp <= 0:
            c.hp, c.state, c.atk, c.respawn = 0, "dead", "", RESPAWN_S
            return {"ok": True, "hp": 0, "killed": True, "x": c.x, "z": c.z}
        ang = math.atan2(c.z - pz, c.x - px) if _dist(px, pz, c.x, c.z) > 0.01 else c.yaw + math.pi
        c.walk(ang, KNOCKBACK, [])
        c.state, c.atk, c.t = "stun", "", STUN_S
        return {"ok": True, "hp": c.hp, "killed": False, "x": c.x, "z": c.z}
