# Review-Proben (Review 29.11.2026)

Nachstell-Skripte aus dem unabhängigen Review des Review-Pakets (`procworld/docs/review-paket.md`).
Jedes Skript startet `hub.py` bzw. `server.py` **lokal auf 127.0.0.1** mit Wegwerf-Daten in einem
temporären Ordner und zeigt einen Befund. Es sind **keine Abnahmetests**: Sie geben aus, was sie sehen,
und haben keinen Exit-Code für „bestanden“. Als Vorlage für echte `tNNN_test.py` gedacht. Dort gehört
das erwartete Verhalten **nach** der Korrektur hinein, plus eine Gegenprobe.

Aufruf aus dem Repo-Wurzelordner, z. B.:

```bash
python3 tools/review/seg_probe1_journal.py
python3 tools/review/sec_p6_static.py 500 500   # Argumente: Zahl ferner Wände, Zahl Decken
```

Ports: `sec_*` 19101–19190, `seg_*` 20411–20413, `cell_legacy_probe` 18897/18898.

| Skript | Issue | Was es zeigt (Stand Hub `ebb24fb`) |
|---|---|---|
| `cell_legacy_probe.py` | procworld#4 | Module ohne `cell` (Altstand / Stufe-1-Upload) blockieren nichts: Boden auf Boden und Wand auf Wand werden angenommen. |
| `seg_probe1_journal.py` | procworld#6 (B1) | Offline-Journal ohne `seg`: Abriss und Bau landen im Segment, in dem der Client beim Wiederverbinden steht. Gegenprobe mit `seg` wird abgelehnt. |
| `seg_probe2_idmap.py` | procworld#6 (B3) | `replay_pending` bildet uids ohne Segment ab, und `remove` trifft nach einem fremden Schreibzugriff ein fremdes Modul. |
| `seg_probe3_restart.py` | procworld#6 (Frage 3/4) | Gegenprobe ohne Befund: Nach einem Neustart sind `next_uid` je Segment und die Module korrekt, keine uid wird doppelt vergeben. |
| `sec_p1_preauth.py` | procworld#7 | Vor `join` kein Zustand. Tiefes JSON führt zu `RecursionError`, sehr lange Zeilen zur Trennung. |
| `sec_p4_http.py` | procworld#7 | HTTP: Weltliste ohne Anmeldung, Passwortversuche pro Sekunde, halbe Anfragen halten Threads offen (dauert gut 20 s). |
| `sec_p5_hub.py` | procworld#7, #8 | Erbauer-Kennung übernehmbar, Passwortversuche pro Sekunde (Hub), Log-Injektion über den Namen, Wachstum von `save.json` durch `seg_enter` + `creature_init`, Threads bei stummen Verbindungen. |
| `sec_p8_log.py` | procworld#7 | Steuerzeichen aus der HTTP-Anfragezeile landen roh im Server-Log. |
| `sec_p9_fd.py` | procworld#7 | Dateilimit 64: Der Hub nimmt keine Verbindungen mehr an, läuft mit hoher CPU-Last und kann `.lock` nicht mehr öffnen. |
| `sec_p2_pony.py` | procworld#8 | `pony_init` mit `1e999` schreibt `Infinity` ins Protokoll und in `save.json`, danach `ValueError` im Ticker. |
| `sec_p3_deep.py` | procworld#8 | Tief verschachteltes Zusatzfeld in `creature_init` lässt unter Python 3.13 das Speichern im Timer scheitern. |
| `sec_p6_static.py` | procworld#8 | Ein einziges `move` wächst quadratisch mit der Modulzahl, und das unter der Weltsperre. Ruft `apply_op` direkt im Prozess auf. |
| `sec_p7_overflow.py` | procworld#7 | `rot`/`uid`/`seg` = `1e999` lösen `OverflowError` aus und beenden nur die eigene Verbindung (Traceback im Log). |
