# procworld Welt-Server

Server für das Spiel *procworld*: der **Hub** (`hub.py`, gleichzeitiges Spielen, TCP, Standardport 8766) und der **Stufe-1-Server**
(`server.py`, Spielstand-Austausch, Port 8765). Beide laufen mit der Python-Standardbibliothek, ohne Pakete, und speichern die Welten
unter `data/<welt>/`.

## 1. Voraussetzungen

- **Python 3.11 oder neuer** (`python3 --version`). Keine weiteren Pakete (`pip install` ist nicht nötig).
- **Tailscale** auf dem Server-Rechner, angemeldet im selben Tailnet wie die Mitspieler (`tailscale ip -4` zeigt die Adresse).
  Der Server bindet nie an `0.0.0.0`, nur an die Tailscale-Adresse (oder die in `PW_BIND` genannte).
- Optional: systemd (nur für den Dauerbetrieb als Dienst).
- Ein Ordner mit Schreibrecht für die Daten (`data/` im Repo, oder ein anderer über `PW_DATA`). `data/` und `.env` stehen in `.gitignore` und landen nie im Repo.

## 2. Start

### Konfiguration (`.env`)

```bash
cp .env.example .env
chmod 600 .env
$EDITOR .env      # mindestens: WORLD_<name>=<passwort>, Beispiel WORLD_hauptwelt=ein-gutes-passwort
```

| Schlüssel | Bedeutung | Standard |
|---|---|---|
| `WORLD_<name>` | eine Zeile je Welt; Name = Ordner unter `data/`, Wert = Passwort | (Pflicht, mindestens eine) |
| `PW_BIND` | Bind-Adresse | `tailscale ip -4` |
| `PW_HUB_PORT` | Port des Hubs | 8766 |
| `PW_PORT` | Port des Stufe-1-Servers | 8765 |
| `PW_DATA` | Datenordner | `data/` neben dem Programm |
| `PW_CREATE_PW` | Anlege-Passwort: wer es kennt, darf im Spiel neue Welten auf dem Hub anlegen (T350). Leer = Anlegen gesperrt | leer |
| `PW_MAX_WORLDS` | Höchstzahl Welten je Hub (`.env` + angelegte) | 8 |

Alles lässt sich auch als Umgebungsvariable setzen (`PW_*`, `WORLD_*`); sie gehen der `.env` vor.

### Ohne systemd (direkter Aufruf)

```bash
python3 hub.py        # Hub: gleichzeitiges Spielen
python3 server.py     # Stufe 1: Spielstand-Austausch (optional)
```

Funktioniert aus jedem Verzeichnis (`python3 /pfad/zum/repo/hub.py`), es gibt keine fest eingetragenen Pfade. Beenden mit Strg+C oder SIGTERM; der Hub schreibt dabei den Stand.
Dauerhaft im Hintergrund z. B. mit `tmux`/`screen` oder `nohup python3 hub.py >> hub.log 2>&1 &`.

### Mit systemd (Dienst)

Die Dateien in `deploy/` sind Vorlagen; `@INSTALL_DIR@` steht für den Ordner dieses Repos.

```bash
INSTALL_DIR=$(pwd)        # im Repo-Ordner
sed "s|@INSTALL_DIR@|$INSTALL_DIR|g" deploy/procworld-hub.service | sudo tee /etc/systemd/system/procworld-hub.service >/dev/null
sudo systemctl daemon-reload
sudo systemctl enable --now procworld-hub
journalctl -u procworld-hub -f      # oder das Logfile aus der Unit (StandardOutput=append:...)
```

Liegt der Ordner unter `/home`, in der Unit `ProtectHome=false` setzen. Für einen eigenen Benutzer `User=<name>` ergänzen
(Schreibrecht auf `data/`, Leserecht auf `.env`). `deploy/procworld-server.service` ist die Vorlage für den Stufe-1-Server.

Prüfen, dass der Hub läuft: `tools/hub_test.sh` startet einen Wegwerf-Hub und prüft ihn; `tools/t112_test.py` prüft den Umzug einer Welt (Abschnitt 4).

