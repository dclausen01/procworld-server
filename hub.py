#!/usr/bin/env python3
"""procworld Hub, Stufe 2: Anwesenheit, Positionen, Chat, Module. TCP, eine Zeile JSON je Nachricht.

Nur Python-Standardbibliothek. Konfiguration wie server.py (.env / Umgebung):
  PW_BIND, PW_HUB_PORT (8766), PW_DATA, WORLD_<name>=<passwort>
Der Hub ist Autoritaet ueber die Module und schreibt data/<welt>/save.json im Format von Stufe 1 fort.
T188a: Zustand JE SEGMENT (Archipel "i_j"): Module, Ponys, Kreaturen (mit Lebenspunkten), Beute, Raeucherwerk. Die Heimat "0_0" steht wie bisher
oben im Stand (builder, ponies), alle anderen Segmente unter state["hub_segments"][key] (dort auch Kreaturen und Beute der Heimat). Jeder Client
ist in genau einem Segment (join/seg_enter/pos "seg"); Positionen, Kaempfe, Bauten und Herden gehen nur an Spieler desselben Segments.
Simuliert wird nur ein Segment mit Spielern; die anderen ruhen (Stand bleibt im Speicher und in save.json).
Inventar usw. bleiben bei den Clients. Siehe docs/multiplayer-stufe2.md im Spielrepo.
"""
import hashlib
import os
import creature_sim
import creature_walls
import island_types
import pony_sim
import math
import hmac
import json
import queue
import secrets
import shutil
import signal
import socketserver
import sys
import threading
import time
import traceback
from pathlib import Path

import server as stage1   # atomic_write, load_env, tailscale_ip, HISTORY_MAX (gleiche Ablage wie Stufe 1)

HUB_VERSION = "1.0.0"
# T477 PvP: Treffer zaehlt nur, wenn BEIDE Spieler PvP an haben. Der Hub entscheidet (Segment, Abstand, Waende, Schonzeit); die Herzen fuehrt der Client.
PVP_AXE_DY = 3.0                                   # Hieb: hoechstens so viel Hoehenunterschied (m); waagerecht gilt creature_sim.REACH_HIT
PVP_GAP = {"axe": 0.4, "arrow": 0.25, "blast": 0.5}   # Mindestabstand zwischen zwei Treffern eines Angreifers (s)
PVP_HURT_S = 1.0                                   # Schonzeit des Getroffenen (wie Vitals.INVULN_S im Client)
PVP_DOWN_S, PVP_SAFE_S = 2.0, 3.0                  # bewusstlos, danach unverwundbar
PROTOCOL = 1
MAX_CHAT = 200
MAIL_MAX = 250      # T500: Zeichen je Brief (Briefmoewe)
MAIL_BOX_MAX = 20   # T500: so viele offene Briefe haelt der Hub je Empfaenger vor
MAIL_JOIN_N = 5     # T500: so viele davon bekommt er je Beitritt
MAIL_EVERY_S = 60.0 # T485: hoechstens ein Brief je Spieler in dieser Zeit
MAX_LINE = 64 * 1024
# T232: Haertung (der Hub haengt oeffentlich am Funnel)
MAX_CONN = int(os.environ.get("PW_MAX_CONN", "64"))        # gleichzeitige Verbindungen; darueber sofort "Server voll", ohne Thread
LOGIN_S = float(os.environ.get("PW_LOGIN_S", "10"))        # Anmeldefenster: wer nicht in dieser Zeit beitritt, wird getrennt
IDLE_S = 60.0                                              # Angemeldete: Clients senden mindestens alle paar Sekunden (pos/ping)
BRAKE_N = 3                                                # Passwort-Bremse: so viele Fehlversuche je IP ...
BRAKE_WINDOW_S = float(os.environ.get("PW_BRAKE_WINDOW_S", "10"))   # ... in so vielen Sekunden ...
BRAKE_LOCK_S = float(os.environ.get("PW_BRAKE_LOCK_S", "60"))       # ... sperren die IP so lange
SAVE_MAX = int(os.environ.get("PW_SAVE_MAX", str(8 * 1024 * 1024)))  # save.json hoechstens so gross (Bytes); Pruefstand setzt weniger
SMOKE_S = 120.0      # T552: laengste Dauer eines Rauchzeichens (s) ...
SMOKE_GAP_S = 1.0    # ... und Mindestabstand zweier je Client
RATE_PER_S = 20      # T123: Nachrichten je Client und Sekunde (Dauer) ...
RATE_BURST = 50      # ... und kurze Spitze
ABUSE_PER_S = 60      # T443: getrennt wird erst, wenn der Schnitt ueber ABUSE_WINDOW_S diese Zahl je Sekunde uebersteigt (anhaltender Missbrauch)
ABUSE_WINDOW_S = 10
THROTTLE_LOG_S = 30.0  # T443: Drosselung hoechstens alle 30 s je Client ins Log (mit den Nachrichtenarten)
MSG_T = __import__("re").compile(rb'"t"\s*:\s*"([A-Za-z0-9_]{1,24})"')
STAT_S = float(os.environ.get("PW_STAT_S", "10"))   # T135: Abstand der STAT-Zeilen im Log
PONY_SAVE_S = 30.0         # T134: Herden hoechstens alle 30 s in den Hub-Stand schreiben
SIM_SPEED = float(os.environ.get("PW_SIM_SPEED", "1.0"))   # Pruefstand: Ponyzeit schneller laufen lassen (nur fuer Tests)
CREATURE_TICK_S = 0.1      # T133: Kreaturen mit 10 Hz
# T166: Beute je Art (gleiche Tabelle wie scripts/loot.gd), hoechstens LOOT_MAX liegend je Welt, Aufnehmen in LOOT_REACH m (mit Luft fuer Netzverzoegerung);
# Raeucherwerk haelt Nachtkreaturen INCENSE_S s in INCENSE_R m fern.
LOOT = {"": ("shadow_tooth", 1), "wolf": ("wolf_pelt", 1), "runner": ("stone_shard", 2), "guard": ("old_coin", 1), "giant": ("rock_heart", 1), "crab": ("armor_plate", 1), "frostwolf": ("frost_pelt", 1), "alpha": ("frost_pelt", 1), "lizard": ("lizard_skin", 1), "eagle": ("feather", 1), "ember": ("ember_stone", 1), "dragon": ("dragon_scale", 5)}
LOOT_MAX = 20
ORE_HARVESTS = 3     # T418 Teil B: Ernten je Erzader
ORE_MAX_IDX = 64      # Hoehlen- und Aderkennung nach oben begrenzt (Muell wird abgewiesen)
# T419: Nutztiere. Tabelle aus livestock.json (Export des Clients, tools/export_livestock.gd: Client und Hub haben dieselben Zahlen). Der Hub fuehrt Ertrag, Futter
# und Hunger je gezaehmtem Tier in Spielstunden (game_time); der Client meldet nur Zaehmen, Einsammeln und Fuettern. Regen kennt der Hub nicht: im Koop gilt
# nur die Jahreszeit (Faktor winter).
try:
    LIVESTOCK = json.loads((Path(__file__).resolve().parent / "livestock.json").read_text(encoding="utf-8"))
except (OSError, ValueError):
    LIVESTOCK = {"kinds": {}, "futter_tage": 2.0, "hunger_tage": 4.0, "trough_cap": 8, "spieltag_h": 24.0, "follow_m": 12.0}
# T420: Handel zwischen Spielern. Waren aus trade.json (Export des Clients, tools/export_trade.gd): nur Inventarware, nie Werkzeug/Kleidung/Fundstuecke.
try:
    TRADE = json.loads((Path(__file__).resolve().parent / "trade.json").read_text(encoding="utf-8"))
except (OSError, ValueError):
    TRADE = {"items": [], "reach_m": 4.0, "ask_s": 15.0, "max_n": 999}
TRADE_ITEMS = frozenset(TRADE["items"])
LV_MAX = 40            # hoechstens so viele gezaehmte Tiere je Segment
LV_NEAR = 30.0         # Zaehmen/Einsammeln nur, wenn der Spieler hoechstens so weit vom Tier ist (Netzverzoegerung eingerechnet)
LV_TROUGH_R = 6.0      # ein Trog versorgt Tiere in dieser Entfernung (waagerecht, vom Revier des Tiers)
LV_KEY_MAX = 32
LOOT_REACH = 4.0
INCENSE_S, INCENSE_R = 60.0, 12.0
SUN_TILT = 0.35            # wie TimeOfDay im Spiel (T133: Nacht fuer die Kreaturen)
SUN_DAY_SHIFT = 0.0
POS_TICK_S = 0.05          # gebuendelte Weitergabe (20 Hz), Clients senden ~10 Hz
TIME_TICK_S = 1.0
SAVE_DELAY_S = 2.0
LEASE_TTL_S = 60.0      # Hub-Sperre; wird alle LEASE_REFRESH_S erneuert, faellt nach einem Absturz von selbst weg
LEASE_REFRESH_S = float(__import__("os").environ.get("PW_LEASE_REFRESH", "15"))   # Tests setzen kuerzere Zeit
HOURS_PER_SECOND = 24.0 / 3600.0   # wie TimeOfDay im Spiel (DAY_SECONDS = 3600, T147)
VOTE_S = float(__import__("os").environ.get("PW_VOTE_S", "30"))   # T146: Countdown der Weltregie-Abstimmung (Tests setzen kuerzere Zeit)
SEASON_NAMES = ["Fruehling", "Sommer", "Herbst", "Winter"]
WEATHER_NAMES = {"clear": "klar", "overcast": "bedeckt", "rain": "Regen", "snow": "Schnee", "free": "frei (folgt der Zeit)"}
COLORS = ["#e6194b", "#3cb44b", "#4363d8", "#f58231", "#911eb4", "#46f0f0", "#f032e6", "#bcf60c"]
STATES = ("walk", "swim", "sit", "climb", "boat", "glide", "ride", "sled")   # T456: Schlitten
HOME = "0_0"           # T188a: Heimatsegment
SEG_MAX = 1000         # T188a: Segmentkoordinaten |i|, |j| hoechstens so gross (beliebig erweiterbar, aber begrenzt gegen Unsinn)
SEG_GROUP_R = 30.0     # T174 Etappe 3: Ueberfahrt - alle im Boot oder hoechstens so weit vom Antragsteller
SEG_COMBAT_R = 30.0    # ... und keine jagende Kreatur so nah an einem Spieler


def load_modules(path):
    """Modulliste aus dem Spiel (modules.json, erzeugt von tools/export_modules.gd): einzige Quelle fuer id, Art, Hoehe, Grundflaeche, needs, replaces."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))["modules"]
    except (OSError, ValueError, KeyError) as e:
        sys.exit("Modulliste %s nicht lesbar (%s) - tools/export_modules.gd im Spiel ausfuehren" % (path, e))
    return data


CELL_RE = __import__("re").compile(r"^[a-z0-9_.:|\-]{1,64}$")
PID_RE = __import__("re").compile(r"^[A-Za-z0-9]{4,16}$")
# T350: Welten auf dem Hub anlegen (der Client fragt an, der Hub legt an). Name 3-24 Zeichen: Buchstaben, Ziffern, Leerzeichen, - und _
# (keine Pfadtrenner, kein Punkt); Dubletten ohne Ruecksicht auf Gross-/Kleinschreibung. Zugang der angelegten Welten in PW_DATA/hub_worlds.json
# (chmod 600, nur Salz + PBKDF2-Hash, nie das Passwort); .env bleibt unberuehrt. Anlegen nur mit dem Anlege-Passwort PW_CREATE_PW aus der .env.
WORLD_NAME_RE = __import__("re").compile(r"^[A-Za-z0-9\u00c4\u00d6\u00dc\u00e4\u00f6\u00fc\u00df_-][A-Za-z0-9\u00c4\u00d6\u00dc\u00e4\u00f6\u00fc\u00df _-]{1,22}[A-Za-z0-9\u00c4\u00d6\u00dc\u00e4\u00f6\u00fc\u00df_-]$")
MAX_WORLDS = int(os.environ.get("PW_MAX_WORLDS", "8"))     # Welten je Hub insgesamt (.env + angelegte)
PW_MIN_LEN = 6
PBKDF2_N = 120000
CREATED_FILE = "hub_worlds.json"


def world_name_error(name):
    """T350: "" = gueltiger Weltname, sonst der Grund (Text fuers Menue)."""
    if not isinstance(name, str):
        return "Weltname fehlt"
    if len(name) < 3 or len(name) > 24:
        return "Weltname muss 3 bis 24 Zeichen haben"
    if not WORLD_NAME_RE.match(name) or "  " in name:
        return "Weltname: nur Buchstaben, Ziffern, Leerzeichen, - und _ (nicht am Anfang/Ende ein Leerzeichen)"
    return ""


def pw_hash(pw, salt):
    return hashlib.pbkdf2_hmac("sha256", pw.encode(), salt, PBKDF2_N).hex()
FIELD_MAX = 1000.0       # wax / honey


def roundi(v):
    """Wie GDScript roundi(): halbe Werte weg von Null (nicht Pythons Bankier-Rundung), damit Hub und Client dieselben Schluessel bilden."""
    return int(math.copysign(math.floor(abs(v) + 0.5), v))


def cell_key(place, pos, rot):
    """Zellschluessel, identisch zu Builder.cell_key im Spiel: Art + Zelle (x, z in 0,5 m, y in 0,25 m) + Drehung mod 2 (nur Waende)."""
    return "%s:%d:%d:%d:%d" % (place, roundi(pos[0] * 2.0), roundi(pos[1] * 4.0), roundi(pos[2] * 2.0), (rot % 2) if place == "wall" else 0)


def display(by):
    """Anzeigename aus der Erbauer-Kennung name#kurzid."""
    return by.split("#", 1)[0] if by else "Gemeinschaftsbau"


def footprints_touch(mods, a, am, b, bm, margin=0.3):
    """Wie Builder._footprints_touch: beruehrt die Grundflaeche von a (5x5 Stichproben je Quader) die von b (Rand `margin`)?"""
    ta = a["rot"] * math.pi * 0.5
    ca, sa = math.cos(ta), math.sin(ta)
    tb = -b["rot"] * math.pi * 0.5
    cb, sb = math.cos(tb), math.sin(tb)
    for box in am["boxes"]:
        for i in range(5):
            for j in range(5):
                lx = box["c"][0] + (i / 4.0 - 0.5) * box["s"][0]
                lz = box["c"][2] + (j / 4.0 - 0.5) * box["s"][2]
                wx = a["pos"][0] + lx * ca + lz * sa          # Basis(UP, theta) * l
                wz = a["pos"][2] - lx * sa + lz * ca
                dx, dz = wx - b["pos"][0], wz - b["pos"][2]
                bx = dx * cb + dz * sb                         # inverse Drehung von b
                bz = -dx * sb + dz * cb
                for bb in bm["boxes"]:
                    if abs(bx - bb["c"][0]) <= bb["s"][0] * 0.5 + margin and abs(bz - bb["c"][2]) <= bb["s"][2] * 0.5 + margin:
                        return True
    return False


def wall_below(mods, piece, others):
    """Statik (Builder._wall_below): steht unter der Platte mindestens eine Wand, deren Oberkante an der Plattenunterseite liegt (+-0,1 m)?"""
    pm = mods[piece["id"]]
    for o in others:
        om = mods.get(o["id"])
        if om is None or om["place"] != "wall":
            continue
        if abs(o["pos"][1] + om["height"] - piece["pos"][1]) > 0.1:
            continue
        if footprints_touch(mods, piece, pm, o, om):
            return True
    return False


def skeleton(seed, gen):
    """Kleinster Spielstand, den Savegame.parse im Spiel akzeptiert (Stufe-1-Format)."""
    return {"version": 2, "seed": seed, "gen": gen, "player": {"pos": [0, 0, 0], "yaw": 0.0, "pitch": 0.0},
            "hour": 9.0, "day": 0, "inventory": {}, "builder": {"pieces": [], "next_uid": 0},
            "gathering": {"nodes": 0, "regrow": [], "regrow_keys": []}, "poi": {"discovered": []},
            "funde": [], "quest": {}}


MARKS_MAX, MARK_NAME_MAX = 20, 16   # T367: geteilte Kartenmarkierungen (gleich scripts/map_marks.gd)


def clean_marks(raw):
    """T367: nur wohlgeformte Eintraege [seg_i, seg_j, x, z, symbol, name]; Namen ohne Steuerzeichen, gekuerzt."""
    out = []
    for e in raw if isinstance(raw, list) else []:
        if len(out) >= MARKS_MAX:
            break
        if not (isinstance(e, list) and len(e) == 6 and all(type(v) in (int, float) and v == v and abs(v) < 1e7 for v in e[:5]) and isinstance(e[5], str)):
            continue
        name = "".join(ch for ch in e[5] if ch.isprintable()).strip()[:MARK_NAME_MAX]
        out.append([int(e[0]), int(e[1]), float(e[2]), float(e[3]), max(0, min(3, int(e[4]))), name])
    return out


def clean_letters(raw):
    """T500: Briefe aus dem Spielstand; Unlesbares faellt weg."""
    out = {}
    for by, lst in (raw.items() if isinstance(raw, dict) else ()):
        good = [{k: str(m[k]) for k in ("id", "by", "name", "text")} for m in (lst if isinstance(lst, list) else [])
                if isinstance(m, dict) and all(isinstance(m.get(k), str) for k in ("id", "by", "name", "text"))]
        if good:
            out[by] = good
    return out


def seg_key(v, default=HOME):
    """T188a: [i, j] -> "i_j" (wie Segments.key_of im Spiel). None -> default (aeltere Clients: Heimat). Ungueltig -> ValueError."""
    if v is None:
        return default
    if isinstance(v, list) and len(v) == 2 and all(isinstance(q, (int, float)) and not isinstance(q, bool) and q == int(q) and abs(q) <= SEG_MAX for q in v):
        return "%d_%d" % (int(v[0]), int(v[1]))
    raise ValueError("seg muss [i, j] sein")


def seg_ij(key):
    i, j = key.split("_")
    return [int(i), int(j)]


def num(v, lo=-1e7, hi=1e7):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v or not (lo <= v <= hi):
        raise ValueError("Zahl ausserhalb des Bereichs")
    return float(v)


def _no_constant(name):
    """T232: json.loads nimmt NaN/Infinity/-Infinity sonst an; sie duerfen weder gespeichert noch verteilt werden (save.json waere fuer Godot ungueltig)."""
    raise ValueError("%s ist keine gueltige Zahl" % name)


def parse_line(line):
    """Eine Nachrichtenzeile lesen; NaN/Infinity werden abgewiesen (ValueError)."""
    return json.loads(line, parse_constant=_no_constant)


