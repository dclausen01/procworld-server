#!/usr/bin/env python3
"""procworld Welt-Server, Stufe 1: haelt je Welt einen Spielstand und eine Sperre.

Nur Python-Standardbibliothek. Konfiguration ueber .env (siehe .env.example)
oder Umgebungsvariablen:
  PW_BIND   Adresse (Pflicht-Default: Tailscale-IPv4, nie 0.0.0.0 ohne Absicht)
  PW_PORT   Port (8765)
  PW_DATA   Datenverzeichnis (./data)
  WORLD_<name>=<passwort>   eine Zeile je Welt
"""
import contextlib
import fcntl
import hashlib
import hmac
import json
import os
import secrets
import shutil
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

VERSION = "1.0.0"
HISTORY_MAX = 10
MAX_SAVE_BYTES = 64 * 1024 * 1024
MAX_LEASE_MIN = 240
HERE = Path(__file__).resolve().parent


def load_env(path):
    env = {}
    if path.is_file():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip()
    return env


class World:
    def __init__(self, name, password, root):
        self.name = name
        self.password = password
        self.dir = root / name
        self.dir.mkdir(parents=True, exist_ok=True)
        (self.dir / "history").mkdir(exist_ok=True)
        self.lock = threading.Lock()
        self.lease = self._read_lease()

    # --- Sperre: die Datei lease.json ist die einzige Wahrheit (Hub und HTTP-Dienst lesen und schreiben sie, T114) ---
    @contextlib.contextmanager
    def xlock(self):
        """Prozessuebergreifende Sperre (flock) plus Thread-Sperre fuer alles, was lease.json oder save.json schreibt."""
        with self.lock:
            fd = open(self.dir / ".lock", "a+")
            try:
                fcntl.flock(fd, fcntl.LOCK_EX)
                yield
            finally:
                fcntl.flock(fd, fcntl.LOCK_UN)
                fd.close()

    def _read_lease(self):
        p = self.dir / "lease.json"
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            if d.get("expires", 0) > time.time():
                return d
        except (OSError, ValueError):
            pass
        return None

    def _write_lease(self):
        p = self.dir / "lease.json"
        if self.lease:
            atomic_write(p, json.dumps(self.lease).encode())
        elif p.exists():
            p.unlink()

    def active_lease(self):
        self.lease = self._read_lease()
        return self.lease

    # --- Spielstand ---
    @property
    def save_path(self):
        return self.dir / "save.json"

    def meta_path(self):
        return self.dir / "meta.json"

    def rev(self):
        """Revision des Spielstands (T116): 0 = noch keiner; wird bei jedem Schreiben um 1 erhoeht (PUT und Hub)."""
        r = self.read_meta().get("rev")
        if r is None:
            return 1 if self.save_path.is_file() else 0
        return int(r)

    def bump_rev(self, meta, current):
        """Neue Revision (current + 1; `current` = w.rev() VOR dem Schreiben von save.json) in `meta` eintragen und meta.json schreiben.
        Der Aufrufer haelt xlock. Gibt die neue Revision."""
        meta["rev"] = current + 1
        atomic_write(self.meta_path(), json.dumps(meta).encode())
        return meta["rev"]

    def read_meta(self):
        try:
            return json.loads(self.meta_path().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}


def prune_history(hist, max_n=None):
    """Zeitbasiert ausduennen (T116): hoechstens max_n Staende; solange es geht bleibt je Kalenderstunde mindestens einer.
    Entfernt wird der aelteste Stand einer Stunde, die mehrfach vertreten ist; gibt es keine, der aelteste ueberhaupt."""
    max_n = HISTORY_MAX if max_n is None else max_n
    files = sorted(Path(hist).glob("save-*.json"))   # Name beginnt mit YYYYmmdd-HHMMSS: Namensreihenfolge = Zeitfolge
    while len(files) > max_n:
        per_hour = {}
        for f in files:
            per_hour[f.name[5:16]] = per_hour.get(f.name[5:16], 0) + 1
        victim = next((f for f in files if per_hour[f.name[5:16]] > 1), files[0])
        victim.unlink()
        files.remove(victim)


