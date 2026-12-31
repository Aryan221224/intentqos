#!/bin/sh
# Start a new version of IntentQoS on trial: keep it if it proves itself within IQ_WAIT seconds, else go back. One that
# has not said a word after IQ_SILENT seconds is given up at once (the watchdog keeps the line shaped all the while).
#   trial.sh <slot folder> <version>
# Plain shell on purpose: it depends on neither the old nor the new version. The service script starts the folder named
# in slot.trial, else the one in slot, else the version installed with the router's packages.
SLOT=$1; VERSION=$2
ETC=${IQ_ETC:-/etc/intentqos}; TMP=${IQ_TMP:-/tmp/intentqos}; WAIT=${IQ_WAIT:-90}; PAUSE=${IQ_PAUSE:-5}; SILENT=${IQ_SILENT:-50}
LISTEN=$(uci -q get intentqos.engine.api_listen 2>/dev/null); LISTEN=${LISTEN:-127.0.0.1:8080}
service() { if [ -n "$IQ_SERVICE" ]; then sh "$IQ_SERVICE"; else /etc/init.d/intentqos restart; fi; }
health() { if [ -n "$IQ_HEALTH" ]; then sh "$IQ_HEALTH"; else wget -q -T 4 -O - "http://$LISTEN/api/healthz"; fi 2>/dev/null; }
say() { printf '{"version": "%s", "result": "%s", "why": "%s", "t": %s}\n' "$VERSION" "$1" "$2" "$(date +%s)" > "$ETC/update.json.tmp" && mv "$ETC/update.json.tmp" "$ETC/update.json"; }

mkdir -p "$ETC" "$TMP"
: > "$TMP/trial-running"                       # gone after a power cut: the service script then drops the trial
say "on trial" ""
echo "$SLOT" > "$ETC/slot.trial"
service >/dev/null 2>&1
good=0; heard=0; start=$(date +%s); end=$((start + WAIT)); why="it did not start"
while [ "$(date +%s)" -lt "$end" ]; do
	sleep "$PAUSE"
	h=$(health); [ -n "$h" ] && heard=1
	case "$h" in
		*'"ok": true'*"\"version\": \"$VERSION\""*'"shaping": true'*) good=$((good + 1)); why="" ;;
		"") good=0; why="it does not answer"; [ "$heard" = 0 ] && [ $(( $(date +%s) - start )) -ge "$SILENT" ] && break ;;
		*) good=0; why="it runs but does not shape traffic" ;;
	esac
	[ "$good" -ge 3 ] && break
done
if [ "$good" -ge 3 ]; then
	mv "$ETC/slot.trial" "$ETC/slot"
	say "installed" ""
else
	rm -f "$ETC/slot.trial"
	service >/dev/null 2>&1
	say "taken back" "$why"
fi
rm -f "$TMP/trial-running"
