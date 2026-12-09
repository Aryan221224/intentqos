#!/bin/sh
# Install the 9 Dec 2026 failover fix on the bench router, and check it.
#   sh apply-failover-start-fix.sh [router address]        (default 192.168.1.1)
# Run it on Laptop A (on the router's LAN). It asks for the router password (router_password in the kit settings
# file) once.
#
# The fix: after a switch to the phone's 4G the engine shaped the new line at the main line's rate for about a
# second, then restarted at 30 % of the plan (10.8 Mbit/s on the bench's 40 Mbit/s upload), more than a phone's 4G
# upload carries; the phone's buffer filled and the 4G delay rose to about 2 s. Now the 4G line starts at a
# phone-safe rate (2 Mbit/s up) from the first packet and load lifts it within seconds. The router keeps its
# settings; only four engine files change. If the new engine does not import on the router, the old files go back.
set -e
ROUTER=${1:-192.168.1.1}
BASE=https://raw.githubusercontent.com/Aryan221224/intentqos/main/intentqos
DIR=$(mktemp -d)
mkdir -p "$DIR/intentqos"
echo "1/3 downloading the fixed engine files"
for f in config.py daemon.py enforce.py estimator.py; do
	curl -fsSL "$BASE/$f" -o "$DIR/intentqos/$f"
done
grep -q "backup_start_up_mbit" "$DIR/intentqos/config.py" && grep -q "on_backup" "$DIR/intentqos/estimator.py" \
	&& grep -q "_rescaled" "$DIR/intentqos/daemon.py" && grep -q "plan: dict | None = None" "$DIR/intentqos/enforce.py" \
	|| { echo "the download is not the fixed version"; exit 1; }
echo "2/3 installing on the router at $ROUTER (router password)"
tar -cf - -C "$DIR" intentqos | ssh "root@$ROUTER" '
set -e
L=/usr/lib/intentqos
mkdir -p /tmp/iq-new /tmp/iq-backup
tar -xf - -C /tmp/iq-new
for f in config.py daemon.py enforce.py estimator.py; do cp "$L/intentqos/$f" /tmp/iq-backup/; done
cp /tmp/iq-new/intentqos/*.py "$L/intentqos/"
if ! python3 -c "import sys; sys.path.insert(0, \"$L\"); import intentqos.daemon" 2>/tmp/iq-import.err; then
	cp /tmp/iq-backup/*.py "$L/intentqos/"
	echo "  THE NEW ENGINE DID NOT IMPORT: old files put back"; cat /tmp/iq-import.err; exit 1
fi
/etc/init.d/intentqos restart
echo "3/3 checking"
sleep 6
grep -q on_backup "$L/intentqos/estimator.py" && echo "  fix installed" || echo "  FIX NOT INSTALLED"
pgrep -f "[i]ntentqos.daemon" >/dev/null && echo "  engine running" || echo "  ENGINE NOT RUNNING: logread -e intentqos"
ip route | grep -q "metric 3" && echo "  a failover route is active (fine during a failover test)" || echo "  no leftover failover route"
echo "  (the old files are in /tmp/iq-backup on the router until it restarts)"
'
rm -rf "$DIR"
