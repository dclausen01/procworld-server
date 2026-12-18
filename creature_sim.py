"""T133: Kreaturen im Hub (Revier-Gating). Zweidimensional (x, z): der Hub kennt kein Gelaende. Die Clients liefern beim Start je Kreatur Heimat, Startpunkt
und ein Begehbarkeitsraster (2-m-Zellen um die Heimat, aus Wasser/Gefaelle/Ruinen); die Hoehe setzt jeder Client aus seinem Gelaende.
Simuliert wird eine Kreatur NUR, solange ein Spieler in ACTIVE_R (m) um ihre Heimat ist; sonst steht sie still und kostet nichts (nur die Wiederbelebung laeuft
mit der Uhr weiter). Treffer prueft der Hub (Reichweite, Schaden); Schaden an Spielern meldet er dem getroffenen Client (cdamage), der Lebenspunkte bleiben lokal."""
import math
import os
import random

import creature_walls
import island_enemies as ie

REVIER_R = 18.0
ACTIVE_R = 60.0          # Spieler in diesem Abstand zur Heimat weckt die Kreatur (Sichtweite 22/30 + Revier 18, mit Luft)
HP = 6
SIGHT_NIGHT, SIGHT_DAY, LOSE = 22.0, 5.0, 30.0
SPEED_DAY, SPEED_NIGHT, SPEED_CHASE_NIGHT, SPEED_CHASE_DAY = 0.7, 1.8, 3.4, 1.4
ATTACK_R, ATTACK_CD, STRIKE_REACH = 1.7, 1.3, 1.3
WINDUP_S, STRIKE_S, RECOVER_S = 0.5, 0.12, 0.25
STUN_S, KNOCKBACK = 0.6, 1.5
RESPAWN_S = float(os.environ.get("PW_RESPAWN", "300"))   # T242: Pruefstaende verkuerzen die Wiederkehr
REACH_HIT = 2.6 + 1.5    # Spieler-Hieb: REACH des Clients + Schlupf fuer Netzverzoegerung und Bewegung
MAX_DMG = 5
BURN_S, BURN_DMG, SLOW_S, SLOW_X, PLATE_DEG = 2.0, 1, 3.0, 0.5, 5.0   # T325: Veredelungen (gleich scripts/veredelung.gd)
GRID_N = 19              # 19 x 19 Zellen a 2 m: +-19 m um die Heimat
GRID_CELL = 2.0
MAX_CREATURES = 48       # T358: harte Grenze je Segment (gleich Creatures.SEG_MAX_CREATURES)
# T358: hoechstens CROWD_MAX Gegner gehen im Umkreis CROWD_R auf denselben Spieler los (Koop: +1 je weiterem Spieler, nie mehr als CROWD_COOP_MAX);
# die ueberzaehligen halten Abstand, bis ein Platz frei wird.
CROWD_R = 15.0
CROWD_MAX = 3
CROWD_COOP_MAX = 4
CROWD_BACK = 3.0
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
# T151: Ruinenwaechter (kind "guard"), zwei je Ruine mit Fundstueck (ausser Tutorial); gleiche Zahlen wie scripts/creatures.gd
G_HP = 14
G_SPEED = 1.2
G_AGGRO_R = 40.0         # Umkreis um die Ruine (Mitte gx/gz), in dem er verfolgt
G_LEAVE_S = 20.0         # so lange alle Spieler ausserhalb -> zurueck und reglos
G_EDGE = 1.5             # T201: so weit innerhalb der Grenze gilt der Waechter als an der Grenze
G_RETREAT_S = 2.0        # T201: Rueckzug so lange ...
G_RETREAT_X = 1.5        # ... mit diesem Vielfachen von G_SPEED; Treffer prallen ab
RETREAT_MSG = "Der Waechter zieht sich zurueck"
G_HIT_R = 3.0            # Kegel: Reichweite
G_CONE_DEG = 45.0        # Kegel: halber Winkel
G_DAMAGE = 2
G_PERIOD = 2.5           # Takt je Waechter (Beginn zu Beginn)
G_WINDUP_S = 0.9
# T153: Schattenwolf (kind "wolf", nur nachts) und Bergriese (kind "giant"); gleiche Zahlen wie scripts/creatures.gd
W_HP, W_SPEED, W_WALK = 8, 5.0, 1.6
W_SIGHT, W_LOSE, W_REVIER = 22.0, 35.0, 40.0
W_BITE_R, W_BITE_DEG, W_DAMAGE, W_WINDUP_S, W_CD = 2.2, 45.0, 2, 0.35, 1.5
W_SCENT_S = 3.0          # Spieler im tiefen Wasser (pos.dw) -> nach so vielen Sekunden ist die Spur weg
GI_HP, GI_SPEED = 40, 0.8
GI_SCENT, GI_LOSE, GI_REVIER = 25.0, 35.0, 40.0
GI_TRIGGER, GI_SLAM_R, GI_DAMAGE, GI_WARN_S, GI_RECOVER_S, GI_CD = 4.0, 6.0, 3, 1.5, 0.8, 2.0
# T154: Farbvarianten A..D (Index 0..3): Faktor auf die Leben (Schaden rechnet der getroffene Client)
VAR_HP = (0.7, 1.0, 1.4, 2.0)
# T152: Pfeile. Der Schuetze entscheidet ueber den Treffer; der Hub prueft nur Plausibilitaet (Abstand, Schaden in 0,5-Schritten) und fuehrt die Lebenspunkte.
ARROW_MAX_DMG = 5.0
EXPL_R, EXPL_DMG, EXPL_SLACK = 3.0, 4.0, 1.5   # T241: Explosivpfeil (Slack: Koerperradius und Netzverzoegerung)
ARROW_MAX_R = 90.0       # Abstand Schuetze -> Kreatur (Reichweite bei 45 Grad ~70 m, mit Luft fuer Netzverzoegerung)
EPS = 1e-6               # Rundung beim Aufsummieren von dt (9 x 0,1 < 0,9)
G_GAP = 1.2              # zwei Waechter derselben Ruine beginnen ihre Schlaege mindestens so weit auseinander
GRID_NG = 41             # Waechter: 41 x 41 Zellen a 2 m (+-41 m), damit der 40-m-Umkreis begehbar ist
# T161: Ausweichen vor Pfeilen je Art (nur wer den Schuetzen sieht: nicht dormant/hidden/stun/tot, Steinlaeufer nicht in der Erholung, Schuetze in
# Sichtweite oder schon in Verfolgung), Seitschritt DODGE_STEP m. PW_DODGE (Umgebung) skaliert alle Chancen (0 = aus, fuer Pruefstaende).
ARROW_DODGE = {"": 0.25, "runner": 0.33, "guard": 0.25, "wolf": 0.45, "giant": 0.0, "crab": 0.25, "frostwolf": 0.33, "alpha": 0.33, "lizard": 0.25, "eagle": 0.25, "ember": 0.25, "dragon": 0.0}
DODGE_SEE = {"": SIGHT_NIGHT, "runner": R_SIGHT_NIGHT, "guard": G_AGGRO_R, "wolf": W_SIGHT, "giant": GI_SCENT, "crab": 10.0, "frostwolf": 22.0, "alpha": 22.0, "lizard": 10.0, "eagle": 45.0, "ember": 12.0, "dragon": 60.0}
DODGE_STEP = 0.8
DODGE_SCALE = float(os.environ.get("PW_DODGE", "1"))
# T161: Felswurf des Riesen (aus mehr als TH_MIN bis TH_MAX m getroffen): Ziel = Ort des Schuetzen, Einschlag nach TH_WARN_S auf alle naeher als TH_R,
# hoechstens ein Wurf je TH_CD s. Der Schaden (2 Herzen x Variante) rechnet der getroffene Client (cdamage mit rock).
TH_MIN, TH_MAX, TH_R, TH_WARN_S, TH_CD = 12.0, 30.0, 2.5, 1.2, 4.0


# T223: gebaute Module halten Kreaturen auf (creature_walls.py, gleiche Regel wie Builder.creature_push im Spiel); Koerperradius wie Creatures.body_r
BODY_R, G_SCALE, GI_SCALE = 0.45, 1.3, 2.4
SWEEP_STEP = 0.15        # Teilschritt gegen Module (kleiner als jeder Koerperradius: kein Sprung durch eine Wand, auch bei 0,5 s Schritt)
MIN_PROGRESS = 0.1       # weniger Anteil des Schritts geschafft = versperrt
PLAN_S, PLAN_NONE_S, PLAN_MOVE = 0.5, 2.0, 1.0   # Weg um Module: neu planen nach so vielen s (kein Weg: spaeter), oder wenn das Ziel so weit weiterzieht
PATH_REACHED, PATH_LOOK = 0.35, 8

SAVED_KEYS = ("x", "z", "yaw", "hp", "st", "respawn", "awake")   # T188a: laufender Zustand (nicht Teil der Grunddaten)


# T224: Pfeiltreffer reizt (gleiche Zahlen wie scripts/creatures.gd): zur Stelle des Schuetzen beim Schuss, dort PROV_SEARCH_S suchen, dann aufgeben;
# am Revierrand sofort aufgeben (Leine); ohne Weg PROV_BLOCK_S festgelaufen -> dort suchen.
PROV_SEARCH_S = 8.0
PROV_REACHED = 2.0
PROV_BLOCK_S = 1.0
PROV_LEASH = 0.5
PROV_LOOK = 1.5
FAR = {"id": None, "x": 1e9, "z": 1e9}
# T311: Anlauf im Bogen und Pause nach dem Schlag (gleiche Zahlen und Formeln wie scripts/creatures.gd). Seite und Dauer kommen aus arc_h01 (Index i,
# Zaehler n) - in Python und GDScript dieselbe Ganzzahl-Rechnung, kein Zufallsgenerator.
ARC_DEG = 25.0           # seitlicher Versatz beim Verfolgen ...
ARC_NEAR, ARC_FULL = 5.0, 7.0   # ... unter ARC_NEAR m 0, ab ARC_FULL m voll, dazwischen linear
ARC_SWITCH_MIN, ARC_SWITCH_MAX = 3.0, 5.0   # Seite wechselt alle 3..5 s
PAUSE_MIN, PAUSE_MAX = 0.6, 1.2   # nach jedem Schlag so lange Abstand halten und umkreisen (Radius Reichweite + PAUSE_RING)
PAUSE_RING = 1.0
FEINT_R, FEINT_S = 4.0, 0.4      # Wolf und Steinlaeufer: einmal je Begegnung bei 4 m 0,4 s stehen (Antaeuschen)


# T312: Suchen an der letzten Sichtung und Rueckzug bei wenig Leben (gleiche Zahlen wie scripts/creatures.gd). Verliert eine jagende Kreatur den
# Spieler, laeuft sie zur letzten Sichtung (in ihr Revier geholt, SEEK_IN m vor dem Rand) und sucht dort PROV_SEARCH_S lang (Weg und Suche wie T224).
# Unter FLEE_FRAC der Leben flieht sie FLEE_S lang vom Spieler weg (Jagdtempo), geht heim und heilt REGEN_HP je REGEN_S bis voll.
# Waechter (T201/T254) und Riese (zu stolz) fliehen nicht; der Waechter sucht auch nicht (T254: draussen geht er heim).
SEEK_IN = 1.5
FLEE_FRAC, FLEE_S = 0.25, 8.0
REGEN_S, REGEN_HP = 10.0, 1.0
FLEE_KINDS = ("", "runner", "wolf", "frostwolf", "alpha")
SEEK_KINDS = ("", "runner", "wolf", "giant", "frostwolf", "alpha")


