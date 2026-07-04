---
name: battery-drain-analysis
description: >-
  Forensic, read-only analysis of overnight/standby battery drain on a macOS
  laptop from pmset logs, ending in a self-contained HTML report on the Desktop.
  Use this whenever the user asks why their Mac lost battery while asleep or in
  their bag, why it drains overnight, why it won't stay asleep, or wants a
  sleep/wake, DarkWake, wake-loop, or `pmset` log diagnosis — even if they don't
  name pmset or "standby" explicitly. Triggers on phrasings like "my MacBook was
  at 90% last night and 60% this morning", "battery drains in my bag", "laptop
  runs hot / fans spin while closed", or "diagnose my Mac's sleep". macOS only.
---

# Overnight battery drain analysis

Diagnose why a Mac lost charge while it should have been asleep. This is a
**retrospective, read-only** investigation: analyze existing `pmset` logs, never
run live samplers (no `powermetrics`), and never change power settings — only
report and recommend. The deliverable is a single self-contained HTML report at
`~/Desktop/battery-drain-report.html` plus a short spoken summary.

The heavy lifting lives in three bundled scripts so each run is fast and
consistent. Run them in order from the skill directory.

## Workflow

### 1. Collect (read-only)
```bash
bash "$SKILL_DIR/scripts/collect.sh" /tmp/battery-drain
```
This filters the (very large) `pmset -g log` and captures settings, stats,
`system_profiler SPPowerDataType`, and `ioreg` battery capacity into the work
dir. It changes nothing. If a section comes back empty (e.g. the log rotated),
note that in the report rather than silently dropping it.

### 2. Analyze
```bash
python3 "$SKILL_DIR/scripts/analyze.py" --workdir /tmp/battery-drain
```
This auto-detects the most recent overnight window (the longest sleep-dominated
stretch ending in a user wake), then computes the battery delta and %/hr, the
wake census (DarkWake vs full user Wake — correctly separated from `Wake
Requests`/`WakeDetails` noise), the wake-reason taxonomy with attributed awake
time, awake-vs-asleep accounting, wake requesters, a settings audit, battery
health, the **sleep-stage staircase** (whether the Mac actually descended to the
deep Standby/Hibernate step or got stuck bouncing on shallow Deep Idle — often
the real cost of a wake loop), and a suggested verdict. It writes `analysis.json`
and prints a summary.

**Check the detected window before trusting the report.** Read the printed
window and, if `analyze.py` reports it as `AMBIGUOUS` (multiple long sleeps, or
the machine spent much of the night on AC), state the candidates and confirm the
right one with the user, then re-run with explicit bounds:
```bash
python3 "$SKILL_DIR/scripts/analyze.py" --workdir /tmp/battery-drain \
  --start '2026-07-04 00:33:52' --end '2026-07-04 10:44:41'
```

### 3. Build the report
```bash
python3 "$SKILL_DIR/scripts/build_report.py" \
  --in /tmp/battery-drain/analysis.json \
  --out ~/Desktop/battery-drain-report.html
open ~/Desktop/battery-drain-report.html
```
The HTML is fully offline (inline CSS/JS/icons, canvas charts). It's a dashboard-
style report with a **day/night toggle** (defaults to dark, remembers the
choice), a dual-axis timeline, a sleep-state band, and a dedicated
sleep-staircase visual. `Export Report` in the report triggers the browser's
print/save-to-PDF.

### 4. Summarize
Give the user a three-sentence terminal summary: the **verdict**, the **dominant
cause**, and the **single highest-impact recommendation** (with its trade-off).

## Judgement — don't just repeat the script

`analyze.py` computes a *suggested* verdict, but you own the narrative. Sanity-
check it against the numbers and adjust the banner/summary wording if the data
tells a subtler story. Keep these calibration points in mind:

- **Normal is real.** 1–5% loss over ~8 h closed-lid is within Apple's normal
  range (≈0.6%/hr). Don't manufacture a problem — if drain is low and DarkWakes
  are single-digit, the verdict is "(a) normal", full stop.
- **Wake *count* vs drain *magnitude* can diverge.** Apple-silicon DarkWakes are
  individually cheap, so a wake loop can fire hundreds of times yet only move the
  battery moderately. When that happens, say so honestly: the loud anomaly is the
  count (a clean night is single-digit DarkWakes), even if %/hr is only somewhat
  elevated. Look at the charge trajectory — an early steep drop that later flattens
  usually means post-boot/post-update background work layered on top of the loop.
- **Separate cause from symptom.** Scheduled wake requesters (`powerd`, `dasd`,
  `mDNSResponder`) get re-armed every sleep cycle and will show huge counts —
  they are usually symptoms. The real trigger is in the wake-*reason* taxonomy
  (e.g. Wi-Fi TCP KeepAlive offload / `E_TKO_*`, RTC timers, Bluetooth HID).
- **Deep-sleep descent is the hidden cost.** Apple silicon saves the most power
  only after it descends past Deep Idle into Standby/Hibernate, which needs a
  long *unbroken* sleep. A wake loop resets that timer, so the Mac can look
  "only moderately drained" per-hour yet still cost real energy because it never
  reached the low-power step it hits on clean nights. The staircase data
  (`longest_sleep_min`, `hibernate_in_window` vs `hibernate_in_log`) makes this
  concrete — lead with it when the raw %/hr looks unremarkable but the wake count
  is high.
- **Rule degradation in or out explicitly.** A healthy battery (near-100% max
  capacity, low cycles) means the percentage drop is real energy, not a worn-gauge
  artefact — state that. Only reach for verdict "(d)" when capacity is genuinely
  low *and* drain is high without excessive wakes.
- **Verdict is one of:** (a) normal, (b) excessive wake activity with culprit,
  (c) settings promoting drain, (d) degradation amplifying load — or a
  combination. Be decisive; name the dominant cause.

## Recommendations & safety

All fixes are **recommendations only** — never run `sudo pmset ...` yourself.
Always pair each with its trade-off (e.g. disabling `tcpkeepalive` stops the
common Wi-Fi wake loop but breaks Find My locate-while-asleep and push over the
lid-closed period). Order recommendations by expected impact.

## Notes
- macOS only; needs `python3` (system Python is fine) and the standard
  `pmset`/`system_profiler`/`ioreg` tools.
- `$SKILL_DIR` is this skill's directory. If the runner doesn't expand it, use
  the absolute path to the `scripts/` folder shown when the skill loaded.
- The work dir defaults to `/tmp/battery-drain`; pass a different path as the
  first arg to `collect.sh` and `--workdir` to `analyze.py` if you want to keep
  runs side by side.
