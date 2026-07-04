#!/bin/bash
# Read-only forensic data collection for overnight battery-drain analysis.
# Captures filtered pmset logs + battery health into a work directory.
# Does NOT run live samplers (no powermetrics) and changes NO settings.
#
# Usage: collect.sh [WORKDIR]   (default: /tmp/battery-drain)
set -u
WORKDIR="${1:-/tmp/battery-drain}"
mkdir -p "$WORKDIR"

# pmset -g log is very large — always filter, never dump raw.
pmset -g log | grep -E "Sleep|Wake|DarkWake"            > "$WORKDIR/pmset_sleepwake.txt"
pmset -g log | grep -E "WakeRequests|Wake Requests"     > "$WORKDIR/pmset_wakerequests.txt"
pmset -g log | grep -E "Using Batt|Using AC|Charge:"    > "$WORKDIR/pmset_charge.txt"
pmset -g log | grep -E "Assertions" | tail -500         > "$WORKDIR/pmset_assertion_log.txt"

pmset -g assertions > "$WORKDIR/pmset_assertions.txt"
pmset -g custom     > "$WORKDIR/pmset_settings.txt"
pmset -g stats      > "$WORKDIR/pmset_stats.txt"

system_profiler SPPowerDataType > "$WORKDIR/battery_health.txt" 2>&1
ioreg -rn AppleSmartBattery 2>/dev/null \
  | grep -iE '"MaxCapacity"|"DesignCapacity"|"AppleRawMaxCapacity"|"NominalChargeCapacity"|"CycleCount"|"CurrentCapacity"' \
  | sed 's/^[ |]*//' > "$WORKDIR/battery_ioreg.txt"

echo "workdir=$WORKDIR"
for f in pmset_sleepwake pmset_charge pmset_settings battery_health battery_ioreg; do
  n=$(wc -l < "$WORKDIR/$f.txt" 2>/dev/null | tr -d ' ')
  echo "  $f.txt: ${n:-0} lines"
done
