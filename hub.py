#!/usr/bin/env python3
"""procworld Hub, Stufe 2: Anwesenheit, Positionen, Chat, Module. TCP, eine Zeile JSON je Nachricht.

Nur Python-Standardbibliothek. Konfiguration wie server.py (.env / Umgebung):
  PW_BIND, PW_HUB_PORT (8766), PW_DATA, WORLD_<name>=<passwort>
Der Hub ist Autoritaet ueber die Module und schreibt data/<welt>/save.json im Format von Stufe 1 fort.
Inventar, Kreaturen usw. bleiben bei den Clients. Siehe docs/multiplayer-stufe2.md im Spielrepo.
"""
import hashlib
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
from pathlib import Path

import server as stage1   # atomic_write, load_env, tailscale_ip, HISTORY_MAX (gleiche Ablage wie Stufe 1)

HUB_VERSION = "1.0.0"
PROTOCOL = 1
MAX_CHAT = 200
MAX_LINE = 64 * 1024
POS_TICK_S = 0.05          # gebuendelte Weitergabe (20 Hz), Clients senden ~10 Hz
TIME_TICK_S = 1.0
SAVE_DELAY_S = 2.0
LEASE_TTL_S = 60.0      # Hub-Sperre; wird alle LEASE_REFRESH_S erneuert, faellt nach einem Absturz von selbst weg
LEASE_REFRESH_S = 15.0
HOURS_PER_SECOND = 24.0 / 7200.0   # wie TimeOfDay im Spiel (DAY_SECONDS = 7200)
CELL_EPS = 0.05                    # gleiche Zelle: gleiches Modul, Abstand < 5 cm, gleiche Drehung
COLORS = ["#e6194b", "#3cb44b", "#4363d8", "#f58231", "#911eb4", "#46f0f0", "#f032e6", "#bcf60c"]
STATES = ("walk", "swim", "sit", "climb", "boat")


def skeleton(seed, gen):
    """Kleinster Spielstand, den Savegame.parse im Spiel akzeptiert (Stufe-1-Format)."""
    return {"version": 2, "seed": seed, "gen": gen, "player": {"pos": [0, 0, 0], "yaw": 0.0, "pitch": 0.0},
            "hour": 9.0, "day": 0, "inventory": {}, "builder": {"pieces": [], "next_uid": 0},
            "gathering": {"nodes": 0, "regrow": [], "regrow_keys": []}, "poi": {"discovered": []},
            "funde": [], "quest": {}}


def num(v, lo=-1e7, hi=1e7):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v or not (lo <= v <= hi):
        raise ValueError("Zahl ausserhalb des Bereichs")
    return float(v)