# T313: Gruppen. Jagende Kreaturen derselben Art im Umkreis PACK_R um denselben Spieler bilden eine Gruppe (Waechter haben ihre eigene, T151; der
# Riese ist allein). Einer greift an, bis zu PACK_ACTIVE - 1 umkreisen ihn im Abstand Reichweite + FLANK_RING auf gleich verteilten Plaetzen (2: 180,
# 3: je 120 Grad), weitere warten weiter aussen (+ WAIT_RING) ohne Angriff. Die Angreiferrolle wechselt alle PACK_SWITCH_MIN..MAX s auf den Naechsten,
# sofort (naechster Takt), wenn der Angreifer getroffen wird.
PACK_R = 20.0
PACK_ACTIVE = 3
FLANK_RING, WAIT_RING = 2.0, 4.0
PACK_SWITCH_MIN, PACK_SWITCH_MAX = 4.0, 6.0
PACK_KINDS = ("", "runner", "wolf", "crab", "frostwolf", "alpha")
# T331: Frostwolf-Rudel (gleich scripts/creatures.gd). Ablauf des Schattenwolfs, aber auch tags wach (Sicht F_SIGHT_DAY). Der Leitwolf ruft beim
# Entdecken alle Rudelmitglieder ("pid") im Umkreis HOWL_R; faellt er, fliehen die uebrigen PACK_FLEE_S lang.
FROST_KINDS = ("frostwolf", "alpha")
F_HP, A_HP = 8, 12
F_SIGHT_DAY, F_SIGHT_NIGHT, F_REVIER = 15.0, 22.0, 60.0
HOWL_R, HOWL_LOSE, PACK_FLEE_S = 60.0, 85.0, 10.0
ALPHA_SCALE = 1.25
# T332: Sumpfechse (gleich scripts/creatures.gd). "Ufer" ist der Rand zum Wasser; die Uferkarte "shore" (SHORE_N x SHORE_N Zellen a 1 m um die Heimat,
# je Zelle der Abstand zum Wasser in halben Metern als Zeichen ab "0") kommt vom Client. Angriff auf Spieler <= LZ_SHORE_ATTACK vom Wasser (nicht im Boot),
# an Land hoechstens LZ_CHASE_LAND weit.
L_HP = 12
LZ_SPEED, LZ_WATER_SPEED = 1.0, 4.0
LZ_REACH, LZ_SIGHT, LZ_LOSE, LZ_REVIER = 2.0, 10.0, 16.0, 20.0
LZ_SHORE_ATTACK, LZ_CHASE_LAND = 4.0, 6.0
LZ_WINDUP_S, LZ_CD, LZ_GIVEUP_S = 0.5, 1.5, 3.0
SHORE_N = 41
# T333: Klippenadler (gleich scripts/creatures.gd). "alt" = Hoehe ueber dem Grund (der Hub kennt kein Gelaende; die Spieler melden ihre Hoehe "al"
# und ob sie unter einem Dach sind "rf").
E_HP = 6
EA_SPEED, EA_DIVE, EA_ORBIT, EA_MID, EA_SWING, EA_LOW = 9.0, 22.0, 12.0, 32.0, 4.0, 25.0
EA_SIGHT, EA_ABORT, EA_WARN_S, EA_GROUND_S, EA_CD, EA_HIT = 30.0, 45.0, 1.0, 1.5, 8.0, 1.5
EA_AXE_ALT = 2.5     # hoeher reicht kein Hieb
AIR_MSG = "Zu hoch in der Luft"
# T334: Glutgeist (gleich scripts/creatures.gd). Der Hub kennt weder Wasser noch Wetter: die Spieler melden ihre Tauchtiefe "wd" und ob es regnet "rn".
# Keine Inselfaktoren (er lebt nur auf dem Vulkan, die Werte gelten so).
EM_HP = 10
# T335: Drache im Krater der Vulkaninsel; gleiche Zahlen wie scripts/creatures.gd
DR_HP = 750
DR_SPEED, DR_FLY_SPEED = 4.0, 14.0
DR_GROUND_S, DR_FLY_S, DR_GROUND_LOW_S, DR_FLY_LOW_S, DR_LOW = 30.0, 20.0, 20.0, 15.0, 0.3
DR_SIGHT, DR_LOSE, DR_REVIER = 60.0, 110.0, 60.0   # ab DR_SIGHT m um den Krater beginnt der Kampf; er verlaesst DR_REVIER nie
DR_FIRE_R, DR_WINDUP_S, DR_CD = 9.0, 1.8, 5.0
DR_BEAM_LEN, DR_BEAM_W, DR_BEAM_WINDUP_S, DR_BEAM_CD = 15.0, 2.0, 1.5, 5.0
DR_ORBIT_R, DR_ALT, DR_CLIMB = 22.0, 14.0, 7.0
DR_BODY = 2.0             # T335: Koerperradius (der Hieb trifft die Flanke, nicht die Mitte)
DR_FLY_MSG = "Er fliegt - nur der Bogen trifft"
EM_SPEED = 2.0
EM_SIGHT, EM_LOSE, EM_REVIER, EM_STOP = 12.0, 22.0, 30.0, 3.0
EM_BURST_R, EM_WINDUP_S, EM_CD, EM_WET, EM_RAIN_S = 4.0, 1.2, 3.0, 0.6, 20.0
# T330: Krabbenpanzer (Ablauf der Nachtkreatur mit eigenen Zahlen, gleich data/creatures.gd / scripts/creatures.gd). Treffer aus dem vorderen Kegel
# (halber Winkel CRAB_ARMOR_DEG, Formel wie shield_blocks) machen nichts, von hinten (ebenso breit) das Doppelte. Sie dreht sich in jedem Zustand
# hoechstens CRAB_TURN; die Zange greift nur nach vorn (CRAB_GRIP_DEG).
C_HP = 12
C_WALK, C_SPEED = 0.6, 1.5
C_SIGHT, C_LOSE, C_REVIER = 10.0, 16.0, 12.0
C_ATTACK_R, C_ATTACK_CD = 1.5, 1.5
CRAB_TURN = math.radians(90.0)
CRAB_ARMOR_DEG = 45.0
CRAB_BACK_X = 2
CRAB_GRIP_DEG = 90.0
ARMOR_MSG = "Der Panzer haelt - von hinten treffen"
# T314: Koop-Skalierung. Beim Aggro zaehlt der Hub die Spieler im Umkreis COOP_R um die Kreatur (hoechstens COOP_MAX); Leben x (1 + COOP_STEP * (n - 1)).
# Kommt einer spaeter dazu, steigt das Leben anteilig (der Anteil bleibt); erst wenn die Begegnung endet (ruhig, daheim), faellt es anteilig zurueck.
# Gruppen-Obergrenze PACK_ACTIVE + 1 je weiterem Spieler (im selben Umkreis um den Spieler der Gruppe).
COOP_R, COOP_MAX, COOP_STEP = 40.0, 4, 0.5
CALM_STATES = ("rest", "patrol", "idle", "dormant", "hidden")
PACK_ANCHOR_RATE = math.radians(90.0)   # Grad/s, die der Platzanker dem Angreifer folgt
FLANK_X = 1.75                          # Flankierer laufen ihren Platz etwas schneller an als die Jagd


def arc_h01(i, n):
    """T311: deterministische Zahl 0..1 aus Index und Zaehler (gleiche Formel in creatures.gd)."""
    h = (i * 73856093) ^ (n * 19349663) ^ 0x5BD1E995
    h = (h * 2654435761) & 0xFFFFFFFF
    return ((h >> 8) & 0xFFFF) / 65535.0   # T224: Platzhalter-Ziel, wenn eine gereizte Kreatur keinen Spieler in der Naehe hat (nie in Reichweite)


def p_nonzero(c):
    """T306: der Riese weicht nie aus (ARROW_DODGE 0) - auch nicht im Moor."""
    return ARROW_DODGE[c.kind()] > 0.0


def coop_factor(n):
    """T314: Lebensfaktor fuer n Spieler (1 -> 1,0, 2 -> 1,5, 3 -> 2,0, ab 4 -> 2,5)."""
    return 1.0 + COOP_STEP * (max(1, min(n, COOP_MAX)) - 1)


def ang_diff(a, b):
    """T313: kleinster Winkelabstand (0..pi)."""
    d = (a - b) % math.tau
    return min(d, math.tau - d)


def _dist(ax, az, bx, bz):
    return math.hypot(ax - bx, az - bz)


class Creature:
    def __init__(self, i, d, seed, isle="heimat"):
        self.i = i
        self.isle = isle   # T306: Inseltyp des Segments (Praegung: Leben, Tempo, Spezialisierung)
        self.hx, self.hz = float(d["hx"]), float(d["hz"])
        self.x, self.z = float(d["x"]), float(d["z"])
        self.yaw = float(d.get("yaw", 0.0))
        grid = d.get("grid")
        self.runner = d.get("kind") == "runner"
        self.guard = d.get("kind") == "guard"
        self.frost = str(d.get("kind", "")) if d.get("kind") in FROST_KINDS else ""   # T331: "frostwolf" | "alpha"
        self.wolf = d.get("kind") == "wolf" or bool(self.frost)   # wolfsartig (Ablauf)
        pid = d.get("pid", -1)
        self.pid = pid if isinstance(pid, int) and not isinstance(pid, bool) else -1
        self.called, self.howled = False, False
        self.giant = d.get("kind") == "giant"
        self.crab = d.get("kind") == "crab"   # T330
        self.lizard = d.get("kind") == "lizard"   # T332
        sh = d.get("shore")
        self.shore_map = sh if self.lizard and isinstance(sh, str) and len(sh) == SHORE_N * SHORE_N and all("0" <= ch <= "l" for ch in sh) else None
        self.away = 0.0
        self.prey = None
        self.ember = d.get("kind") == "ember"   # T334
        if self.ember:
            self.isle = "heimat"
        self.rain_t = 0.0
        self.burns, self.slow = [], 0.0   # T325: Nachbrennen [[Restzeit, Spieler]], Verlangsamung
        self.dragon = d.get("kind") == "dragon"   # T335
        self.ph_t = 0.0   # T335: Zeit in der laufenden Phase (Boden/Flug)
        self.beam = (0.0, 0.0, 0.0, 0.0)
        if self.dragon:
            self.isle = "heimat"   # die Werte gelten so (ohne Inselfaktoren)
        self.eagle = d.get("kind") == "eagle"   # T333
        self.orb = (d.get("yaw", 0.0) - math.pi / 2.0)
        self.alt, self.dcd = EA_MID if self.eagle else 0.0, 0.0
        self.face = float(d.get("yaw", 0.0))   # T330: Blick vor dem Schritt
        self.gn = GRID_NG if (self.guard or self.wolf or self.giant) else GRID_N
        self.scent = -1.0
        v = d.get("var", 1)
        self.var = v if isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= 3 else 1
        self.grid = grid if isinstance(grid, str) and len(grid) == self.gn * self.gn and set(grid) <= {"0", "1", "2"} else None
        self.site = str(d.get("site", "")) if self.guard else ""
        self.nacht = bool(d.get("nacht"))   # T358: nur nachts da
        self.crowd, self.front = False, False   # T358: haelt Abstand / gehoert zu denen, die dran sind
        self.gx, self.gz = float(d.get("gx", self.hx)), float(d.get("gz", self.hz))
        self.flat_t = 0.0
        self.thx = self.thz = 0.0
        self.th_next = -1e9      # T161: fruehester naechster Wurf (Simulationsuhr)
        self.dbag = []           # T161: Beutel der Ausweich-Lose
        self.due = 0.0           # T151: vorgesehener Zeitpunkt des naechsten Schlags (Simulationsuhr)
        self.lx = self.lz = self.jx = self.jz = 0.0
        self.prov = None         # T224: (x, z) letzte bekannte Stelle des Schuetzen, solange gereizt
        self.prov_s = -1.0       # T224: Restzeit der Suche (< 0: unterwegs)
        self.prov_block = 0.0
        self.home_run = False    # T224: nach dem Aufgeben heim (auch ohne Spieler in der Naehe)
        self.arc_side, self.arc_n, self.arc_next = (1.0 if arc_h01(i, 0) < 0.5 else -1.0), 0, -1.0   # T311: Bogen-Seite, Zaehler, naechster Wechsel
        self.pause, self.n_atk, self.feint, self.feinted = 0.0, 0, 0.0, False   # T311: Pause nach dem Schlag, Angriffe, Antaeuschen
        self.last_seen = None    # T312: (x, z) wo sie den Spieler zuletzt gesehen hat (solange sie jagt)
        self.flee, self.fx, self.fz, self.regen, self.regen_t = 0.0, 0.0, 0.0, False, 0.0   # T312: Fluchtzeit, Bedrohung, Heilen
        self.role, self.slot, self.pack = "", 0.0, None
        self.coop_n = 1          # T314: Spieler beim Aggro (Lebensfaktor)
        self.hitters = set()     # T314: Spieler-ids mit mindestens einem gelandeten Treffer (Beute je Beteiligtem)   # T313: "" (allein) | atk | flank | wait; Platz (Winkel um den Spieler)
        self.leash_home = False  # T254: Waechter auf dem Heimweg von der Leine (Rueckzugstempo G_RETREAT_X), bis er wieder am Posten steht
        self.state = "rest"      # rest | patrol | chase | stun | dead
        self.atk = ""            # "" | windup | strike | recover
        self.t = 2.0
        self.cd = 0.0
        self.at = 0.0
        self.hp = self.max_hp()
        if self.guard:
            self.state = "idle" if d.get("awake") else "dormant"
        self.respawn = 0.0
        self.active = False
        self.walls = creature_walls.NONE   # T223: Module des Segments (setzt CreatureSim.tick)
        self.stuck = False       # T223: kein Weg zum Ziel - geradeaus an die naechste Stelle der Wand, dort stehen
        self.path, self.path_goal, self.plan_at, self.now = [], None, -1.0, 0.0   # T223: Weg um Module (Simulationsuhr now)
        self.rng = random.Random(seed * 1000003 + i)
        self.src = {k: v for k, v in d.items() if k not in SAVED_KEYS}   # T188a: Grunddaten (Heimat, Raster, Art) fuer den Hub-Stand
        if "hp" in d:   # T188a: gespeicherter Lebensstand (Hub-Neustart)
            hp = d.get("hp")
            if isinstance(hp, (int, float)) and not isinstance(hp, bool) and 0 <= hp <= self.max_hp():
                self.hp = round(float(hp), 2)
            if d.get("st") == "dead":
                rs = d.get("respawn", RESPAWN_S)
                self.state, self.hp = "dead", 0
                self.respawn = float(rs) if isinstance(rs, (int, float)) and not isinstance(rs, bool) and 0 <= rs <= RESPAWN_S else RESPAWN_S

    def saved(self):
        """T188a: Eintrag fuer den Hub-Stand: Grunddaten + Ort, Lebenspunkte, tot (mit Restzeit bis zur Wiederkehr), Waechter wach."""
        d = dict(self.src)
        d.update({"x": round(self.x, 2), "z": round(self.z, 2), "yaw": round(self.yaw, 3), "hp": round(float(self.hp), 2)})
        if self.state == "dead":
            d["st"], d["respawn"] = "dead", round(self.respawn, 1)
        if self.guard:
            d["awake"] = self.state != "dormant"
        return d

    def engaged(self):
        """T358: gleichzeitig aktiv = greift an oder jagt, ohne zu warten (wie T313: Wartende zaehlen nicht)."""
        if self.eagle or self.dragon or self.crowd or self.state in ("dead", "hidden", "dormant", "stun"):
            return False
        return self.atk != "" or (self.state == "chase" and getattr(self, "role", "") != "wait")

    def kind(self):
        return self.frost if self.frost else "runner" if self.runner else ("guard" if self.guard else ("wolf" if self.wolf else ("giant" if self.giant else ("crab" if self.crab else ("lizard" if self.lizard else ("eagle" if self.eagle else ("ember" if self.ember else ("dragon" if self.dragon else ""))))))))

    def sees(self, px, pz):
        """T161: sieht die Kreatur den Schuetzen an (px, pz)?"""
        if self.state in ("dead", "hidden", "dormant", "stun") or px is None:
            return False
        if self.runner and self.atk == "recover":
            return False
        return self.state == "chase" or _dist(px, pz, self.x, self.z) <= DODGE_SEE[self.kind()]

    def max_hp(self):
        if self.runner:
            base = R_HP
        elif self.guard:
            base = G_HP
        elif self.frost:
            base = A_HP if self.frost == "alpha" else F_HP
        elif self.wolf:
            base = W_HP
        elif self.giant:
            base = GI_HP
        elif self.crab:
            base = C_HP
        elif self.lizard:
            base = L_HP
        elif self.eagle:
            base = E_HP
        elif self.ember:
            base = EM_HP
        elif self.dragon:
            return round(DR_HP * coop_factor(self.coop_n), 1)   # T335: ohne Variante
        else:
            base = HP
        return round(base * ie.hp_factor(self.isle, VAR_HP[self.var]) * coop_factor(self.coop_n), 1)   # T154: Variante; T306: Insel (gedeckelt); T314: Koop

    def entry(self):
        e = [self.i, round(self.x, 2), round(self.z, 2), round(self.yaw, 3), self.state, self.atk, round(self.hp, 2)]
        if self.eagle:
            e += [round(self.alt, 2)]   # T333
        elif self.dragon:
            e += [round(self.alt, 2)] + [round(v, 2) for v in self.beam]   # T335: Hoehe, Feuerstrahl (ax, az, bx, bz)
        elif self.giant and self.atk == "throw":
            e += [round(self.thx, 2), round(self.thz, 2)]   # T161: Ziel des Felswurfs
        elif self.runner and self.atk in ("jump", "recover"):
            e += [round(self.lx, 2), round(self.lz, 2), round(self.jx, 2), round(self.jz, 2)]   # T150: Landepunkt und Startpunkt des Sprungs
        return e

    def cell(self, x, z):
        if self.grid is None:
            return "1"
        cx = int((x - self.hx) / GRID_CELL + self.gn / 2.0)
        cz = int((z - self.hz) / GRID_CELL + self.gn / 2.0)
        if not (0 <= cx < self.gn and 0 <= cz < self.gn):
            return "0"
        return self.grid[cz * self.gn + cx]

    def shore(self, x, z):
        """T332: Abstand (m) von (x, z) zum Wasser laut Uferkarte (bilinear); ohne Karte oder ausserhalb 99."""
        if self.shore_map is None:
            return 99.0
        fx, fz = x - self.hx + SHORE_N // 2, z - self.hz + SHORE_N // 2
        if not (0.0 <= fx <= SHORE_N - 1 and 0.0 <= fz <= SHORE_N - 1):
            return 99.0
        i, j = min(int(fx), SHORE_N - 2), min(int(fz), SHORE_N - 2)

        def v(a, b):
            return (ord(self.shore_map[b * SHORE_N + a]) - 48) * 0.5
        lo = v(i, j) + (v(i + 1, j) - v(i, j)) * (fx - i)
        hi = v(i, j + 1) + (v(i + 1, j + 1) - v(i, j + 1)) * (fx - i)
        return lo + (hi - lo) * (fz - j)

    def walkable(self, x, z):
        if self.lizard:
            return self.shore(x, z) <= LZ_CHASE_LAND
        if self.grid is None:
            return True
        cx = int((x - self.hx) / GRID_CELL + self.gn / 2.0)
        cz = int((z - self.hz) / GRID_CELL + self.gn / 2.0)
        if not (0 <= cx < self.gn and 0 <= cz < self.gn):
            return False
        return self.grid[cz * self.gn + cx] in ("1", "2")

    def body_r(self):
        return BODY_R * (G_SCALE if self.guard else (GI_SCALE if self.giant else (ALPHA_SCALE if self.frost == "alpha" else 1.0)))

    def sweep(self, x0, z0, x1, z1):
        """T223: von (x0, z0) nach (x1, z1) in Teilschritten, jeder aus den Modulen geschoben (gleitet an Waenden entlang)."""
        if not self.walls.boxes:
            return x1, z1
        n = max(1, math.ceil(math.hypot(x1 - x0, z1 - z0) / SWEEP_STEP))
        dx, dz = (x1 - x0) / n, (z1 - z0) / n
        x, z, r = x0, z0, self.body_r()
        for _ in range(n):
            x, z = self.walls.push(x + dx, z + dz, r)
        return x, z

    def steer(self, ang, gx, gz):
        """T223: wie Creatures._steer - Linie zum Ziel frei: unveraendert; sonst Weg um die Module (A*), zum weitesten Wegpunkt mit freier Linie;
        kein Weg (geschlossenes Haus): geradeaus, an der Wand entlang bis zur naechsten Stelle, dort stehen (stuck)."""
        self.stuck = False
        if not self.walls.boxes:
            return ang
        r = self.body_r()
        if not self.walls.line_blocked(self.x, self.z, gx, gz, r * 0.9):
            self.path = []
            return ang
        pg = self.path_goal
        if (not self.path or pg is None or math.hypot(pg[0] - gx, pg[1] - gz) > PLAN_MOVE) and self.now >= self.plan_at:
            self.path = self.walls.path(self.x, self.z, gx, gz, r)
            self.path_goal = (gx, gz)
            self.plan_at = self.now + (PLAN_S if self.path else PLAN_NONE_S)
        while len(self.path) > 1 and (math.hypot(self.path[0][0] - self.x, self.path[0][1] - self.z) < PATH_REACHED or
                                      (self.path[0][0] - self.x) * (self.path[1][0] - self.path[0][0]) + (self.path[0][1] - self.z) * (self.path[1][1] - self.path[0][1]) < 0.0):
            self.path.pop(0)   # erreicht oder schon vorbei
        if not self.path:
            self.stuck = True
            return ang
        tx, tz = self.path[0]
        rl = (r - creature_walls.PLAN_SLACK) * 0.9   # Wegpunkte liegen mit dem Planradius an der Wand
        for k in range(min(len(self.path), PATH_LOOK) - 1, 0, -1):
            if not self.walls.line_blocked(self.x, self.z, self.path[k][0], self.path[k][1], rl):
                tx, tz = self.path[k]
                break
        return math.atan2(tz - self.z, tx - self.x)

    def walled(self, px, pz):
        """T223: feste Wand zwischen der Kreatur und (px, pz)? Dann trifft kein Schlag (begehbare Module zaehlen nicht)."""
        return self.walls.line_blocked(self.x, self.z, px, pz, 0.0, solid_only=True)

    def revier_r(self):
        return R_REVIER if self.runner else (G_AGGRO_R if self.guard else ((F_REVIER if self.frost else W_REVIER) if self.wolf else (GI_REVIER if self.giant else (C_REVIER if self.crab else (LZ_REVIER if self.lizard else (EM_REVIER if self.ember else REVIER_R))))))

    def walk(self, ang, dist, lights, goal=None, extra=0.0):
        dist *= ie.speed_factor(self.isle)   # T306: Tempo des Inseltyps (alle Gangarten)
        if self.slow > 0.0:
            dist *= SLOW_X   # T325: Frostsehne
        if goal is not None:
            ang = self.steer(ang, goal[0], goal[1])
        tx, tz = self.x + math.cos(ang) * dist, self.z + math.sin(ang) * dist
        nx, nz = self.sweep(self.x, self.z, tx, tz)   # T223
        walled = math.hypot(nx - tx, nz - tz) > 1e-4   # an einem Modul geglitten
        offx, offz = nx - self.hx, nz - self.hz
        r = math.hypot(offx, offz)
        rr = self.revier_r() + extra   # T313: Flankierer duerfen um ihren Ring ueber den Rand (wie der Angreifer mit seiner Reichweite)
        if r > rr:   # am Rand des Reviers entlang gleiten
            nx, nz = self.hx + offx / r * rr, self.hz + offz / r * rr
        if not self.walkable(nx, nz):
            return False
        if not self.guard and not self.giant and not self.lizard and not self.ember and in_light(nx, nz, lights) and not in_light(self.x, self.z, lights):
            return False   # T151: Waechter meiden kein Licht
        if walled and dist > 1e-4 and math.hypot(nx - self.x, nz - self.z) < dist * MIN_PROGRESS and not (goal is not None and self.stuck):
            return False   # T223: an der Wand festgelaufen (ohne Weg zum Ziel bleibt sie an der naechsten Stelle stehen)
        self.x, self.z, self.yaw = nx, nz, ang
        return True