## 3. Mitspieler einladen

1. **Tailscale-Freigabe:** Die Mitspieler müssen den Server-Rechner im Tailnet erreichen. Entweder lädst du sie in dein Tailnet ein
   (Tailscale-Adminkonsole → Users → Invite) oder du teilst nur diesen Rechner (Adminkonsole → Machines → ⋯ → *Share*, Link an den Mitspieler;
   er nimmt die Freigabe mit seinem Tailscale-Konto an). Prüfen auf dem Rechner des Mitspielers: `tailscale ping <rechnername>`.
2. **Im Spiel:** Startbildschirm → **Optionen**: Hub-Adresse `<tailscale-ip-oder-rechnername>:8766` und eigener Name. Dann
   **Welt wählen → Im Hub**: Welt aus der Liste anklicken (Name wie nach `WORLD_` oder wie im Spiel angelegt), Passwort, **Beitreten**.
3. Weltname und Passwort gibst du außerhalb von Tailscale weiter (Messenger), nicht im Repo.
4. Verbindung über das Internet mit TLS (Tailscale Funnel) ist ein Sonderfall und hier nicht beschrieben; der Hub spricht ohne Funnel unverschlüsselt über das Tailnet (das Tailnet verschlüsselt selbst).

### Welten im Spiel anlegen (T350)

Mit `PW_CREATE_PW` in der `.env` kann man im Startbildschirm unter **Neue Welt → Im Hub** eine Welt anlegen: Name (3–24 Zeichen,
Buchstaben, Ziffern, Leerzeichen, `-`, `_`), Passwort für die Mitspieler (mindestens 6 Zeichen) und das Anlege-Passwort. **Der Hub legt an**
(`data/<welt>/save.json`), der Client schreibt nie Weltdateien. Der Zugang steht in `data/hub_worlds.json` (chmod 600, nur Salz und
PBKDF2-Hash, nie das Passwort); die `.env` bleibt unberührt. Die Welt steht sofort, ohne Neustart, in der Auswahlliste. Dubletten
(auch `Testwelt`/`testwelt`), ungültige Namen und die 9. Welt lehnt der Hub mit einer Meldung ab, ohne etwas zu ändern. Eine angelegte
Welt entfernen: Hub anhalten, Eintrag aus `data/hub_worlds.json` und den Ordner `data/<welt>/` löschen. Prüfung: `tools/hub_world_create_check.py`.

## 4. Eine Welt auf einen anderen Server umziehen

Eine Welt ist ein Ordner. Auf dem alten Server den Dienst anhalten (der Hub schreibt beim Beenden den Stand), dann:

```bash
# alter Server
cp data/<welt>/save.json /pfad/zur/kopie/save.json
# neuer Server
mkdir -p data/<welt>
cp /pfad/zur/kopie/save.json data/<welt>/save.json
echo 'WORLD_<welt>=neues-passwort' >> .env      # das Passwort darf anders sein
python3 hub.py
```

Der Server legt die übrigen Dateien (`meta.json`, `lease.json`, `history/`) selbst an. Beim Beitritt sind Seed, Weltform, Module (Kennungen, Stellen, Erbauer),
nächste Modulnummer und Spielzeit identisch mit dem alten Server (die Uhr steht still, solange der Server aus ist, und läuft ab dem Spielstand weiter); Ponyherden werden aus dem Spielstand weitergeführt. Das prüft `tools/t112_test.py`.

## 5. Herkunft und Lizenz

Der Server gehört zum Spiel [procworld](https://github.com/dclausen01/procworld). Beide sind
als Schulprojekt entstanden und stehen unter der **MIT-Lizenz** (siehe `LICENSE`): benutzen,
ändern und weitergeben erlaubt, Namensnennung genügt.

Der Hub speichert Weltdaten in `data/` und Passwörter ausschließlich in `.env` (beides in
`.gitignore`). Es gibt keine Konten, keine Telemetrie und keinen Zugriff auf Spieler-PCs.