class Seg:
    """T188a: Zustand eines Segments im Hub. Module liegen im Spielstand (Heimat: state["builder"], sonst hub_segments[key]["builder"]);
    Kreaturen, Ponys, Beute als Simulation im Speicher, beim Speichern in den Spielstand geschrieben (write)."""
    NEAR_R = 150.0   # Kreaturenmeldungen gehen nur an Spieler in diesem Abstand

    def __init__(self, w, key):
        self.w = w
        self.key = key
        self.creatures = None    # T133: CreatureSim, erst nach creature_init eines Clients (der Hub kennt das Gelaende nicht) oder aus dem Stand
        self.roster_live = False  # T234: ein Client hat die Kreaturenliste bestaetigt (sonst stammt sie aus dem Spielstand)
        self.ponies = None       # T134: PonySim (Herden)
        self.loot = {}           # T166: liegende Beute: id -> {item, n, x, z, i}; hoechstens LOOT_MAX, die aelteste faellt weg
        self.loot_seq = 0
        self.lv = {}             # T419: gezaehmte Nutztiere: Kennung -> {k, own, x, z, pen, born, last, acc, stock, fed_h, starve_h}
        self.trough = {}         # T419: Korn je Trog (uid als Text) -> Zahl
        self.ore = {}            # T418 Teil B: Erzadern in Hoehlen: "hoehle:ader" -> Zahl der Ernten (der Hub kennt keine Hoehlen, er zaehlt nur; hoechstens ORE_HARVESTS)
        self.incense = {}        # T166: uid -> (x, z, monotonic): haelt Nachtkreaturen INCENSE_S s in INCENSE_R m fern
        now = time.monotonic()
        self.pony_last = self.pony_saved = self.creature_last = now
        self.walls, self.walls_sig = creature_walls.NONE, None   # T223: Module als Hindernis fuer Kreaturen (creature_walls.Walls), neu bei jeder Aenderung
        self.walls_job = None    # T232: laufender Neuaufbau (Thread); gebaut wird AUSSERHALB der Welt-Sperre
        self.ticks = 0           # T188a: simulierte Schritte (Kreaturen + Ponys) und ihre Rechenzeit - ohne Spieler bleiben beide stehen
        self.cpu_s = 0.0
        self.load()

    def island(self):
        """T306: Inseltyp des Segments (aus Welt-Seed und gen, wie im Client) - praegt die Kreaturen, geht nicht uebers Netz."""
        st = self.w.state or {}
        i, j = seg_ij(self.key)
        return island_types.island_type(int(st.get("seed", 0)), i, j, st.get("gen"))

    def seed(self):
        """Seed der Simulation (Ausweich-Lose, Ponyschritte): Grund-Seed, je Segment verschoben."""
        base = int(self.w.state.get("seed", 0)) if self.w.state else 0
        if self.key == HOME:
            return base
        i, j = seg_ij(self.key)
        return base + i * 7919 + j * 104729

    def store(self):
        return self.w.state.setdefault("hub_segments", {}).setdefault(self.key, {})

    @property
    def builder(self):
        if self.key == HOME:
            return self.w.state["builder"]
        return self.store().setdefault("builder", {"pieces": [], "next_uid": 0})

    def pieces(self):
        return self.builder["pieces"]

    def piece(self, uid):
        for p in self.pieces():
            if p["uid"] == uid:
                return p
        return None

    def load(self):
        """Simulationen aus dem Spielstand anlegen, soweit noch keine im Speicher laufen (nach dem Neuladen von save.json bleiben laufende)."""
        st = self.w.state
        if not st:
            return
        sg = st.get("hub_segments", {}).get(self.key, {})
        pl = st.get("ponies") if self.key == HOME else sg.get("ponies")
        if self.ponies is None and isinstance(pl, list) and pl:
            try:
                self.ponies = pony_sim.PonySim(pl, seed=self.seed())
            except (ValueError, KeyError, TypeError):
                self.ponies = None
        cl = sg.get("creatures")
        if self.creatures is None and isinstance(cl, list) and cl:
            try:
                self.creatures = creature_sim.CreatureSim(creature_sim.CreatureSim.parse(cl), seed=self.seed(), isle=self.island())
            except (ValueError, KeyError, TypeError):
                self.creatures = None
        if not self.lv and isinstance(sg.get("lv"), dict):
            for k, v in sg["lv"].items():
                if isinstance(v, dict) and v.get("k") in LIVESTOCK["kinds"]:
                    self.lv[str(k)[:LV_KEY_MAX]] = {"k": v["k"], "own": int(v.get("own", 0)), "x": float(v.get("x", 0.0)), "z": float(v.get("z", 0.0)), "pen": str(v.get("pen", ""))[:32],
                        "born": float(v.get("born", 0.0)), "last": float(v.get("last", 0.0)), "acc": float(v.get("acc", 0.0)), "stock": int(v.get("stock", 0)),
                        "fed_h": float(v.get("fed_h", 0.0)), "starve_h": float(v.get("starve_h", 0.0))}
        if not self.trough and isinstance(sg.get("trough"), dict):
            self.trough = {str(k): max(0, min(int(v), LIVESTOCK["trough_cap"])) for k, v in sg["trough"].items() if isinstance(v, int) and not isinstance(v, bool)}
        if not self.ore and isinstance(sg.get("ore"), dict):
            self.ore = {str(k): min(int(v), ORE_HARVESTS) for k, v in sg["ore"].items() if isinstance(v, int) and not isinstance(v, bool) and v > 0}
        if not self.loot and isinstance(sg.get("loot"), dict):
            self.loot = {str(k): v for k, v in sg["loot"].items() if isinstance(v, dict)}
            self.loot_seq = int(sg.get("loot_seq", len(self.loot)))

    def write(self):
        """Simulationen in den Spielstand (vor dem Speichern)."""
        if self.ponies is not None:
            if self.key == HOME:
                self.w.state["ponies"] = self.ponies.to_saved()   # T134: wie bisher oben im Stand
            else:
                self.store()["ponies"] = self.ponies.to_saved()
        if self.creatures is not None:
            self.store()["creatures"] = self.creatures.to_saved()
        if self.lv or "lv" in self.w.state.get("hub_segments", {}).get(self.key, {}):
            self.store()["lv"] = {k: dict(v) for k, v in self.lv.items()}
        if self.trough or "trough" in self.w.state.get("hub_segments", {}).get(self.key, {}):
            self.store()["trough"] = dict(self.trough)
        if self.ore or "ore" in self.w.state.get("hub_segments", {}).get(self.key, {}):
            self.store()["ore"] = dict(self.ore)
        if self.loot or "loot" in self.w.state.get("hub_segments", {}).get(self.key, {}):
            self.store()["loot"] = dict(self.loot)
            self.store()["loot_seq"] = self.loot_seq

    def size_bytes(self):
        """T188a: Speicherbedarf des Segments im Spielstand (JSON-Bytes: Module, Herden, Kreaturen, Beute)."""
        d = {"builder": self.builder, "ponies": self.ponies.to_saved() if self.ponies else [], "creatures": self.creatures.to_saved() if self.creatures else [],
             "loot": self.loot}
        return len(json.dumps(d, ensure_ascii=False, separators=(",", ":")).encode())

    def clients(self):
        return [c for c in self.w.clients.values() if c.seg == self.key]

    def broadcast(self, msg, skip=None):
        msg["seg"] = seg_ij(self.key)
        for c in self.clients():
            if c is not skip:
                c.send(msg)

    def announce_to(self, c, i):
        """T242: Stand der Kreatur i an einen Client (z. B. wer auf ein totes Tier schoss und es fuer lebendig hielt)."""
        if self.creatures is not None and isinstance(i, int) and not isinstance(i, bool) and 0 <= i < len(self.creatures.list):
            c.send({"t": "creatures", "list": [self.creatures.list[i].entry()], "seg": seg_ij(self.key)})

    def announce_all(self, i):
        """T242: Stand der Kreatur i an ALLE Clients des Segments (Tod und Wiederkehr)."""
        if self.creatures is not None and 0 <= i < len(self.creatures.list):
            self.broadcast({"t": "creatures", "list": [self.creatures.list[i].entry()]})

    def send_near(self, x, z, msg, skip=None):
        msg["seg"] = seg_ij(self.key)
        for c in self.clients():
            if c is not skip and c.pos is not None and math.hypot(c.pos["x"] - x, c.pos["z"] - z) <= self.NEAR_R:
                c.send(msg)

    def drop_loot(self, i, x, z, owner=None):
        """T166: Beute der erlegten Kreatur i an (x, z) anlegen (Art -> Beute wie im Client). Gibt die Kennung (Text) fuer die Todesmeldung.
        T314: owner = Spieler-id, dem sie gehoert (Beute je Beteiligtem); None = jeder darf (wie vor T314)."""
        c = self.creatures.list[i]
        item, n = LOOT[c.kind()]
        self.loot_seq += 1
        lid = "h%d" % self.loot_seq
        self.loot[lid] = {"item": item, "n": n, "x": float(x), "z": float(z), "i": int(i)}
        if owner is not None:
            self.loot[lid]["owner"] = owner
        while len(self.loot) > LOOT_MAX:
            self.loot.pop(next(iter(self.loot)))   # die aelteste verschwindet
        return lid

    def drop_loot_all(self, i, res, out):
        """T314: je Beteiligtem (mindestens ein gelandeter Treffer) eine eigene Beute; out bekommt loot_for {Spieler-id: Kennung} und, fuer Clients vor
        T314, loot = die Kennung des Erlegers."""
        who = res.get("hitters") or [out.get("by_id")]
        out["loot_for"] = {str(pid): self.drop_loot(i, res["x"], res["z"], owner=pid) for pid in who}
        out["loot"] = out["loot_for"].get(str(out.get("by_id")), next(iter(out["loot_for"].values())))

    # --- T419: Nutztiere ---
    @staticmethod
    def lv_season(total_h):
        """Jahreszeit 0 Fruehling .. 3 Winter zur Spielzeit (gleiche Formel wie Seasons.index/season_day: Jahr 12 Tage, Start Mitte Fruehling)."""
        return int(((total_h / 24.0 + 1.5) % 12.0) // 3.0) % 4

    def lv_now(self):
        gt = self.w.game_time()
        return gt["day"] * 24.0 + gt["hour"]

    def lv_trough_for(self, st):
        """uid (Text) des naechsten Trogs mit Korn in LV_TROUGH_R m vom Revier des Tiers, sonst None."""
        best, bd = None, 1e9
        for pc in self.pieces():
            if pc.get("id") != "trough":
                continue
            uid = str(pc.get("uid"))
            if self.trough.get(uid, 0) <= 0:
                continue
            pos = pc.get("pos") or [0, 0, 0]
            d = math.hypot(float(pos[0]) - st["x"], float(pos[2]) - st["z"])
            if d <= LV_TROUGH_R and d < bd:
                best, bd = uid, d
        return best

    def lv_advance(self, st, now):
        """Fortschreibung bis `now` (Spielstunden) in 1-Stunden-Schritten, wie Livestock.advance_state im Client: Futter, Hunger, Ertrag."""
        row = LIVESTOCK["kinds"][st["k"]]
        day_h = LIVESTOCK["spieltag_h"]
        t = st["last"]
        if now < t:
            st["last"] = now   # Zeit zurueckgestellt: neu aufsetzen
            return
        steps = 0
        while t < now - 1e-5 and steps < 24 * 40:
            steps += 1
            step = min(1.0, now - t)
            if st["fed_h"] <= 0.0:
                uid = self.lv_trough_for(st)
                if uid is not None:
                    self.trough[uid] -= 1
                    st["fed_h"] = LIVESTOCK["futter_tage"] * day_h
            if st["fed_h"] > 0.0:
                st["fed_h"] = max(st["fed_h"] - step, 0.0)
                st["starve_h"] = 0.0
            else:
                st["starve_h"] += step
            if st["starve_h"] < LIVESTOCK["hunger_tage"] * day_h and st["stock"] < row["max"]:
                f = row["winter"] if self.lv_season(t + step * 0.5) == 3 else 1.0
                st["acc"] += row["je_tag"] / day_h * f * step
                while st["acc"] >= 1.0 - 1e-6 and st["stock"] < row["max"]:
                    st["stock"] += 1
                    st["acc"] -= 1.0
            if st["stock"] >= row["max"]:
                st["acc"] = 0.0
            t += step
        st["last"] = now

    def lv_entry(self, key, st):
        return {"key": key, "k": st["k"], "own": st["own"], "x": round(st["x"], 2), "z": round(st["z"], 2), "pen": st["pen"], "born": round(st["born"], 4), "last": round(st["last"], 4),
                "acc": round(st["acc"], 4), "stock": st["stock"], "fed_h": round(st["fed_h"], 4), "starve_h": round(st["starve_h"], 4)}

    def lv_list(self):
        """Stand aller gezaehmten Tiere dieses Segments (jedes bis jetzt fortgeschrieben)."""
        if not self.lv:
            return []
        now = self.lv_now()
        for st in self.lv.values():
            self.lv_advance(st, now)
        return [self.lv_entry(k, st) for k, st in self.lv.items()]

    def ore_list(self):
        """T418: Stand der angebrochenen Adern: [{cave, vein, left}] (unberuehrte fehlen: 3 Ernten uebrig)."""
        out = []
        for k, n in self.ore.items():
            cave, vein = k.split(":")
            out.append({"cave": int(cave), "vein": int(vein), "left": ORE_HARVESTS - n})
        return out

    def loot_list(self):
        return [dict(e, id=k) for k, e in self.loot.items()]

    def state_msg(self, t="seg_state"):
        """Stand des Segments fuer einen eintretenden Client (seg_state) bzw. im welcome."""
        return {"t": t, "seg": seg_ij(self.key), "modules": self.pieces(), "next_uid": self.builder["next_uid"],
                "creatures": self.creatures.snapshot() if self.creatures is not None else None, "roster": self.creatures.roster() if self.creatures is not None else None,
                "ponies": self.ponies.snapshot() if self.ponies is not None else None, "loot": self.loot_list(), "ore": self.ore_list(), "lv": self.lv_list(), "trough": dict(self.trough)}

    def creature_walls(self):
        """T223: feste Module dieses Segments fuer die Kreaturen (aus dem Modulstand; neu gebaut, sobald sich Module, Lage oder Tueren aendern)."""
        # T232: Der Aufbau ist O(n^2) in der Modulzahl und lief bisher unter der Welt-Sperre (alle Welten standen still, Issue #8). Jetzt: unter der Sperre nur
        # der Fingerabdruck (O(n)) und eine flache Kopie, gebaut wird in einem eigenen Thread; bis er fertig ist, gelten die bisherigen Hindernisse.
        pieces = self.pieces()
        sig = creature_walls.Walls.signature(pieces)
        if sig != self.walls_sig and (self.walls_job is None or not self.walls_job.is_alive()):
            snap = [dict(p, pos=list(p["pos"])) for p in pieces]
            mods = self.w.mods

            def build():
                walls = creature_walls.Walls(snap, mods)
                self.walls, self.walls_sig = walls, sig   # fertig: eine Zuweisung, unter der Sperre wird nur gelesen
            self.walls_job = threading.Thread(target=build, daemon=True)
            self.walls_job.start()
        return self.walls

    def creatures_tick(self, night):
        """10 Hz, nur mit Spielern im Segment (sonst ruht es)."""
        now = time.monotonic()
        dt = min(now - self.creature_last, 0.5)
        if self.creatures is None or dt < CREATURE_TICK_S:
            return
        self.creature_last = now
        here = [c for c in self.clients() if c.pos is not None]
        if not here:
            return
        players = [{"id": c.id, "x": c.pos["x"], "z": c.pos["z"], "yaw": c.pos.get("yaw", 0.0), "sh": c.pos.get("sh", False), "sl": c.pos.get("sl", 0), "sp": c.pos.get("sp", False), "fs": c.pos.get("fs", False), "dw": bool(c.pos.get("dw", False)), "boat": c.pos.get("st") == "boat", "glide": c.pos.get("st") == "glide", "alt": c.pos.get("al", 0.0), "roof": c.pos.get("rf", False), "wet": c.pos.get("wd", 0.0), "rain": c.pos.get("rn", False)} for c in here]   # T332: das Boot schuetzt   # T153: dw = im tiefen Wasser
        lights = [(c.pos["x"], c.pos["z"], c.pos.get("lr", 0.0)) for c in here if c.pos.get("lr", 0.0) > 0.0]
        repel = [(x, z, INCENSE_R) for x, z, t0 in self.incense.values() if now - t0 < INCENSE_S]   # T166: Raeucherwerk
        t0 = time.perf_counter()
        self.creatures.walls = self.creature_walls()
        entries, events = self.creatures.tick(dt, players, night, lights, repel)
        for i in self.creatures.announce:   # T242: Wiederkehr an alle
            self.announce_all(i)
        self.creatures.announce = []
        self.cpu_s += time.perf_counter() - t0
        self.ticks += 1
        for kind, i, pid in events:
            tgt = self.w.clients.get(pid)
            if kind == "cdamage" and tgt is not None:
                tgt.send({"t": "cdamage", "i": i, "seg": seg_ij(self.key)})
                self.w.vote_log("SCHADEN %s von Kreatur %d (%s)" % (tgt.name, i, self.key))   # T149-Nachtrag: Schadensmeldungen sind im Log belegbar
            elif kind == "crock" and tgt is not None:   # T161: Felswurf des Riesen
                tgt.send({"t": "cdamage", "i": i, "rock": True, "seg": seg_ij(self.key)})
                self.w.vote_log("FELS %s von Riese %d (%s)" % (tgt.name, i, self.key))
            elif kind == "cdied":   # T334: im Regen erloschen - tot wie erlegt, die Beute gehoert jedem
                dead = self.creatures.list[i]
                out = {"t": "chit", "ok": True, "i": i, "hp": 0, "killed": True, "by_id": 0, "x": round(dead.x, 2), "z": round(dead.z, 2), "seg": seg_ij(self.key)}
                out["loot"] = self.drop_loot(i, dead.x, dead.z)
                self.send_near(dead.x, dead.z, out)
                self.announce_all(i)
            elif kind == "cburn":   # T325: Nachbrennen wie ein Treffer melden
                cr = self.creatures.list[i]
                dead = cr.state == "dead"
                out = {"t": "chit", "ok": True, "i": i, "hp": cr.hp, "killed": dead, "by_id": pid, "x": round(cr.x, 2), "z": round(cr.z, 2), "seg": seg_ij(self.key)}
                if dead:
                    self.drop_loot_all(i, {"x": cr.x, "z": cr.z, "hitters": sorted(cr.hitters, key=str)}, out)
                self.send_near(cr.x, cr.z, out)
                if dead:
                    self.announce_all(i)
                self.w.dirty = True
            elif kind == "cblock" and tgt is not None:
                self.w.vote_log("SCHILD %s blockt Kreatur %d (kein Schaden)" % (tgt.name, i))
        if entries:
            for c in here:
                mine = [e for e in entries if math.hypot(c.pos["x"] - e[1], c.pos["z"] - e[2]) <= self.NEAR_R]
                if mine:
                    c.send({"t": "creatures", "list": mine, "seg": seg_ij(self.key)})

    def ponies_tick(self):
        now = time.monotonic()
        if self.ponies is None:
            return
        dt = min(now - self.pony_last, 0.5)
        if dt < CREATURE_TICK_S:
            return
        self.pony_last = now
        here = [c for c in self.clients() if c.pos is not None]
        if not here:
            return
        players = [{"id": c.id, "x": c.pos["x"], "z": c.pos["z"], "speed": c.pos.get("speed", 0.0)} for c in here]
        t0 = time.perf_counter()
        entries = self.ponies.tick(dt * SIM_SPEED, players)
        self.cpu_s += time.perf_counter() - t0
        self.ticks += 1
        if entries:
            for c in here:
                mine = [e for e in entries if math.hypot(c.pos["x"] - e[1], c.pos["z"] - e[2]) <= self.NEAR_R]
                if mine:
                    c.send({"t": "ponies", "list": mine, "seg": seg_ij(self.key)})
        if self.ponies.changed and now - self.pony_saved >= PONY_SAVE_S:   # Herden im Hub-Stand (T134): Zutraulichkeit, Futter, Stellen
            self.pony_saved = now
            self.ponies.changed = False
            self.write()
            self.w.schedule_save()


class HubWorld:
    def __init__(self, base: stage1.World, mods):
        self.base = base
        self.mods = mods
        self.name = base.name
        self.lock = threading.RLock()
        self.clients = {}        # id -> Client
        self.next_id = 1
        self.mail_t = {}         # T485: Erbauer-Kennung -> Zeit des letzten angenommenen Briefs
        self.letters = None      # T500: Erbauer-Kennung -> offene Briefe [{id, by, name, text}]; bleiben, bis der Client den Empfang bestaetigt
        self.state = None        # Spielstand-Dict, None = noch keine Welt
        self.clock_ref = time.monotonic()
        self.save_timer = None
        self.dirty = False
        self.lease_failures = 0   # T118: Fehlschlaege beim Halten der Sperre in Folge
        self.blocked = False      # ab 3 Fehlschlaegen: keine neuen Joins
        self.n_in = 0            # T135: Nachrichten ein/aus seit dem letzten STAT-Eintrag im Log
        self.n_out = 0
        self.stat_t = time.monotonic()
        self.group_segment = [0, 0]   # T174 Etappe 3: Segment der Gruppe (nur zur Anzeige im Log)
        self.segs = {}           # T188a: key "i_j" -> Seg (angelegt beim ersten Betreten oder aus dem Stand)
        self.trades = set()      # T420: id() der offenen Handelssitzungen
        self.trade_list = {}
        self.vote = None         # T146: offene Weltregie-Abstimmung (hoechstens eine je Welt)
        self.pending = []        # T118: seit dem letzten Schreiben bestaetigte Modul-Operationen (fuer das erneute Anwenden nach einem Konflikt)
        self.save_failures = 0
        self.save_too_big = False   # T232: Stand ueber SAVE_MAX (Meldung nur einmal)
        self.file_hash = None    # Hash von save.json beim letzten Lesen/Schreiben durch den Hub (T114)
        self.lease_token = secrets.token_hex(16)
        self.has_lease = False
        self.deleted = False     # T404: Welt wurde auf dem Hub geloescht - kein Speichern, keine Sperre, kein Beitritt mehr
        self.access = None       # T350: angelegte Welt: {"salt", "hash"} (PBKDF2); None = Passwort aus der .env (base.password)
        self.load_from_disk(initial=True)
        self.clock_ref = time.monotonic()
        self.hour0 = float(self.state.get("hour", 9.0)) if self.state else 9.0
        self.day0 = int(self.state.get("day", 0)) if self.state else 0

    def check_pw(self, given):
        """T350: Passwort pruefen, Welt aus der .env (Klartext dort) oder auf dem Hub angelegt (Salz + Hash)."""
        given = str(given)
        if self.access is not None:
            return hmac.compare_digest(pw_hash(given, bytes.fromhex(self.access["salt"])), self.access["hash"])
        return hmac.compare_digest(given.encode(), self.base.password.encode())

    # --- Datei und Sperre (T114: eine Wahrheit je Welt) ---
    @staticmethod
    def sha(data):
        return hashlib.sha256(data).hexdigest()

    def load_from_disk(self, initial=False):
        """Liest save.json neu. True, wenn sich der Stand gegenueber dem zuletzt bekannten geaendert hat."""
        sp = self.base.save_path
        try:
            data = sp.read_bytes()
        except OSError:
            return False
        h = self.sha(data)
        if h == self.file_hash:
            return False
        try:
            state = json.loads(data)
            state["builder"]["pieces"]
            state["builder"]["next_uid"]
        except (ValueError, KeyError, TypeError):
            sys.stderr.write("%s WARNUNG %s: save.json unlesbar - Hub-Stand bleibt, Datei wird NICHT ueberschrieben\n" % (time.strftime("%H:%M:%S"), self.name))
            sys.stderr.flush()
            return False
        self.state = state
        self.file_hash = h
        if self.letters is None:   # T500: nur beim ersten Lesen; spaeter gilt der Speicher (ein fremder Schreibzugriff verliert keinen Brief)
            self.letters = clean_letters(state.get("mail"))
        self.dirty = False
        for sg in self.segs.values():   # T188a: Module kommen aus dem neuen Stand, laufende Simulationen bleiben
            sg.load()
        self.hour0 = float(state.get("hour", 9.0))
        self.day0 = int(state.get("day", 0))
        self.clock_ref = time.monotonic()
        return True

    def ensure_lease(self):
        """Haelt die Stufe-1-Sperre. Die EIGENE Sperre erkennt der Hub am Token (T119), nicht am Namen: ein zweiter Hub auf denselben Daten
        oder ein Stufe-1-Spieler mit dem Namen "Hub" nimmt sie nicht weg und bekommt sie nicht. Fremde, aktive Sperre bleibt unberuehrt."""
        if self.deleted:
            return False
        with self.base.xlock():
            cur = self.base._read_lease()
            if cur and cur.get("token") != self.lease_token:
                self.has_lease = False
                return False
            self.base.lease = {"name": "Hub", "owner": "hub", "token": self.lease_token, "expires": time.time() + LEASE_TTL_S}
            self.base._write_lease()
            self.has_lease = True
            return True

    def release_lease(self):
        with self.base.xlock():
            cur = self.base._read_lease()
            if cur and cur.get("token") == self.lease_token:
                self.base.lease = None
                self.base._write_lease()
            self.has_lease = False

    # --- Operationen auf den Modulen (T117), einzige Stelle der Pruefungen; auch fuer das erneute Anwenden nach einem Konflikt (T118) ---
    def apply_op(self, by, by_id, msg, replay=False, key=HOME):
        """Prueft und fuehrt eine Modul-Operation im Segment `key` aus (T188a). {ok, reason, events, uid}. Ohne ok ist nichts veraendert.
        replay=True: Wiederholung nach einem Konflikt; fehlt das Ziel von remove/set, gilt das als erledigt."""
        mods = self.mods
        sg = self.seg(key)
        bld = sg.builder
        pieces = sg.pieces()
        op = msg.get("op")
        rid = msg.get("rid")

        def refuse(reason):
            return {"ok": False, "reason": reason, "events": []}

        def fields_of(m, mod):
            out = {}
            if "open" in m:
                if not isinstance(m["open"], bool):
                    raise ValueError("open muss true/false sein")
                if not mod["leaf"]:
                    raise ValueError("%s hat kein Tuerblatt (open)" % m.get("id", "Modul"))
                out["open"] = m["open"]
            for k in ("wax", "honey"):
                if k in m:
                    v = m[k]
                    if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v or not (0.0 <= v <= FIELD_MAX):
                        raise ValueError("%s muss eine Zahl 0..%d sein" % (k, int(FIELD_MAX)))
                    if not mod["produces"]:
                        raise ValueError("Modul hat kein %s" % k)
                    out[k] = float(v)
            return out

        def pos_of(m):
            pos = m["pos"]
            if not isinstance(pos, list) or len(pos) != 3:
                raise ValueError("pos braucht 3 Zahlen")
            return [num(v, -1e5, 1e5) for v in pos]

        def cell_of(m, mod, pos, rot):
            if "cell" not in m:   # T120: aeltere Clients schicken keinen Schluessel - der Hub rechnet ihn selbst (nur FEHLEND wird ersetzt)
                return cell_key(mod["place"], pos, rot)
            cell = m["cell"]
            if not isinstance(cell, str) or not CELL_RE.match(cell):
                raise ValueError("cell ist ungueltig (Zellschluessel: Kleinbuchstaben, Ziffern, _ . : | -, hoechstens 64 Zeichen)")
            return cell

        try:
            if op == "place":
                mid = str(msg["id"])
                mod = mods.get(mid)
                if mod is None or mod["vehicle"]:
                    return refuse("Unbekanntes Modul")
                pos = pos_of(msg)
                rot = int(msg.get("rot", 0))
                if not 0 <= rot <= 3:
                    raise ValueError("rot 0..3")
                cell = cell_of(msg, mod, pos, rot)
                extra = fields_of(msg, mod)
                if any(p.get("cell") == cell for p in pieces):
                    return refuse("Zelle ist schon belegt")
                piece = {"uid": 0, "seg": key, "id": mid, "pos": pos, "rot": rot, "cell": cell, "by": by, **extra}   # T213: Segment im Datensatz
                if float(mod.get("burns", 0) or 0) > 0:   # T353: Lagerfeuer brennt ab jetzt `burns` s (Unix-Zeit, ueberdauert einen Hub-Neustart)
                    piece["burn_end"] = round(time.time() + float(mod["burns"]), 1)
                if mod["needs"] == "wall_below" and not wall_below(mods, piece, pieces):
                    return refuse("Statik: %s braucht Waende darunter" % mid)
                piece["uid"] = bld["next_uid"]
                bld["next_uid"] = piece["uid"] + 1
                pieces.append(piece)
                return {"ok": True, "uid": piece["uid"], "events": [{"t": "module", "ok": True, "op": "place", "rid": rid, "piece": piece, "by": by, "by_id": by_id}]}
            if op == "replace":
                old = sg.piece(int(msg["uid"]))
                if old is None:
                    return refuse("Das zu ersetzende Modul gibt es nicht (mehr)")
                if old.get("by", "") and old["by"] != by:
                    return refuse("Fremdes Modul von %s - nur der Erbauer darf es ersetzen" % display(old["by"]))
                mid = str(msg["id"])
                mod = mods.get(mid)
                if mod is None or mod["vehicle"]:
                    return refuse("Unbekanntes Modul")
                if old["id"] not in mod["replaces"]:
                    return refuse("%s ersetzt kein %s" % (mid, old["id"]))
                cell = cell_of(msg, mod, old["pos"], old["rot"])
                extra = fields_of(msg, mod)
                if any(p.get("cell") == cell and p is not old for p in pieces):
                    return refuse("Zelle ist schon belegt")
                new = {"uid": 0, "seg": key, "id": mid, "pos": old["pos"], "rot": old["rot"], "cell": cell, "by": by, **extra}
                if mid in ("door", "doorleaf", "archwindow", "window"):   # T194: auch das einfache Fenster   # T179: Rahmen in der Art der ersetzten Wand; das Tuerblatt erbt sie vom Rahmen. T180: Rundbogen-Fenster in der Turmwand
                    frame = old["id"] if old["id"] in ("stonewall", "timberwall", "towerwall") else (old.get("frame", "") if old["id"] in ("door", "doorleaf", "archwindow", "window") else "")
                    if frame:
                        new["frame"] = frame
                rest = [p for p in pieces if p is not old]
                if mod["needs"] == "wall_below" and not wall_below(mods, new, rest):
                    return refuse("Statik: %s braucht Waende darunter" % mid)
                for p in rest + [new]:   # Statik danach: keine Decke darf ihre Wand verlieren
                    pm = mods.get(p["id"])
                    if pm and pm["needs"] == "wall_below" and not wall_below(mods, p, [q for q in rest + [new] if q is not p]):
                        return refuse("Statik: eine Decke verliert ihre Wand")
                new["uid"] = bld["next_uid"]
                bld["next_uid"] = new["uid"] + 1
                pieces.remove(old)
                pieces.append(new)
                return {"ok": True, "uid": new["uid"], "events": [{"t": "module", "ok": True, "op": "replace", "rid": rid, "uid": old["uid"], "piece": new, "by": by, "by_id": by_id,
                                                      "old_id": old["id"], "old_community": not old.get("by", "")}]}   # T213: Bestand des Absenders ausserhalb des Segments
            if op == "move":   # T141: Verschieben ist EINE Operation (gleiche uid, Erbauer und Zustand), nicht remove + place
                p = sg.piece(int(msg["uid"]))
                if p is None:
                    return {"ok": True, "events": []} if replay else refuse("Modul gibt es nicht (mehr)")
                owner = p.get("by", "")
                if owner and owner != by:
                    return refuse("Fremdes Modul von %s - nur der Erbauer darf es verschieben" % display(owner))
                mod = mods.get(p["id"])
                if mod is None:
                    return refuse("Unbekanntes Modul")
                if mod["vehicle"]:
                    return refuse("Fahrzeuge lassen sich nicht verschieben")
                pos = pos_of(msg)
                rot = int(msg.get("rot", p["rot"]))
                if not 0 <= rot <= 3:
                    raise ValueError("rot 0..3")
                cell = cell_of(msg, mod, pos, rot)
                if any(q.get("cell") == cell and q is not p for q in pieces):
                    return refuse("Zelle ist schon belegt")
                moved = dict(p, pos=pos, rot=rot, cell=cell)
                rest = [q for q in pieces if q is not p]

                def broken(lst):   # uids der Decken ohne Wand darunter
                    out = set()
                    for q in lst:
                        qm = mods.get(q["id"])
                        if qm and qm["needs"] == "wall_below" and not wall_below(mods, q, [o for o in lst if o is not q]):
                            out.add(q["uid"])
                    return out
                if mod["needs"] == "wall_below" and not wall_below(mods, moved, rest):
                    return refuse("Statik: %s braucht Waende darunter" % p["id"])
                new_broken = broken(rest + [moved]) - broken(pieces)   # nur, was DURCH das Verschieben ins Schweben kommt
                if new_broken:
                    return refuse("Statik: Die Decke darueber verliert ihre Wand")
                p["pos"], p["rot"], p["cell"] = pos, rot, cell   # Felder wie open, wax, honey, by bleiben
                return {"ok": True, "events": [{"t": "module", "ok": True, "op": "move", "rid": rid, "uid": p["uid"], "piece": p, "by": by, "by_id": by_id}]}
            if op == "remove":
                p = sg.piece(int(msg["uid"]))
                if p is None:
                    return {"ok": True, "events": []} if replay else refuse("Modul gibt es nicht (mehr)")
                owner = p.get("by", "")
                if owner and owner != by:
                    return refuse("Fremdes Modul von %s - nur der Erbauer darf es abreissen" % display(owner))
                pieces.remove(p)
                return {"ok": True, "events": [{"t": "module", "ok": True, "op": "remove", "rid": rid, "uid": p["uid"], "id": p["id"], "by": by, "by_id": by_id, "community": not owner}]}
            if op == "set":
                p = sg.piece(int(msg["uid"]))
                if p is None:
                    return {"ok": True, "events": []} if replay else refuse("Modul gibt es nicht (mehr)")
                mod = mods.get(p["id"])
                if mod is None:
                    return refuse("Unbekanntes Modul")
                changed = fields_of(msg, mod)
                if not changed:
                    return refuse("Nichts zu aendern (open, wax oder honey)")
                p.update(changed)
                return {"ok": True, "events": [{"t": "module", "ok": True, "op": "set", "rid": rid, "uid": p["uid"], "set": changed, "by": by, "by_id": by_id}]}
            raise ValueError("op muss place, replace, move, remove oder set sein")
        except (ValueError, KeyError, TypeError) as e:
            return refuse("Ungueltig: %s" % (e.args[0] if e.args else type(e).__name__))

    def replay_pending(self):
        """Nach dem Neuladen von save.json: die seit dem letzten Schreiben bestaetigten Operationen mit denselben Pruefungen erneut anwenden.
        Gibt die Liste der gescheiterten Operationen [(op, reason)] zurueck; die erfolgreichen bleiben vorgemerkt, bis geschrieben ist."""
        ops, self.pending = self.pending, []
        failed = []
        # T125: Beim erneuten Anwenden vergibt place/replace NEUE uids (der Stand auf der Platte hat einen anderen Zaehler). Folgeoperationen auf die alte uid
        # muessen auf die neue zeigen, sonst treffen remove/set ins Leere oder auf ein fremdes Modul mit derselben Nummer.
        # T213: Schluessel ist (Segment, uid) - uids sind je Segment vergeben, uid 3 in 0_0 und uid 3 in 1_0 sind verschiedene Module.
        idmap = {}      # (seg, alte uid) -> neue uid
        dead = set()    # (seg, alte uid) von Modulen, die den Konflikt nicht ueberlebt haben (der Erbauer hat den Rueckzug bekommen)
        for op in ops:
            msg = dict(op["msg"])
            kind = msg.get("op")
            key = op.get("seg", HOME)
            if kind in ("remove", "set", "replace", "move") and "uid" in msg:
                try:
                    u = (key, int(msg["uid"]))
                except (TypeError, ValueError):
                    u = None
                if u in dead:
                    continue   # Ziel ist beim Konflikt verloren gegangen: nichts mehr zu tun (und nie ein fremdes Modul mit derselben Nummer treffen)
                if u in idmap:
                    msg["uid"] = idmap[u]
            r = self.apply_op(op["by"], op["by_id"], msg, replay=True, key=key)
            old_uid = op.get("uid")
            if r["ok"]:
                new_uid = r.get("uid", old_uid)
                if kind in ("place", "replace") and old_uid is not None and new_uid is not None and new_uid != old_uid:
                    idmap[(key, old_uid)] = new_uid
                self.pending.append(dict(op, msg=msg, uid=new_uid))   # abgebildete Nachricht merken: ein zweiter Konflikt arbeitet mit den neuen uids weiter
            else:
                if kind in ("place", "replace") and old_uid is not None:
                    dead.add((key, old_uid))
                failed.append((op, r["reason"]))
        return failed

    # --- Spielzeit ---
    def game_time(self):
        total = self.day0 * 24.0 + self.hour0 + (time.monotonic() - self.clock_ref) * HOURS_PER_SECOND
        return {"day": int(total // 24), "hour": round(total % 24.0, 4)}

    # --- Weltregie (T146): Zeit, Jahreszeit, Wetter nur mit Zustimmung aller Spieler ---
    @staticmethod
    def parse_world_request(msg):
        what = msg.get("what")
        if what in ("time", "season"):
            day = int(num(msg.get("day"), 0, 1e6))
            hour = num(msg.get("hour"), 0, 23.999)
            req = {"what": what, "day": day, "hour": round(hour, 4)}
            if what == "season":
                i = int(num(msg.get("i"), 0, 3))
                req["i"] = i
                req["text"] = "die Jahreszeit auf %s setzen" % SEASON_NAMES[i]
            else:
                req["text"] = "die Zeit auf %02d:%02d setzen" % (int(hour), int((hour - int(hour)) * 60))
            return req
        if what == "weather":
            kind = msg.get("kind")
            if kind not in WEATHER_NAMES:
                raise ValueError("Unbekanntes Wetter")
            return {"what": "weather", "kind": kind, "text": "das Wetter auf %s setzen" % WEATHER_NAMES[kind]}
        raise ValueError("Unbekannte Weltregie")

    def vote_log(self, text):
        sys.stderr.write("%s %s: WELTREGIE %s\n" % (time.strftime("%H:%M:%S"), self.name, text))
        sys.stderr.flush()

    def world_request(self, c, msg):
        try:
            req = self.parse_world_request(msg)
        except (ValueError, KeyError, TypeError) as e:
            c.send({"t": "world_result", "ok": False, "reason": str(e)})
            return
        with self.lock:
            if self.vote is not None:
                c.send({"t": "world_result", "ok": False, "reason": "Es laeuft schon eine Abstimmung"})
                self.vote_log("%s beantragt %s: abgelehnt, es laeuft schon eine Abstimmung" % (c.name, req["text"]))
                return
            others = [o for o in self.clients.values() if o is not c]
            if not others:   # allein verbunden: sofort, keine Rueckfrage an sich selbst
                self.vote_log("%s setzt allein %s" % (c.name, req["text"]))
                self.apply_world(c.name, req)
                c.send({"t": "world_result", "ok": True, "text": req["text"]})
                return
            self.vote = {"vid": secrets.token_hex(4), "req": req, "by": c, "names": {o.id: o.name for o in others},
                         "yes": set(), "deadline": time.monotonic() + VOTE_S}
            v = self.vote
            self.vote_log("%s beantragt %s; gefragt: %s" % (c.name, req["text"], ", ".join(o.name for o in others)))
            c.send({"t": "world_wait", "vid": v["vid"], "text": req["text"], "secs": VOTE_S})
            for o in others:
                o.send({"t": "world_vote", "vid": v["vid"], "by": c.name, "text": req["text"], "secs": VOTE_S})

    def world_answer(self, c, msg):
        with self.lock:
            v = self.vote
            if v is None or msg.get("vid") != v["vid"] or c.id not in v["names"]:
                return
            if not msg.get("yes"):
                self.vote_log("%s lehnt ab (%s)" % (c.name, v["req"]["text"]))
                self.end_vote(False, "%s hat abgelehnt" % c.name)
                return
            v["yes"].add(c.id)
            self.vote_log("%s stimmt zu (%s)" % (c.name, v["req"]["text"]))
            self.check_vote()

    def check_vote(self):
        v = self.vote
        if v is not None and set(v["names"]) <= v["yes"]:
            self.end_vote(True, "")

    def end_vote(self, ok, reason):
        v, self.vote = self.vote, None
        if v is None:
            return
        if ok:
            self.vote_log("angenommen: %s (Antrag von %s)" % (v["req"]["text"], v["by"].name))
            self.apply_world(v["by"].name, v["req"])
        else:
            self.vote_log("abgelehnt: %s (%s)" % (v["req"]["text"], reason))
        self.broadcast({"t": "world_result", "vid": v["vid"], "ok": ok, "reason": reason, "text": v["req"]["text"], "by": v["by"].name})

    # --- T420: Handel. Das Inventar bleibt lokal (Entscheidung "Inventar lokal"): der Hub ist Makler. Jede Seite legt ihr Angebot beim Bestaetigen in ein Pfand (Client-Seite,
    # aus dem Inventar genommen); erst wenn BEIDE auf demselben Angebotsstand (rev) bestaetigt haben, bucht der Hub um (trade_done an beide, in einem Schritt). Jeder Abbruch
    # (Esc, Entfernung > 4 m, Verbindung weg, Zeit) beendet die Sitzung ohne trade_done: beide Seiten geben ihr Pfand zurueck. ---
    def trade_of(self, c):
        return getattr(c, "trade", None)

    def trade_end(self, tr, reason, done=False):
        for p in (tr["a"], tr["b"]):
            if getattr(p, "trade", None) is tr:
                p.trade = None
            p.send({"t": "trade_end", "ok": bool(done), "reason": reason})
        self.trades.discard(id(tr))

    def trade_state_msg(self, tr):
        return {"t": "trade_state", "rev": tr["rev"], "offers": {str(i): ({"item": o[0], "n": o[1]} if o else None) for i, o in tr["offer"].items()}, "ok": sorted(tr["ok"])}

    def trade_push(self, tr):
        m = self.trade_state_msg(tr)
        tr["a"].send(m)
        tr["b"].send(m)

    def trade_req(self, c, msg):
        with self.lock:
            to = msg.get("to")
            o = self.clients.get(to) if isinstance(to, int) and not isinstance(to, bool) else None
            def no(reason):
                c.send({"t": "trade_end", "ok": False, "reason": reason})
            if o is None or o is c:
                return no("Spieler nicht gefunden")
            if self.trade_of(c) is not None or self.trade_of(o) is not None:
                return no("Beschaeftigt - bereits im Handel")
            if c.pos is None or o.pos is None or o.seg != c.seg or math.dist((c.pos["x"], c.pos["y"], c.pos["z"]), (o.pos["x"], o.pos["y"], o.pos["z"])) > TRADE["reach_m"]:
                return no("Zu weit weg (hoechstens %d m)" % TRADE["reach_m"])
            tr = {"a": c, "b": o, "state": "ask", "deadline": time.monotonic() + TRADE["ask_s"], "rev": 0, "offer": {c.id: None, o.id: None}, "ok": set()}
            c.trade = tr
            o.trade = tr
            self.trades.add(id(tr))
            self.trade_list[id(tr)] = tr
            o.send({"t": "trade_ask", "from": c.id, "name": c.name, "secs": TRADE["ask_s"]})
            c.send({"t": "trade_wait", "to": o.id, "name": o.name, "secs": TRADE["ask_s"]})

    def trade_answer(self, c, msg):
        with self.lock:
            tr = self.trade_of(c)
            if tr is None or tr["state"] != "ask" or tr["b"] is not c:
                return
            if not msg.get("yes"):
                return self.trade_end(tr, "%s lehnt ab" % c.name)
            tr["state"] = "open"
            for p, q in ((tr["a"], tr["b"]), (tr["b"], tr["a"])):
                p.send({"t": "trade_open", "with": q.id, "name": q.name})
            self.trade_push(tr)

    def trade_offer(self, c, msg):
        with self.lock:
            tr = self.trade_of(c)
            if tr is None or tr["state"] != "open":
                return
            item, n = msg.get("item"), msg.get("n")
            if n == 0 and item in (None, ""):
                tr["offer"][c.id] = None
            elif (isinstance(item, str) and item in TRADE_ITEMS and isinstance(n, int) and not isinstance(n, bool) and 1 <= n <= TRADE["max_n"]):
                tr["offer"][c.id] = (item, n)
            else:
                c.send({"t": "trade_nak", "reason": "Das laesst sich nicht tauschen"})   # Werkzeug, Kleidung, Fundstuecke, Muell
                return
            tr["rev"] += 1
            tr["ok"].clear()
            self.trade_push(tr)

    def trade_confirm(self, c, msg):
        """Bestaetigung auf dem Angebotsstand rev; `can`: der Client hat sein Pfand genommen und hat Platz fuer die Gegenware."""
        with self.lock:
            tr = self.trade_of(c)
            if tr is None or tr["state"] != "open":
                return
            mine = tr["offer"][c.id]
            other = tr["offer"][(tr["b"] if tr["a"] is c else tr["a"]).id]
            if msg.get("rev") != tr["rev"] or not msg.get("can") or mine is None or other is None or msg.get("item") != mine[0] or msg.get("n") != mine[1]:
                c.send({"t": "trade_nak", "reason": "Tausch abgebrochen: Bestand stimmt nicht" if not msg.get("can") else "Angebot hat sich geaendert"})
                self.trade_push(tr)   # der Client sieht den neuen Stand und gibt sein Pfand zurueck
                return
            tr["ok"].add(c.id)
            if len(tr["ok"]) < 2:
                self.trade_push(tr)
                return
            a, b = tr["a"], tr["b"]
            oa, ob = tr["offer"][a.id], tr["offer"][b.id]
            a.send({"t": "trade_done", "give": {"item": oa[0], "n": oa[1]}, "get": {"item": ob[0], "n": ob[1]}, "with": b.name})
            b.send({"t": "trade_done", "give": {"item": ob[0], "n": ob[1]}, "get": {"item": oa[0], "n": oa[1]}, "with": a.name})
            self.trade_end(tr, "Getauscht", done=True)
            self.vote_log("HANDEL %s %dx %s <-> %s %dx %s" % (a.name, oa[1], oa[0], b.name, ob[1], ob[0]))

    def trade_cancel(self, c, msg=None):
        with self.lock:
            tr = self.trade_of(c)
            if tr is not None:
                self.trade_end(tr, "%s hat abgebrochen" % c.name)

    def trade_drop(self, c):
        tr = self.trade_of(c)
        if tr is not None:
            other = tr["b"] if tr["a"] is c else tr["a"]
            c.trade = None
            if getattr(other, "trade", None) is tr:
                other.trade = None
                other.send({"t": "trade_end", "ok": False, "reason": "%s hat die Verbindung verloren" % c.name})
            self.trades.discard(id(tr))
            self.trade_list.pop(id(tr), None)

    def trade_tick(self):
        now = time.monotonic()
        for k in list(self.trade_list):
            tr = self.trade_list.get(k)
            if tr is None or id(tr) not in self.trades:
                self.trade_list.pop(k, None)
                continue
            a, b = tr["a"], tr["b"]
            if tr["state"] == "ask" and now >= tr["deadline"]:
                self.trade_end(tr, "keine Antwort von %s" % b.name)
            elif a.pos is None or b.pos is None or a.seg != b.seg or math.dist((a.pos["x"], a.pos["y"], a.pos["z"]), (b.pos["x"], b.pos["y"], b.pos["z"])) > TRADE["reach_m"]:
                self.trade_end(tr, "Zu weit auseinander (mehr als %d m)" % TRADE["reach_m"])
            if id(tr) not in self.trades:
                self.trade_list.pop(k, None)

    def vote_tick(self):
        v = self.vote
        if v is None:
            return
        if time.monotonic() >= v["deadline"]:
            silent = [n for i, n in v["names"].items() if i not in v["yes"]]
            self.end_vote(False, "keine Antwort von %s" % ", ".join(silent))

    def vote_drop(self, c):
        """Ein Spieler geht: Antragsteller weg -> Antrag verfaellt; sonst zaehlt er nicht mehr mit."""
        v = self.vote
        if v is None:
            return
        if v["by"] is c:
            self.vote = None
            self.vote_log("Antragsteller %s ging, Antrag verfaellt" % c.name)
            self.broadcast({"t": "world_result", "vid": v["vid"], "ok": False, "reason": "Antragsteller ging", "text": v["req"]["text"], "by": c.name})
            return
        v["names"].pop(c.id, None)
        v["yes"].discard(c.id)
        if not v["names"]:
            self.end_vote(False, "alle anderen Spieler gingen")
        else:
            self.check_vote()

    def apply_world(self, who, req):
        if req["what"] in ("time", "season"):
            self.day0, self.hour0, self.clock_ref = req["day"], req["hour"], time.monotonic()
            self.broadcast({"t": "time", **self.game_time()})
            self.schedule_save()
        self.broadcast({"t": "world_set", "what": req["what"], "kind": req.get("kind"), "i": req.get("i"), "by": who, "text": req["text"]})

    # --- Module (Heimat; T188a: je Segment ueber seg(key)) ---
    def pieces(self):
        return self.state["builder"]["pieces"]

    def piece(self, uid):
        return self.seg(HOME).piece(uid)

    # --- T188a: Segmente ---
    def seg(self, key):
        sg = self.segs.get(key)
        if sg is None:
            sg = Seg(self, key)
            self.segs[key] = sg
        return sg

    def seg_of(self, c):
        return self.seg(c.seg)

    def lights(self):
        """T323: alle Leuchttuerme der Welt als [seg_i, seg_j, x, y, z] - ueber alle Segmente, ohne eines anzulegen."""
        st = self.state or {}
        src = {HOME: (st.get("builder") or {}).get("pieces", [])}
        for key, d in (st.get("hub_segments") or {}).items():
            src[key] = ((d or {}).get("builder") or {}).get("pieces", [])
        out = []
        for key in sorted(src):
            i, j = seg_ij(key)
            out += [[i, j] + [float(v) for v in p["pos"]] for p in src[key] if p.get("id") == "lighthouse"]
        return out

    def mailboxes(self):
        """T500: wer einen Briefkasten stehen hat (irgendein Segment), als [{by, name}] - aus den Modulen, ohne ein Segment anzulegen."""
        st = self.state or {}
        lists = [(st.get("builder") or {}).get("pieces", [])] + [((d or {}).get("builder") or {}).get("pieces", []) for d in (st.get("hub_segments") or {}).values()]
        owners = {p["by"] for ps in lists for p in ps if p.get("id") == "mailbox" and p.get("by")}
        return [{"by": by, "name": display(by)} for by in sorted(owners, key=lambda b: (b.lower(), b))]

    def move_client(self, c, key):
        """Client wechselt in Segment `key`. True, wenn es ein Wechsel war (dann sehen ihn die anderen neu: players mit event seg)."""
        if c.seg == key:
            return False
        old = self.segs.get(c.seg)
        if old is not None and old.ponies is not None:   # wer geht, gibt sein Pony frei
            freed = old.ponies.release_rider(c.id)
            if freed is not None:
                old.broadcast({"t": "pride", "i": freed.i, "rider": 0})
        frm = c.seg
        c.seg = key
        c.pos = None   # alte Ortsangabe gilt im neuen Segment nicht (bis zur naechsten pos)
        self.seg(key)
        self.broadcast({"t": "players", "event": "seg", "player": c.info(), "players": self.roster()})
        self.vote_log("SEGMENT %s: %s -> %s" % (c.name, frm, key))
        return True

    def seg_report(self):
        """T188a: je Segment Module, Kreaturen, Ponys, Beute, Spieler und Speicherbedarf (Bytes im Spielstand)."""
        out = []
        for key in sorted(self.segs):
            sg = self.segs[key]
            out.append({"seg": key, "modules": len(sg.pieces()), "creatures": len(sg.creatures.list) if sg.creatures else 0,
                        "ponies": len(sg.ponies.list) if sg.ponies else 0, "loot": len(sg.loot), "players": len(sg.clients()), "bytes": sg.size_bytes()})
        return out

    def schedule_save(self):
        self.dirty = True
        if self.save_timer is None:
            self.save_timer = threading.Timer(SAVE_DELAY_S, self.save)
            self.save_timer.daemon = True
            self.save_timer.start()

    def save(self):
        with self.lock:
            self.save_timer = None
            if self.deleted or not self.state or not self.dirty:
                return
            try:
                self._save_locked()
                self.save_failures = 0
            except Exception:   # darf den Timer-Thread nicht still beenden: loggen, spaeter wiederholen
                self.save_failures += 1
                sys.stderr.write("%s FEHLER %s: Speichern fehlgeschlagen (%d. Versuch), Stand bleibt im Speicher, neuer Versuch in 5 s\n%s"
                                 % (time.strftime("%H:%M:%S"), self.name, self.save_failures, traceback.format_exc()))
                sys.stderr.flush()
                self.save_timer = threading.Timer(5.0, self.save)
                self.save_timer.daemon = True
                self.save_timer.start()

    def _save_locked(self):
        sp = self.base.save_path
        merged = False
        failed = []
        with self.base.xlock():
            if sp.is_file() and self.sha(sp.read_bytes()) != self.file_hash:
                # Jemand anderes hat save.json veraendert (T114). Nicht ueberschreiben, sondern neu laden und die eigenen,
                # noch nicht geschriebenen Operationen darauf ERNEUT anwenden (T118): bestaetigte Module gehen nicht verloren.
                sys.stderr.write("%s FREMDER SCHREIBZUGRIFF %s: save.json weicht vom zuletzt gelesenen Stand ab - lade neu und wende %d Operation(en) erneut an\n"
                                 % (time.strftime("%H:%M:%S"), self.name, len(self.pending)))
                sys.stderr.flush()
                self.file_hash = None
                keep = self.pending
                if not self.load_from_disk():
                    self.pending = keep
                    raise RuntimeError("save.json ist unlesbar - Hub-Stand bleibt, Datei wird nicht ueberschrieben")
                self.pending = keep
                failed = self.replay_pending()
                merged = True
            gt = self.game_time()
            self.state["hour"], self.state["day"] = gt["hour"], gt["day"]
            for sg in self.segs.values():   # T188a: Herden, Kreaturen (Lebenspunkte), Beute je Segment in den Stand
                sg.write()
            if self.letters or "mail" in self.state:   # T500
                self.state["mail"] = {k: list(v) for k, v in (self.letters or {}).items() if v}
            data = json.dumps(self.state, ensure_ascii=False).encode()
            if len(data) > SAVE_MAX:   # T232: nichts schreiben, die alte Datei bleibt; der Stand bleibt im Speicher
                if not self.save_too_big:
                    sys.stderr.write("%s FEHLER %s: Speichern abgelehnt - Stand %d Bytes > Grenze %d Bytes, save.json bleibt unveraendert\n"
                                     % (time.strftime("%H:%M:%S"), self.name, len(data), SAVE_MAX))
                    sys.stderr.flush()
                self.save_too_big = True
                return
            self.save_too_big = False
            if sp.is_file():
                hist = self.base.dir / "history"
                dst = hist / ("save-%s-%d.json" % (time.strftime("%Y%m%d-%H%M%S"), time.time_ns() % 1000000))
                shutil.copy2(sp, dst)
                stage1.prune_history(hist)
            cur_rev = self.base.rev()
            stage1.atomic_write(sp, data)
            meta = self.base.read_meta()
            meta.update({"zuletzt_von": "Hub", "zuletzt_zeit": int(time.time()), "bytes": len(data), "sha256": self.sha(data)})
            self.base.bump_rev(meta, cur_rev)   # T116: auch Hub-Schreiben erhoeht die Revision
            self.file_hash = self.sha(data)
            self.dirty = False
            self.pending = []
        sys.stderr.write("%s Stand %s gespeichert (%d Module)\n" % (time.strftime("%H:%M:%S"), self.name, len(self.pieces())))
        for r in self.seg_report():   # T188a: Speicherbedarf je Segment
            sys.stderr.write("%s SEGMENT %s %s: %d Module, %d Kreaturen, %d Ponys, %d Beute, %d Spieler, %d Bytes\n" % (
                time.strftime("%H:%M:%S"), self.name, r["seg"], r["modules"], r["creatures"], r["ponies"], r["loot"], r["players"], r["bytes"]))
        sys.stderr.flush()
        if merged:
            for op, reason in failed:   # Kollision mit der fremden Aenderung: an den Erbauer zurueck, Material zurueck (Client nimmt das Modul zurueck)
                sys.stderr.write("%s %s: Operation von %s kollidiert mit der fremden Aenderung: %s\n" % (time.strftime("%H:%M:%S"), self.name, op["by"], reason))
                tgt = self.clients.get(op["by_id"])
                if tgt is not None and op["msg"].get("op") in ("place", "replace") and op.get("uid") is not None:
                    tgt.send({"t": "module", "ok": False, "op": op["msg"]["op"], "rid": op["msg"].get("rid"), "uid": op["uid"], "retracted": True,
                              "seg": seg_ij(op.get("seg", HOME)), "id": op["msg"].get("id"), "reason": "Konflikt mit einer fremden Aenderung: " + reason})   # T213: Rueckzug gilt (Segment, uid)
                elif tgt is not None:
                    tgt.send({"t": "module", "ok": False, "op": op["msg"].get("op"), "rid": op["msg"].get("rid"), "seg": seg_ij(op.get("seg", HOME)),
                              "reason": "Konflikt mit einer fremden Aenderung: " + reason})
            for c in list(self.clients.values()):   # T188a: jeder bekommt den Stand seines Segments
                c.send(self.resync_msg(c.seg))

    # --- Kreaturen (T133) ---
    def is_night(self):
        h = self.game_time()["hour"]
        a = (h - 6.0) / 24.0 * math.tau
        v = [math.cos(a), math.sin(a) + SUN_DAY_SHIFT, SUN_TILT]
        elev = v[1] / math.sqrt(sum(q * q for q in v))
        t = min(max((elev + 0.08) / (0.30 + 0.08), 0.0), 1.0)
        daylight = t * t * (3 - 2 * t)
        u = min(max((daylight - 0.05) / (0.55 - 0.05), 0.0), 1.0)
        return (1.0 - u * u * (3 - 2 * u)) >= 0.5

    def burn_tick(self):
        """T353: Lagerfeuer (Feld burn_end) verloeschen zur Zeit: Modul weg, kein Material zurueck. Je geladenes Segment; die Spieler dort bekommen
        den Abriss mit "burnt" (Asche, keine Erstattung: by_id -1). Wird vom Ticker unter w.lock aufgerufen."""
        now = time.time()
        for sg in list(self.segs.values()):
            pieces = sg.pieces()
            out = [p for p in pieces if "burn_end" in p and float(p["burn_end"]) <= now]
            for p in out:
                pieces.remove(p)
                sg.broadcast({"t": "module", "ok": True, "op": "remove", "uid": p["uid"], "id": p["id"], "by": "", "by_id": -1, "community": True,
                              "burnt": True})
            if out:
                self.schedule_save()

    def creatures_tick(self):
        """Wird vom Ticker (unter w.lock) aufgerufen; 10 Hz. T188a: je Segment, nur wo Spieler sind (sonst ruht es)."""
        if not self.clients:
            return
        night = None
        for key in {c.seg for c in self.clients.values()}:
            sg = self.seg(key)
            if sg.creatures is not None:
                if night is None:
                    night = self.is_night()
                sg.creatures_tick(night)

    def stat_tick(self):
        """T135: alle STAT_S Sekunden eine Zeile mit Nachrichtenrate ein/aus ins Log (nur, wenn Spieler da sind)."""
        now = time.monotonic()
        if now - self.stat_t < STAT_S:
            return
        dt = now - self.stat_t
        if self.clients:
            sys.stderr.write("%s STAT %s: %d Spieler, ein %.0f/s, aus %.0f/s, %d Kreaturen aktiv, Ponys %s\n" % (
                time.strftime("%H:%M:%S"), self.name, len(self.clients), self.n_in / dt, self.n_out / dt,
                sum(1 for sg in self.segs.values() for c in (sg.creatures.list if sg.creatures else []) if c.active), sum(len(sg.ponies.list) for sg in self.segs.values() if sg.ponies)))
            for key in sorted(self.segs):   # T188a: je Segment Spieler, Schritte und Rechenzeit seit dem Start
                sg = self.segs[key]
                sys.stderr.write("%s STAT-SEG %s %s: %d Spieler, %d Schritte, %.1f ms Rechenzeit\n" % (time.strftime("%H:%M:%S"), self.name, key, len(sg.clients()), sg.ticks, sg.cpu_s * 1000.0))
            sys.stderr.flush()
        self.n_in = self.n_out = 0
        self.stat_t = now

    def ponies_tick(self):
        for key in {c.seg for c in self.clients.values()}:   # T188a: nur Segmente mit Spielern
            self.seg(key).ponies_tick()

    def resync_msg(self, key=HOME):
        sg = self.seg(key)
        return {"t": "resync", "seg": seg_ij(key), "modules": sg.pieces(), "next_uid": sg.builder["next_uid"],
                "time": self.game_time(), "players": self.roster(), "seed": self.state["seed"], "gen": self.state["gen"]}

    def broadcast(self, msg, skip=None):
        for c in list(self.clients.values()):
            if c is not skip:
                c.send(msg)

    def roster(self):
        return [c.info() for c in self.clients.values()]


class Client:
    def __init__(self, hub, sock):
        self.hub = hub               # Hub (Dienst), world wird beim join gesetzt
        self.sock = sock
        self.world = None
        self.id = 0
        self.name = ""        # Anzeigename (im Chat, am Schild); bei Dopplung "Name (2)"
        self.by = ""          # stabile Erbauer-Kennung name#kurzid (T117)
        self.color = ""
        self.trade = None            # T420: laufende Handelssitzung
        self.pos = None              # letzte Position (dict), lokal im Segment `seg`
        self.pvp = False             # T477: Einwilligung; nur beide an -> Schaden
        self.pvp_down_until = 0.0    # T477: bewusstlos (greift nicht an)
        self.pvp_safe_until = 0.0    # T477: nimmt keinen Schaden
        self.pvp_next = 0.0          # T477: fruehester naechster eigener Treffer
        self.marks = []              # T367: geteilte Kartenmarkierungen (nur solange verbunden)
        self.smoke_t = -1e9   # T552
        self.seg = HOME              # T188a: Segment, in dem der Spieler gerade ist
        self.pos_sent = True
        self.pos_t = 0.0             # T134: Zeit der letzten Position (Tempo)
        self.out = queue.Queue(maxsize=2000)
        self.alive = True
        self.wt = None               # T232: Schreib-Thread erst nach der Anmeldung (vorher direkt senden: eine Verbindung = ein Thread)

    def info(self):
        return {"id": self.id, "name": self.name, "color": self.color, "by": self.by, "seg": seg_ij(self.seg), "pvp": self.pvp}

    def send(self, msg):
        if self.world is not None:
            self.world.n_out += 1
        if self.wt is None:
            try:
                self.sock.sendall((json.dumps(msg, ensure_ascii=False, separators=(",", ":")) + "\n").encode())
            except OSError:
                self.alive = False
            return
        if self.alive:
            try:
                self.out.put_nowait(msg)
            except queue.Full:
                self.alive = False      # Client liest nicht mehr: trennen
                self.close()

    def start_writer(self):
        self.wt = threading.Thread(target=self.writer, daemon=True)
        self.wt.start()

    def close(self):
        self.alive = False
        try:
            self.sock.shutdown(2)
        except OSError:
            pass

    def writer(self):
        while True:
            msg = self.out.get()
            if msg is None:
                return
            try:
                self.sock.sendall((json.dumps(msg, ensure_ascii=False, separators=(",", ":")) + "\n").encode())
            except OSError:
                self.alive = False
                return


class Handler(socketserver.StreamRequestHandler):
    hub = None   # gesetzt von main()

    def handle(self):
        c = Client(self.hub, self.request)
        self.request.setsockopt(__import__("socket").IPPROTO_TCP, __import__("socket").TCP_NODELAY, 1)
        self.request.settimeout(LOGIN_S)   # T232: Anmeldefenster (bisher 60 s); nach dem Beitritt IDLE_S
        try:
            self.loop(c)
        except (OSError, ValueError, OverflowError):
            pass
        finally:
            self.leave(c)
            c.out.put(None)
            c.alive = False

    def loop(self, c):
        # T123/T443: Token-Eimer je Client (RATE_PER_S Nachrichten/s, Spitze RATE_BURST). Ist er leer, wird GEDROSSELT statt getrennt: Positionen werden verworfen (die
        # naechste kommt in 100 ms), alle anderen Nachrichten warten kurz auf einen Token (der Thread liest dann langsamer = Rueckstau beim Sender, der Hub rechnet nicht mehr).
        # Getrennt wird erst bei anhaltendem Missbrauch (mehr als ABUSE_PER_S im Schnitt ueber ABUSE_WINDOW_S) - mit Meldung und den Nachrichtenarten im Log.
        tokens = float(RATE_BURST)
        last = time.monotonic()
        counts = {}                 # Nachrichtenart -> Anzahl in der laufenden Sekunde (T443: Nachweis, WAS den Eimer leert)
        recent = []                 # je abgeschlossene Sekunde: (Ende, Gesamtzahl, counts)
        sec_start = last
        sec_total = 0
        throttle_logged = 0.0
        while c.alive:
            line = self.rfile.readline(MAX_LINE + 1)
            if not line:
                return
            now = time.monotonic()
            m = MSG_T.search(line[:80])
            kind = m.group(1).decode("ascii", "replace") if m else "?"
            if now - sec_start >= 1.0:
                recent.append((now, sec_total, counts))
                recent = [r for r in recent if now - r[0] <= ABUSE_WINDOW_S + 0.5]   # nur die letzten ~10 s zaehlen (Pausen verduennen: eine kurze Spitze trennt nie)
                counts, sec_total, sec_start = {}, 0, now
                if sum(r[1] for r in recent) > ABUSE_PER_S * ABUSE_WINDOW_S:
                    agg = {}
                    for _t, _n, cn in recent:
                        for k2, v2 in cn.items():
                            agg[k2] = agg.get(k2, 0) + v2
                    top = ", ".join("%s %d" % (k2, v2) for k2, v2 in sorted(agg.items(), key=lambda kv: -kv[1])[:6])
                    sys.stderr.write("%s %s: %s zu schnell (im Schnitt > %d Nachrichten/s ueber %d s), getrennt - Arten: %s\n" % (time.strftime("%H:%M:%S"), c.world.name if c.world else "-", c.name or "?", ABUSE_PER_S, ABUSE_WINDOW_S, top))
                    sys.stderr.flush()
                    self.reject(c, "Zu viele Nachrichten (anhaltend ueber %d/s, vor allem %s) - getrennt. Verbinde neu." % (ABUSE_PER_S, top.split(",")[0].split(" ")[0]))
                    return
            counts[kind] = counts.get(kind, 0) + 1
            sec_total += 1
            tokens = min(float(RATE_BURST), tokens + (now - last) * RATE_PER_S)
            last = now
            if tokens < 1.0:
                if now - throttle_logged > THROTTLE_LOG_S:
                    throttle_logged = now
                    sys.stderr.write("%s %s: %s gedrosselt (Eimer leer) - Arten dieser Sekunde: %s\n" % (time.strftime("%H:%M:%S"), c.world.name if c.world else "-", c.name or "?",
                                     ", ".join("%s %d" % kv for kv in sorted(counts.items(), key=lambda kv: -kv[1])[:6])))
                    sys.stderr.flush()
                if kind == "pos":
                    continue          # Position verwerfen: die naechste ersetzt sie
                time.sleep(max((1.0 - tokens) / RATE_PER_S, 0.0))   # alles andere kurz puffern (Rueckstau auf der Leitung)
                now = time.monotonic()
                tokens = min(float(RATE_BURST), tokens + (now - last) * RATE_PER_S)
                last = now
            tokens = max(tokens - 1.0, 0.0)
            if c.world is not None:
                c.world.n_in += 1
            if len(line) > MAX_LINE:
                c.send({"t": "error", "reason": "Zeile zu lang"})
                return
            try:
                msg = parse_line(line)
                if not isinstance(msg, dict):
                    raise ValueError
            except ValueError:
                c.send({"t": "error", "reason": "Kein JSON-Objekt"})
                continue
            t = msg.get("t")
            if c.world is None:
                if t == "worlds":   # T350: Auswahlliste (nur Namen und Spielerzahl, nie Passwoerter)
                    c.send(self.hub.world_list())
                    continue
                if t == "world_create":   # T350: der Hub legt an; die Verbindung bleibt danach fuer join offen
                    c.send(self.hub.create_world(msg, self.client_address[0]))
                    continue
                if t == "world_delete":   # T404: Loeschen nur mit dem Anlege-Passwort, nie mit dem Welt-Passwort
                    c.send(self.hub.delete_world(msg, self.client_address[0]))
                    continue
                if t != "join":
                    c.send({"t": "error", "reason": "Zuerst join senden"})
                    continue
                if not self.join(c, msg):
                    return
                continue
            try:
                self.dispatch(c, t, msg)
            except (ValueError, KeyError, TypeError, OverflowError) as e:
                c.send({"t": "error", "reason": "Ungueltige Nachricht (%s): %s" % (t, e)})

    # --- join / leave ---
    def reject(self, c, reason):
        c.send({"t": "reject", "reason": reason})
        time.sleep(0.05)      # Writer-Thread die Zeile noch senden lassen
        return False

    def join(self, c, msg):
        worlds = self.hub.worlds
        ip = self.client_address[0]
        left = self.hub.brake_left(ip)
        if left > 0:   # T232: gesperrte IP - auch ein richtiges Passwort hilft nicht, solange die Sperre laeuft
            self.hub.brake_log(ip, msg, "gesperrt (noch %d s)" % math.ceil(left))
            return self.reject(c, "Zu viele Versuche - gesperrt fuer %d s" % math.ceil(left))
        name = str(msg.get("name", "")).strip()[:24]
        w = worlds.get(str(msg.get("welt", "")))
        proto = msg.get("protocol")   # T124: Pflichtfeld; fehlt es oder ist es null/kein Integer, sauberes reject statt Traceback
        if proto is None:
            return self.reject(c, "Protokoll fehlt (protocol: %d erwartet)" % PROTOCOL)
        if isinstance(proto, bool) or not isinstance(proto, int) or proto != PROTOCOL:
            return self.reject(c, "Protokollversion passt nicht (Hub %d)" % PROTOCOL)
        if w is None:
            if str(msg.get("welt", "")).lower() in self.hub.deleted_names:   # T404: klare Meldung statt Unbekannte Welt (und keine Bremse: kein Raten)
                return self.reject(c, "Diese Welt gibt es nicht mehr")
            self.hub.brake_fail(ip, msg, "unbekannte Welt")
            return self.reject(c, "Unbekannte Welt")
        if w.blocked:
            return self.reject(c, "Hub gestoert: die Sperre der Welt kann nicht geschrieben werden - bitte spaeter erneut versuchen")
        if not w.check_pw(msg.get("passwort", "")):
            self.hub.brake_fail(ip, msg, "Passwort falsch")
            return self.reject(c, "Passwort falsch")
        if not name:
            return self.reject(c, "Name fehlt")
        with w.lock:
            if w.deleted:   # T404: zwischen Nachschlagen und Sperre geloescht
                return self.reject(c, "Diese Welt gibt es nicht mehr")
            lease = w.base._read_lease()
            if lease and lease.get("token") != w.lease_token and not w.clients:
                rest = max(1, int(lease["expires"] - time.time()))
                if lease.get("owner") == "hub":
                    return self.reject(c, "Welt ist belegt: sie laeuft schon in einem anderen Hub (Sperre noch %d s)" % rest)
                return self.reject(c, "Welt ist per Sperre (Stufe 1) besetzt von %s" % lease["name"])
            if not w.clients:   # 0 -> 1 Spieler: fremde Aenderungen an save.json uebernehmen (T114)
                if w.load_from_disk():
                    sys.stderr.write("%s %s: save.json wurde extern veraendert - neu gelesen (%d Module)\n" % (time.strftime("%H:%M:%S"), w.name, len(w.pieces())))
                    sys.stderr.flush()
            pid = str(msg.get("pid", ""))
            if not PID_RE.match(pid):
                pid = "s" + secrets.token_hex(4)   # ohne Kennung: nur fuer diese Sitzung, nie als Eigentuemer eines frueheren Moduls
            by = "%s#%s" % (name, pid)
            if any(o.by == by for o in w.clients.values()):
                return self.reject(c, "Diese Kennung ist schon verbunden")
            shown, k = name, 1
            while any(o.name.lower() == shown.lower() for o in w.clients.values()):
                k += 1
                shown = "%s (%d)" % (name, k)
            name = shown
            if w.state is None:
                cr = msg.get("create")
                if not isinstance(cr, dict) or "seed" not in cr or not isinstance(cr.get("gen"), dict):
                    return self.reject(c, "Welt ist noch leer: join mit create {seed, gen} schicken")
                w.state = skeleton(cr["seed"], cr["gen"])
                w.hour0, w.day0, w.clock_ref = 9.0, 0, time.monotonic()
                w.schedule_save()
            if not w.clients:   # erster Spieler: Uhr ab Stand neu starten
                gt = w.game_time()
                w.hour0, w.day0, w.clock_ref = gt["hour"], gt["day"], time.monotonic()
            try:
                c.seg = seg_key(msg.get("seg"))   # T188a: Segment, in dem der Client startet (aeltere Clients: Heimat)
            except ValueError:
                c.seg = HOME
            c.world = w
            self.hub.logged_in(self.request)   # T232: Anmeldefenster zu, ab jetzt gilt IDLE_S
            self.request.settimeout(IDLE_S)
            c.start_writer()
            c.id = w.next_id
            w.next_id += 1
            c.name = name
            c.by = by
            c.color = COLORS[(c.id - 1) % len(COLORS)]
            others = w.roster()
            w.clients[c.id] = c
            sg = w.seg(c.seg)   # T188a: Module, Kreaturen, Ponys und Beute des Segments, in dem der Client steht
            c.send(dict(sg.state_msg("welcome"), id=c.id, name=name, by=by, color=c.color, seed=w.state["seed"], gen=w.state["gen"],
                        time=w.game_time(), hps=HOURS_PER_SECOND, players=others, hub=HUB_VERSION, pvp=True, lights=w.lights(), mailboxes=w.mailboxes(),
                        marks=[{"id": o.id, "list": o.marks} for o in w.clients.values() if o is not c and o.marks]))   # T133/T134: creatures/ponies None = Client schickt init; T477 + T367 + T323
            for m in (w.letters or {}).get(by, [])[:MAIL_JOIN_N]:   # T500: Briefe aus der Abwesenheit, der Rest beim naechsten Beitritt
                c.send(dict(m, t="mail"))
            w.broadcast({"t": "players", "event": "join", "player": c.info(), "players": w.roster()}, skip=c)
            sys.stderr.write("%s %s: %s (id %d) beigetreten\n" % (time.strftime("%H:%M:%S"), w.name, name, c.id))
            sys.stderr.flush()
        return True

    def leave(self, c):
        w = c.world
        if w is None:
            return
        with w.lock:
            if w.clients.pop(c.id, None) is None:
                return
            w.vote_drop(c)
            w.trade_drop(c)
            sg = w.segs.get(c.seg)
            if sg is not None and sg.ponies is not None:   # T134: ein Reiter, der geht, gibt das Pony frei (es bleibt stehen)
                freed = sg.ponies.release_rider(c.id)
                if freed is not None:
                    sg.broadcast({"t": "pride", "i": freed.i, "rider": 0})
            w.broadcast({"t": "players", "event": "leave", "player": c.info(), "players": w.roster()})
            sys.stderr.write("%s %s: %s ging\n" % (time.strftime("%H:%M:%S"), w.name, c.name))
            sys.stderr.flush()
            if not w.clients:
                for sg in w.segs.values():
                    if sg.ponies is not None:
                        sg.ponies.changed = False
                w.dirty = True       # T134/T188a: Herden, Lebenspunkte der Kreaturen und Beute gehoeren auch ohne Modulaenderung auf die Platte
                w.save()      # nach dem letzten Austritt sofort auf die Platte

    # --- T384: geteiltes Brot ---
    MEAL_R = 6.0          # so weit reicht die geteilte Mahlzeit (m)
    MEAL_EVERY_S = 5.0    # je Spieler hoechstens eine Mahlzeit in dieser Zeit

    def mail(self, c, msg):
        """T500: Brief an `to` (Erbauer-Kennung aus der Liste `mailboxes`). Er liegt im Weltstand, bis der Client des Empfaengers ihn mit mail_got bestaetigt;
        ist der Empfaenger da, geht er sofort raus. Antwort an den Absender: mail_sent oder mail_no (self, none, full, wait, long).
        Die Sperre haengt an der Erbauer-Kennung (Neuverbinden hebt sie nicht auf); ein abgelehnter Brief verbraucht sie nicht."""
        text = "".join(ch if ch.isprintable() else (" " if ch.isspace() else "") for ch in str(msg.get("text", ""))).strip()
        if not text:
            return
        if len(text) > MAIL_MAX:
            c.send({"t": "mail_no", "reason": "long"})
            return
        w = c.world
        now = time.monotonic()
        with w.lock:
            to = msg.get("to")
            box = next((b for b in w.mailboxes() if b["by"] == to), None)
            if to == c.by:
                c.send({"t": "mail_no", "reason": "self"})
                return
            if box is None:
                c.send({"t": "mail_no", "reason": "none"})
                return
            last = w.mail_t.get(c.by, -1e9)
            if now - last < MAIL_EVERY_S:
                c.send({"t": "mail_no", "reason": "wait", "secs": int(MAIL_EVERY_S - (now - last)) + 1})
                return
            if w.letters is None:
                w.letters = {}
            pile = w.letters.setdefault(to, [])
            if len(pile) >= MAIL_BOX_MAX:
                c.send({"t": "mail_no", "reason": "full", "name": box["name"]})
                return
            w.mail_t[c.by] = now
            m = {"id": secrets.token_hex(6), "by": c.by, "name": c.name, "text": text}
            pile.append(m)
            w.schedule_save()
            there = next((o for o in w.clients.values() if o.by == to), None)
            if there is not None:
                there.send(dict(m, t="mail"))
            c.send({"t": "mail_sent", "to": to, "name": box["name"]})

    def mail_got(self, c, msg):
        """T500: der Client hat den Brief gezeigt - erst jetzt faellt er aus dem Weltstand. Nur eigene Briefe."""
        w = c.world
        with w.lock:
            pile = (w.letters or {}).get(c.by, [])
            rest = [m for m in pile if m["id"] != msg.get("id")]
            if len(rest) == len(pile):
                return
            if rest:
                w.letters[c.by] = rest
            else:
                del w.letters[c.by]
            w.schedule_save()

    def meal(self, c, msg):
        """Wer Brot isst, macht alle im selben Segment im Umkreis von MEAL_R mit satt. Die Entfernung entscheidet der Hub aus seinen Positionen."""
        if msg.get("food") != "bread" or c.pos is None:
            return
        now = time.monotonic()
        if now - getattr(c, "meal_t", -1e9) < self.MEAL_EVERY_S:
            return
        c.meal_t = now
        w = c.world
        with w.lock:
            for o in list(w.clients.values()):
                if o is c or o.pos is None or o.seg != c.seg:
                    continue
                if math.dist((o.pos["x"], o.pos["y"], o.pos["z"]), (c.pos["x"], c.pos["y"], c.pos["z"])) <= self.MEAL_R:
                    o.send({"t": "meal", "food": "bread", "id": c.id, "name": c.name})

    # --- Nachrichten ---
    def dispatch(self, c, t, msg):
        w = c.world
        if t == "pos":
            pos = {"id": c.id, "x": num(msg["x"]), "y": num(msg["y"]), "z": num(msg["z"]),
                   "yaw": num(msg.get("yaw", 0.0), -1e4, 1e4), "pitch": num(msg.get("pitch", 0.0), -1e4, 1e4),
                   "st": msg.get("st", "walk") if msg.get("st", "walk") in STATES else "walk"}
            if "ts" in msg:
                pos["ts"] = num(msg["ts"], 0, 1e12)
            now = time.monotonic()
            if c.pos is not None and now > c.pos_t:   # T134: Tempo aus zwei Positionen (Zutraulichkeit der Ponys: ruhig / Sprint)
                v = math.hypot(pos["x"] - c.pos["x"], pos["z"] - c.pos["z"]) / (now - c.pos_t)
                pos["speed"] = min(0.6 * v + 0.4 * c.pos.get("speed", 0.0), 30.0) if c.pos_t > 0 else 0.0
            else:
                pos["speed"] = 0.0
            c.pos_t = now
            lr = msg.get("lr", 0.0)   # T133: Lichtradius der Handfackel (m), 0 = keine
            pos["lr"] = float(lr) if isinstance(lr, (int, float)) and not isinstance(lr, bool) and 0.0 <= lr <= 12.0 else 0.0
            sh = msg.get("sh") is True   # T149: Schild oben (nur der Zustand; die Entscheidung trifft der Hub)
            pos["sh"] = sh
            sl = msg.get("sl", 0)   # T239: Stufe des Schilds (Kegelbreite)
            pos["sl"] = sl if type(sl) is int and 0 <= sl <= 2 else 0
            pos["sp"] = msg.get("sp") is True   # T325: Panzerplatte (+5 Grad)
            pos["fs"] = msg.get("fs") is True   # T325: Feuerschild
            al = msg.get("al", 0.0)
            pos["al"] = float(al) if isinstance(al, (int, float)) and not isinstance(al, bool) and 0.0 <= al <= 500.0 else 0.0   # T333: Hoehe ueber Grund
            wd = msg.get("wd", 0.0)
            pos["wd"] = float(wd) if isinstance(wd, (int, float)) and not isinstance(wd, bool) and 0.0 <= wd <= 500.0 else 0.0   # T334: Tauchtiefe
            pos["rn"] = msg.get("rn") is True   # T334: es regnet
            pos["rf"] = msg.get("rf") is True   # T333: unter einem Dach
            pos["dw"] = msg.get("dw") is True   # T153: Spieler im tiefen Wasser (>= 1,5 m; der Hub kennt kein Gelaende): verwischt die Spur des Wolfs
            key = seg_key(msg.get("seg"), c.seg)   # T174/T188a: Segment des Spielers; Positionen sind lokal darin
            with w.lock:
                w.move_client(c, key)
            pos["seg"] = seg_ij(key)
            if c.pos is None or c.pos.get("sh", False) != sh:
                w.vote_log("SCHILD %s %s" % (c.name, "hebt das Schild" if sh else "senkt das Schild"))
            c.pos = pos
            c.pos_sent = False
        elif t == "chat":
            text = str(msg.get("text", "")).strip()
            if not text:
                return
            if len(text) > MAX_CHAT:
                c.send({"t": "error", "reason": "Chat hoechstens %d Zeichen" % MAX_CHAT})
                return
            with w.lock:
                w.broadcast({"t": "chat", "id": c.id, "name": c.name, "text": text, "time": int(time.time())})
        elif t == "mail":   # T485/T500: Briefmoewe - nur an EINEN Empfaenger
            self.mail(c, msg)
        elif t == "mail_got":
            self.mail_got(c, msg)
        elif t == "marks":   # T367: nur weiterreichen, nichts speichern
            with w.lock:
                c.marks = clean_marks(msg.get("list"))
                w.broadcast({"t": "marks", "id": c.id, "list": c.marks}, skip=c)
        elif t == "smoke":   # T552: Rauchzeichen - nur weiterreichen, nichts speichern (wer spaeter kommt, sieht es nicht)
            out = {"t": "smoke", "id": c.id, "name": c.name, "seg": seg_ij(seg_key(msg.get("seg"), c.seg)),
                   "x": num(msg.get("x"), -1e5, 1e5), "y": num(msg.get("y"), -1e4, 1e4), "z": num(msg.get("z"), -1e5, 1e5),
                   "s": num(msg.get("s"), 0.0, SMOKE_S)}
            with w.lock:
                if time.monotonic() - c.smoke_t < SMOKE_GAP_S:
                    return
                c.smoke_t = time.monotonic()
                w.broadcast(out, skip=c)
        elif t == "meal":
            self.meal(c, msg)
        elif t == "pvp":
            self.pvp_set(c, msg.get("on") is True)
        elif t == "pvp_hit":
            self.pvp_hit(c, msg)
        elif t == "pvp_down":
            self.pvp_down(c)
        elif t == "world_request":
            w.world_request(c, msg)
        elif t == "world_answer":
            w.world_answer(c, msg)
        elif t == "module":
            self.module(c, msg)
        elif t == "creature_init":
            self.creature_init(c, msg)
        elif t == "chit":
            self.chit(c, msg)
        elif t == "guard_wake":
            self.guard_wake(c, msg)
        elif t == "arrow":
            self.arrow(c, msg)
        elif t == "blast":
            self.blast(c, msg)
        elif t == "loot_take":
            self.loot_take(c, msg)
        elif t == "ore_mine":
            self.ore_mine(c, msg)
        elif t == "trade_req":
            w.trade_req(c, msg)
        elif t == "trade_answer":
            w.trade_answer(c, msg)
        elif t == "trade_offer":
            w.trade_offer(c, msg)
        elif t == "trade_confirm":
            w.trade_confirm(c, msg)
        elif t == "trade_cancel":
            w.trade_cancel(c, msg)
        elif t == "lv_tame":
            self.lv_tame(c, msg)
        elif t == "lv_collect":
            self.lv_collect(c, msg)
        elif t == "lv_feed":
            self.lv_feed(c, msg)
        elif t == "lv_sync":
            self.lv_sync(c, msg)
        elif t == "arrow_hit":
            self.arrow_hit(c, msg)
        elif t in ("pony_init", "pfeed", "pmount", "pdismount", "phit"):
            self.pony_msg(c, t, msg)
        elif t == "seg_req":
            self.seg_req(c, msg)
        elif t == "seg_enter":
            self.seg_enter(c, msg)
        elif t == "ping":
            c.send({"t": "pong", "ts": msg.get("ts")})
        else:
            c.send({"t": "error", "reason": "Unbekannter Typ"})

    # --- T477: PvP ---
    def pvp_set(self, c, on):
        w = c.world
        with w.lock:
            if c.pvp == on:
                return
            c.pvp = on
            w.broadcast({"t": "pvp_state", "players": w.roster()})
            w.vote_log("PVP %s %s" % (c.name, "an" if on else "aus"))

    def pvp_down(self, c):
        """Der Client meldet: durch einen Spieler bewusstlos. Schuetzt nur den Melder selbst (2 s + 3 s), einmal je Sturz."""
        now = time.monotonic()
        with c.world.lock:
            if c.pvp and now >= c.pvp_down_until + PVP_SAFE_S:   # nicht an der 1-s-Schonzeit messen: der Sturz folgt direkt auf einen Treffer
                c.pvp_down_until = now + PVP_DOWN_S
                c.pvp_safe_until = now + PVP_DOWN_S + PVP_SAFE_S

    def pvp_hit(self, c, msg):
        w = c.world
        kind, to = msg.get("kind"), msg.get("to")
        if kind not in PVP_GAP or type(to) is not int:
            c.send({"t": "error", "reason": "pvp_hit: Werte ungueltig"})
            return
        with w.lock:
            o = w.clients.get(to)
            why = self.pvp_refusal(c, o, kind, msg)
            if why:
                c.send({"t": "pvp_no", "to": to, "reason": why})
                return
            now = time.monotonic()
            c.pvp_next = now + PVP_GAP[kind]
            o.pvp_safe_until = now + PVP_HURT_S
            o.send({"t": "pvp_dmg", "by_id": c.id, "by": c.name})
            c.send({"t": "pvp_ok", "to": to})

    def pvp_refusal(self, c, o, kind, msg):
        """"" = der Treffer zaehlt. Unter der Welt-Sperre."""
        now = time.monotonic()
        if o is None or o is c:
            return "Spieler gibt es nicht"
        if not (c.pvp and o.pvp):
            return "PvP ist nicht bei beiden an"
        if c.pos is None or o.pos is None or o.seg != c.seg:
            return "nicht im selben Gebiet"
        if now < c.pvp_down_until:
            return "bewusstlos"
        if now < c.pvp_next:
            return "zu schnell"
        if now < o.pvp_safe_until:
            return "geschuetzt"
        a, b = c.pos, o.pos
        d = math.hypot(a["x"] - b["x"], a["z"] - b["z"])
        fx, fz = a["x"], a["z"]   # von hier aus muss die Sicht frei sein
        if kind == "axe":
            if d > creature_sim.REACH_HIT or abs(a["y"] - b["y"]) > PVP_AXE_DY:
                return "zu weit weg"
        elif kind == "arrow":
            if d > creature_sim.ARROW_MAX_R:
                return "zu weit weg"
        else:
            fx, fz = msg.get("x"), msg.get("z")
            if not all(type(v) in (int, float) and math.isfinite(v) for v in (fx, fz)):
                return "Einschlag ungueltig"
            if math.hypot(fx - a["x"], fz - a["z"]) > creature_sim.ARROW_MAX_R or math.hypot(fx - b["x"], fz - b["z"]) > creature_sim.EXPL_R + creature_sim.EXPL_SLACK:
                return "ausserhalb der Explosion"
        sg = c.world.seg(c.seg)
        sg.creature_walls()
        if sg.walls_job is not None:
            sg.walls_job.join(0.5)   # der Bau nimmt die Welt-Sperre nicht
        if sg.walls is not None and sg.walls.line_blocked(fx, fz, b["x"], b["z"]):
            return "keine freie Sicht"
        return ""

    # --- T188a: Segment betreten: Stand des Segments an den Client ---
    def seg_enter(self, c, msg):
        """Der Client hat ein Segment fertig aufgebaut (Start oder Wechsel). Der Hub merkt sich das Segment und schickt dessen Stand (seg_state):
        Module, Kreaturen (None = Client schickt creature_init mit seg), Ponys (None = pony_init), liegende Beute."""
        w = c.world
        key = seg_key(msg.get("seg"))
        with w.lock:
            w.move_client(c, key)
            c.send(w.seg(key).state_msg())

    # --- T174 Etappe 3: Ueberfahrt in einen anderen Archipel nur mit der ganzen Gruppe ---
    SEG_DIRS = {(1, 0): "Osten", (-1, 0): "Westen", (0, 1): "Sueden", (0, -1): "Norden"}

    def seg_req(self, c, msg):
        """T193: Ein Client steht am Wechselpunkt (400 m jenseits der Mitte) und darf ALLEIN uebersetzen - Spieler duerfen auf verschiedenen Inseln
        sein (jedes Segment hat seit T188a seinen eigenen Stand). Abgelehnt nur, wenn er selbst im Kampf ist (eine Kreatur jagt in SEG_COMBAT_R m um ihn).
        Der Wechsel (seg_switch) geht nur an ihn; wer im alten Segment bleibt, bekommt seg_left ("Anna ist nach Osten gesegelt")."""
        w = c.world
        to = msg.get("to")
        if not (isinstance(to, list) and len(to) == 2 and all(isinstance(v, int) and not isinstance(v, bool) and -2 <= v <= 2 for v in to)):
            raise ValueError("to")
        me = c.pos
        fight = []
        sg = w.segs.get(c.seg)
        if me is not None and sg is not None and sg.creatures is not None and any(k.state == "chase" and math.hypot(k.x - me["x"], k.z - me["z"]) <= SEG_COMBAT_R for k in sg.creatures.list):
            fight.append(c.name)
        if fight:
            w.vote_log("UEBERFAHRT %s nach %d/%d abgelehnt - im Kampf" % (c.name, to[0], to[1]))
            c.send({"t": "seg_denied", "to": to, "apart": [], "fight": fight})
            return
        frm = msg.get("from", [0, 0])   # Ausgangssegment: ein Client wechselt nur, wenn er noch dort steht (verspaetete Doppel-Genehmigung)
        frm = frm if isinstance(frm, list) and len(frm) == 2 and all(isinstance(v, int) and not isinstance(v, bool) for v in frm) else [0, 0]
        w.vote_log("UEBERFAHRT %s allein nach %d/%d" % (c.name, to[0], to[1]))
        c.send({"t": "seg_switch", "to": to, "from": frm, "by": c.name})
        note = {"t": "seg_left", "by": c.name, "to": to, "dir": self.SEG_DIRS.get((to[0] - frm[0], to[1] - frm[1]), "")}
        for o in list(w.clients.values()):
            if o is not c and o.seg == c.seg:
                o.send(note)

    # --- Kreaturen (T133) ---
    def creature_init(self, c, msg):
        w = c.world
        key = seg_key(msg.get("seg"), c.seg)
        with w.lock:
            if key != c.seg:
                return   # T188a: verspaetet aus einem anderen Segment
            sg = w.seg(key)
            entries = creature_sim.CreatureSim.parse(msg.get("list"))   # ValueError -> error-Antwort ueber loop()
            if sg.creatures is not None:
                diff = creature_sim.CreatureSim.roster_diff(sg.creatures.list, entries)
                if diff is None:
                    # gleiche Liste: wer zu spaet kam (sein welcome hatte noch keine Kreaturen), bekommt den vollen Stand (Nebenbefund T153)
                    sg.roster_live = True
                    c.send({"t": "creatures", "full": True, "list": sg.creatures.snapshot(), "roster": sg.creatures.roster(), "seg": seg_ij(key)})
                    return
                if sg.roster_live:
                    # T234: ein Client hat die Liste schon bestaetigt - keine stille Uebernahme, der Neue bekommt den Hub-Stand
                    c.send({"t": "error", "reason": "andere Kreaturenliste - bitte Spiel neu laden (Hub %d, du %d: %s)" % (len(sg.creatures.list), len(entries), diff)})
                    c.send({"t": "creatures", "full": True, "list": sg.creatures.snapshot(), "roster": sg.creatures.roster(), "seg": seg_ij(key)})
                    sys.stderr.write("%s %s: Kreaturenliste von %s weicht ab (Hub %d, Client %d: %s) - Hub-Stand geschickt\n" % (
                        time.strftime("%H:%M:%S"), w.name, c.name, len(sg.creatures.list), len(entries), diff))
                    sys.stderr.flush()
                    return
                # T234: die Liste stammt aus dem Spielstand und ist noch von keinem Client bestaetigt: Geometrie und Arten kennt nur der Client
                old = sg.creatures
                sg.creatures = creature_sim.CreatureSim(creature_sim.CreatureSim.carry_over(old.list, entries), seed=sg.seed(), isle=sg.island())
                sg.creature_last = time.monotonic()
                sg.roster_live = True
                sg.broadcast({"t": "creatures", "full": True, "list": sg.creatures.snapshot(), "roster": sg.creatures.roster()})
                w.schedule_save()
                sys.stderr.write("%s %s: Kreaturenliste %d -> %d in %s von %s uebernommen (%d Staende behalten)\n" % (
                    time.strftime("%H:%M:%S"), w.name, len(old.list), len(sg.creatures.list), key, c.name, creature_sim.CreatureSim._carried))
                sys.stderr.flush()
                return
            sg.creatures = creature_sim.CreatureSim(entries, seed=sg.seed(), isle=sg.island())
            sg.roster_live = True
            sg.creature_last = time.monotonic()
            sg.broadcast({"t": "creatures", "full": True, "list": sg.creatures.snapshot(), "roster": sg.creatures.roster()})
            w.schedule_save()
            sys.stderr.write("%s %s: %d Kreaturen in %s von %s uebernommen\n" % (time.strftime("%H:%M:%S"), w.name, len(sg.creatures.list), key, c.name))
            sys.stderr.flush()

    ARROW_MAX_V = 36.0      # T152: Pfeiltempo hoechstens (voll gespannt 35 m/s)
    ARROW_MIN_GAP = 0.25    # T152: so viele Sekunden mindestens zwischen zwei Schuessen eines Spielers (Spannen dauert ohnehin)

    def arrow(self, c, msg):
        """T152: Pfeilflug an alle in der Naehe weiterreichen (Startpunkt + Geschwindigkeit). Der Hub rechnet die Bahn nicht nach."""
        vals = [msg.get(k) for k in ("x", "y", "z", "vx", "vy", "vz")]
        if any(isinstance(v, bool) or not isinstance(v, (int, float)) or v != v or abs(v) > 1e6 for v in vals):
            c.send({"t": "error", "reason": "arrow: Werte ungueltig"})
            return
        if math.sqrt(vals[3] ** 2 + vals[4] ** 2 + vals[5] ** 2) > self.ARROW_MAX_V:
            c.send({"t": "error", "reason": "arrow: zu schnell"})
            return
        now = time.monotonic()
        if now - getattr(c, "arrow_t", -1e9) < self.ARROW_MIN_GAP:
            return
        c.arrow_t = now
        w = c.world
        with w.lock:
            w.seg_of(c).send_near(vals[0], vals[2], {"t": "arrow", "by_id": c.id, "x": vals[0], "y": vals[1], "z": vals[2], "vx": vals[3], "vy": vals[4], "vz": vals[5]})

    def arrow_hit(self, c, msg):
        """T152: Treffer eines Pfeils (der Schuetze entscheidet); Antwort wie beim Hieb als chit an alle in der Naehe (arrow: true)."""
        w = c.world
        with w.lock:
            sg = w.seg_of(c)
            if sg.creatures is None:
                c.send({"t": "chit", "ok": False, "reason": "keine Kreaturen"})
                return
            px = c.pos["x"] if c.pos else None
            pz = c.pos["z"] if c.pos else None
            res = sg.creatures.arrow_hit(msg.get("i"), msg.get("dmg"), px, pz, pid=c.id)
            if res["ok"] and msg.get("slow") is True and not res["killed"] and not res.get("dodged"):
                sg.creatures.chill(msg["i"])   # T325
            if not res["ok"]:
                if res.get("dead"):   # T242: der Schuetze haelt das Tier fuer lebendig - Antwort mit dead, Stand nachschicken, Logzeile
                    sys.stderr.write("%s %s: Treffer von %s auf totes Tier %s abgelehnt (0 Schaden)\n" % (time.strftime("%H:%M:%S"), w.name, c.name, msg.get("i")))
                    sys.stderr.flush()
                    sg.announce_to(c, msg.get("i"))
                c.send({"t": "chit", "ok": False, "i": msg.get("i"), "reason": res["reason"], "dead": bool(res.get("dead", False))})
                return
            out = {"t": "chit", "ok": True, "arrow": True, "i": msg["i"], "hp": res["hp"], "killed": res["killed"], "dodged": bool(res.get("dodged", False)), "by_id": c.id, "x": round(res["x"], 2), "z": round(res["z"], 2)}
            if res["killed"]:
                sg.drop_loot_all(msg["i"], res, out)   # T166; T314: je Beteiligtem
            sg.send_near(res["x"], res["z"], out)
            if res["killed"]:
                sg.announce_all(msg["i"])   # T242: auch die Fernen erfahren den Tod (chit geht nur an NEAR_R)
            w.dirty = True   # T188a: Lebenspunkte gehoeren in den Stand (geschrieben mit dem naechsten Speichern)

    def blast(self, c, msg):
        """T241: Explosion eines Explosivpfeils. Der Schuetze nennt Einschlag und gedeckte Ziele (Module), der Hub prueft Abstand und zieht Leben ab.
        Schaden nur an Kreaturen; die anderen in der Naehe sehen die Explosion."""
        x, y, z, ids = msg.get("x"), msg.get("y"), msg.get("z"), msg.get("ids")
        if not all(type(v) in (int, float) and math.isfinite(v) for v in (x, y, z)) or not isinstance(ids, list) or len(ids) > 64 or c.pos is None:
            return
        now = time.time()
        if now - getattr(c, "blast_t", 0.0) < 0.5 or math.hypot(x - c.pos["x"], z - c.pos["z"]) > creature_sim.ARROW_MAX_R:
            return
        c.blast_t = now
        w = c.world
        with w.lock:
            sg = w.seg_of(c)
            sg.send_near(x, z, {"t": "blast", "by_id": c.id, "x": round(x, 2), "y": round(y, 2), "z": round(z, 2)}, skip=c)
            if sg.creatures is None:
                return
            for i in sorted({i for i in ids if type(i) is int}):
                res = sg.creatures.blast_hit(i, x, z, pid=c.id)
                if not res["ok"]:
                    continue
                out = {"t": "chit", "ok": True, "arrow": True, "i": i, "hp": res["hp"], "killed": res["killed"], "dodged": False, "by_id": c.id, "x": round(res["x"], 2), "z": round(res["z"], 2)}
                if res["killed"]:
                    sg.drop_loot_all(i, res, out)
                sg.send_near(res["x"], res["z"], out)
                if res["killed"]:
                    sg.announce_all(i)
                w.dirty = True

    def loot_take(self, c, msg):
        """T166: Beute aufnehmen. Nur einer bekommt sie: Antwort an den Nehmenden (ok + item/n oder "schon genommen"), Wegfall an alle in der Naehe."""
        w = c.world
        with w.lock:
            sg = w.seg_of(c)
            lid = str(msg.get("id", ""))[:32]
            e = sg.loot.pop(lid, None)
            if e is None:
                c.send({"t": "loot", "ok": False, "id": lid, "reason": "schon genommen"})
                return
            if e.get("owner") is not None and e["owner"] != c.id:   # T314: Beute eines anderen Beteiligten
                sg.loot[lid] = e
                c.send({"t": "loot", "ok": False, "id": lid, "reason": "gehoert einem anderen"})
                return
            if c.pos is None or math.hypot(c.pos["x"] - e["x"], c.pos["z"] - e["z"]) > LOOT_REACH:
                sg.loot[lid] = e
                c.send({"t": "loot", "ok": False, "id": lid, "reason": "zu weit weg"})
                return
            c.send({"t": "loot", "ok": True, "id": lid, "item": e["item"], "n": e["n"]})
            sg.send_near(e["x"], e["z"], {"t": "loot_gone", "id": lid, "by_id": c.id})
            w.dirty = True
            w.vote_log("BEUTE %s nimmt %s x%d" % (c.name, e["item"], e["n"]))

    def ore_mine(self, c, msg):
        """T418 Teil B: eine Ernte an einer Erzader. Der Hub bucht sie genau einmal gegen das Limit (ORE_HARVESTS je Ader): Antwort an den Erntenden (ok + Rest oder erschoepft),
        der Rest des Segments erfaehrt den neuen Stand (ore_state). Gezaehlt wird je (Hoehle, Ader); welches Erz es ist, weiss der Client aus dem Seed."""
        w = c.world
        cave, vein = msg.get("cave"), msg.get("vein")
        if not all(isinstance(v, int) and not isinstance(v, bool) and 0 <= v < ORE_MAX_IDX for v in (cave, vein)):
            c.send({"t": "ore", "ok": False, "cave": 0, "vein": 0, "left": 0, "reason": "Ungueltige Ader"})
            return
        with w.lock:
            sg = w.seg_of(c)
            key = "%d:%d" % (cave, vein)
            n = sg.ore.get(key, 0)
            if n >= ORE_HARVESTS:
                c.send({"t": "ore", "ok": False, "seg": seg_ij(sg.key), "cave": cave, "vein": vein, "left": 0, "reason": "erschoepft"})
                return
            sg.ore[key] = n + 1
            left = ORE_HARVESTS - n - 1
            c.send({"t": "ore", "ok": True, "seg": seg_ij(sg.key), "cave": cave, "vein": vein, "left": left})
            for o in sg.clients():
                if o is not c:
                    o.send({"t": "ore_state", "seg": seg_ij(sg.key), "cave": cave, "vein": vein, "left": left})
            w.dirty = True
            w.vote_log("ERZ %s baut Ader %s an (noch %d)" % (c.name, key, left))

    def lv_near(self, c, x, z):
        return c.pos is not None and math.hypot(c.pos["x"] - x, c.pos["z"] - z) <= LV_NEAR

    def lv_tame(self, c, msg):
        """T419: ein Client meldet ein gezaehmtes Tier (im geschlossenen Gehege). Nur einer legt es an; der Hub prueft Art, Kennung, Nahe, Menge."""
        w = c.world
        with w.lock:
            sg = w.seg_of(c)
            key = msg.get("key")
            k = msg.get("k")
            x, z = msg.get("x"), msg.get("z")
            ok_num = all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and abs(v) < 1e5 for v in (x, z))
            if not isinstance(key, str) or not (0 < len(key) <= LV_KEY_MAX) or k not in LIVESTOCK["kinds"] or not ok_num:
                c.send({"t": "lv_tamed", "ok": False, "key": str(key)[:LV_KEY_MAX], "reason": "Ungueltiges Tier"})
                return
            if key in sg.lv:
                c.send({"t": "lv_tamed", "ok": False, "key": key, "reason": "schon gezaehmt"})
                return
            if len(sg.lv) >= LV_MAX:
                c.send({"t": "lv_tamed", "ok": False, "key": key, "reason": "zu viele Tiere in diesem Segment"})
                return
            if not self.lv_near(c, float(x), float(z)):
                c.send({"t": "lv_tamed", "ok": False, "key": key, "reason": "zu weit weg"})
                return
            now = sg.lv_now()
            st = {"k": k, "own": c.id, "x": float(x), "z": float(z), "pen": str(msg.get("pen", ""))[:32], "born": now, "last": now, "acc": 0.0, "stock": 0, "fed_h": 0.0, "starve_h": 0.0}
            sg.lv[key] = st
            ent = sg.lv_entry(key, st)
            c.send({"t": "lv_tamed", "ok": True, "key": key, "st": ent})
            for o in sg.clients():
                if o is not c:
                    o.send({"t": "lv_state", "seg": seg_ij(sg.key), "st": ent})
            w.dirty = True
            w.vote_log("TIER %s zaehmt %s (%s)" % (c.name, k, key))

    def lv_collect(self, c, msg):
        """T419: Ertrag einsammeln. Der Hub schreibt bis jetzt fort und gibt den Bestand genau einmal heraus (zwei Spieler sammeln nicht doppelt)."""
        w = c.world
        with w.lock:
            sg = w.seg_of(c)
            key = msg.get("key")
            st = sg.lv.get(key) if isinstance(key, str) else None
            if st is None:
                c.send({"t": "lv_collected", "ok": False, "key": str(key)[:LV_KEY_MAX], "n": 0, "reason": "Tier unbekannt"})
                return
            if not self.lv_near(c, st["x"], st["z"]):
                c.send({"t": "lv_collected", "ok": False, "key": key, "n": 0, "reason": "zu weit weg"})
                return
            sg.lv_advance(st, sg.lv_now())
            n = st["stock"]
            item = LIVESTOCK["kinds"][st["k"]]["item"]
            st["stock"] = 0
            ent = sg.lv_entry(key, st)
            c.send({"t": "lv_collected", "ok": n > 0, "key": key, "n": n, "item": item, "st": ent, "reason": "" if n > 0 else "noch nichts zu holen"})
            if n > 0:
                for o in sg.clients():
                    if o is not c:
                        o.send({"t": "lv_state", "seg": seg_ij(sg.key), "st": ent})
                w.dirty = True
                w.vote_log("TIER %s sammelt %d %s (%s)" % (c.name, n, item, key))

    def lv_feed(self, c, msg):
        """T419: Korn in einen Trog. Nur ein Trog-Modul dieses Segments; hoechstens trough_cap. Antwort: wie viel wirklich eingefuellt wurde (der Client zieht genau das ab)."""
        w = c.world
        with w.lock:
            sg = w.seg_of(c)
            uid = msg.get("uid")
            n = msg.get("n")
            if not (isinstance(uid, int) and not isinstance(uid, bool)) or not (isinstance(n, int) and not isinstance(n, bool)) or n <= 0 or n > 64:
                c.send({"t": "lv_trough", "ok": False, "uid": 0, "taken": 0, "korn": 0, "reason": "Ungueltig"})
                return
            pc = next((p for p in sg.pieces() if p.get("uid") == uid and p.get("id") == "trough"), None)
            if pc is None:
                c.send({"t": "lv_trough", "ok": False, "uid": uid, "taken": 0, "korn": 0, "reason": "Kein Trog"})
                return
            pos = pc.get("pos") or [0, 0, 0]
            if not self.lv_near(c, float(pos[0]), float(pos[2])):
                c.send({"t": "lv_trough", "ok": False, "uid": uid, "taken": 0, "korn": 0, "reason": "zu weit weg"})
                return
            have = sg.trough.get(str(uid), 0)
            take = max(0, min(n, LIVESTOCK["trough_cap"] - have))
            sg.trough[str(uid)] = have + take
            msg_out = {"t": "lv_trough", "ok": take > 0, "uid": uid, "taken": take, "korn": have + take, "reason": "" if take > 0 else "Trog voll"}
            c.send(msg_out)
            if take > 0:
                for o in sg.clients():
                    if o is not c:
                        o.send({"t": "lv_trough_state", "seg": seg_ij(sg.key), "uid": uid, "korn": have + take})
                w.dirty = True

    def lv_sync(self, c, msg):
        """T419: Stand aller Tiere und Troege des Segments (der Client fragt etwa alle 15 s, solange er im Segment ist)."""
        w = c.world
        with w.lock:
            sg = w.seg_of(c)
            c.send({"t": "lv_list", "seg": seg_ij(sg.key), "animals": sg.lv_list(), "trough": dict(sg.trough)})

    def guard_wake(self, c, msg):
        """T151: ein Client hat das Fundstueck einer Ruine genommen: deren Waechter erwachen (fuer alle). Nur ein Vermerk im Log, keine Antwort."""
        w = c.world
        with w.lock:
            sg = w.seg_of(c)
            if sg.creatures is not None and sg.creatures.wake(str(msg.get("site", ""))[:64]):
                w.vote_log("WAECHTER %s erwacht (Fundstueck genommen von %s)" % (str(msg.get("site", ""))[:64], c.name))

    def chit(self, c, msg):
        w = c.world
        with w.lock:
            sg = w.seg_of(c)
            if sg.creatures is None:
                c.send({"t": "chit", "ok": False, "reason": "keine Kreaturen"})
                return
            px = c.pos["x"] if c.pos else None
            pz = c.pos["z"] if c.pos else None
            res = sg.creatures.hit(msg.get("i"), msg.get("dmg"), px, pz, pid=c.id)
            if res["ok"] and msg.get("burn") is True and not res["killed"] and not res.get("dodged"):
                sg.creatures.ignite(msg["i"], c.id)   # T325
            if not res["ok"]:
                if res.get("dead"):   # T242: der Schuetze haelt das Tier fuer lebendig - Antwort mit dead, Stand nachschicken, Logzeile
                    sys.stderr.write("%s %s: Treffer von %s auf totes Tier %s abgelehnt (0 Schaden)\n" % (time.strftime("%H:%M:%S"), w.name, c.name, msg.get("i")))
                    sys.stderr.flush()
                    sg.announce_to(c, msg.get("i"))
                c.send({"t": "chit", "ok": False, "i": msg.get("i"), "reason": res["reason"], "dead": bool(res.get("dead", False))})
                return
            out = {"t": "chit", "ok": True, "i": msg["i"], "hp": res["hp"], "killed": res["killed"], "dodged": bool(res.get("dodged", False)), "by_id": c.id, "x": round(res["x"], 2), "z": round(res["z"], 2)}
            if res["killed"]:
                sg.drop_loot_all(msg["i"], res, out)   # T166; T314: je Beteiligtem
            sg.send_near(res["x"], res["z"], out)
            if res["killed"]:
                sg.announce_all(msg["i"])   # T242: auch die Fernen erfahren den Tod (chit geht nur an NEAR_R)
            w.dirty = True   # T188a: Lebenspunkte gehoeren in den Stand (geschrieben mit dem naechsten Speichern)

    # --- Ponys (T134) ---
    def pony_msg(self, c, t, msg):
        w = c.world
        with w.lock:
            sg = w.seg_of(c)   # T188a: Herden des eigenen Segments
            if t == "pony_init":
                if seg_key(msg.get("seg"), c.seg) != c.seg:
                    return   # verspaetet aus einem anderen Segment
                if sg.ponies is not None:
                    return   # der erste Client gewinnt
                entries = pony_sim.PonySim.parse(msg.get("list"))
                sg.ponies = pony_sim.PonySim(entries, seed=sg.seed())
                sg.ponies.changed = True
                sg.pony_last = time.monotonic()
                sg.broadcast({"t": "ponies", "full": True, "list": sg.ponies.snapshot()})
                sys.stderr.write("%s %s: %d Ponys in %s von %s uebernommen\n" % (time.strftime("%H:%M:%S"), w.name, len(sg.ponies.list), sg.key, c.name))
                sys.stderr.flush()
                return
            if sg.ponies is None:
                c.send({"t": t, "ok": False, "reason": "keine Ponys"})
                return
            px = c.pos["x"] if c.pos else None
            pz = c.pos["z"] if c.pos else None
            i = msg.get("i")
            if t == "pfeed":
                res = sg.ponies.feed(i, c.id, px, pz)
                if not res["ok"]:
                    c.send({"t": "pfeed", "ok": False, "i": i, "reason": res["reason"]})
                    return
                sg.send_near(sg.ponies.list[i].x, sg.ponies.list[i].z, {"t": "pfeed", "ok": True, "i": i, "feeds": res["feeds"], "trust": res["trust"], "rideable": res.get("rideable", False), "by_id": c.id})
            elif t == "pmount":
                res = sg.ponies.mount(i, c.id, px, pz, resume=msg.get("resume") is True)
                if not res["ok"]:
                    c.send({"t": "pmount", "ok": False, "i": i, "reason": res["reason"]})
                    return
                sg.broadcast({"t": "pride", "i": i, "rider": c.id})
            elif t == "pdismount":
                res = sg.ponies.dismount(c.id, msg.get("x"), msg.get("z"), msg.get("grid"))
                if not res["ok"]:
                    c.send({"t": "pdismount", "ok": False, "reason": res["reason"]})
                    return
                sg.broadcast({"t": "pride", "i": res["i"], "rider": 0})
            elif t == "phit":
                res = sg.ponies.hit(i, c.id, px, pz)
                if not res["ok"]:
                    c.send({"t": "phit", "ok": False, "i": i, "reason": res["reason"]})
                    return
                c.send({"t": "phit", "ok": True, "i": i, "trust": res["trust"]})

    def module(self, c, msg):
        w = c.world
        with w.lock:
            # T213: Jede Operation traegt das Segment, in dem sie entstanden ist (lokal und im Offline-Journal). Sie gilt in DIESEM Segment, auch wenn
            # der Client inzwischen woanders steht (Journal nach dem Archipelwechsel, Antwort unterwegs beim Gruppenwechsel). Ohne seg (aeltere
            # Clients): das Segment des Spielers wie bisher.
            key = seg_key(msg.get("seg"), c.seg)
            before = w.lights()
            boxes = w.mailboxes()
            res = w.apply_op(c.by, c.id, msg, key=key)
            if not res["ok"]:
                c.send({"t": "module", "ok": False, "op": msg.get("op"), "rid": msg.get("rid"), "uid": msg.get("uid"), "seg": seg_ij(key), "reason": res["reason"]})
                return
            sg = w.seg(key)
            for ev in res["events"]:
                sg.broadcast(ev)   # nur an Spieler dieses Segments; die anderen bekommen den Stand beim Betreten
                if c.seg != key:
                    c.send(dict(ev))   # T213: der Absender steht woanders - er bekommt die Antwort trotzdem (mit seg, sein Client wendet sie dort nicht an)
                pc = ev.get("piece") or {}
                if ev.get("op") in ("place", "replace") and pc.get("id") == "incense":   # T166: Raeucherwerk brennt ab jetzt INCENSE_S s
                    sg.incense[int(pc["uid"])] = (float(pc["pos"][0]), float(pc["pos"][2]), time.monotonic())
            w.pending.append({"by": c.by, "by_id": c.id, "msg": dict(msg), "uid": res.get("uid"), "seg": key})
            w.schedule_save()
            after = w.lights()
            if after != before:   # T323: ein Leuchtturm kam dazu, ging oder wurde verschoben - alle erfahren es, in jedem Segment
                w.broadcast({"t": "lights", "list": after})
            after = w.mailboxes()
            if after != boxes:   # T500: ein Briefkasten kam dazu oder ging - alle bekommen die neue Empfaengerliste
                w.broadcast({"t": "mailboxes", "list": after})


class Hub(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True

    request_queue_size = 128

    def __init__(self, addr, worlds, data_root=None, mods=None, create_pw=""):
        self.worlds = worlds
        self.data_root = Path(data_root) if data_root is not None else stage1.HERE / "data"   # T350
        self.mods = mods
        self.create_pw = create_pw
        self.create_lock = threading.Lock()
        self.deleted_names = set()   # T404: seit dem Start geloeschte Weltnamen (klein geschrieben), fuer die Meldung beim Beitritt
        self.conn_lock = threading.Lock()   # T232: Verbindungszaehler, Anmeldefristen, Bremse (eigene Sperre, nie unter der Welt-Sperre warten)
        self.conns = 0
        self.full_n = 0
        self.pending = {}                   # Socket -> Frist der Anmeldung (monotonic)
        self.brake = {}                     # IP -> {"fails": [Zeiten], "until": Zeit}
        Handler.hub = self
        super().__init__(addr, Handler)

    def process_request(self, request, client_address):
        """T232: Verbindungsgrenze. Ueber MAX_CONN: Meldung und schliessen, ohne Thread."""
        with self.conn_lock:
            full = self.conns >= MAX_CONN
            if not full:
                self.conns += 1
                self.pending[request] = time.monotonic() + LOGIN_S
            else:
                self.full_n += 1
                n = self.full_n
        if full:
            try:
                request.settimeout(1.0)
                request.sendall(b'{"t":"reject","reason":"Server voll"}\n')
            except OSError:
                pass
            self.shutdown_request(request)
            if n == 1 or n % 100 == 0:
                sys.stderr.write("%s VERBINDUNG abgewiesen: Server voll (%d Verbindungen, %d abgewiesen)\n" % (time.strftime("%H:%M:%S"), MAX_CONN, n))
                sys.stderr.flush()
            return
        try:
            super().process_request(request, client_address)
        except Exception:
            self.drop_conn(request)
            raise

    # --- T350: Welten auflisten und anlegen ---
    def world_list(self):
        ws = self.worlds
        return {"t": "worlds", "worlds": [{"name": n, "players": len(ws[n].clients)} for n in sorted(ws, key=str.lower)],
                "max": MAX_WORLDS, "can_create": bool(self.create_pw)}

    def create_world(self, msg, ip):
        """Legt eine Welt an: Ordner + save.json (Skelett mit Seed und Weltform), Zugang in hub_worlds.json. Jeder Fehlschlag aendert nichts.
        Antwort {t: world_create, ok, reason, worlds}."""
        def no(reason):
            return dict(self.world_list(), t="world_create", ok=False, reason=reason)
        left = self.brake_left(ip)
        if left > 0:
            self.brake_log(ip, msg, "Anlegen gesperrt (noch %d s)" % math.ceil(left))
            return no("Zu viele Versuche - gesperrt fuer %d s" % math.ceil(left))
        name = msg.get("welt")
        err = world_name_error(name)
        if err:
            return no(err)
        if not self.create_pw:
            return no("Rechte fehlen: auf diesem Hub ist das Anlegen von Welten nicht freigegeben (PW_CREATE_PW in der .env des Hubs)")
        if not hmac.compare_digest(str(msg.get("anlege_pw", "")).encode(), self.create_pw.encode()):
            self.brake_fail(ip, {"welt": name, "name": msg.get("name", "")}, "Anlege-Passwort falsch")
            return no("Rechte fehlen: Anlege-Passwort falsch")
        pw = msg.get("passwort")
        if not isinstance(pw, str) or len(pw) < PW_MIN_LEN:
            return no("Passwort zu kurz (mindestens %d Zeichen)" % PW_MIN_LEN)
        seed = msg.get("seed")
        gen = msg.get("gen")
        if isinstance(seed, bool) or not isinstance(seed, int) or not isinstance(gen, dict) or not gen:
            return no("Weltform fehlt (seed, gen)")
        try:
            json.dumps(gen, allow_nan=False)
        except (TypeError, ValueError):
            return no("Weltform ungueltig")
        with self.create_lock:
            ws = self.worlds
            if any(n.lower() == name.lower() for n in ws):
                return no("Name vergeben: es gibt schon eine Welt '%s'" % next(n for n in ws if n.lower() == name.lower()))
            root = self.data_root.resolve()
            if root.is_dir() and any(p.name.lower() == name.lower() for p in root.iterdir()):
                return no("Name vergeben: auf dem Hub liegt schon ein Ordner '%s'" % name)
            if len(ws) >= MAX_WORLDS:
                return no("Hub ist voll: hoechstens %d Welten - bitte eine bestehende Welt nehmen" % MAX_WORLDS)
            d = (root / name).resolve()
            if d.parent != root:
                return no("Weltname ungueltig")
            salt = secrets.token_bytes(16)
            entry = {"salt": salt.hex(), "hash": pw_hash(pw, salt), "angelegt": int(time.time()), "von": str(msg.get("name", ""))[:24]}
            reg = load_created(root)
            reg[name] = entry
            try:
                st = skeleton(seed, gen)
                d.mkdir(parents=True)
                stage1.atomic_write(d / "save.json", json.dumps(st, ensure_ascii=False).encode())
                save_created(root, reg)
                w = HubWorld(stage1.World(name, "", root), self.mods)
                w.access = {"salt": entry["salt"], "hash": entry["hash"]}
                w.ensure_lease()
            except Exception:
                shutil.rmtree(d, ignore_errors=True)   # nichts halb Angelegtes stehen lassen
                reg.pop(name, None)
                try:
                    save_created(root, reg)
                except OSError:
                    pass
                sys.stderr.write("%s FEHLER Anlegen %s\n%s" % (time.strftime("%H:%M:%S"), name, traceback.format_exc()))
                sys.stderr.flush()
                return no("Anlegen auf dem Hub fehlgeschlagen - bitte spaeter erneut versuchen")
            self.worlds = dict(ws, **{name: w})   # neues Dict statt Aenderung: Ticker und Beitritte iterieren ohne Sperre
        sys.stderr.write("%s WELT ANGELEGT %s von %s (Seed %d, %d von %d Welten)\n" % (time.strftime("%H:%M:%S"), name, entry["von"] or "?", seed, len(self.worlds), MAX_WORLDS))
        sys.stderr.flush()
        return dict(self.world_list(), t="world_create", ok=True, reason="", welt=name)

    def delete_world(self, msg, ip):
        """T404: Loescht eine auf dem Hub ANGELEGTE Welt (Eintrag in hub_worlds.json und Datenordner). Verlangt das Anlege-Passwort (PW_CREATE_PW),
        nicht das Welt-Passwort. Nie: Welt mit Mitspielern, letzte Welt, Welt aus der .env. Jeder Fehlschlag aendert nichts.
        Antwort {t: world_delete, ok, reason, worlds, welt}."""
        def no(reason):
            return dict(self.world_list(), t="world_delete", ok=False, reason=reason)
        left = self.brake_left(ip)
        if left > 0:
            self.brake_log(ip, msg, "Loeschen gesperrt (noch %d s)" % math.ceil(left))
            return no("Zu viele Versuche - gesperrt fuer %d s" % math.ceil(left))
        name = msg.get("welt")
        if not isinstance(name, str) or world_name_error(name):
            return no("Weltname ungueltig")
        if not self.create_pw:
            return no("Rechte fehlen: auf diesem Hub ist das Loeschen von Welten nicht freigegeben (PW_CREATE_PW in der .env des Hubs)")
        if not hmac.compare_digest(str(msg.get("anlege_pw", "")).encode(), self.create_pw.encode()):
            self.brake_fail(ip, {"welt": name, "name": msg.get("name", "")}, "Anlege-Passwort falsch (Loeschen)")
            return no("Rechte fehlen: Anlege-Passwort falsch")
        with self.create_lock:
            ws = self.worlds
            w = ws.get(name)
            if w is None:
                return no("Diese Welt gibt es nicht (mehr)")
            root = self.data_root.resolve()
            reg = load_created(root)
            if len(ws) <= 1:
                return no("Das ist die letzte Welt")
            if name not in reg:
                return no("Diese Welt ist fest im Hub eingerichtet (.env) und laesst sich hier nicht loeschen")
            with w.lock:
                n = len(w.clients)
                if n > 0:
                    return no("Es spielen noch %d Mitspieler - erst rausgehen lassen" % n)
                d = (root / name).resolve()
                if d.parent != root:
                    return no("Weltname ungueltig")
                w.deleted = True   # ab jetzt: kein Speichern, keine Sperre, kein Beitritt
                if w.save_timer is not None:
                    w.save_timer.cancel()
                    w.save_timer = None
                w.dirty = False
                try:
                    w.release_lease()
                    reg.pop(name, None)
                    save_created(root, reg)
                    shutil.rmtree(d)
                except Exception:
                    w.deleted = False
                    sys.stderr.write("%s FEHLER Loeschen %s\n%s" % (time.strftime("%H:%M:%S"), name, traceback.format_exc()))
                    sys.stderr.flush()
                    return no("Loeschen auf dem Hub fehlgeschlagen - bitte spaeter erneut versuchen")
            self.worlds = {k: v for k, v in ws.items() if k != name}   # neues Dict (wie beim Anlegen)
            self.deleted_names.add(name.lower())
        sys.stderr.write("%s WELT GELOESCHT %s (%d Welten uebrig)\n" % (time.strftime("%H:%M:%S"), name, len(self.worlds)))
        sys.stderr.flush()
        return dict(self.world_list(), t="world_delete", ok=True, reason="", welt=name)

    def drop_conn(self, request):
        with self.conn_lock:
            self.conns -= 1
            self.pending.pop(request, None)

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.drop_conn(request)

    def logged_in(self, request):
        with self.conn_lock:
            self.pending.pop(request, None)

    def reap_login(self):
        """T232: Verbindungen, die sich nicht rechtzeitig angemeldet haben, trennen (auch wenn sie tropfenweise senden)."""
        now = time.monotonic()
        with self.conn_lock:
            late = [s for s, t in self.pending.items() if t < now]
            for s in late:
                del self.pending[s]
        for s in late:
            try:
                s.shutdown(2)
            except OSError:
                pass

    # --- Passwort-Bremse (T232) ---
    def brake_left(self, ip):
        now = time.monotonic()
        with self.conn_lock:
            b = self.brake.get(ip)
            return max(0.0, b["until"] - now) if b else 0.0

    def brake_log(self, ip, msg, what):
        sys.stderr.write("%s ANMELDUNG fehlgeschlagen: ip=%s welt=%s name=%s - %s\n"   # nie das Passwort
                         % (time.strftime("%H:%M:%S"), ip, str(msg.get("welt", ""))[:24], str(msg.get("name", ""))[:24], what))
        sys.stderr.flush()

    def brake_fail(self, ip, msg, what):
        now = time.monotonic()
        with self.conn_lock:
            for k in [k for k, b in self.brake.items() if b["until"] < now and not b["fails"]]:   # Eintraege aufraeumen
                del self.brake[k]
            b = self.brake.setdefault(ip, {"fails": [], "until": 0.0})
            b["fails"] = [t for t in b["fails"] if now - t < BRAKE_WINDOW_S] + [now]
            locked = len(b["fails"]) >= BRAKE_N
            if locked:
                b["until"], b["fails"] = now + BRAKE_LOCK_S, []
        self.brake_log(ip, msg, what + (" - IP %d s gesperrt" % BRAKE_LOCK_S if locked else ""))


def load_created(root):
    """T350: angelegte Welten {name: {salt, hash, angelegt, von}} aus PW_DATA/hub_worlds.json ({} ohne Datei)."""
    try:
        d = json.loads((Path(root) / CREATED_FILE).read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def save_created(root, reg):
    p = Path(root) / CREATED_FILE
    tmp = p.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)   # nur der Hub liest sie
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(reg, f, ensure_ascii=False, indent=1)
    os.chmod(tmp, 0o600)
    os.replace(tmp, p)


def note_lease(w, ok):
    """Zaehlt Fehlschlaege beim Halten der Stufe-1-Sperre. Ab 3 in Folge: laute Warnung und keine neuen Joins, bis es wieder klappt."""
    if ok:
        if w.lease_failures >= 3:
            sys.stderr.write("%s %s: Sperre wird wieder gehalten - Joins wieder freigegeben\n" % (time.strftime("%H:%M:%S"), w.name))
            sys.stderr.flush()
        w.lease_failures = 0
        w.blocked = False
        return
    w.lease_failures += 1
    if w.lease_failures == 3:
        w.blocked = True
        sys.stderr.write("%s WARNUNG %s: Stufe-1-Sperre konnte 3x nacheinander nicht geschrieben werden - KEINE neuen Joins mehr, bis es wieder klappt\n"
                         % (time.strftime("%H:%M:%S"), w.name))
        sys.stderr.flush()


def ticker(hub):
    last_time = 0.0
    last_lease = time.monotonic()
    tick_errors = 0
    while True:
        time.sleep(POS_TICK_S)
        try:
            hub.reap_login()
            for w in list(hub.worlds.values()):
                with w.lock:
                    moved = [c.pos for c in w.clients.values() if c.pos is not None and not c.pos_sent]
                    if moved:
                        for c in w.clients.values():
                            c.pos_sent = True
                        for c in list(w.clients.values()):
                            mine = seg_ij(c.seg)   # T188a: nur Mitspieler im selben Segment
                            others = [p for p in moved if p["id"] != c.id and p.get("seg", [0, 0]) == mine]
                            if others:
                                c.send({"t": "pos", "players": others})
                    w.stat_tick()
                    w.creatures_tick()
                    w.burn_tick()
                    w.ponies_tick()
                    w.vote_tick()
                    w.trade_tick()
                    if time.monotonic() - last_time >= TIME_TICK_S and w.clients:
                        w.broadcast({"t": "time", **w.game_time()})
            if time.monotonic() - last_time >= TIME_TICK_S:
                last_time = time.monotonic()
            if time.monotonic() - last_lease >= LEASE_REFRESH_S:
                last_lease = time.monotonic()
                for w in list(hub.worlds.values()):
                    try:
                        w.ensure_lease()
                        note_lease(w, True)
                    except Exception:
                        sys.stderr.write("%s FEHLER %s: ensure_lease fehlgeschlagen\n%s" % (time.strftime("%H:%M:%S"), w.name, traceback.format_exc()))
                        sys.stderr.flush()
                        note_lease(w, False)
        except Exception:   # der Ticker darf nie still sterben (Positionen, Zeit, Sperre haengen daran)
            tick_errors += 1
            if tick_errors <= 3 or tick_errors % 100 == 0:
                sys.stderr.write("%s FEHLER Ticker (%d. Fehler, laeuft weiter)\n%s" % (time.strftime("%H:%M:%S"), tick_errors, traceback.format_exc()))
                sys.stderr.flush()


def main():
    env = stage1.load_env(stage1.HERE / ".env")
    import os
    env.update({k: v for k, v in os.environ.items() if k.startswith(("PW_", "WORLD_"))})
    root = Path(env.get("PW_DATA", stage1.HERE / "data"))
    mods = load_modules(env.get("PW_MODULES", stage1.HERE / "modules.json"))
    worlds = {k[6:]: HubWorld(stage1.World(k[6:], v, root), mods) for k, v in env.items() if k.startswith("WORLD_") and v}
    for name, acc in load_created(root).items():   # T350: auf dem Hub angelegte Welten (Zugang als Hash, nicht in der .env)
        if world_name_error(name) or any(n.lower() == name.lower() for n in worlds) or not isinstance(acc, dict) or "salt" not in acc or "hash" not in acc:
            sys.stderr.write("WARNUNG angelegte Welt '%s' uebersprungen (Name ungueltig, doppelt oder Eintrag kaputt)\n" % str(name)[:40])
            continue
        hw = HubWorld(stage1.World(name, "", root), mods)
        hw.access = {"salt": acc["salt"], "hash": acc["hash"]}
        worlds[name] = hw
    if not worlds:
        sys.exit("Keine Welt konfiguriert: in .env eine Zeile WORLD_<name>=<passwort> eintragen")
    bind = env.get("PW_BIND") or stage1.tailscale_ip()
    if not bind:
        sys.exit("PW_BIND nicht gesetzt und kein Tailscale gefunden - starte nicht auf 0.0.0.0")
    port = int(env.get("PW_HUB_PORT", "8766"))
    hub = Hub((bind, port), worlds, root, mods, env.get("PW_CREATE_PW", ""))
    for w in worlds.values():
        if not w.ensure_lease():
            sys.stderr.write("WARNUNG %s: Stufe-1-Sperre ist belegt - Beitritt erst nach Ablauf moeglich\n" % w.name)
    threading.Thread(target=ticker, args=(hub,), daemon=True).start()

    def stop(*_):
        threading.Thread(target=hub.shutdown, daemon=True).start()
    signal.signal(signal.SIGTERM, stop)
    sys.stderr.write("procworld-hub %s auf %s:%d, Welten: %s\n" % (HUB_VERSION, bind, port, ", ".join(sorted(worlds))))
    sys.stderr.flush()
    try:
        hub.serve_forever()
    except KeyboardInterrupt:
        pass
    for w in hub.worlds.values():   # T350: auch die zur Laufzeit angelegten
        if w.state:
            w.dirty = True      # T134/T188a: beim Beenden Herden, Kreaturen und Beute aller Segmente sichern
        w.save()
        w.release_lease()


if __name__ == "__main__":
    main()
