#!/bin/sh
# Install the 8 Dec 2026 failover fixes on a router that the 5 Dec kit set up, and check them.
#   sh apply-router-fixes.sh [router address]        (default 192.168.1.1; use what Router Setup showed)
# Run it on Laptop A (on the router's LAN), once, after the first IntentQoS Start has installed the router.
# It asks for the router password (router_password in the kit settings file) a few times.
#
# Fixes (the 8 December failover fixes): a restarted engine no longer leaves the home stuck on the phone's 4G, and IPv6
# fails over too. Retakes do not reinstall the router, so the fix stays.
set -e
ROUTER=${1:-192.168.1.1}
URL=https://raw.githubusercontent.com/Aryan221224/intentqos/main/intentqos/failover.py
TMP=$(mktemp)
echo "1/4 downloading the fixed failover watcher"
curl -fsSL "$URL" -o "$TMP"
grep -q "_clean_stale" "$TMP" || { echo "the download is not the fixed version"; exit 1; }
echo "2/4 copying it to the router at $ROUTER"
ssh "root@$ROUTER" 'cat > /usr/lib/intentqos/intentqos/failover.py' < "$TMP"
echo "3/4 restarting IntentQoS on the router"
ssh "root@$ROUTER" '/etc/init.d/intentqos restart'
echo "4/4 checking"
ssh "root@$ROUTER" 'grep -q _clean_stale /usr/lib/intentqos/intentqos/failover.py && echo "  fix installed" || echo "  FIX NOT INSTALLED"
  sleep 5; pgrep -f "[i]ntentqos.daemon" >/dev/null && echo "  engine running" || echo "  ENGINE NOT RUNNING: logread -e intentqos"
  ip route | grep -q "metric 3" && echo "  a failover route is active (fine during a failover test)" || echo "  no leftover failover route"'
rm -f "$TMP"
