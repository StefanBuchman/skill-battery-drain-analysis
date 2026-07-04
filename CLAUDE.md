# CLAUDE.md — working in this repo

This repository **is** a Claude Code skill: a read-only forensic analyser for overnight
macOS battery drain. The deliverable is a single self-contained HTML report. Keep that
framing in mind — every change should preserve the safety and offline guarantees below.

## Architecture — a three-stage pipeline

```
collect.sh  ──▶  analyze.py  ──▶  build_report.py
 (bash)          (python3)         (python3)
 pmset logs      analysis.json     battery-drain-report.html
```

- **`scripts/collect.sh [WORKDIR]`** — filters the (very large) `pmset -g log` and captures
  `pmset -g custom/stats/assertions`, `system_profiler SPPowerDataType`, and
  `ioreg -rn AppleSmartBattery` into `WORKDIR` (default `/tmp/battery-drain`). Pure capture,
  no analysis. Never dumps the raw `pmset` log — always greps it.
- **`scripts/analyze.py --workdir DIR [--start … --end …]`** — the brain. Detects the
  overnight window, computes every metric, and writes `analysis.json`. No external packages —
  standard library only.
- **`scripts/build_report.py --in analysis.json --out …`** — pure view layer. Turns
  `analysis.json` into the HTML dashboard. Contains all the CSS/JS/SVG inline.

`analysis.json` is the contract between analysis and presentation. If you add a metric, add
it to the JSON in `analyze.py` first, then consume it in `build_report.py`.

## Invariants — do not break these

1. **Read-only, always.** No `sudo`, no `pmset` writes, no `powermetrics` or other live
   samplers. Power-setting fixes are emitted as *recommendations only*, each paired with its
   trade-off. This is the whole point of the tool; a change that mutates system state is a
   bug.
2. **The report is fully self-contained and offline.** No CDN links, web fonts, external
   scripts, or remote images. Inline everything; draw charts on `<canvas>`/SVG. Fonts come
   from the Apple/system stack (`-apple-system`, `SF Mono`). After editing the template,
   verify: `grep -icE 'https?://|<link |<script src|@import' report.html` should be `0`
   (note `CDNP` in log excerpts is a false positive for a naive `cdn` match).
3. **Parse the `pmset` event *type* from its column, not with a loose substring.** Lines like
   `Wake Requests` and `WakeDetails` must never be counted as full `Wake` events. `parse_line`
   in `analyze.py` splits on the type column deliberately — keep it that way. (Miscounting
   these was the original bug this skill was built to avoid.)
4. **Distinguish DarkWake vs full user Wake.** A user wake is `type == 'Wake'` with a reason
   containing lid/UserActivity/HID/PowerButton. DarkWakes are the background/maintenance
   wakes. The census and window detection both depend on this split.

## Window detection (the subtle part)

`detect_window` picks the *most recent* sleep-dominated stretch bounded by two user wakes
(or by "now" if the Mac is still closed), of plausible overnight length (3–20 h), that ended
recently. Key nuance: a user wake only counts as a session boundary if the machine then
stayed awake ≥ 3 min (`SUSTAINED_S`) — otherwise a momentary notification wake or a quick
lid open+close (which logs a `Clamshell Sleep` seconds later) would wrongly split the night.
When two candidate nights genuinely compete, it sets `window.ambiguous=true` and lists
candidates; the skill then asks the user to confirm and re-runs with `--start/--end`.

If you touch this, sanity-check against a real machine: the printed window should match the
last time you actually closed the lid and the next morning you opened it.

## Verdict calibration (be honest, don't cry wolf)

`suggest_verdict` separates two signals that can diverge:

- **Wake count** — a clean night is single-digit DarkWakes; hundreds means a loop.
- **Drain magnitude** — Apple-silicon DarkWakes are cheap, so a loop can fire hundreds of
  times yet only move the battery ~0.5 %/hr, which is within Apple's normal range.

So excessive wakes + normal %/hr → **amber** (anomaly is the count, say so), not red. Red is
reserved for excessive wakes *and* elevated drain. The **staircase** data
(`reached_deep_sleep`, `longest_sleep_min`, `hibernate_in_window` vs `hibernate_in_log`) is
the honest way to show a loop's real cost when %/hr looks unremarkable: the Mac never reached
the deep hibernate step it uses on clean nights. Lead with that in those cases.

The `staircase.descent` block turns this into a budget bar: `longest_sleep` vs `threshold_s`,
where the threshold is the real `standbydelay` (charge-dependent) parsed from `pmset -g custom`
on Intel, or a labelled `~2 h` estimate on Apple silicon (those keys aren't exposed there —
`approx: true`). Keep the estimate honestly flagged; the value of the bar is the
order-of-magnitude gap, not a precise number.

## Testing changes

There are no unit tests; validate end-to-end against live logs on a Mac:

```bash
bash scripts/collect.sh /tmp/bd-test
python3 scripts/analyze.py --workdir /tmp/bd-test          # check the printed window + verdict
python3 scripts/build_report.py --in /tmp/bd-test/analysis.json --out /tmp/bd-test/report.html
open /tmp/bd-test/report.html                              # eyeball both themes
```

To preview the report headlessly, serve the dir with `python3 -m http.server` and screenshot,
or just `open` it. Never commit anything under `/tmp/battery-drain/` — those logs carry
hostnames and Wi-Fi/BT device identifiers (the `.gitignore` already excludes them, along with
generated reports).

## House style

- Keep `SKILL.md` under ~500 lines and focused on *when/how* to run the pipeline plus the
  judgement calibration — the mechanical heavy lifting lives in the scripts so each run is
  fast and consistent.
- Python: standard library only, readable over clever. Match the existing structure —
  metrics computed in `analyze()`, helpers alongside, everything serialised into the one
  `out` dict.
- When you change the JSON schema, update both scripts in the same commit so `analysis.json`
  never goes stale against the report.