class HubWorld:
    def __init__(self, base: stage1.World):
        self.base = base
        self.name = base.name
        self.lock = threading.RLock()
        self.clients = {}        # id -> Client
        self.next_id = 1
        self.state = None        # Spielstand-Dict, None = noch keine Welt
        self.clock_ref = time.monotonic()
        self.save_timer = None
        self.dirty = False
        self.file_hash = None    # Hash von save.json beim letzten Lesen/Schreiben durch den Hub (T114)
        self.lease_token = secrets.token_hex(16)
        self.has_lease = False
        self.load_from_disk(initial=True)
        self.clock_ref = time.monotonic()
        self.hour0 = float(self.state.get("hour", 9.0)) if self.state else 9.0
        self.day0 = int(self.state.get("day", 0)) if self.state else 0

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
        self.dirty = False
        self.hour0 = float(state.get("hour", 9.0))
        self.day0 = int(state.get("day", 0))
        self.clock_ref = time.monotonic()
        return True

    def ensure_lease(self):
        """Haelt die Stufe-1-Sperre ("Hub"), solange der Hub laeuft. Fremde, aktive Sperre bleibt unberuehrt."""
        with self.base.xlock():
            cur = self.base._read_lease()
            if cur and cur["name"] != "Hub":
                self.has_lease = False
                return False
            self.base.lease = {"name": "Hub", "token": self.lease_token, "expires": time.time() + LEASE_TTL_S}
            self.base._write_lease()
            self.has_lease = True
            return True

    def release_lease(self):
        with self.base.xlock():
            cur = self.base._read_lease()
            if cur and cur["name"] == "Hub" and cur["token"] == self.lease_token:
                self.base.lease = None
                self.base._write_lease()
            self.has_lease = False

    # --- Spielzeit ---
    def game_time(self):
        total = self.day0 * 24.0 + self.hour0 + (time.monotonic() - self.clock_ref) * HOURS_PER_SECOND
        return {"day": int(total // 24), "hour": round(total % 24.0, 4)}

    # --- Module ---
    def pieces(self):
        return self.state["builder"]["pieces"]

    def piece(self, uid):
        for p in self.pieces():
            if p["uid"] == uid:
                return p
        return None

    def schedule_save(self):
        self.dirty = True
        if self.save_timer is None:
            self.save_timer = threading.Timer(SAVE_DELAY_S, self.save)
            self.save_timer.daemon = True
            self.save_timer.start()

    def save(self):
        with self.lock:
            self.save_timer = None
            if not self.state or not self.dirty:
                return
            sp = self.base.save_path
            with self.base.xlock():
                if sp.is_file() and self.sha(sp.read_bytes()) != self.file_hash:
                    # Jemand anderes hat save.json veraendert: NICHT ueberschreiben, laut melden, Stand neu laden.
                    sys.stderr.write("%s FREMDER SCHREIBZUGRIFF %s: save.json weicht vom zuletzt gelesenen Stand ab - nicht ueberschrieben, Stand wird neu geladen\n"
                                     % (time.strftime("%H:%M:%S"), self.name))
                    sys.stderr.flush()
                    self.dirty = False
                    self.file_hash = None
                    if self.load_from_disk():
                        self.broadcast(self.resync_msg())
                    return
                gt = self.game_time()
                self.state["hour"], self.state["day"] = gt["hour"], gt["day"]
                data = json.dumps(self.state, ensure_ascii=False).encode()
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
            sys.stderr.write("%s Stand %s gespeichert (%d Module)\n" % (time.strftime("%H:%M:%S"), self.name, len(self.pieces())))
            sys.stderr.flush()

    def resync_msg(self):
        return {"t": "resync", "modules": self.pieces(), "next_uid": self.state["builder"]["next_uid"],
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
        self.name = ""
        self.color = ""
        self.pos = None              # letzte Position (dict)
        self.pos_sent = True
        self.out = queue.Queue(maxsize=2000)
        self.alive = True

    def info(self):
        return {"id": self.id, "name": self.name, "color": self.color}

    def send(self, msg):
        if self.alive:
            try:
                self.out.put_nowait(msg)
            except queue.Full:
                self.alive = False      # Client liest nicht mehr: trennen
                self.close()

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
        self.request.settimeout(60.0)      # Clients senden mindestens alle paar Sekunden (pos/ping)
        wt = threading.Thread(target=c.writer, daemon=True)
        wt.start()
        try:
            self.loop(c)
        except (OSError, ValueError):
            pass
        finally:
            self.leave(c)
            c.out.put(None)
            c.alive = False

    def loop(self, c):
        while c.alive:
            line = self.rfile.readline(MAX_LINE + 1)
            if not line:
                return
            if len(line) > MAX_LINE:
                c.send({"t": "error", "reason": "Zeile zu lang"})
                return
            try:
                msg = json.loads(line)
                if not isinstance(msg, dict):
                    raise ValueError
            except ValueError:
                c.send({"t": "error", "reason": "Kein JSON-Objekt"})
                continue
            t = msg.get("t")
            if c.world is None:
                if t != "join":
                    c.send({"t": "error", "reason": "Zuerst join senden"})
                    continue
                if not self.join(c, msg):
                    return
                continue
            try:
                self.dispatch(c, t, msg)
            except (ValueError, KeyError, TypeError) as e:
                c.send({"t": "error", "reason": "Ungueltige Nachricht (%s): %s" % (t, e)})

    # --- join / leave ---
    def reject(self, c, reason):
        c.send({"t": "reject", "reason": reason})
        time.sleep(0.05)      # Writer-Thread die Zeile noch senden lassen
        return False

    def join(self, c, msg):
        worlds = self.hub.worlds
        name = str(msg.get("name", "")).strip()[:24]
        w = worlds.get(str(msg.get("welt", "")))
        if int(msg.get("protocol", PROTOCOL)) != PROTOCOL:
            return self.reject(c, "Protokollversion passt nicht (Hub %d)" % PROTOCOL)
        if w is None:
            return self.reject(c, "Unbekannte Welt")
        if not hmac.compare_digest(str(msg.get("passwort", "")).encode(), w.base.password.encode()):
            return self.reject(c, "Passwort falsch")
        if not name:
            return self.reject(c, "Name fehlt")
        with w.lock:
            lease = w.base._read_lease()
            if lease and lease["name"] != "Hub" and not w.clients:
                return self.reject(c, "Welt ist per Sperre (Stufe 1) besetzt von %s" % lease["name"])
            if not w.clients:   # 0 -> 1 Spieler: fremde Aenderungen an save.json uebernehmen (T114)
                if w.load_from_disk():
                    sys.stderr.write("%s %s: save.json wurde extern veraendert - neu gelesen (%d Module)\n" % (time.strftime("%H:%M:%S"), w.name, len(w.pieces())))
                    sys.stderr.flush()
            if any(o.name.lower() == name.lower() for o in w.clients.values()):
                return self.reject(c, "Name ist schon in Benutzung")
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
            c.world = w
            c.id = w.next_id
            w.next_id += 1
            c.name = name
            c.color = COLORS[(c.id - 1) % len(COLORS)]
            others = w.roster()
            w.clients[c.id] = c
            c.send({"t": "welcome", "id": c.id, "name": name, "color": c.color, "seed": w.state["seed"],
                    "gen": w.state["gen"], "time": w.game_time(), "hps": HOURS_PER_SECOND,
                    "modules": w.pieces(), "next_uid": w.state["builder"]["next_uid"],
                    "players": others, "hub": HUB_VERSION})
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
            w.broadcast({"t": "players", "event": "leave", "player": c.info(), "players": w.roster()})
            sys.stderr.write("%s %s: %s ging\n" % (time.strftime("%H:%M:%S"), w.name, c.name))
            sys.stderr.flush()
            if not w.clients:
                w.save()      # nach dem letzten Austritt sofort auf die Platte

    # --- Nachrichten ---
    def dispatch(self, c, t, msg):
        w = c.world
        if t == "pos":
            pos = {"id": c.id, "x": num(msg["x"]), "y": num(msg["y"]), "z": num(msg["z"]),
                   "yaw": num(msg.get("yaw", 0.0), -1e4, 1e4), "pitch": num(msg.get("pitch", 0.0), -1e4, 1e4),
                   "st": msg.get("st", "walk") if msg.get("st", "walk") in STATES else "walk"}
            if "ts" in msg:
                pos["ts"] = num(msg["ts"], 0, 1e12)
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
        elif t == "module":
            self.module(c, msg)
        elif t == "ping":
            c.send({"t": "pong", "ts": msg.get("ts")})
        else:
            c.send({"t": "error", "reason": "Unbekannter Typ"})

    def module(self, c, msg):
        w = c.world
        op = msg.get("op")
        rid = msg.get("rid")

        def refuse(reason):
            c.send({"t": "module", "ok": False, "op": op, "rid": rid, "uid": msg.get("uid"), "reason": reason})

        with w.lock:
            pieces = w.pieces()
            if op == "place":
                mid = str(msg["id"])[:40]
                pos = [num(v, -1e5, 1e5) for v in msg["pos"]]
                if len(pos) != 3:
                    raise ValueError("pos braucht 3 Zahlen")
                rot = int(msg.get("rot", 0))
                if not 0 <= rot <= 3:
                    raise ValueError("rot 0..3")
                rep = msg.get("replaces")
                old = None
                if rep is not None and int(rep) >= 0:      # z. B. Tuer ersetzt Wand: erst den Erbauer-Test, dann tauschen
                    old = w.piece(int(rep))
                    if old is None:
                        return refuse("Das zu ersetzende Modul gibt es nicht (mehr)")
                    if old.get("by", "") and old["by"] != c.name:
                        return refuse("Fremdes Modul von %s - nur der Erbauer darf es ersetzen" % old["by"])
                for p in pieces:
                    if p is old:
                        continue
                    if p["id"] == mid and p["rot"] == rot and all(abs(a - b) < CELL_EPS for a, b in zip(p["pos"], pos)):
                        return refuse("Zelle ist schon belegt")
                if old is not None:
                    pieces.remove(old)
                    w.broadcast({"t": "module", "ok": True, "op": "remove", "rid": rid, "uid": old["uid"], "by": c.name, "by_id": c.id, "replaced": True})
                uid = w.state["builder"]["next_uid"]
                w.state["builder"]["next_uid"] = uid + 1
                piece = {"uid": uid, "id": mid, "pos": pos, "rot": rot, "by": c.name}
                for k in ("open", "wax", "honey"):
                    if k in msg:
                        piece[k] = msg[k]
                pieces.append(piece)
                w.broadcast({"t": "module", "ok": True, "op": "place", "rid": rid, "piece": piece, "by": c.name, "by_id": c.id}, skip=None)
            elif op == "remove":
                p = w.piece(int(msg["uid"]))
                if p is None:
                    return refuse("Modul gibt es nicht (mehr)")
                owner = p.get("by", "")
                if owner and owner != c.name:
                    return refuse("Fremdes Modul von %s - nur der Erbauer darf es abreissen" % owner)
                pieces.remove(p)
                w.broadcast({"t": "module", "ok": True, "op": "remove", "rid": rid, "uid": p["uid"], "by": c.name, "by_id": c.id})
            elif op == "set":
                p = w.piece(int(msg["uid"]))
                if p is None:
                    return refuse("Modul gibt es nicht (mehr)")
                changed = {}
                for k in ("open", "wax", "honey"):
                    if k in msg:
                        p[k] = msg[k]
                        changed[k] = msg[k]
                w.broadcast({"t": "module", "ok": True, "op": "set", "rid": rid, "uid": p["uid"], "set": changed, "by": c.name, "by_id": c.id})
            else:
                raise ValueError("op muss place, remove oder set sein")
            w.schedule_save()


class Hub(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, addr, worlds):
        self.worlds = worlds
        Handler.hub = self
        super().__init__(addr, Handler)


def ticker(hub):
    last_time = 0.0
    last_lease = time.monotonic()
    while True:
        time.sleep(POS_TICK_S)
        for w in list(hub.worlds.values()):
            with w.lock:
                moved = [c.pos for c in w.clients.values() if c.pos is not None and not c.pos_sent]
                if moved:
                    for c in w.clients.values():
                        c.pos_sent = True
                    for c in list(w.clients.values()):
                        others = [p for p in moved if p["id"] != c.id]
                        if others:
                            c.send({"t": "pos", "players": others})
                if time.monotonic() - last_time >= TIME_TICK_S and w.clients:
                    w.broadcast({"t": "time", **w.game_time()})
        if time.monotonic() - last_time >= TIME_TICK_S:
            last_time = time.monotonic()
        if time.monotonic() - last_lease >= LEASE_REFRESH_S:
            last_lease = time.monotonic()
            for w in list(hub.worlds.values()):
                w.ensure_lease()


def main():
    env = stage1.load_env(stage1.HERE / ".env")
    import os
    env.update({k: v for k, v in os.environ.items() if k.startswith(("PW_", "WORLD_"))})
    root = Path(env.get("PW_DATA", stage1.HERE / "data"))
    worlds = {k[6:]: HubWorld(stage1.World(k[6:], v, root)) for k, v in env.items() if k.startswith("WORLD_") and v}
    if not worlds:
        sys.exit("Keine Welt konfiguriert: in .env eine Zeile WORLD_<name>=<passwort> eintragen")
    bind = env.get("PW_BIND") or stage1.tailscale_ip()
    if not bind:
        sys.exit("PW_BIND nicht gesetzt und kein Tailscale gefunden - starte nicht auf 0.0.0.0")
    port = int(env.get("PW_HUB_PORT", "8766"))
    hub = Hub((bind, port), worlds)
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
    for w in worlds.values():
        w.save()
        w.release_lease()


if __name__ == "__main__":
    main()
