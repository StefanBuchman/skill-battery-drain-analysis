# Battery Drain Analysis — a Claude Code skill

Forensic, **read-only** analysis of overnight / standby battery drain on an Apple-silicon
MacBook. It reads the system's existing `pmset` sleep/wake logs, works out what kept the
machine awake, and produces a single self-contained HTML dashboard on your Desktop —
with a verdict, the wake-reason breakdown, a settings audit, battery-health context, and
a **sleep-stage "staircase"** showing whether the Mac actually descended into deep
low-power sleep or got stuck bouncing on a shallow step.

It never runs live power samplers (no `powermetrics`) and never changes a power setting —
every fix is printed as a recommendation for you to run yourself.

> The report ships with a **day / night toggle** (defaults to night) and renders fully
> offline — no fonts, scripts, or styles are fetched from the network. It's laid out as a
> dashboard: verdict banner, a six-metric KPI strip, a dual-axis timeline (battery line +
> DarkWake density) with a sleep-state band underneath, an insights column, and the
> sleep-stage staircase.

---

## What it answers

- How much charge did the Mac lose while it should have been asleep, and at what %/hr?
- How many times did it wake (DarkWake vs a genuine user wake), and **why** — grouped by
  the actual driver string (Wi-Fi TCP-KeepAlive offload, RTC timers, Bluetooth HID, …)?
- What fraction of the night was it actually awake?
- Did it reach the deep **Standby / Hibernate** step, or did a wake loop keep resetting the
  descent so it never got there? (This is often the real cost even when %/hr looks normal.)
- Which power settings are promoting overnight wake activity, and what's the exact command
  to change each — with its trade-off?
- Is the battery healthy, or is degradation amplifying the drop?

The report ends with a decisive **verdict**: (a) normal, (b) excessive wake activity with a
named culprit, (c) settings promoting drain, (d) degradation amplifying load — or a
combination.

---

## Install

This is a [Claude Code](https://claude.com/claude-code) skill. Clone it into your personal
skills directory:

```bash
git clone https://github.com/StefanBuchman/skill-battery-drain-analysis \
  ~/.claude/skills/battery-drain-analysis
```

Then just ask Claude Code something like *"analyse my overnight battery drain"* or invoke
`/battery-drain-analysis`. The skill triggers on any sleep/wake or standby-drain question,
even without those exact words.

**Requirements:** macOS (Apple silicon or Intel), `python3` (the system one is fine), and
the standard `pmset` / `system_profiler` / `ioreg` tools that ship with macOS.

---

## Use it directly (without the agent)

The three scripts are a plain pipeline you can run by hand:

```bash
# 1. Collect (read-only) — filters the large pmset log into a work dir
bash scripts/collect.sh /tmp/battery-drain

# 2. Analyse — auto-detects the overnight window, writes analysis.json
python3 scripts/analyze.py --workdir /tmp/battery-drain

# 3. Report — renders the dashboard to your Desktop
python3 scripts/build_report.py \
  --in /tmp/battery-drain/analysis.json \
  --out ~/Desktop/battery-drain-report.html
open ~/Desktop/battery-drain-report.html
```

If a night is ambiguous (multiple long sleeps, or mostly on AC), `analyze.py` prints the
candidate windows and flags it — re-run with explicit bounds:

```bash
python3 scripts/analyze.py --workdir /tmp/battery-drain \
  --start '2026-07-04 01:44:25' --end '2026-07-04 10:44:41'
```

---

## The sleep staircase

Apple-silicon Macs step down through progressively deeper sleep, and the big power savings
come from reaching the bottom:

```
Awake  ──▶  Display Sleep  ──▶  Deep Idle  ──▶  Standby / Hibernate
(S0)        (screen off)       (RAM refresh)    (RAM → sleepimage, lowest power)
```

Descending to Standby/Hibernate requires a long **unbroken** sleep. A wake loop (e.g. a
Wi-Fi keepalive that dark-wakes every few seconds) keeps resetting that timer, so the Mac
can stay stuck on **Deep Idle** all night — awake far more than it should and never reaching
the low-power step it hits on clean nights. The report detects this and shows exactly which
step was reached, the longest unbroken sleep, and how many hibernate descents happened in
the window versus elsewhere in the log. A **descent-budget bar** puts the longest unbroken
sleep next to the threshold needed to drop into Standby/Hibernate — the real `standbydelay`
on Intel, or a clearly-labelled estimate on Apple silicon — so it's obvious how far short
each night fell.

---

## How the analysis is derived

| Metric | Source |
| --- | --- |
| Sleep/wake events, reasons | `pmset -g log` filtered to `Sleep`/`Wake`/`DarkWake` |
| Battery %, on-battery vs AC | `Charge:NN%` / `Using Batt`/`Using AC` entries in the log |
| Wake requesters | `Wake Requests` lines in the log |
| Settings audit | `pmset -g custom` (Battery-power block) |
| Battery health, capacity | `system_profiler SPPowerDataType` + `ioreg -rn AppleSmartBattery` |

Event **type** is parsed from the `pmset` log's type column, so `Wake Requests` and
`WakeDetails` lines can never be miscounted as full wakes — a subtle bug worth knowing
about if you parse these logs yourself.

---

## Privacy & safety

- **Read-only.** No `sudo`, no power-setting changes, no live samplers.
- The work dir (`/tmp/battery-drain/…`) contains filtered `pmset` logs with hostnames and
  Wi-Fi/Bluetooth device identifiers. The `.gitignore` keeps these and the generated report
  out of version control — **don't commit them**.
- The generated report is self-contained and offline; it phones home to nothing.

---

## Repo layout

```
skill-battery-drain-analysis/
├── SKILL.md              # the skill definition (workflow + judgement calibration)
├── scripts/
│   ├── collect.sh        # read-only data collection
│   ├── analyze.py        # window detection + all metrics → analysis.json
│   └── build_report.py   # analysis.json → self-contained HTML dashboard
├── CLAUDE.md             # guidance for Claude Code working in this repo
├── README.md
└── .gitignore
```

## License

MIT — see `LICENSE` if present, otherwise treat as MIT.
