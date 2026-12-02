# Installation des Hubs auf dem Server (so läuft er seit 02.12.2026)

Der Hub läuft **nicht** aus dem Repo-Ordner: der liegt unter `/root`, und der Dienstbenutzer
`procworld` darf dort nicht lesen (und soll es nicht). Deshalb:

```
Code   /opt/procworld-server        root:root, 755, nur lesbar
Daten  /var/lib/procworld/data      procworld:procworld, beschreibbar (PW_DATA)
Env    /opt/procworld-server/.env   640 root:procworld (Welt-Passwörter, wird nie geschrieben)
Log    /var/log/procworld-hub.log   procworld:procworld
```

## Einmalig

```bash
useradd --system --no-create-home --shell /usr/sbin/nologin procworld
rsync -a --delete --exclude .git --exclude __pycache__ --exclude data \
      /root/Projekte/procworld-server/ /opt/procworld-server/
chown -R root:root /opt/procworld-server
chgrp procworld /opt/procworld-server/.env && chmod 640 /opt/procworld-server/.env
mkdir -p /var/lib/procworld && cp -a /root/Projekte/procworld-server/data/. /var/lib/procworld/data/
chown -R procworld:procworld /var/lib/procworld
touch /var/log/procworld-hub.log && chown procworld:procworld /var/log/procworld-hub.log
install -m 644 deploy/procworld-hub.service /etc/systemd/system/procworld-hub.service   # Pfade darin angepasst
systemctl daemon-reload && systemctl restart procworld-hub
```

## Nach jeder Code-Änderung

```bash
rsync -a --delete --exclude .git --exclude __pycache__ --exclude data \
      /root/Projekte/procworld-server/ /opt/procworld-server/
chgrp procworld /opt/procworld-server/.env && chmod 640 /opt/procworld-server/.env
systemctl restart procworld-hub
```

**Wichtig:** Gespielt wird mit `/var/lib/procworld/data`, nicht mit dem `data/`-Ordner des
Repos. Wer im Repo experimentiert, verändert die laufende Welt **nicht** — und muss umgekehrt
daran denken, dass Spielstände aus `/var/lib` stammen.

## Prüfen, dass die Härtung steht

```bash
systemctl is-active procworld-hub
ps -o user= -C python3 | grep -q procworld        # läuft als procworld, nicht root
systemctl show procworld-hub -p User -p ProtectSystem -p LimitNOFILE
python3 tools/t232_hub_haerten_test.py            # 0 Fehler
```

Gemessen am 02.12.2026 nach der Installation: 80 gleichzeitige Verbindungen → ab der 65.
„Server voll", 10 Fehlversuche → ab dem 4. „Zu viele Versuche — gesperrt für 60 s" (auch das
richtige Passwort half während der Sperre nicht), Log ohne Passwörter, Anmeldung auf
`testwelt` liefert `welcome` mit Modulen, Hub-Prozess als `procworld`.