SHIELD_HALF_DEG = 15.0   # T149: Schild blockt nur den Kegel von vorn (halber Winkel)
SHIELD_LEVEL_DEG = (15.0, 20.0, 25.0)   # T239: Schild Stufe 0 / Eisen / Stahl (wie HandTool.UPGRADES)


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
    return cosang >= math.cos(math.radians(SHIELD_LEVEL_DEG[target.get("sl", 0)] + (PLATE_DEG if target.get("sp") else 0.0)))


def fire_blocks(target, cx, cz):
    """T325: Feuer haelt nur der Feuerschild (im selben Kegel)."""
    return bool(target.get("fs")) and shield_blocks(target, cx, cz)


def face_angle(c, x, z):
    """T330: Winkel (Grad) zwischen der Blickrichtung von c und der Richtung zum Punkt (x, z)."""
    if _dist(x, z, c.x, c.z) < 1e-3:
        return 0.0
    return math.degrees(abs((math.atan2(z - c.z, x - c.x) - c.yaw + math.pi) % math.tau - math.pi))


def cone(c, x, z, r, deg):
    """Steht (x, z) im Kegel vor c (Reichweite r, halber Winkel deg)?"""
    dx, dz = x - c.x, z - c.z
    d = math.hypot(dx, dz)
    if d > r:
        return False
    if d < 1e-6:
        return True
    return (dx * math.cos(c.yaw) + dz * math.sin(c.yaw)) / d >= math.cos(math.radians(deg))


def guard_cone(c, x, z):
    """T151: steht (x, z) im Schlagkegel des Waechters c (Reichweite G_HIT_R, halber Winkel G_CONE_DEG um seine Blickrichtung)?"""
    dx, dz = x - c.x, z - c.z
    d = math.hypot(dx, dz)
    if d > G_HIT_R:
        return False
    if d < 1e-6:
        return True
    return (dx * math.cos(c.yaw) + dz * math.sin(c.yaw)) / d >= math.cos(math.radians(G_CONE_DEG))


def in_light(x, z, lights):
    return any(_dist(x, z, lx, lz) < r for lx, lz, r in lights)


