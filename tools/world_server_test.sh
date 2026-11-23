#!/usr/bin/env bash
# Fährt den ganzen Ablauf gegen einen laufenden Welt-Server.
# Aufruf: tools/world_server_test.sh <url> <welt> <passwort>
# Achtung: überschreibt den Spielstand der Welt (history/ behält die letzten 10).
# Nimm für den Test eine eigene Welt (z. B. WORLD_test=...), nicht die Hauptwelt.
set -u
URL=${1:?url}; WELT=${2:?welt}; PW=${3:?passwort}
Q="welt=$WELT"; AUTH=(-H "Authorization: Bearer $PW")
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
fail=0
ok()  { echo "OK   $1"; }
bad() { echo "FAIL $1"; fail=1; }
code() { curl -s -o "$T/out" -w '%{http_code}' "$@"; }
expect() { local want=$1 name=$2; shift 2; local got; got=$(code "$@"); [ "$got" = "$want" ] && ok "$name ($got)" || { bad "$name: erwartet $want, war $got: $(cat "$T/out")"; }; }

expect 200 "health" "$URL/health"; grep -q "\"$WELT\"" "$T/out" && ok "health nennt Welt" || bad "health nennt Welt nicht"
expect 401 "meta ohne Passwort" "$URL/meta?$Q"
expect 200 "meta" "${AUTH[@]}" "$URL/meta?$Q"

# Aufräumen einer Resthaft früherer Läufe nicht möglich (Token unbekannt): dann Abbruch mit Hinweis.
got=$(code "${AUTH[@]}" -X POST -d '{"name":"Test-A","minuten":5}' "$URL/lease?$Q")
[ "$got" = 200 ] || { bad "lease A: $got $(cat "$T/out")  (Welt besetzt? Sperre läuft ab)"; exit 1; }
TOKEN=$(sed -n 's/.*"token": *"\([0-9a-f]*\)".*/\1/p' "$T/out"); ok "lease A (200)"

expect 409 "zweite Sperre abgelehnt" "${AUTH[@]}" -X POST -d '{"name":"Test-B","minuten":5}' "$URL/lease?$Q"
grep -q 'sperre_rest_s' "$T/out" && grep -q 'Test-A' "$T/out" && ok "409 nennt Spieler und Restzeit" || bad "409 ohne Name/Restzeit"

printf '{"version":1,"seed":4711,"umlaut":"äöü","pad":"%s"}' "$(head -c 3000 /dev/zero | tr '\0' x)" > "$T/save1.json"
printf '{"version":1,"seed":4711,"module":["wand"]}' > "$T/save2.json"
REV=$(curl -s "${AUTH[@]}" "$URL/meta?$Q" | sed -n 's/.*"rev": *\([0-9]*\).*/\1/p'); REV=${REV:-0}
expect 403 "PUT ohne Sperre" "${AUTH[@]}" -X PUT --data-binary @"$T/save1.json" "$URL/save?$Q"
expect 403 "PUT mit falschem Token" "${AUTH[@]}" -H "X-Lease-Token: 00" -X PUT --data-binary @"$T/save1.json" "$URL/save?$Q"
expect 428 "PUT ohne If-Match (Revision fehlt)" "${AUTH[@]}" -H "X-Lease-Token: $TOKEN" -X PUT --data-binary @"$T/save1.json" "$URL/save?$Q"
expect 200 "PUT 1 mit Sperre" "${AUTH[@]}" -H "X-Lease-Token: $TOKEN" -H "If-Match: $REV" -X PUT --data-binary @"$T/save1.json" "$URL/save?$Q"
expect 409 "PUT mit veralteter Revision" "${AUTH[@]}" -H "X-Lease-Token: $TOKEN" -H "If-Match: $REV" -X PUT --data-binary @"$T/save2.json" "$URL/save?$Q"
expect 200 "PUT 2 mit Sperre" "${AUTH[@]}" -H "X-Lease-Token: $TOKEN" -H "If-Match: $((REV+1))" -X PUT --data-binary @"$T/save2.json" "$URL/save?$Q"
expect 400 "PUT mit Unsinn" "${AUTH[@]}" -H "X-Lease-Token: $TOKEN" -X PUT --data-binary 'kein json' "$URL/save?$Q"

expect 200 "GET save" "${AUTH[@]}" "$URL/save?$Q"
cmp -s "$T/out" "$T/save2.json" && ok "Download == zuletzt hochgeladene Datei (Byte-Vergleich)" || bad "Download weicht ab"

expect 200 "meta zeigt Sperre" "${AUTH[@]}" "$URL/meta?$Q"
grep -q '"gesperrt": true' "$T/out" && grep -q 'Test-A' "$T/out" && ok "meta: gesperrt von Test-A" || bad "meta zeigt Sperre nicht"

expect 403 "DELETE ohne Token" "${AUTH[@]}" -X DELETE "$URL/lease?$Q"
expect 200 "Sperre freigeben" "${AUTH[@]}" -H "X-Lease-Token: $TOKEN" -X DELETE "$URL/lease?$Q"
expect 403 "PUT nach Freigabe" "${AUTH[@]}" -H "X-Lease-Token: $TOKEN" -X PUT --data-binary @"$T/save1.json" "$URL/save?$Q"
got=$(code "${AUTH[@]}" -X POST -d '{"name":"Test-B","minuten":5}' "$URL/lease?$Q")
[ "$got" = 200 ] && ok "Sperre danach wieder zu haben (B)" || bad "B bekommt keine Sperre: $got"
TB=$(sed -n 's/.*"token": *"\([0-9a-f]*\)".*/\1/p' "$T/out")
expect 200 "B gibt frei" "${AUTH[@]}" -H "X-Lease-Token: $TB" -X DELETE "$URL/lease?$Q"

[ $fail = 0 ] && echo "ALLES OK" || { echo "FEHLER"; exit 1; }