def atomic_write(path, data):
    tmp = path.with_name(path.name + ".tmp")
    try:
        with open(tmp, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:   # T232: keine .tmp-Reste, wenn das Schreiben scheitert (Platte voll, Abbruch)
        try:
            tmp.unlink()
        except OSError:
            pass
        raise


def extract_meta(data):
    """Weltform/Seed/Version best effort aus dem Spielstand (Server bleibt dumm)."""
    try:
        d = json.loads(data)
    except ValueError:
        return {}
    if not isinstance(d, dict):
        return {}
    out = {}
    for key in ("seed", "world_seed", "version", "save_version", "weltform", "world_shape", "shape"):
        if key in d and isinstance(d[key], (str, int, float)):
            out[key] = d[key]
    return out


class Handler(BaseHTTPRequestHandler):
    server_version = "procworld-server/" + VERSION
    worlds = {}

    def log_message(self, fmt, *args):
        sys.stderr.write("%s %s - %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), self.address_string(), fmt % args))
        sys.stderr.flush()

    # --- Helfer ---
    def send_json(self, code, obj, extra=None):
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def read_body(self):
        try:
            n = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            n = -1
        if n < 0 or n > MAX_SAVE_BYTES:
            self.send_json(413 if n > 0 else 400, {"error": "Body fehlt oder zu gross"})
            return None
        return self.rfile.read(n) if n else b""

    def pick_world(self, needs_auth=True):
        q = parse_qs(urlparse(self.path).query)
        name = (q.get("welt") or [None])[0]
        if name is None:
            if len(self.worlds) == 1:
                name = next(iter(self.worlds))
            else:
                self.send_json(400, {"error": "Parameter welt fehlt", "welten": sorted(self.worlds)})
                return None
        w = self.worlds.get(name)
        if w is None:
            self.send_json(404, {"error": "Unbekannte Welt"})
            return None
        if needs_auth:
            auth = self.headers.get("Authorization", "")
            given = auth[7:] if auth.startswith("Bearer ") else ""
            if not hmac.compare_digest(given.encode(), w.password.encode()):
                self.send_json(401, {"error": "Passwort falsch"})
                return None
        return w

    def lease_ok(self, w):
        lease = w.active_lease()
        tok = self.headers.get("X-Lease-Token", "")
        return bool(lease and tok and hmac.compare_digest(tok.encode(), lease["token"].encode()))

    def route(self):
        return urlparse(self.path).path.rstrip("/") or "/"

    # --- Endpunkte ---
    def do_GET(self):
        r = self.route()
        if r == "/health":
            return self.send_json(200, {"ok": True, "version": VERSION, "welten": sorted(self.worlds)})
        if r == "/meta":
            w = self.pick_world()
            if not w:
                return
            with w.lock:
                lease = w.active_lease()
                m = w.read_meta()
                m.update({
                    "rev": w.rev(),
                    "welt": w.name,
                    "hat_stand": w.save_path.is_file(),
                    "gesperrt": bool(lease),
                    "gesperrt_von": lease["name"] if lease else None,
                    "hub": bool(lease and lease.get("owner") == "hub"),   # T119: der Hub haelt die Welt (Menue: ueber Mitspielen verbinden)
                    "sperre_rest_s": max(0, int(lease["expires"] - time.time())) if lease else 0,
                })
            return self.send_json(200, m)
        if r == "/save":
            w = self.pick_world()
            if not w:
                return
            with w.lock:
                if not w.save_path.is_file():
                    return self.send_json(404, {"error": "Noch kein Spielstand"})
                data = w.save_path.read_bytes()
                rev = w.rev()
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("X-Save-Sha256", hashlib.sha256(data).hexdigest())
            self.send_header("X-Rev", str(rev))
            self.end_headers()
            self.wfile.write(data)
            return
        self.send_json(404, {"error": "Unbekannter Endpunkt"})

    def do_POST(self):
        r = self.route()
        if r not in ("/lease", "/lease/renew"):
            return self.send_json(404, {"error": "Unbekannter Endpunkt"})
        w = self.pick_world()
        if not w:
            return
        body = self.read_body()
        if body is None:
            return
        try:
            req = json.loads(body or b"{}")
            name = str(req.get("name", "")).strip()[:40]
            minutes = float(req.get("minuten", 30))
        except (ValueError, AttributeError, TypeError):
            return self.send_json(400, {"error": "JSON mit name und minuten erwartet"})
        if not name or not (0 < minutes <= MAX_LEASE_MIN):
            return self.send_json(400, {"error": "name fehlt oder minuten ausserhalb 0..%d" % MAX_LEASE_MIN})
        if name.lower() == "hub":   # T119: der Name gehoert dem Hub; seine Sperre erkennt man am Feld owner, nicht am Namen
            return self.send_json(400, {"error": "Der Name 'Hub' ist reserviert"})
        with w.xlock():
            lease = w.active_lease()
            if r == "/lease/renew":
                # Verlaengern != Holen (T116): nur mit gueltigem Token; sonst 410, ein neues Token gibt es nur ueber den vollen Ablauf.
                if not lease or not self.lease_ok(w):
                    return self.send_json(410, {"error": "Sperre abgelaufen"})
                w.lease = {"name": lease["name"], "token": lease["token"], "expires": time.time() + minutes * 60}
                w._write_lease()
                return self.send_json(200, {"token": lease["token"], "name": lease["name"], "sperre_rest_s": int(minutes * 60)})
            if lease:
                rest = max(1, int(lease["expires"] - time.time()))
                if lease.get("owner") == "hub":   # T114/T119: der Hub haelt die Welt, solange er laeuft
                    return self.send_json(409, {"error": "Welt läuft im Hub – bitte über Mitspielen verbinden",
                                                "gesperrt_von": "Hub", "hub": True, "sperre_rest_s": rest}, {"Retry-After": str(rest)})
                return self.send_json(409, {"error": "Welt ist besetzt", "gesperrt_von": lease["name"],
                                            "sperre_rest_s": rest}, {"Retry-After": str(rest)})
            token = secrets.token_hex(16)
            w.lease = {"name": name, "token": token, "expires": time.time() + minutes * 60}
            w._write_lease()
            self.log_message("Sperre %s fuer %s (%.0f min)", w.name, name, minutes)
        self.send_json(200, {"token": token, "name": name, "sperre_rest_s": int(minutes * 60), "rev": w.rev()})

    def do_PUT(self):
        if self.route() != "/save":
            return self.send_json(404, {"error": "Unbekannter Endpunkt"})
        w = self.pick_world()
        if not w:
            return
        with w.xlock():
            if not self.lease_ok(w):
                return self.send_json(403, {"error": "Keine gueltige Sperre"})
        body = self.read_body()  # ausserhalb der Welt-Sperre lesen (langsame Clients)
        if body is None:
            return
        try:
            json.loads(body)
        except ValueError:
            return self.send_json(400, {"error": "Spielstand ist kein gueltiges JSON"})
        with w.xlock():
            if not self.lease_ok(w):  # Sperre koennte beim Hochladen abgelaufen sein
                return self.send_json(403, {"error": "Keine gueltige Sperre"})
            cur = w.rev()
            im = self.headers.get("If-Match")
            if im is None:
                if cur > 0:
                    return self.send_json(428, {"error": "If-Match fehlt (Revision des geladenen Stands angeben)", "rev": cur})
            else:
                try:
                    want = int(im.strip().strip('"'))
                except ValueError:
                    return self.send_json(400, {"error": "If-Match muss eine Zahl sein"})
                if want != cur:
                    self.log_message("Stand %s: PUT mit rev %d abgelehnt (Server rev %d)", w.name, want, cur)
                    return self.send_json(409, {"error": "Stand veraltet", "rev": cur})
            if w.save_path.is_file():
                stamp = time.strftime("%Y%m%d-%H%M%S")
                dst = w.dir / "history" / ("save-%s-%d.json" % (stamp, time.time_ns() % 1000000))
                shutil.copy2(w.save_path, dst)
                prune_history(w.dir / "history")
            atomic_write(w.save_path, body)
            meta = extract_meta(body)
            meta.update({"zuletzt_von": w.lease["name"], "zuletzt_zeit": int(time.time()),
                         "bytes": len(body), "sha256": hashlib.sha256(body).hexdigest()})
            new_rev = w.bump_rev(meta, cur)
            self.log_message("Stand %s von %s: %d Bytes, rev %d", w.name, w.lease["name"], len(body), new_rev)
        self.send_json(200, {"ok": True, "bytes": len(body), "sha256": meta["sha256"], "rev": new_rev})

    def do_DELETE(self):
        if self.route() != "/lease":
            return self.send_json(404, {"error": "Unbekannter Endpunkt"})
        w = self.pick_world()
        if not w:
            return
        with w.xlock():
            if not self.lease_ok(w):
                return self.send_json(403, {"error": "Keine gueltige Sperre"})
            self.log_message("Sperre %s frei (%s)", w.name, w.lease["name"])
            w.lease = None
            w._write_lease()
        self.send_json(200, {"ok": True})


def tailscale_ip():
    try:
        out = subprocess.run(["tailscale", "ip", "-4"], capture_output=True, text=True, timeout=5)
        ip = out.stdout.split()[0] if out.returncode == 0 and out.stdout.split() else None
        return ip
    except (OSError, subprocess.SubprocessError):
        return None


def main():
    env = load_env(HERE / ".env")
    env.update({k: v for k, v in os.environ.items() if k.startswith(("PW_", "WORLD_"))})
    root = Path(env.get("PW_DATA", HERE / "data"))
    worlds = {k[6:]: World(k[6:], v, root) for k, v in env.items() if k.startswith("WORLD_") and v}
    if not worlds:
        sys.exit("Keine Welt konfiguriert: in .env eine Zeile WORLD_<name>=<passwort> eintragen")
    bind = env.get("PW_BIND") or tailscale_ip()
    if not bind:
        sys.exit("PW_BIND nicht gesetzt und kein Tailscale gefunden - starte nicht auf 0.0.0.0")
    port = int(env.get("PW_PORT", "8765"))
    Handler.worlds = worlds
    srv = ThreadingHTTPServer((bind, port), Handler)
    sys.stderr.write("procworld-server %s auf %s:%d, Welten: %s\n" % (VERSION, bind, port, ", ".join(sorted(worlds))))
    sys.stderr.flush()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