class CreatureSim:
    def __init__(self, entries, seed=0, isle="heimat"):
        self.isle = isle   # T306
        self.list = [Creature(i, d, seed, isle) for i, d in enumerate(entries[:MAX_CREATURES])]
        self.seq = 0
        self.clock = 0.0
        self.packs = {}      # T313: (Spieler-id, Art) -> {atk: Index, next: Uhr, n: Wechsel}
        self.role_log = []   # T313: (Uhr, Spieler-id, Art, Index des neuen Angreifers, Grund neu|zeit|treffer|weg) - Rollenwechsel
        self.announce = []   # T242: Indizes, deren Wechsel tot <-> lebendig ALLE Spieler des Segments erfahren muessen (nicht nur die in NEAR_R)
        self.groups = {}   # T151: site -> {awake, aggro, away, next_atk}
        for c in self.list:
            if c.guard:
                g = self.groups.setdefault(c.site, {"awake": False, "aggro": False, "away": 0.0, "next_atk": 0.0, "gx": c.gx, "gz": c.gz})
                g["awake"] = g["awake"] or c.state != "dormant"
        for c in self.list:   # eine Gruppe ist wach, wenn einer wach gemeldet wurde
            if c.guard and self.groups[c.site]["awake"] and c.state == "dormant":
                c.state = "idle"

    def wake(self, site):
        """T151: Fundstueck an dieser Ruine genommen: die Waechter erwachen (reglos, bis ein Spieler im Umkreis ist). True, wenn es die Gruppe gibt."""
        g = self.groups.get(str(site))
        if g is None:
            return False
        g["awake"] = True
        for c in self.list:
            if c.guard and c.site == str(site) and c.state == "dormant":
                c.state = "idle"
        return True

    def _groups_tick(self, dt, players):
        """T151: geteilter Aggro-Zustand je Ruine. Spieler im Umkreis -> Aggro; alle G_LEAVE_S draussen -> Aggro aus."""
        for g in self.groups.values():
            if not g["awake"]:
                continue
            inside = [p for p in players if _dist(p["x"], p["z"], g["gx"], g["gz"]) <= G_AGGRO_R]
            if inside:
                g["aggro"], g["away"] = True, 0.0
            elif g["aggro"]:
                g["away"] += dt
                if g["away"] >= G_LEAVE_S:
                    g["aggro"], g["away"] = False, 0.0

    ROSTER_R = 5.0   # T234: gleiche Art und Heimat innerhalb so vieler m = dasselbe Tier
    _carried = 0

    def roster(self):
        """T234: Identitaet je Index [Art, Heimat x, Heimat z] - der Client ordnet damit zu, nicht ueber den Index."""
        return [[c.kind(), round(c.hx, 2), round(c.hz, 2)] for c in self.list]

    @staticmethod
    def roster_diff(old, entries):
        """T234: None, wenn Laenge und Art je Index gleich (Heimat innerhalb ROSTER_R); sonst kurze Beschreibung der Abweichung."""
        new = entries[:MAX_CREATURES]
        if len(old) != len(new):
            return "Laenge %d gegen %d" % (len(old), len(new))
        for i, (c, d) in enumerate(zip(old, new)):
            if c.kind() != str(d.get("kind", "")):
                return "Index %d: Art %s gegen %s" % (i, c.kind() or "-", d.get("kind", "") or "-")
            if _dist(c.hx, c.hz, float(d["hx"]), float(d["hz"])) > CreatureSim.ROSTER_R:
                return "Index %d: Heimat weicht ab" % i
        return None

    @staticmethod
    def carry_over(old, entries):
        """T234: Liste des Clients, aber Lebensstand der Tiere des Hubs, die sich zuordnen lassen (gleiche Art, naechste Heimat innerhalb ROSTER_R,
        jedes alte Tier hoechstens einmal). Unzuordenbare Tiere beginnen frisch."""
        used, out, n = set(), [], 0
        for d in entries[:MAX_CREATURES]:
            k, best, bd = str(d.get("kind", "")), None, CreatureSim.ROSTER_R
            for j, c in enumerate(old):
                if j in used or c.kind() != k:
                    continue
                dd = _dist(c.hx, c.hz, float(d["hx"]), float(d["hz"]))
                if dd <= bd:
                    best, bd = j, dd
            e = dict(d)
            if best is not None:
                used.add(best)
                sv = old[best].saved()
                for key in ("hp", "st", "respawn", "awake"):
                    if key in sv:
                        e[key] = sv[key]
                n += 1
            out.append(e)
        CreatureSim._carried = n
        return out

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

    def to_saved(self):
        """T188a: ganzer Stand fuer save.json (CreatureSim(to_saved()) stellt ihn wieder her: Lebenspunkte, Tote, wache Waechter)."""
        return [c.saved() for c in self.list]

    _players = ()   # T224: Spieler des letzten Schritts (fuer das Aufgeben der Waechter)
    walls = creature_walls.NONE   # T223: Module des Segments (Seg setzt sie vor jedem Schritt, siehe hub.Seg.creature_walls)

    def tick(self, dt, players, night, lights, repel=()):
        """Einen Schritt. players: [{id, x, z}], night: bool, lights: [(x, z, r)]. Gibt (aktive Eintraege, Ereignisse [(art, i, spieler_id)])."""
        events = []
        self._players = players
        for c in self.list:
            c.walls, c.now = self.walls, self.clock
        out = []
        shown = []   # T358: Eintraege erst nach der Abstandsregel bilden
        sight = SIGHT_NIGHT if night else SIGHT_DAY
        self.clock += dt
        self._groups_tick(dt, players)
        self._dt = dt
        self._night = night   # T331: echte Nacht (nicht die "Nord ist wach"-Rechnung)
        self._packs_tick(players)   # T313
        crabs = [c for c in self.list if c.crab]
        for c in crabs:
            c.face = c.yaw   # T330: Blick vor diesem Schritt (die Drehrate wird am Ende begrenzt)
        for c in self.list:
            self._effects(c, dt, events)   # T325
            if c.dragon:   # T335: eigener Ablauf; tot bleibt tot
                if c.state != "dead":
                    self._coop_scale(c, players)
                    self._dragon(c, dt, players, events)
                    if any(_dist(p["x"], p["z"], c.hx, c.hz) <= ACTIVE_R for p in players):
                        shown.append(c)
                continue
            if c.state == "dead":
                c.respawn -= dt   # die Uhr laeuft auch ohne Spieler weiter
                if c.respawn <= 0.0:
                    self.announce.append(c.i)   # T242: auch wer fern ist, sieht die Wiederkehr (ein toter Eintrag erscheint sonst nie wieder lebendig)
                    c.x, c.z = c.hx + (0.0 if (c.runner or c.guard or c.wolf or c.giant) else 5.0), c.hz
                    c.hp, c.state, c.atk, c.t, c.cd = c.max_hp(), "rest", "", 2.0, 1.0
                    c.prov, c.home_run, c.leash_home = None, False, False
                    c.flee, c.regen, c.regen_t, c.last_seen = 0.0, False, 0.0, None   # T312
                    c.hitters = set()   # T314
                    if c.eagle:
                        c.alt, c.dcd = EA_MID, EA_CD
                    c.hp = c.max_hp() / coop_factor(c.coop_n)
                    c.coop_n = 1
                    if c.guard:
                        c.state = "idle" if self.groups[c.site]["awake"] else "dormant"
                    c.active = False
                continue
            if c.nacht:   # T358: nur nachts da (wie die Woelfe tags verborgen)
                if not night:
                    if c.state != "hidden":
                        c.state, c.atk, c.prov, c.crowd, c.x, c.z = "hidden", "", None, False, c.hx, c.hz
                        shown.append(c)
                    continue
                if c.state == "hidden":
                    c.state, c.t = "rest", 1.0
            self._coop_scale(c, players)   # T314
            self._regen(c, dt)   # T312: die Heilung laeuft auch ohne Spieler in der Naehe
            near = [p for p in players if _dist(p["x"], p["z"], c.hx, c.hz) <= ACTIVE_R]
            if c.called and not near:   # T331: gerufen - er kommt, auch wenn der Spieler fern von seiner Heimat steht
                near = [p for p in players if _dist(p["x"], p["z"], c.x, c.z) <= HOWL_LOSE]
                if not near:
                    c.called = False
            if c.home_run and c.state not in ("return", "flee"):
                c.home_run = False
            c.active = bool(near) or (c.guard and c.state in ("chase", "return", "retreat")) or c.prov is not None or c.home_run   # T151: ein Waechter kehrt auch heim, wenn keiner zusieht (T201: auch im Rueckzug); T224: gereizt oder auf dem Heimweg danach
            if not c.active:
                c.crowd = False
                continue
            if c.crowd and players and not (c.wolf and not c.frost and not night):
                self._hold_off(c, dt, players, lights)   # T358
                shown.append(c)
                continue
            if c.guard:
                self._guard(c, dt, players, events)
                shown.append(c)
                continue
            if c.giant:
                was = self._seen_before(c, near)   # T312
                self._giant(c, dt, near, events)
                self._seek_after(c, was, near)
                shown.append(c)
                continue
            if c.wolf and not c.frost and not night:   # T153: tags verborgen, am Platz (T331: Frostwoelfe nicht)
                if c.state != "hidden":
                    c.state, c.atk, c.scent, c.x, c.z, c.crowd = "hidden", "", -1.0, c.hx, c.hz, False
                    shown.append(c)
                continue
            if self._flee_step(c, dt, near, night, lights):   # T312
                shown.append(c)
                continue
            was = self._seen_before(c, near)   # T312
            # T166: Raeucherwerk wirkt wie Licht, aber nur auf Nachtkreaturen
            sp = ie.spec(c.isle)   # T306: Nord auch tagsueber wach (rechnet wie nachts); Mischwald lauert (Sicht tags 8 m)
            c_night = night or sp == "frost"
            c_sight = SIGHT_NIGHT if c_night else (ie.LAUERN_SIGHT_DAY if sp == "lauern" else SIGHT_DAY)
            if c.crab:
                c_sight = C_SIGHT
            self._step(c, dt, near, c_night, c_sight, lights + list(repel) if not (c.runner or c.wolf) else lights, events)
            self._seek_after(c, was, near)   # T312
            shown.append(c)
        self._crab_turn(dt, crabs, players)   # T330
        self._crowd_limit(players)   # T358
        out = [c.entry() for c in shown]
        return out, events

    @staticmethod
    def _crab_turn(dt, crabs, players):
        """T330: hoechstens CRAB_TURN je Sekunde - beim Jagen, Angreifen und benommen zum naechsten Spieler, sonst dahin, wohin der Schritt sie drehte."""
        for c in crabs:
            if c.state == "dead":
                continue
            want = c.yaw
            if players and (c.state in ("chase", "stun") or c.atk):
                p = min(players, key=lambda q: _dist(q["x"], q["z"], c.x, c.z))
                want = math.atan2(p["z"] - c.z, p["x"] - c.x)
            d = (want - c.face + math.pi) % math.tau - math.pi
            c.yaw = c.face + max(-CRAB_TURN * dt, min(CRAB_TURN * dt, d))

    def _hold_off(self, c, dt, players, lights):
        """T358: ueberzaehlig - kein Angriff, aus dem Umkreis zurueckweichen, Blick zum Spieler. Der Zustand bleibt (er wartet im Rudel mit)."""
        p = min(players, key=lambda q: _dist(q["x"], q["z"], c.x, c.z))
        c.atk = ""
        if _dist(p["x"], p["z"], c.x, c.z) < CROWD_R + 1.0:
            away = math.atan2(c.z - p["z"], c.x - p["x"])
            c.walk(away, CROWD_BACK * dt, lights)
            c.yaw = away + math.pi

    def _crowd_limit(self, players):
        """T358: im Umkreis CROWD_R JEDES Spielers hoechstens CROWD_MAX Angreifende (egal, wen sie jagen), mit Mitspielern in COOP_R hoechstens
        CROWD_COOP_MAX. Wer schon dran war (oder getroffen wurde), bleibt dran; freie Plaetze gehen an die naechsten Wartenden."""
        if not players:
            return
        caps = [min(CROWD_COOP_MAX, CROWD_MAX + sum(1 for q in players if q is not p and _dist(q["x"], q["z"], p["x"], p["z"]) <= COOP_R)) for p in players]
        used = [0] * len(players)
        def circles(c):
            return [k for k, p in enumerate(players) if _dist(p["x"], p["z"], c.x, c.z) <= CROWD_R]
        def closest(c):
            return min(_dist(p["x"], p["z"], c.x, c.z) for p in players)
        for c in sorted((c for c in self.list if c.engaged() and circles(c)), key=lambda c: (not c.front, closest(c), c.i)):
            inside = circles(c)
            if all(used[k] < caps[k] for k in inside):
                for k in inside:
                    used[k] += 1
                c.front = True
            else:
                c.crowd, c.front, c.atk = True, False, ""
        for c in sorted((c for c in self.list if c.crowd), key=lambda c: (closest(c), c.i)):
            inside = [k for k, p in enumerate(players) if _dist(p["x"], p["z"], c.x, c.z) <= CROWD_R + 2.0]   # wer am Rand wartet, zaehlt zum Kreis
            if c.state in ("dead", "hidden") or closest(c) > 2.0 * CROWD_R:
                c.crowd = False
            elif all(used[k] < caps[k] for k in inside):
                c.crowd = False
                for k in inside:
                    used[k] += 1

    def _packs_tick(self, players):
        """T313: Gruppen je (Spieler, Art) bilden und Rollen vergeben. Mitglieder: jagend, ohne Reiz/Flucht, naechster Spieler ist dieser, <= PACK_R."""
        for c in self.list:
            c.role = ""
        if not players:
            self.packs = {}
            return
        members = {}
        for c in self.list:
            if c.kind() not in PACK_KINDS or c.state != "chase" or c.prov is not None:
                continue
            p = min(players, key=lambda q: _dist(q["x"], q["z"], c.x, c.z))
            if _dist(p["x"], p["z"], c.x, c.z) <= PACK_R:
                members.setdefault((p.get("id"), "frostwolf" if c.frost else c.kind()), (p, []))[1].append(c)
        alive = {}
        for key, (p, cs_) in members.items():
            if len(cs_) < 2:
                continue
            cs_.sort(key=lambda c: (c.crowd, _dist(p["x"], p["z"], c.x, c.z), c.i))   # T358: Ueberzaehlige hinten
            free = sum(not c.crowd for c in cs_)
            if free == 0:
                for c in cs_:
                    c.role, c.slot, c.pack = "wait", math.atan2(c.z - p["z"], c.x - p["x"]), key
                continue
            g = self.packs.get(key) or {"atk": -1, "next": -1.0, "n": 0}
            idx = [c.i for c in cs_[:free]]
            cap = min(CROWD_COOP_MAX, PACK_ACTIVE + min(COOP_MAX, sum(1 for q in players if _dist(q["x"], q["z"], p["x"], p["z"]) <= COOP_R)) - 1)   # T314: +1 je weiterem Spieler; T358: nie mehr als 4
            cap = min(cap, free)
            why = "neu" if g["atk"] < 0 else ("weg" if g["atk"] not in idx[:cap] else ("treffer" if g.get("hit") else "zeit"))
            if why != "zeit" or self.clock >= g["next"] - EPS:
                new = idx[0] if why in ("neu", "weg") else next((i for i in idx if i != g["atk"]), idx[0])   # der Naechste (nach Zeit/Treffer: der Naechste der anderen)
                g["atk"], g["hit"] = new, False
                g["n"] += 1
                g["next"] = self.clock + PACK_SWITCH_MIN + (PACK_SWITCH_MAX - PACK_SWITCH_MIN) * arc_h01(new + 1000, g["n"])
                self.role_log.append((round(self.clock, 2), key[0], key[1], new, why))
                del self.role_log[:-200]
            alive[key] = g
            a = self.list[g["atk"]]
            a.role, a.pack = "atk", key
            th_now = math.atan2(a.z - p["z"], a.x - p["x"])
            if g.get("th") is None or g.get("th_atk") != a.i:   # neuer Angreifer: Anker auf ihn
                g["th"], g["th_atk"] = th_now, a.i
            else:   # Anker folgt dem Angreifer langsam (sein Bogen und sein Umkreisen sollen die Plaetze nicht hin und her werfen)
                dth = (th_now - g["th"] + math.pi) % math.tau - math.pi
                lim = PACK_ANCHOR_RATE * self._dt
                g["th"] += max(-lim, min(lim, dth))
            th_a = g["th"]
            act = [c for c in cs_[:cap] if c is not a]
            k = len(act)
            slots = [th_a + math.tau * (j + 1) / (k + 1) for j in range(k)]
            if k == 2:   # Zuordnung mit dem kuerzeren Weg (jeder bleibt auf seiner Seite, kein Tausch quer durch)
                cur = [math.atan2(c.z - p["z"], c.x - p["x"]) for c in act]
                if ang_diff(cur[0], slots[0]) + ang_diff(cur[1], slots[1]) > ang_diff(cur[0], slots[1]) + ang_diff(cur[1], slots[0]):
                    slots.reverse()
            if k > 2:   # T314: mehr Flankierer - Reihenfolge um den Spieler behalten
                act.sort(key=lambda c: (math.atan2(c.z - p["z"], c.x - p["x"]) - th_a) % math.tau)
            for c, sl in zip(act, slots):
                c.role, c.slot, c.pack = "flank", sl, key
            for c in cs_[cap:]:
                c.role, c.slot, c.pack = "wait", math.atan2(c.z - p["z"], c.x - p["x"]), key
        self.packs = alive

    def _flank(self, c, dt, target, spd, reach, lights):
        """T313: Flankierer/Wartende: zum Platz auf dem Ring um den Spieler, Blick zum Spieler, kein Angriff. True, wenn die Rolle das uebernimmt."""
        if c.role not in ("flank", "wait") or c.walled(target["x"], target["z"]):   # hinter einer Wand: erst herum wie ohne Gruppe (T223)
            return False
        ring = reach + (FLANK_RING if c.role == "flank" else WAIT_RING)
        px, pz = target["x"], target["z"]
        rr = c.revier_r() + ring
        br = c.body_r()

        def free(th):   # Platz innerhalb Revier + Ring und vom Spieler aus nicht hinter einer Wand (T223)
            gx_, gz_ = px + math.cos(th) * ring, pz + math.sin(th) * ring
            return _dist(gx_, gz_, c.hx, c.hz) <= rr and not (c.walls.boxes and c.walls.line_blocked(px, pz, gx_, gz_, br))

        slot = c.slot
        if not free(slot):   # naechster freie Platz auf dem Ring; keiner frei: wie ohne Gruppe
            slot = next((slot + math.radians(d) * sg for d in range(10, 181, 10) for sg in (1, -1) if free(slot + math.radians(d) * sg)), None)
            if slot is None:
                return False
        # auf dem Ring zum Platz (nicht quer durch den Spieler): Zielpunkt hoechstens einen Schritt weiter um den Kreis
        cur = math.atan2(c.z - pz, c.x - px)
        rc = max(_dist(c.x, c.z, px, pz), 0.1)
        dth = (slot - cur + math.pi) % math.tau - math.pi
        a = self.list[self.packs[c.pack]["atk"]] if c.pack in self.packs else None
        if a is not None and c.role == "flank":   # nicht am Angreifer vorbei: liegt er auf dem kurzen Weg, den langen nehmen
            da = (math.atan2(a.z - pz, a.x - px) - cur + math.pi) % math.tau - math.pi
            if da * dth > 0 and abs(da) < abs(dth):
                dth -= math.copysign(math.tau, dth)
        spd *= FLANK_X
        step = max(spd * dt * 1.5 / ring, min(abs(dth), 1.2) if rc > ring + 2.0 else 0.0)   # aus der Ferne schon zum Platz hin (bis 70 Grad vor), nah um den Kreis
        th = cur + max(-step, min(step, dth))
        gx, gz = px + math.cos(th) * ring, pz + math.sin(th) * ring
        d = _dist(gx, gz, c.x, c.z)
        if d > 0.05:
            ang = math.atan2(gz - c.z, gx - c.x)
            for off in (0.0, 0.7, -0.7, 1.4, -1.4):
                if c.walk(ang + off, min(spd * dt, d), lights, (gx, gz), ring):
                    break
        c.yaw = math.atan2(target["z"] - c.z, target["x"] - c.x)
        return True

    @staticmethod
    def _coop_scale(c, players):
        """T314: in der Begegnung (jagt, betaeubt, flieht, gereizt, Waechter-Rueckzug) Spieler im Umkreis COOP_R zaehlen; steigt n, steigt das Leben
        anteilig. Ruhig und ohne Reiz: zurueck auf 1 Spieler (anteilig), die Beteiligten vergessen."""
        engaged = c.state in ("chase", "fly", "stun", "flee", "retreat") or c.prov is not None
        if engaged:
            n = min(COOP_MAX, sum(1 for p in players if _dist(p["x"], p["z"], c.x, c.z) <= COOP_R))
            if n > c.coop_n:
                c.hp = round(c.hp * coop_factor(n) / coop_factor(c.coop_n), 2)
                c.coop_n = n
        elif c.state in CALM_STATES and c.coop_n > 1:
            c.hp = round(c.hp / coop_factor(c.coop_n), 2)
            c.coop_n = 1
            if not c.dragon:   # T335: wer den Drachen traf, bleibt beteiligt - der Kampf kann fortgesetzt werden
                c.hitters = set()

    def pack_hit(self, c):
        """T313: der Angreifer wurde getroffen - beim naechsten Takt rueckt der Naechste nach."""
        for g in self.packs.values():
            if g["atk"] == c.i:
                g["hit"] = True

    @staticmethod
    def _low(c):
        """T312: so wenig Leben, dass sie flieht (<= FLEE_FRAC, genau 25 % zaehlt)."""
        return c.kind() in FLEE_KINDS and 0 < c.hp <= FLEE_FRAC * c.max_hp() + EPS

    @staticmethod
    def _start_flee(c, px, pz):
        c.state, c.atk, c.flee, c.fx, c.fz = "flee", "", FLEE_S, float(px), float(pz)
        c.prov, c.path, c.regen, c.home_run, c.pause = None, [], True, True, 0.0

    @staticmethod
    def _regen(c, dt):
        """T312: nach einer Flucht 1 HP je 10 s bis voll, sobald sie nicht mehr flieht oder jagt."""
        if not c.regen or c.state in ("flee", "chase", "dead"):
            return
        c.regen_t += dt
        while c.regen_t >= REGEN_S - EPS:
            c.regen_t -= REGEN_S
            c.hp = round(min(c.hp + REGEN_HP, c.max_hp()), 2)
        if c.hp >= c.max_hp() - EPS:
            c.regen, c.regen_t = False, 0.0

    def _flee_speed(self, c, night):
        return W_SPEED if c.wolf else ((R_SPEED_NIGHT if night else R_SPEED_DAY) if c.runner else (SPEED_CHASE_NIGHT if night else SPEED_CHASE_DAY))

    def _flee_step(self, c, dt, near, night, lights):
        """T312: Flucht und Heimweg danach. Sieht sie mit wenig Leben einen Spieler (Sichtweite), flieht sie erneut statt anzugreifen. True = erledigt."""
        if c.kind() not in FLEE_KINDS or c.state in ("dead", "hidden", "stun"):
            return False
        if c.state != "flee" and self._low(c) and near:
            p = min(near, key=lambda q: _dist(q["x"], q["z"], c.x, c.z))
            sight = W_SIGHT if c.wolf else ((R_SIGHT_NIGHT if night else R_SIGHT_DAY) if c.runner else (SIGHT_NIGHT if night else SIGHT_DAY))
            if _dist(p["x"], p["z"], c.x, c.z) < sight:
                self._start_flee(c, p["x"], p["z"])
        if c.state == "flee":
            if near:   # vor dem naechsten Spieler weg (die Bedrohung wandert mit)
                p = min(near, key=lambda q: _dist(q["x"], q["z"], c.x, c.z))
                c.fx, c.fz = float(p["x"]), float(p["z"])
            ang = math.atan2(c.z - c.fz, c.x - c.fx)
            spd = self._flee_speed(c, night)
            for off in (0.0, 0.6, -0.6, 1.2, -1.2, 1.8, -1.8):
                if c.walk(ang + off, spd * dt, lights, None, HOWL_R if c.frost else 0.0):   # T331: die Flucht endet nicht am Revierrand
                    break
            c.flee -= dt
            if c.flee <= EPS:
                c.state, c.flee, c.home_run = "return", 0.0, True
            return True
        if c.state == "return" and c.regen and not c.runner and not c.wolf:   # Nachtkreatur kennt sonst kein "return": heim, dann ruhen
            d = _dist(c.x, c.z, c.hx, c.hz)
            if d < 2.0:
                c.state, c.t, c.home_run = "rest", 2.0, False
            else:
                c.walk(math.atan2(c.hz - c.z, c.hx - c.x), (SPEED_NIGHT if night else SPEED_DAY) * dt, lights, (c.hx, c.hz))
            return True
        return False

    @staticmethod
    def _seen_before(c, near):
        """T312: jagt sie vor dem Schritt (ohne Reiz)?"""
        return c.kind() in SEEK_KINDS and c.state == "chase" and c.prov is None

    def _seek_after(self, c, was, near):
        """T312: Jagt sie nach dem Schritt weiter, sah sie den Spieler: Stelle merken. Hat sie ihn in diesem Schritt verloren (Sicht; nicht Wolf im
        Wasser, nicht Steinlaeufer auf glattem Boden), geht sie zur letzten Sichtung (ins Revier geholt) und sucht dort - ueber den Weg des Reizes (T224)."""
        if c.kind() in SEEK_KINDS and c.state == "chase" and c.prov is None and near:
            p = min(near, key=lambda q: _dist(q["x"], q["z"], c.x, c.z))
            c.last_seen = (float(p["x"]), float(p["z"]))
            return
        if not was or c.state in ("chase", "dead", "flee", "stun") or c.last_seen is None:
            return
        if c.wolf and c.state == "return":
            return   # T153: Spur im Wasser verloren - bleibt wie er ist
        if c.runner and c.state == "return":
            return   # T150: auf glattem Boden verloren - gibt auf
        lx, lz = c.last_seen
        r = min(c.revier_r(), c.gn * GRID_CELL / 2.0) - SEEK_IN
        dx, dz = lx - c.hx, lz - c.hz
        d = math.hypot(dx, dz)
        if d > r:
            lx, lz = c.hx + dx / d * r, c.hz + dz / d * r
        c.prov, c.prov_s, c.prov_block, c.path, c.home_run = (lx, lz), -1.0, 0.0, [], False
        c.state, c.last_seen = "chase", None

    def _arc(self, c, dist):
        """T311: seitlicher Versatz (rad) beim Verfolgen; die Seite wechselt alle ARC_SWITCH_MIN..MAX s (Zeitpunkte aus arc_h01)."""
        if c.arc_next < 0.0:
            c.arc_next = self.clock + ARC_SWITCH_MIN + (ARC_SWITCH_MAX - ARC_SWITCH_MIN) * arc_h01(c.i, 1)
        while self.clock >= c.arc_next - EPS:
            c.arc_side, c.arc_n = -c.arc_side, c.arc_n + 1
            c.arc_next += ARC_SWITCH_MIN + (ARC_SWITCH_MAX - ARC_SWITCH_MIN) * arc_h01(c.i, c.arc_n + 1)
        k = min(max((dist - ARC_NEAR) / (ARC_FULL - ARC_NEAR), 0.0), 1.0)
        return c.arc_side * math.radians(ARC_DEG) * k

    @staticmethod
    def _end_attack(c, target=None):
        """T311: Schlag vorbei -> Pause PAUSE_MIN..MAX (aus arc_h01 je Angriff). Steht eine Wand zwischen ihr und dem Ziel, keine Pause: Umkreisen
        hinter einer Wand hilft nicht, sie bleibt an der Stelle (T223)."""
        c.n_atk += 1
        c.pause = PAUSE_MIN + (PAUSE_MAX - PAUSE_MIN) * arc_h01(c.i, 100 + c.n_atk)
        if target is None or target.get("id") is None or c.walled(target["x"], target["z"]):
            c.pause = 0.0

    def _circle(self, c, dt, target, spd, reach, lights):
        """T311: in der Pause den Spieler umkreisen (Radius reach + PAUSE_RING), Seite wie der Bogen; versperrt -> Seite wechseln. True, solange Pause."""
        if c.pause <= 0.0:
            return False
        c.pause = max(c.pause - dt, 0.0)
        ring = reach + PAUSE_RING
        th = math.atan2(c.z - target["z"], c.x - target["x"])
        th2 = th + (0.0 if c.role == "atk" else c.arc_side * spd * dt / max(ring, 0.5))   # T313: in der Gruppe umkreisen die Flankierer, der Angreifer tritt nur zurueck
        gx, gz = target["x"] + math.cos(th2) * ring, target["z"] + math.sin(th2) * ring
        d = _dist(gx, gz, c.x, c.z)
        if d > 1e-3:
            if not c.walk(math.atan2(gz - c.z, gx - c.x), min(spd * dt, d), lights, (gx, gz)):
                c.arc_side = -c.arc_side   # an Wand oder Revierrand: andersherum
        c.yaw = math.atan2(target["z"] - c.z, target["x"] - c.x)
        return True

    @staticmethod
    def _feint(c, dt, dist):
        """T311: Wolf/Steinlaeufer - einmal je Begegnung bei FEINT_R m FEINT_S s stehen. True, solange er steht."""
        if c.feint > 0.0:
            c.feint = max(c.feint - dt, 0.0)
            return True
        if not c.feinted and dist <= FEINT_R:
            c.feinted, c.feint = True, FEINT_S - dt
            return True
        return False

    def _step(self, c, dt, near, night, sight, lights, events):
        c.cd = max(c.cd - dt, 0.0)
        if c.ember and c.state != "stun":
            self._ember(c, dt, near, events)   # T334
            return
        if c.eagle:
            self._eagle(c, dt, near, events)   # T333
            return
        if c.lizard and c.state != "stun":
            self._lizard(c, dt, near, events)   # T332 (vor dem Licht-Ausweichen: sie scheut kein Feuer)
            return
        target = min(near, key=lambda p: _dist(p["x"], p["z"], c.x, c.z)) if near else FAR   # der naechste Spieler wird angegriffen (T224: gereizt ohne Spieler nahe)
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
                c.x, c.z = c.sweep(c.x, c.z, c.x + bx / n * 3.0 * dt, c.z + bz / n * 3.0 * dt)   # T223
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
        if c.wolf:
            self._wolf(c, dt, target, dist, lights, events)
            self._howl_check(c)   # T331
            return
        if c.atk:
            self._attack(c, dt, target, lights, events)
            return
        lose, reach, revier = (C_LOSE, C_ATTACK_R, C_REVIER) if c.crab else (LOSE, ATTACK_R, REVIER_R)   # T330
        chase_spd = C_SPEED if c.crab else (SPEED_CHASE_NIGHT if night else SPEED_CHASE_DAY)
        walk_spd = C_WALK if c.crab else (SPEED_NIGHT if night else SPEED_DAY)
        chasing = c.state == "chase"
        if dist < sight or (chasing and dist < lose):
            c.state = "chase"
            ang = math.atan2(target["z"] - c.z, target["x"] - c.x)
            c.yaw = ang
            spd = chase_spd
            if self._flank(c, dt, target, spd, reach, lights) or self._circle(c, dt, target, spd, reach, lights):   # T313 / T311
                pass
            elif dist > reach * 0.9:
                arc = self._arc(c, dist)   # T311
                for off in (0.0, 0.7, -0.7, 1.4, -1.4):
                    if c.walk(ang + arc + off, spd * dt, lights, (target["x"], target["z"])):
                        break
            elif c.cd <= 0.0 and not in_light(target["x"], target["z"], lights):
                c.atk, c.at = "windup", 0.0
            self._prov_seen(c, target)   # T224: sieht ihn - normale Verfolgung, merkt sich die Stelle
            return
        if self._prov(c, dt, chase_spd, lights):
            return
        chasing = c.state == "chase"
        if chasing:
            c.state, c.t = "rest", 1.5
            c.feinted, c.pause = False, 0.0   # T311: Begegnung vorbei
        c.t -= dt
        if c.t <= 0.0:
            if c.state == "patrol":
                c.state = "rest"
                c.t = (1.0 + c.rng.random() * 2.0) if night else (6.0 + c.rng.random() * 6.0)
            else:
                c.state = "patrol"
                c.t = 2.0 + c.rng.random() * 3.0
                offx, offz = c.x - c.hx, c.z - c.hz
                c.yaw = math.atan2(-offz, -offx) if math.hypot(offx, offz) > revier * 0.8 else c.rng.random() * math.tau
        if c.state == "patrol":
            if not c.walk(c.yaw, walk_spd * dt, lights):
                c.yaw += 1.9

    def _dragon(self, c, dt, players, events):
        """T335: Boden 30 s (laeuft heran, Feuerschlag 9 m) -> Flug 20 s (kreist, Feuerstrahl in Linie) -> Landung; unter 30 % 20 / 15 s.
        Wie Creatures._dragon_step. Das Schild hilft nicht; Module dazwischen decken."""
        near = [p for p in players if _dist(p["x"], p["z"], c.hx, c.hz) <= DR_LOSE]
        fighting = c.state in ("chase", "fly")
        if not fighting:
            if any(_dist(p["x"], p["z"], c.hx, c.hz) <= DR_SIGHT for p in near):
                c.state, c.atk, c.ph_t, c.cd = "chase", "", 0.0, 2.0
            else:
                c.alt = max(c.alt - DR_CLIMB * dt, 0.0)
                self._dragon_move(c, c.hx, c.hz, DR_SPEED * dt)
                return
        if not near:   # alle fort (z. B. mit dem Boot): zurueck in den Krater, das Leben bleibt
            c.state, c.atk, c.ph_t = "rest", "", 0.0
            return
        p = min(near, key=lambda q: _dist(q["x"], q["z"], c.x, c.z))
        dist = _dist(p["x"], p["z"], c.x, c.z)
        low = c.hp < DR_LOW * c.max_hp()
        flying = c.state == "fly"
        c.ph_t += dt
        c.cd = max(c.cd - dt, 0.0)
        dur = (DR_FLY_LOW_S if low else DR_FLY_S) if flying else (DR_GROUND_LOW_S if low else DR_GROUND_S)
        if c.ph_t >= dur - EPS:
            c.state, c.atk, c.ph_t, c.cd = ("chase" if flying else "fly"), "", 0.0, 2.0
            return
        if flying:
            c.alt = min(c.alt + DR_CLIMB * dt, DR_ALT)
            ang = math.atan2(c.z - c.hz, c.x - c.hx) + DR_FLY_SPEED * dt / DR_ORBIT_R
            self._dragon_move(c, c.hx + math.cos(ang) * DR_ORBIT_R, c.hz + math.sin(ang) * DR_ORBIT_R, DR_FLY_SPEED * dt)
        else:
            c.alt = max(c.alt - DR_CLIMB * dt, 0.0)
        if c.atk:
            c.at += dt
            if c.atk == "windup":
                if c.at >= (DR_BEAM_WINDUP_S if flying else DR_WINDUP_S) - EPS:
                    for q in players:
                        d = self._seg_dist(q["x"], q["z"], c.beam) - DR_BEAM_W / 2.0 if flying else _dist(q["x"], q["z"], c.x, c.z) - DR_FIRE_R
                        if d <= 0.0 and not c.walled(q["x"], q["z"]):
                            events.append(("cblock" if fire_blocks(q, c.x, c.z) else "cdamage", c.i, q["id"]))
                    c.atk, c.at, c.cd = "strike", 0.0, DR_BEAM_CD if flying else DR_CD
            elif c.atk == "strike":
                if c.at >= STRIKE_S:
                    c.atk, c.at = "recover", 0.0
            elif c.at >= RECOVER_S:
                c.atk, c.at = "", 0.0
            return
        c.yaw = math.atan2(p["z"] - c.z, p["x"] - c.x)
        if flying:
            if c.cd <= 0.0 and c.alt >= DR_ALT - EPS:
                ux, uz = math.cos(c.yaw), math.sin(c.yaw)
                h = DR_BEAM_LEN / 2.0
                c.beam = (p["x"] - ux * h, p["z"] - uz * h, p["x"] + ux * h, p["z"] + uz * h)
                c.atk, c.at = "windup", 0.0
        elif c.alt <= EPS:
            if dist > DR_FIRE_R - 2.0:
                self._dragon_move(c, p["x"], p["z"], min(DR_SPEED * dt, dist - (DR_FIRE_R - 2.0)))
            if dist <= DR_FIRE_R - 1.0 and c.cd <= 0.0:
                c.atk, c.at = "windup", 0.0

    @staticmethod
    def _dragon_move(c, tx, tz, step):
        """T335: hin zu (tx, tz), nie weiter als DR_REVIER vom Krater."""
        d = _dist(c.x, c.z, tx, tz)
        if d > 1e-6 and step > 0.0:
            k = min(step / d, 1.0)
            c.x, c.z = c.x + (tx - c.x) * k, c.z + (tz - c.z) * k
        r = _dist(c.x, c.z, c.hx, c.hz)
        if r > DR_REVIER:
            c.x, c.z = c.hx + (c.x - c.hx) / r * DR_REVIER, c.hz + (c.z - c.hz) / r * DR_REVIER

    @staticmethod
    def _seg_dist(x, z, beam):
        ax, az, bx, bz = beam
        vx, vz = bx - ax, bz - az
        n = vx * vx + vz * vz
        t = max(0.0, min(1.0, ((x - ax) * vx + (z - az) * vz) / n)) if n > 0 else 0.0
        return math.hypot(x - ax - vx * t, z - az - vz * t)

    def _ember(self, c, dt, near, events):
        """T334: Glutgeist; wie Creatures._ember_step. Der Feuerstoss trifft JEDEN im Umkreis (ausser im Wasser), das Schild hilft nicht."""
        c.rain_t = c.rain_t + dt if any(q.get("rain") for q in near) else 0.0
        if c.rain_t >= EM_RAIN_S - EPS:
            c.hp, c.state, c.atk, c.respawn, c.rain_t = 0, "dead", "", RESPAWN_S, 0.0
            events.append(("cdied", c.i, None))
            return
        p = min(near, key=lambda q: _dist(q["x"], q["z"], c.x, c.z)) if near else None
        dist = _dist(p["x"], p["z"], c.x, c.z) if p else 1e9
        if c.atk:
            c.at += dt
            if c.atk == "windup":
                if p:
                    c.yaw = math.atan2(p["z"] - c.z, p["x"] - c.x)
                if c.at >= EM_WINDUP_S - EPS:
                    for q in near:
                        if _dist(q["x"], q["z"], c.x, c.z) <= EM_BURST_R and q.get("wet", 0.0) < EM_WET and not c.walled(q["x"], q["z"]):
                            events.append(("cblock" if fire_blocks(q, c.x, c.z) else "cdamage", c.i, q["id"]))
                    c.atk, c.at, c.cd = "strike", 0.0, EM_CD
            elif c.atk == "strike":
                if c.at >= STRIKE_S:
                    c.atk, c.at = "recover", 0.0
            elif c.at >= RECOVER_S:
                c.atk, c.at = "", 0.0
            return
        c.prov = None
        home = _dist(c.x, c.z, c.hx, c.hz)
        if c.state not in ("chase", "return") and dist <= EM_SIGHT:
            c.state = "chase"
        if c.state == "chase":
            if not p or dist > EM_LOSE or home > EM_REVIER:
                c.state = "return"
                return
            ang = math.atan2(p["z"] - c.z, p["x"] - c.x)
            if dist > EM_STOP:
                step = min(EM_SPEED * dt, dist - EM_STOP + 0.2)
                for off in (0.0, 0.6, -0.6, 1.2, -1.2):
                    if c.walk(ang + off, step, []):
                        break
            elif c.cd <= 0.0:
                c.atk, c.at = "windup", 0.0
            c.yaw = ang
            return
        if c.state == "return":
            back = _dist(c.x, c.z, c.hx, c.hz)
            if back < 0.6:
                c.state = "rest"
            else:
                c.walk(math.atan2(c.hz - c.z, c.hx - c.x), min(EM_SPEED * dt, back), [])

    def _eagle(self, c, dt, near, events):
        """T333: Klippenadler; wie Creatures._eagle_step. Ziel ist der naechste Spieler; wer unter einem Dach ist, wird nicht angeflogen."""
        p = next((q for q in near if q["id"] == c.prey), None) if c.atk not in ("", "rise") else None
        if p is None and c.atk in ("", "rise"):
            free = [q for q in near if not q.get("roof")]
            p = min(free, key=lambda q: _dist(q["x"], q["z"], c.x, c.z)) if free else None
        dist = _dist(p["x"], p["z"], c.x, c.z) if p else 1e9
        c.dcd = max(c.dcd - dt, 0.0)
        if c.atk in ("", "rise"):
            c.orb += EA_SPEED / EA_ORBIT * dt
            gx, gz = c.hx + math.cos(c.orb) * EA_ORBIT, c.hz + math.sin(c.orb) * EA_ORBIT
            d = _dist(c.x, c.z, gx, gz)
            if d > 0.001:
                step = min(EA_SPEED * dt, d)
                c.yaw = math.atan2(gz - c.z, gx - c.x)
                c.x += (gx - c.x) / d * step
                c.z += (gz - c.z) / d * step
            want = EA_MID + EA_SWING * math.sin(c.orb * 0.37)
            c.alt += max(-EA_SPEED * dt, min(EA_SPEED * dt, want - c.alt))
            c.state = "patrol"
            if c.atk == "rise":
                if c.alt >= EA_LOW:
                    c.atk = ""
            elif p and c.dcd <= 0.0 and dist <= EA_SIGHT and c.alt >= EA_LOW - 1.0:
                c.atk, c.at, c.state, c.prey = "windup", 0.0, "chase", p["id"]
            return
        c.at += dt
        c.state = "chase"
        if c.atk != "ground" and (not p or dist > EA_ABORT or p.get("roof")):
            c.atk, c.dcd = "rise", EA_CD
            return
        if c.atk == "windup":
            c.yaw = math.atan2(p["z"] - c.z, p["x"] - c.x)
            if c.at >= EA_WARN_S - EPS:
                c.atk, c.at = "dive", 0.0
        elif c.atk == "dive":
            pa = max(float(p.get("alt", 0.0)), 0.0)
            tx, ty, tz = p["x"] - c.x, pa + 0.8 - c.alt, p["z"] - c.z
            d = math.sqrt(tx * tx + ty * ty + tz * tz)
            c.yaw = math.atan2(tz, tx)
            k = min(EA_DIVE * dt, d) / d if d > 1e-6 else 0.0
            c.x, c.alt, c.z = c.x + tx * k, c.alt + ty * k, c.z + tz * k
            if d - EA_DIVE * dt <= EA_HIT:
                events.append(("cblock" if shield_blocks(p, c.x, c.z) else "cdamage", c.i, p["id"]))
                c.dcd, c.at = EA_CD, 0.0
                if p.get("glide"):
                    c.atk = "rise"
                else:
                    bx, bz = c.x - p["x"], c.z - p["z"]
                    n = math.hypot(bx, bz)
                    bx, bz = (bx / n, bz / n) if n > 0.01 else (1.0, 0.0)
                    c.atk, c.x, c.z, c.alt = "ground", p["x"] + bx * 1.2, p["z"] + bz * 1.2, pa
                    c.yaw = math.atan2(-bz, -bx)
            elif c.at > 6.0:
                c.atk, c.dcd = "rise", EA_CD
        elif c.at >= EA_GROUND_S - EPS:
            c.atk = "rise"

    def _lizard(self, c, dt, near, events):
        """T332: Sumpfechse; wie Creatures._lizard_step."""
        prey = [q for q in near if not q.get("boat")]
        p = min(prey, key=lambda q: _dist(q["x"], q["z"], c.x, c.z)) if prey else None
        dist = _dist(p["x"], p["z"], c.x, c.z) if p else 1e9
        if c.atk:
            c.at += dt
            if c.atk == "windup":
                if p:
                    c.yaw = math.atan2(p["z"] - c.z, p["x"] - c.x)
                if c.at >= LZ_WINDUP_S - EPS:
                    if p and dist <= LZ_REACH * STRIKE_REACH and not c.walled(p["x"], p["z"]):
                        events.append(("cblock" if shield_blocks(p, c.x, c.z) else "cdamage", c.i, p["id"]))
                    c.atk, c.at, c.cd = "strike", 0.0, LZ_CD
            elif c.atk == "strike":
                if c.at >= STRIKE_S:
                    c.atk, c.at = "recover", 0.0
            elif c.at >= RECOVER_S:
                c.atk, c.at = "", 0.0
            return
        c.prov = None   # ein Pfeil reizt sie (Jagd), ohne fremden Weg
        if c.state != "chase":
            near_water = [q for q in prey if c.shore(q["x"], q["z"]) <= LZ_SHORE_ATTACK and _dist(q["x"], q["z"], c.x, c.z) <= LZ_SIGHT]
            if near_water:
                c.state, c.away = "chase", 0.0
        spd = (LZ_WATER_SPEED if c.shore(c.x, c.z) <= 0.25 else LZ_SPEED)
        if c.state == "chase":
            c.away = 0.0 if p and c.shore(p["x"], p["z"]) <= LZ_CHASE_LAND + LZ_REACH else c.away + dt
            if not p or dist > LZ_LOSE or c.away >= LZ_GIVEUP_S:
                c.state = "return"
                return
            ang = math.atan2(p["z"] - c.z, p["x"] - c.x)
            if dist > LZ_REACH * 0.9:
                step = min(spd * dt, (dist - LZ_REACH * 0.8) / ie.speed_factor(c.isle))
                for off in (0.0, 0.6, -0.6, 1.2, -1.2):
                    if c.walk(ang + off, step, []):
                        break
            elif c.cd <= 0.0:
                c.atk, c.at = "windup", 0.0
            c.yaw = ang
            return
        if c.state == "return":
            back = _dist(c.x, c.z, c.hx, c.hz)
            if back < 0.5:
                c.state = "rest"
            else:
                c.walk(math.atan2(c.hz - c.z, c.hx - c.x), min(spd * dt, back), [])

    def _runner(self, c, dt, target, dist, night, lights, events):
        """T150: Steinlaeufer. Verfolgen -> Ducken -> Sprung (feste Strecke) -> Erholung. Auf ebenem Grund (Zelle "1") verliert er den Spieler nach R_LOSE_S."""
        if c.atk == "windup":
            c.at += dt
            c.yaw = math.atan2(target["z"] - c.z, target["x"] - c.x)
            if c.at >= R_WINDUP_S:
                reach = min(dist, R_JUMP_DIST)
                c.jx, c.jz = c.x, c.z
                c.lx, c.lz = c.sweep(c.x, c.z, c.x + math.cos(c.yaw) * reach, c.z + math.sin(c.yaw) * reach)   # T223: nicht durch die Wand
                c.atk, c.at = "jump", 0.0
            return
        if c.atk == "jump":
            c.at += dt
            t = min(c.at / R_JUMP_S, 1.0)
            c.x, c.z = c.jx + (c.lx - c.jx) * t, c.jz + (c.lz - c.jz) * t
            if c.at >= R_JUMP_S:
                if _dist(target["x"], target["z"], c.lx, c.lz) <= R_HIT_R and not in_light(target["x"], target["z"], lights) and not c.walled(target["x"], target["z"]):   # T223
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
                self._end_attack(c, target)   # T311
            return
        if c.state == "return":
            dh = _dist(c.hx, c.hz, c.x, c.z)
            if dh < 3.0:
                c.state, c.t, c.flat_t = "rest", 2.0, 0.0
            else:
                c.walk(math.atan2(c.hz - c.z, c.hx - c.x), (R_SPEED_NIGHT if night else R_SPEED_DAY) * dt, lights, (c.hx, c.hz))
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
                    c.state, c.flat_t, c.prov = "return", 0.0, None
                    return
            else:
                c.flat_t = 0.0
            self._prov_seen(c, target)   # T224
            spd = R_SPEED_NIGHT if night else R_SPEED_DAY
            if self._flank(c, dt, target, spd, R_JUMP_FROM, lights) or self._circle(c, dt, target, spd, R_JUMP_FROM, lights) or self._feint(c, dt, dist):   # T313 / T311
                return
            if dist <= R_JUMP_FROM:
                if c.cd <= 0.0 and not in_light(target["x"], target["z"], lights):
                    c.atk, c.at = "windup", 0.0
                return
            arc = self._arc(c, dist)   # T311
            for off in (0.0, 0.7, -0.7, 1.4, -1.4):
                if c.walk(ang + arc + off, spd * dt, lights, (target["x"], target["z"])):
                    break
            return
        if self._prov(c, dt, R_SPEED_NIGHT if night else R_SPEED_DAY, lights):
            return
        chasing = c.state == "chase"
        if chasing:
            c.state, c.t = "rest", 1.5
            c.feinted, c.pause = False, 0.0   # T311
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

    def _guard(self, c, dt, players, events):
        """T151: Ruinenwaechter. dormant (vor dem Nehmen: nichts, auch nicht beim Vorbeilaufen) | idle (wach, reglos am Posten) | chase | return.
        Ausholen G_WINDUP_S, dann Schlag im Kegel (G_HIT_R, G_CONE_DEG) mit G_DAMAGE; je Waechter alle G_PERIOD, die Gruppe hoechstens alle G_GAP."""
        g = self.groups[c.site]
        if c.state == "dormant":
            return
        if c.state == "stun":
            c.t -= dt
            if c.t <= 0.0:
                c.state = "chase" if g["aggro"] else "return"
            return
        if c.state == "retreat":   # T201: 2 s mit 1,5-fachem Tempo zum Posten, dann wieder normal
            d = _dist(c.x, c.z, c.hx, c.hz)
            if d > 0.05:
                c.walk(math.atan2(c.hz - c.z, c.hx - c.x), min(G_SPEED * G_RETREAT_X * dt, d), [], (c.hx, c.hz))
            c.t -= dt
            if c.t <= 1e-6:
                c.state = "chase" if g["aggro"] else "return"
            return
        inside = [p for p in players if _dist(p["x"], p["z"], g["gx"], g["gz"]) <= G_AGGRO_R]
        target = min(inside, key=lambda p: _dist(p["x"], p["z"], c.x, c.z)) if inside else None
        if c.atk:
            c.at += dt
            if c.atk == "windup":
                if target is not None:
                    c.yaw = math.atan2(target["z"] - c.z, target["x"] - c.x)
                if c.at >= G_WINDUP_S - EPS:
                    for p in players:   # der Schlag trifft, wer im Kegel steht (in der Regel das Ziel)
                        if guard_cone(c, p["x"], p["z"]) and not c.walled(p["x"], p["z"]):   # T223
                            events.append(("cblock" if shield_blocks(p, c.x, c.z) else "cdamage", c.i, p["id"]))
                    c.atk, c.at = "strike", 0.0
            elif c.atk == "strike":
                if c.at >= STRIKE_S:
                    c.atk, c.at = "recover", 0.0
            elif c.at >= RECOVER_S:
                c.atk, c.at = "", 0.0
                self._end_attack(c, target)   # T311
                c.pause = min(c.pause, max(c.due - self.clock - dt, 0.0))   # T311: der Takt G_PERIOD (T151) bleibt, die Pause fuellt nur die Luecke
            return
        if c.prov is not None and target is None:   # T224: gereizt, Schuetze ausserhalb des Reviers
            self._prov(c, dt, G_SPEED, [])
            return
        c.prov = None
        if not g["aggro"] or (target is None and c.state == "return"):   # T224: nach dem Aufgeben heim, auch wenn ein anderer noch sucht
            if _dist(c.x, c.z, c.hx, c.hz) > 0.5:
                c.state = "return"
                spd = G_SPEED * (G_RETREAT_X if c.leash_home else 1.0)   # T254: Heimweg von der Leine mit Rueckzugstempo
                c.walk(math.atan2(c.hz - c.z, c.hx - c.x), min(spd * dt, _dist(c.x, c.z, c.hx, c.hz)), [], (c.hx, c.hz))
            else:
                c.state, c.leash_home = "idle", False
            return
        c.state = "chase"
        if target is None:
            c.leash_home = True   # T254: kein Spieler im Revier -> heim, nicht stehen bleiben (G_LEAVE_S laeuft in der Gruppe weiter)
            if _dist(c.x, c.z, g["gx"], g["gz"]) >= G_AGGRO_R - G_EDGE:   # T201: an der Grenze sofort umdrehen (2 s, Treffer prallen ab)
                c.state, c.t = "retreat", G_RETREAT_S
            else:
                c.state = "return"
            self._guard(c, dt, players, events)
            return
        c.leash_home = False
        dist = _dist(target["x"], target["z"], c.x, c.z)
        ang = math.atan2(target["z"] - c.z, target["x"] - c.x)
        c.yaw = ang
        if self._circle(c, dt, target, G_SPEED, G_HIT_R * 0.8 - PAUSE_RING - 0.2, []):   # T311: im Schlagkreis bleiben (Takt G_PERIOD)
            pass
        elif dist > G_HIT_R * 0.8:
            arc = self._arc(c, dist)   # T311
            for off in (0.0, 0.7, -0.7, 1.4, -1.4):
                if c.walk(ang + arc + off, G_SPEED * dt, [], (target["x"], target["z"])):
                    break
        elif self.clock >= c.due - EPS and self.clock >= g["next_atk"] - EPS:
            # Plan nach vorgesehenen Zeitpunkten: das 10-Hz-Raster verschiebt einen Schlag hoechstens um einen Takt, ohne sich aufzusummieren
            planned = max(c.due, g["next_atk"])
            if planned < self.clock - dt - EPS:
                planned = self.clock   # lange nicht in Reichweite: ab jetzt
            c.atk, c.at = "windup", 0.0
            c.due = planned + G_PERIOD
            g["next_atk"] = planned + G_GAP

    def _howl_check(self, c):
        """T331: Entdeckt der Leitwolf den Spieler (er jagt), heult er einmal und ruft sein Rudel im Umkreis HOWL_R."""
        if c.frost != "alpha":
            return
        if c.state != "chase":
            if c.state in ("rest", "patrol", "return"):
                c.howled = False
            return
        if c.howled:
            return
        c.howled = True
        for o in self.list:
            if o is not c and o.frost and o.pid == c.pid and o.state in ("rest", "patrol", "return", "chase") and _dist(o.x, o.z, c.x, c.z) <= HOWL_R:
                o.called, o.state = True, "chase"

    def _wolf(self, c, dt, target, dist, lights, events):
        """T153: Schattenwolf (nachts). Biss im Kegel nach W_WINDUP_S; Ziel im tiefen Wasser (pos.dw) -> nach W_SCENT_S Spur weg, heim."""
        if c.state == "hidden":
            c.state, c.t = "rest", 1.0
        if c.state == "chase":   # die Wasser-Frist laeuft in jedem Zustand der Verfolgung, auch waehrend eines Bisses
            if c.scent >= 0.0:
                c.scent += dt
                if c.scent >= W_SCENT_S - EPS:
                    c.state, c.scent, c.atk, c.prov = "return", -1.0, "", None
                    return
            elif target.get("dw"):
                c.scent = 0.0
        if c.atk:
            c.at += dt
            if c.atk == "windup":
                c.yaw = math.atan2(target["z"] - c.z, target["x"] - c.x)
                if c.at >= W_WINDUP_S - EPS:
                    if cone(c, target["x"], target["z"], W_BITE_R, W_BITE_DEG) and not in_light(target["x"], target["z"], lights) and not c.walled(target["x"], target["z"]):   # T223
                        events.append(("cblock" if shield_blocks(target, c.x, c.z) else "cdamage", c.i, target["id"]))
                    c.atk, c.at = "strike", 0.0
            elif c.atk == "strike":
                if c.at >= STRIKE_S:
                    c.atk, c.at = "recover", 0.0
            elif c.at >= RECOVER_S:
                c.atk, c.at = "", 0.0
                self._end_attack(c, target)   # T311
            return
        if c.state == "return":
            dh = _dist(c.hx, c.hz, c.x, c.z)
            if dh < 2.0:
                c.state, c.t = "rest", 2.0
            else:
                c.walk(math.atan2(c.hz - c.z, c.hx - c.x), W_WALK * 2.0 * dt, lights, (c.hx, c.hz))
            return
        chasing = c.state == "chase"
        sight, lose = W_SIGHT, W_LOSE
        if c.frost:   # T331
            sight = F_SIGHT_NIGHT if self._night else F_SIGHT_DAY
            if c.called:
                sight = lose = HOWL_LOSE
        if dist < sight or (chasing and dist < lose):
            c.state = "chase"
            ang = math.atan2(target["z"] - c.z, target["x"] - c.x)
            c.yaw = ang
            if self._flank(c, dt, target, W_SPEED, W_BITE_R, lights) or self._circle(c, dt, target, W_SPEED, W_BITE_R, lights) or self._feint(c, dt, dist):   # T313 / T311
                pass
            elif dist > W_BITE_R * 0.85:
                arc = self._arc(c, dist)   # T311
                for off in (0.0, 0.6, -0.6, 1.2, -1.2):
                    if c.walk(ang + arc + off, W_SPEED * dt, lights, (target["x"], target["z"])):
                        break
            elif c.cd <= 0.0 and not in_light(target["x"], target["z"], lights):
                c.atk, c.at, c.cd = "windup", 0.0, W_CD
            self._prov_seen(c, target)   # T224
            return
        if self._prov(c, dt, W_SPEED, lights):
            return
        chasing = c.state == "chase"
        if chasing:
            c.state, c.t, c.scent = "rest", 1.5, -1.0
            c.feinted, c.pause = False, 0.0   # T311
            c.called = False   # T331
        c.t -= dt
        if c.t <= 0.0:
            if c.state == "patrol":
                c.state, c.t = "rest", 1.0 + c.rng.random() * 3.0
            else:
                c.state, c.t = "patrol", 2.0 + c.rng.random() * 3.0
                offx, offz = c.x - c.hx, c.z - c.hz
                c.yaw = math.atan2(-offz, -offx) if math.hypot(offx, offz) > W_REVIER * 0.5 else c.rng.random() * math.tau
        if c.state == "patrol":
            if not c.walk(c.yaw, W_WALK * dt, lights):
                c.yaw += 1.9

    def _giant(self, c, dt, near, events):
        """T153: Bergriese. Wittert den naechsten Spieler auf GI_SCENT, Vorwarnung GI_WARN_S, dann Flaechenschlag auf ALLE Spieler in GI_SLAM_R
        (kein Schild-Block). Geht durch Wasser (Raster vom Client), meidet kein Licht."""
        c.cd = max(c.cd - dt, 0.0)
        if c.state == "stun":
            c.t -= dt
            if c.t <= 0.0:
                c.state = "chase"
            return
        if c.atk:
            c.at += dt
            if c.atk == "throw":   # T161: Einschlag am Ziel am Ende der Vorwarnung, auf alle naeher als TH_R
                c.yaw = math.atan2(c.thz - c.z, c.thx - c.x)
                if c.at >= TH_WARN_S - EPS:
                    for p in near:
                        if _dist(p["x"], p["z"], c.thx, c.thz) < TH_R:
                            events.append(("crock", c.i, p["id"]))
                    c.atk, c.at = "recover", 0.0
            elif c.atk == "windup":
                if c.at >= GI_WARN_S - EPS:
                    for p in near:
                        if _dist(p["x"], p["z"], c.x, c.z) <= GI_SLAM_R and not c.walled(p["x"], p["z"]):   # T223
                            events.append(("cdamage", c.i, p["id"]))
                    c.atk, c.at, c.cd = "strike", 0.0, GI_CD
            elif c.atk == "strike":
                if c.at >= STRIKE_S:
                    c.atk, c.at = "recover", 0.0
            elif c.at >= GI_RECOVER_S:
                c.atk, c.at = "", 0.0
            return
        target = min(near, key=lambda p: _dist(p["x"], p["z"], c.x, c.z)) if near else None
        dist = _dist(target["x"], target["z"], c.x, c.z) if target else 1e9
        chasing = c.state == "chase"
        if dist < GI_SCENT or (chasing and dist < GI_LOSE):
            c.state = "chase"
            ang = math.atan2(target["z"] - c.z, target["x"] - c.x)
            c.yaw = ang
            if dist > GI_TRIGGER:
                arc = self._arc(c, dist)   # T311: Bogen ja, Pause nein (langsam genug)
                for off in (0.0, 0.6, -0.6, 1.2, -1.2):
                    if c.walk(ang + arc + off, GI_SPEED * dt, [], (target["x"], target["z"])):
                        break
            elif c.cd <= 0.0:
                c.atk, c.at = "windup", 0.0
            self._prov_seen(c, target)   # T224
            return
        if self._prov(c, dt, GI_SPEED, []):
            return
        if _dist(c.x, c.z, c.hx, c.hz) > 1.0:
            c.state = "return"
            c.walk(math.atan2(c.hz - c.z, c.hx - c.x), GI_SPEED * dt, [], (c.hx, c.hz))
        else:
            c.state = "rest"

    def _attack(self, c, dt, target, lights, events):
        c.at += dt
        if c.atk == "windup":
            c.yaw = math.atan2(target["z"] - c.z, target["x"] - c.x)
            if c.at >= WINDUP_S:
                reach = C_ATTACK_R if c.crab else ATTACK_R
                # T330: die Zange greift nicht nach hinten. c.yaw ist hier schon zum Spieler gedreht; massgeblich ist der Blick vor dem Schritt (c.face)
                grip = not c.crab or abs((math.atan2(target["z"] - c.z, target["x"] - c.x) - c.face + math.pi) % math.tau - math.pi) <= math.radians(CRAB_GRIP_DEG)
                if grip and _dist(target["x"], target["z"], c.x, c.z) <= reach * STRIKE_REACH and not in_light(target["x"], target["z"], lights) and not c.walled(target["x"], target["z"]):   # T223
                    if shield_blocks(target, c.x, c.z):
                        events.append(("cblock", c.i, target["id"]))   # T149: geblockt, kein Schaden
                    else:
                        events.append(("cdamage", c.i, target["id"]))   # der getroffene Client zieht das Herz ab (Licht und Lebenspunkte kennt nur er)
                c.atk, c.at, c.cd = "strike", 0.0, C_ATTACK_CD if c.crab else ATTACK_CD
        elif c.atk == "strike":
            if c.at >= STRIKE_S:
                c.atk, c.at = "recover", 0.0
        elif c.atk == "recover":
            if c.at >= RECOVER_S:
                c.atk, c.at = "", 0.0
                self._end_attack(c, target)   # T311

    def arrow_hit(self, i, dmg, px, pz, pid=None):
        """T152: Pfeiltreffer des Schuetzen (px, pz = seine zuletzt gemeldete Position). Gleiche Antwort wie hit()."""
        if isinstance(dmg, bool) or not isinstance(dmg, (int, float)) or dmg != dmg:
            return {"ok": False, "reason": "Schaden ungueltig"}
        dmg = float(dmg)
        if not 0.5 <= dmg <= ARROW_MAX_DMG or abs(dmg * 2 - round(dmg * 2)) > 1e-6:
            return {"ok": False, "reason": "Pfeilschaden muss 0,5..%.0f in halben Punkten sein" % ARROW_MAX_DMG}
        if not isinstance(i, int) or isinstance(i, bool) or not 0 <= i < len(self.list):
            return {"ok": False, "reason": "Kreatur gibt es nicht"}
        c = self.list[i]
        if px is None or _dist(px, pz, c.x, c.z) > ARROW_MAX_R:
            return {"ok": False, "reason": "Pfeil: zu weit weg (%.0f m, hoechstens %.0f)" % (_dist(px, pz, c.x, c.z) if px is not None else -1, ARROW_MAX_R)}
        if ie.spec(c.isle) == "stein":
            dmg *= ie.STONE_ARROW   # T306: Steinhaut - Pfeile halber Schaden (die Axt voll)
        return self._apply_hit(c, dmg, px, pz, knock=False, arrow=True, pid=pid)

    def blast_hit(self, i, x, z, pid=None):
        """T241: Explosivpfeil: EXPL_DMG an Kreatur i, wenn sie nah genug am Einschlag (x, z) steht. Sie sucht danach an der Einschlagstelle."""
        if type(i) is not int or not 0 <= i < len(self.list):
            return {"ok": False, "reason": "unbekannte Kreatur"}
        c = self.list[i]
        if _dist(x, z, c.x, c.z) > EXPL_R + EXPL_SLACK:
            return {"ok": False, "reason": "ausserhalb der Explosion"}
        return self._apply_hit(c, EXPL_DMG, x, z, knock=False, arrow=True, pid=pid, blast=True)

    def hit(self, i, dmg, px, pz, pid=None):
        """Treffer eines Spielers (px, pz = seine zuletzt gemeldete Position). {ok, reason, hp, killed, x, z}."""
        if not isinstance(i, int) or isinstance(i, bool) or not 0 <= i < len(self.list):
            return {"ok": False, "reason": "Kreatur gibt es nicht"}
        if isinstance(dmg, bool) or not isinstance(dmg, int) or not 1 <= dmg <= MAX_DMG:
            return {"ok": False, "reason": "Schaden muss 1..%d sein" % MAX_DMG}
        c = self.list[i]
        if c.state == "dead":
            return {"ok": False, "reason": "bereits tot", "dead": True}
        if px is None or _dist(px, pz, c.x, c.z) > REACH_HIT + (DR_BODY if c.dragon else 0.0):
            return {"ok": False, "reason": "zu weit weg (%.1f m, hoechstens %.1f)" % (_dist(px, pz, c.x, c.z) if px is not None else -1, REACH_HIT)}
        if c.eagle and c.atk != "ground" and c.alt > EA_AXE_ALT:
            return {"ok": False, "reason": AIR_MSG}   # T333: in der Luft zaehlt kein Hieb
        return self._apply_hit(c, dmg, px, pz, knock=True, pid=pid)

    @staticmethod
    def _dodge_roll(c):
        """T161: Ausweichen aus einem gemischten Beutel von 100 Losen je Kreatur (Anteil = Tabelle): je 100 Pfeile genau die Quote. Mit PW_DODGE != 1
        (Pruefstaende) ein einfacher Wurf mit der skalierten Chance."""
        p = ARROW_DODGE[c.kind()] + (ie.MIST_DODGE if ie.spec(c.isle) == "nebel" and p_nonzero(c) else 0.0)   # T306: Moor weicht oefter aus
        if DODGE_SCALE != 1.0:
            return c.rng.random() < p * DODGE_SCALE
        if not c.dbag:
            n = round(p * 100)
            c.dbag = [k < n for k in range(100)]
            c.rng.shuffle(c.dbag)
        return c.dbag.pop()

    def _dodge_step(self, c, px, pz):
        """T161: Seitschritt quer zur Schussrichtung (Seite zufaellig, sonst die andere); False, wenn beide versperrt sind."""
        tx, tz = c.x - px, c.z - pz
        n = math.hypot(tx, tz)
        sx, sz = (-tz / n, tx / n) if n > 0.01 else (1.0, 0.0)
        s = 1.0 if c.rng.random() < 0.5 else -1.0
        here_ok = c.walkable(c.x, c.z)
        for k in (s, -s):
            ang = math.atan2(sz * k, sx * k)
            nx, nz = c.sweep(c.x, c.z, c.x + math.cos(ang) * DODGE_STEP, c.z + math.sin(ang) * DODGE_STEP)   # T223
            if math.hypot(nx - c.x, nz - c.z) < DODGE_STEP * 0.5:
                continue   # Wand im Weg
            # das 2-m-Raster ist an Ruinen groeber als der Schritt: wer schon in einer gesperrten Zelle steht, darf seitwaerts (sonst saesse er fest)
            if c.walkable(nx, nz) or (not here_ok and c.cell(nx, nz) == "0" and _dist(nx, nz, c.hx, c.hz) <= REVIER_R + 30.0):
                c.x, c.z = nx, nz
                return True
        return False

    def _kill(self, c, px, pz):
        """Kreatur c ist erlegt (Treffer oder Nachbrennen)."""
        c.hp, c.state, c.atk, c.respawn = 0, "dead", "", RESPAWN_S
        c.burns, c.slow = [], 0.0
        if c.eagle or c.dragon:
            c.alt = 0.0
        if c.frost == "alpha":   # T331: das Rudel flieht
            for o in self.list:
                if o is not c and o.frost and o.pid == c.pid and o.state != "dead":
                    self._start_flee(o, px, pz)
                    o.flee, o.called = PACK_FLEE_S, False
        return {"ok": True, "hp": 0, "killed": True, "x": c.x, "z": c.z, "hitters": sorted(c.hitters, key=str)}

    def ignite(self, i, pid):
        """T325: Glutklinge - der gelandete Hieb brennt nach (+1 nach 2 s)."""
        self.list[i].burns.append([BURN_S, pid])

    def chill(self, i):
        """T325: Frostsehne - 3 s halbes Tempo."""
        self.list[i].slow = SLOW_S

    def _effects(self, c, dt, events):
        c.slow = max(c.slow - dt, 0.0)
        if not c.burns:
            return
        rest = []
        for t, pid in c.burns:
            if c.state == "dead":
                return
            if t - dt > EPS:
                rest.append([t - dt, pid])
                continue
            c.hp = round(c.hp - BURN_DMG, 2)
            c.hitters.add(pid)
            if c.hp <= 0:
                self._kill(c, c.x, c.z)
            events.append(("cburn", c.i, pid))
        if c.state != "dead":
            c.burns = rest

    def _apply_hit(self, c, dmg, px, pz, knock, arrow=False, pid=None, blast=False):
        if c.state == "dead":
            return {"ok": False, "reason": "bereits tot", "dead": True}
        if c.state == "hidden":
            return {"ok": False, "reason": "nicht zu sehen"}   # T153: Wolf bei Tag
        if c.state == "retreat":
            return {"ok": False, "reason": RETREAT_MSG, "deflect": True}   # T201: zieht sich zurueck - kein Ziel
        if c.crab and px is not None:   # T330: Panzer vorn (vor allem anderen: kein Schaden, keine Betaeubung)
            a = face_angle(c, px, pz)
            if a <= CRAB_ARMOR_DEG + 1e-4:
                if c.state in ("rest", "patrol"):
                    c.state = "chase"
                if arrow:
                    self._prov_set(c, float(px), float(pz))
                return {"ok": False, "reason": ARMOR_MSG, "deflect": True}
            if a >= 180.0 - CRAB_ARMOR_DEG - 1e-4:
                dmg *= CRAB_BACK_X
        if c.dragon:   # T335: keine Betaeubung, kein Rueckstoss; im Flug trifft nur der Bogen; tot bleibt tot
            if c.state == "fly" and not arrow:
                return {"ok": False, "reason": DR_FLY_MSG, "deflect": True}
            c.hp = round(c.hp - dmg, 2)
            if pid is not None:
                c.hitters.add(pid)
            if c.state not in ("chase", "fly"):
                c.state, c.atk, c.ph_t, c.cd = "chase", "", 0.0, 2.0
            if c.hp <= 0:
                return self._kill(c, px, pz)
            return {"ok": True, "hp": c.hp, "killed": False, "x": c.x, "z": c.z}
        c.crowd, c.front = False, True   # T358: wer angegriffen wird, ist dran (er wehrt sich, ein anderer weicht)
        yaw0 = c.yaw
        if arrow and not blast and c.sees(px, pz) and self._dodge_roll(c) and self._dodge_step(c, px, pz):
            if c.crab:
                c.yaw = yaw0   # T330: Seitschritt, kein Umdrehen
            return {"ok": True, "hp": c.hp, "killed": False, "dodged": True, "x": c.x, "z": c.z}   # T161: einem Pfeil ausgewichen
        throw = arrow and not blast and c.giant and c.atk != "throw" and TH_MIN < _dist(px, pz, c.x, c.z) <= TH_MAX and self.clock >= c.th_next - EPS
        if not arrow and c.runner and c.atk != "recover" and c.state != "stun" and c.rng.random() < R_DODGE:
            return {"ok": True, "hp": c.hp, "killed": False, "dodged": True, "x": c.x, "z": c.z}   # T150: ausgewichen
        if c.guard:   # T151: ein Hieb weckt die ganze Gruppe; Stein: kein Rueckstoss
            g = self.groups[c.site]
            g["awake"], g["aggro"], g["away"] = True, True, 0.0
            for o in self.list:
                if o.guard and o.site == c.site and o.state == "dormant":
                    o.state = "idle"
        c.hp -= dmg
        self.pack_hit(c)   # T313
        if pid is not None:
            c.hitters.add(pid)   # T314: beteiligt (mindestens ein gelandeter Treffer)
        if c.hp <= 0:
            return self._kill(c, px, pz)
        if c.eagle:   # T333: keine Betaeubung, kein Rueckstoss; ein Pfeil reizt ihn
            if arrow:
                c.dcd = 0.0
            c.hp = round(c.hp, 2)
            return {"ok": True, "hp": c.hp, "killed": False, "x": c.x, "z": c.z}
        ang = math.atan2(c.z - pz, c.x - px) if _dist(px, pz, c.x, c.z) > 0.01 else c.yaw + math.pi
        if knock and not c.guard and not c.giant:   # Pfeile stossen nicht zurueck; T153: der Riese wankt nicht
            c.walk(ang, KNOCKBACK / ie.speed_factor(c.isle), [])   # T306: Rueckstoss unabhaengig vom Inseltempo
            if c.crab:
                c.yaw = yaw0   # T330: der Stoss dreht sie nicht
        c.hp = round(c.hp, 2)   # T154: Kommazahlen (4,2 - 3) ohne Rundungsrest
        if c.state == "flee" or self._low(c):   # T312: flieht (weiter) - kein Betaeuben, kein Reiz, kein Gegenangriff
            if c.state != "flee":
                self._start_flee(c, px, pz)
            return {"ok": True, "hp": c.hp, "killed": False, "x": c.x, "z": c.z}
        if throw:   # T161: Felswurf auf den Schuetzen
            c.state, c.atk, c.at, c.thx, c.thz, c.th_next = "chase", "throw", 0.0, float(px), float(pz), self.clock + TH_CD
        elif c.giant and c.atk == "throw":
            pass   # ein Treffer unterbricht den Wurf nicht
        else:
            c.state, c.atk, c.t = "stun", "", STUN_S
        if arrow:   # T224: der Treffer macht feindlich gegen den Schuetzen (Waechter: die ganze Gruppe)
            for o in ([o for o in self.list if o.guard and o.site == c.site] if c.guard else [c]):
                self._prov_set(o, float(px), float(pz))
        return {"ok": True, "hp": c.hp, "killed": False, "x": c.x, "z": c.z}

    @staticmethod
    def _prov_seen(c, target):
        """T224: gereizt und sieht den Spieler: die letzte bekannte Stelle wandert mit (verliert sie ihn, geht sie dorthin und sucht)."""
        if c.prov is not None and target.get("id") is not None:
            c.prov, c.prov_s, c.prov_block = (float(target["x"]), float(target["z"])), -1.0, 0.0

    @staticmethod
    def _prov_set(c, px, pz):
        if c.state in ("dead", "hidden", "dormant", "retreat"):
            return
        c.prov, c.prov_s, c.prov_block, c.path, c.home_run = (px, pz), -1.0, 0.0, [], False
        if c.atk in ("", "throw"):
            c.state = "chase"   # sofort (ein Pfeil betaeubt nicht mehr)

    def _prov_end(self, c, leash):
        """T224: Reiz abgearbeitet (Leine oder Suche vorbei); wie Creatures._prov_end."""
        c.prov, c.path = None, []
        if c.guard:
            g = self.groups[c.site]
            c.state, c.t = ("retreat" if leash else "return"), G_RETREAT_S
            c.leash_home = True   # T254: Heimweg nach dem Reiz mit Rueckzugstempo (sonst > 25 s von der Leine)
            if not any(o.prov is not None for o in self.list if o.guard and o.site == c.site) and not any(
                    _dist(p["x"], p["z"], g["gx"], g["gz"]) <= G_AGGRO_R for p in self._players):
                g["aggro"], g["away"] = False, 0.0
            return
        if c.kind() == "":
            c.state, c.t, c.yaw = "patrol", 3.0, math.atan2(c.hz - c.z, c.hx - c.x)
            return
        c.state, c.home_run = "return", True

    def _prov_leash(self, c):
        if c.guard:
            g = self.groups[c.site]
            return _dist(c.x, c.z, g["gx"], g["gz"]) >= G_AGGRO_R - G_EDGE
        # das Raster des Clients reicht +-gn m: dort ist auch Schluss (Steinlaeufer: Raster 19 m < Revier 25 m)
        return _dist(c.x, c.z, c.hx, c.hz) >= min(c.revier_r(), c.gn * GRID_CELL / 2.0) - PROV_LEASH

    def _prov(self, c, dt, spd, lights):
        """T224: ein Schritt unter Reiz (wie Creatures._prov_step). False = kein Reiz."""
        if c.prov is None:
            return False
        c.state = "chase"
        if c.prov_s >= 0.0:   # suchen: auf der Stelle umsehen
            c.prov_s -= dt
            c.yaw += PROV_LOOK * dt
            if c.prov_s <= EPS:
                self._prov_end(c, False)
            return True
        gx, gz = c.prov
        d = _dist(gx, gz, c.x, c.z)
        if d <= PROV_REACHED:
            c.prov_s = PROV_SEARCH_S
            return True
        ang = math.atan2(gz - c.z, gx - c.x)
        c.yaw = ang
        x0, z0 = c.x, c.z
        moved = False
        for off in (0.0, 0.7, -0.7, 1.4, -1.4):
            if c.walk(ang + off, spd * dt, lights, (gx, gz)):
                moved = True
                break
        step = _dist(c.x, c.z, x0, z0)
        if self._prov_leash(c):
            self._prov_end(c, True)   # Leine: nicht am Rand stehen bleiben
            return True
        c.prov_block = 0.0 if moved and step > spd * dt * MIN_PROGRESS else c.prov_block + dt
        if c.prov_block >= PROV_BLOCK_S:
            c.prov_s = PROV_SEARCH_S   # kein Weg (Wand, Wasser, Rasterrand): hier suchen
        return True
